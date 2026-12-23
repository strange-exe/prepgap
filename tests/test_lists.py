"""The routes that serve public LeetCode lists from the server's shared copy
(/api/me/leetcode/daily and /api/me/leetcode/problems), what an import does
with the recent accepted submissions, tracking a problem that is not in the
catalogue, and what the topic tags change in the goal form.

NOTHING here contacts LeetCode or any other host: `leetcode._open` is
replaced by tests/lc_fake.py, which also counts what was asked. A request the
test did not expect fails it. Titles, slugs, dates and counts are made up,
apart from a few slugs of prepgap's own catalogue.
"""
import json
import os
import time
import unittest
from datetime import datetime, timezone
from unittest import mock

from fastapi.testclient import TestClient

import lc_fake
import support
from lc_fake import FakeLeetCode
from prepgap import lccache, leetcode, web
from prepgap.goals import PRESETS, Profile, base_goal
from prepgap import store as store_module
from prepgap.store import USER_TABLES
from test_auth import PW, Base
from test_leetcode import MARK, http_error

DAILY = "/api/me/leetcode/daily"
PROBLEMS = "/api/me/leetcode/problems"
IMPORT = "/api/me/leetcode/import"
NOON = int(datetime(2026, 12, 23, 12, 0, tzinfo=timezone.utc).timestamp())
DAY = 24 * 3600
UNAVAILABLE = {"available": False, "code": "unavailable", "detail": web.LC_LIST_UNAVAILABLE}
OFF = {"detail": web.LC_LIST_ERRORS["not_available"][1], "code": "not_available"}


def topic_answer(variables):
    """What the fake says a topic holds: by tag slug."""
    (tag,) = variables["filters"]["tags"]
    if tag == "array":
        rows = [lc_fake.question("two-sum", "Two Sum (as LeetCode titles it)", "Easy", number="1", tags=(("Array", "array"), ("Hash Table", "hash-table"))),
                lc_fake.question("made-up-easy", difficulty="Easy", number="902", tags=(("Array", "array"),)),
                lc_fake.question("made-up-paid", difficulty="Easy", paid=True, number="903"),
                lc_fake.question("made-up-medium", difficulty="Medium", number="904", tags=(("Array", "array"), ("Trie", "trie"))),
                lc_fake.question("made-up-hard", "<img src=x onerror=alert(1)> \"Hard\" & co", "Hard", number="905")]
        return lc_fake.problems(rows, total=61)
    if tag == "made-up-topic":
        return lc_fake.problems([lc_fake.question(f"made-up-{i}", number=str(1000 + i), tags=(("Made Up Topic", "made-up-topic"),))
                                 for i in range(30)], total=30)
    return lc_fake.problems([lc_fake.question("made-up-" + tag, tags=())], total=1)


class ListBase(Base):
    def setUp(self):
        super().setUp()
        os.environ.pop("PREPGAP_LEETCODE_IMPORT", None)
        self.clock = NOON
        self.a = self.signup("asha")
        self.b = self.signup("ravi")

    def fake(self, **answers):
        answers.setdefault("tags", lc_fake.tags())
        answers.setdefault("problems", topic_answer)
        answers.setdefault("daily", lambda v: lc_fake.daily(web_day(self.clock)))
        return FakeLeetCode(**answers)

    def snapshot(self):
        return {t: self.store._read(f'SELECT * FROM {t} ORDER BY 1, 2', ()) for t in USER_TABLES}


def web_day(seconds: int) -> str:
    return datetime.fromtimestamp(seconds, timezone.utc).date().isoformat()


