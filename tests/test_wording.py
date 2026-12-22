"""Guards for the words a person reads.

Every message the server sends to the page is a sentence written for the
person in front of it: a capital letter, a full stop, what happened and what
to do. It never holds a Python list, a repr, an operator, an exception's own
text or the name of an internal thing. The page's own text keeps one word per
thing. These tests pin the rules, not every sentence. Nothing here uses the
network.
"""
import io
import pathlib
import re
import unittest
import urllib.error
from unittest import mock

from fastapi.testclient import TestClient

import support
from prepgap import auth, cf, web
from prepgap.insights import insights

STATIC = pathlib.Path(__file__).parent.parent / "prepgap" / "static"
SAMPLE = (pathlib.Path(__file__).parent.parent / "data" / "skills_sample.txt").read_text()

# Words of the code, not of the product. "tag" belongs to Codeforces only.
JARGON = re.compile(r"\(s\)|>=|provisional|threshold|tag-count|tracked|curated|confounded|validated|\bHTTP\b|\['|\bNone\b", re.I)


def sentence(text):
    """Starts with a capital letter (or a digit), ends with a full stop, and has no code in it."""
    return bool(re.match(r"[A-Z0-9]", text)) and text.endswith(".") and not JARGON.search(text)


class InsightWordsTest(unittest.TestCase):
    GOAL = {"Array": (5, 40), "Graph": (5, 15), "Tree": (4, 10), "Trie": (2, 5)}

    def texts(self, solved, difficulty=None, progress=None, catalog=()):
        return {i["kind"]: i["text"] for i in insights(solved, self.GOAL, difficulty, progress or {}, list(catalog))}

    def test_every_finding_is_a_plain_sentence(self):
        catalog = [{"slug": f"a{i}", "primary": "Array"} for i in range(8)]
        progress = {f"a{i}": {"status": "solved", "max_hint": 2} for i in range(8)}
        found = {}
        found.update(self.texts({}))                                                   # thin data, topics not in the paste
        found.update(self.texts({"Array": 60, "Math": 40, "Graph": 0, "Tree": 0},      # listed with 0, off goal, difficulty, hints
                                {"Easy": 30, "Medium": 5, "Hard": 0}, progress, catalog))
        self.assertEqual(set(found), {"thin-data", "zero-core", "difficulty-mix", "off-goal-effort", "hint-dependence"})
        for kind, text in found.items():
            self.assertTrue(sentence(text), (kind, text))
            self.assertNotIn("'", text, kind)          # quotes in page text are curly

    def test_one_topic_and_several_topics_read_differently(self):
        one = self.texts({"Array": 50, "Tree": 3})["zero-core"]
        many = self.texts({"Array": 50})["zero-core"]
        self.assertIn("1 goal topic with weight 4 or 5 is not in your paste, so it is counted as 0: Graph.", one)
        self.assertIn("2 goal topics with weight 4 or 5 are not in your paste, so they are counted as 0: Graph, Tree.", many)
        self.assertIn("\u201cShow more\u201d", one)
        listed = self.texts({"Array": 50, "Graph": 0, "Tree": 0})["zero-core"]
        self.assertEqual(listed, "2 goal topics with weight 4 or 5 are listed with 0 solved: Graph, Tree.")

    def test_a_hand_set_number_is_called_an_estimate(self):
        mix = self.texts({"Array": 50}, {"Easy": 30, "Medium": 5, "Hard": 0})["difficulty-mix"]
        thin = self.texts({"Array": 5})["thin-data"]
        for text in (mix, thin):
            self.assertIn("a cut-off that is our estimate", text)
        self.assertIn("Your goal topics have 5 solved in total, fewer than 30", thin)

    def test_the_off_goal_share_speaks_of_topics_not_tags(self):
        text = self.texts({"Array": 60, "Math": 30, "Geometry": 10})["off-goal-effort"]
        self.assertTrue(text.startswith("40 of your 100 topic counts (40%) are in topics outside this goal. The largest: Math (30), Geometry (10)."), text)
        self.assertNotRegex(text, r"\btags?\b")


