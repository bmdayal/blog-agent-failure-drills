"""Failure Drill 2: a four-step order change fails partway. What is left behind?

Standard library only. The "agent" is a scripted workflow, not a model.
All data is fictional. A customer swaps a book in an order:
  1. hold   - put the new book on hold     (reversible: release it)
  2. charge - charge the $25 difference    (compensable: refund it)
  3. label  - book a courier pickup        (reversible: cancel it)
  4. email  - email the confirmation       (final: cannot be unsent)
"""
import csv
import os
import random
import sqlite3
import subprocess
import sys
import tempfile
import weakref

STEPS = ("hold", "charge", "label", "email")
FINAL = "email"
UNDO_ATTEMPTS = 4
FAULTS = ("refused", "lost_request", "lost_reply", "slow", "crash_before", "crash_after")
DESIGNS = ("stop_on_error", "memory_undo", "saved_journal", "journal_and_close")
LABELS = {
    "stop_on_error": "Stop on error",
    "memory_undo": "Undo list in memory",
    "saved_journal": "Saved journal",
    "journal_and_close": "Journal + closed IDs",
}


class Crash(Exception):
    """The workflow process dies."""


class Failed(Exception):
    """The caller got no success reply."""


class Services:
    """The four services, as one event table. Each method is one transaction."""

    def __init__(self, path=":memory:"):
        self.db = sqlite3.connect(path, timeout=10)
        weakref.finalize(self, self.db.close)
        with self.db:
            self.db.execute("CREATE TABLE IF NOT EXISTS events "
                            "(order_id TEXT, step TEXT, action TEXT, op_key TEXT UNIQUE)")
            self.db.execute("CREATE TABLE IF NOT EXISTS closed "
                            "(order_id TEXT, step TEXT, PRIMARY KEY (order_id, step))")

    def do(self, order_id, step):
        """Run a step once. Refuse it if its ID has been closed."""
        with self.db:
            self.db.execute(
                "INSERT OR IGNORE INTO events SELECT ?, ?, 'do', ? WHERE NOT EXISTS "
                "(SELECT 1 FROM closed WHERE order_id = ? AND step = ?)",
                (order_id, step, f"{order_id}:{step}:do", order_id, step))

    def _write_undo(self, order_id, step, key):
        self.db.execute(
            "INSERT OR IGNORE INTO events SELECT ?, ?, 'undo', ? WHERE EXISTS "
            "(SELECT 1 FROM events WHERE order_id = ? AND step = ? AND action = 'do')",
            (order_id, step, key, order_id, step))

    def undo(self, order_id, step, keyed=True):
        """Undo a step if it happened. The final step has no undo."""
        if step == FINAL:
            return "done" if self.happened(order_id, step) else "not done"
        with self.db:
            self._write_undo(order_id, step, f"{order_id}:{step}:undo" if keyed else None)
        return "undone"

    def close(self, order_id, step):
        """Close the step's ID so a late request is refused, and undo it if it happened.
        For the final step, report 'done' if it already happened."""
        with self.db:
            # Take the write lock first, so the check below and the write are one unit.
            self.db.execute("INSERT OR IGNORE INTO closed VALUES (?, ?)", (order_id, step))
            if step == FINAL:
                if self.happened(order_id, step):
                    return "done"
                return "not done"
            self._write_undo(order_id, step, f"{order_id}:{step}:undo")
        return "undone"

    def happened(self, order_id, step):
        return self.count(order_id, step, "do") > 0

    def count(self, order_id, step, action):
        return self.db.execute(
            "SELECT COUNT(*) FROM events WHERE order_id = ? AND step = ? AND action = ?",
            (order_id, step, action)).fetchone()[0]

    def left_behind(self, order_id):
        """Steps that happened and were not undone."""
        return [s for s in STEPS
                if self.count(order_id, s, "do") > self.count(order_id, s, "undo")]

    def outcome(self, order_id):
        left = self.left_behind(order_id)
        if len(left) == len(STEPS):
            return "completed"
        return "half-done" if left else "rolled back"


