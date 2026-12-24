"""Guards for the words a person reads.

Every message the server sends to the page is a sentence written for the
person in front of it: a capital letter, a full stop, what happened and what
to do. It never holds a Python list, a repr, an operator, an exception's own
text or the name of an internal thing. The page's own text keeps one word per
thing. These tests pin the rules, not every sentence. Nothing here uses the
network.
"""
import io
import json
import os
import pathlib
import re
import shutil
import subprocess
import unittest
import urllib.error
from unittest import mock

from fastapi.testclient import TestClient

import support
from prepgap import auth, catalog, cf, goals, web
from prepgap.insights import insights

STATIC = pathlib.Path(__file__).parent.parent / "prepgap" / "static"
SAMPLE = (pathlib.Path(__file__).parent.parent / "data" / "skills_sample.txt").read_text()
NODE = shutil.which("node")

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
            "LeetCode progress",            # what is brought in is "LeetCode skills"; pasted, it is the "Skills panel" or the "paste"
            "Update your LeetCode", "Sync from LeetCode", "Fetch from LeetCode", "Connect LeetCode",   # the action is "Import from LeetCode", later "Refresh from LeetCode"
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
        for phrase in ("Save paste", "Paste your Skills panel", "Bring in your LeetCode skills", "Import from LeetCode", "Refresh from LeetCode",
                       "Paste it by hand instead", "Next problems", "Today\u2019s problem", "of what is missing",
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
        missing = sum(max(0, g["target"] - g["solved"]) for g in rep["gaps"])
        land = block_of(self.page, '<div class="land" id="landing">', "<!-- ============ signed in: the app")
        # The Focus fold: the first three of the Fix first list, with their share of what is missing.
        rows = []
        for t in rep["practice"][:3]:
            group = [t["topic"]] + t["also_counts_toward"]
            here = sum(max(0, gaps[x]["target"] - gaps[x]["solved"]) for x in group)
            name = t["topic"] + (f' <span class="l-rk-sub">and {len(group) - 1} linked topics</span>' if len(group) > 1 else "")
            covered = sum(min(gaps[x]["solved"], gaps[x]["target"]) for x in group)
            rows.append(f'<b>{name}</b><span class="l-rk-ct">{covered} / {sum(gaps[x]["target"] for x in group)}</span><span class="l-rk-sh">{round(100 * here / missing)}%</span>')
        self.assertEqual(len(rows), 3)
        for row in rows:
            self.assertIn(row, land)
        first = rep["practice"][0]
        group = [first["topic"]] + first["also_counts_toward"]
        share = round(100 * sum(max(0, gaps[t]["target"] - gaps[t]["solved"]) for t in group) / missing)
        self.assertIn(f'<span class="l-fig-n">{share}%</span> <span class="l-fig-t">of what is missing in the example sits in one group: '
                      f'{first["topic"]} and {len(group) - 1} linked topics.</span>', land)
        # The gap map: one row per goal topic, one square per target problem, raised for the covered ones.
        covered = sum(min(g["solved"], g["target"]) for g in rep["gaps"])
        total = sum(g["target"] for g in rep["gaps"])
        self.assertEqual(total - covered, missing)
        self.assertIn(f'<b>{covered}</b> covered</span>', land)
        self.assertIn(f'<b>{missing}</b> missing</span>', land)
        self.assertIn(f"Example goal: {len(rep['gaps'])} topics, one row each, one square per target problem.", land)
        self.assertIn(f"Example gap map: {len(rep['gaps'])} goal topics, one row each, one square per target problem, {total} in all. "
                      f"{covered} squares are raised (covered); {missing} are empty sockets (missing).", land)
        empty = sorted(((g["target"], g["topic"]) for g in rep["gaps"] if g["solved"] == 0), key=lambda x: (-x[0], x[1]))
        said = re.search(r"The (\w+) rows at the front have nothing counted: (.*?)\.</p>", land)
        self.assertEqual(said.group(2), ", ".join(f"{t} {n}" for n, t in empty))
        self.assertEqual(len(empty), 8)
        self.assertIn(f"<b>{sum(n for n, _ in empty)} missing</b> in front: {len(empty)} topics, nothing counted", land)
        css = (STATIC / "landing.css").read_text(encoding="utf-8")
        drawn = [(int(c), int(m)) for c, m in re.findall(r"\.l-srow:nth-child\(\d+\) \{ --c: (\d+); --m: (\d+); \}", css)]
        self.assertEqual(sorted(drawn), sorted((min(g["solved"], g["target"]), max(0, g["target"] - g["solved"])) for g in rep["gaps"]))
        # Each row's markup has as many sockets as its rule says, and a raised block only where something is covered.
        markup = re.findall(r'<div class="l-srow">(.*?)</div>\n', land)
        self.assertEqual(len(markup), len(drawn))
        for (c, m), html in zip(drawn, markup):
            self.assertEqual(html.count("<i></i>"), m)
            self.assertEqual('class="l-blk"' in html, c > 0)
        # The Today plate: the first problem the app would lead with, with the catalogue's three hints word for word.
        lead = first["problems"][0]
        self.assertEqual(lead["slug"], "invert-binary-tree")
        entry = next(e for e in catalog.load_catalog() if e["slug"] == lead["slug"])
        plate = block_of(land, '<article class="l-today plate t-flip"', "</article>")
        self.assertIn(f'<a href="https://leetcode.com/problems/{lead["slug"]}/" target="_blank" rel="noopener noreferrer">{entry["title"]}<span class="vh">', plate)
        self.assertIn(f'<span class="tag lvl lvl-{entry["difficulty"].lower()}">{entry["difficulty"]}</span><span class="tag">{entry["primary"]}</span>', plate)
        self.assertEqual(re.findall(r'<p id="l-rung-\d" class="l-rung-c"(?: hidden)?>(.*?)</p>', plate), entry["hints"])
        self.assertIn("Today&rsquo;s problem &middot; Example", plate)
        # "126 well-known ones, each with three hints" is the catalogue's size.
        self.assertIn(f"a list of {len(catalog.load_catalog())} well-known ones", land)
        self.assertTrue(all(len(e["hints"]) == 3 for e in catalog.load_catalog()))
        # Every example says it is one; the magenta strip says it is an illustration.
        self.assertIn('<p class="l-ex">Example</p>', land)
        self.assertIn("Illustration, not real data.", land)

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


    def test_the_landing_page_claims_what_the_app_does(self):
        # "Three to five topics, ranked by how much of the gap each one holds" was wrong twice: the list
        # holds up to web.TOP_GAPS topics, and it is ranked by weight times the share of the target missing.
        self.assertNotIn("Three to five", self.page_text)
        self.assertNotIn(">by share of what is missing<", self.page_text)
        self.assertEqual(web.TOP_GAPS, 6)
        self.assertEqual(self.page_text.count("<b>Up to six topics, ranked</b> by their weight in your goal and how far each is from its target."), 1)
        self.assertIn("At most six topics", self.page_text)
        # A listed topic gains a point only below weight 5, and a new topic's target of 8 shrinks with few weeks left.
        self.assertNotIn("one extra point of weight.<", self.page_text)
        self.assertEqual(self.page_text.count("get one extra point of weight, up to the maximum of 5."), 1)   # Your plan
        self.assertIn("gains one point of weight (5 is the most), or is added with weight 3 and a target of 8 (lower with 8 weeks or fewer left).", self.page_text)
        goal = goals.base_goal(goals.Profile(companies={"X": ["Graph", "Stack", "Zeta"]}, weeks=8))
        plain = goals.base_goal(goals.Profile(weeks=8))
        self.assertEqual(goal["Graph"][0], plain["Graph"][0])            # already 5: nothing gained
        self.assertEqual(goal["Stack"][0], plain["Stack"][0] + 1)
        self.assertEqual(goal["Zeta"][0], 3)
        self.assertLess(goal["Zeta"][1], 8)
        # The landing page makes no claim about weights any more, so it cannot get them wrong.
        land = block_of(self.page, '<div class="land" id="landing">', "<!-- ============ signed in: the app")
        self.assertNotIn("point of weight", land)

    def test_the_landing_example_uses_the_names_the_app_uses(self):
        self.assertNotIn("Today\u2019s problems", self.page_text)
        self.assertNotIn("Second source", self.page_text)
        self.assertIn('<b>Heap (Priority Queue)</b>', self.page)        # the app's topic name, not a short form

    def test_the_delete_dialog_names_the_picture_address(self):
        self.assertIn("the address of your profile picture", block_of(self.page, 'id="deleteText"', "</p>"))

    def test_advice_and_notes_say_what_the_code_does(self):
        # More weeks raise no target above 8 weeks; the direct way is the Targets card.
        self.assertNotIn("more weeks, company topics", self.js_text)
        self.assertEqual(self.js_text.count('" + RAISE'), 2)
        # 800 to 1200 is used when no tag is weak, whatever the median (web.py: the gap-topic branch).
        self.assertNotIn("if you have no rated solved problems", self.js_text)
        self.assertIn("for a weak tag, from the median rating of what you have solved to 200 above it; for a LeetCode topic, 800 to 1200.", self.js_text)
        # The lock note keeps "hint" and its number on one line.
        self.assertIn("`opens after hint\\u00A0${i}`", self.js)


class CountedSentencesTest(unittest.TestCase):
    """The page's sentences with a count in them, run under node (tests/words_harness.js)."""

    def test_node_is_present_where_it_must_be(self):
        if os.environ.get("CI"):
            self.assertIsNotNone(NODE, "node is not installed, so the page's sentences were not tested")

    @unittest.skipUnless(NODE, "node is not installed")
    def test_one_and_several_read_correctly(self):
        done = subprocess.run([NODE, str(pathlib.Path(__file__).parent / "words_harness.js")], capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        results = json.loads(done.stdout)
        self.assertGreaterEqual(len(results), 9)
        for case in results:
            with self.subTest(case["name"]):
                self.assertTrue(case["ok"], case.get("error"))

    def test_the_page_uses_the_tested_builders(self):
        js = (STATIC / "app.js").read_text(encoding="utf-8")
        for call in ("findingTail(zero, true)", "findingTail(short, false)", "covCaption({covered, total,", "moreToTarget(m.solved, m.target, m.left)",
                     "restOutside(rest.length,", "notInThisPaste(p.missing_goal_topics)", "return fixLine({single: f.group.length === 1,"):
            self.assertIn(call, js)
        for old in ('"topic has" : "topics have"', "more reach the target.`", "solved between them. ` :", "count as 0.` :"):
            self.assertNotIn(old, js)


class CodeforcesCooldownWordsTest(unittest.TestCase):
    def test_a_wait_after_a_failed_sync_does_not_say_synced(self):
        fast = mock.patch.object(auth, "SCRYPT_N", 2 ** 4)
        fast.start()
        self.addCleanup(fast.stop)
        c = TestClient(support.new_app(self))
        c.post("/api/auth/signup", json={"username": "asha", "password": "correct horse battery"})
        refused = urllib.error.HTTPError("https://codeforces.com/api/user.status", 400, "Bad Request", None, io.BytesIO(b""))
        self.addCleanup(refused.close)
        with mock.patch.object(cf, "fetch_status", side_effect=refused) as asked, self.assertLogs("prepgap", "WARNING"):
            first = c.post("/api/me/codeforces", json={"handle": "nobody_here"})
            second = c.post("/api/me/codeforces", json={"handle": "somebody_here"})
        self.assertEqual(first.status_code, 502)
        self.assertEqual(first.json()["detail"], "Codeforces request failed: it does not know that handle. Check the spelling, then try again in a minute.")
        self.assertEqual(asked.call_count, 1)                    # the failed attempt still counts toward the cooldown
        self.assertEqual(second.status_code, 429)
        self.assertRegex(second.json()["detail"], r"^Codeforces was asked a moment ago\. Try again in \d+ seconds?\.$")
        self.assertNotIn("Synced", second.json()["detail"])
        self.assertEqual(web.CF_COOLDOWN, 60)                    # "in a minute" in both sentences is this number
        js = (STATIC / "app.js").read_text(encoding="utf-8")
        self.assertIn("Check the spelling, then try again in a minute.`", js)


def block_of(text, start, end):
    """The part of `text` from `start` up to the next `end`."""
    i = text.index(start)
    return text[i:text.index(end, i + len(start))]


if __name__ == "__main__":
    unittest.main()