class DailyRouteTest(ListBase):
    def test_the_answer(self):
        self.a.post("/api/me/skills", json={"text": "Array x500\nTrie x1"})
        tags = (("Trie", "trie"), ("Array", "array"), ("Made Up Topic", "made-up-topic"))
        with self.fake(daily=lc_fake.daily("2026-12-23", "made-up-daily", title="Made Up Daily", difficulty="Hard",
                                           number="2262", tags=tags)) as lc:
            r = self.a.get(DAILY)
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(lc.calls, [("daily", {})])
        self.assertEqual(r.json(), {
            "available": True, "date": "2026-12-23", "stale": False, "fetched": "2026-12-23T12:00:00+00:00",
            "problem": {"slug": "made-up-daily", "title": "Made Up Daily", "difficulty": "Hard",
                        "url": "https://leetcode.com/problems/made-up-daily/", "status": "todo", "max_hint": 0, "hints": [],
                        "number": "2262", "tags": ["Trie", "Array", "Made Up Topic"], "paid_only": False, "in_catalogue": False},
            # Trie is in the goal and under its target (1 of 5); Array is in the goal and past it; the third is not in the goal.
            "goal": {"has_skills": True, "in_goal": ["Trie", "Array"],
                     "under_target": [{"topic": "Trie", "solved": 1, "target": 5, "in_paste": True}]},
            "provisional": True})
        self.assertEqual(r.headers["cache-control"], "no-store")

    def test_one_request_serves_every_user_and_every_view(self):
        with self.fake() as lc:
            for _ in range(5):
                for c in (self.a, self.b):
                    self.assertTrue(c.get(DAILY).json()["available"])
                self.clock += 600
        self.assertEqual(lc.calls, [("daily", {})])
        self.assertEqual(self.count("auth_events", "WHERE key = 'lc-global'"), 1)

    def test_what_it_means_for_this_user_is_this_user_s(self):
        self.a.post("/api/me/skills", json={"text": "Trie x1"})
        with self.fake(daily=lc_fake.daily("2026-12-23", "two-sum", tags=(("Trie", "trie"), ("Hash Table", "hash-table")))):
            self.a.get(DAILY)
            self.a.post("/api/me/progress", json={"slug": "two-sum", "status": "attempting"})
            mine, theirs = self.a.get(DAILY).json(), self.b.get(DAILY).json()
        self.assertEqual((mine["problem"]["in_catalogue"], mine["problem"]["status"]), (True, "attempting"))
        self.assertEqual(theirs["problem"]["status"], "todo")
        self.assertEqual(mine["problem"]["title"], "Two Sum")             # LeetCode's title for it, as fetched
        self.assertEqual(mine["goal"]["under_target"][0]["topic"], "Trie")
        # B saved no counts: the goal topics are named, and nothing is called "under target" on no evidence.
        self.assertEqual(theirs["goal"], {"has_skills": False, "in_goal": ["Trie", "Hash Table"], "under_target": []})

    def test_a_copy_from_yesterday_is_stale_by_date_however_young(self):
        self.clock = NOON + 12 * 3600 - 60                    # 23:59 UTC
        with self.fake() as lc:
            self.assertEqual(self.a.get(DAILY).json()["date"], "2026-12-23")
            self.clock += 120                                 # 00:01 UTC the next day: two minutes old, and stale
            got = self.a.get(DAILY).json()
            self.assertEqual((got["date"], got["stale"]), ("2026-12-24", False))
            self.assertEqual(lc.count("daily"), 2)
            self.clock += DAY - 180                           # 23:58 UTC: almost a day old, and still today's
            self.assertFalse(self.a.get(DAILY).json()["stale"])
            self.assertEqual(lc.count("daily"), 2)

    def test_when_leetcode_still_names_yesterday_it_is_said_and_not_asked_again_at_once(self):
        with self.fake(daily=lc_fake.daily("2026-12-22")) as lc:
            got = self.a.get(DAILY).json()
            self.assertEqual((got["available"], got["date"], got["stale"]), (True, "2026-12-22", True))
            for _ in range(5):
                self.clock += 600
                self.assertTrue(self.a.get(DAILY).json()["stale"])
            self.assertEqual(lc.count(), 1)
            self.clock += web.LC_DAILY_RECHECK
            lc.answers["daily"] = lc_fake.daily("2026-12-23")
            self.assertEqual(self.a.get(DAILY).json()["stale"], False)
            self.assertEqual(lc.count(), 2)

    def test_unavailable_is_a_fixed_answer_the_page_can_hide_on(self):
        for failure in (http_error(403), http_error(500), TimeoutError(MARK), b"{" + MARK.encode(),
                        lc_fake.daily("2026-12-23", "BAD SLUG"), {"data": {"activeDailyCodingChallengeQuestion": None}}):
            with self.subTest(failure=str(failure)[:40]):
                self.clock += 2 * DAY                             # past every wait the failure before left behind
                with self.fake(daily=failure) as lc, self.assertLogs("prepgap", "WARNING") as logs:
                    r = self.a.get(DAILY)
                self.assertEqual((r.status_code, r.json()), (200, UNAVAILABLE))        # 200: nothing for the console, nothing to retry
                self.assertEqual(lc.count(), 1)
                self.assertNotIn(MARK, r.text + " ".join(logs.output))

    def test_a_refusal_is_not_tried_again_by_the_next_view_or_the_next_user(self):
        with self.fake(daily=http_error(429)) as lc, self.assertLogs("prepgap", "WARNING"):
            self.assertEqual(self.a.get(DAILY).json(), UNAVAILABLE)
            for _ in range(10):
                self.clock += 60
                self.assertEqual(self.b.get(DAILY).json(), UNAVAILABLE)
                self.assertEqual(self.b.get(PROBLEMS, params={"topic": "Array"}).json(), UNAVAILABLE)   # the lists pause together
            self.assertEqual(lc.calls, [("daily", {})])

    def test_a_stale_copy_is_served_while_a_renewal_fails(self):
        with self.fake():
            first = self.a.get(DAILY).json()
        self.clock += DAY
        with self.fake(daily=http_error(503)) as lc, self.assertLogs("prepgap", "WARNING"):
            got = self.a.get(DAILY).json()
            self.assertEqual((got["available"], got["stale"], got["date"], got["problem"]), (True, True, "2026-12-23", first["problem"]))
            self.assertEqual(self.b.get(DAILY).json()["stale"], True)
            self.assertEqual(lc.count(), 1)

    def test_text_from_leetcode_is_data_and_the_link_is_built_from_the_slug(self):
        hostile = "</script><img src=x onerror=alert(1)> \u202e \"x\" & <b>"
        a = lc_fake.daily("2026-12-23", "made-up-daily", title=hostile, tags=(("<i>Tag</i>", "made-up-tag"),))
        a["data"]["activeDailyCodingChallengeQuestion"]["link"] = "https://evil.example/problems/x/"
        with self.fake(daily=a):
            r = self.a.get(DAILY)
        got = r.json()["problem"]
        self.assertEqual((got["title"], got["tags"]), (hostile, ["<i>Tag</i>"]))      # unchanged, as JSON text
        self.assertEqual(got["url"], "https://leetcode.com/problems/made-up-daily/")
        self.assertNotIn("evil", r.text)
        self.assertEqual(r.headers["content-type"], "application/json")
        self.assertEqual(r.headers["x-content-type-options"], "nosniff")

    def test_it_needs_a_session_and_writes_nothing_of_anyone_s(self):
        before = self.snapshot()
        with self.fake() as lc:
            r = self.client().get(DAILY)
            self.assertEqual((r.status_code, r.json(), lc.count()), (401, {"detail": web.NOT_SIGNED_IN}, 0))
            self.assertEqual(self.client().get(PROBLEMS, params={"topic": "Array"}).status_code, 401)
            self.assertEqual(lc.count(), 0)
            self.a.get(DAILY)
            self.a.get(PROBLEMS, params={"topic": "Array"})
            self.assertEqual(lc.count(), 3)
        # A GET here changes only the shared copy: no per-user table has a new or changed row.
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(self.a.post(DAILY, json={}).status_code, 405)
        self.assertEqual(self.a.post(PROBLEMS, json={}).status_code, 405)


