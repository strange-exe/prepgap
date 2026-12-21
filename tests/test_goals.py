import json
import os
import tempfile
import unittest

from prepgap.goals import (PRESETS, Profile, build_goal, load_goal,
                           profile_from_dict, profile_to_dict)


class GoalsTest(unittest.TestCase):
    def test_presets_exist_and_are_well_formed(self):
        self.assertEqual(set(PRESETS), {"sde-general", "backend", "data-analyst", "competitive"})
        for name, goal in PRESETS.items():
            for topic, (weight, target) in goal.items():
                self.assertTrue(1 <= weight <= 5, (name, topic))
                self.assertGreaterEqual(target, 3, (name, topic))

    def test_data_analyst_emphasis(self):
        da, sde = PRESETS["data-analyst"], PRESETS["sde-general"]
        self.assertIn("Database", da)
        for t in ("Array", "String", "Hash Table"):
            self.assertGreater(da[t][1], sde[t][1])
        for t in ("Graph", "Dynamic Programming"):
            self.assertLess(da[t][0], sde[t][0])

    def test_default_profile_is_the_plain_preset(self):
        self.assertEqual(build_goal(Profile()), PRESETS["sde-general"])

    def test_company_topics_bump_weight_and_cap_at_5(self):
        p = Profile(companies={"A": ["Trie", "Array"], "B": ["trie "]})
        g = build_goal(p)
        self.assertEqual(g["Trie"], (4, 5))    # 2 -> 4: one bump per company, case-insensitive
        self.assertEqual(g["Array"], (5, 40))  # already 5: capped

    def test_repeat_within_one_company_counts_once(self):
        g = build_goal(Profile(companies={"A": ["Trie", "Trie"]}))
        self.assertEqual(g["Trie"][0], 3)

    def test_absent_topic_is_added(self):
        g = build_goal(Profile(companies={"A": ["Concurrency"]}))
        self.assertEqual(g["Concurrency"], (3, 8))

    def test_timeline_scales_targets_not_weights(self):
        full = build_goal(Profile(weeks=12))
        half = build_goal(Profile(weeks=4))
        three_q = build_goal(Profile(weeks=8))
        self.assertEqual(half["Array"], (5, 20))
        self.assertEqual(three_q["Array"], (5, 30))
        self.assertEqual(build_goal(Profile(weeks=9)), full)
        self.assertEqual(half["Topological Sort"][1], 3)  # 4 * 0.5 = 2, floored at 3
        self.assertEqual(build_goal(Profile(weeks=4, companies={"A": ["X"]}))["X"], (3, 4))

    def test_build_goal_does_not_mutate_presets(self):
        before = dict(PRESETS["sde-general"])
        build_goal(Profile(weeks=2, companies={"A": ["Trie", "New Topic"]}))
        self.assertEqual(PRESETS["sde-general"], before)

    def test_unknown_role(self):
        with self.assertRaises(ValueError):
            build_goal(Profile(role="astronaut"))

    def test_profile_round_trip_through_json(self):
        p = Profile(role="backend", weeks=6, companies={"A": ["Graph"]})
        self.assertEqual(profile_from_dict(json.loads(json.dumps(profile_to_dict(p)))), p)
        self.assertEqual(profile_from_dict({}), Profile())

    def test_profiles_do_not_share_companies_dict(self):
        a, b = Profile(), Profile()
        a.companies["A"] = ["Graph"]
        self.assertEqual(b.companies, {})

    def test_load_goal_still_works(self):
        self.assertIs(load_goal(), PRESETS["sde-general"])
        self.assertIs(load_goal("backend"), PRESETS["backend"])
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "g.json")
            with open(path, "w") as f:
                json.dump({"Array": [5, 10]}, f)
            self.assertEqual(load_goal(path=path), {"Array": (5, 10)})

    def test_short_names_map_to_the_skills_panel_label(self):
        # "DP" and "heap" used to become twin topics stuck at a 100% gap.
        from prepgap.goals import canonical, is_known
        goal = build_goal(Profile(companies={"A": ["heap", "DP"], "B": ["DP", "bfs"]}, weeks=3))
        self.assertNotIn("DP", goal)
        self.assertNotIn("heap", goal)
        self.assertEqual(set(goal), set(PRESETS["sde-general"]))
        self.assertEqual(goal["Heap (Priority Queue)"][0], 5)      # 4 + 1
        self.assertEqual(canonical(" dsu "), "Union Find")
        self.assertTrue(is_known("hashmap"))
        self.assertFalse(is_known("Dynamic Programing"))           # typo: reported, not guessed
        self.assertEqual(canonical("Monotonic Stack"), "Monotonic Stack")


if __name__ == "__main__":
    unittest.main()
