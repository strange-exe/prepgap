"""HTTP-level tests with FastAPI's TestClient (requests are in-process).

Each test gets its own temporary database file. The network is never used:
the Codeforces endpoint is tested with cf.fetch_status / cf.suggest_tag
replaced by fakes (the 2-second spacing lives in cf._get, which is never reached).
"""
import pathlib
import tempfile
import unittest
from unittest import mock

from fastapi.testclient import TestClient

from prepgap import cf, web

SAMPLE = (pathlib.Path(__file__).parent.parent / "data" / "skills_sample.txt").read_text()


def sub(contest, index, verdict, tags, rating=800, t=0):
    return {"id": t, "creationTimeSeconds": t, "verdict": verdict,
            "problem": {"contestId": contest, "index": index, "tags": tags, "rating": rating}}


class WebTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        app = web.create_app(str(pathlib.Path(tmp.name) / "t.db"))
        self.store = app.state.store
        self.addCleanup(self.store.close)
        self.c = TestClient(app)

    def paste(self, user="asha"):
        return self.c.post(f"/api/{user}/skills",
                           json={"text": SAMPLE, "difficulty": {"Easy": 222, "Medium": 98, "Hard": 8}})

    def test_index_is_self_contained(self):
        r = self.c.get("/")
        self.assertEqual(r.status_code, 200)
        self.assertIn("prepgap", r.text)
        # No CDN, no external fonts: nothing may be LOADED from another origin.
        # (Plain <a href> links to LeetCode are built in JS and are fine.)
        self.assertNotRegex(r.text, r"""(src|href)\s*=\s*["']https?://""")
        self.assertNotIn("@import", r.text)

    def test_bad_user_label_rejected(self):
        self.assertEqual(self.c.get("/api/bad%20name!/report").status_code, 422)

    def test_skills_rejects_unparseable_paste(self):
        self.assertEqual(self.c.post("/api/asha/skills", json={"text": "hello"}).status_code, 422)
        self.assertFalse(self.c.get("/api/asha/report").json()["has_skills"])

    def test_report_shape(self):
        self.assertEqual(self.paste().json()["parsed"], 24)
        rep = self.c.get("/api/asha/report").json()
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
        self.paste("asha")
        self.assertFalse(self.c.get("/api/ravi/report").json()["has_skills"])

    def test_profile_changes_goal(self):
        self.paste()
        r = self.c.post("/api/asha/profile", json={"role": "sde-general", "weeks": 4,
                                                   "companies": {"Acme": ["Trie", "Segment Tree"]}})
        self.assertEqual(r.status_code, 200)
        by = {g["topic"]: g for g in self.c.get("/api/asha/report").json()["gaps"]}
        self.assertEqual(by["Trie"]["weight"], 3)        # 2 + 1 for the user's company note
        self.assertEqual(by["Array"]["target"], 20)      # 40 halved for a 4-week timeline
        self.assertIn("Segment Tree", by)                # user-typed topic added
        self.assertEqual(self.c.post("/api/asha/profile", json={"role": "nope"}).status_code, 422)
        self.assertEqual(self.c.post("/api/asha/profile", json={"weeks": 0}).status_code, 422)

    def test_hint_ladder_must_be_climbed_in_order(self):
        self.paste()
        slug = self.c.get("/api/asha/report").json()["practice"][0]["problems"][0]["slug"]
        self.assertEqual(self.c.post("/api/asha/hint", json={"slug": slug, "level": 2}).status_code, 409)
        self.assertEqual(self.c.post("/api/asha/hint", json={"slug": slug, "level": 4}).status_code, 422)
        h1 = self.c.post("/api/asha/hint", json={"slug": slug, "level": 1})
        self.assertEqual(h1.status_code, 200)
        self.assertTrue(h1.json()["hint"])
        self.assertEqual(self.c.post("/api/asha/hint", json={"slug": slug, "level": 2}).status_code, 200)
        prob = self.c.get("/api/asha/report").json()["practice"][0]["problems"][0]
        self.assertEqual((prob["slug"], prob["max_hint"], len(prob["hints"])), (slug, 2, 2))
        self.assertEqual(prob["status"], "attempting")   # asking for a hint implies working on it
        self.assertEqual(self.c.post("/api/asha/hint", json={"slug": "no-such", "level": 1}).status_code, 404)

    def test_progress_solved_moves_problem_out_of_practice(self):
        self.paste()
        slug = self.c.get("/api/asha/report").json()["practice"][0]["problems"][0]["slug"]
        self.assertEqual(self.c.post("/api/asha/progress", json={"slug": slug, "status": "solved"}).status_code, 200)
        rep = self.c.get("/api/asha/report").json()
        self.assertNotIn(slug, [p["slug"] for t in rep["practice"] for p in t["problems"]])
        self.assertEqual([p["slug"] for p in rep["solved_here"]], [slug])
        self.assertEqual(self.c.post("/api/asha/progress", json={"slug": slug, "status": "done"}).status_code, 422)
        self.assertEqual(self.c.post("/api/asha/progress", json={"slug": "x", "status": "todo"}).status_code, 404)

    def test_codeforces_with_history(self):
        # dp: 3 of 8 solved (8 = the display floor); greedy: 9 of 9, so not weak.
        subs = ([sub(20 + i, "A", "WRONG_ANSWER", ["dp"], 1200, 20 + i) for i in range(5)]
                + [sub(i, "A", "OK", ["dp"], 1200, i) for i in (1, 2, 3)]
                + [sub(40 + i, "A", "OK", ["greedy"], 1000, 40 + i) for i in range(9)])
        fake = mock.Mock(return_value=[{"name": "p", "rating": 1000, "url": "u"}])
        with mock.patch.object(cf, "fetch_status", return_value=subs), \
                mock.patch.object(cf, "suggest_tag", fake):
            r = self.c.post("/api/asha/codeforces", json={"handle": "tourist"})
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
        self.assertEqual(self.c.get("/api/asha/report").json()["cf_handle"], "tourist")

    def test_codeforces_without_history_uses_gap_topics(self):
        self.paste()
        fake = mock.Mock(return_value=[])
        with mock.patch.object(cf, "fetch_status", return_value=[]), \
                mock.patch.object(cf, "suggest", fake):
            body = self.c.post("/api/asha/codeforces", json={"handle": "newbie"}).json()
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
            r = self.c.post("/api/asha/codeforces", json={"handle": "tourist"})
        self.assertEqual(r.status_code, 502)
        self.assertIn("Codeforces", r.json()["detail"])
        self.assertIsNone(self.c.get("/api/asha/report").json()["cf_handle"])
        self.assertEqual(self.c.post("/api/asha/codeforces", json={"handle": "a b"}).status_code, 422)

    # --- regressions for review findings ------------------------------------
    def test_heap_label_reaches_the_report(self):
        self.c.post("/api/asha/skills", json={"text": "Array x30\nHeap (Priority Queue) x9"})
        rep = self.c.get("/api/asha/report").json()
        heap = next(g for g in rep["gaps"] if g["topic"] == "Heap (Priority Queue)")
        self.assertEqual((heap["solved"], heap["in_paste"]), (9, True))
        zero = next(i for i in rep["insights"] if i["kind"] == "zero-core")
        self.assertNotIn("Heap (Priority Queue)", zero["evidence"]["topics"])

    def test_skills_reply_lists_goal_topics_missing_from_paste(self):
        r = self.c.post("/api/asha/skills", json={"text": "Array x30"}).json()
        self.assertIn("Graph", r["missing_goal_topics"])
        self.assertNotIn("Array", r["missing_goal_topics"])

    def test_practice_lists_only_real_gaps(self):
        self.c.post("/api/asha/profile", json={"role": "backend"})
        goal = self.c.get("/api/asha/report").json()["gaps"]
        text = "\n".join(f"{g['topic']} x999" for g in goal if g["topic"] != "Heap (Priority Queue)")
        self.c.post("/api/asha/skills", json={"text": text})
        rep = self.c.get("/api/asha/report").json()
        self.assertEqual([p["topic"] for p in rep["practice"]], ["Heap (Priority Queue)"])
        self.c.post("/api/asha/skills", json={"text": text + "\nHeap (Priority Queue) x999"})
        self.assertEqual(self.c.get("/api/asha/report").json()["practice"], [])   # all targets met

    def test_difficulty_carried_forward_when_omitted(self):
        self.paste()
        r = self.c.post("/api/asha/skills", json={"text": "Array x130"}).json()
        self.assertTrue(r["difficulty_carried_forward"])
        rep = self.c.get("/api/asha/report").json()
        self.assertEqual(rep["difficulty"], {"Easy": 222, "Medium": 98, "Hard": 8})
        self.assertIn("difficulty-mix", {i["kind"] for i in rep["insights"]})

    def test_profile_reports_unknown_topics_and_maps_short_names(self):
        r = self.c.post("/api/asha/profile", json={"companies": {"Acme": ["DP", "heap", "Dynamic Programing"]}})
        self.assertEqual(r.json()["unknown_topics"], ["Dynamic Programing"])
        topics = {g["topic"] for g in self.c.get("/api/asha/report").json()["gaps"]}
        self.assertNotIn("DP", topics)
        self.assertNotIn("heap", topics)
        self.assertIn("Heap (Priority Queue)", self.c.get("/api/roles").json()["topics"])

    def test_hint_after_explicit_todo_is_stored_as_attempting(self):
        slug = "invert-binary-tree"
        self.c.post("/api/asha/progress", json={"slug": slug, "status": "todo"})
        self.c.post("/api/asha/hint", json={"slug": slug, "level": 1})
        self.c.post("/api/asha/progress", json={"slug": slug, "status": "solved"})
        solved = self.c.get("/api/asha/report").json()["solved_here"]
        self.assertEqual([(p["slug"], p["max_hint"]) for p in solved], [(slug, 1)])
        self.c.post("/api/asha/progress", json={"slug": slug, "status": "todo"})
        self.c.post("/api/asha/hint", json={"slug": slug, "level": 2})
        store = self.store
        self.assertEqual(store.progress("asha")[slug]["status"], "attempting")   # was left at "todo"
        # Re-reading an old hint is served but not logged again (bounds the log).
        self.assertEqual(self.c.post("/api/asha/hint", json={"slug": slug, "level": 1}).status_code, 200)
        rows = store._read("SELECT COUNT(*) FROM hint_log WHERE user = ?", ("asha",))
        self.assertEqual(rows[0][0], 2)

    def test_codeforces_tag_solved_completely_is_not_weak(self):
        subs = [sub(i, "A", "OK", ["dp"], 1000, i) for i in range(1, 10)]
        fake = mock.Mock(return_value=[])
        with mock.patch.object(cf, "fetch_status", return_value=subs), mock.patch.object(cf, "suggest_tag", fake):
            body = self.c.post("/api/asha/codeforces", json={"handle": "tourist"}).json()
        self.assertEqual(body["weak_tags"], [])
        fake.assert_not_called()

    def test_codeforces_unexpected_body_is_a_502(self):
        # Shapes that used to escape as a bare 500 (TypeError / AttributeError).
        for bad in ([{"verdict": "OK", "problem": "x", "creationTimeSeconds": "y"}, {"verdict": "OK", "id": 1}], None, "oops"):
            with mock.patch.object(cf, "fetch_status", return_value=bad), mock.patch.object(web, "CF_COOLDOWN", 0):
                r = self.c.post("/api/asha/codeforces", json={"handle": "tourist"})
            self.assertEqual(r.status_code, 502, bad)
            self.assertIn("Codeforces request failed", r.json()["detail"])

    def test_codeforces_cooldown_per_user(self):
        with mock.patch.object(cf, "fetch_status", return_value=[]) as fetch:
            self.assertEqual(self.c.post("/api/asha/codeforces", json={"handle": "tourist"}).status_code, 200)
            self.assertEqual(self.c.post("/api/asha/codeforces", json={"handle": "tourist"}).status_code, 429)
            self.assertEqual(self.c.post("/api/ravi/codeforces", json={"handle": "tourist"}).status_code, 200)
        self.assertEqual(fetch.call_count, 2)   # the refused request never reached Codeforces

    def test_page_does_not_refill_goal_form_on_skills_save(self):
        # The page is not executed in tests; this guards the specific call sites.
        page = self.c.get("/").text
        self.assertEqual(page.count("loadReport({fillForm: false})"), 3)   # save goal, save skills, status change


if __name__ == "__main__":
    unittest.main()