class ServerWordsTest(unittest.TestCase):
    def setUp(self):
        fast = mock.patch.object(auth, "SCRYPT_N", 2 ** 4)
        fast.start()
        self.addCleanup(fast.stop)
        self.clock = auth.now()
        clock = mock.patch.object(auth, "now", lambda: self.clock)
        clock.start()
        self.addCleanup(clock.stop)
        self.app = support.new_app(self)
        self.c = TestClient(self.app)
        self.assertEqual(self.c.post("/api/auth/signup", json={"username": "asha", "password": "correct horse battery"}).status_code, 201)
        self.slug = self.app.state.store and next(iter(web.load_catalog()))["slug"]

    def detail(self, path, body, status):
        r = self.c.post(path, json=body)
        self.assertEqual(r.status_code, status, (path, r.text))
        return r.json()["detail"]

    def test_refusals_are_sentences_without_code_in_them(self):
        cases = [
            ("/api/me/progress", {"slug": "no-such-problem", "status": "solved"}, 404, "That problem is no longer in the list. Reload the page."),
            ("/api/me/progress", {"slug": self.slug, "status": "done"}, 422, "That status is not valid. Choose To do, Attempting or Solved."),
            ("/api/me/hint", {"slug": self.slug, "level": 4}, 422, "A problem has hints 1, 2 and 3 only."),
            ("/api/me/hint", {"slug": self.slug, "level": 3}, 409, "Open hint 1 first."),
            ("/api/me/profile", {"role": "astronaut", "weeks": 12, "companies": {}}, 422, "That role type is not available. Choose one from the list."),
            ("/api/me/profile", {"role": "backend", "weeks": 12, "companies": {"Acme": ["x" * 61]}}, 422,
             "A goal can hold at most 20 companies, 30 topics for each, and 60 characters in a name."),
            ("/api/me/skills", {"text": "nothing to read here"}, 422,
             "No topics were found in that paste. Each line should look like \u201cTrie x2\u201d. "
             "Copy the Skills panel from your LeetCode profile and paste it again."),
            ("/api/me/skills", {"text": "Trie x2", "difficulty": {"Easy": -1, "Medium": 0, "Hard": 0}}, 422,
             "Difficulty counts must be whole numbers, 0 or more."),
            ("/api/me/codeforces", {"handle": "no"}, 422,
             "Enter a Codeforces handle: 3 to 24 letters, digits, dots, hyphens or underscores."),
            ("/api/me/targets", {"topic": "Knitting", "target": 5}, 422,
             "That topic is not in your goal. Add it under a company first, or choose another role."),
        ]
        for path, body, status, text in cases:
            got = self.detail(path, body, status)
            self.assertEqual(got, text)
            self.assertTrue(sentence(got), got)
            self.assertNotIn("no-such-problem", got)     # what was sent is not echoed back
        for rule in (auth.USERNAME_RULE, auth.PASSWORD_RULE):
            self.assertTrue(sentence(rule), rule)
            self.assertRegex(rule, r"\d+ to \d+ characters")   # a range in words, not "3-32"

    def test_a_wait_is_counted_with_a_real_singular(self):
        for _ in range(5):
            self.c.post("/api/auth/login", json={"username": "asha", "password": "wrong password here"})
        login = {"username": "asha", "password": "correct horse battery"}
        self.assertEqual(self.detail("/api/auth/login", login, 429), "Too many attempts. Try again in 15 minutes.")
        self.clock += 15 * 60 - 61
        self.assertEqual(self.detail("/api/auth/login", login, 429), "Too many attempts. Try again in 2 minutes.")
        self.clock += 1
        self.assertEqual(self.detail("/api/auth/login", login, 429), "Too many attempts. Try again in 1 minute.")
        self.assertEqual(web._count(1, "second", "seconds"), "1 second")
        self.assertEqual(web._count(59, "second", "seconds"), "59 seconds")

    def test_a_failed_codeforces_sync_never_shows_the_exception(self):
        refused = urllib.error.HTTPError("https://codeforces.com/api/user.status", 400, "Bad Request", None, io.BytesIO(b""))
        self.addCleanup(refused.close)
        cases = [
            (refused, web.CF_UNKNOWN_HANDLE),
            (RuntimeError("handle: User with handle nobody_here not found"), web.CF_UNKNOWN_HANDLE),
            (urllib.error.URLError("[Errno -2] Name or service not known"), web.CF_FAILED),
            (TimeoutError("timed out"), web.CF_FAILED),
            (TypeError("'NoneType' object is not iterable"), web.CF_FAILED),
        ]
        for error, text in cases:
            with mock.patch.object(cf, "fetch_status", side_effect=error), mock.patch.object(web, "CF_COOLDOWN", 0), \
                    self.assertLogs("prepgap", "WARNING") as logged:
                got = self.detail("/api/me/codeforces", {"handle": "nobody_here"}, 502)
            self.assertEqual(got, text)
            self.assertTrue(sentence(got), got)
            for leak in ("urlopen", "Errno", "NoneType", "nobody_here", "Bad Request"):
                self.assertNotIn(leak, got)
                self.assertNotIn(leak, " ".join(logged.output))   # the handle is the user's own input: not logged either
        # The page tells the two apart by these words (app.js), so they must stay different and stable.
        self.assertIn("does not know that handle", web.CF_UNKNOWN_HANDLE)
        self.assertNotIn("does not know that handle", web.CF_FAILED)
        self.assertTrue(web.CF_FAILED.startswith("Codeforces request failed"))

    def test_the_note_on_tag_ranking_is_plain(self):
        with mock.patch.object(cf, "fetch_status", return_value=[]):
            note = self.c.post("/api/me/codeforces", json={"handle": "tourist"}).json()["note"]
        self.assertTrue(sentence(note), note)
        self.assertIn("a cautious estimate of your solve rate", note)


class PageWordsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.page = (STATIC / "index.html").read_text(encoding="utf-8")
        cls.js = (STATIC / "app.js").read_text(encoding="utf-8")
        cls.net = (STATIC / "net.js").read_text(encoding="utf-8")
        # What a person can read: the page without its comments, and the scripts without theirs.
        cls.page_text = re.sub(r"<!--.*?-->", "", cls.page, flags=re.S)
        cls.js_text = "\n".join(re.sub(r"(^|\s)//.*$", "", line) for line in (cls.js + cls.net).splitlines())

    def test_one_word_for_one_thing(self):
        gone = [
            "LeetCode progress",            # the pasted data is "Skills panel" (on LeetCode) or "paste" (the saved copy)
            "Read the paste",               # the button saves: "Save paste"
            "Open the app",                 # the link opens the sign-in form: "Sign in"
            "of the gap<", " of the gap\"", # every number of the shortfall is "missing"
            " short<", "} short`",
            "Medium + Hard",
            "none counted",                 # "Nothing counted"
            "Not in paste",                 # "Not in your paste"
            "after step",                   # hints are hints: "opens after hint 1"
            "hint ladder", "Up next", "Trees and traversal",
            "this project", "the provider", "at the provider",
            "tag-count", "Tag-count", "curated", "rovisional", "pproximate", "hand-written", "hand-chosen",
            "SDE", ">Then<", "one slot",
            "(HTTP ",
        ]
        for phrase in gone:
            self.assertNotIn(phrase, self.page_text, phrase)
            self.assertNotIn(phrase, self.js_text, phrase)
        for phrase in ("Save paste", "Paste your Skills panel", "Next problems", "Today\u2019s problem", "of what is missing",
                       "Tag match is an estimate"):
            self.assertIn(phrase, self.page_text, phrase)
        self.assertNotIn("Today's", self.page_text)      # apostrophes in page text are curly

    def test_the_landing_example_shows_what_the_app_shows_for_the_example_data(self):
        # The landing page's numbers are fixed text. They are presented as an example of real output,
        # so they must be what the app produces for data/skills_sample.txt with the default goal.
        fast = mock.patch.object(auth, "SCRYPT_N", 2 ** 4)
        fast.start()
        self.addCleanup(fast.stop)
        c = TestClient(support.new_app(self))
        c.post("/api/auth/signup", json={"username": "asha", "password": "correct horse battery"})
        read = c.post("/api/me/skills", json={"text": SAMPLE, "difficulty": {"Easy": 222, "Medium": 98, "Hard": 8}}).json()
        rep = c.get("/api/me/report").json()
        gaps = {g["topic"]: g for g in rep["gaps"]}
        in_goal = read["parsed"] - len(rep["off_goal"])
        self.assertIn(f"<b>{read['parsed']} topics read.</b> {in_goal} of them are in your goal.", self.page)
        first = rep["practice"][0]
        group = [first["topic"]] + first["also_counts_toward"]
        missing = sum(max(0, g["target"] - g["solved"]) for g in rep["gaps"])
        here = sum(max(0, gaps[t]["target"] - gaps[t]["solved"]) for t in group)
        self.assertIn(f'<b class="fix-nm">{first["topic"]} and {len(group) - 1} linked topics</b><span class="fix-why">Nothing counted yet.</span>'
                      f'</span><span class="fix-ct">0 / {sum(gaps[t]["target"] for t in group)}<small><span class="num">{round(100 * here / missing)}%</span> of what is missing</small>',
                      self.page)
        mix = next(i["text"] for i in rep["insights"] if i["kind"] == "difficulty-mix")
        quoted = re.search(r'<blockquote><p><b>(.*?)</b> (.*?)</p></blockquote><figcaption><span class="num">1 of (\d+)</span>', self.page)
        self.assertTrue(mix.startswith(quoted.group(1)[:-1] + ": " + quoted.group(2)), (mix, quoted.groups()))
        self.assertEqual(int(quoted.group(3)), len(rep["insights"]))

    def test_the_page_routes_errors_by_words_the_server_really_sends(self):
        self.assertIn("/does not know that handle/.test(e.message)", self.js)
        self.assertRegex(web.CF_UNKNOWN_HANDLE, "does not know that handle")
        self.assertIn("/difficulty/i.test(e.message)", self.js)
        self.assertRegex("Difficulty counts must be whole numbers, 0 or more.", re.compile("difficulty", re.I))
        self.assertIn("/username/i.test(e.message)", self.js)
        self.assertIn("/password/i.test(e.message)", self.js)
        self.assertRegex(auth.USERNAME_RULE, re.compile("username", re.I))
        self.assertRegex(auth.PASSWORD_RULE, re.compile("password", re.I))

    def test_an_absent_part_is_not_printed_as_the_word_null(self):
        # replaceChildren(a, null, b) and append(a, null) write the text "null" on the page; el() leaves a null out.
        # Both were on screen once: in every toast without an action, and under the list of changed topics.
        # Each call is read to its closing bracket (it may run over several lines) and only its own
        # arguments are looked at, not those of the el(...) calls inside it. Brackets inside strings
        # are balanced in this file, so counting them is enough.
        calls = 0
        for m in re.finditer(r"\.(?:replaceChildren|append)\(", self.js):
            depth, top = 1, []
            for ch in self.js[m.end():]:
                depth += ch in "([{"
                depth -= ch in ")]}"
                if depth == 0:
                    break
                top.append(ch if depth == 1 else " ")
            calls += 1
            self.assertNotRegex("".join(top), r": null\s*(,|$)", self.js[m.start():m.start() + 90])
        self.assertGreater(calls, 40)

    def test_a_schema_error_is_not_shown_as_the_validator_wrote_it(self):
        self.assertIn('invalid: "Some of what was sent is not valid. Check the form and try again."', self.net)
        self.assertNotIn("x.msg", self.net)                                  # the validator's text is never put in a message
        self.assertIn("That paste is longer than 20,000 characters. Paste only the Skills panel.", self.js)
        self.assertIn("must be 100,000 or less.", self.js)
        self.assertIn("e.status === 422 && !e.schema ? e.message", self.js)   # a target the schema refused gets the rule in words


if __name__ == "__main__":
    unittest.main()
