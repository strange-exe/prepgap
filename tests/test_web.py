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
from prepgap import store as store_module

SAMPLE = (pathlib.Path(__file__).parent.parent / "data" / "skills_sample.txt").read_text()


def time_after_cooldown():
    """A value for time.monotonic that is past the per-account sync cooldown, whatever the real clock says."""
    import time
    return time.monotonic() + 10 * web.CF_COOLDOWN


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
        # demo has three, the paste card has one to the front page; the rest are built
        # in JS): a link loads nothing by itself.
        self.assertNotRegex(r.text, r"""src\s*=\s*["']https?://""")
        self.assertNotRegex(r.text, r"""<(?!a\s)[a-z]+\b[^>]*\shref\s*=\s*["']https?://""")
        outbound = re.findall(r"""<a\s[^>]*href="(https?://[^"]*)"[^>]*>""", r.text)
        self.assertTrue(outbound)
        for tag in re.finditer(r"""<a\s[^>]*href="https?://[^"]*"[^>]*>""", r.text):
            # A problem, or LeetCode's front page (the paste card's "Open LeetCode"). Nothing else.
            self.assertRegex(tag.group(0), r'href="https://leetcode\.com/(problems/[a-z0-9-]+/)?"')
            self.assertIn('rel="noopener noreferrer"', tag.group(0))
        self.assertNotIn("@import", r.text)
        # Nothing inline: the Content-Security-Policy would block it anyway, and
        # this catches it in a test instead of in a browser console.
        self.assertNotRegex(r.text, r"<script(?![^>]*\bsrc=)")
        self.assertNotIn("<style", r.text)
        self.assertNotRegex(r.text, r"""\sstyle\s*=|\son[a-z]+\s*=""")
        for path in ("/static/app.js", "/static/net.js", "/static/app.css", "/static/theme.js", "/static/landing.js",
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
        # The signed-in app's typeface is served the same way, with its own licence file beside it.
        self.assertIn('url("/fonts/ArchivoVariable.woff2")', page)
        r = self.c.get("/fonts/ArchivoVariable.woff2")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.content[:4], b"wOF2")
        self.assertEqual(r.headers["x-content-type-options"], "nosniff")
        self.assertIn("content-security-policy", r.headers)
        licence = self.c.get("/fonts/OFL-Archivo.txt").text
        self.assertIn("SIL Open Font License", licence)
        self.assertIn("Archivo Project Authors", licence)
        # The page's one typeface is preloaded by the page itself (the landing page uses it too).
        self.assertIn('<link rel="preload" href="/fonts/ArchivoVariable.woff2" as="font" type="font/woff2" crossorigin>', self.c.get("/").text)
        self.assertNotRegex(page, r'url\((?!"/fonts/)')                    # no font, and nothing else, from another host
        self.assertEqual(self.c.get("/fonts/../index.html").status_code, 404)

    def test_old_label_urls_are_gone(self):
        # /api/<name>/... was the pre-account scheme. No route takes a user from the URL now.
        self.assertEqual(self.c.get("/api/asha/report").status_code, 404)
        self.assertEqual(self.c.post("/api/asha/skills", json={"text": SAMPLE}).status_code, 404)

    def test_skills_rejects_unparseable_paste(self):
        self.assertEqual(self.c.post("/api/me/skills", json={"text": "hello"}).status_code, 422)
        self.assertFalse(self.c.get("/api/me/report").json()["has_skills"])

    def test_report_says_when_the_paste_was_saved_and_whether_it_is_the_example(self):
        rep = self.c.get("/api/me/report").json()
        self.assertIsNone(rep["skills_saved"])
        self.assertFalse(rep["example_data"])
        self.paste()
        rep = self.c.get("/api/me/report").json()
        self.assertRegex(rep["skills_saved"], r"^\d{4}-\d{2}-\d{2}T")
        # SAMPLE is data/skills_sample.txt, the text behind "Use example data": the page marks such a report.
        self.assertTrue(rep["example_data"])
        self.c.post("/api/me/skills", json={"text": "Array x3\nString x2"})
        self.assertFalse(self.c.get("/api/me/report").json()["example_data"])
        # Another user's paste does not change this one's answer.
        other = self.signed_in("ravi")
        self.assertIsNone(other.get("/api/me/report").json()["skills_saved"])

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

    # --- targets the user edits ------------------------------------------------
    def row(self, topic, client=None):
        rep = (client or self.c).get("/api/me/report").json()
        return next(g for g in rep["gaps"] if g["topic"] == topic)

    def set_target(self, topic, target):
        return self.c.post("/api/me/targets", json={"topic": topic, "target": target})

    def stored_targets(self):
        return (self.store.get_profile(self.uid) or {}).get("targets")

    def test_an_edited_target_is_scored_and_marked_in_the_report(self):
        others = [g["topic"] for g in self.c.get("/api/me/report").json()["gaps"] if g["topic"] != "Graph"]
        self.c.post("/api/me/skills", json={"text": "Graph x5\n" + "\n".join(f"{t} x999" for t in others)})
        before = self.row("Graph")
        self.assertEqual((before["target"], before["estimate"], before["edited"]), (15, 15, False))
        self.assertEqual((before["gap"], before["priority"]), (0.67, 3.33))
        r = self.set_target("Graph", 20)
        self.assertEqual((r.status_code, r.json()), (200, {"topic": "Graph", "target": 20, "estimate": 15,
                                                           "edited": True, "targets": {"Graph": 20}}))
        after = self.row("Graph")
        self.assertEqual((after["target"], after["estimate"], after["edited"], after["weight"]), (20, 15, True, 5))
        self.assertEqual((after["gap"], after["priority"]), (0.75, 3.75))      # recomputed against 20
        rep = self.c.get("/api/me/report").json()
        self.assertEqual(rep["profile"]["targets"], {"Graph": 20})
        self.assertEqual(rep["edited_targets"], 1)
        self.assertEqual(rep["target_limits"], {"min": 1, "max": 500})
        self.assertTrue(rep["provisional"])
        self.assertEqual([g["topic"] for g in rep["gaps"] if g["edited"]], ["Graph"])
        self.assertTrue(all(g["estimate"] == g["target"] for g in rep["gaps"] if not g["edited"]))
        # A target at or below the count is met: the topic leaves practice.
        self.assertEqual([p["topic"] for p in rep["practice"]], ["Graph"])
        self.assertEqual(self.set_target("Graph", 5).status_code, 200)
        rep = self.c.get("/api/me/report").json()
        self.assertEqual(self.row("Graph")["priority"], 0)
        self.assertEqual(rep["practice"], [])

    def test_a_target_can_be_set_before_the_plan_form_was_ever_saved(self):
        self.assertIsNone(self.store.get_profile(self.uid))
        self.assertEqual(self.set_target("Trie", 2).json()["target"], 2)        # below the floor for estimates: allowed
        self.assertEqual(self.store.get_profile(self.uid),
                         {"role": "sde-general", "weeks": 12, "companies": {}, "targets": {"Trie": 2}})

    def test_a_short_name_lands_on_the_skills_panel_label(self):
        r = self.set_target(" dp ", 12)
        self.assertEqual((r.json()["topic"], r.json()["targets"]), ("Dynamic Programming", {"Dynamic Programming": 12}))
        self.assertEqual(self.row("Dynamic Programming")["target"], 12)

    def test_a_target_is_reset_by_null_and_by_typing_the_estimate_back(self):
        self.set_target("Graph", 20)
        self.set_target("Tree", 30)
        r = self.set_target("Graph", None)
        self.assertEqual(r.json(), {"topic": "Graph", "target": 15, "estimate": 15, "edited": False,
                                    "targets": {"Tree": 30}})
        r = self.set_target("Tree", 25)                     # 25 IS the estimate: nothing is left to mark
        self.assertEqual((r.json()["edited"], r.json()["targets"]), (False, {}))
        self.assertEqual(self.stored_targets(), {})
        self.assertFalse(self.row("Tree")["edited"])
        # Resetting what was never edited, or leaving the field out, is the same harmless answer.
        self.assertEqual(self.set_target("Array", None).json()["target"], 40)
        self.assertEqual(self.c.post("/api/me/targets", json={"topic": "Array"}).json()["edited"], False)

    def test_reset_all_returns_every_target_to_its_estimate(self):
        self.set_target("Graph", 20)
        self.set_target("Trie", 4)
        r = self.c.post("/api/me/targets/reset", json={})
        self.assertEqual((r.status_code, r.json()), (200, {"targets": {}, "reset": ["Graph", "Trie"]}))
        rep = self.c.get("/api/me/report").json()
        self.assertEqual((rep["edited_targets"], rep["profile"]["targets"]), (0, {}))
        self.assertEqual((self.row("Graph")["target"], self.row("Trie")["target"]), (15, 5))
        self.assertEqual(self.c.post("/api/me/targets/reset", json={}).json(), {"targets": {}, "reset": []})

    def test_bad_targets_are_refused_and_nothing_is_stored(self):
        self.set_target("Graph", 20)
        for topic, target in (("Graph", 0), ("Graph", 501), ("Graph", -3), ("Graph", True), ("Graph", "20"),
                              ("Graph", 20.5), ("Graph", 20.0), ("Graph", 10 ** 40), ("Graph", [20]),
                              ("", 20), ("x" * 61, 20), (None, 20), (7, 20)):
            r = self.set_target(topic, target)
            self.assertEqual(r.status_code, 422, (topic, target))
            # The reply says where and what, and repeats nothing that was sent.
            self.assertNotIn("x" * 61, r.text)
            self.assertNotIn("input", r.json()["detail"][0])
        for topic in ("Segment Tree", "Monotonic Stack", "Dynamic Programing", "__proto__", "x" * 60):
            r = self.set_target(topic, 9)
            self.assertEqual((r.status_code, r.json()["detail"]),
                             (422, "That topic is not in your goal. Add it under a company first, or choose another role."),
                             topic)
            self.assertEqual(self.set_target(topic, None).status_code, 422)
        self.assertEqual(self.c.post("/api/me/targets", json={"Graph": 30}).status_code, 422)
        self.assertEqual(self.c.post("/api/me/targets", content="{not json",
                                     headers={"Content-Type": "application/json"}).status_code, 422)
        self.assertEqual(self.stored_targets(), {"Graph": 20})
        self.assertEqual(self.set_target("Graph", 1).json()["target"], 1)       # the bounds themselves are fine
        self.assertEqual(self.set_target("Graph", 500).json()["target"], 500)

    def test_a_topic_the_user_listed_under_a_company_can_be_edited(self):
        self.c.post("/api/me/profile", json={"companies": {"Acme": ["Monotonic Stack"]}})
        r = self.set_target("monotonic   stack", 12)        # spacing is normalised, the label kept as typed
        self.assertEqual(r.status_code, 422)                # ... but case is not: only known labels fold case
        r = self.set_target("Monotonic   Stack", 12)
        self.assertEqual((r.status_code, r.json()["topic"], r.json()["estimate"]), (200, "Monotonic Stack", 8))
        self.assertEqual(self.row("Monotonic Stack")["target"], 12)

    def test_the_number_of_edited_targets_is_capped(self):
        with mock.patch.object(web, "MAX_TARGET_OVERRIDES", 2):
            self.assertEqual(self.set_target("Graph", 20).status_code, 200)
            self.assertEqual(self.set_target("Trie", 4).status_code, 200)
            r = self.set_target("Tree", 30)
            self.assertEqual((r.status_code, r.json()["detail"]), (422, "At most 2 edited targets. Reset one first."))
            self.assertEqual(self.set_target("Graph", 21).status_code, 200)     # changing one that is stored still works
            self.assertEqual(self.set_target("Trie", None).status_code, 200)
            self.assertEqual(self.set_target("Tree", 30).status_code, 200)      # room again
        self.assertEqual(self.stored_targets(), {"Graph": 21, "Tree": 30})

    def test_saving_the_plan_form_keeps_edited_targets(self):
        self.set_target("Graph", 20)
        r = self.c.post("/api/me/profile", json={"role": "sde-general", "weeks": 12, "companies": {"Acme": ["Graph"]}})
        self.assertEqual(r.json()["profile"], {"role": "sde-general", "weeks": 12, "companies": {"Acme": ["Graph"]},
                                               "targets": {"Graph": 20}})
        self.assertEqual(r.json()["dropped_targets"], [])
        # A body that tries to set targets through the form is not a way in.
        self.c.post("/api/me/profile", json={"role": "sde-general", "weeks": 12, "targets": {"Array": 1}})
        self.assertEqual(self.stored_targets(), {"Graph": 20})

    def test_changing_the_weeks_moves_estimates_but_not_edited_targets(self):
        self.set_target("Graph", 20)
        r = self.c.post("/api/me/profile", json={"role": "sde-general", "weeks": 4})
        self.assertEqual(r.json()["dropped_targets"], [])
        graph, array = self.row("Graph"), self.row("Array")
        self.assertEqual((graph["target"], graph["estimate"], graph["edited"]), (20, 8, True))
        self.assertEqual((array["target"], array["estimate"], array["edited"]), (20, 20, False))
        # 8 is the estimate now, so typing 8 is a reset; 15 (the old estimate) would be an edit.
        self.assertFalse(self.set_target("Graph", 8).json()["edited"])
        self.assertTrue(self.set_target("Graph", 15).json()["edited"])

    def test_an_edited_target_goes_with_its_topic_and_the_reply_says_so(self):
        self.c.post("/api/me/profile", json={"role": "competitive", "companies": {"Acme": ["Monotonic Stack"]}})
        for topic in ("Segment Tree", "Monotonic Stack", "Graph"):
            self.assertEqual(self.set_target(topic, 33).status_code, 200)
        r = self.c.post("/api/me/profile", json={"role": "sde-general", "weeks": 12})
        self.assertEqual(r.json()["dropped_targets"], ["Monotonic Stack", "Segment Tree"])
        self.assertEqual(r.json()["profile"]["targets"], {"Graph": 33})
        self.assertEqual(self.stored_targets(), {"Graph": 33})
        # Going back does not bring them back: nothing was kept out of sight.
        self.c.post("/api/me/profile", json={"role": "competitive"})
        self.assertEqual((self.row("Segment Tree")["target"], self.row("Segment Tree")["edited"]), (6, False))

    def test_an_edited_target_does_not_change_which_topics_count_as_missing(self):
        before = self.c.post("/api/me/skills", json={"text": "Array x30"}).json()["missing_goal_topics"]
        self.set_target("Graph", 1)
        self.set_target("Array", 2)
        self.assertEqual(self.c.post("/api/me/skills", json={"text": "Array x30"}).json()["missing_goal_topics"], before)
        self.assertEqual(self.c.get("/api/me/report").json()["missing_goal_topics"], before)

    # --- progress over time ---------------------------------------------------
    def paste_on(self, day, text, client=None, **extra):
        with mock.patch.object(store_module, "_now", return_value=f"{day}T10:00:00+00:00"):
            r = (client or self.c).post("/api/me/skills", json={"text": text, **extra})
        self.assertEqual(r.status_code, 200)

    def history(self, client=None):
        r = (client or self.c).get("/api/me/history")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.headers["cache-control"], "no-store")
        return r.json()

    def test_history_without_a_paste_is_empty_not_an_error(self):
        h = self.history()
        self.assertEqual((h["points"], h["change"], h["topics"], h["snapshots"], h["days"]), ([], None, [], 0, 0))
        self.assertEqual((h["goal_topics"], h["target_total"]), (21, 348))      # the default goal
        self.assertEqual((h["provisional"], h["scored_against"], h["truncated"]), (True, "current-goal", False))
        self.assertEqual((h["max_snapshots"], h["max_points"]), (200, 90))

    def test_history_with_one_paste_is_one_point_and_no_trend(self):
        self.paste_on("2026-12-01", "Array x12\nGraph x4", difficulty={"Easy": 9, "Medium": 6, "Hard": 1})
        h = self.history()
        self.assertEqual(len(h["points"]), 1)
        p = h["points"][0]
        rep = self.c.get("/api/me/report").json()
        self.assertEqual(p["covered"], sum(min(g["solved"], g["target"]) for g in rep["gaps"]))   # same score as the report
        self.assertEqual((p["day"], p["pastes"], p["tag_counts"], p["problems"]), ("2026-12-01", 1, 16, 16))
        self.assertEqual(p["missing_goal_topics"], len(rep["missing_goal_topics"]))
        self.assertEqual((h["change"], h["topics"]), (None, []))

    def test_history_with_two_days_reports_the_change_and_what_moved(self):
        self.paste_on("2026-12-01", "Array x12\nGraph x4")
        self.paste_on("2026-12-08", "Array x12\nGraph x1")            # corrected the same day:
        self.paste_on("2026-12-08", "Array x50\nGraph x9\nMath x7")  # the last paste of the day counts
        h = self.history()
        self.assertEqual([(p["day"], p["pastes"]) for p in h["points"]], [("2026-12-01", 1), ("2026-12-08", 2)])
        self.assertEqual((h["snapshots"], h["days"]), (3, 2))
        c = h["change"]
        self.assertEqual((c["from"], c["to"], c["days"]), ("2026-12-01", "2026-12-08", 7))
        # Array 12 -> 50 against a target of 40: 28 close the gap, 10 go past it. Graph 4 -> 9: 5. Math is outside the goal.
        self.assertEqual((c["covered"], c["closing"], c["past_target"], c["off_goal"], c["tag_counts"]), (33, 33, 10, 7, 50))
        self.assertEqual(h["points"][1]["covered"] - h["points"][0]["covered"], 33)
        self.assertEqual([(m["topic"], m["first"], m["last"], m["closed"], m["counts"]) for m in h["topics"]],
                         [("Array", 12, 50, 28, [12, 50]), ("Graph", 4, 9, 5, [4, 9])])

    def test_history_is_scored_against_the_goal_as_it_is_now(self):
        self.paste_on("2026-12-01", "Array x12\nGraph x4")
        self.paste_on("2026-12-08", "Array x30\nGraph x9")
        before = self.history()
        # An edited target moves every point, old ones included: a level shift, not a slope.
        self.set_target("Array", 10)
        edited = self.history()
        self.assertEqual(edited["target_total"], before["target_total"] - 30)
        self.assertEqual([p["covered"] for p in edited["points"]], [10 + 4, 10 + 9])
        self.assertEqual(edited["change"]["covered"], 5)
        # So does another role.
        self.c.post("/api/me/profile", json={"role": "data-analyst", "weeks": 12})
        role = self.history()
        self.assertNotEqual(role["target_total"], before["target_total"])
        self.assertEqual(role["goal_topics"], len(self.c.get("/api/me/report").json()["gaps"]))
        self.assertEqual([p["day"] for p in role["points"]], [p["day"] for p in before["points"]])

    def test_history_belongs_to_one_account(self):
        other = self.signed_in("ravi")
        self.paste_on("2026-12-01", "Array x12")
        self.paste_on("2026-12-08", "Array x30")
        self.assertEqual(self.history(other)["points"], [])
        self.paste_on("2026-12-03", "Array x1", client=other)
        self.assertEqual([p["day"] for p in self.history(other)["points"]], ["2026-12-03"])
        self.assertEqual([p["day"] for p in self.history()["points"]], ["2026-12-01", "2026-12-08"])

    def test_edited_targets_belong_to_one_account(self):
        other = self.signed_in("ravi")
        self.set_target("Graph", 20)
        self.assertEqual(other.post("/api/me/targets", json={"topic": "Graph", "target": 7}).json()["targets"], {"Graph": 7})
        self.assertEqual(other.post("/api/me/targets/reset", json={}).json()["reset"], ["Graph"])
        self.assertEqual(self.row("Graph")["target"], 20)
        self.assertEqual(self.row("Graph", other)["target"], 15)

    def test_a_stored_target_that_is_not_usable_is_ignored_not_fatal(self):
        # Written past the routes, as an older or hand-edited row might be.
        self.store.save_profile(self.uid, {"role": "backend", "targets": {"Graph": 0, "Tree": "9", "Nope": 5, "Trie": 6}})
        rep = self.c.get("/api/me/report")
        self.assertEqual(rep.status_code, 200)
        self.assertEqual((self.row("Graph")["target"], self.row("Tree")["edited"], self.row("Trie")["target"]), (12, False, 6))
        self.assertEqual(rep.json()["edited_targets"], 1)   # "Nope" is not a goal topic: not counted, not shown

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
        rep = self.c.get("/api/me/report").json()
        self.assertEqual(rep["cf_handle"], "tourist")
        # The result is kept, with its time: a reload shows it without another sync.
        self.assertEqual(rep["cf_sync"]["synced"], body["synced"])
        self.assertRegex(body["synced"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\+00:00$")
        self.assertEqual(rep["cf_sync"]["result"], {k: v for k, v in body.items() if k != "synced"})

    def test_a_later_sync_replaces_the_saved_result_and_a_failed_one_keeps_it(self):
        self.assertIsNone(self.c.get("/api/me/report").json()["cf_sync"])
        with mock.patch.object(cf, "fetch_status", return_value=[]), mock.patch.object(cf, "suggest", return_value=[]):
            self.c.post("/api/me/codeforces", json={"handle": "first_one"})
        with mock.patch.object(web.time, "monotonic", return_value=time_after_cooldown()), \
                mock.patch.object(cf, "fetch_status", side_effect=OSError("down")):
            self.assertEqual(self.c.post("/api/me/codeforces", json={"handle": "second"}).status_code, 502)
        rep = self.c.get("/api/me/report").json()
        self.assertEqual((rep["cf_handle"], rep["cf_sync"]["result"]["handle"]), ("first_one", "first_one"))
        with mock.patch.object(web.time, "monotonic", return_value=2 * time_after_cooldown()), \
                mock.patch.object(cf, "fetch_status", return_value=[]), mock.patch.object(cf, "suggest", return_value=[]):
            self.assertEqual(self.c.post("/api/me/codeforces", json={"handle": "second"}).status_code, 200)
        rep = self.c.get("/api/me/report").json()
        self.assertEqual((rep["cf_handle"], rep["cf_sync"]["result"]["handle"]), ("second", "second"))
        self.assertEqual(len(self.store._read('SELECT * FROM cf_sync WHERE "user" = ?', (self.uid,))), 1)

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
        rep = self.c.get("/api/me/report").json()
        self.assertEqual((rep["cf_handle"], rep["cf_sync"]), (None, None))
        r = self.c.post("/api/me/codeforces", json={"handle": "a b"})
        self.assertEqual(r.status_code, 422)
        # A sentence that states the rule, since the page shows it under the field.
        self.assertEqual(r.json()["detail"], "Enter a Codeforces handle: 3 to 24 letters, digits, dots, hyphens or underscores.")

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

    def test_an_unknown_topic_is_asked_about_before_the_goal_is_saved(self):
        self.paste()
        before = self.store.get_profile(self.uid)
        body = {"role": "backend", "weeks": 6, "companies": {"Acme": ["Graph", "Grph", "DP", "Monotonic  Stack"]}}
        # The page sends the spellings already confirmed (none yet): nothing is stored, each one is named.
        r = self.c.post("/api/me/profile", json={**body, "keep_unknown": []}).json()
        self.assertIs(r["saved"], False)
        self.assertEqual(r["confirm"], [{"topic": "Grph", "suggestion": "Graph"},
                                        {"topic": "Monotonic Stack", "suggestion": None}])
        self.assertNotIn("profile", r)
        self.assertEqual(self.store.get_profile(self.uid), before)
        # One confirmed (any case, any spacing), one not: still nothing stored, only the open one is asked.
        r = self.c.post("/api/me/profile", json={**body, "keep_unknown": ["monotonic stack"]}).json()
        self.assertEqual([c["topic"] for c in r["confirm"]], ["Grph"])
        self.assertEqual(self.store.get_profile(self.uid), before)
        # Both confirmed: saved, and the report marks them as custom, without a LeetCode link.
        r = self.c.post("/api/me/profile", json={**body, "keep_unknown": ["Monotonic Stack", "GRPH"]}).json()
        self.assertIs(r["saved"], True)
        self.assertEqual(r["unknown_topics"], ["Grph", "Monotonic Stack"])
        rep = self.c.get("/api/me/report").json()
        custom = {g["topic"] for g in rep["gaps"] if g["custom"]}
        self.assertEqual(custom, {"Grph", "Monotonic Stack"})
        for entry in rep["practice"]:
            self.assertEqual(entry["topic_url"] is None, entry["topic"] in custom, entry["topic"])
            self.assertEqual(entry["custom"], entry["topic"] in custom)
        # The gap rows say the same: a typed topic has no LeetCode link, every other row has one.
        for g in rep["gaps"]:
            self.assertEqual(g["topic_url"] is None, g["topic"] in custom, g["topic"])
        # A client that does not send the list keeps the old behaviour: saved, and reported.
        r = self.c.post("/api/me/profile", json={"companies": {"Acme": ["Grph"]}}).json()
        self.assertEqual((r["saved"], r["unknown_topics"]), (True, ["Grph"]))
        # Known names and short forms are never asked about.
        r = self.c.post("/api/me/profile", json={"companies": {"Acme": ["dp", "Heap", "graph"]}, "keep_unknown": []}).json()
        self.assertEqual((r["saved"], r["unknown_topics"]), (True, []))

    def test_the_list_of_confirmed_spellings_is_bounded(self):
        r = self.c.post("/api/me/profile", json={"keep_unknown": ["x" * 61]})
        self.assertEqual(r.status_code, 422)
        self.assertNotIn("x" * 61, r.text)          # the rejected text is not sent back
        self.assertEqual(self.c.post("/api/me/profile", json={"keep_unknown": ["x"] * 601}).status_code, 422)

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
        # save goal, save skills, import by username, status change, one target saved, all targets reset,
        # and the Undo after an import
        self.assertEqual(js.count("loadReport({fillForm: false})"), 7)
        self.assertEqual(js.count("loadReport("), 10)   # plus the definition, retry and the load after sign-in, which refill

    def test_page_lets_a_target_be_edited_and_says_what_is_an_estimate(self):
        page = self.c.get("/").text
        card = page[page.index('id="plan-targets"'):page.index('class="card acct"')]
        self.assertIn("estimates, not measured", card)                       # the defaults are labelled as estimates
        self.assertNotIn("Change the goal above to change them", page)       # the old "you cannot edit this" wording
        for needed in ('<ul class="tgts" id="targets">', 'id="targetsReset"', 'id="targetsMsg" class="msg" role="status"',
                       'id="targetsErr" class="err" role="alert"', 'id="targetsHow"'):
            self.assertIn(needed, card)
        # Each "Edit them in Your plan" now lands on the card where they can be edited.
        # Overview's "How this is scored" and the one note under both Focus tabs.
        self.assertEqual(page.count('data-anchor="plan-targets">Your plan</a>'), 2)
        # Those two, Overview's "Sources and limits", and the line above the targets themselves.
        self.assertEqual(page.count("<span data-est-note>Targets are estimates.</span>"), 4)
        self.assertIn('<p class="help"><span data-est-note>Targets are estimates.</span>', card)
        # How the estimates are made is behind a labelled fold in the same card; the boxes still point at the instructions.
        fold = card[card.index('<details class="fold" id="targetsFold">'):card.index("</details>")]
        self.assertIn("<summary>How targets are set</summary>", fold)
        self.assertIn("estimates, not measured", fold)
        self.assertIn('id="targetsHow"', fold)
        js = self.c.get("/static/app.js").text
        self.assertIn('api("/api/me/targets", {topic, target}, ', js)
        self.assertIn('api("/api/me/targets/reset", {})', js)
        # Each box has a label, and its note, its own message line and the instructions as description.
        self.assertIn('el("label", {class: "tg-n", for: `tgt-${i}`}', js)
        self.assertIn('"aria-describedby": `tgt-d-${i} tgt-f-${i} targetsHow`', js)

    def test_page_has_the_progress_chart_and_says_what_it_is_scored_against(self):
        # The page is not executed in tests; this guards the markup and the call sites.
        page = self.c.get("/").text
        # The line chart gave way to the scale under the figure, the "Since" block and a table of saved days.
        # What the readings are scored against is said in "How this is scored", under the gap map.
        self.assertIn('<section class="ov-since" id="trendCard" aria-labelledby="h-trend">', page)
        self.assertIn('<h3 id="h-trend" tabindex="-1">Since your first saved day</h3>', page)   # links to the block still land on its heading
        fold = page[page.index('<details class="fold" id="scoreFold">'):page.index('<div class="ov-band"')]
        self.assertIn("scored against your goal as it is today", fold)      # a goal edit is not progress
        self.assertIn("<span data-est-note>Targets are estimates.</span>", fold)
        self.assertIn("topic counts", fold)
        self.assertIn("UTC", fold)
        self.assertNotIn("style=", page[page.index('<div class="ov" data-full>'):page.index("<!-- ---- Focus ---- -->")])
        js = self.c.get("/static/app.js").text
        self.assertEqual(js.count('api("/api/me/history")'), 1)
        self.assertIn("First reading, ${dayLabel(last.day)}. A change shows once you", js)   # one saved day is not drawn as a change
        self.assertIn('"Saved days, as a table"', js)                       # the same numbers without the picture
        self.assertIn("`${total}, an estimate`", js)                        # the end of the scale is today's goal, an estimate
        self.assertIn("if (rep.has_skills) loadHistory();", js)             # asked for again after every report
        # Colours from tokens only and nothing that moves: tests/test_overview.py checks the Overview's rules.

    def test_page_script_takes_the_user_from_the_session_only(self):
        js = self.c.get("/static/app.js").text
        # report, history, export, profile, skills, leetcode/import, progress, hint, codeforces, targets, targets/reset,
        # and since the lists: leetcode/problems, leetcode/daily, and progress once more (the Undo after an import)
        self.assertEqual(js.count('"/api/me/'), 14)
        self.assertEqual(js.count('api("/api/me/progress"'), 2)
        self.assertEqual(js.count('"/api/me/leetcode/import"'), 1)
        self.assertNotIn("`/api/${", js)              # no URL is built from a name any more
        self.assertNotIn("prepgap-user", js)          # and no user name is kept in localStorage
        # Server and user text is never parsed as HTML, and the CSP forbids eval.
        for banned in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval("):
            self.assertNotIn(banned, js)


if __name__ == "__main__":
    unittest.main()
