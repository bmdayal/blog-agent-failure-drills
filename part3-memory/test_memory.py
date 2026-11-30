import os
import tempfile
import threading
import unittest

import memory as m


class MemoryTests(unittest.TestCase):
    def result(self, design, scenario):
        charged, correct = m.one_run(design, scenario)
        return "held" if not charged else ("right" if correct == 25 else "wrong")

    def test_no_change_charges_the_quote(self):
        for design in m.DESIGNS:
            shop = m.Shop()
            shop.add("B")
            memory = shop.read("B", 0)
            self.assertEqual(memory.total, 25)
            self.assertTrue(m.act(design, shop, memory, 120, lambda: None)[0], design)

    def test_trusting_memory_charges_a_stale_total(self):
        for scenario in m.SCENARIOS:
            self.assertEqual(self.result("trust_memory", scenario), "wrong", scenario)

    def test_time_limit_misses_a_change_inside_the_limit(self):
        self.assertEqual(self.result("time_limit", "old_memory"), "held")
        self.assertEqual(self.result("time_limit", "fresh_memory"), "wrong")

    def test_recheck_misses_a_change_after_the_check(self):
        self.assertEqual(self.result("recheck_then_charge", "after_check"), "wrong")

    def test_price_version_misses_the_discount(self):
        self.assertEqual(self.result("check_price_version", "discount_ends"), "wrong")

    def test_all_versions_never_charges_a_stale_total(self):
        for scenario in m.SCENARIOS:
            self.assertEqual(self.result("check_all_versions", scenario), "held", scenario)
        for seed in (1, 2, 3):
            r = m.trial("check_all_versions", orders=2000, per_day=2.0, seed=seed)
            self.assertEqual(r["wrong_charges"], 0, seed)

    def test_description_edit_holds_a_correct_charge_unless_versions_ignore_it(self):
        for bump, expected in ((True, False), (False, True)):
            shop = m.Shop()
            shop.add("B")
            memory = shop.read("B", 0)
            shop.change("B", "blurb", "new words", bump_on_blurb=bump)
            self.assertEqual(shop.charge_if_unchanged(memory), expected, bump)

    def test_charge_races_with_a_discount_change(self):
        """Two connections: a charge is never written after the change that outdates it."""
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "shop.db")
            shop = m.Shop(path)
            with shop.db:
                shop.db.executescript("""
                    CREATE TABLE log (n INTEGER PRIMARY KEY AUTOINCREMENT, book TEXT, what TEXT);
                    CREATE TRIGGER c AFTER INSERT ON charges
                        BEGIN INSERT INTO log (book, what) VALUES (new.book, 'charge'); END;
                    CREATE TRIGGER d AFTER UPDATE ON discounts
                        BEGIN INSERT INTO log (book, what) VALUES (new.book, 'change'); END;
                """)
            for i in range(200):
                book = f"B{i}"
                shop.add(book)
                memory = shop.read(book, 0)
                gate = threading.Barrier(2)

                def run(action):
                    other = m.Shop(path)
                    gate.wait()
                    action(other)
                    other.db.close()

                threads = [threading.Thread(target=run, args=(a,)) for a in (
                    lambda s: s.charge_if_unchanged(memory),
                    lambda s: s.change(book, "discount", 0))]
                for t in threads:
                    t.start()
                for t in threads:
                    t.join()
                order = [r[0] for r in shop.db.execute(
                    "SELECT what FROM log WHERE book = ? ORDER BY n", (book,))]
                self.assertIn(order, (["charge", "change"], ["change"]), book)
            shop.db.close()


if __name__ == "__main__":
    unittest.main()
