"""Tests for the pure (no-network) parts of prepgap.cf.

Fixtures are hand-built dicts shaped like the real user.status API response,
trimmed to the fields the code reads.
"""
import unittest
from unittest import mock

from prepgap import cf

_next_id = iter(range(1, 10_000))


def sub(contest, index, verdict, t, rating=None, tags=(), name=None):
    """One submission. contest=None imitates the acmsguru archive (no contestId)."""
    problem = {"index": index, "name": name or f"p{contest}{index}", "tags": list(tags)}
    s = {"id": next(_next_id), "creationTimeSeconds": t, "problem": problem, "verdict": verdict}
    if contest is None:
        problem["problemsetName"] = "acmsguru"
    else:
        problem["contestId"] = s["contestId"] = contest
    if rating is not None:
        problem["rating"] = rating
    return s


# Listed NEWEST FIRST on purpose, like the real API, to prove we sort by time.
SUBS = [
    sub(None, "100", "OK", 90, tags=["math"]),                           # no contestId, no rating
    sub(5, "E", "WRONG_ANSWER", 80, 1900, ["dp"]),                       # never solved
    sub(4, "D", "OK", 70, tags=["greedy"]),                              # solved, unrated
    sub(3, "C", "OK", 60, 1500, ["dp", "greedy"]),                       # CE first: still first try
    sub(3, "C", "COMPILATION_ERROR", 50, 1500, ["dp", "greedy"]),
    sub(2, "B", "OK", 40, 1200, ["dp"]),                                 # solved on 2nd attempt
    sub(2, "B", "TIME_LIMIT_EXCEEDED", 30, 1200, ["dp"]),
    sub(1, "A", "WRONG_ANSWER", 20, 800, ["greedy", "math"]),            # WA after OK changes nothing
    sub(1, "A", "OK", 10, 800, ["greedy", "math"]),                      # first try
]


class TagStats(unittest.TestCase):
    def setUp(self):
        self.stats = cf.tag_stats(SUBS)

    def test_counts_problems_not_submissions(self):
        self.assertEqual(self.stats["dp"]["attempted"], 3)   # 2/B, 3/C, 5/E
        self.assertEqual(self.stats["dp"]["solved"], 2)
        self.assertEqual(self.stats["greedy"]["attempted"], 3)
        self.assertEqual(self.stats["greedy"]["solved"], 3)

    def test_first_try_uses_earliest_real_submission(self):
        self.assertEqual(self.stats["dp"]["first_try"], 1)       # 3/C only
        self.assertEqual(self.stats["greedy"]["first_try"], 3)   # 1/A, 3/C, 4/D
        self.assertEqual(self.stats["math"]["first_try"], 2)

    def test_ratings_ignore_unrated_and_unsolved(self):
        self.assertEqual(self.stats["dp"]["avg_solved_rating"], 1350.0)   # 1900 is unsolved
        self.assertEqual(self.stats["dp"]["max_solved_rating"], 1500)
        self.assertEqual(self.stats["greedy"]["avg_solved_rating"], 1150.0)  # 4/D unrated
        self.assertEqual(self.stats["math"]["max_solved_rating"], 800)

    def test_tag_with_no_rated_solves_gives_none(self):
        st = cf.tag_stats([sub(9, "A", "WRONG_ANSWER", 1, 1000, ["geometry"])])["geometry"]
        self.assertEqual((st["attempted"], st["solved"], st["first_try"]), (1, 0, 0))
        self.assertIsNone(st["avg_solved_rating"])
        self.assertIsNone(st["max_solved_rating"])

    def test_empty_and_unjudged(self):
        self.assertEqual(cf.tag_stats([]), {})
        pending = {"id": 1, "contestId": 1, "creationTimeSeconds": 1,
                   "problem": {"contestId": 1, "index": "A", "name": "x", "tags": ["dp"]}}
        self.assertEqual(cf.tag_stats([pending]), {})   # no verdict yet: not an attempt


class Level(unittest.TestCase):
    def test_median_of_solved_rated(self):
        self.assertEqual(cf.level(SUBS), 1200)   # solved ratings 800, 1200, 1500

    def test_default_and_rounding(self):
        self.assertEqual(cf.level([]), 800)
        self.assertEqual(cf.level([sub(5, "E", "WRONG_ANSWER", 1, 1900)]), 800)
        two = [sub(1, "A", "OK", 1, 800), sub(2, "A", "OK", 2, 900)]
        self.assertEqual(cf.level(two), 900)     # median 850 rounds half up


class WeakTags(unittest.TestCase):
    def test_ranked_by_solve_rate_ascending(self):
        rows = cf.weak_tags(cf.tag_stats(SUBS), min_attempted=2)
        self.assertEqual([r["tag"] for r in rows], ["dp", "greedy", "math"])
        self.assertAlmostEqual(rows[0]["solve_rate"], 2 / 3)
        self.assertEqual(set(rows[0]), {"tag", "attempted", "solved", "solve_rate"})

    def test_min_attempted_filters_thin_tags(self):
        rows = cf.weak_tags(cf.tag_stats(SUBS))   # default 3: math has only 2
        self.assertEqual([r["tag"] for r in rows], ["dp", "greedy"])

    def test_tie_prefers_more_evidence(self):
        stats = {"a": {"attempted": 4, "solved": 2}, "b": {"attempted": 10, "solved": 5}}
        self.assertEqual([r["tag"] for r in cf.weak_tags(stats)], ["b", "a"])