class ProblemsRouteTest(ListBase):
    def get(self, client, **params):
        return client.get(PROBLEMS, params=params)

    def test_the_answer(self):
        self.a.post("/api/me/progress", json={"slug": "two-sum", "status": "solved"})
        with self.fake() as lc:
            r = self.get(self.a, topic="Array")
        self.assertEqual(r.status_code, 200, r.text)
        # The tag list first (to know the slug), then ONE request of 50 for the topic. No second page.
        self.assertEqual(lc.calls, [("tags", {}), ("problems", {"categorySlug": "", "skip": 0, "limit": 50, "filters": {"tags": ["array"]}})])
        got = r.json()
        self.assertEqual({k: v for k, v in got.items() if k != "problems"}, {
            "available": True, "topic": {"name": "Array", "slug": "array", "url": "https://leetcode.com/tag/array/"},
            "difficulty": None, "stale": False, "fetched": "2026-12-23T12:00:00+00:00",
            "total": 61, "held": 4, "matching": 4, "limit": 20})
        self.assertEqual([p["slug"] for p in got["problems"]], ["two-sum", "made-up-easy", "made-up-medium", "made-up-hard"])   # the paid one is left out
        self.assertEqual(got["problems"][0], {
            "slug": "two-sum", "title": "Two Sum (as LeetCode titles it)", "difficulty": "Easy",
            "url": "https://leetcode.com/problems/two-sum/", "status": "solved", "max_hint": 0, "hints": [], "number": "1",
            "tags": ["Array", "Hash Table"], "paid_only": False, "in_catalogue": True})
        self.assertEqual([(p["in_catalogue"], p["status"]) for p in got["problems"][1:]], [(False, "todo")] * 3)
        # A title is data: sent as it came, as JSON text; the link is built from the slug.
        self.assertEqual(got["problems"][3]["title"], "<img src=x onerror=alert(1)> \"Hard\" & co")
        self.assertEqual(got["problems"][3]["url"], "https://leetcode.com/problems/made-up-hard/")
        # Nothing but metadata was stored.
        stored = json.dumps(self.store.cache_get("problems:array")["payload"])
        self.assertNotIn("made-up-paid", stored)
        self.assertEqual(set(json.loads(stored)["problems"][0]), {"slug", "title", "difficulty", "paid_only", "number", "tags"})

    def test_a_topic_is_found_by_name_short_name_or_slug_and_sent_as_the_listed_slug(self):
        with self.fake() as lc:
            for typed, slug in (("Array", "array"), ("  arrays ", "array"), ("ARRAY", "array"), ("dp", "dynamic-programming"),
                                ("Dynamic Programming", "dynamic-programming"), ("dynamic-programming", "dynamic-programming"),
                                ("heap", "heap-priority-queue"), ("Made up  topic", "made-up-topic"), ("made-up-topic", "made-up-topic")):
                r = self.get(self.a, topic=typed)
                self.assertEqual((r.status_code, r.json()["topic"]["slug"]), (200, slug), typed)
            sent = [v["filters"]["tags"] for kind, v in lc.calls if kind == "problems"]
            self.assertEqual(sent, [["array"], ["dynamic-programming"], ["heap-priority-queue"], ["made-up-topic"]])   # each topic once

    def test_anything_else_is_a_fixed_answer_and_asks_for_no_list(self):
        wrong = {"detail": web.LC_LIST_ERRORS["unknown_topic"][1], "code": "unknown_topic"}
        with self.fake() as lc:
            for typed in ("Grph", "", " ", "no-such-tag", "array/", "../array", "array\" } query { me", "a" * 61, "a" * 5000,
                          "Array\x00", "<script>", "\u00e1rray", "%2e%2e", "array,trie", MARK):
                with self.subTest(typed=typed[:30]):
                    r = self.get(self.a, topic=typed)
                    self.assertEqual((r.status_code, r.json()), (404, wrong))
                    if typed.strip():
                        self.assertNotIn(typed[:20], r.text)
            self.assertEqual((self.a.get(PROBLEMS).status_code, self.a.get(PROBLEMS).json()), (404, wrong))      # no topic at all
            self.assertEqual(self.a.get(PROBLEMS + "?topic=Array&topic=Array").json()["topic"]["slug"], "array")
            self.assertEqual([kind for kind, _ in lc.calls], ["tags", "problems"])

    def test_difficulty_narrows_what_is_shown_and_asks_leetcode_nothing_more(self):
        with self.fake() as lc:
            self.get(self.a, topic="Array")
            asked = lc.count()
            for level, slugs in (("Easy", ["two-sum", "made-up-easy"]), ("Medium", ["made-up-medium"]), ("Hard", ["made-up-hard"])):
                got = self.get(self.b, topic="Array", difficulty=level).json()
                self.assertEqual(([p["slug"] for p in got["problems"]], got["difficulty"], got["matching"], got["held"], got["total"]),
                                 (slugs, level, len(slugs), 4, 61))
            self.assertEqual(lc.count(), asked)
            bad = {"detail": web.LC_LIST_ERRORS["bad_difficulty"][1], "code": "bad_difficulty"}
            for level in ("easy", "EASY", "", "Easy ", "Impossible", "1", MARK):
                r = self.get(self.a, topic="Array", difficulty=level)
                self.assertEqual((r.status_code, r.json()), (422, bad), level)
            # Checked before anything is looked up or fetched.
            self.assertEqual(self.get(self.a, topic="Trie", difficulty="hard").status_code, 422)
            self.assertEqual(lc.count(), asked)
        for kind, variables in lc.calls:
            self.assertNotIn("difficulty", json.dumps(variables))

    def test_at_most_twenty_are_sent(self):
        with self.fake():
            got = self.get(self.a, topic="made-up-topic").json()
        self.assertEqual((len(got["problems"]), got["held"], got["matching"], got["total"], got["limit"]), (20, 30, 30, 30, 20))
        self.assertEqual(web.LC_TOPIC_SHOWN, 20)
        self.assertEqual([p["slug"] for p in got["problems"]], [f"made-up-{i}" for i in range(20)])

    def test_once_a_day_per_topic_and_once_a_week_for_the_tags_whoever_asks(self):
        with self.fake() as lc:
            for hour in range(24):
                for c in (self.a, self.b):
                    self.assertTrue(self.get(c, topic="Array").json()["available"])
                self.clock += 3600 - 1
            self.assertEqual([kind for kind, _ in lc.calls], ["tags", "problems"])
            self.clock += 24                                   # a day after the first fetch
            self.get(self.b, topic="Array")
            self.assertEqual([kind for kind, _ in lc.calls], ["tags", "problems", "problems"])
            self.clock += 5 * DAY
            self.get(self.a, topic="Array")
            self.assertEqual(lc.count("tags"), 1)              # six days: the tags are still good
            self.clock += DAY
            self.get(self.a, topic="Array")
            self.assertEqual(lc.count("tags"), 2)
        self.assertEqual((web.LC_TOPIC_AGE, web.LC_TAGS_AGE), (DAY, 7 * DAY))
        self.assertEqual(self.count("auth_events", "WHERE key = 'lc-global'"), lc.count())     # each took a slot of the app-wide cap

    def test_a_stale_list_is_served_while_leetcode_does_not_answer_and_none_is_unavailable(self):
        with self.fake():
            first = self.get(self.a, topic="Array").json()
        self.clock += DAY + 1
        with self.fake(problems=http_error(403)) as lc, self.assertLogs("prepgap", "WARNING"):
            got = self.get(self.a, topic="Array").json()
            self.assertEqual((got["stale"], got["problems"], got["fetched"]), (True, first["problems"], first["fetched"]))
            # A topic never fetched has no copy to fall back on.
            self.assertEqual(self.get(self.a, topic="Trie").json(), UNAVAILABLE)
            self.assertEqual(lc.count(), 1)                    # and after the refusal nothing more was asked

    def test_without_leetcode_s_tag_list_the_shipped_seed_resolves_topics(self):
        with self.fake(tags=http_error(500)) as lc, self.assertLogs("prepgap", "WARNING"):
            # The tag fetch fails; the seed knows Array (slug derived from the name), so the topic resolves.
            # Its list is not fetched in the pause that follows the failure: unavailable, honestly.
            r = self.get(self.a, topic="Array")
            self.assertEqual((r.status_code, r.json()), (200, UNAVAILABLE))
            self.assertEqual(self.get(self.a, topic="Made Up Topic").status_code, 404)     # not in the seed
            self.assertEqual(lc.calls, [("tags", {})])
            self.clock += lccache.PAUSE_FAILED
            got = self.get(self.a, topic="Array").json()       # the tags are left alone for the retry gap; the topic is asked
            self.assertEqual((got["available"], got["topic"]), (True, {"name": "Array", "slug": "array", "url": "https://leetcode.com/tag/array/"}))
            self.assertEqual([kind for kind, _ in lc.calls], ["tags", "problems"])

    def test_a_tag_list_from_the_table_is_checked_again_before_a_slug_is_used(self):
        # Whatever is in the shared table, only a well-formed slug is ever sent or put into a link.
        self.store.cache_store("tags", {"tags": [{"name": "Array", "slug": "../../u/someone"}, {"name": "Trie", "slug": "trie"}]}, self.clock)
        with self.fake() as lc:
            self.assertEqual(self.get(self.a, topic="Array").status_code, 404)
            self.assertEqual(self.get(self.a, topic="Trie").json()["topic"]["slug"], "trie")
            self.assertEqual(lc.calls, [("problems", {"categorySlug": "", "skip": 0, "limit": 50, "filters": {"tags": ["trie"]}})])

    def test_a_problem_row_from_the_table_is_checked_again_before_it_is_sent(self):
        payload = {"total": "many", "problems": [
            {"slug": "../x", "title": "bad slug", "difficulty": "Easy", "paid_only": False, "number": "1", "tags": []},
            {"slug": "made-up-ok", "title": "Fine", "difficulty": "Easy", "paid_only": False, "number": "2", "tags": ["Array", 5]},
            {"slug": "made-up-paid", "title": "Paid", "difficulty": "Easy", "paid_only": True, "number": "3", "tags": []},
            {"slug": "made-up-odd", "title": "Odd", "difficulty": "Unheard", "paid_only": False, "number": "4", "tags": []},
            "not a row", None]}
        self.store.cache_store("tags", {"tags": [{"name": "Array", "slug": "array"}]}, self.clock)
        self.store.cache_store("problems:array", payload, self.clock)
        with self.fake() as lc:
            got = self.get(self.a, topic="Array").json()
            self.assertEqual(lc.count(), 0)
        self.assertEqual(([p["slug"] for p in got["problems"]], got["problems"][0]["tags"], got["total"]), (["made-up-ok"], ["Array"], None))


