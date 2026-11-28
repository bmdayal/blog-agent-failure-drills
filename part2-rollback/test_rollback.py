import os
import tempfile
import threading
import unittest

import rollback as rb


class RollbackTests(unittest.TestCase):
    def test_no_failure_completes_every_design(self):
        for design in rb.DESIGNS:
            services = rb.one_run(design, "label", None)
            self.assertEqual(services.outcome("ORDER-1"), "completed", design)

    def test_step_three_failures(self):
        left = lambda d, f: rb.one_run(d, "label", f).left_behind("ORDER-1")
        self.assertEqual(left("stop_on_error", "refused"), ["hold", "charge"])
        self.assertEqual(left("memory_undo", "lost_reply"), ["label"])
        self.assertEqual(left("saved_journal", "slow"), ["label"])
        for fault in rb.FAULTS:
            self.assertEqual(left("journal_and_close", fault), [], fault)

    def test_refund_leaves_history_not_original_state(self):
        services = rb.one_run("journal_and_close", "label", "refused")
        self.assertEqual(services.count("ORDER-1", "charge", "do"), 1)
        self.assertEqual(services.count("ORDER-1", "charge", "undo"), 1)

    def test_closed_id_refuses_late_request(self):
        services = rb.Services()
        self.assertEqual(services.close("ORDER-1", "label"), "undone")
        services.do("ORDER-1", "label")
        self.assertFalse(services.happened("ORDER-1", "label"))

    def test_sent_email_keeps_the_order(self):
        services = rb.one_run("journal_and_close", "email", "lost_reply")
        self.assertEqual(services.outcome("ORDER-1"), "completed")

    def test_undo_needs_a_key(self):
        self.assertEqual(rb.double_refund(keyed=False), 2)
        self.assertEqual(rb.double_refund(keyed=True), 1)

    def test_closing_design_never_leaves_silent_half_done_orders(self):
        for seed in (1, 2, 3):
            r = rb.trial("journal_and_close", 2000, 0.30, 0.01, seed)
            self.assertEqual(r["half_done"], r["half_done_flagged"], seed)

    def test_real_process_kill(self):
        code, before, after = rb.real_crash("journal_and_close")
        self.assertEqual((code, before, after), (9, ["hold", "charge", "label"], []))

    def test_close_races_with_late_request(self):
        """Two connections: whichever wins, the step is never left in place."""
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "s.db")
            rb.Services(path).db.close()
            for i in range(200):
                order = f"ORDER-{i}"
                gate = threading.Barrier(2)

                def run(method):
                    services = rb.Services(path)
                    gate.wait()
                    getattr(services, method)(order, "label")
                    services.db.close()

                threads = [threading.Thread(target=run, args=(m,)) for m in ("do", "close")]
                for t in threads:
                    t.start()
                for t in threads:
                    t.join()
                check = rb.Services(path)
                self.assertEqual(check.left_behind(order), [], order)
                check.db.close()


if __name__ == "__main__":
    unittest.main()
