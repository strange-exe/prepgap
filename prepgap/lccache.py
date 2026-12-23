"""The server's shared copy of public LeetCode lists, and when it is renewed.

Three things LeetCode says are the same for every user: which problem is
today's daily problem, which problems carry a topic tag, and which topic tags
exist. So the server keeps ONE copy of each (table `lc_cache`) and every user
is served from it. LeetCode is asked again only when a copy is old, and then
once for everybody, not once per user or per page view.

THE RULES, each held by a test in tests/test_lccache.py:
  - No background work: no timer, no thread, no job. A renewal happens inside
    the request of a signed-in user that needs the item, and only when the
    copy is not fresh.
  - One at a time. In this process one lock covers every renewal, so a burst
    of visitors causes one request; in the database `Store.cache_claim`
    records the attempt before the request goes out, so a second worker
    process that finds the same item old does not ask as well.
  - Polite. Every request takes a slot under the app-wide cap on requests to
    LeetCode (the counter the import by username uses). No slot: no request.
  - A failure is not answered with another try. After any failed attempt the
    same item is left alone for RETRY_GAP seconds, and every item for
    PAUSE_FAILED seconds; after a refusal (403, 429, a bot-check page) every
    item is left alone for PAUSE_REFUSED seconds. Nothing here tries to get
    round a refusal.
  - A stale copy is served while a renewal fails or is not allowed. Without
    any copy the caller is told the item is unavailable.
  - Switched off (PREPGAP_LEETCODE_IMPORT=off) nothing is ever requested.

This module does not know LeetCode: the caller (web.py) hands in the function
that fetches an item, so prepgap/leetcode.py stays the only file that names
the address, and web.py the only file that uses it.

All numbers are PROVISIONAL: reasoned, not measured, and LeetCode publishes
no limit to compare them with.
"""
import logging
import threading
from dataclasses import dataclass

RETRY_GAP = 10 * 60        # seconds one item is left alone after an attempt that did not answer
PAUSE_FAILED = 2 * 60      # seconds EVERY item is left alone after any failed attempt
PAUSE_REFUSED = 15 * 60    # the same after LeetCode refused this server
WAIT = 15.0                # seconds a request with no copy at all waits for a renewal another request is making
WAITERS = 4                # how many requests may wait at once; each one parks a worker thread

log = logging.getLogger("prepgap")


@dataclass
class Item:
    """What the cache gives back for one key."""
    payload: object | None      # the stored item, or None when there is no copy
    fetched: int | None         # when that copy arrived (seconds since 1970)
    stale: bool                 # True when the copy is older than its rule allows
    # Why no fresh copy could be had, or None: "off", "busy", "paused",
    # "recent", "capped", "failed", "too_large".
    reason: str | None = None

    @property
    def available(self) -> bool:
        return self.payload is not None


class SharedCache:
    def __init__(self, store, *, now, cap, errors, refused, enabled: bool = True):
        """`now()` gives whole seconds since 1970; `cap()` gives the app-wide
        limit as (key, limit, window); `errors` is the exception type a fetch
        raises when LeetCode gave no usable answer and `refused` the subtype
        that means it refused; `enabled` False means: never fetch."""
        self._store = store
        self._now = now
        self._cap = cap
        self._errors = errors
        self._refused = refused
        self.enabled = enabled
        self._lock = threading.Lock()                     # one renewal at a time in this process
        self._waiting = threading.BoundedSemaphore(WAITERS)

    def peek(self, key: str, fresh=None) -> Item:
        """The stored copy and nothing more: LeetCode is never asked."""
        return self._read(key, fresh, self._now())

    def _read(self, key: str, fresh, now: int, reason: str | None = None) -> Item:
        row = self._store.cache_get(key)
        if row is None or row["payload"] is None:
            return Item(None, None, True, reason)
        is_fresh = bool(fresh(row["payload"], row["fetched"], now)) if fresh else False
        return Item(row["payload"], row["fetched"], not is_fresh, None if is_fresh else reason)

    def get(self, key: str, fetch, fresh, *, recheck: int = RETRY_GAP, problems=None) -> Item:
        """The item for `key`: the stored copy if `fresh(payload, fetched,
        now)` says it is good, otherwise a renewed one if a renewal is
        allowed and works, otherwise the stale copy (or none).

        `fetch()` returns the new item (something json can store) or raises
        `errors`. `recheck` is how long an item is left alone after an
        attempt that WAS answered but did not make it fresh (the daily
        problem just after midnight, when LeetCode may still name
        yesterday's). `problems(payload)` names the problems in an item as
        {slug: metadata} for the index of known problems.
        """
        found = self._read(key, fresh, self._now())
        if not found.stale:
            return found
        if not self.enabled:
            found.reason = "off"
            return found
        if not self._lock.acquire(blocking=False):
            # Another request is renewing something right now.
            if found.available:
                found.reason = "busy"
                return found                  # a stale copy now beats a parked thread
            if not self._waiting.acquire(blocking=False):
                found.reason = "busy"
                return found
            try:
                got = self._lock.acquire(timeout=WAIT)
            finally:
                self._waiting.release()
            if not got:
                found.reason = "busy"
                return found
        try:
            now = self._now()
            # Again, inside the lock: the request we waited for, or another
            # worker process, may just have renewed exactly this item.
            found = self._read(key, fresh, now)
            if not found.stale:
                return found
            refusal = self._store.cache_claim(key, now, RETRY_GAP, recheck, self._cap())
            if refusal:
                found.reason = refusal
                return found
            try:
                payload = fetch()
            except self._errors as e:
                # The class name only: no part of an answer reaches the log.
                log.warning("LeetCode list not renewed: %s", type(e).__name__)
                self._store.cache_pause(now + (PAUSE_REFUSED if isinstance(e, self._refused) else PAUSE_FAILED))
                found.reason = "failed"
                return found
            if not self._store.cache_store(key, payload, now, problems(payload) if problems else None):
                log.warning("LeetCode list not kept: larger than the cache allows")
                found.reason = "too_large"
                return found
            return self._read(key, fresh, now)
        finally:
            self._lock.release()