class ADayWithoutAnAnswerTest(ListBase):
    """What the page promises ("about once a day; fewer tries while LeetCode
    does not answer") measured through the routes: one signed-in user looks
    at the daily problem and two topics every twenty minutes for 24 hours (tests/test_lccache.py does the same
    against the cache itself every 30 seconds)."""

    def a_day_of_views(self, lc):
        before = lc.count()
        for _ in range(DAY // 1200):
            self.a.get(DAILY)
            self.a.get(PROBLEMS, params={"topic": "Array"})
            self.b.get(PROBLEMS, params={"topic": "Trie"})
            self.clock += 1200
        return lc.count() - before

    def test_refused_all_day(self):
        with self.fake(daily=http_error(403), tags=http_error(403), problems=http_error(403)) as lc, \
                self.assertLogs("prepgap", "WARNING"):
            self.assertLessEqual(self.a_day_of_views(lc), 4)          # it was 96
            self.assertLessEqual(self.a_day_of_views(lc), 2)          # the second day
            self.assertEqual(self.a.get(DAILY).json(), UNAVAILABLE)

    def test_failing_all_day(self):
        with self.fake(daily=http_error(500), tags=http_error(500), problems=http_error(500)) as lc, \
                self.assertLogs("prepgap", "WARNING"):
            self.assertLess(self.a_day_of_views(lc), 10)              # it was 576
            self.assertLessEqual(self.a_day_of_views(lc), 2)

    def test_the_daily_problem_naming_another_day_all_day(self):
        with self.fake(daily=lc_fake.daily("2026-12-01")) as lc:
            self.a_day_of_views(lc)
            self.assertLessEqual(lc.count("daily"), 7)                # it was 24; this run crosses one midnight
            self.assertEqual((lc.count("tags"), lc.count("problems")), (1, 2))     # the lists are not held back by it
            self.assertEqual(self.a.get(DAILY).json()["stale"], True)

    def test_a_refused_daily_problem_does_not_keep_the_lists_from_being_renewed(self):
        with self.fake(daily=http_error(403)) as lc, self.assertLogs("prepgap", "WARNING"):
            self.a_day_of_views(lc)
            self.assertLessEqual(lc.count("daily"), 6)
            self.assertEqual((lc.count("tags"), lc.count("problems")), (1, 2))
            self.assertTrue(self.a.get(PROBLEMS, params={"topic": "Array"}).json()["available"])

    def test_when_leetcode_answers_again_the_lists_come_back_within_the_day(self):
        with self.fake(daily=http_error(403), tags=http_error(403), problems=http_error(403)) as lc, \
                self.assertLogs("prepgap", "WARNING"):
            self.a_day_of_views(lc)
            self.a_day_of_views(lc)
        with self.fake() as lc:
            self.a_day_of_views(lc)
            self.assertEqual(self.a.get(DAILY).json()["stale"], False)
            self.assertTrue(self.a.get(PROBLEMS, params={"topic": "Array"}).json()["available"])


class TheCacheTableIsBoundedTest(ListBase):
    def test_tags_that_leetcode_no_longer_lists_do_not_pile_up(self):
        week = lambda n: lc_fake.tags([(f"Made Up {n} {i}", f"made-up-{n}-{i}") for i in range(6)])
        with mock.patch.object(store_module, "CACHE_MAX_ROWS", 8), mock.patch.object(web, "LC_MAX_GLOBAL", 1000):
            for n in range(3):                                # three weeks, each with a different tag list
                visitor = self.signup(f"visitor{n}")          # a session lasts 14 days: a new one each week
                with self.fake(tags=week(n)) as lc:
                    for i in range(6):
                        self.clock += 60
                        got = visitor.get(PROBLEMS, params={"topic": f"made-up-{n}-{i}"}).json()
                        self.assertEqual((got["available"], got["topic"]["slug"]), (True, f"made-up-{n}-{i}"))
                    self.assertEqual((lc.count("tags"), lc.count("problems")), (1, 6))
                self.clock += web.LC_TAGS_AGE
            keys = [k for (k,) in self.store._read("SELECT key FROM lc_cache ORDER BY key", ())]
            self.assertEqual(len(keys), 8)
            self.assertIn("tags", keys)
            self.assertEqual([k for k in keys if k.startswith("problems:made-up-2-")], [f"problems:made-up-2-{i}" for i in range(6)])


class NothingFetchedOnAViewTest(ListBase):
    PAGES = ("/", "/api/roles", "/api/auth/me", "/api/me/report", "/api/me/history", "/api/me/export")

    def test_an_ordinary_view_never_asks_leetcode_even_with_nothing_cached(self):
        self.a.post("/api/me/skills", json={"text": "Array x3\nTrie x1"})
        with FakeLeetCode() as lc:                             # any request at all would fail the test
            for path in self.PAGES:
                self.assertEqual(self.a.get(path).status_code, 200, path)
            self.a.post("/api/me/profile", json={"role": "backend", "weeks": 6, "companies": {"Acme": ["Monotonic Stack"]}})
            self.a.post("/api/me/progress", json={"slug": "two-sum", "status": "solved"})
            self.a.post("/api/me/hint", json={"slug": "two-sum", "level": 1})
            self.assertEqual(lc.count(), 0)

    def test_with_fresh_copies_the_list_routes_ask_nothing_either(self):
        with self.fake():
            self.a.get(DAILY)
            self.a.get(PROBLEMS, params={"topic": "Array"})
        with FakeLeetCode() as lc:
            for _ in range(3):
                self.clock += 3600
                for c in (self.a, self.b):
                    self.assertTrue(c.get(DAILY).json()["available"])
                    self.assertTrue(c.get(PROBLEMS, params={"topic": "arrays", "difficulty": "Easy"}).json()["available"])
                    for path in self.PAGES:
                        self.assertEqual(c.get(path).status_code, 200, path)
            self.assertEqual(lc.count(), 0)


class TrackingAListedProblemTest(ListBase):
    """A status for a problem that is not in the catalogue: allowed once a cached answer has named it."""

    def mark(self, client, slug, status="solved"):
        return client.post("/api/me/progress", json={"slug": slug, "status": status})

    def test_only_a_problem_the_cache_has_seen_can_be_tracked(self):
        self.assertEqual(self.mark(self.a, "made-up-easy").status_code, 404)        # nobody has listed it yet
        self.assertEqual(self.count("progress"), 0)
        with self.fake():
            self.a.get(PROBLEMS, params={"topic": "Array"})
        self.assertEqual(self.mark(self.a, "made-up-easy").json(), {"slug": "made-up-easy", "status": "solved"})
        self.assertEqual(self.mark(self.a, "made-up-medium", "attempting").status_code, 200)
        # The paid problem was left out of the list, so it is not known; and a slug is checked before it is looked up.
        for slug in ("made-up-paid", "made-up-nothing", "", "Made-Up-Easy", "made-up-easy ", "../made-up-easy", "made-up-easy/",
                     "made-up-easy\n", "a" * 121, "a" * 5000, "<script>", "made_up_easy", "problems:array", "!pause"):
            with self.subTest(slug=slug[:30]):
                r = self.mark(self.a, slug)
                self.assertEqual((r.status_code, r.json()), (404, {"detail": web.UNKNOWN_PROBLEM}))
        self.assertEqual(self.count("progress"), 2)
        self.assertEqual(self.mark(self.a, "made-up-easy", "done").status_code, 422)
        # prepgap has hints for the catalogue only.
        self.assertEqual(self.a.post("/api/me/hint", json={"slug": "made-up-easy", "level": 1}).status_code, 404)
        self.assertEqual(self.count("hint_log"), 0)

    def test_the_daily_problem_can_be_tracked_too(self):
        with self.fake(daily=lc_fake.daily("2026-12-23", "made-up-daily", paid=True)):
            self.assertEqual(self.mark(self.a, "made-up-daily").status_code, 404)
            self.a.get(DAILY)
            self.assertEqual(self.mark(self.a, "made-up-daily").status_code, 200)
            got = self.a.get(DAILY).json()["problem"]
        self.assertEqual((got["status"], got["paid_only"]), ("solved", True))

    def test_it_counts_in_solved_here_is_exported_and_goes_with_the_account(self):
        self.a.post("/api/me/skills", json={"text": "Array x1\nTrie x1"})
        with self.fake():
            self.a.get(PROBLEMS, params={"topic": "Array"})
            self.mark(self.a, "made-up-medium")                # tags: Array, Trie
            self.mark(self.a, "two-sum")
            listed = self.a.get(PROBLEMS, params={"topic": "Array"}).json()["problems"]
        self.assertEqual({p["slug"]: p["status"] for p in listed}, {"two-sum": "solved", "made-up-easy": "todo",
                                                                    "made-up-medium": "solved", "made-up-hard": "todo"})
        rep = self.a.get("/api/me/report").json()
        here = {p["slug"]: p for p in rep["solved_here"]}
        self.assertEqual(sorted(here), ["made-up-medium", "two-sum"])
        self.assertEqual(here["made-up-medium"], {
            "slug": "made-up-medium", "title": "Made Up Medium", "difficulty": "Medium",
            "url": "https://leetcode.com/problems/made-up-medium/", "status": "solved", "max_hint": 0, "hints": [],
            "number": "904", "tags": ["Array", "Trie"], "paid_only": False, "in_catalogue": False, "marked_by_import": False})
        self.assertEqual((here["two-sum"]["in_catalogue"], here["two-sum"]["title"], here["two-sum"]["marked_by_import"]),
                         (True, "Two Sum", False))               # the catalogue's own entry, with prepgap's hints
        counts = {t["topic"]: t["solved_here_count"] for t in rep["practice"]}
        self.assertEqual((counts["Array"], counts["Hash Table"]), (2, 1))     # two-sum counts for both, the listed one for Array
        # Undo works like for any problem.
        self.mark(self.a, "made-up-medium", "todo")
        self.assertEqual([p["slug"] for p in self.a.get("/api/me/report").json()["solved_here"]], ["two-sum"])
        self.mark(self.a, "made-up-medium")
        export = self.a.get("/api/me/export").json()
        self.assertEqual({(p["slug"], p["status"]) for p in export["progress"]}, {("made-up-medium", "solved"), ("two-sum", "solved")})
        # B sees none of it, and deleting A removes A's rows and leaves the shared list.
        self.assertEqual(self.b.get("/api/me/report").json()["solved_here"], [])
        self.assertNotIn("made-up-medium", self.b.get("/api/me/export").text)
        self.assertEqual(self.mark(self.b, "made-up-easy", "attempting").status_code, 200)
        self.assertEqual(self.a.post("/api/auth/delete", json={"password": PW}).status_code, 200)
        self.assertEqual(self.store._read('SELECT slug, status FROM progress', ()), [("made-up-easy", "attempting")])
        with FakeLeetCode() as lc:
            self.assertEqual(len(self.b.get(PROBLEMS, params={"topic": "Array"}).json()["problems"]), 4)
            self.assertEqual(lc.count(), 0)

    def test_naming_another_user_changes_nothing(self):
        with self.fake():
            self.a.get(PROBLEMS, params={"topic": "Array"})
        a_id = self.uid("asha")
        r = self.b.post(f"/api/me/progress?user={a_id}", headers={"X-User": a_id},
                        json={"slug": "made-up-easy", "status": "solved", "user": a_id, "user_id": int(a_id)})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.store._read('SELECT "user", slug FROM progress', ()), [(self.uid("ravi"), "made-up-easy")])
        with FakeLeetCode():
            mine = self.a.get(PROBLEMS + f"?topic=Array&user={self.uid('ravi')}").json()["problems"]
        self.assertEqual({p["status"] for p in mine}, {"todo"})

    def test_a_problem_whose_shared_row_is_gone_is_not_shown_and_breaks_nothing(self):
        with self.fake():
            self.a.get(PROBLEMS, params={"topic": "Array"})
        self.mark(self.a, "made-up-easy")
        self.store._write("DELETE FROM lc_problem WHERE slug = ?", ("made-up-easy",))
        rep = self.a.get("/api/me/report")
        self.assertEqual((rep.status_code, rep.json()["solved_here"]), (200, []))
        self.assertEqual(self.a.get("/api/me/export").json()["progress"][0]["slug"], "made-up-easy")     # still the user's row


