"""The shared copy of public LeetCode lists (prepgap/lccache.py and the
cache_* methods of the store): when a copy is served, when LeetCode is asked
again, and what happens when it does not answer.

Nothing here contacts any host: the "fetch" handed to the cache is a function
of the test. The clock is a number the test moves. The tests run on SQLite by
default and on Postgres when PREPGAP_TEST_DATABASE_URL is set (support.py).
"""
import pathlib
import re
import threading
import unittest
from unittest import mock

import support
from prepgap import lccache, store as store_module
from prepgap.lccache import SharedCache
from prepgap.store import Store

ROOT = pathlib.Path(__file__).parent.parent
CAP = ("lc-global", 30, 60)
DAY = 24 * 3600


class Failed(Exception):
    """What a fetch raises when LeetCode gave no usable answer."""


class Refused(Failed):
    """... and when it refused this server."""


def younger_than(age):
    return lambda payload, fetched, now: fetched is not None and 0 <= now - fetched < age


class Fetch:
    """A fetch that counts its calls and returns (or raises) what the test set."""

    def __init__(self, result=None):
        self.calls = 0
        self.result = {"n": 1} if result is None else result

    def __call__(self):
        self.calls += 1
        if isinstance(self.result, BaseException):
            raise self.result
        return self.result


class CacheBase(unittest.TestCase):
    def setUp(self):
        self.database = support.new_database(self)
        self.store = support.new_store(self, self.database)
        self.clock = 1_800_000_000
        self.cap = CAP
        self.cache = self.new_cache()

    def new_cache(self, store=None, enabled=True):
        return SharedCache(store or self.store, now=lambda: self.clock, cap=lambda: self.cap,
                           errors=Failed, refused=Refused, enabled=enabled)

    def get(self, fetch, key="item", age=DAY, cache=None, **kwargs):
        return (cache or self.cache).get(key, fetch, younger_than(age), **kwargs)

    def events(self):
        return self.store.count_events("lc-global", 0)[0]


class FreshAndStaleTest(CacheBase):
    def test_the_first_request_fetches_and_every_later_one_is_served_the_copy(self):
        fetch = Fetch({"problems": ["made-up"]})
        first = self.get(fetch)
        self.assertEqual((first.payload, first.fetched, first.stale, first.reason, first.available),
                         ({"problems": ["made-up"]}, self.clock, False, None, True))
        for _ in range(20):                                   # twenty page views
            self.clock += 60
            again = self.get(fetch)
            self.assertEqual((again.payload, again.stale), ({"problems": ["made-up"]}, False))
        self.assertEqual(fetch.calls, 1)
        self.assertEqual(self.events(), 1)                    # one slot of the app-wide cap, for the one request

    def test_a_copy_past_its_age_is_renewed_once(self):
        fetch = Fetch({"v": 1})
        self.get(fetch)
        self.clock += DAY - 1
        self.assertFalse(self.get(fetch).stale)
        self.assertEqual(fetch.calls, 1)
        self.clock += 1                                       # exactly a day old: stale
        fetch.result = {"v": 2}
        renewed = self.get(fetch)
        self.assertEqual((renewed.payload, renewed.fetched, renewed.stale), ({"v": 2}, self.clock, False))
        self.assertEqual(fetch.calls, 2)
        self.assertEqual(self.get(fetch).payload, {"v": 2})
        self.assertEqual(fetch.calls, 2)

    def test_each_key_is_its_own_item(self):
        a, b = Fetch({"k": "a"}), Fetch({"k": "b"})
        self.assertEqual(self.get(a, "problems:array").payload, {"k": "a"})
        self.assertEqual(self.get(b, "problems:trie").payload, {"k": "b"})
        self.assertEqual(self.get(b, "problems:array").payload, {"k": "a"})      # served, not fetched with b
        self.assertEqual((a.calls, b.calls), (1, 1))

    def test_peek_never_asks(self):
        fetch = Fetch()
        self.assertEqual((self.cache.peek("item").payload, self.cache.peek("item").available), (None, False))
        self.get(fetch)
        self.clock += 10 * DAY
        seen = self.cache.peek("item", younger_than(DAY))
        self.assertEqual((seen.payload, seen.stale), ({"n": 1}, True))
        self.assertEqual(fetch.calls, 1)
        self.assertEqual(self.events(), 1)

    def test_a_copy_survives_a_restart(self):
        fetch = Fetch()
        self.get(fetch)
        again = Store(**self.database)                        # a new process opening the same database
        self.addCleanup(again.close)
        self.assertEqual(self.get(fetch, cache=self.new_cache(again)).payload, {"n": 1})
        self.assertEqual(fetch.calls, 1)


