import json
import os
import tempfile
import unittest

from prepgap.goals import (MIN_TARGET, PRESETS, TARGET_MAX, TARGET_MIN, Profile, base_goal, build_goal,
                           load_goal, profile_from_dict, profile_to_dict)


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

    def test_an_edited_target_replaces_the_target_and_keeps_the_weight(self):
        p = Profile(companies={"A": ["Trie"]}, targets={"Graph": 20, "Trie": 9})
        g = build_goal(p)
        self.assertEqual(g["Graph"], (5, 20))
        self.assertEqual(g["Trie"], (3, 9))                 # the company bump still applies: 2 + 1
        self.assertEqual(g["Array"], PRESETS["sde-general"]["Array"])
        self.assertEqual(base_goal(p)["Graph"], (5, 15))    # the estimate is still there to reset to

    def test_an_edited_target_is_not_scaled_or_floored(self):
        g = build_goal(Profile(weeks=4, targets={"Graph": 20, "Trie": 1}))
        self.assertEqual(g["Graph"][1], 20)                 # the estimate at 4 weeks is 8
        self.assertEqual(g["Array"][1], 20)                 # unedited: 40 halved
        self.assertLess(g["Trie"][1], MIN_TARGET)           # the user's number, even below the floor

    def test_an_edited_target_for_a_topic_outside_the_goal_is_ignored(self):
        p = Profile(role="data-analyst", targets={"Segment Tree": 9, "Graph": 7})
        g = build_goal(p)
        self.assertNotIn("Segment Tree", g)
        self.assertEqual(set(g), set(PRESETS["data-analyst"]))
        self.assertEqual(g["Graph"], (1, 7))

    def test_base_goal_is_the_goal_when_nothing_is_edited(self):
        for role in PRESETS:
            for weeks in (2, 6, 12):
                p = Profile(role=role, weeks=weeks, companies={"A": ["Trie", "Monotonic Stack"]})
                self.assertEqual(build_goal(p), base_goal(p))
                edited = Profile(role=role, weeks=weeks, companies=p.companies, targets={"Array": 77})
                self.assertEqual(base_goal(edited), base_goal(p))

    def test_edited_targets_round_trip_and_do_not_touch_the_presets(self):
        before = {name: dict(goal) for name, goal in PRESETS.items()}
        p = Profile(role="backend", weeks=6, companies={"A": ["Graph"]}, targets={"Graph": 20, "Trie": 4})
        self.assertEqual(profile_from_dict(json.loads(json.dumps(profile_to_dict(p)))), p)
        build_goal(p)
        self.assertEqual(PRESETS, before)
        self.assertEqual(profile_to_dict(Profile())["targets"], {})
        a, b = Profile(), Profile()
        a.targets["Graph"] = 3
        self.assertEqual(b.targets, {})

    def test_stored_targets_that_are_not_whole_numbers_in_bounds_are_dropped(self):
        stored = {"role": "backend", "targets": {"Graph": 20, "Tree": True, "Trie": "4", "Array": 0,
                                                 "String": TARGET_MAX + 1, "Stack": 2.0, "Queue": None,
                                                 "Design": TARGET_MIN, "Database": TARGET_MAX}}
        self.assertEqual(profile_from_dict(stored).targets, {"Graph": 20, "Design": TARGET_MIN, "Database": TARGET_MAX})
        # A row saved before targets could be edited, and junk in place of the map.
        self.assertEqual(profile_from_dict({"role": "backend", "weeks": 8, "companies": {}}).targets, {})
        for junk in (None, [], "Graph", 3, [["Graph", 20]]):
            self.assertEqual(profile_from_dict({"targets": junk}).targets, {})
        # json.loads never yields a non-string key, but a caller's dict can.
        self.assertEqual(profile_from_dict({"targets": {5: 5, "Graph": 6}}).targets, {"Graph": 6})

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

    def test_a_close_spelling_gets_the_nearest_known_label_as_an_offer(self):
        from prepgap.goals import suggest
        self.assertEqual(suggest("Grph"), "Graph")
        self.assertEqual(suggest("Dynamic  Programing"), "Dynamic Programming")
        self.assertEqual(suggest("binary serch"), "Binary Search")
        self.assertEqual(suggest("hashmp"), "Hash Table")            # close to a short name: its label is offered
        # Nothing close: no offer. A real LeetCode label we do not list must not be "corrected".
        for typed in ("Monotonic Stack", "Quickselect", "xyz", ""):
            self.assertIsNone(suggest(typed), typed)
        # A known name needs no offer, and the answer is always one of the known labels.
        self.assertIsNone(suggest("graph"))
        self.assertIsNone(suggest("dp"))


if __name__ == "__main__":
    unittest.main()
