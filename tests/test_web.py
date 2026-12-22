"""HTTP-level tests with FastAPI's TestClient (requests are in-process).

Each test gets its own temporary database file and a signed-in user "asha"
(the data routes need a session; the account rules themselves are tested in
test_auth.py). The network is never used:
the Codeforces endpoint is tested with cf.fetch_status / cf.suggest_tag
replaced by fakes (the 2-second spacing lives in cf._get, which is never reached).
"""
import pathlib
import re
import tempfile
import unittest
from unittest import mock

from fastapi.testclient import TestClient

import support
from prepgap import auth, cf, web

SAMPLE = (pathlib.Path(__file__).parent.parent / "data" / "skills_sample.txt").read_text()


def sub(contest, index, verdict, tags, rating=800, t=0):
    return {"id": t, "creationTimeSeconds": t, "verdict": verdict,
            "problem": {"contestId": contest, "index": index, "tags": tags, "rating": rating}}


class WebTest(unittest.TestCase):
    def setUp(self):
        # A cheap scrypt setting: the real one costs ~0.1 s per hash, and nothing
        # here is about hash strength (test_auth.py checks the real parameters).
        fast = mock.patch.object(auth, "SCRYPT_N", 2 ** 4)
        fast.start()
        self.addCleanup(fast.stop)
        self.app = support.new_app(self)
        self.store = self.app.state.store
        self.c = self.signed_in("asha")
        self.uid = str(self.store.get_user_by_name("asha")["id"])

    def signed_in(self, username):
        """A separate client (its own cookie jar) with a fresh account."""
        c = TestClient(self.app)
        r = c.post("/api/auth/signup", json={"username": username, "password": "correct horse battery"})
        self.assertEqual(r.status_code, 201)
        return c

    def paste(self):
        return self.c.post("/api/me/skills",
                           json={"text": SAMPLE, "difficulty": {"Easy": 222, "Medium": 98, "Hard": 8}})

    def test_index_is_self_contained(self):
        r = self.c.get("/")
        self.assertEqual(r.status_code, 200)
        self.assertIn("prepgap", r.text)
        # No CDN, no external fonts: nothing may be LOADED from another origin.
        # Plain <a href> links to LeetCode problems are fine (the landing page's hint
        # demo has three; the rest are built in JS): a link loads nothing by itself.
        self.assertNotRegex(r.text, r"""src\s*=\s*["']https?://""")
        self.assertNotRegex(r.text, r"""<(?!a\s)[a-z]+\b[^>]*\shref\s*=\s*["']https?://""")
        outbound = re.findall(r"""<a\s[^>]*href="(https?://[^"]*)"[^>]*>""", r.text)
        self.assertTrue(outbound)
        for tag in re.finditer(r"""<a\s[^>]*href="https?://[^"]*"[^>]*>""", r.text):
            self.assertRegex(tag.group(0), r'href="https://leetcode\.com/problems/[a-z0-9-]+/"')
            self.assertIn('rel="noopener noreferrer"', tag.group(0))
        self.assertNotIn("@import", r.text)
        # Nothing inline: the Content-Security-Policy would block it anyway, and
        # this catches it in a test instead of in a browser console.
        self.assertNotRegex(r.text, r"<script(?![^>]*\bsrc=)")
        self.assertNotIn("<style", r.text)
        self.assertNotRegex(r.text, r"""\sstyle\s*=|\son[a-z]+\s*=""")
        for path in ("/static/app.js", "/static/app.css", "/static/theme.js", "/static/landing.js",
                     "/static/tokens.css", "/static/ui.css", "/static/landing.css"):
            self.assertIn(path, r.text)
            asset = self.c.get(path)
            self.assertEqual(asset.status_code, 200)
            self.assertNotRegex(asset.text, r"https?://(?!leetcode\.com/tag/|www\.w3\.org/2000/svg)[^\s\"']*\.(js|css|woff2?)")
            self.assertNotIn("@import", asset.text)

    def test_font_is_served_locally_with_its_licence(self):
        # The colour and type tokens (with the one @font-face) live in tokens.css.
        page = self.c.get("/static/tokens.css").text
        self.assertIn('url("/fonts/InterVariable.woff2")', page)
        r = self.c.get("/fonts/InterVariable.woff2")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.content[:4], b"wOF2")
        self.assertIn("SIL Open Font License", self.c.get("/fonts/OFL.txt").text)
        self.assertEqual(self.c.get("/fonts/../index.html").status_code, 404)

    def test_old_label_urls_are_gone(self):
        # /api/<name>/... was the pre-account scheme. No route takes a user from the URL now.
        self.assertEqual(self.c.get("/api/asha/report").status_code, 404)
        self.assertEqual(self.c.post("/api/asha/skills", json={"text": SAMPLE}).status_code, 404)

    def test_skills_rejects_unparseable_paste(self):
        self.assertEqual(self.c.post("/api/me/skills", json={"text": "hello"}).status_code, 422)
        self.assertFalse(self.c.get("/api/me/report").json()["has_skills"])

    def test_report_shape(self):
        self.assertEqual(self.paste().json()["parsed"], 24)
        rep = self.c.get("/api/me/report").json()
        self.assertTrue(rep["provisional"])
        self.assertTrue(rep["has_skills"])
        self.assertEqual(len(rep["practice"]), 6)
        # practice follows the gap ranking, except that the overlapping
        # Tree / Binary Tree / DFS / BFS rows share ONE slot (hand-chosen group).
        self.assertEqual([p["topic"] for p in rep["practice"]],
                         ["Binary Tree", "Graph", "Heap (Priority Queue)", "Dynamic Programming",
                          "Topological Sort", "Union Find"])
        self.assertEqual(rep["practice"][0]["also_counts_toward"],
                         ["Breadth-First Search", "Depth-First Search", "Tree"])
        self.assertEqual(rep["difficulty"], {"Easy": 222, "Medium": 98, "Hard": 8})
        self.assertIn("Tree", rep["missing_goal_topics"])
        self.assertNotIn("Array", rep["missing_goal_topics"])
        kinds = {i["kind"] for i in rep["insights"]}
        self.assertIn("zero-core", kinds)       # the sample has no Tree/Graph counts
        self.assertIn("difficulty-mix", kinds)  # 106 of 328 is below 50%
        slugs = [p["slug"] for t in rep["practice"] for p in t["problems"]]
        self.assertEqual(len(slugs), len(set(slugs)))   # no problem listed under two topics
        prob = rep["practice"][0]["problems"][0]
        self.assertEqual(set(prob), {"slug", "title", "difficulty", "url", "status", "max_hint", "hints"})
        self.assertEqual(prob["url"], f"https://leetcode.com/problems/{prob['slug']}/")
        self.assertEqual((prob["status"], prob["max_hint"], prob["hints"]), ("todo", 0, []))

    def test_users_are_separate(self):
        self.paste()
        self.assertTrue(self.c.get("/api/me/report").json()["has_skills"])
        self.assertFalse(self.signed_in("ravi").get("/api/me/report").json()["has_skills"])

    def test_profile_changes_goal(self):
        self.paste()
        r = self.c.post("/api/me/profile", json={"role": "sde-general", "weeks": 4,
                                                   "companies": {"Acme": ["Trie", "Segment Tree"]}})
        self.assertEqual(r.status_code, 200)
        by = {g["topic"]: g for g in self.c.get("/api/me/report").json()["gaps"]}
        self.assertEqual(by["Trie"]["weight"], 3)        # 2 + 1 for the user's company note
        self.assertEqual(by["Array"]["target"], 20)      # 40 halved for a 4-week timeline
        self.assertIn("Segment Tree", by)                # user-typed topic added
        self.assertEqual(self.c.post("/api/me/profile", json={"role": "nope"}).status_code, 422)
        self.assertEqual(self.c.post("/api/me/profile", json={"weeks": 0}).status_code, 422)

    def test_hint_ladder_must_be_climbed_in_order(self):
        self.paste()
        slug = self.c.get("/api/me/report").json()["practice"][0]["problems"][0]["slug"]
        self.assertEqual(self.c.post("/api/me/hint", json={"slug": slug, "level": 2}).status_code, 409)
        self.assertEqual(self.c.post("/api/me/hint", json={"slug": slug, "level": 4}).status_code, 422)
        h1 = self.c.post("/api/me/hint", json={"slug": slug, "level": 1})
        self.assertEqual(h1.status_code, 200)
        self.assertTrue(h1.json()["hint"])
        self.assertEqual(self.c.post("/api/me/hint", json={"slug": slug, "level": 2}).status_code, 200)
        prob = self.c.get("/api/me/report").json()["practice"][0]["problems"][0]
        self.assertEqual((prob["slug"], prob["max_hint"], len(prob["hints"])), (slug, 2, 2))
        self.assertEqual(prob["status"], "attempting")   # asking for a hint implies working on it
        self.assertEqual(self.c.post("/api/me/hint", json={"slug": "no-such", "level": 1}).status_code, 404)

    def test_report_lists_off_goal_tag_counts(self):
        # Before any paste there is nothing to chart.
        self.assertEqual(self.c.get("/api/me/report").json()["off_goal"], [])
        self.paste()
        rep = self.c.get("/api/me/report").json()
        off = rep["off_goal"]
        # Largest first; only topics the goal does not ask for; the sample's own counts.
        self.assertEqual([(o["topic"], o["solved"]) for o in off[:3]], [("Math", 79), ("Sorting", 32), ("Database", 28)])
        self.assertEqual(sum(o["solved"] for o in off), 199)
        goal_topics = {g["topic"] for g in rep["gaps"]}
        self.assertFalse(goal_topics & {o["topic"] for o in off})
        # Together with the goal rows this is every tag-count in the paste (653).
        self.assertEqual(sum(g["solved"] for g in rep["gaps"]) + 199, 653)

    def test_practice_counts_problems_solved_here_per_topic(self):
        self.paste()
        first = self.c.get("/api/me/report").json()["practice"][0]
        self.assertEqual(first["solved_here_count"], 0)
        slug = first["problems"][0]["slug"]
        self.c.post("/api/me/progress", json={"slug": slug, "status": "solved"})
        again = self.c.get("/api/me/report").json()["practice"][0]
        self.assertEqual(again["topic"], first["topic"])
        self.assertEqual(again["solved_here_count"], 1)
        self.c.post("/api/me/progress", json={"slug": slug, "status": "todo"})
        self.assertEqual(self.c.get("/api/me/report").json()["practice"][0]["solved_here_count"], 0)

    def test_progress_solved_moves_problem_out_of_practice(self):
        self.paste()
        slug = self.c.get("/api/me/report").json()["practice"][0]["problems"][0]["slug"]
        self.assertEqual(self.c.post("/api/me/progress", json={"slug": slug, "status": "solved"}).status_code, 200)
        rep = self.c.get("/api/me/report").json()
        self.assertNotIn(slug, [p["slug"] for t in rep["practice"] for p in t["problems"]])
        self.assertEqual([p["slug"] for p in rep["solved_here"]], [slug])
        self.assertEqual(self.c.post("/api/me/progress", json={"slug": slug, "status": "done"}).status_code, 422)
        self.assertEqual(self.c.post("/api/me/progress", json={"slug": "x", "status": "todo"}).status_code, 404)

    def test_codeforces_with_history(self):
        # dp: 3 of 8 solved (8 = the display floor); greedy: 9 of 9, so not weak.
        subs = ([sub(20 + i, "A", "WRONG_ANSWER", ["dp"], 1200, 20 + i) for i in range(5)]
                + [sub(i, "A", "OK", ["dp"], 1200, i) for i in (1, 2, 3)]
                + [sub(40 + i, "A", "OK", ["greedy"], 1000, 40 + i) for i in range(9)])
        fake = mock.Mock(return_value=[{"name": "p", "rating": 1000, "url": "u"}])
        with mock.patch.object(cf, "fetch_status", return_value=subs), \
                mock.patch.object(cf, "suggest_tag", fake):
            r = self.c.post("/api/me/codeforces", json={"handle": "tourist"})
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertEqual(body["level"], 1000)                       # median of 3 x 1200 and 9 x 1000
        self.assertEqual([w["tag"] for w in body["weak_tags"]], ["dp"])   # greedy solved 100%: not listed
        self.assertEqual((body["weak_tags"][0]["solved"], body["weak_tags"][0]["attempted"]), (3, 8))
        self.assertEqual(body["suggestions"][0]["for"], "dp")
        self.assertEqual(body["suggestions"][0]["cf_tag"], "dp")
        tag, lo, hi, k, exclude = fake.call_args_list[0].args
        self.assertEqual((tag, lo, hi), ("dp", 1000, 1200))
        self.assertIn("3/A", exclude)                               # never suggest a solved problem
        self.assertEqual(self.c.get("/api/me/report").json()["cf_handle"], "tourist")

    def test_codeforces_without_history_uses_gap_topics(self):
        self.paste()
        fake = mock.Mock(return_value=[])
        with mock.patch.object(cf, "fetch_status", return_value=[]), \
                mock.patch.object(cf, "suggest", fake):
            body = self.c.post("/api/me/codeforces", json={"handle": "newbie"}).json()
        self.assertEqual(body["level"], 800)
        self.assertEqual(body["weak_tags"], [])
        self.assertEqual(len(body["suggestions"]), 3)
        self.assertTrue(all(s["basis"] == "gap-topic" and (s["lo"], s["hi"]) == (800, 1200)
                            for s in body["suggestions"]))
        # The page must be able to show which Codeforces tag was really queried,
        # and topics sharing one tag must not produce the same list twice.
        tags = [s["cf_tag"] for s in body["suggestions"]]
        self.assertEqual(tags, [cf.TAG_MAP[s["for"]] for s in body["suggestions"]])
        self.assertEqual(len(tags), len(set(tags)))

    def test_codeforces_failure_is_a_502_and_saves_nothing(self):
        with mock.patch.object(cf, "fetch_status", side_effect=OSError("network down")):
            r = self.c.post("/api/me/codeforces", json={"handle": "tourist"})
        self.assertEqual(r.status_code, 502)
        self.assertIn("Codeforces", r.json()["detail"])
        self.assertIsNone(self.c.get("/api/me/report").json()["cf_handle"])
        self.assertEqual(self.c.post("/api/me/codeforces", json={"handle": "a b"}).status_code, 422)

    # --- regressions for review findings ------------------------------------
    def test_heap_label_reaches_the_report(self):
        self.c.post("/api/me/skills", json={"text": "Array x30\nHeap (Priority Queue) x9"})
        rep = self.c.get("/api/me/report").json()
        heap = next(g for g in rep["gaps"] if g["topic"] == "Heap (Priority Queue)")
        self.assertEqual((heap["solved"], heap["in_paste"]), (9, True))
        zero = next(i for i in rep["insights"] if i["kind"] == "zero-core")
        self.assertNotIn("Heap (Priority Queue)", zero["evidence"]["topics"])

    def test_skills_reply_lists_goal_topics_missing_from_paste(self):
        r = self.c.post("/api/me/skills", json={"text": "Array x30"}).json()
        self.assertIn("Graph", r["missing_goal_topics"])
        self.assertNotIn("Array", r["missing_goal_topics"])

    def test_practice_lists_only_real_gaps(self):
        self.c.post("/api/me/profile", json={"role": "backend"})
        goal = self.c.get("/api/me/report").json()["gaps"]
        text = "\n".join(f"{g['topic']} x999" for g in goal if g["topic"] != "Heap (Priority Queue)")
        self.c.post("/api/me/skills", json={"text": text})
        rep = self.c.get("/api/me/report").json()
        self.assertEqual([p["topic"] for p in rep["practice"]], ["Heap (Priority Queue)"])
        self.c.post("/api/me/skills", json={"text": text + "\nHeap (Priority Queue) x999"})
        self.assertEqual(self.c.get("/api/me/report").json()["practice"], [])   # all targets met

    def test_difficulty_carried_forward_when_omitted(self):
        self.paste()
        r = self.c.post("/api/me/skills", json={"text": "Array x130"}).json()
        self.assertTrue(r["difficulty_carried_forward"])
        rep = self.c.get("/api/me/report").json()
        self.assertEqual(rep["difficulty"], {"Easy": 222, "Medium": 98, "Hard": 8})
        self.assertIn("difficulty-mix", {i["kind"] for i in rep["insights"]})

    def test_profile_reports_unknown_topics_and_maps_short_names(self):
        r = self.c.post("/api/me/profile", json={"companies": {"Acme": ["DP", "heap", "Dynamic Programing"]}})
        self.assertEqual(r.json()["unknown_topics"], ["Dynamic Programing"])
        topics = {g["topic"] for g in self.c.get("/api/me/report").json()["gaps"]}
        self.assertNotIn("DP", topics)
        self.assertNotIn("heap", topics)
        self.assertIn("Heap (Priority Queue)", self.c.get("/api/roles").json()["topics"])

    def test_hint_after_explicit_todo_is_stored_as_attempting(self):
        slug = "invert-binary-tree"
        self.c.post("/api/me/progress", json={"slug": slug, "status": "todo"})
        self.c.post("/api/me/hint", json={"slug": slug, "level": 1})
        self.c.post("/api/me/progress", json={"slug": slug, "status": "solved"})
        solved = self.c.get("/api/me/report").json()["solved_here"]
        self.assertEqual([(p["slug"], p["max_hint"]) for p in solved], [(slug, 1)])
        self.c.post("/api/me/progress", json={"slug": slug, "status": "todo"})
        self.c.post("/api/me/hint", json={"slug": slug, "level": 2})
        store = self.store
        self.assertEqual(store.progress(self.uid)[slug]["status"], "attempting")   # was left at "todo"
        # Re-reading an old hint is served but not logged again (bounds the log).
        self.assertEqual(self.c.post("/api/me/hint", json={"slug": slug, "level": 1}).status_code, 200)
        rows = store._read('SELECT COUNT(*) FROM hint_log WHERE "user" = ?', (self.uid,))
        self.assertEqual(rows[0][0], 2)

    def test_codeforces_tag_solved_completely_is_not_weak(self):
        subs = [sub(i, "A", "OK", ["dp"], 1000, i) for i in range(1, 10)]
        fake = mock.Mock(return_value=[])
        with mock.patch.object(cf, "fetch_status", return_value=subs), mock.patch.object(cf, "suggest_tag", fake):
            body = self.c.post("/api/me/codeforces", json={"handle": "tourist"}).json()
        self.assertEqual(body["weak_tags"], [])
        fake.assert_not_called()

    def test_codeforces_unexpected_body_is_a_502(self):
        # Shapes that used to escape as a bare 500 (TypeError / AttributeError).
        for bad in ([{"verdict": "OK", "problem": "x", "creationTimeSeconds": "y"}, {"verdict": "OK", "id": 1}], None, "oops"):
            with mock.patch.object(cf, "fetch_status", return_value=bad), mock.patch.object(web, "CF_COOLDOWN", 0):
                r = self.c.post("/api/me/codeforces", json={"handle": "tourist"})
            self.assertEqual(r.status_code, 502, bad)
            self.assertIn("Codeforces request failed", r.json()["detail"])

    def test_codeforces_cooldown_per_user(self):
        with mock.patch.object(cf, "fetch_status", return_value=[]) as fetch:
            self.assertEqual(self.c.post("/api/me/codeforces", json={"handle": "tourist"}).status_code, 200)
            self.assertEqual(self.c.post("/api/me/codeforces", json={"handle": "tourist"}).status_code, 429)
            self.assertEqual(self.signed_in("ravi").post("/api/me/codeforces", json={"handle": "tourist"}).status_code, 200)
        self.assertEqual(fetch.call_count, 2)   # the refused request never reached Codeforces

    def test_page_does_not_refill_goal_form_on_skills_save(self):
        # The page is not executed in tests; this guards the specific call sites
        # in the script file (it used to be inline in the page).
        js = self.c.get("/static/app.js").text
        self.assertEqual(js.count("loadReport({fillForm: false})"), 3)   # save goal, save skills, status change
        self.assertEqual(js.count("loadReport("), 6)   # plus the definition, retry and the load after sign-in, which refill

    def test_page_script_takes_the_user_from_the_session_only(self):
        js = self.c.get("/static/app.js").text
        self.assertEqual(js.count('"/api/me/'), 6)    # report, profile, skills, progress, hint, codeforces
        self.assertNotIn("`/api/${", js)              # no URL is built from a name any more
        self.assertNotIn("prepgap-user", js)          # and no user name is kept in localStorage
        # Server and user text is never parsed as HTML, and the CSP forbids eval.
        for banned in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval("):
            self.assertNotIn(banned, js)


if __name__ == "__main__":
    unittest.main()
