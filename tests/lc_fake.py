"""A stand-in for LeetCode, for tests. Nothing here contacts any host.

FakeLeetCode replaces `leetcode._open`, the one function that opens a
connection, and answers each of the four fixed queries with whatever the test
gave it. It also keeps a list of what was asked, so a test can say "exactly
one request" or "none at all".

Every title, slug, date and count below is MADE UP for the tests (a few slugs
are problems of prepgap's own catalogue, where a test needs one it knows).
"""
import json
from unittest import mock

from prepgap import leetcode
from test_leetcode import FakeResponse, answer

KINDS = {leetcode.QUERY_IMPORT: "import", leetcode.QUERY_DAILY: "daily",
         leetcode.QUERY_PROBLEMS: "problems", leetcode.QUERY_TAGS: "tags"}

TAGS = [("Array", "array"), ("Dynamic Programming", "dynamic-programming"), ("Trie", "trie"),
        ("Heap (Priority Queue)", "heap-priority-queue"), ("Monotonic Stack", "monotonic-stack"),
        ("Made Up Topic", "made-up-topic")]


def question(slug, title=None, difficulty="Easy", paid=False, number="901", tags=(("Array", "array"),), **extra) -> dict:
    """One problem in the shape LeetCode sends it."""
    q = {"questionFrontendId": number, "title": title if title is not None else slug.replace("-", " ").title(),
         "titleSlug": slug, "difficulty": difficulty, "isPaidOnly": paid,
         "topicTags": [{"name": name, "slug": tag} for name, tag in tags]}
    q.update(extra)
    return q


def daily(date="2026-12-23", slug="made-up-daily", **q) -> dict:
    return {"data": {"activeDailyCodingChallengeQuestion": {
        "date": date, "link": f"/problems/{slug}/", "question": question(slug, **q)}}}


def problems(questions, total=None) -> dict:
    return {"data": {"problemsetQuestionList": {"total": len(questions) if total is None else total,
                                                "questions": list(questions)}}}


def tags(pairs=TAGS) -> dict:
    return {"data": {"questionTopicTags": {"edges": [{"node": {"name": n, "slug": s}} for n, s in pairs]}}}


def recent(*rows) -> list[dict]:
    """rows are (slug, timestamp) or (slug, timestamp, title)."""
    return [{"title": r[2] if len(r) > 2 else r[0].replace("-", " ").title(), "titleSlug": r[0], "timestamp": str(r[1])}
            for r in rows]


def imported(recent_rows=(), **kwargs) -> dict:
    """An import answer: the counts of test_leetcode.answer plus a list of recent accepted submissions."""
    a = answer(**kwargs)
    a["data"]["recentAcSubmissionList"] = list(recent_rows)
    return a


class FakeLeetCode:
    """with FakeLeetCode(daily=..., tags=...) as lc: ...; lc.count("daily")

    An answer is a dict (sent as JSON), bytes, a FakeResponse, an exception
    (raised, as urllib would), or a function of the request's variables that
    returns one of those. A query that was given no answer fails the test:
    nothing may be asked that the test did not expect.
    """

    def __init__(self, **answers):
        self.answers = answers
        self.calls: list[tuple[str, dict]] = []
        self.requests = []

    def __enter__(self):
        self._patch = mock.patch.object(leetcode, "_open", side_effect=self._open)
        self._patch.start()
        return self

    def __exit__(self, *exc):
        self._patch.stop()
        return False

    def _open(self, request, timeout):
        body = json.loads(request.data)
        kind = KINDS[body["query"]]                    # KeyError: a text that is not one of the four
        self.calls.append((kind, body["variables"]))
        self.requests.append(request)
        if kind not in self.answers:
            raise AssertionError(f"LeetCode was asked for {kind!r}, which this test did not expect")
        result = self.answers[kind]
        if callable(result) and not isinstance(result, FakeResponse):
            result = result(body["variables"])
        if isinstance(result, BaseException):
            raise result
        return result if isinstance(result, FakeResponse) else FakeResponse(result)

    def count(self, kind: str | None = None) -> int:
        return len(self.calls) if kind is None else sum(1 for k, _ in self.calls if k == kind)
