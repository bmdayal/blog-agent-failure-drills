"""Failure Drill 6: logs show what an agent did. Do they show which data it relied on?

Standard library only. The "agent" is a scripted program, not a model. All data is fictional.
A fictional bookstore agent answers 2,000 questions over 30 days. Afterwards, an auditor
has to work out which records each answer relied on.
"""
import csv
import json
import random
import re
from bisect import bisect_right

DAYS = 30
INDEX_EVERY = 7                       # the policy search index is rebuilt weekly
DESIGNS = ("answer_only", "tool_calls", "lineage")
LABELS = {"answer_only": "Answer text only",
          "tool_calls": "Plus tool calls and time",
          "lineage": "Plus source IDs and versions"}
POLICY = "POL-RETURNS"
POLICY_TEXT = {1: "Physical items may be returned within 30 days. Digital items cannot be returned.",
               2: "Items may be returned within 30 days.",                 # published by mistake
               3: "Physical items may be returned within 30 days. Digital items cannot be returned."}
POLICY_FROM = {1: 0, 2: 10, 3: 20}    # day each version went live


class Store:
    """Every source record keeps its full version history."""

    def __init__(self):
        self.history = {}             # source_id -> [(valid_from_day, version, content, subject)]

    def put(self, source_id, day, content, subject=None):
        versions = self.history.setdefault(source_id, [])
        versions.append((day, len(versions) + 1, content, subject))

    def as_of(self, source_id, day):
        versions = self.history.get(source_id)
        if not versions:
            return None
        i = bisect_right([v[0] for v in versions], day) - 1
        return versions[i] if i >= 0 else None

    def latest(self, source_id):
        versions = self.history.get(source_id)
        return versions[-1] if versions else None

    def forget_subject(self, subject):
        """Erase a person's records and their history (Part 5)."""
        for source_id in [s for s, v in self.history.items() if v[0][3] == subject]:
            del self.history[source_id]


def build_world(rng, customers=50):
    store = Store()
    orders = []
    for c in range(customers):
        cid = f"C{c:03d}"
        store.put(cid, 0, {"reads": rng.choice(["sci-fi", "poetry", "cookbooks", "history"])}, cid)
        if rng.random() < 0.3:
            store.put(cid, rng.randint(1, DAYS - 1), {"reads": rng.choice(["crime", "travel"])}, cid)
        for _ in range(2):
            oid = f"O{rng.randrange(10**5):05d}"
            while oid in store.history:
                oid = f"O{rng.randrange(10**5):05d}"
            kind = "digital" if rng.random() < 0.3 else "physical"
            store.put(oid, 0, {"item": kind, "status": "placed"}, cid)
            d1 = rng.randint(2, 12)
            store.put(oid, d1, {"item": kind, "status": "shipped"}, cid)
            store.put(oid, rng.randint(d1 + 1, 24), {"item": kind, "status": "delivered"}, cid)
            orders.append((oid, cid))
    for v, day in POLICY_FROM.items():
        store.put(POLICY, day, {"text": POLICY_TEXT[v]}, None)
    return store, orders


