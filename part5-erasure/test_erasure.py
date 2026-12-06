import os
import tempfile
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

    def left_in_files(self, case):
        found, queries_see = e.file_residue(case)
        self.assertEqual(queries_see, [], case)              # SQL shows nothing in every case
        return sum(found.values())

    def test_deleted_text_stays_in_the_file_when_secure_delete_is_off(self):
        self.assertGreater(self.left_in_files("secure_delete off"), 0)

    def test_secure_delete_before_deleting_or_vacuum_clears_the_file(self):
        self.assertEqual(self.left_in_files("secure_delete on from the start"), 0)
        self.assertEqual(self.left_in_files("off, then VACUUM"), 0)

    def test_turning_secure_delete_on_afterwards_is_too_late(self):
        self.assertGreater(self.left_in_files("off, turned on only after erasing"), 0)

    def test_write_ahead_log_keeps_text_until_truncated(self):
        self.assertGreater(self.left_in_files("WAL mode, secure_delete on"), 0)
        self.assertEqual(self.left_in_files("WAL mode, on, then checkpoint (TRUNCATE)"), 0)

    def test_erase_leaves_the_files_clean(self):
        for case in ("secure_delete off", "WAL mode, secure_delete on"):
            found, queries_see = e.file_residue(case, clean_files=True)
            self.assertEqual((sum(found.values()), queries_see), (0, []), case)

    def test_cleanup_also_removes_text_freed_before_the_request(self):
        for pragmas in ([e.OFF], [e.OFF, e.WAL]):
            with tempfile.TemporaryDirectory() as folder:
                w = e.World(os.path.join(folder, "w.db"), pragmas)
                for _ in range(3):
                    w.make_index()                 # earlier rebuilds leave old copies behind
                    w.build_summary()
                e.erase(w, "delete_by_id_and_tombstone")
                data = b""
                for name in os.listdir(folder):
                    with open(os.path.join(folder, name), "rb") as f:
                        data += f.read()
                for needle in e.FILE_NEEDLES:
                    self.assertNotIn(needle.encode(), data, (pragmas, needle))
                w.db.close()

    def test_a_blocked_log_cleanup_is_reported(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "w.db")
            w = e.World(path, [e.WAL, "PRAGMA busy_timeout=100"])
            reader = e.sqlite3.connect(path)
            reader.execute("BEGIN")
            reader.execute("SELECT * FROM customers").fetchall()      # holds an old view open
            with self.assertRaises((RuntimeError, e.sqlite3.OperationalError)):
                e.erase(w, "delete_by_id_and_tombstone")
            reader.rollback()
            e.erase(w, "delete_by_id_and_tombstone")                  # safe to run again
            reader.close()
            w.db.close()


if __name__ == "__main__":
    unittest.main()
