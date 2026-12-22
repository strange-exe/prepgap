"""history.timeline: pure, so no database and no HTTP here."""
import unittest
from unittest import mock

from prepgap import history
from prepgap.history import timeline
from prepgap.report import gaps

GOAL = {"Array": (3, 10), "Graph": (5, 15), "Trie": (2, 4)}   # topic -> (weight, target); total 29


def snap(day, solved, clock="10:00:00", difficulty=None):
    return {"ts": f"{day}T{clock}+00:00", "solved": solved, "difficulty": difficulty}


class TimelineTest(unittest.TestCase):
    def test_no_snapshot_is_an_empty_timeline(self):
        t = timeline([], GOAL)
        self.assertEqual((t["points"], t["change"], t["topics"], t["topics_more"]), ([], None, [], 0))
        self.assertEqual((t["goal_topics"], t["target_total"], t["snapshots"], t["days"], t["truncated"]),
                         (3, 29, 0, 0, False))
        self.assertEqual((t["scored_against"], t["max_points"]), ("current-goal", history.MAX_POINTS))

    def test_one_snapshot_is_one_point_and_no_change(self):
        t = timeline([snap("2026-12-01", {"Array": 12, "Graph": 4, "Math": 7},
                           difficulty={"Easy": 5, "Medium": 4, "Hard": 1})], GOAL)
        self.assertEqual(t["points"], [{
            "day": "2026-12-01", "ts": "2026-12-01T10:00:00+00:00", "pastes": 1,
            "covered": 14,                 # min(12, 10) + min(4, 15) + 0
            "topics_met": 1, "topics_zero": 1, "missing_goal_topics": 1,
            "tag_counts": 23, "problems": 10}])
        self.assertIsNone(t["change"])
        self.assertEqual(t["topics"], [])

    def test_the_last_paste_of_a_day_stands_for_that_day(self):
        # A paste with a typo, corrected five minutes later: one point, no dip.
        t = timeline([snap("2026-12-01", {"Array": 1}, "10:00:00"),
                      snap("2026-12-01", {"Array": 8}, "10:05:00")], GOAL)
        self.assertEqual(len(t["points"]), 1)
        p = t["points"][0]
        self.assertEqual((p["covered"], p["pastes"], p["ts"]), (8, 2, "2026-12-01T10:05:00+00:00"))
        self.assertEqual((t["snapshots"], t["days"]), (2, 1))
        self.assertIsNone(t["change"])           # one day is not a trend

    def test_points_are_scored_like_the_report_and_ordered_by_day(self):
        a, b = {"Array": 4, "Graph": 0, "Trie": 1}, {"Array": 9, "Graph": 6, "Trie": 1}
        t = timeline([snap("2026-12-01", a), snap("2026-12-08", b)], GOAL)
        self.assertEqual([p["day"] for p in t["points"]], ["2026-12-01", "2026-12-08"])
        for point, solved in zip(t["points"], (a, b)):
            self.assertEqual(point["covered"], sum(min(r["solved"], r["target"]) for r in gaps(solved, GOAL)))
            self.assertIsNone(point["problems"])     # no difficulty split stored: unknown, not 0
        self.assertEqual((t["change"]["from"], t["change"]["to"], t["change"]["days"]), ("2026-12-01", "2026-12-08", 7))
        self.assertEqual(t["change"]["covered"], 11)

    def test_the_change_splits_into_three_parts_that_add_up(self):
        first = {"Array": 8, "Graph": 2, "Trie": 0, "Math": 10}
        last = {"Array": 14, "Graph": 7, "Trie": 0, "Math": 13, "Sorting": 2}
        c = timeline([snap("2026-12-01", first), snap("2026-12-03", last)], GOAL)["change"]
        # Array 8 -> 14 against 10: 2 close the gap, 4 go past the target. Graph: 5 close it.
        self.assertEqual((c["closing"], c["past_target"], c["off_goal"]), (7, 4, 5))
        self.assertEqual(c["closing"] + c["past_target"] + c["off_goal"], c["tag_counts"])
        self.assertEqual(c["tag_counts"], sum(last.values()) - sum(first.values()))
        self.assertEqual(c["covered"], c["closing"])
        self.assertTrue(c["comparable"])

    def test_a_topic_that_appears_only_later_makes_the_change_not_comparable(self):
        t = timeline([snap("2026-12-01", {"Array": 5}), snap("2026-12-02", {"Array": 5, "Graph": 9})], GOAL)
        self.assertFalse(t["change"]["comparable"])
        self.assertEqual([p["missing_goal_topics"] for p in t["points"]], [2, 1])
        graph = t["topics"][0]
        self.assertEqual((graph["topic"], graph["in_first_paste"], graph["in_last_paste"]), ("Graph", False, True))

    def test_a_decrease_is_reported_as_it_is(self):
        # A shorter paste (a collapsed "Show more"): the count goes down and the page can say why.
        t = timeline([snap("2026-12-01", {"Array": 9, "Graph": 6}), snap("2026-12-02", {"Array": 9})], GOAL)
        self.assertEqual((t["change"]["covered"], t["change"]["tag_counts"], t["change"]["comparable"]), (-6, -6, False))
        self.assertEqual([(m["topic"], m["delta"], m["closed"]) for m in t["topics"]], [("Graph", -6, -6)])

    def test_moved_topics_carry_one_count_per_point_and_the_largest_closing_first(self):
        t = timeline([snap("2026-12-01", {"Array": 2, "Graph": 0, "Trie": 9}),
                      snap("2026-12-05", {"Array": 3, "Graph": 4, "Trie": 9}),
                      snap("2026-12-09", {"Array": 5, "Graph": 9, "Trie": 12})], GOAL)
        self.assertEqual([m["topic"] for m in t["topics"]], ["Graph", "Array", "Trie"])
        for m in t["topics"]:
            self.assertEqual(len(m["counts"]), len(t["points"]))
        graph, _, trie = t["topics"]
        self.assertEqual(graph, {"topic": "Graph", "weight": 5, "target": 15, "first": 0, "last": 9, "delta": 9,
                                 "closed": 9, "in_first_paste": True, "in_last_paste": True, "counts": [0, 4, 9]})
        self.assertEqual((trie["delta"], trie["closed"]), (3, 0))    # already past its target: nothing closed

    def test_a_topic_that_ends_where_it_began_is_not_listed(self):
        t = timeline([snap("2026-12-01", {"Array": 5}), snap("2026-12-02", {"Array": 7}),
                      snap("2026-12-03", {"Array": 5})], GOAL)
        self.assertEqual(t["topics"], [])
        self.assertEqual(t["change"]["covered"], 0)

    def test_only_the_newest_days_are_returned(self):
        snaps = [snap(f"2026-{1 + i // 28:02d}-{1 + i % 28:02d}", {"Array": i}) for i in range(6)]
        with mock.patch.object(history, "MAX_POINTS", 4):
            t = timeline(snaps, GOAL)
            self.assertEqual(t["max_points"], 4)
        self.assertEqual([p["covered"] for p in t["points"]], [2, 3, 4, 5])
        self.assertEqual((t["truncated"], t["days"], t["snapshots"]), (True, 4, 6))
        self.assertEqual(t["change"]["from"], t["points"][0]["day"])   # "first" is the first RETURNED point
        self.assertEqual(len(t["topics"][0]["counts"]), 4)
        self.assertFalse(timeline(snaps[:4], GOAL)["truncated"])

    def test_moved_topics_are_capped_and_the_rest_counted(self):
        goal = {f"T{i:02d}": (1, 50) for i in range(7)}
        first, last = {t: 0 for t in goal}, {t: i + 1 for i, t in enumerate(goal)}
        with mock.patch.object(history, "MAX_MOVED", 3):
            t = timeline([snap("2026-12-01", first), snap("2026-12-02", last)], goal)
        self.assertEqual([m["topic"] for m in t["topics"]], ["T06", "T05", "T04"])
        self.assertEqual(t["topics_more"], 4)

    def test_every_point_uses_the_goal_it_is_given(self):
        snaps = [snap("2026-12-01", {"Array": 4}), snap("2026-12-02", {"Array": 30})]
        small = timeline(snaps, {"Array": (3, 10)})
        large = timeline(snaps, {"Array": (3, 40)})
        self.assertEqual(([p["covered"] for p in small["points"]], small["target_total"]), ([4, 10], 10))
        self.assertEqual(([p["covered"] for p in large["points"]], large["target_total"]), ([4, 30], 40))

    def test_an_absurd_stored_count_does_not_break_the_timeline(self):
        # Rows saved before the importer bounded counts can hold integers no float can.
        huge = 10 ** 400
        t = timeline([snap("2026-12-01", {"Array": 1}), snap("2026-12-02", {"Array": huge})], GOAL)
        self.assertEqual(t["points"][1]["covered"], 10)
        self.assertEqual(t["change"]["past_target"], huge - 1 - 9)

    def test_a_timestamp_that_is_not_a_date_gives_no_day_count(self):
        t = timeline([{"ts": "garbage-01", "solved": {"Array": 1}, "difficulty": None},
                      {"ts": "garbage-02", "solved": {"Array": 2}, "difficulty": None}], GOAL)
        self.assertIsNone(t["change"]["days"])

    def test_the_input_is_not_changed(self):
        snaps = [snap("2026-12-01", {"Array": 1}), snap("2026-12-02", {"Array": 2})]
        before = repr(snaps)
        timeline(snaps, GOAL)
        self.assertEqual(repr(snaps), before)


if __name__ == "__main__":
    unittest.main()