class RecentSubmissionsImportTest(ListBase):
    """What an import does with the recent accepted submissions LeetCode lists."""

    def setUp(self):
        super().setUp()
        self.t = int(time.time())          # statuses are stamped with the real clock (store._now)

    def press(self, client, *rows, name="asha_lc", bad=None):
        self.clock += web.LC_COOLDOWN + 1
        a = lc_fake.imported(lc_fake.recent(*rows))
        if bad is not None:
            a["data"]["recentAcSubmissionList"] = bad
        with FakeLeetCode(**{"import": a}) as lc:
            r = client.post(IMPORT, json={"username": name})
        self.assertEqual(lc.calls, [("import", {"username": name, "limit": 20})])      # one request per press, as before
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()["recent"]

    def statuses(self, username="asha"):
        return {slug: row["status"] for slug, row in self.store.progress(self.uid(username)).items()}

    def test_listed_problems_prepgap_knows_are_marked_solved_and_named(self):
        got = self.press(self.a, ("two-sum", self.t - 500), ("group-anagrams", self.t - 900, "any title " + MARK),
                         ("made-up-unknown", self.t - 100), ("two-sum", self.t - 5000))
        self.assertEqual(got, {
            "status": "marked", "detail": web.LC_RECENT["marked"], "listed": 4, "known": 2,
            "marked": [{"slug": "group-anagrams", "title": "Group Anagrams", "url": "https://leetcode.com/problems/group-anagrams/", "was": None},
                       {"slug": "two-sum", "title": "Two Sum", "url": "https://leetcode.com/problems/two-sum/", "was": None}]})
        self.assertNotIn(MARK, json.dumps(got))                # prepgap's own title for the problem, not the answer's
        self.assertEqual(self.statuses(), {"two-sum": "solved", "group-anagrams": "solved"})     # the unknown slug is not stored
        rep = self.a.get("/api/me/report").json()
        self.assertEqual([(p["slug"], p["marked_by_import"], p["in_catalogue"]) for p in rep["solved_here"]],
                         [("group-anagrams", True, True), ("two-sum", True, True)])
        # The later of the two accepted times is the one kept.
        self.assertEqual(self.store.import_marks(self.uid("asha"))["two-sum"]["submitted"], self.t - 500)
        self.assertEqual(self.statuses("ravi"), {})

    def test_nothing_is_marked_twice_and_nothing_is_ever_unmarked(self):
        self.a.post("/api/me/progress", json={"slug": "valid-anagram", "status": "solved"})
        first = self.press(self.a, ("two-sum", self.t - 500), ("valid-anagram", self.t - 500))
        self.assertEqual([m["slug"] for m in first["marked"]], ["two-sum"])      # the one solved by hand was already solved
        self.assertFalse(self.a.get("/api/me/report").json()["solved_here"][1]["marked_by_import"])
        again = self.press(self.a, ("two-sum", self.t - 500), ("valid-anagram", self.t - 500))
        self.assertEqual((again["status"], again["detail"], again["listed"], again["known"], again["marked"]),
                         ("nothing_new", web.LC_RECENT["nothing_new"], 2, 2, []))
        # An empty list, a hidden list, a malformed list and a list without them: every mark stays.
        for rows, bad in (((), None), ((), "not a list"), ((("invert-binary-tree", self.t - 50),), None)):
            self.press(self.a, *rows, bad=bad)
            got = self.statuses()
            self.assertEqual((got["two-sum"], got["valid-anagram"]), ("solved", "solved"))
        self.assertEqual(self.count("progress"), 3)

    def test_an_empty_list_says_what_it_can_and_cannot_mean(self):
        got = self.press(self.a)
        self.assertEqual(got, {"status": "empty", "detail": web.LC_RECENT["empty"], "listed": 0, "known": 0, "marked": []})
        self.assertIn("also what it sends when a profile hides them", got["detail"])
        self.assertNotRegex(got["detail"], r"(?i)you have(n't| not) solved|no problems solved")
        self.assertEqual(self.press(self.a, bad=None)["status"], "empty")
        self.assertEqual(self.statuses(), {})

    def test_a_malformed_list_is_left_out_and_the_counts_are_saved_all_the_same(self):
        for bad in ("not a list", [{"title": "x", "titleSlug": "Two-Sum", "timestamp": self.t}],
                    [{"title": "x", "titleSlug": "two-sum", "timestamp": "soon"}], [None],
                    [{"title": "T", "titleSlug": f"p-{i}", "timestamp": self.t} for i in range(21)]):
            before = self.count("skills")
            got = self.press(self.a, bad=bad)
            self.assertEqual(got, {"status": "dropped", "detail": web.LC_RECENT["dropped"], "listed": 0, "known": 0, "marked": []})
            self.assertEqual(self.count("skills"), before + 1)
        self.assertEqual(self.statuses(), {})
        self.assertTrue(self.a.get("/api/me/report").json()["has_skills"])

    def test_undo_is_the_ordinary_status_change_and_the_same_submission_does_not_mark_again(self):
        self.press(self.a, ("two-sum", self.t - 500))
        r = self.a.post("/api/me/progress", json={"slug": "two-sum", "status": "todo"})         # Undo
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.store.import_marks(self.uid("asha")), {})
        self.assertEqual(self.a.get("/api/me/report").json()["solved_here"], [])
        again = self.press(self.a, ("two-sum", self.t - 500))                                   # the same submission, next import
        self.assertEqual((again["status"], again["marked"], self.statuses()), ("nothing_new", [], {"two-sum": "todo"}))
        # A later accepted submission of the same problem is new evidence: it marks.
        later = self.press(self.a, ("two-sum", self.t - 500), ("two-sum", self.t + 3600))
        self.assertEqual(([m["slug"] for m in later["marked"]], self.statuses()), (["two-sum"], {"two-sum": "solved"}))

    def test_a_mark_taken_back_stays_taken_back_when_leetcodes_clock_is_ahead_of_this_servers(self):
        # LeetCode says "accepted five minutes from now": its clock and this server's differ.
        ahead = self.t + 300
        first = self.press(self.a, ("two-sum", ahead))
        self.assertEqual([m["slug"] for m in first["marked"]], ["two-sum"])
        self.a.post("/api/me/progress", json={"slug": "two-sum", "status": "todo"})             # Undo
        for _ in range(3):                                                                      # every later import
            again = self.press(self.a, ("two-sum", ahead))
            self.assertEqual((again["status"], again["marked"], self.statuses()), ("nothing_new", [], {"two-sum": "todo"}))
        self.assertEqual(self.store.import_marks(self.uid("asha")), {})                         # and it is not shown as an import's mark
        # An accepted submission after that one is new evidence, as always.
        later = self.press(self.a, ("two-sum", ahead), ("two-sum", ahead + 1))
        self.assertEqual(([(m["slug"], m["was"]) for m in later["marked"]], self.statuses()),
                         ([("two-sum", "todo")], {"two-sum": "solved"}))
        self.assertEqual(self.store.import_marks(self.uid("asha"))["two-sum"]["submitted"], ahead + 1)

    def test_the_answer_says_what_each_problem_was_before_so_that_undo_can_put_it_back(self):
        self.a.post("/api/me/progress", json={"slug": "two-sum", "status": "attempting"})
        self.a.post("/api/me/progress", json={"slug": "group-anagrams", "status": "todo"})
        got = self.press(self.a, ("two-sum", self.t + 60), ("group-anagrams", self.t + 60), ("valid-anagram", self.t + 60))
        self.assertEqual({m["slug"]: m["was"] for m in got["marked"]},
                         {"two-sum": "attempting", "group-anagrams": "todo", "valid-anagram": None})
        self.assertEqual(set(self.statuses().values()), {"solved"})

    def test_a_status_the_user_set_after_the_submission_wins_and_one_set_before_it_does_not(self):
        # "Attempting" chosen now; a submission accepted before that says nothing new ...
        self.a.post("/api/me/progress", json={"slug": "two-sum", "status": "attempting"})
        self.a.post("/api/me/hint", json={"slug": "group-anagrams", "level": 1})                # opens a hint: attempting, by the log
        got = self.press(self.a, ("two-sum", self.t - 3600), ("group-anagrams", self.t - 3600))
        self.assertEqual((got["status"], self.statuses()), ("nothing_new", {"two-sum": "attempting", "group-anagrams": "attempting"}))
        # ... one accepted after it does.
        got = self.press(self.a, ("two-sum", self.t + 3600), ("group-anagrams", self.t + 3600))
        self.assertEqual([m["slug"] for m in got["marked"]], ["group-anagrams", "two-sum"])
        self.assertEqual(self.store.progress(self.uid("asha"))["group-anagrams"]["max_hint"], 1)      # the hint log is untouched

    def test_a_problem_from_a_cached_list_is_marked_too(self):
        got = self.press(self.a, ("made-up-easy", self.t - 60))
        self.assertEqual((got["status"], got["known"]), ("nothing_new", 0))              # nobody has listed it yet
        with self.fake():
            self.a.get(PROBLEMS, params={"topic": "Array"})
        got = self.press(self.a, ("made-up-easy", self.t - 60), ("made-up-paid", self.t - 60))
        self.assertEqual(got["marked"], [{"slug": "made-up-easy", "title": "Made Up Easy",
                                          "url": "https://leetcode.com/problems/made-up-easy/", "was": None}])
        here = self.a.get("/api/me/report").json()["solved_here"]
        self.assertEqual([(p["slug"], p["in_catalogue"], p["marked_by_import"]) for p in here], [("made-up-easy", False, True)])

    def test_marks_are_the_importing_account_s_and_go_with_it(self):
        self.press(self.a, ("two-sum", self.t - 500))
        self.press(self.b, ("group-anagrams", self.t - 500), name="ravi_lc")
        self.assertEqual((self.statuses("asha"), self.statuses("ravi")), ({"two-sum": "solved"}, {"group-anagrams": "solved"}))
        export = self.a.get("/api/me/export").json()
        self.assertEqual([m["slug"] for m in export["lc_marked"]], ["two-sum"])
        self.assertNotIn("group-anagrams", self.a.get("/api/me/export").text)
        self.assertEqual(self.a.post("/api/auth/delete", json={"password": PW}).status_code, 200)
        self.assertEqual(self.store._read('SELECT "user", slug FROM lc_marked', ()), [(self.uid("ravi"), "group-anagrams")])

    def test_a_failed_import_marks_nothing(self):
        self.clock += web.LC_COOLDOWN + 1
        with FakeLeetCode(**{"import": http_error(403)}), self.assertLogs("prepgap", "WARNING"):
            self.assertEqual(self.a.post(IMPORT, json={"username": "asha_lc"}).status_code, 502)
        a = lc_fake.imported(lc_fake.recent(("two-sum", self.t - 5)), groups={"advanced": []})
        self.clock += web.LC_COOLDOWN + 1
        with FakeLeetCode(**{"import": a}):
            self.assertEqual(self.a.post(IMPORT, json={"username": "asha_lc"}).json()["code"], "no_topics")
        self.assertEqual((self.statuses(), self.count("lc_marked")), ({}, 0))

    def test_the_sentences_are_fixed_and_plain(self):
        self.assertEqual(set(web.LC_RECENT), {"marked", "nothing_new", "empty", "dropped"})
        for sentence in web.LC_RECENT.values():
            self.assertRegex(sentence, r"^[A-Z].*\.$")
        self.assertEqual(len(set(web.LC_RECENT.values())), 4)