class Journal:
    """The workflow's own notes, saved to a database."""

    def __init__(self, path=":memory:"):
        self.db = sqlite3.connect(path, timeout=10)
        weakref.finalize(self, self.db.close)
        with self.db:
            self.db.execute("CREATE TABLE IF NOT EXISTS steps "
                            "(order_id TEXT, step TEXT, PRIMARY KEY (order_id, step))")
            self.db.execute("CREATE TABLE IF NOT EXISTS status "
                            "(order_id TEXT PRIMARY KEY, state TEXT)")

    def intend(self, order_id, step):
        """Written BEFORE the step is called."""
        with self.db:
            self.db.execute("INSERT OR IGNORE INTO steps VALUES (?, ?)", (order_id, step))

    def intended(self, order_id):
        found = {r[0] for r in self.db.execute(
            "SELECT step FROM steps WHERE order_id = ?", (order_id,))}
        return [s for s in STEPS if s in found]

    def set(self, order_id, state):
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO status VALUES (?, ?)", (order_id, state))

    def get(self, order_id):
        row = self.db.execute("SELECT state FROM status WHERE order_id = ?",
                              (order_id,)).fetchone()
        return row[0] if row else None


class Network:
    """Delivers calls to the services and injects failures.

    fault(action, step, attempt) returns (None or one of FAULTS, delay).
    A slow call is applied after `delay` later calls, or when the run ends.
    """

    def __init__(self, fault):
        self.fault = fault
        self.late = []

    def call(self, action, step, attempt, apply):
        fault, delay = self.fault(action, step, attempt)
        for item in self.late:
            item[0] -= 1
        for item in [i for i in self.late if i[0] < 0]:
            self.late.remove(item)
            item[1]()
        if fault == "crash_before":
            raise Crash
        if fault in ("refused", "lost_request"):
            raise Failed
        if fault == "slow":
            self.late.append([delay, apply])
            raise Failed
        result = apply()
        if fault == "crash_after":
            raise Crash
        if fault == "lost_reply":
            raise Failed
        return result

    def drain(self):
        while self.late:
            self.late.pop(0)[1]()


def roll_back(design, services, net, order_id, steps, tries):
    """Undo `steps`, newest first. Returns 'completed', 'rolled back' or 'review'."""
    reverse = services.close if design == "journal_and_close" else services.undo
    unconfirmed = False
    for step in reversed(steps):
        for _ in range(UNDO_ATTEMPTS):
            attempt = tries[step] = tries.get(step, -1) + 1
            try:
                result = net.call("undo", step, attempt, lambda: reverse(order_id, step))
            except Failed:
                continue
            if step == FINAL and result == "done":
                return "completed"      # the point of no return has passed: keep the order
            break
        else:
            if step == FINAL:
                return "review"         # unknown whether it was sent: undo nothing
            unconfirmed = True
    return "review" if unconfirmed else "rolled back"


def run_order(design, services, journal, net, order_id):
    """Run the four steps. Returns what the workflow believes, or None if it died."""
    saved = design in ("saved_journal", "journal_and_close")
    done = []                           # lives only as long as this process
    tries = {}
    try:
        for step in STEPS:
            if saved:
                journal.intend(order_id, step)
            try:
                net.call("do", step, 0, lambda: services.do(order_id, step))
            except Failed:
                break
            done.append(step)
        else:
            if saved:
                journal.set(order_id, "completed")
            return "completed"
        if design == "stop_on_error":
            return "failed"
        steps = journal.intended(order_id) if saved else done
        state = roll_back(design, services, net, order_id, steps, tries)
        if saved:
            journal.set(order_id, state)
        return state
    except Crash:
        if not saved:
            return None                 # nobody remembers what was done
    while True:                         # a new process reads the journal and recovers
        try:
            state = roll_back(design, services, net, order_id,
                              journal.intended(order_id), tries)
            journal.set(order_id, state)
            return state
        except Crash:
            continue


def one_run(design, step, fault):
    """One failure at one step; every other call succeeds."""
    services, journal = Services(), Journal()
    net = Network(lambda action, s, attempt:
                  (fault if (action, s) == ("do", step) else None, 99))
    run_order(design, services, journal, net, "ORDER-1")
    net.drain()                         # a slow request lands after everything else
    return services


def random_fault(seed, order, rate, crash_rate):
    def fault(action, step, attempt):
        # Seeded per call, so every design meets the same failure on the same call.
        rng = random.Random(f"{seed}:{order}:{action}:{step}:{attempt}")
        x = rng.random()
        if x < crash_rate:
            return rng.choice(("crash_before", "crash_after")), 0
        if x < crash_rate + rate:
            return rng.choice(("refused", "lost_request", "lost_reply", "slow")), rng.randrange(5)
        return None, 0
    return fault


