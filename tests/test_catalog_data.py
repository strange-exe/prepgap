"""Integrity of the SHIPPED catalog (data/catalog/*.json).

test_catalog.py tests the loader with fixtures; this file tests the data
itself, because a typo in a JSON file is a bug the loader tests cannot see:
a wrong topic label would make a problem silently never appear in any list.
No network: slugs are only checked for shape, never fetched.
"""
import re
import unittest
import json
from collections import Counter

from prepgap.catalog import CATALOG_DIR, DIFFICULTIES, load_catalog, problems_for
from prepgap.goals import PRESETS

# The catalog was written for the sde-general topics: every problem's PRIMARY
# topic is one of them, and each of them must have enough problems.
VOCAB = set(PRESETS["sde-general"])
# Extra tags may be any topic some preset uses (e.g. "Prefix Sum", "Design"),
# so goals built from the other presets also find problems.
ALL_TOPICS = {t for g in PRESETS.values() for t in g}
MIN_PER_TOPIC = 4  # the UI shows 3 per topic; 4 leaves one spare after a solve


class CatalogDataTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.catalog = load_catalog()

    def test_loads_and_is_not_empty(self):
        self.assertGreater(len(self.catalog), 0)

    def test_slugs_unique_and_url_safe(self):
        slugs = [p["slug"] for p in self.catalog]
        self.assertEqual(len(slugs), len(set(slugs)))
        for s in slugs:  # the slug goes straight into a URL
            self.assertRegex(s, r"^[a-z0-9-]+$")

    def test_three_non_empty_hints(self):
        for p in self.catalog:
            self.assertEqual(len(p["hints"]), 3, p["slug"])
            self.assertTrue(all(h.strip() for h in p["hints"]), p["slug"])
            # Three copies of one sentence would not be a ladder.
            self.assertEqual(len(set(p["hints"])), 3, p["slug"])

    def test_topics_and_difficulty_from_fixed_vocabulary(self):
        for p in self.catalog:
            self.assertIn(p["difficulty"], DIFFICULTIES, p["slug"])
            self.assertIn(p["primary"], VOCAB, p["slug"])
            self.assertTrue(p["topics"], p["slug"])
            self.assertLessEqual(set(p["topics"]), ALL_TOPICS, p["slug"])

    def test_every_sde_general_topic_has_enough_problems(self):
        # Counted the way problems_for matches: primary OR listed in topics.
        n = Counter(t for p in self.catalog for t in set(p["topics"]) | {p["primary"]})
        for topic in VOCAB:
            self.assertGreaterEqual(n[topic], MIN_PER_TOPIC, topic)

    def test_no_slug_appears_twice_in_the_files(self):
        # load_catalog keeps the first entry per slug, so a duplicate is
        # silently dropped data (four were, with conflicting primary topics).
        slugs = [p["slug"] for path in sorted(CATALOG_DIR.glob("*.json"))
                 for p in json.loads(path.read_text(encoding="utf-8"))]
        self.assertEqual([s for s, n in Counter(slugs).items() if n > 1], [])
        self.assertEqual(len(slugs), len(self.catalog))

    def test_preset_only_topics_tagged_on_existing_problems(self):
        for topic in ("Prefix Sum", "Sorting", "Shortest Path", "Design", "Queue"):
            self.assertTrue(problems_for(topic, catalog=self.catalog), topic)


if __name__ == "__main__":
    unittest.main()