class Keys(unittest.TestCase):
    def test_solved_keys(self):
        self.assertEqual(cf.solved_keys(SUBS), {"1/A", "2/B", "3/C", "4/D", "acmsguru/100"})


RESULT = {"problems": [{"contestId": 1, "index": "A", "name": "a", "rating": 800},
                       {"contestId": 2, "index": "B", "name": "b", "rating": 1000},
                       {"contestId": 3, "index": "C", "name": "c", "rating": 2000},
                       {"contestId": 4, "index": "D", "name": "d"}],
          "problemStatistics": [{"contestId": 1, "index": "A", "solvedCount": 5},
                                {"contestId": 2, "index": "B", "solvedCount": 9}]}


class Pick(unittest.TestCase):
    def test_exclude_drops_solved(self):
        self.assertEqual([p["name"] for p in cf.pick(RESULT, 800, 1200, 5, exclude={"2/B"})], ["a"])
        self.assertEqual([p["name"] for p in cf.pick(RESULT, 800, 1200, 5, {"2/B"})], ["a"])

    def test_url(self):
        self.assertEqual(cf.pick(RESULT, 800, 800, 1)[0]["url"],
                         "https://codeforces.com/problemset/problem/1/A")


class Suggest(unittest.TestCase):
    def test_bfs_maps_to_graphs_and_passes_exclude(self):
        # _get is patched: the test checks our wiring, not Codeforces.
        with mock.patch.object(cf, "_get", return_value=RESULT) as g:
            out = cf.suggest("Breadth-First Search", exclude={"2/B"})
        g.assert_called_once_with("problemset.problems", tags="graphs")
        self.assertEqual([p["name"] for p in out], ["a"])

    def test_unmapped_topic_makes_no_request(self):
        with mock.patch.object(cf, "_get") as g:
            self.assertEqual(cf.suggest("Linked List"), [])
        g.assert_not_called()

    def test_fetch_status_calls_user_status(self):
        with mock.patch.object(cf, "_get", return_value=[]) as g:
            self.assertEqual(cf.fetch_status("someone"), [])
        g.assert_called_once_with("user.status", handle="someone")


class RankWeak(unittest.TestCase):
    """rank_weak is what the app shows; weak_tags stays the raw-rate baseline."""
    STATS = {"fft": {"attempted": 3, "solved": 0}, "dp": {"attempted": 110, "solved": 40},
             "greedy": {"attempted": 50, "solved": 50}, "*special": {"attempted": 20, "solved": 1}}

    def test_small_sample_does_not_outrank_large_one(self):
        self.assertEqual(cf.weak_tags(self.STATS)[0]["tag"], "fft")           # baseline: 0 of 3 "wins"
        rows = cf.rank_weak(self.STATS, min_attempted=3)
        self.assertEqual([r["tag"] for r in rows], ["dp", "fft"])             # 40/110 is better evidence
        self.assertLess(rows[0]["rate_upper"], rows[1]["rate_upper"])
        self.assertAlmostEqual(cf.wilson_upper(0, 3), 0.5615, places=3)

    def test_default_floor_perfect_tags_and_bookkeeping_tags_dropped(self):
        self.assertEqual([r["tag"] for r in cf.rank_weak(self.STATS)], ["dp"])   # fft has only 3
        four_of_four = {"dp": {"attempted": 9, "solved": 9}}
        self.assertEqual(cf.rank_weak(four_of_four), [])   # solved everything: not a weak tag


class Robustness(unittest.TestCase):
    def test_malformed_submission_is_skipped(self):
        subs = [{"verdict": "OK", "problem": None}, {"verdict": "OK"}, sub(1, "A", "OK", 1, 800, ["dp"])]
        self.assertEqual(cf.tag_stats(subs)["dp"]["solved"], 1)
        self.assertEqual(cf.level(subs), 800)

    def test_throttle_spaces_calls_process_wide(self):
        clock, slept = [100.0], []

        def fake_sleep(s):
            slept.append(s)
            clock[0] += s
        with mock.patch.object(cf, "_last_call", None):
            cf._throttle(lambda: clock[0], fake_sleep)       # first call: no wait
            clock[0] += 0.5
            cf._throttle(lambda: clock[0], fake_sleep)       # 0.5 s later: wait the remaining 1.5 s
            clock[0] += 5
            cf._throttle(lambda: clock[0], fake_sleep)       # long after: no wait
        self.assertEqual(slept, [cf.MIN_INTERVAL - 0.5])


if __name__ == "__main__":
    unittest.main()
