"""Failure Drill 1: a refund commits, the reply is lost, the agent retries.

Standard library only. The "agent" is a scripted retry loop, not a model.
All data is fictional.
"""
import csv
import random
import sqlite3
import uuid
import weakref

AMOUNT = 25          # every fictional refund is $25
MAX_ATTEMPTS = 4
FAULTS = ("lost_request", "lost_reply", "slow")
DESIGNS = ("blind_retry", "new_key_each_try", "check_then_retry", "stable_key")
LABELS = {
    "blind_retry": "Blind retry",
    "new_key_each_try": "New key on every try",
    "check_then_retry": "Check status, then retry",
    "stable_key": "One key per refund",
}


class RefundService:
    def __init__(self):
        self.db = sqlite3.connect(":memory:")
        weakref.finalize(self, self.db.close)
        self.db.execute(
            "CREATE TABLE refunds (order_id TEXT, amount INTEGER, op_key TEXT UNIQUE)")

    def refund(self, order_id, amount, op_key=None):
        try:
            with self.db:
                self.db.execute("INSERT INTO refunds VALUES (?, ?, ?)",
                                (order_id, amount, op_key))
            return "created"
        except sqlite3.IntegrityError:
            row = self.db.execute(
                "SELECT order_id, amount FROM refunds WHERE op_key = ?",
                (op_key,)).fetchone()
            if row != (order_id, amount):
                return "rejected: key reused for a different refund"
            return "already done"

    def has_refund(self, order_id):
        return self.db.execute("SELECT 1 FROM refunds WHERE order_id = ?",
                               (order_id,)).fetchone() is not None

    def count(self, order_id):
        return self.db.execute("SELECT COUNT(*) FROM refunds WHERE order_id = ?",
                               (order_id,)).fetchone()[0]


def run_order(service, design, order_id, faults):
    """faults[i] is what happens to attempt i: None or one of FAULTS."""
    in_flight = []                      # slow requests that have not committed yet
    stable = f"refund:{order_id}"
    confirmed = False
    for attempt in range(MAX_ATTEMPTS):
        if design == "check_then_retry" and attempt and service.has_refund(order_id):
            confirmed = True
            break
        key = {"stable_key": stable,
               "new_key_each_try": str(uuid.uuid4())}.get(design)
        fault = faults[attempt]
        # An earlier slow request lands now: after the status check, before this write.
        for late in in_flight:
            service.refund(*late)
        in_flight.clear()
        if fault == "lost_request":
            continue                    # never reached the service
        if fault == "slow":
            in_flight.append((order_id, AMOUNT, key))
            continue                    # client times out first
        service.refund(order_id, AMOUNT, key)
        if fault == "lost_reply":
            continue                    # committed, but the client saw a timeout
        confirmed = True
        break
    for late in in_flight:
        service.refund(*late)
    return confirmed


def make_schedule(rng, orders, fault_rate):
    return [[rng.choice(FAULTS) if rng.random() < fault_rate else None
             for _ in range(MAX_ATTEMPTS)] for _ in range(orders)]


def trial(design, schedule):
    service = RefundService()
    result = dict(orders=len(schedule), duplicated=0, extra_refunds=0,
                  extra_dollars=0, no_refund=0, unconfirmed=0)
    for i, faults in enumerate(schedule):
        order_id = f"ORDER-{i:05d}"
        confirmed = run_order(service, design, order_id, faults)
        n = service.count(order_id)
        result["duplicated"] += n > 1
        result["extra_refunds"] += max(n - 1, 0)
        result["extra_dollars"] += max(n - 1, 0) * AMOUNT
        result["no_refund"] += n == 0
        result["unconfirmed"] += not confirmed
    return result


def main(orders=10_000, seed=7):
    single = []
    print("Scenario test: first attempt fails, second succeeds")
    for fault in FAULTS:
        for design in DESIGNS:
            service = RefundService()
            run_order(service, design, "ORDER-1", [fault, None, None, None])
            n = service.count("ORDER-1")
            single.append(dict(fault=fault, design=design, refunds=n))
            print(f"  {fault:13s} {design:18s} refunds={n}")

    sweep = []
    for rate in (0.01, 0.05, 0.10, 0.20, 0.30):
        schedule = make_schedule(random.Random(seed), orders, rate)
        for design in DESIGNS:
            sweep.append(dict(fault_rate=rate, design=design, **trial(design, schedule)))
    print(f"\n{orders} orders per cell, seed {seed}")
    for r in sweep:
        print(r)

    for name, rows in (("scenarios.csv", single), ("sweep.csv", sweep)):
        with open(name, "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=rows[0].keys())
            w.writeheader()
            w.writerows(rows)


if __name__ == "__main__":
    main()