class TagsInTheGoalFormTest(ListBase):
    """A name LeetCode has as a tag is a known topic; nothing else about the goal changes."""

    def cache_tags(self, pairs=lc_fake.TAGS):
        self.store.cache_store("tags", {"tags": [{"name": n, "slug": s} for n, s in pairs]}, self.clock)

    def save(self, client, topics, **more):
        return client.post("/api/me/profile", json={"role": "backend", "weeks": 12, "companies": {"Acme": topics}, **more}).json()

    def test_with_the_seed_alone_nothing_changes(self):
        r = self.save(self.a, ["Monotonic Stack", "Grph", "dp"], keep_unknown=[])
        self.assertEqual((r["saved"], [c["topic"] for c in r["confirm"]]), (False, ["Grph", "Monotonic Stack"]))
        self.assertEqual(self.a.get("/api/me/report").json()["lc_topic_names"], [])     # the seed adds no name: none is listed

    def test_the_report_names_the_tags_the_form_recognises_beyond_prepgap_s_own(self):
        self.cache_tags()
        with FakeLeetCode() as lc:                             # read from the stored copy: nothing is asked
            names = self.a.get("/api/me/report").json()["lc_topic_names"]
            self.assertEqual(lc.count(), 0)
        self.assertEqual(names, ["Made Up Topic", "Monotonic Stack"])                   # "Array", "Trie" ... are prepgap's own already
        for name in names:                                     # each one listed is one the form then takes without asking
            self.assertEqual(self.save(self.a, [name.lower()], keep_unknown=[])["profile"]["companies"], {"Acme": [name]})
        # A row of the table that is not a tag is not listed.
        self.store.cache_store("tags", {"tags": [{"name": "Ok Name", "slug": "ok-name"}, {"name": "<b>", "slug": "BAD SLUG"}, "x"]}, self.clock)
        self.assertEqual(self.a.get("/api/me/report").json()["lc_topic_names"], ["Ok Name"])

    def test_a_leetcode_tag_is_not_asked_about_and_is_saved_in_leetcode_s_spelling(self):
        self.cache_tags()
        self.a.post("/api/me/skills", json={"text": "Monotonic Stack x2\nArray x1"})
        with FakeLeetCode() as lc:                             # saving a goal reads the stored copy only
            r = self.save(self.a, ["monotonic   stack", "Grph", "dp", "MADE UP TOPIC"], keep_unknown=[])
            self.assertEqual((r["saved"], r["confirm"]), (False, [{"topic": "Grph", "suggestion": "Graph"}]))
            r = self.save(self.a, ["monotonic   stack", "dp", "MADE UP TOPIC"], keep_unknown=[])
            self.assertEqual((r["saved"], r["unknown_topics"]), (True, []))
            self.assertEqual(r["profile"]["companies"], {"Acme": ["Monotonic Stack", "dp", "Made Up Topic"]})
            rep = self.a.get("/api/me/report").json()
            self.assertEqual(lc.count(), 0)
        rows = {g["topic"]: g for g in rep["gaps"]}
        # It matches the Skills-panel label, so the saved count is found; it is not "custom" and has a link.
        self.assertEqual((rows["Monotonic Stack"]["solved"], rows["Monotonic Stack"]["custom"], rows["Monotonic Stack"]["in_paste"]),
                         (2, False, True))
        self.assertFalse(any(g["custom"] for g in rep["gaps"]))
        # A new topic gets the same provisional weight and target as any topic a user adds.
        self.assertEqual((rows["Monotonic Stack"]["weight"], rows["Monotonic Stack"]["target"]), (3, 8))

    def test_no_weight_or_target_of_a_preset_topic_changes(self):
        before = self.save(self.b, ["dp", "Trie"])
        rep_before = self.b.get("/api/me/report").json()["gaps"]
        self.cache_tags()
        after = self.save(self.b, ["dp", "Trie"])
        self.assertEqual(after, before)
        self.assertEqual(self.b.get("/api/me/report").json()["gaps"], rep_before)
        goal = base_goal(Profile(role="backend", weeks=12, companies={"Acme": ["dp", "Trie"]}))
        self.assertEqual({g["topic"]: (g["weight"], g["target"]) for g in rep_before}, {t: v for t, v in goal.items()})
        self.assertEqual(PRESETS["backend"]["Trie"], (2, 4))

    def test_the_topic_link_uses_the_listed_slug_and_falls_back_to_the_derived_one(self):
        self.a.post("/api/me/skills", json={"text": "Array x1"})
        self.save(self.a, ["Heap"])
        derived = {t["topic"]: t["topic_url"] for t in self.a.get("/api/me/report").json()["practice"]}
        self.assertEqual(derived["Heap (Priority Queue)"], "https://leetcode.com/tag/heap-priority-queue/")
        # LeetCode's list gives another slug for one name (made up here) and does not list the others.
        self.cache_tags([("Heap (Priority Queue)", "heap-as-listed"), ("Array", "array")])
        listed = {t["topic"]: t["topic_url"] for t in self.a.get("/api/me/report").json()["practice"]}
        self.assertEqual(listed["Heap (Priority Queue)"], "https://leetcode.com/tag/heap-as-listed/")
        self.assertEqual({t: u for t, u in listed.items() if t != "Heap (Priority Queue)"},
                         {t: u for t, u in derived.items() if t != "Heap (Priority Queue)"})
        # A preset label LeetCode's list does not have is still a known topic, linked as before.
        self.assertFalse(any(g["custom"] for g in self.a.get("/api/me/report").json()["gaps"]))
        # Every row of the gap table carries the same link as the practice list, so that "All on LeetCode"
        # opens the listed slug wherever the page shows it.
        rep = self.a.get("/api/me/report").json()
        rows = {g["topic"]: g["topic_url"] for g in rep["gaps"]}
        self.assertEqual(rows["Heap (Priority Queue)"], "https://leetcode.com/tag/heap-as-listed/")
        self.assertEqual(rows["Array"], "https://leetcode.com/tag/array/")
        for t in rep["practice"]:
            self.assertEqual(rows[t["topic"]], t["topic_url"], t["topic"])
        for topic, url in rows.items():
            self.assertRegex(url, r"^https://leetcode\.com/tag/[a-z0-9-]{1,60}/$", topic)


