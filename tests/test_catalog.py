"""Catalog tests use fixture JSON in a temp directory, so they neither depend
on the shipped data/catalog files nor touch the network."""
import json
import pathlib
import tempfile
import unittest

from prepgap.catalog import get_hint, load_catalog, problem_url, problems_for


def P(slug, difficulty, primary, topics=(), hints=("h1", "h2", "h3")):
    return {"slug": slug, "title": slug.title(), "difficulty": difficulty,
            "primary": primary, "topics": list(topics), "hints": list(hints)}


CAT = [P("hard-a", "Hard", "Array"), P("med-tagged", "Medium", "String", ["Array"]),
       P("med-a", "Medium", "Array"), P("easy-a", "Easy", "Array", ["Array"]),
       P("easy-b", "Easy", "Array"), P("tree-1", "Easy", "Tree")]


class CatalogTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = pathlib.Path(tmp.name)

    def write(self, name, data):
        (self.dir / name).write_text(json.dumps(data))

    def test_load_merges_files_and_first_slug_wins(self):
        self.write("a.json", [P("x", "Easy", "Array"), P("y", "Hard", "Graph")])
        self.write("b.json", [P("x", "Hard", "Tree"), P("z", "Medium", "Tree")])
        (self.dir / "notes.txt").write_text("ignored")
        cat = load_catalog(self.dir)
        self.assertEqual([p["slug"] for p in cat], ["x", "y", "z"])
        self.assertEqual(cat[0]["difficulty"], "Easy")

    def test_empty_directory(self):
        self.assertEqual(load_catalog(self.dir), [])

    def test_validation(self):
        bad = [
            {"slug": "x"},                                  # missing fields
            P("x", "Trivial", "Array"),                     # bad difficulty
            P("x", "Easy", "Array", hints=("a", "b")),      # two hints
            P("x", "Easy", "Array", hints=("a", "b", " ")), # blank hint
            P("", "Easy", "Array"),                         # empty slug
            {**P("x", "Easy", "Array"), "topics": "Array"}, # topics not a list
        ]
        for entry in bad:
            self.write("a.json", [entry])
            with self.assertRaises(ValueError, msg=entry):
                load_catalog(self.dir)
        self.write("a.json", {"slug": "x"})  # top level not a list
        with self.assertRaises(ValueError):
            load_catalog(self.dir)

    def test_problem_url(self):
        self.assertEqual(problem_url("two-sum"), "https://leetcode.com/problems/two-sum/")

    def test_problems_for_beginner_order(self):
        got = [p["slug"] for p in problems_for("Array", k=10, catalog=CAT)]
        self.assertEqual(got, ["easy-a", "easy-b", "med-a", "med-tagged", "hard-a"])

    def test_problems_for_medium_first_after_five_solves(self):
        got = [p["slug"] for p in problems_for("Array", k=10, solved_in_topic=5, catalog=CAT)]
        self.assertEqual(got, ["med-a", "med-tagged", "hard-a", "easy-a", "easy-b"])
        self.assertEqual(problems_for("Array", solved_in_topic=4, catalog=CAT)[0]["slug"], "easy-a")

    def test_problems_for_excludes_done_and_limits_k(self):
        got = problems_for("Array", done={"easy-a", "med-a"}, k=2, catalog=CAT)
        self.assertEqual([p["slug"] for p in got], ["easy-b", "med-tagged"])
        self.assertEqual(len(problems_for("Array", catalog=CAT)), 3)  # default k
        self.assertEqual(problems_for("Nope", catalog=CAT), [])

    def test_get_hint(self):
        cat = [P("x", "Easy", "Array", hints=("nudge", "approach", "outline"))]
        self.assertEqual([get_hint("x", n, catalog=cat) for n in (1, 2, 3)],
                         ["nudge", "approach", "outline"])
        for level in (0, 4, -1, "1", True):
            with self.assertRaises(ValueError):
                get_hint("x", level, catalog=cat)
        with self.assertRaises(KeyError):
            get_hint("missing", 1, catalog=cat)


if __name__ == "__main__":
    unittest.main()
