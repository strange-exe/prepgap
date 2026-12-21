import pathlib
import unittest

from prepgap.cf import pick
from prepgap.importer import parse_skills
from prepgap.goals import load_goal, validate_goal
from prepgap.report import gaps, leetcode_topic_url, practice_topics

SAMPLE = (pathlib.Path(__file__).parent.parent / "data" / "skills_sample.txt").read_text()


class T(unittest.TestCase):
    def test_parse_sample(self):
        s = parse_skills(SAMPLE)
        self.assertEqual(len(s), 24)
        self.assertEqual(s["Dynamic Programming"], 17)
        self.assertEqual(s["Array"], 121)
        self.assertNotIn("Advanced", s)

    def test_parse_chips_on_one_line_and_split_lines(self):
        s = parse_skills("Advanced\nBacktracking x6 Quickselect x2\nTrie\nx2\nShow less")
        self.assertEqual(s, {"Backtracking": 6, "Quickselect": 2, "Trie": 2})

    def test_gap_scoring(self):
        rows = gaps({"Array": 50, "Tree": 0}, {"Array": (5, 40), "Tree": (5, 25), "Trie": (2, 5)})
        self.assertEqual([r["topic"] for r in rows], ["Tree", "Trie", "Array"])
        self.assertEqual(rows[0]["priority"], 5)
        self.assertEqual(rows[-1]["priority"], 0)

    def test_url(self):
        self.assertEqual(leetcode_topic_url("Heap (Priority Queue)"), "https://leetcode.com/tag/heap-priority-queue/")

    def test_cf_pick(self):
        res = {"problems": [{"contestId": 1, "index": "A", "name": "a", "rating": 800},
                            {"contestId": 2, "index": "B", "name": "b", "rating": 1000},
                            {"contestId": 3, "index": "C", "name": "c", "rating": 2000},
                            {"contestId": 4, "index": "D", "name": "d"}],
               "problemStatistics": [{"contestId": 1, "index": "A", "solvedCount": 5},
                                     {"contestId": 2, "index": "B", "solvedCount": 9}]}
        self.assertEqual([p["name"] for p in pick(res, 800, 1200, 5)], ["b", "a"])

    # --- regressions for review findings ------------------------------------
    def test_parse_label_with_parentheses(self):
        # "Heap (Priority Queue)" used to be dropped: the name pattern had no ( ).
        self.assertEqual(parse_skills("Heap (Priority Queue) x3"), {"Heap (Priority Queue)": 3})
        self.assertEqual(parse_skills("Heap (Priority Queue)\nx10"), {"Heap (Priority Queue)": 10})
        self.assertEqual(parse_skills("Array x10 Heap (Priority Queue) x3 Trie x1"),
                         {"Array": 10, "Heap (Priority Queue)": 3, "Trie": 1})

    def test_parse_does_not_glue_stray_lines_onto_topics(self):
        # Lines used to be joined with spaces, giving {"problems solved Trie": 3}.
        text = "Languages\nPython3\n320 problems solved\nSkills\nAdvanced\nTrie x3"
        self.assertEqual(parse_skills(text), {"Trie": 3})
        self.assertEqual(parse_skills("Advanced Dynamic Programming x17"), {"Dynamic Programming": 17})
        self.assertEqual(parse_skills("Skills\nx3"), {})   # a count with no name before it

    def test_parse_upper_case_x_and_thousands_separator(self):
        self.assertEqual(parse_skills("Array x 1,024"), {"Array": 1024})
        self.assertEqual(parse_skills("Hash Table X5"), {"Hash Table": 5})

    def test_gap_rows_say_whether_topic_was_in_paste(self):
        rows = {r["topic"]: r for r in gaps({"Array": 0}, {"Array": (5, 40), "Tree": (5, 25)})}
        self.assertTrue(rows["Array"]["in_paste"])     # explicit 0
        self.assertFalse(rows["Tree"]["in_paste"])     # missing: counted as 0, not measured

    def test_bad_goal_is_a_clear_error_not_a_crash(self):
        with self.assertRaisesRegex(ValueError, "Array.*target"):
            gaps({}, {"Array": (5, 0)})                # used to be ZeroDivisionError
        with self.assertRaisesRegex(ValueError, "Array.*target"):
            validate_goal({"Array": [5, 0]})
        with self.assertRaisesRegex(ValueError, "Trie.*weight"):
            validate_goal({"Trie": [9, 5]})
        with self.assertRaisesRegex(ValueError, "Trie"):
            validate_goal({"Trie": "lots"})
        with self.assertRaisesRegex(ValueError, "unknown goal"):
            load_goal("nope")                          # used to be KeyError

    def test_practice_topics_skips_met_targets_and_groups_overlap(self):
        goal = {"Tree": (5, 10), "Binary Tree": (5, 10), "Depth-First Search": (5, 10),
                "Breadth-First Search": (5, 10), "Graph": (5, 10), "Array": (5, 10), "Trie": (2, 5)}
        picked = practice_topics(gaps({"Array": 99}, goal), 6)
        # One slot for the four overlapping topics; Array (target met) is not a gap.
        self.assertEqual([e["row"]["topic"] for e in picked], ["Binary Tree", "Graph", "Trie"])
        self.assertEqual(picked[0]["also"], ["Breadth-First Search", "Depth-First Search", "Tree"])
        self.assertEqual(practice_topics(gaps({"Array": 99}, {"Array": (5, 10)}), 6), [])
        self.assertEqual(len(practice_topics(gaps({}, goal), 2)), 2)


if __name__ == "__main__":
    unittest.main()