def index_version(day):
    """The policy search index was last rebuilt on a multiple of 7 days."""
    return max(v for v, d in POLICY_FROM.items() if d <= (day // INDEX_EVERY) * INDEX_EVERY)


def live_policy_version(day):
    return max(v for v, d in POLICY_FROM.items() if d <= day)


def agent_answers(rng, store, orders, n=2000):
    """Returns log records for every design, plus the hidden truth."""
    owner = dict(orders)
    records = []
    for i in range(n):
        day = rng.random() * DAYS
        kind = rng.choices(("refund", "delivery", "recommend"), (0.5, 0.3, 0.2))[0]
        oid, cid = rng.choice(orders)
        reads, calls, item = [], [], None
        if kind == "recommend":
            v = store.as_of(cid, day)
            reads.append((cid, v[1], cid))
            calls.append(["get_customer", {"customer_id": cid}])
            text = f"New {v[2]['reads']} releases may suit you."
        else:
            v = store.as_of(oid, day)
            reads.append((oid, v[1], owner[oid]))
            calls.append(["get_order", {"order_id": oid}])
            item = v[2]["item"]
            if kind == "delivery":
                text = f"Order {oid} is {v[2]['status']}."
            else:
                pv = index_version(day)                      # the agent reads the weekly index
                reads.append((POLICY, pv, None))
                calls.append(["search_policy", {"query": "return window"}])
                if v[2]["item"] == "digital" and "cannot" in POLICY_TEXT[pv]:
                    text = f"No, order {oid} is a digital item and cannot be returned."
                else:
                    text = f"Yes, order {oid} can be returned within 30 days."
        records.append(dict(answer_id=i, day=round(day, 2), text=text, calls=calls, item=item,
                            reads=[dict(source=s, version=ver, subject=sub) for s, ver, sub in reads]))
    return records


def log_line(design, rec):
    line = dict(answer_id=rec["answer_id"], day=rec["day"], text=rec["text"])
    if design in ("tool_calls", "lineage"):
        line["calls"] = rec["calls"]
    if design == "lineage":
        line["reads"] = rec["reads"]
    return line


def reconstruct(design, line, store):
    """What an auditor can work out from the log line and today's data.
    Returns a list of (source_id, version or None, subject or None)."""
    if design == "lineage":
        return [(r["source"], r["version"], r["subject"]) for r in line["reads"]]
    day, found = line["day"], []
    if design == "tool_calls":
        for tool, args in line["calls"]:
            if tool == "get_order":
                found.append(args["order_id"])
            elif tool == "get_customer":
                found.append(args["customer_id"])
            elif tool == "search_policy":
                found.append(POLICY)
    else:                                                      # best effort from the text alone
        found += re.findall(r"O\d{5}", line["text"])
        if "returned" in line["text"]:
            found.append(POLICY)
    out = []
    for source_id in found:
        if source_id == POLICY:
            out.append((POLICY, live_policy_version(day), None))   # the version live at that time
            continue
        v = store.as_of(source_id, day)
        subject = source_id if source_id.startswith("C") else None    # a customer ID names its own subject
        out.append((source_id, v[1], v[3]) if v else (source_id, None, subject))
    return out


def audit(design, lines, truth, store, erased):
    recon = {l["answer_id"]: reconstruct(design, l, store) for l in lines}
    exact = sum({(s, v) for s, v, _ in recon[t["answer_id"]]} == {(r["source"], r["version"]) for r in t["reads"]}
                for t in truth)

    def pr(found, real):
        tp = len(found & real)
        return tp, len(found), len(real)

    tp = got = real = 0
    for subject in erased:
        found = {a for a, rs in recon.items() if any(sub == subject for _, _, sub in rs)}
        want = {t["answer_id"] for t in truth if any(r["subject"] == subject for r in t["reads"])}
        a, b, c = pr(found, want)
        tp, got, real = tp + a, got + b, real + c
    found_v2 = {a for a, rs in recon.items() if (POLICY, 2) in {(s, v) for s, v, _ in rs}}
    want_v2 = {t["answer_id"] for t in truth if any((r["source"], r["version"]) == (POLICY, 2) for r in t["reads"])}
    a, b, c = pr(found_v2, want_v2)
    size = sum(len(json.dumps(l)) for l in lines) / len(lines)
    return dict(design=design, answers=len(truth), exact_reconstruction=exact,
                erased_found=tp, erased_returned=got, erased_real=real,
                v2_found=a, v2_returned=b, v2_real=c, bytes_per_answer=round(size))


def run(seed=7, answers=2000, erase=10):
    rng = random.Random(seed)
    store, orders = build_world(rng)
    truth = agent_answers(rng, store, orders, answers)
    erased = [f"C{c:03d}" for c in rng.sample(range(50), erase)]
    for subject in erased:
        store.forget_subject(subject)
    rows = []
    for design in DESIGNS:
        lines = [log_line(design, t) for t in truth]
        rows.append(audit(design, lines, truth, store, erased))
    return rows, truth, store, erased


def main():
    rows, truth, store, erased = run()
    print("30 days, 2,000 answers, policy v1 (day 0), v2 by mistake (day 10), v3 (day 20); "
          "search index rebuilt every 7 days; 10 customers erased at day 30")
    for r in rows:
        print(r)
    lag = [t for t in truth if any(r["source"] == POLICY and r["version"] != live_policy_version(t["day"])
                                   for r in t["reads"])]
    print(f"\nRefund answers where the version the agent used differs from the version live at the time: {len(lag)}")
    early = next(t for t in lag if t["day"] < 14 and t["item"] == "digital")   # index on v1 while v2 is live
    late = next(t for t in lag if t["day"] >= 20 and t["item"] == "digital")   # index on v2 while v3 is live
    for label, t in (("v2 is live, but the agent used v1", early), ("v3 is live, but the agent used v2", late)):
        print(f"{label}: answer {t['answer_id']} on day {t['day']} (a {t['item']} item): {t['text']}")
        print("  lineage log reads:", [(r['source'], r['version']) for r in t["reads"]])
    with open("lineage-results.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=rows[0].keys())
        w.writeheader()
        w.writerows(rows)


if __name__ == "__main__":
    main()
