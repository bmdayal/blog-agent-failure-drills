import unittest

import erasure as e


class ErasureTests(unittest.TestCase):
    def result(self, design):
        return e.run(design)

    def test_before_any_erasure_the_agent_answers_from_her_data(self):
        self.assertEqual(self.result("source_only")["leaks_before_erasure"], 3)

    def test_deleting_only_the_source_row_leaves_every_copy(self):
        r = self.result("source_only")
        self.assertEqual(r["holding_stores"], "index; memory; cache; summary; log; backup")
        self.assertEqual(r["questions_leaking"], 3)

    def test_rebuilding_the_index_does_not_reach_the_other_copies(self):
        r = self.result("source_and_reindex")
        self.assertEqual(r["holding_stores"], "memory; cache; summary; log; backup")

    def test_scrubbing_the_name_misses_text_that_does_not_use_it(self):
        w = e.World()
        e.erase(w, "scrub_by_name")
        self.assertIn("Elm Street", w.ask(e.QUESTIONS[1]))             # cached answer
        self.assertIn("1001", " ".join(t for (t,) in w.db.execute("SELECT text FROM log")))
        self.assertEqual(w.ask(e.QUESTIONS[0]), "No record found.")    # the name itself is gone

    def test_deleting_by_source_id_clears_everything_except_the_backup_file(self):
        for design in ("delete_by_id", "delete_by_id_and_tombstone"):
            r = self.result(design)
            self.assertEqual(r["holding_stores"], "backup", design)
            self.assertEqual(r["questions_leaking"], 0, design)

    def test_summary_is_rebuilt_not_edited(self):
        w = e.World()
        e.erase(w, "delete_by_id")
        text = w.db.execute("SELECT text FROM summary").fetchone()[0]
        self.assertNotIn("Ana", text)
        self.assertIn("Cara Diaz", text)
        self.assertIn("Ben Carter", text)

    def test_nightly_sync_and_restore_bring_her_back_without_a_tombstone(self):
        r = self.result("delete_by_id")
        self.assertEqual((r["back_after_sync"], r["back_after_restore"]), (1, 1))

    def test_a_tombstone_stops_the_sync_and_the_restore(self):
        r = self.result("delete_by_id_and_tombstone")
        self.assertEqual((r["back_after_sync"], r["back_after_restore"]), (0, 0))

    def test_other_customers_are_not_harmed(self):
        for design in e.DESIGNS:
            self.assertEqual(self.result(design)["others_still_answered"], 1, design)
            w = e.World()
            e.erase(w, design)
            self.assertIn("Cara Diaz", w.db.execute("SELECT text FROM summary").fetchone()[0], design)


if __name__ == "__main__":
    unittest.main()
