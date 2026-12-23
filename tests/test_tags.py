"""Topic tags (prepgap/tags.py) and the seed file data/leetcode_tags.json.

No network. The seed is not a copy of LeetCode's list and these tests keep it
that way: it must be exactly what prepgap's own topic names give.
"""
import json
import pathlib
import tempfile
import unittest

from prepgap import leetcode, tags
from prepgap.catalog import load_catalog
from prepgap.goals import known_topics
from prepgap.report import leetcode_topic_url, topic_slug
from prepgap.tags import TagList, load_seed

ROOT = pathlib.Path(__file__).parent.parent
SEED = ROOT / "data" / "leetcode_tags.json"


class SeedFileTest(unittest.TestCase):
    def test_the_seed_is_exactly_prepgap_s_own_topic_names_with_derived_slugs(self):
        names = set(known_topics())
        for p in load_catalog():
            names.add(p["primary"])
            names.update(p["topics"])
        expected = [{"name": n, "slug": topic_slug(n)} for n in sorted(names)]
        data = json.loads(SEED.read_text(encoding="utf-8"))
        self.assertEqual(data["tags"], expected)               # nothing added by hand, nothing invented
        self.assertEqual(set(data), {"note", "tags"})
        self.assertIn("NOT copied from LeetCode", data["note"])
        self.assertEqual(load_seed(), expected)
        self.assertGreater(len(expected), 20)

    def test_every_seed_entry_is_a_tag_the_code_would_accept(self):
        for tag in load_seed():
            self.assertTrue(leetcode.valid_tag_slug(tag["slug"]), tag)
            self.assertTrue(0 < len(tag["name"]) <= leetcode.MAX_NAME, tag)
            # The link built from the seed's slug is the link the report built before the seed existed.
            self.assertEqual(leetcode_topic_url(tag["name"], tag["slug"]), leetcode_topic_url(tag["name"]))
        slugs = [t["slug"] for t in load_seed()]
        self.assertEqual(len(slugs), len(set(slugs)))

    def test_the_limits_are_the_ones_the_fetch_uses(self):
        self.assertEqual((tags.MAX_TAGS, tags.MAX_NAME), (leetcode.MAX_TAGS, leetcode.MAX_NAME))
        self.assertEqual("^" + tags._SLUG.pattern + "$", leetcode.TAG_SLUG_PATTERN)

    def test_a_missing_or_broken_seed_is_an_empty_list_not_a_crash(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(load_seed(pathlib.Path(tmp) / "absent.json"), [])
            for text in ("", "{", "[]", "null", '{"tags": "array"}', '{"tags": [1, null, "x"]}'):
                path = pathlib.Path(tmp) / "seed.json"
                path.write_text(text, encoding="utf-8")
                self.assertEqual(load_seed(path), [], text)

    def test_the_file_is_not_fetched_from_anywhere(self):
        source = (ROOT / "prepgap" / "tags.py").read_text(encoding="utf-8")
        for word in ("urllib", "http", "socket", "requests", "leetcode.com", "fetch"):
            self.assertNotIn(word, source.split('"""', 2)[2], word)


class TagListTest(unittest.TestCase):
    LIST = [{"name": "Array", "slug": "array"}, {"name": "Dynamic Programming", "slug": "dynamic-programming"},
            {"name": "Heap (Priority Queue)", "slug": "heap-priority-queue"}, {"name": "Monotonic Stack", "slug": "monotonic-stack"},
            {"name": "Trie", "slug": "trie-as-listed"}]

    def test_a_name_a_short_name_or_a_slug_finds_the_tag(self):
        t = TagList(self.LIST)
        for typed, slug in (("Array", "array"), ("array", "array"), ("  ARRAY ", "array"), ("arrays", "array"),
                            ("dp", "dynamic-programming"), ("DP", "dynamic-programming"), ("dynamic  programming", "dynamic-programming"),
                            ("dynamic-programming", "dynamic-programming"), ("heap", "heap-priority-queue"),
                            ("Heap (Priority Queue)", "heap-priority-queue"), ("heap-priority-queue", "heap-priority-queue"),
                            ("monotonic stack", "monotonic-stack"), ("Trie", "trie-as-listed"), ("trie-as-listed", "trie-as-listed")):
            with self.subTest(typed=typed):
                self.assertEqual(t.resolve(typed)["slug"], slug)

    def test_anything_else_finds_nothing(self):
        t = TagList(self.LIST)
        for typed in ("", " ", "Grph", "Graph", "arr", "array/", "../array", "array?x", "a" * 61, "Array\x00",
                      None, 5, True, ["Array"], {"name": "Array"}):
            with self.subTest(typed=repr(typed)):
                self.assertIsNone(t.resolve(typed))
        # "trie" is the NAME Trie in another case: found by name, with the slug the list gives, not a derived one.
        self.assertEqual(t.resolve("trie"), {"name": "Trie", "slug": "trie-as-listed"})

    def test_name_gives_the_listed_spelling_and_only_for_a_name(self):
        t = TagList(self.LIST)
        self.assertEqual(t.name("monotonic   STACK"), "Monotonic Stack")
        self.assertEqual(t.name("Array"), "Array")
        for typed in ("monotonic-stack", "dp", "Grph", "", None, 7):
            self.assertIsNone(t.name(typed), repr(typed))
        self.assertEqual(t.names(), ["Array", "Dynamic Programming", "Heap (Priority Queue)", "Monotonic Stack", "Trie"])

    def test_a_list_is_cleaned_before_use(self):
        dirty = [{"name": "Array", "slug": "array"}, {"name": "Array twin", "slug": "array"}, {"name": "", "slug": "empty"},
                 {"name": "Bad", "slug": "Bad Slug"}, {"name": "Bad", "slug": "../x"}, {"name": "N" * 61, "slug": "long-name"},
                 {"name": 5, "slug": "five"}, {"slug": "nameless"}, "array", None, ["Array", "array"],
                 {"name": "Graph", "slug": "graph", "extra": "ignored"}]
        self.assertEqual(TagList(dirty).tags, [{"name": "Array", "slug": "array"}, {"name": "Graph", "slug": "graph"}])
        for not_a_list in (None, "array", {"tags": []}, 7):
            self.assertEqual(TagList(not_a_list).tags, [])
        many = [{"name": f"Tag {i}", "slug": f"tag-{i}"} for i in range(tags.MAX_TAGS + 50)]
        self.assertEqual(len(TagList(many).tags), tags.MAX_TAGS)


if __name__ == "__main__":
    unittest.main()
