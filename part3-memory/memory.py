"""Failure Drill 3: an agent acts on a remembered price that may have changed.

Standard library only. The "agent" is a scripted flow, not a model.
All data is fictional. The agent quotes a customer a total (book price minus
discount), saves it in memory, and charges it later.
"""
import csv
import random
import sqlite3
import weakref
from collections import deque
from dataclasses import dataclass

DAY = 24 * 60                       # minutes
TIME_LIMIT = 60                     # minutes a memory counts as fresh
DESIGNS = ("trust_memory", "time_limit", "recheck_then_charge",
           "check_price_version", "check_all_versions")
LABELS = {
    "trust_memory": "Trust memory",
    "time_limit": "Re-read after 1 hour",
    "recheck_then_charge": "Re-read, then charge",
    "check_price_version": "Charge checks price version",
    "check_all_versions": "Charge checks all versions",
}


@dataclass(frozen=True)
class Memory:
    """What the agent saved: the fact, and where it came from."""
    book: str
    total: int
    price_version: int
    discount_version: int
    saved_at: float


class Shop:
    """The system of record. Memory is only a copy of what is here."""

    def __init__(self, path=":memory:"):
        self.db = sqlite3.connect(path, timeout=10)
        weakref.finalize(self, self.db.close)
        with self.db:
            self.db.executescript("""
                CREATE TABLE IF NOT EXISTS books
                    (book TEXT PRIMARY KEY, price INTEGER, blurb TEXT, version INTEGER);
                CREATE TABLE IF NOT EXISTS discounts
                    (book TEXT PRIMARY KEY, amount INTEGER, version INTEGER);
                CREATE TABLE IF NOT EXISTS charges (book TEXT, amount INTEGER);
            """)

    def add(self, book, price=30, discount=5):
        with self.db:
            self.db.execute("INSERT INTO books VALUES (?, ?, 'A good book', 1)", (book, price))
            self.db.execute("INSERT INTO discounts VALUES (?, ?, 1)", (book, discount))

    def change(self, book, kind, value, bump_on_blurb=True):
        with self.db:
            if kind == "price":
                self.db.execute("UPDATE books SET price = ?, version = version + 1 "
                                "WHERE book = ?", (value, book))
            elif kind == "discount":
                self.db.execute("UPDATE discounts SET amount = ?, version = version + 1 "
                                "WHERE book = ?", (value, book))
            else:                   # a description edit: the price does not move
                self.db.execute("UPDATE books SET blurb = ?, version = version + ? "
                                "WHERE book = ?", (value, int(bump_on_blurb), book))

    def read(self, book, now):
        price, pv, discount, dv = self.db.execute(
            "SELECT b.price, b.version, d.amount, d.version FROM books b "
            "JOIN discounts d USING (book) WHERE book = ?", (book,)).fetchone()
        return Memory(book, price - discount, pv, dv, now)

    def charge(self, book, amount):
        """Charge without any condition."""
        with self.db:
            self.db.execute("INSERT INTO charges VALUES (?, ?)", (book, amount))
        return True

    def charge_if_unchanged(self, memory, check_discount=True):
        """Charge only if the records behind the memory still have the same versions.
        The check and the write are one statement."""
        sql = ("INSERT INTO charges SELECT ?, ? WHERE EXISTS "
               "(SELECT 1 FROM books WHERE book = ? AND version = ?)")
        args = [memory.book, memory.total, memory.book, memory.price_version]
        if check_discount:
            sql += (" AND EXISTS "
                    "(SELECT 1 FROM discounts WHERE book = ? AND version = ?)")
            args += [memory.book, memory.discount_version]
        with self.db:
            return self.db.execute(sql, args).rowcount == 1


def act(design, shop, memory, now, wait, time_limit=TIME_LIMIT):
    """Try to charge the quoted total.

    `wait(minutes)` is called between the agent's decision and its write; the
    shop may change during it. Returns (charged, reads)."""
    reads = 0
    stale = design == "recheck_then_charge" or (
        design == "time_limit" and now - memory.saved_at >= time_limit)
    if stale:
        reads = 1
        if shop.read(memory.book, now).total != memory.total:
            return False, reads     # go back to the customer with the new total
    wait()
    if design == "check_price_version":
        return shop.charge_if_unchanged(memory, check_discount=False), reads
    if design == "check_all_versions":
        return shop.charge_if_unchanged(memory), reads
    return shop.charge(memory.book, memory.total), reads


