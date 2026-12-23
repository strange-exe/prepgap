import unittest

from prepgap.insights import insights

GOAL = {"Array": (5, 40), "Graph": (5, 15), "Trie": (2, 5)}


def prob(slug, primary):
    return {"slug": slug, "title": slug, "difficulty": "Easy", "primary": primary,
            "topics": [primary], "hints": ["a", "b", "c"]}


def kinds(rows):
    return [r["kind"] for r in rows]


def one(rows, kind):
    hits = [r for r in rows if r["kind"] == kind]
    assert len(hits) == 1, hits
    return hits[0]


class InsightsTest(unittest.TestCase):
    def test_zero_core_lists_only_heavy_unsolved_topics(self):
        r = one(insights({"Array": 50}, GOAL, None, {}, []), "zero-core")
        self.assertEqual(r["evidence"]["topics"], ["Graph"])  # Trie is weight 2: not core
        self.assertEqual(r["severity"], "high")
        self.assertIn("Graph", r["text"])
        # Absent from the paste is missing input, not a measured zero: say so.
        self.assertEqual((r["evidence"]["missing"], r["evidence"]["explicit_zero"]), (["Graph"], []))
        self.assertIn("1 goal topic with weight 4 or 5 is not in your paste, so it is counted as 0: Graph. "
                      "If you have solved problems in it, expand", r["text"])
        self.assertNotIn("have 0 solved", r["text"])
        # After an import by username the topic was left out of LeetCode's answer: there is no "Show more" to press.
        got = one(insights({"Array": 50}, GOAL, None, {}, [], imported=True), "zero-core")
        self.assertEqual(got["text"], "1 goal topic with weight 4 or 5 is not listed by LeetCode for that username, so it is counted as 0: Graph.")
        self.assertEqual(got["evidence"], r["evidence"])
        # Sentences for people: real plurals, no "(s)" and no ">=".
        many = dict(GOAL, Heap=(5, 10), Tree=(4, 10))
        m = one(insights({"Array": 50, "Tree": 0}, many, None, {}, []), "zero-core")
        self.assertIn("2 goal topics with weight 4 or 5 are not in your paste, so they are counted as 0: Graph, Heap. "
                      "If you have solved any of them, expand", m["text"])
        self.assertIn("1 goal topic with weight 4 or 5 is listed with 0 solved: Tree.", m["text"])
        im = one(insights({"Array": 50, "Tree": 0}, many, None, {}, [], imported=True), "zero-core")
        self.assertEqual(im["text"], "2 goal topics with weight 4 or 5 are not listed by LeetCode for that username, so they are counted as 0: Graph, Heap. "
                                     "1 goal topic with weight 4 or 5 is listed with 0 solved: Tree.")
        self.assertNotRegex(im["text"], r"(?i)paste|show more")
        for text in (r["text"], m["text"]):
            self.assertNotRegex(text, r"\(s\)|>=")
        z = one(insights({"Array": 50, "Graph": 0}, GOAL, None, {}, []), "zero-core")
        self.assertEqual((z["evidence"]["missing"], z["evidence"]["explicit_zero"]), ([], ["Graph"]))
        self.assertIn("listed with 0 solved", z["text"])

    def test_difficulty_mix_flagged_below_half_with_numbers(self):
        r = one(insights({"Array": 50}, GOAL, {"Easy": 222, "Medium": 98, "Hard": 8}, {}, []),
                "difficulty-mix")
        self.assertEqual(r["evidence"]["total"], 328)
        self.assertEqual(r["evidence"]["medium_hard_share"], round(106 / 328, 3))
        self.assertIn("Medium and Hard are 106 of 328 solved (32%): Easy 222, Medium 98, Hard 8.", r["text"])
        self.assertIn("under 50%, a cut-off that is our estimate", r["text"])   # a hand-set number is called an estimate

    def test_difficulty_mix_silent_when_ok_missing_or_empty(self):
        for d in ({"Easy": 5, "Medium": 5, "Hard": 0}, None, {}, {"Easy": 0, "Medium": 0, "Hard": 0}):
            self.assertNotIn("difficulty-mix", kinds(insights({"Array": 50}, GOAL, d, {}, [])))

    def test_off_goal_share_is_of_tag_counts(self):
        r = one(insights({"Array": 60, "Math": 30, "Geometry": 10}, GOAL, None, {}, []),
                "off-goal-effort")
        self.assertEqual(r["evidence"]["share"], 0.4)
        self.assertEqual(r["severity"], "medium")
        self.assertIn("40 of your 100 topic counts (40%)", r["text"])
        self.assertIn("not of problems", r["text"])                # a problem counts under several topics: say so
        self.assertIn("Math (30)", r["text"])
        self.assertNotIn("off-goal-effort", kinds(insights({"Array": 60}, GOAL, None, {}, [])))

    def test_hint_dependence_needs_three_solved_and_counts_level_2_plus(self):
        cat = [prob(f"a{i}", "Array") for i in range(4)] + [prob(f"g{i}", "Graph") for i in range(2)]
        prog = {"a0": {"status": "solved", "max_hint": 3}, "a1": {"status": "solved", "max_hint": 2},
                "a2": {"status": "solved", "max_hint": 1}, "a3": {"status": "attempting", "max_hint": 3},
                "g0": {"status": "solved", "max_hint": 3}, "g1": {"status": "solved", "max_hint": 3},
                "not-in-catalog": {"status": "solved", "max_hint": 3}}
        r = one(insights({"Array": 50}, GOAL, None, prog, cat), "hint-dependence")  # Graph has only 2
        self.assertEqual((r["evidence"]["topic"], r["evidence"]["solved"], r["evidence"]["hinted"]),
                         ("Array", 3, 2))
        # 2 of 3 is stated as a count only: no percentage, no amber flag.
        self.assertEqual(r["severity"], "info")
        self.assertIn("2 of 3 problems you marked Solved here had hint 2 or 3 opened.", r["text"])
        self.assertIn("Fewer than 8 problems, so no percentage is shown.", r["text"])
        self.assertNotIn("%", r["text"])

    def test_hint_dependence_gives_a_rate_only_from_eight_solves(self):
        cat = [prob(f"a{i}", "Array") for i in range(8)]
        prog = {f"a{i}": {"status": "solved", "max_hint": 2 if i < 5 else 0} for i in range(8)}
        r = one(insights({"Array": 50}, GOAL, None, prog, cat), "hint-dependence")
        self.assertEqual(r["severity"], "medium")
        self.assertIn("Array: 5 of 8 problems you marked Solved here (62%) had hint 2 or 3 opened.", r["text"])

    def test_thin_data_only_counts_goal_topics(self):
        r = one(insights({"Array": 20, "Math": 500}, GOAL, None, {}, []), "thin-data")
        self.assertEqual(r["evidence"]["goal_topic_tag_counts"], 20)
        self.assertNotIn("thin-data", kinds(insights({"Array": 30}, GOAL, None, {}, [])))

    def test_shape_order_and_empty_input(self):
        rows = insights({}, GOAL, None, {}, [])
        # The caveat comes FIRST even though it is only "info": it weakens the rest.
        self.assertEqual(kinds(rows), ["thin-data", "zero-core"])
        for r in rows:
            self.assertEqual(set(r), {"kind", "severity", "text", "evidence"})
            self.assertIn(r["severity"], ("high", "medium", "info"))
        self.assertEqual(insights({}, {}, None, {}, []), [
            {"kind": "thin-data", "severity": "info", "text": insights({}, {}, None, {}, [])[0]["text"],
             "evidence": {"goal_topic_tag_counts": 0, "threshold": 30}}])

    def test_thin_data_does_not_overclaim(self):
        # A beginner with two solves used to get three red/amber findings and
        # the "weak evidence" caveat last.
        rows = insights({"Array": 1, "Counting": 1}, GOAL, {"Easy": 1}, {}, [])
        self.assertEqual(rows[0]["kind"], "thin-data")
        self.assertNotIn("difficulty-mix", kinds(rows))    # 1 problem: below the minimum
        self.assertNotIn("off-goal-effort", kinds(rows))   # 2 tag-counts: below the minimum
        self.assertNotIn("medium", [r["severity"] for r in rows])

    def test_share_insights_capped_at_info_when_data_is_thin(self):
        # 25 tag-counts pass the off-goal minimum, but only 10 are on goal topics.
        r = one(insights({"Array": 10, "Math": 15}, GOAL, None, {}, []), "off-goal-effort")
        self.assertEqual(r["severity"], "info")
        self.assertTrue(r["evidence"]["capped_by_thin_data"])


if __name__ == "__main__":
    unittest.main()