def trial(design, orders, rate, crash_rate, seed):
    services, journal = Services(), Journal()
    result = dict(orders=orders, completed=0, rolled_back=0, half_done=0,
                  half_done_flagged=0)
    for i in range(orders):
        order_id = f"ORDER-{i:05d}"
        net = Network(random_fault(seed, i, rate, crash_rate))
        belief = run_order(design, services, journal, net, order_id)
        net.drain()
        truth = services.outcome(order_id)
        result[truth.replace(" ", "_").replace("-", "_")] += 1
        if truth == "half-done" and belief == "review":
            result["half_done_flagged"] += 1
    return result


def double_refund(keyed):
    """The refund succeeds, its reply is lost, and the undo is retried."""
    services = Services()
    services.do("ORDER-1", "charge")
    net = Network(lambda action, step, attempt: ("lost_reply" if attempt == 0 else None, 0))
    for attempt in range(2):
        try:
            net.call("undo", "charge", attempt,
                     lambda: services.undo("ORDER-1", "charge", keyed=keyed))
            break
        except Failed:
            pass
    return services.count("ORDER-1", "charge", "undo")


def _die_after_label(design, services_path, journal_path):
    """Child process: runs the order and is killed right after step 3 commits."""
    services, journal = Services(services_path), Journal(journal_path)
    saved = design in ("saved_journal", "journal_and_close")
    for step in STEPS:
        if saved:
            journal.intend("ORDER-1", step)
        services.do("ORDER-1", step)
        if step == "label":
            os._exit(9)


def real_crash(design):
    """Kill a real process mid-order, then recover from what is on disk."""
    with tempfile.TemporaryDirectory() as tmp:
        paths = (os.path.join(tmp, "services.db"), os.path.join(tmp, "journal.db"))
        code = subprocess.run(
            [sys.executable, os.path.abspath(__file__), "child", design, *paths]).returncode
        services, journal = Services(paths[0]), Journal(paths[1])
        before = services.left_behind("ORDER-1")
        if design in ("saved_journal", "journal_and_close"):
            net = Network(lambda *a: (None, 0))
            roll_back(design, services, net, "ORDER-1", journal.intended("ORDER-1"), {})
        after = services.left_behind("ORDER-1")
        services.db.close()
        journal.db.close()
        return code, before, after


def write_csv(name, rows):
    with open(name, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=rows[0].keys())
        w.writeheader()
        w.writerows(rows)


def main(orders=10_000, seed=7):
    single = []
    print("Scenario test: step 3 fails once, every other call succeeds")
    for fault in ("refused", "lost_reply", "slow", "crash_after"):
        for design in DESIGNS:
            services = one_run(design, "label", fault)
            left = "+".join(services.left_behind("ORDER-1"))
            single.append(dict(fault=fault, design=design,
                               outcome=services.outcome("ORDER-1"), left_behind=left))
            print(f"  {fault:12s} {design:18s} {services.outcome('ORDER-1'):12s} left: {left or 'nothing'}")

    print("\nStep 4 (the email) fails once")
    for fault in ("lost_reply", "slow", "crash_after"):
        for design in DESIGNS:
            services = one_run(design, "email", fault)
            left = "+".join(services.left_behind("ORDER-1"))
            print(f"  {fault:12s} {design:18s} {services.outcome('ORDER-1'):12s} left: {left or 'nothing'}")

    print("\nRefund succeeds, reply lost, undo retried: refunds written")
    for keyed in (False, True):
        print(f"  {'with' if keyed else 'without'} undo key: {double_refund(keyed)}")

    print("\nReal process kill right after step 3, then recovery from disk")
    for design in DESIGNS:
        code, before, after = real_crash(design)
        print(f"  {design:18s} exit={code} before={before} after={after}")

    sweep = []
    for rate in (0.01, 0.05, 0.10, 0.20, 0.30):
        for design in DESIGNS:
            sweep.append(dict(fault_rate=rate, crash_rate=0.01, design=design,
                              **trial(design, orders, rate, 0.01, seed)))
    print(f"\n{orders} orders per cell, seed {seed}, crash chance 1% per call")
    for r in sweep:
        print(r)

    write_csv("rollback-scenarios.csv", single)
    write_csv("rollback-sweep.csv", sweep)


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "child":
        _die_after_label(*sys.argv[2:])
    else:
        main()
