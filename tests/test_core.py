import pathlib
import unittest

from prepgap.cf import pick
from prepgap.importer import parse_skills
from prepgap.report import gaps, leetcode_topic_url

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


if __name__ == "__main__":
    unittest.main()