def one_run(design, scenario):
    """One change, at a chosen moment. Returns (charged, correct total at charge time)."""
    shop = Shop()
    shop.add("BOOK-1")
    memory = shop.read("BOOK-1", now=0)
    age, kind, during_wait = SCENARIOS[scenario]
    change = lambda: shop.change("BOOK-1", kind, 35 if kind == "price" else 0)
    if not during_wait:
        change()
    charged, _ = act(design, shop, memory, age, change if during_wait else lambda: None)
    return charged, shop.read("BOOK-1", age).total


# name: (memory age in minutes, what changes, does it change after the check?)
SCENARIOS = {
    "old_memory": (120, "price", False),
    "fresh_memory": (10, "price", False),
    "after_check": (120, "price", True),
    "discount_ends": (10, "discount", False),
}


def make_changes(rng, per_day, horizon):
    """Random changes between time 0 and `horizon`, as (time, kind, value)."""
    changes = []
    for kind, rate in (("price", per_day), ("discount", per_day), ("blurb", 0.5)):
        t = 0.0
        while rate:
            t += rng.expovariate(rate / DAY)
            if t > horizon:
                break
            changes.append((t, kind, None))
    changes.sort()
    price, discount, out = 30, 5, []
    for t, kind, _ in changes:
        if kind == "price":
            price = rng.choice([p for p in (30, 35, 40) if p != price])
            value = price
        elif kind == "discount":
            discount = 5 - discount             # on or off
            value = discount
        else:
            value = f"edit at {t:.0f}"
        out.append((t, kind, value))
    return out


def trial(design, orders=10_000, per_day=0.25, seed=7, time_limit=TIME_LIMIT,
          bump_on_blurb=True):
    shop = Shop()
    result = dict(orders=orders, right_charges=0, wrong_charges=0, held_back=0,
                  needless_holds=0, extra_reads=0)
    for i in range(orders):
        rng = random.Random(f"{seed}:{i}")      # same story for every design
        age = rng.uniform(0, DAY)
        gap = rng.uniform(0, 10)                # e.g. waiting for the customer's "yes"
        changes = make_changes(rng, per_day, age + gap)
        book = f"BOOK-{i:05d}"
        shop.add(book)
        memory = shop.read(book, now=0)

        pending = deque(changes)

        def advance(until):
            while pending and pending[0][0] <= until:
                _, kind, value = pending.popleft()
                shop.change(book, kind, value, bump_on_blurb)

        advance(age)
        charged, reads = act(design, shop, memory, age,
                             lambda: advance(age + gap), time_limit)
        advance(age + gap)      # designs that held back never called wait()
        still_right = shop.read(book, age + gap).total == memory.total
        result["extra_reads"] += reads
        if charged:
            result["right_charges" if still_right else "wrong_charges"] += 1
        else:
            result["held_back"] += 1
            result["needless_holds"] += still_right
    return result


def write_csv(name, rows):
    with open(name, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=rows[0].keys())
        w.writeheader()
        w.writerows(rows)


def main(orders=10_000, seed=7):
    single = []
    print("Scenario test: quoted $25, one change, then the agent tries to charge $25")
    for scenario in SCENARIOS:
        for design in DESIGNS:
            charged, correct = one_run(design, scenario)
            result = "held back" if not charged else (
                "right charge" if correct == 25 else "wrong charge")
            single.append(dict(scenario=scenario, design=design, charged=int(charged),
                               correct_total=correct, result=result))
            print(f"  {scenario:14s} {design:20s} {result}")

    sweep = []
    for per_day in (0.05, 0.10, 0.25, 0.50, 1.00):
        for design in DESIGNS:
            sweep.append(dict(changes_per_day=per_day, design=design,
                              **trial(design, orders, per_day, seed)))
    print(f"\n{orders} orders per cell, seed {seed}")
    for r in sweep:
        print(r)

    limits = []
    print("\nTime limit trade-off (0.25 price and discount changes per day)")
    for limit in (1, 15, 60, 240, 720, 1440):
        limits.append(dict(time_limit_minutes=limit,
                           **trial("time_limit", orders, 0.25, seed, limit)))
        print(limits[-1])

    print("\nVersion moves only when the price moves (0.25 changes per day)")
    for design in ("check_price_version", "check_all_versions"):
        print(design, trial(design, orders, 0.25, seed, bump_on_blurb=False))

    write_csv("memory-scenarios.csv", single)
    write_csv("memory-sweep.csv", sweep)
    write_csv("memory-timelimit.csv", limits)


if __name__ == "__main__":
    main()