class FailureTest(CacheBase):
    def test_without_a_copy_a_failure_is_unavailable(self):
        fetch = Fetch(Failed("secret detail"))
        with self.assertLogs("prepgap", "WARNING") as logs:
            got = self.get(fetch)
        self.assertEqual((got.payload, got.fetched, got.available, got.reason), (None, None, False, "failed"))
        self.assertEqual(logs.output, ["WARNING:prepgap:LeetCode list not renewed: Failed"])   # the class name only
        self.assertNotIn("secret", " ".join(logs.output))

    def test_with_a_copy_the_stale_copy_is_served(self):
        fetch = Fetch({"v": 1})
        self.get(fetch)
        self.clock += DAY + 5
        fetch.result = Failed()
        with self.assertLogs("prepgap", "WARNING"):
            got = self.get(fetch)
        self.assertEqual((got.payload, got.stale, got.reason, got.fetched), ({"v": 1}, True, "failed", self.clock - DAY - 5))
        self.assertEqual(fetch.calls, 2)
        # The copy in the table is untouched by the failed attempt.
        self.assertEqual(self.store.cache_get("item")["payload"], {"v": 1})

    def test_after_a_failure_the_same_item_is_left_alone_for_twice_the_pause(self):
        fetch = Fetch(Failed())
        with self.assertLogs("prepgap", "WARNING"):
            self.get(fetch)
        # A page view every 20 seconds for twenty minutes: LeetCode is not asked once.
        for i in range(2 * lccache.PAUSE_FAILED // 20 - 1):
            self.clock += 20
            self.assertEqual(self.get(fetch).reason, "paused" if (i + 1) * 20 < lccache.PAUSE_FAILED else "recent")
        self.assertEqual(fetch.calls, 1)
        self.assertEqual(self.events(), 1)
        self.clock += 20                                      # the gap is over
        fetch.result = {"v": 1}
        self.assertEqual(self.get(fetch).payload, {"v": 1})
        self.assertEqual(fetch.calls, 2)

    def test_after_a_failure_every_item_is_left_alone_for_a_while(self):
        bad, other = Fetch(Failed()), Fetch({"other": True})
        with self.assertLogs("prepgap", "WARNING"):
            self.get(bad, "problems:array")
        self.clock += lccache.PAUSE_FAILED - 1
        self.assertEqual((self.get(other, "problems:trie").reason, other.calls), ("paused", 0))
        self.clock += 1
        self.assertEqual(self.get(other, "problems:trie").payload, {"other": True})      # another item: asked again
        self.assertEqual(self.get(bad, "problems:array").reason, "recent")               # the failed one: not yet
        self.assertEqual(bad.calls, 1)

    def test_after_a_refusal_nothing_is_asked_for_hours(self):
        refused, other = Fetch(Refused()), Fetch()
        with self.assertLogs("prepgap", "WARNING") as logs:
            self.get(refused, "daily")
        self.assertIn("Refused", logs.output[0])
        for _ in range(lccache.PAUSE_REFUSED // 30 - 1):
            self.clock += 30
            self.assertEqual(self.get(other, "problems:trie").reason, "paused")
            self.assertEqual(self.get(refused, "daily").reason, "paused")
        self.assertEqual((refused.calls, other.calls, self.events()), (1, 0, 1))
        self.clock += 30
        self.assertTrue(self.get(other, "problems:trie").available)
        self.assertGreater(lccache.PAUSE_REFUSED, lccache.PAUSE_FAILED)
        self.assertGreaterEqual(lccache.PAUSE_REFUSED, 2 * 3600)
        self.assertGreaterEqual(lccache.RETRY_GAP, 300)       # "several minutes"

    def test_a_shorter_pause_does_not_shorten_a_longer_one(self):
        with self.assertLogs("prepgap", "WARNING"):
            self.get(Fetch(Refused()), "daily")
        self.store.cache_pause(self.clock + 5)
        self.clock += lccache.PAUSE_REFUSED - 1
        self.assertEqual(self.get(Fetch(), "tags").reason, "paused")

    def test_an_answer_that_is_not_yet_fresh_is_rechecked_later_not_at_once(self):
        # The daily problem just after midnight: LeetCode answers, but still names yesterday.
        today = lambda payload, fetched, now: payload["day"] == now // DAY
        fetch = Fetch({"day": self.clock // DAY - 1})
        first = self.cache.get("daily", fetch, today, recheck=3600)
        self.assertEqual((first.payload, first.stale, first.reason), ({"day": self.clock // DAY - 1}, True, None))
        for _ in range(11):
            self.clock += 300
            got = self.cache.get("daily", fetch, today, recheck=3600)
            self.assertEqual((got.stale, got.reason), (True, "recent"))
        self.assertEqual(fetch.calls, 1)
        self.clock += 300                                     # an hour after the answer
        fetch.result = {"day": self.clock // DAY}
        self.assertFalse(self.cache.get("daily", fetch, today, recheck=3600).stale)
        self.assertEqual(fetch.calls, 2)

    def test_an_item_too_large_to_keep_is_not_kept(self):
        fetch = Fetch({"text": "x" * (store_module.CACHE_MAX_PAYLOAD + 1)})
        with self.assertLogs("prepgap", "WARNING"):
            got = self.get(fetch)
        self.assertEqual((got.available, got.reason), (False, "too_large"))
        self.assertIsNone(self.store.cache_get("item")["payload"])
        self.clock += 60
        self.assertEqual(self.get(fetch).reason, "recent")    # and it is not fetched again and again
        self.assertEqual(fetch.calls, 1)
        fits = Fetch({"text": "x" * (store_module.CACHE_MAX_PAYLOAD - 20)})
        self.assertTrue(self.get(fits, "other").available)

    def test_an_error_that_is_not_a_fetch_failure_is_not_swallowed(self):
        with self.assertRaises(ZeroDivisionError):
            self.get(Fetch(ZeroDivisionError()))
        self.assertTrue(self.cache._lock.acquire(blocking=False))        # the lock was given back
        self.cache._lock.release()


class BackOffTest(CacheBase):
    """While LeetCode does not answer, the waits grow: what the whole server
    sends in a day stays a handful, however many people view however much."""
    KEYS = ("daily", "tags", "problems:array", "problems:trie")

    def a_day_of_views(self, fetch, step=30, keys=KEYS):
        """Every `step` seconds for 24 hours somebody views every item; the number of requests that caused."""
        before = fetch.calls
        for _ in range(DAY // step):
            for key in keys:
                self.get(fetch, key)
            self.clock += step
        return fetch.calls - before

    def test_the_waits_double_up_to_their_limits(self):
        self.assertEqual([lccache.retry_wait(n) for n in (1, 2, 3, 4, 8, 9, 500)],
                         [600, 1200, 2400, 4800, 76800, DAY, DAY])
        self.assertEqual([lccache.pause_wait(m, False) for m in (1, 2, 3, 7, 8, 500)],
                         [600, 1200, 2400, 38400, 12 * 3600, 12 * 3600])
        self.assertEqual([lccache.pause_wait(m, True) for m in (1, 2, 3, 4, 500)],
                         [2 * 3600, 4 * 3600, 8 * 3600, 12 * 3600, 12 * 3600])
        self.assertEqual([lccache.recheck_wait(3600, n) for n in (1, 2, 3, 4, 6, 7, 500)],
                         [3600, 3600, 7200, 14400, 57600, DAY, DAY])

    def test_a_day_of_views_while_leetcode_refuses_is_a_handful_of_requests(self):
        fetch = Fetch(Refused())
        with self.assertLogs("prepgap", "WARNING"):
            self.assertLessEqual(self.a_day_of_views(fetch), 4)       # it was 96 with fixed waits
            self.assertEqual(self.events(), fetch.calls)
            for _ in range(3):                                        # and every day after that
                self.assertLessEqual(self.a_day_of_views(fetch, step=120), 2)
        self.assertGreaterEqual(fetch.calls, 5)                       # it does keep asking, so it can recover

    def test_a_day_of_views_while_leetcode_fails_is_under_ten_requests(self):
        fetch = Fetch(Failed())
        with self.assertLogs("prepgap", "WARNING"):
            self.assertLess(self.a_day_of_views(fetch), 10)           # it was 576
            for _ in range(3):
                self.assertLessEqual(self.a_day_of_views(fetch, step=120), 2)

    def test_one_viewer_of_one_item_under_refusal(self):
        fetch = Fetch(Refused())
        with self.assertLogs("prepgap", "WARNING"):
            self.assertLessEqual(self.a_day_of_views(fetch, keys=("daily",)), 3)
            self.assertLessEqual(self.a_day_of_views(fetch, step=120, keys=("daily",)), 1)

    def test_the_first_answer_ends_the_growth(self):
        fetch = Fetch(Refused())
        with self.assertLogs("prepgap", "WARNING"):
            for _ in range(3):
                self.get(fetch, "daily")
                self.clock += DAY
        self.assertEqual(fetch.calls, 3)
        self.assertEqual(self.store.cache_state(store_module.CACHE_PAUSE_KEY)["failures"], 3)
        self.assertEqual(self.store.cache_state("daily")["failures"], 3)
        fetch.result = {"v": 1}
        self.assertTrue(self.get(fetch, "daily").available)
        self.assertEqual(self.store.cache_state(store_module.CACHE_PAUSE_KEY)["failures"], 0)
        self.assertEqual(self.store.cache_state("daily"), {"attempted": self.clock, "failures": 0, "hold": 0})
        # The next failure is a first failure again: a short pause, not a day.
        self.clock += DAY
        fetch.result = Failed()
        with self.assertLogs("prepgap", "WARNING"):
            self.get(fetch, "daily")
        self.clock += lccache.PAUSE_FAILED
        self.assertTrue(self.get(Fetch(), "tags").available)

    def test_the_counts_are_in_the_table_so_a_restart_does_not_start_them_again(self):
        fetch = Fetch(Refused())
        with self.assertLogs("prepgap", "WARNING"):
            self.get(fetch, "daily")
            self.clock += lccache.PAUSE_REFUSED
            self.get(fetch, "tags")
        again = Store(**self.database)                                # a new process on the same database
        self.addCleanup(again.close)
        restarted = self.new_cache(again)
        self.clock += 2 * lccache.PAUSE_REFUSED - 1                   # the second pause is twice the first
        self.assertEqual(self.get(fetch, "problems:array", cache=restarted).reason, "paused")
        self.assertEqual(fetch.calls, 2)
        self.assertEqual(again.cache_state(store_module.CACHE_PAUSE_KEY),
                         {"attempted": self.clock + 1, "failures": 2, "hold": 0})

    def test_an_item_that_keeps_failing_does_not_keep_the_others_from_being_renewed(self):
        # The daily problem is asked for first at every view (as on the Practice page) and is refused.
        asked = []

        def fetch_for(key):
            def fetch():
                asked.append(key)
                if key == "daily":
                    raise Refused()
                return {"key": key}
            return fetch
        with self.assertLogs("prepgap", "WARNING"):
            for _ in range(DAY // 60):
                for key in ("daily", "tags", "problems:array"):
                    self.cache.get(key, fetch_for(key), younger_than(2 * DAY))
                self.clock += 60
        self.assertEqual(asked[:3], ["daily", "tags", "problems:array"])       # the others got the first try after the pause
        self.assertEqual((asked.count("tags"), asked.count("problems:array")), (1, 1))
        self.assertLessEqual(asked.count("daily"), 6)

    def test_an_answer_that_never_makes_the_item_fresh_is_asked_for_less_and_less(self):
        today = lambda payload, fetched, now: payload["day"] == now // DAY
        fetch = Fetch({"day": 0})                                     # LeetCode answers, but names another day, all day
        self.clock -= self.clock % DAY                                # 00:00 UTC
        asked_at = []
        for _ in range(DAY // 60):
            before = fetch.calls
            self.cache.get("daily", fetch, today, recheck=3600, recheck_by=(self.clock // DAY + 1) * DAY)
            if fetch.calls > before:
                asked_at.append(self.clock % DAY // 3600)
            self.clock += 60
        self.assertEqual(asked_at, [0, 1, 2, 4, 8, 16])               # it was 24 a day
        # An answer about one day does not hold back the question about the next ...
        self.cache.get("daily", fetch, today, recheck=3600, recheck_by=(self.clock // DAY + 1) * DAY)
        self.assertEqual(fetch.calls, 7)
        # ... and from then on a day that goes the same way costs one request.
        self.clock += 60
        for _ in range(DAY // 60 - 1):
            self.cache.get("daily", fetch, today, recheck=3600, recheck_by=(self.clock // DAY + 1) * DAY)
            self.clock += 60
        self.assertEqual(fetch.calls, 7)

    def test_a_claim_that_never_reports_back_counts_as_a_failed_attempt(self):
        for n, wait in ((1, 600), (2, 1200), (3, 2400)):
            self.assertEqual(self.store.cache_claim("item", self.clock, lccache.retry_wait, CAP), (None, n, 0))
            self.assertEqual(self.store.cache_state("item"), {"attempted": self.clock, "failures": n, "hold": self.clock + wait})
            self.clock += wait - 1
            self.assertEqual(self.store.cache_claim("item", self.clock, lccache.retry_wait, CAP), ("recent", n, 0))
            self.clock += 1


class PolitenessTest(CacheBase):
    def test_every_request_takes_a_slot_of_the_app_wide_cap(self):
        self.cap = ("lc-global", 3, 60)
        for i in range(3):
            self.assertTrue(self.get(Fetch(), f"problems:tag-{i}").available)
        self.assertEqual(self.events(), 3)
        blocked = Fetch()
        got = self.get(blocked, "problems:tag-9")
        self.assertEqual((got.available, got.reason, blocked.calls), (False, "capped", 0))
        self.assertEqual(self.events(), 3)                    # a refused claim records nothing
        self.assertIsNone(self.store.cache_get("problems:tag-9"))
        self.clock += 61
        self.assertTrue(self.get(blocked, "problems:tag-9").available)

    def test_the_cap_is_the_one_imports_count_under(self):
        # Slots taken by imports (web.py reserves "lc-global") leave none for a renewal, and the other way round.
        self.cap = ("lc-global", 2, 60)
        self.assertIsNone(self.store.reserve_events([("lc-global", 2, 60)], self.clock))
        self.assertTrue(self.get(Fetch(), "daily").available)
        self.assertEqual(self.get(Fetch(), "tags").reason, "capped")
        self.assertIsNotNone(self.store.reserve_events([("lc-global", 2, 60)], self.clock))

    def test_switched_off_nothing_is_ever_fetched(self):
        fetch = Fetch()
        off = self.new_cache(enabled=False)
        got = self.get(fetch, cache=off)
        self.assertEqual((got.available, got.reason, fetch.calls), (False, "off", 0))
        self.get(fetch)                                       # a copy from while it was on ...
        self.clock += 30 * DAY
        got = self.get(fetch, cache=off)                      # ... is still served, and not renewed
        self.assertEqual((got.payload, got.stale, got.reason, fetch.calls), ({"n": 1}, True, "off", 1))
        self.assertEqual(self.events(), 1)

    def test_there_is_no_background_work_and_no_way_to_the_network_in_the_module(self):
        source = (ROOT / "prepgap" / "lccache.py").read_text(encoding="utf-8")
        code = re.sub(r'(?s)^""".*?"""', "", source, count=1)
        for word in ("Timer", "Thread(", "sleep", "sched", "asyncio", "atexit", "while ", "for attempt", "retry(",
                     "urllib", "socket", "leetcode."):
            self.assertNotIn(word, code, word)
        self.assertEqual(re.findall(r"(?m)^(?:import|from) +(\S+)", code), ["logging", "threading", "dataclasses"])
        self.assertEqual(len(re.findall(r"(?m)^[^#`]*\bfetch\(\)", code)), 1)    # one call, inside the lock and after the claim
        self.assertLess(code.index("cache_claim("), code.index("payload = fetch()"))
        # Nothing in the app starts a thread or a timer for it either.
        web = (ROOT / "prepgap" / "web.py").read_text(encoding="utf-8")
        self.assertNotRegex(web, r"threading\.(Thread|Timer)|on_event|lifespan|BackgroundTask|add_task|repeat_every")


class OneAtATimeTest(CacheBase):
    def test_two_requests_at_once_cause_one_fetch(self):
        started, release = threading.Event(), threading.Event()
        calls = []

        def slow():
            calls.append(1)
            started.set()
            release.wait(10)
            return {"v": "slow"}
        results = []
        first = threading.Thread(target=lambda: results.append(self.get(slow)))
        first.start()
        self.assertTrue(started.wait(10))
        # The second arrives while the first is still asking. It has no copy, so it waits for the first.
        second = threading.Thread(target=lambda: results.append(self.get(slow)))
        second.start()
        second.join(0.2)
        self.assertTrue(second.is_alive())
        release.set()
        first.join(10)
        second.join(10)
        self.assertEqual([r.payload for r in results], [{"v": "slow"}, {"v": "slow"}])
        self.assertEqual(len(calls), 1)
        self.assertEqual(self.events(), 1)

    def test_a_burst_of_visitors_causes_one_fetch(self):
        gate = threading.Barrier(8)
        calls, results = [], []

        def fetch():
            calls.append(1)
            return {"v": 1}

        def visit():
            gate.wait(10)
            results.append(self.get(fetch))
        threads = [threading.Thread(target=visit) for _ in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(20)
        self.assertEqual(len(calls), 1)
        # Everyone who got an answer got the same one; a visitor who found the waiting room full was told "busy".
        self.assertEqual({str(r.payload) for r in results if r.available}, {"{'v': 1}"})
        self.assertEqual({r.reason for r in results if not r.available} - {"busy"}, set())
        self.assertGreaterEqual(sum(1 for r in results if r.available), 1 + lccache.WAITERS)

    def test_with_a_stale_copy_nobody_waits_for_the_renewal(self):
        self.get(Fetch({"v": "old"}))
        self.clock += DAY + 1
        started, release = threading.Event(), threading.Event()

        def slow():
            started.set()
            release.wait(10)
            return {"v": "new"}
        renewing = threading.Thread(target=lambda: self.get(slow))
        renewing.start()
        self.assertTrue(started.wait(10))
        fetch = Fetch()
        got = self.get(fetch)                                 # returns at once, with the old copy
        self.assertEqual((got.payload, got.stale, got.reason, fetch.calls), ({"v": "old"}, True, "busy", 0))
        release.set()
        renewing.join(10)
        self.assertEqual(self.get(fetch).payload, {"v": "new"})
        self.assertEqual(fetch.calls, 0)

    def test_a_request_does_not_wait_for_ever(self):
        started, release = threading.Event(), threading.Event()

        def slow():
            started.set()
            release.wait(10)
            return {"v": 1}
        holder = threading.Thread(target=lambda: self.get(slow))
        holder.start()
        self.assertTrue(started.wait(10))
        with mock.patch.object(lccache, "WAIT", 0.05):
            got = self.get(Fetch(), "other")
        self.assertEqual((got.available, got.reason), (False, "busy"))
        release.set()
        holder.join(10)

    def test_two_worker_processes_do_not_both_ask(self):
        # Two caches on one database stand for two workers: each has its own lock, so only the
        # database can keep the second from asking while the first is still waiting for its answer.
        other_store = Store(**self.database)
        self.addCleanup(other_store.close)
        other = self.new_cache(other_store)
        started, release = threading.Event(), threading.Event()

        def slow():
            started.set()
            release.wait(10)
            return {"v": "first"}
        results = []
        first = threading.Thread(target=lambda: results.append(self.get(slow)))
        first.start()
        self.assertTrue(started.wait(10))
        fetch = Fetch({"v": "second"})
        got = self.get(fetch, cache=other)
        self.assertEqual((got.available, got.reason, fetch.calls), (False, "recent", 0))
        release.set()
        first.join(10)
        self.assertEqual(self.get(fetch, cache=other).payload, {"v": "first"})     # the first worker's answer, shared
        self.assertEqual(fetch.calls, 0)
        self.assertEqual(self.events(), 1)

    def test_two_workers_claiming_at_the_same_moment_get_one_claim(self):
        stores = [self.store] + [Store(**self.database) for _ in range(3)]
        for s in stores[1:]:
            self.addCleanup(s.close)
        gate = threading.Barrier(len(stores))
        answers = []

        def claim(s):
            gate.wait(10)
            answers.append(s.cache_claim("daily", self.clock, lccache.retry_wait, CAP)[0])
        threads = [threading.Thread(target=claim, args=(s,)) for s in stores]
        for t in threads:
            t.start()
        for t in threads:
            t.join(20)
        self.assertEqual(sorted(answers, key=str), [None, "recent", "recent", "recent"])
        self.assertEqual(self.events(), 1)

    def test_a_worker_that_died_mid_request_does_not_block_the_item_for_ever(self):
        self.assertEqual(self.store.cache_claim("item", self.clock, lccache.retry_wait, CAP), (None, 1, 0))
        fetch = Fetch()                                       # ... and it never stored an answer
        self.assertEqual(self.get(fetch).reason, "recent")
        self.clock += lccache.RETRY_GAP
        self.assertTrue(self.get(fetch).available)


class BoundsTest(CacheBase):
    def test_the_numbers(self):
        self.assertEqual((lccache.RETRY_GAP, lccache.RETRY_MAX), (600, DAY))
        self.assertEqual((lccache.PAUSE_FAILED, lccache.PAUSE_REFUSED, lccache.PAUSE_MAX), (600, 2 * 3600, 12 * 3600))
        self.assertEqual((store_module.CACHE_MAX_PAYLOAD, store_module.CACHE_MAX_ROWS, store_module.CACHE_MAX_PROBLEMS),
                         (128 * 1024, 400, 10_000))
        self.assertLessEqual(lccache.WAIT, 20)

    def test_the_number_of_items_is_bounded(self):
        with mock.patch.object(store_module, "CACHE_MAX_ROWS", 3):
            for i in range(3):
                self.assertTrue(self.store.cache_store(f"k{i}", {"i": i}, self.clock))
            self.assertFalse(self.store.cache_store("k3", {"i": 3}, self.clock))
            self.assertIsNone(self.store.cache_get("k3"))
            self.assertTrue(self.store.cache_store("k1", {"i": "again"}, self.clock))     # an item that exists is replaced
            self.assertEqual(self.store.cache_get("k1")["payload"], {"i": "again"})

    def test_a_claim_cannot_take_the_table_past_its_bound(self):
        with mock.patch.object(store_module, "CACHE_MAX_ROWS", 5):
            for i in range(40):                               # forty topic tags LeetCode listed at one time or another
                self.clock += 5
                self.assertTrue(self.get(Fetch({"i": i}), f"problems:made-up-{i}").available)
            self.get(Fetch(), "daily")
            self.get(Fetch(), "tags")
            self.store.cache_pause(self.clock - 1)
            keys = sorted(k for (k,) in self.store._read("SELECT key FROM lc_cache", ()))
            # Room was made by dropping the topic lists asked for longest ago, and nothing else.
            self.assertEqual(keys, ["!pause", "daily", "problems:made-up-37", "problems:made-up-38", "problems:made-up-39", "tags"])
            self.assertEqual(self.store.cache_get("problems:made-up-39")["payload"], {"i": 39})
            # A key that has its row is renewed in place.
            self.clock += 2 * DAY
            self.assertEqual(self.get(Fetch({"i": "again"}), "problems:made-up-38").payload, {"i": "again"})
            self.assertEqual(self.store._read("SELECT COUNT(*) FROM lc_cache", ()), [(6,)])     # five items and the pause row

    def test_a_full_table_with_nothing_to_drop_refuses_the_claim(self):
        with mock.patch.object(store_module, "CACHE_MAX_ROWS", 2):
            self.get(Fetch(), "daily")
            self.get(Fetch(), "tags")
            fetch = Fetch()
            got = self.get(fetch, "problems:array")
            self.assertEqual((got.available, got.reason, fetch.calls), (False, "full", 0))
            self.assertEqual(self.store.cache_claim("other", self.clock, lccache.retry_wait, CAP), ("full", 0, 0))
            self.assertEqual(self.events(), 2)                # a refused claim takes no slot of the cap
            self.assertEqual(self.store._read("SELECT COUNT(*) FROM lc_cache", ()), [(2,)])

    def test_the_problems_an_item_names_are_remembered_and_bounded(self):
        names = lambda payload: {p["slug"]: {"title": p["title"]} for p in payload["problems"]}
        item = {"problems": [{"slug": "made-up-one", "title": "One"}, {"slug": "made-up-two", "title": "Two"}]}
        self.get(Fetch(item), "problems:array", problems=names)
        self.assertEqual(self.store.known_problems(["made-up-one", "made-up-two", "made-up-three"]),
                         {"made-up-one": {"title": "One"}, "made-up-two": {"title": "Two"}})
        self.assertEqual(self.store.known_problems([]), {})
        self.assertEqual(len(self.store.known_problems([f"made-up-{i}" for i in range(450)] + ["made-up-one"])), 1)
        # A renewal updates what is known and never removes a problem a user's status may name.
        self.clock += DAY
        newer = {"problems": [{"slug": "made-up-one", "title": "One, retitled"}, {"slug": "made-up-three", "title": "Three"}]}
        with mock.patch.object(store_module, "CACHE_MAX_PROBLEMS", 2):
            self.get(Fetch(newer), "problems:array", problems=names)
        self.assertEqual(self.store.known_problems(["made-up-one", "made-up-two", "made-up-three"]),
                         {"made-up-one": {"title": "One, retitled"}, "made-up-two": {"title": "Two"}})   # full: three is not added

    def test_a_row_that_cannot_be_read_counts_as_no_copy(self):
        self.store._write("INSERT INTO lc_cache (key, payload, fetched, attempted) VALUES (?, ?, ?, ?)",
                          ("item", "{not json", self.clock - 10, self.clock - 10))
        self.assertEqual(self.store.cache_get("item"), {"payload": None, "fetched": None, "attempted": self.clock - 10})
        self.assertFalse(self.cache.peek("item").available)
        self.store._write("INSERT INTO lc_problem (slug, data, seen) VALUES (?, ?, ?)", ("made-up", "{not json", 1))
        self.assertEqual(self.store.known_problems(["made-up"]), {})

    def test_the_pause_row_is_not_an_item(self):
        self.store.cache_pause(self.clock + 100)
        self.assertFalse(self.cache.peek(store_module.CACHE_PAUSE_KEY).available)
        self.assertEqual(self.get(Fetch()).reason, "paused")

    def test_nothing_about_a_user_is_in_the_shared_tables(self):
        for table in ("lc_cache", "lc_problem"):
            self.assertNotIn("user", self.store.columns(table))
            self.assertNotIn(table, store_module.USER_TABLES)


if __name__ == "__main__":
    unittest.main()