class ListsSwitchedOffTest(ListBase):
    ENV = {"PREPGAP_LEETCODE_IMPORT": "off"}

    def setUp(self):
        Base.setUp(self)                   # keep the variable: ListBase.setUp removes it
        self.clock = NOON
        self.a = self.signup("asha")

    def test_every_route_answers_not_available_and_nothing_is_fetched(self):
        with FakeLeetCode() as lc:
            for path in (DAILY, PROBLEMS, PROBLEMS + "?topic=Array", PROBLEMS + "?topic=Grph&difficulty=x"):
                r = self.a.get(path)
                self.assertEqual((r.status_code, r.json()), (404, OFF), path)
            r = self.a.post(IMPORT, json={"username": "asha_lc"})
            self.assertEqual((r.status_code, r.json()["code"]), (404, "not_available"))
            self.assertEqual(lc.count(), 0)
        self.assertEqual(self.count("auth_events", "WHERE substr(key, 1, 3) = 'lc-'"), 0)
        self.assertEqual(self.count("lc_cache"), 0)

    def test_the_page_is_told_through_the_field_the_import_uses(self):
        self.assertEqual(self.a.get("/api/me/report").json()["leetcode_import"], {"enabled": False, "last": None})

    def test_a_copy_from_before_the_switch_is_neither_served_nor_renewed(self):
        self.store.cache_store("daily", {"date": "2026-12-23", "slug": "made-up-daily",
                                         "problem": {"title": "T", "difficulty": "Easy", "paid_only": False, "number": "1", "tags": []}},
                               self.clock)
        self.store.cache_store("tags", {"tags": [{"name": "Monotonic Stack", "slug": "monotonic-stack"}]}, self.clock)
        with FakeLeetCode() as lc:
            self.assertEqual(self.a.get(DAILY).json(), OFF)
            # What was learned earlier is still used where it asks nothing: the tag names in the goal form.
            r = self.a.post("/api/me/profile", json={"companies": {"Acme": ["monotonic stack"]}, "keep_unknown": []}).json()
            self.assertEqual((r["saved"], r["profile"]["companies"]), (True, {"Acme": ["Monotonic Stack"]}))
            self.clock += 30 * DAY
            self.a.get("/api/me/report")
            self.assertEqual(lc.count(), 0)

    def test_switched_on_again_the_routes_answer(self):
        with mock.patch.dict(os.environ, {"PREPGAP_LEETCODE_IMPORT": "on"}):
            on = TestClient(support.new_app(self, self.database), base_url=self.BASE_URL)
        on.post("/api/auth/login", json={"username": "asha", "password": PW})
        with FakeLeetCode(daily=lc_fake.daily("2026-12-23")):
            self.assertTrue(on.get(DAILY).json()["available"])


if __name__ == "__main__":
    unittest.main()
