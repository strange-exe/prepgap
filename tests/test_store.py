import os
import tempfile
import unittest

import support
from prepgap.store import Store


class StoreTest(unittest.TestCase):
    def setUp(self):
        self.s = support.new_store(self)

    def test_profile_roundtrip_and_overwrite(self):
        self.assertIsNone(self.s.get_profile("u"))
        self.s.save_profile("u", {"role": "backend", "weeks": 8, "companies": {"X": ["Graph"]}})
        self.s.save_profile("u", {"role": "backend", "weeks": 4, "companies": {}})
        self.assertEqual(self.s.get_profile("u")["weeks"], 4)
        self.assertIsNone(self.s.get_profile("other"))

    def test_update_profile_creates_then_changes_one_row(self):
        seen = []

        def first(stored):
            seen.append(stored)
            return {"role": "backend"}
        self.assertEqual(self.s.update_profile("u", first), {"role": "backend"})
        self.assertEqual(self.s.update_profile("u", lambda stored: {**stored, "weeks": 4}),
                         {"role": "backend", "weeks": 4})
        self.assertEqual(seen, [{}])                                 # no row yet: the change starts from {}
        self.assertEqual(self.s.get_profile("u"), {"role": "backend", "weeks": 4})
        self.assertIsNone(self.s.get_profile("other"))
        self.assertEqual(self.s._read("SELECT COUNT(*) FROM profile", ()), [(1,)])

    def test_update_profile_stores_nothing_when_the_change_refuses(self):
        self.s.save_profile("u", {"role": "backend"})

        def refuse(stored):
            raise ValueError("no")
        with self.assertRaises(ValueError):
            self.s.update_profile("u", refuse)
        with self.assertRaises(ValueError):
            self.s.update_profile("new", refuse)
        self.assertEqual(self.s.get_profile("u"), {"role": "backend"})
        self.assertIsNone(self.s.get_profile("new"))

    def test_update_profile_loses_no_write_when_two_arrive_together(self):
        import threading
        import time
        self.s.save_profile("u", {"targets": {}})
        n = 8
        start = threading.Barrier(n)
        errors = []

        def add(i):
            def change(stored):
                time.sleep(0.01)             # widen the gap between the read and the write
                return {"targets": {**stored["targets"], f"T{i}": i}}
            try:
                start.wait(timeout=10)
                self.s.update_profile("u", change)
            except Exception as e:           # surfaced below: a thread's exception is otherwise lost
                errors.append(e)
        threads = [threading.Thread(target=add, args=(i,)) for i in range(n)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=30)
        self.assertEqual(errors, [])
        self.assertEqual(self.s.get_profile("u")["targets"], {f"T{i}": i for i in range(n)})

    def test_skills_latest_wins_and_history_kept(self):
        self.assertEqual(self.s.get_skills("u"), ({}, None))
        self.s.save_skills("u", {"Array": 10}, {"Easy": 8, "Medium": 2, "Hard": 0})
        self.s.save_skills("u", {"Array": 12}, None)
        self.assertEqual(self.s.get_skills("u"), ({"Array": 12}, None))
        hist = self.s.skills_history("u")
        self.assertEqual([h["solved"]["Array"] for h in hist], [10, 12])
        self.assertEqual(hist[0]["difficulty"]["Easy"], 8)

    def test_progress_and_max_hint(self):
        self.s.set_progress("u", "two-sum", "attempting")
        self.s.log_hint("u", "two-sum", 3)
        self.s.log_hint("u", "two-sum", 1)  # re-opening a shallower hint must not lower the max
        self.s.set_progress("u", "two-sum", "solved")  # status change must not erase hint history
        p = self.s.progress("u")
        self.assertEqual(p["two-sum"]["status"], "solved")
        self.assertEqual(p["two-sum"]["max_hint"], 3)
        self.assertTrue(p["two-sum"]["updated"])

    def test_no_hint_is_zero_and_hint_only_is_attempting(self):
        self.s.set_progress("u", "a", "todo")
        self.s.log_hint("u", "b", 2)
        p = self.s.progress("u")
        self.assertEqual(p["a"]["max_hint"], 0)
        self.assertEqual((p["b"]["status"], p["b"]["max_hint"]), ("attempting", 2))

    def test_validation(self):
        with self.assertRaises(ValueError):
            self.s.set_progress("u", "a", "done")
        for bad in (0, 4):
            with self.assertRaises(ValueError):
                self.s.log_hint("u", "a", bad)
        self.assertEqual(self.s.progress("u"), {})

    def test_users_are_isolated(self):
        self.s.set_progress("u1", "a", "solved")
        self.s.set_cf_handle("u1", "tourist")
        self.assertEqual(self.s.progress("u2"), {})
        self.assertIsNone(self.s.get_cf_handle("u2"))
        self.s.set_cf_handle("u1", "other")
        self.assertEqual(self.s.get_cf_handle("u1"), "other")

    @unittest.skipIf(support.PG_URL, "about SQLite files")
    def test_file_db_persists_across_instances(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "p.db")
            a = Store(path)
            a.set_progress("u", "a", "solved")
            a.close()
            b = Store(path)
            self.addCleanup(b.close)
            self.assertEqual(b.progress("u")["a"]["status"], "solved")

    def test_skills_history_is_capped_per_user(self):
        from unittest import mock
        from prepgap import store
        with mock.patch.object(store, "MAX_SNAPSHOTS", 3):
            for i in range(5):
                self.s.save_skills("u", {"Array": i})
            self.s.save_skills("other", {"Array": 99})
        self.assertEqual([h["solved"]["Array"] for h in self.s.skills_history("u")], [2, 3, 4])
        self.assertEqual(len(self.s.skills_history("other")), 1)   # another user's rows untouched

    def test_skills_history_limit_keeps_the_newest_oldest_first(self):
        for i in range(5):
            self.s.save_skills("u", {"Array": i})
        self.s.save_skills("other", {"Array": 99})
        self.assertEqual([h["solved"]["Array"] for h in self.s.skills_history("u", limit=2)], [3, 4])
        self.assertEqual([h["solved"]["Array"] for h in self.s.skills_history("u")], [0, 1, 2, 3, 4])
        self.assertEqual(self.s.skills_history("nobody"), [])

    def test_skills_history_follows_insertion_order_when_the_clock_does_not(self):
        from unittest import mock
        from prepgap import store
        # Two saves in one second, and a clock that steps back: the id decides.
        for i, ts in enumerate(["2026-12-02T10:00:00+00:00", "2026-12-02T10:00:00+00:00", "2026-12-01T09:00:00+00:00"]):
            with mock.patch.object(store, "_now", return_value=ts):
                self.s.save_skills("u", {"Array": i})
        self.assertEqual([h["solved"]["Array"] for h in self.s.skills_history("u")], [0, 1, 2])


if __name__ == "__main__":
    unittest.main()
