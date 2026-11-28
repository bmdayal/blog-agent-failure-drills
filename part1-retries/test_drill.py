import random
import sqlite3
import tempfile
import threading
import unittest
from pathlib import Path

import drill


class DrillTests(unittest.TestCase):
    def run_one(self, design, fault):
        s = drill.RefundService()
        drill.run_order(s, design, "O1", [fault, None, None, None])
        return s.count("O1")

    def test_blind_retry_duplicates_after_lost_reply(self):
        self.assertEqual(self.run_one("blind_retry", "lost_reply"), 2)

    def test_status_check_handles_lost_reply_but_not_slow_commit(self):
        self.assertEqual(self.run_one("check_then_retry", "lost_reply"), 1)
        self.assertEqual(self.run_one("check_then_retry", "slow"), 2)

    def test_stable_key_never_duplicates(self):
        for seed in range(20):
            schedule = drill.make_schedule(random.Random(seed), 500, 0.5)
            self.assertEqual(drill.trial("stable_key", schedule)["duplicated"], 0)

    def test_stable_key_cannot_guarantee_a_refund(self):
        s = drill.RefundService()
        self.assertFalse(drill.run_order(s, "stable_key", "O1", ["lost_request"] * 4))
        self.assertEqual(s.count("O1"), 0)

    def test_key_reused_with_other_amount_is_rejected(self):
        s = drill.RefundService()
        s.refund("O1", 25, "k")
        self.assertTrue(s.refund("O1", 90, "k").startswith("rejected"))

    def test_unique_constraint_holds_across_concurrent_connections(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "r.db"
            db = sqlite3.connect(path)
            db.execute("CREATE TABLE refunds (op_key TEXT UNIQUE)")
            db.commit()
            gate = threading.Barrier(20)

            def worker():
                c = sqlite3.connect(path, timeout=30)
                gate.wait()
                try:
                    with c:
                        c.execute("INSERT INTO refunds VALUES ('refund:O1')")
                except sqlite3.IntegrityError:
                    pass
                c.close()

            threads = [threading.Thread(target=worker) for _ in range(20)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
            self.assertEqual(db.execute("SELECT COUNT(*) FROM refunds").fetchone()[0], 1)
            db.close()


if __name__ == "__main__":
    unittest.main()
