"""LeetCode renamed two topic tags ("Graph Theory", "Union-Find") while
prepgap's presets, weights and catalogue say "Graph" and "Union Find". These
tests pin that both spellings land on one topic everywhere a name comes in.
No network.
"""
import tempfile
import unittest
from pathlib import Path

from prepgap.goals import canonical, is_known
from prepgap.importer import label, relabel
from prepgap.store import Store
from prepgap.tags import TagList

LIVE = [{"name": "Graph Theory", "slug": "graph"}, {"name": "Union-Find", "slug": "union-find"},
        {"name": "Trie", "slug": "trie"}]


class RenamedTopics(unittest.TestCase):
    def test_label_maps_only_the_two_renamed_names(self):
        self.assertEqual(label("Graph Theory"), "Graph")
        self.assertEqual(label("Union-Find"), "Union Find")
        self.assertEqual(label("Trie"), "Trie")

    def test_relabel_keeps_the_larger_count_and_never_adds(self):
        self.assertEqual(relabel({"Graph Theory": 7, "Graph": 5, "Union-Find": 2, "Trie": 1}),
                         {"Graph": 7, "Union Find": 2, "Trie": 1})

    def test_goal_form_takes_either_spelling(self):
        for typed in ("Graph Theory", "graph theory", "Union-Find"):
            self.assertTrue(is_known(typed), typed)
        self.assertEqual(canonical("Graph Theory"), "Graph")
        self.assertEqual(canonical("Union-Find"), "Union Find")

    def test_tag_list_from_leetcode_resolves_prepgap_labels(self):
        tags = TagList(LIVE, from_leetcode=True)
        for typed, slug in (("Graph", "graph"), ("Graph Theory", "graph"), ("Union Find", "union-find"),
                            ("Union-Find", "union-find"), ("dsu", "union-find")):
            self.assertEqual(tags.resolve(typed)["slug"], slug, typed)
        self.assertEqual(tags.name("Graph Theory"), "Graph")
        self.assertEqual(tags.names(), ["Graph", "Trie", "Union Find"])

    def test_a_snapshot_stored_under_the_new_names_reads_back_under_the_labels(self):
        with tempfile.TemporaryDirectory() as d:
            store = Store(Path(d) / "t.db")
            store.save_skills("u", {"Graph Theory": 4, "Union-Find": 1})   # as an older build stored a paste
            self.assertEqual(store.get_skills("u")[0], {"Graph": 4, "Union Find": 1})
            self.assertEqual(store.skills_history("u")[-1]["solved"], {"Graph": 4, "Union Find": 1})


if __name__ == "__main__":
    unittest.main()
