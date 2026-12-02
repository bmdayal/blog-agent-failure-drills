import json
import unittest

import lineage as lg


class LineageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows, cls.truth, cls.store, cls.erased = lg.run()
        cls.by = {r["design"]: r for r in cls.rows}

    def test_lineage_reconstructs_every_answer(self):
        self.assertEqual(self.by["lineage"]["exact_reconstruction"], 2000)

    def test_timestamps_alone_miss_what_the_index_served(self):
        self.assertLess(self.by["tool_calls"]["exact_reconstruction"], 2000)
        self.assertLess(self.by["answer_only"]["exact_reconstruction"],
                        self.by["tool_calls"]["exact_reconstruction"])

    def test_index_lag_makes_used_version_differ_from_live_version(self):
        self.assertEqual(lg.index_version(11), 1)
        self.assertEqual(lg.live_policy_version(11), 2)
        self.assertEqual(lg.index_version(20.5), 2)
        self.assertEqual(lg.live_policy_version(20.5), 3)

    def test_impact_of_the_bad_policy_version(self):
        lin, calls = self.by["lineage"], self.by["tool_calls"]
        self.assertEqual((lin["v2_found"], lin["v2_returned"]), (lin["v2_real"], lin["v2_real"]))
        self.assertLess(calls["v2_found"], calls["v2_real"])          # misses answers
        self.assertGreater(calls["v2_returned"], calls["v2_found"])   # and flags others wrongly

    def test_after_erasure_only_lineage_finds_the_persons_answers(self):
        lin = self.by["lineage"]
        self.assertEqual((lin["erased_found"], lin["erased_returned"]), (lin["erased_real"], lin["erased_real"]))
        self.assertLess(self.by["tool_calls"]["erased_found"], lin["erased_real"])
        self.assertEqual(self.by["answer_only"]["erased_found"], 0)

    def test_erasure_removes_records_and_their_history(self):
        subject = self.erased[0]
        self.assertIsNone(self.store.latest(subject))

    def test_lineage_lines_hold_ids_not_personal_text(self):
        line = lg.log_line("lineage", self.truth[0])
        self.assertEqual(set(line), {"answer_id", "day", "text", "calls", "reads"})
        for read in line["reads"]:
            self.assertEqual(set(read), {"source", "version", "subject"})

    def test_extra_logging_is_small(self):
        self.assertLess(self.by["lineage"]["bytes_per_answer"], 400)

    def test_log_lines_are_valid_json(self):
        for design in lg.DESIGNS:
            json.dumps(lg.log_line(design, self.truth[0]))

    def test_same_seed_same_result(self):
        again, *_ = lg.run()
        self.assertEqual(again, self.rows)


if __name__ == "__main__":
    unittest.main()
