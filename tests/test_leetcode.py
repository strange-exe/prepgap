"""The import of public LeetCode skill counts by username.

NOTHING here contacts LeetCode or any other host: every test but those of one
class replaces `leetcode._open`, the one function that opens a connection, with
a fake that hands back a canned answer (or raises what urllib would raise).
The one class, TimeLimitTest, points the module at a server it starts itself on
127.0.0.1, because a time limit on a real connection cannot be shown with a
fake. The numbers in the fixtures are made up.

Two halves: the module (prepgap/leetcode.py: the request that is built, the
username rule, the checks on the answer) and the route (/api/me/leetcode/import:
limits, what is saved, the error codes, the switch).
"""
import contextlib
import http.client
import io
import json
import os
import pathlib
import re
import socket
import threading
import time
import unittest
import urllib.error
import urllib.request
from unittest import mock

from fastapi.testclient import TestClient

import support
from prepgap import auth, config, leetcode, web
from prepgap.importer import MAX_COUNT, as_pasted, parse_skills
from test_auth import PW, Base

ROOT = pathlib.Path(__file__).parent.parent
ROUTE = "/api/me/leetcode/import"
MARK = "BODY-MARKER-7391"       # put into fake answers; must never come out of the app

# Made-up counts. Zero-count tags are part of it on purpose.
GROUPS = {
    "advanced": [("Dynamic Programming", 11), ("Trie", 0), ("Union Find", 3)],
    "intermediate": [("Hash Table", 40), ("Depth-First Search", 12), ("Heap (Priority Queue)", 5)],
    "fundamental": [("Array", 90), ("String", 51), ("Two Pointers", 20)],
}
LEVELS = {"All": 120, "Easy": 70, "Medium": 44, "Hard": 6}
EXPECTED = {name: n for rows in GROUPS.values() for name, n in rows}
EXPECTED_SPLIT = {"Easy": 70, "Medium": 44, "Hard": 6}
# The same profile as a person would paste it from the Skills panel.
PASTE = "\n".join(f"{group.title()}\n" + "\n".join(f"{name}\nx{n}" for name, n in rows)
                  for group, rows in GROUPS.items())


def answer(groups=GROUPS, levels=LEVELS, **extra) -> dict:
    user = {"tagProblemCounts": {g: [{"tagName": name, "problemsSolved": n} for name, n in rows]
                                 for g, rows in groups.items()},
            "submitStatsGlobal": {"acSubmissionNum": [{"difficulty": d, "count": n} for d, n in levels.items()]}}
    user.update(extra)
    return {"data": {"matchedUser": user}}


def with_tag(**tag) -> dict:
    """A well-formed answer whose first advanced tag is replaced by `tag`."""
    a = answer()
    a["data"]["matchedUser"]["tagProblemCounts"]["advanced"][0] = tag
    return a


class FakeResponse:
    def __init__(self, body, content_type="application/json"):
        self.body = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.headers = {"Content-Type": content_type}
        self.read_sizes = []
        self.at = 0

    def read1(self, n=-1):
        """Like http.client's: the next piece, at most n bytes, b"" at the end."""
        self.read_sizes.append(n)
        piece = self.body[self.at:] if n is None or n < 0 else self.body[self.at:self.at + n]
        self.at += len(piece)
        return piece

    def __enter__(self):
        self.at = 0            # one object stands for every answer of a test: each call reads it from the start
        return self

    def __exit__(self, *exc):
        return False


def http_error(code: int, body: bytes = MARK.encode()) -> urllib.error.HTTPError:
    return urllib.error.HTTPError(leetcode.URL, code, "status text " + MARK, {}, io.BytesIO(body))


def opening(result):
    """Patch leetcode._open: return `result` (wrapped in a FakeResponse unless
    it already is one), or raise it if it is an exception."""
    if isinstance(result, BaseException):
        return mock.patch.object(leetcode, "_open", side_effect=result)
    if not isinstance(result, FakeResponse):
        result = FakeResponse(result)
    return mock.patch.object(leetcode, "_open", return_value=result)


class RequestTest(unittest.TestCase):
    """What is sent: one POST to one fixed address, with nothing that identifies a browser or a login."""

    def test_the_address_and_the_query_are_the_agreed_constants(self):
        self.assertEqual(leetcode.URL, "https://leetcode.com/graphql")
        self.assertEqual(leetcode.REFERER, "https://leetcode.com/")
        # The import: the counts as before, and the recent accepted submissions as a second field of
        # the SAME query, so an import is still one request.
        self.assertEqual(leetcode.QUERY_IMPORT,
                         "query skillStats($username: String!, $limit: Int!) { matchedUser(username: $username) { "
                         "tagProblemCounts { advanced { tagName problemsSolved } "
                         "intermediate { tagName problemsSolved } fundamental { tagName problemsSolved } } "
                         "submitStatsGlobal { acSubmissionNum { difficulty count } } } "
                         "recentAcSubmissionList(username: $username, limit: $limit) { title titleSlug timestamp } }")
        self.assertEqual(leetcode.QUERY_DAILY,
                         "query daily { activeDailyCodingChallengeQuestion { date link question { questionFrontendId "
                         "title titleSlug difficulty isPaidOnly topicTags { name slug } } } }")
        self.assertEqual(leetcode.QUERY_PROBLEMS,
                         "query getProblems($categorySlug: String, $limit: Int, $skip: Int, $filters: QuestionListFilterInput) { "
                         "problemsetQuestionList: questionList(categorySlug: $categorySlug, limit: $limit, skip: $skip, "
                         "filters: $filters) { total: totalNum questions: data { difficulty questionFrontendId isPaidOnly "
                         "title titleSlug topicTags { name slug } } } }")
        self.assertEqual(leetcode.QUERY_TAGS, "query questionTopicTags { questionTopicTags { edges { node { name slug } } } }")
        self.assertEqual(leetcode.QUERIES, (leetcode.QUERY_IMPORT, leetcode.QUERY_DAILY, leetcode.QUERY_PROBLEMS,
                                            leetcode.QUERY_TAGS))
        self.assertEqual((leetcode.RECENT_LIMIT, leetcode.PROBLEMS_LIMIT), (20, 50))
        self.assertEqual(leetcode.SLUG_PATTERN, "^[a-z0-9-]{1,120}$")
        self.assertEqual(leetcode.USERNAME_PATTERN, "^[A-Za-z0-9_-]{1,40}$")

    def test_exactly_one_post_with_fixed_headers_and_the_name_only_in_the_body(self):
        with opening(answer()) as opened:
            leetcode.fetch_skills("Some_user-1")
        self.assertEqual(opened.call_count, 1)                       # one request, no retry
        (request, timeout), kwargs = opened.call_args
        self.assertEqual(kwargs, {})
        self.assertEqual(timeout, leetcode.TIMEOUT)
        self.assertLessEqual(leetcode.TIMEOUT, 10)
        self.assertEqual(request.full_url, "https://leetcode.com/graphql")    # nothing appended: no query string, no path
        self.assertEqual(request.get_method(), "POST")
        self.assertEqual({k.lower(): v for k, v in request.header_items()},
                         {"content-type": "application/json", "referer": "https://leetcode.com/",
                          "user-agent": leetcode.USER_AGENT, "accept": "application/json"})
        self.assertEqual(json.loads(request.data),
                         {"query": leetcode.QUERY_IMPORT, "variables": {"username": "Some_user-1", "limit": 20}})
        self.assertNotIn(b"Some_user-1", request.full_url.encode())

    def test_no_cookie_no_token_and_an_honest_user_agent(self):
        with opening(answer()) as opened:
            leetcode.fetch_skills("someone")
        request = opened.call_args[0][0]
        names = {k.lower() for k, _ in request.header_items()}
        for forbidden in ("cookie", "authorization", "x-csrftoken", "x-requested-with", "origin"):
            self.assertNotIn(forbidden, names)
        self.assertTrue(leetcode.USER_AGENT.startswith("prepgap/"))
        for browser in ("Mozilla", "Chrome", "Safari", "Gecko", "AppleWebKit", "Firefox", "Edg"):
            self.assertNotIn(browser, leetcode.USER_AGENT)
        # The opener keeps no cookies between calls and has no way to add credentials.
        kinds = {type(h).__name__ for h in leetcode._opener.handlers}
        for handler in ("HTTPCookieProcessor", "HTTPBasicAuthHandler", "HTTPDigestAuthHandler"):
            self.assertNotIn(handler, kinds)
        source = (ROOT / "prepgap" / "leetcode.py").read_text(encoding="utf-8")
        for word in ("LEETCODE_SESSION", "csrftoken", "cookiejar", "CookieJar", "add_header", "environ"):
            self.assertNotIn(word, source)

    def test_redirects_are_not_followed(self):
        handlers = [h for h in leetcode._opener.handlers if isinstance(h, urllib.request.HTTPRedirectHandler)]
        self.assertEqual([type(h) for h in handlers], [leetcode._NoRedirect])
        request = leetcode.build_request("someone")
        for code in (301, 302, 303, 307, 308):
            self.assertIsNone(handlers[0].redirect_request(request, None, code, "Found", {}, "https://elsewhere.example/"))
        # urllib then raises the 3xx itself; it is reported, not chased.
        with opening(http_error(302)) as opened:
            with self.assertRaises(leetcode.Unavailable):
                leetcode.fetch_skills("someone")
        self.assertEqual(opened.call_count, 1)

    def test_only_open_touches_the_network(self):
        source = (ROOT / "prepgap" / "leetcode.py").read_text(encoding="utf-8")
        self.assertEqual(len(re.findall(r"\.open\(|urlopen\(", source)), 1)
        self.assertIn("return _opener.open(request, timeout=timeout)", source)
        for other in ("subprocess", "requests", "httpx", "sleep", "create_connection", ".request(", ".send(",
                      ".sendall(", "for attempt", "retry("):
            self.assertNotIn(other, source)
        # The socket module is used to END a connection when the time is up, and for nothing else.
        self.assertEqual(re.findall(r"socket\.[\w.]+", source), ["socket.socket.shutdown", "socket.SHUT_RDWR"])
        # One connection class, which only adds "tell the timer"; its connect() is the library's own.
        self.assertEqual(source.count("HTTPSConnection"), 1)
        self.assertEqual(source.count(".connect("), 1)
        self.assertIn("        super().connect()\n", source)
        # One while loop, and it reads the body of the one answer: nothing asks LeetCode a second time.
        self.assertEqual(re.findall(r"^ *while .*$", source, re.M), ["    while size <= MAX_BODY:"])
        self.assertEqual(len(re.findall(r"(?<!\w)_open\(", source)), 2)     # its definition and the one call


class UsernameTest(unittest.TestCase):
    GOOD = ("a", "Z", "0", "_", "-", "A_b-9", "a" * 40, "user_name-123")
    BAD = ("", " ", "a" * 41, "a b", " asha", "asha ", "asha\n", "asha\r\n", "a\tb", "a.b", "a/b", "../x", "..",
           "a\\b", "a?b", "a#b", "a%2Fb", "a%00", "a\x00b", "a@b", "a:b", "a&b=c", "a\"b", "a{b}", "$username",
           "\u00e1sha", "\uff41sha", "\u0661\u0662\u0663", "a\u200bb", "a\u202eb", "\u212aelvin", "a\u0301",
           "https://leetcode.com/u/asha/", "leetcode.com/u/asha", "asha/graphql", None, 5, 5.0, True, ["asha"],
           {"username": "asha"}, b"asha")

    def test_the_rule(self):
        for name in self.GOOD:
            with self.subTest(name=name):
                self.assertTrue(leetcode.valid_username(name))
        for name in self.BAD:
            with self.subTest(name=repr(name)):
                self.assertFalse(leetcode.valid_username(name))

    def test_a_bad_name_never_reaches_the_network(self):
        with opening(answer()) as opened:
            for name in self.BAD:
                with self.subTest(name=repr(name)):
                    with self.assertRaises(leetcode.BadUsername) as caught:
                        leetcode.fetch_skills(name)
                    self.assertEqual(caught.exception.code, "bad_username")
        self.assertEqual(opened.call_count, 0)

    def test_it_is_the_rule_the_page_uses(self):
        # app.js checks what is typed with LC_NAME; the server must not accept more, or less.
        page = (ROOT / "prepgap" / "static" / "app.js").read_text(encoding="utf-8")
        found = re.findall(r"^const LC_NAME = /(.+)/;$", page, re.M)
        self.assertEqual(found, [leetcode.USERNAME_PATTERN])


class AnswerTest(unittest.TestCase):
    def fetch(self, result, name="someone"):
        with opening(result):
            return leetcode.fetch_skills(name)

    def assertRaisesClean(self, kind, result):
        with self.assertRaises(kind) as caught:
            self.fetch(result)
        self.assertIs(type(caught.exception), kind)
        self.assertNotIn(MARK, str(caught.exception))        # no part of the response in the message
        self.assertLess(len(str(caught.exception)), 80)
        return caught.exception

    def test_a_good_answer(self):
        got = self.fetch(answer())
        self.assertEqual(got, {"skills": EXPECTED, "difficulty": EXPECTED_SPLIT, "recent": []})
        self.assertEqual(list(got["skills"])[:3], ["Dynamic Programming", "Trie", "Union Find"])   # the panel's order

    def test_it_is_what_a_paste_of_the_same_profile_gives(self):
        self.assertEqual(self.fetch(answer())["skills"], parse_skills(PASTE))

    def test_a_zero_is_kept_as_a_zero(self):
        # The answer lists every tag, so a 0 was measured. A pasted "Trie x0" is stored the same way.
        self.assertEqual(self.fetch(answer())["skills"]["Trie"], 0)
        self.assertEqual(parse_skills("Trie x0"), {"Trie": 0})

    def test_names_go_through_the_paste_rules(self):
        groups = {"advanced": [("  Two   Pointers ", 4), ("Monotonic Stack", 2), ("Graph<b>", 9), ("Trie x5", 2),
                               ("Advanced", 3), ("\u0422\u0440\u0438\u0435", 1), ("Divide and Conquer", 6)]}
        got = self.fetch(answer(groups))["skills"]
        # Spaces collapsed; a label no preset knows is kept as it is; names a paste could not store whole are left out.
        self.assertEqual(got, {"Two Pointers": 4, "Monotonic Stack": 2, "Divide and Conquer": 6})
        for name, n in got.items():
            self.assertEqual(parse_skills(f"{name} x{n}"), {name: n})
        self.assertIsNone(as_pasted("Trie\nGraph", 1))
        self.assertIsNone(as_pasted("Trie", -1))
        self.assertIsNone(as_pasted("Trie", True))
        self.assertIsNone(as_pasted("Trie", MAX_COUNT + 1))
        self.assertEqual(as_pasted("Trie", MAX_COUNT), ("Trie", MAX_COUNT))

    def test_a_tag_listed_twice_keeps_the_later_count_like_a_paste(self):
        groups = {"advanced": [("Trie", 1)], "fundamental": [("Trie", 7)]}
        self.assertEqual(self.fetch(answer(groups))["skills"], parse_skills("Trie x1\nTrie x7"))

    def test_difficulty_is_none_unless_all_three_are_there(self):
        self.assertEqual(self.fetch(answer(levels={"Hard": 1, "Easy": 3, "Medium": 2}))["difficulty"],
                         {"Easy": 3, "Medium": 2, "Hard": 1})
        self.assertIsNone(self.fetch(answer(levels={"All": 9, "Easy": 3, "Medium": 6}))["difficulty"])
        self.assertIsNone(self.fetch(answer(submitStatsGlobal=None))["difficulty"])
        self.assertIsNone(self.fetch(answer(submitStatsGlobal={"acSubmissionNum": None}))["difficulty"])
        a = answer()
        del a["data"]["matchedUser"]["submitStatsGlobal"]
        self.assertIsNone(self.fetch(a)["difficulty"])

    def test_a_user_with_no_tags_is_an_empty_result_not_an_error(self):
        self.assertEqual(self.fetch(answer({"advanced": [], "intermediate": [], "fundamental": []}))["skills"], {})
        self.assertEqual(self.fetch({"data": {"matchedUser": {"tagProblemCounts": {"advanced": None}}}}),
                         {"skills": {}, "difficulty": None, "recent": []})

    def test_unknown_user(self):
        # ASSUMED shapes (nobody has checked the live service): matchedUser null, with or without errors.
        for body in ({"data": {"matchedUser": None}},
                     {"data": {"matchedUser": None}, "errors": [{"message": "That user does not exist. " + MARK}]},
                     {"data": None, "errors": [{"message": "That user does not exist."}]},
                     {"errors": [{"message": "User matching query does not exist."}]}):
            with self.subTest(body=body):
                self.assertEqual(self.assertRaisesClean(leetcode.UnknownUser, body).code, "unknown_user")

    def test_refused(self):
        page = ("<!DOCTYPE html><html><title>Just a moment...</title>" + MARK + "</html>").encode()
        for result in (http_error(403), http_error(429), http_error(401), http_error(403, page),
                       FakeResponse(page, "text/html; charset=UTF-8"),
                       FakeResponse(page, "application/json"),              # a page under a JSON label
                       FakeResponse(b"\n\n  " + page, ""),
                       FakeResponse(json.dumps(answer()).encode(), "text/html")):
            with self.subTest(result=result):
                self.assertEqual(self.assertRaisesClean(leetcode.Refused, result).code, "refused")

    def test_unavailable(self):
        for result in (TimeoutError("timed out " + MARK), socket.timeout("timed out"),
                       urllib.error.URLError("[Errno -2] Name or service not known " + MARK),
                       ConnectionResetError(104, "reset"), OSError("tls " + MARK),
                       http_error(500), http_error(502), http_error(503), http_error(504), http_error(301)):
            with self.subTest(result=result):
                self.assertEqual(self.assertRaisesClean(leetcode.Unavailable, result).code, "unavailable")

    def test_a_slow_body_is_unavailable_too(self):
        class Slow(FakeResponse):
            def read1(self, n=-1):
                raise TimeoutError("The read operation timed out")
        self.assertRaisesClean(leetcode.Unavailable, Slow(answer()))

    def test_a_body_that_trickles_in_is_given_up_on_when_the_budget_is_spent(self):
        # Each read succeeds well inside TIMEOUT, so the socket timeout never fires:
        # only a limit on the whole exchange stops this. The clock is a fake one.
        clock = [1000.0]

        class Drip(FakeResponse):
            def read1(self, n=-1):
                clock[0] += 2.0                       # two seconds pass, then one more byte arrives
                return super().read1(1)
        response = Drip(answer())
        with mock.patch.object(leetcode, "_now", lambda: clock[0]):
            error = self.assertRaisesClean(leetcode.Unavailable, response)
        self.assertEqual(str(error), "no complete answer in time")
        self.assertEqual(len(response.read_sizes), leetcode.BUDGET // 2)      # it stopped at the budget, not at the end
        self.assertLess(response.at, len(response.body))
        # The same answer in the same small pieces, quickly: read whole.
        quick = FakeResponse(answer())
        quick.read1 = lambda n=-1, piece=FakeResponse.read1: piece(quick, 7)
        self.assertEqual(self.fetch(quick)["skills"], EXPECTED)

    def test_an_answer_that_ends_as_the_budget_runs_out_is_not_used(self):
        # A connection shut by the timer can look like the end of a body. Nothing read by then is trusted.
        clock = [0.0]

        class Late(FakeResponse):
            def read1(self, n=-1):
                piece = super().read1(n)
                if not piece:
                    clock[0] += leetcode.BUDGET
                return piece
        with mock.patch.object(leetcode, "_now", lambda: clock[0]):
            self.assertRaisesClean(leetcode.Unavailable, Late(answer()))

    def test_the_budget_is_a_few_seconds_and_covers_more_than_one_step(self):
        self.assertGreater(leetcode.BUDGET, leetcode.TIMEOUT)
        self.assertLessEqual(leetcode.BUDGET, 15)
        self.assertLessEqual(leetcode.CHUNK, leetcode.MAX_BODY)

    def test_malformed_answers(self):
        whole = json.dumps(answer()).encode()
        for body in (b"", b"   ", whole[:-20], b"{" + MARK.encode(), b"[]", b"null", b"17", b'"text"', b"\xff\xfe\x00",
                     b"[" * 100_000, b"{}", b'{"data": []}', b'{"data": {}}', b'{"data": null}',
                     b'{"data": null, "errors": [{"message": "Syntax Error"}]}', b'{"errors": "no"}',
                     b'{"data": {"matchedUser": []}}', b'{"data": {"matchedUser": "x"}}', b'{"data": {"matchedUser": {}}}',
                     b'{"data": {"matchedUser": {"tagProblemCounts": null}}}',
                     b'{"data": {"matchedUser": {"tagProblemCounts": []}}}',
                     b'{"data": {"matchedUser": {"tagProblemCounts": {"advanced": {}}}}}',
                     b'{"data": {"matchedUser": {"tagProblemCounts": {"advanced": ["Trie"]}}}}'):
            with self.subTest(body=body[:40]):
                self.assertEqual(self.assertRaisesClean(leetcode.Unexpected, FakeResponse(body)).code, "unexpected")
        for code in (400, 404, 405, 418):
            with self.subTest(code=code):
                self.assertRaisesClean(leetcode.Unexpected, http_error(code))

    def test_an_oversized_answer_is_cut_off_and_refused(self):
        padded = answer()
        padded["padding"] = "x" * (leetcode.MAX_BODY + 10)
        response = FakeResponse(padded)
        self.assertRaisesClean(leetcode.Unexpected, response)
        self.assertEqual(response.at, leetcode.MAX_BODY + 1)               # never reads more than the cap plus one
        self.assertLessEqual(max(response.read_sizes), leetcode.CHUNK)
        self.assertGreater(min(response.read_sizes), 0)
        # Just under the cap is read whole.
        fits = answer()
        fits["padding"] = "x" * (leetcode.MAX_BODY - len(json.dumps(answer())) - 20)
        self.assertEqual(self.fetch(FakeResponse(fits))["skills"], EXPECTED)

    def test_hostile_values_are_refused_whole(self):
        many = {"advanced": [(f"Tag {'abcdefghij'[i % 10]}{'abcdefghij'[i // 10 % 10]}{'abcdefghij'[i // 100]}", 1)
                             for i in range(leetcode.MAX_TAGS + 1)]}
        spread = {g: [(f"{g} {'abcdefghijklmnopqrstuvwxyz'[i % 26]}{'abcdefghij'[i // 26]}", 1) for i in range(70)]
                  for g in ("advanced", "intermediate", "fundamental")}       # 210 across the groups
        cases = {
            "negative": with_tag(tagName="Trie", problemsSolved=-1),
            "huge": with_tag(tagName="Trie", problemsSolved=MAX_COUNT + 1),
            "400 digits": with_tag(tagName="Trie", problemsSolved=10 ** 400),
            "float": with_tag(tagName="Trie", problemsSolved=3.0),
            "bool": with_tag(tagName="Trie", problemsSolved=True),
            "text": with_tag(tagName="Trie", problemsSolved="3"),
            "null": with_tag(tagName="Trie", problemsSolved=None),
            "list": with_tag(tagName="Trie", problemsSolved=[3]),
            "missing count": with_tag(tagName="Trie"),
            "name is a number": with_tag(tagName=7, problemsSolved=1),
            "name is null": with_tag(tagName=None, problemsSolved=1),
            "name is a list": with_tag(tagName=["Trie"], problemsSolved=1),
            "empty name": with_tag(tagName="", problemsSolved=1),
            "long name": with_tag(tagName="T" * (leetcode.MAX_NAME + 1), problemsSolved=1),
            "missing name": with_tag(problemsSolved=1),
            "too many tags": answer(many),
            "too many tags across groups": answer(spread),
            "difficulty negative": answer(levels={"Easy": -1, "Medium": 1, "Hard": 1}),
            "difficulty huge": answer(levels={"Easy": 10 ** 30, "Medium": 1, "Hard": 1}),
            "difficulty text": answer(levels={"Easy": "9", "Medium": 1, "Hard": 1}),
            "difficulty bool": answer(levels={"Easy": False, "Medium": 1, "Hard": 1}),
            "difficulty not a list": answer(submitStatsGlobal={"acSubmissionNum": {"Easy": 1}}),
            "difficulty rows not objects": answer(submitStatsGlobal={"acSubmissionNum": ["Easy", 1]}),
            "difficulty name not text": answer(submitStatsGlobal={"acSubmissionNum": [{"difficulty": 1, "count": 1}]}),
            "difficulty list too long": answer(levels={f"L{i}": 1 for i in range(17)}),
            "stats not an object": answer(submitStatsGlobal=[1]),
        }
        for label, body in cases.items():
            with self.subTest(case=label):
                self.assertRaisesClean(leetcode.Unexpected, body)
        # The bounds themselves are accepted.
        edge = with_tag(tagName="T" * leetcode.MAX_NAME, problemsSolved=MAX_COUNT)
        self.assertEqual(self.fetch(edge)["skills"]["T" * leetcode.MAX_NAME], MAX_COUNT)
        full = {"advanced": many["advanced"][:leetcode.MAX_TAGS]}
        self.assertEqual(len(self.fetch(answer(full))["skills"]), leetcode.MAX_TAGS)


class TimeLimitTest(unittest.TestCase):
    """The whole exchange has a time limit, on a real connection.

    A server on 127.0.0.1 (started here, nothing else is contacted) answers a
    byte at a time. Every single read succeeds long before leetcode.TIMEOUT,
    so only the limit on the whole exchange can end the call."""
    BUDGET = 0.4
    DRIP = 0.05

    def serve(self, first: bytes, drip: bytes = b" "):
        listener = socket.create_server(("127.0.0.1", 0))
        self.addCleanup(listener.close)
        seen = {"closed": threading.Event(), "request": b""}

        def run():
            try:
                conn, _ = listener.accept()
            except OSError:
                return
            with conn:
                conn.settimeout(5)
                try:
                    while b"skillStats" not in seen["request"]:
                        seen["request"] += conn.recv(65536)
                    conn.sendall(first)
                    for _ in range(int(5 / self.DRIP)):          # five seconds at most: the test fails long before
                        time.sleep(self.DRIP)
                        conn.sendall(drip)
                except OSError:
                    pass                                         # the client ended the connection: what is wanted
                seen["closed"].set()
        thread = threading.Thread(target=run, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 6)

        class Connection(leetcode._Watched, http.client.HTTPConnection):
            pass

        class Handler(urllib.request.HTTPHandler):
            def http_open(self, req):
                return self.do_open(Connection, req)
        address = "http://127.0.0.1:%d/graphql" % listener.getsockname()[1]
        for name, value in (("URL", address), ("BUDGET", self.BUDGET),
                            ("_opener", urllib.request.build_opener(leetcode._NoRedirect, Handler))):
            patch = mock.patch.object(leetcode, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        return seen

    def assertGivenUpOn(self, seen):
        started = time.monotonic()
        with self.assertRaises(leetcode.Unavailable) as caught:
            leetcode.fetch_skills("someone")
        took = time.monotonic() - started
        self.assertEqual(str(caught.exception), "no complete answer in time")
        self.assertGreaterEqual(took, self.BUDGET * 0.9)
        self.assertLess(took, self.BUDGET + 2)                   # not leetcode.TIMEOUT, and not "for as long as it drips"
        self.assertLess(self.BUDGET + 2, leetcode.TIMEOUT)
        self.assertTrue(seen["closed"].wait(5), "the connection was left open")
        self.assertIn(b"POST /graphql HTTP/1.1", seen["request"])
        # No timer thread is left behind. The timer that just fired is what ended the read,
        # so it can still be on its way out when this line runs: give it a moment to finish
        # before counting, or the check fails about one run in eight for no fault of the code.
        waited = time.monotonic() + 3
        while threading.active_count() > self.threads and time.monotonic() < waited:
            time.sleep(0.01)
        self.assertEqual(threading.active_count(), self.threads)

    def setUp(self):
        self.threads = threading.active_count()

    def test_a_body_that_drips(self):
        head = b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: 200000\r\n\r\n"
        self.assertGivenUpOn(self.serve(head))

    def test_a_body_that_drips_with_no_length(self):
        # Without a length the end of the connection is the end of the body: a shut connection must not pass for one.
        whole = json.dumps(answer()).encode()
        head = b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nConnection: close\r\n\r\n"
        self.assertGivenUpOn(self.serve(head + whole, drip=b" "))

    def test_headers_that_drip(self):
        # The body loop is never reached: the read that waits is inside the HTTP library.
        self.assertGivenUpOn(self.serve(b"HTTP/1.1 200 OK\r\nX-Slow: ", drip=b"a"))

    def test_a_quick_answer_from_the_same_server_is_read(self):
        whole = json.dumps(answer()).encode()
        head = b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: %d\r\n\r\n" % len(whole)
        seen = self.serve(head + whole)
        self.assertEqual(leetcode.fetch_skills("someone")["skills"], EXPECTED)
        self.assertTrue(seen["closed"].wait(5))
        self.assertIsNone(getattr(leetcode._running, "exchange", None))

    def test_a_connection_made_after_the_time_is_up_is_shut_too(self):
        ours, theirs = socket.socketpair()
        self.addCleanup(ours.close)
        self.addCleanup(theirs.close)
        exchange = leetcode._Exchange(60)
        exchange._shut()                                         # what the timer calls
        self.assertTrue(exchange.spent())
        exchange.watch(ours)
        theirs.settimeout(2)
        self.assertEqual(theirs.recv(1), b"")                    # shut: the other side reads the end

    def test_the_real_opener_uses_the_watched_connection_and_nothing_else_new(self):
        kinds = [type(h) for h in leetcode._opener.handlers if isinstance(h, urllib.request.HTTPSHandler)]
        self.assertEqual(kinds, [leetcode._Handler])
        self.assertEqual(leetcode._Connection.__mro__[:3],
                         (leetcode._Connection, leetcode._Watched, http.client.HTTPSConnection))
        self.assertEqual(set(vars(leetcode._Watched)) - {"__module__", "__doc__", "__dict__", "__weakref__",
                                                         "__firstlineno__", "__static_attributes__"}, {"connect"})


class SwitchTest(unittest.TestCase):
    def test_on_only_when_unset_or_it_says_on(self):
        self.assertTrue(config.leetcode_import({}))
        for on in ("", " ", "on", "ON", " On ", "1", "true", "True", "yes"):
            self.assertTrue(config.leetcode_import({"PREPGAP_LEETCODE_IMPORT": on}), on)
        for off in ("off", "OFF", " Off ", "OFF ", " off", "0", "false", "False", "no"):
            self.assertFalse(config.leetcode_import({"PREPGAP_LEETCODE_IMPORT": off}), off)
            self.assertTrue(config.leetcode_import_says_off({"PREPGAP_LEETCODE_IMPORT": off}), off)

    def test_a_value_nobody_defined_stops_the_import(self):
        # The switch is how the owner stops every request to LeetCode. What an operator might
        # reasonably type to stop it, and a typing mistake, must not leave it running.
        for unclear in ("disabled", "disable", "n", "none", "stop", "of", "offf", "o ff", "-", "2", "null", "anything"):
            env = {"PREPGAP_LEETCODE_IMPORT": unclear}
            self.assertFalse(config.leetcode_import(env), unclear)
            self.assertFalse(config.leetcode_import_says_off(env), unclear)
        self.assertFalse(set(config.LEETCODE_IMPORT_ON) & set(config.LEETCODE_IMPORT_OFF))

    def test_an_unknown_value_is_logged_at_start_up_and_a_known_one_is_not(self):
        def start(value):
            with mock.patch.dict(os.environ, {"PREPGAP_LEETCODE_IMPORT": value}):
                return support.new_app(self)
        with self.assertLogs("prepgap", "WARNING") as logs:
            start("disabled")
        self.assertEqual(len(logs.output), 1)
        self.assertIn("PREPGAP_LEETCODE_IMPORT", logs.output[0])
        self.assertIn("OFF", logs.output[0])
        self.assertNotIn("disabled", logs.output[0])               # the value itself is not written to the log
        for known in ("off", "on", ""):
            with self.assertNoLogs("prepgap", "WARNING"):
                start(known)

    def test_it_is_documented_where_settings_are_listed(self):
        for name in (".env.example", "render.yaml", "README.md"):
            self.assertTrue("PREPGAP_LEETCODE_IMPORT" in (ROOT / name).read_text(encoding="utf-8"), name)


class RouteBase(Base):
    def setUp(self):
        super().setUp()
        os.environ.pop("PREPGAP_LEETCODE_IMPORT", None)
        self.a = self.signup("asha")

    def post(self, client, name="asha_lc", **kwargs):
        return client.post(ROUTE, json={"username": name}, **kwargs)

    def events(self, prefix="lc-"):
        return self.count("auth_events", "WHERE substr(key, 1, ?) = ?", (len(prefix), prefix))

    def assertNothingSaved(self, username="asha"):
        uid = self.uid(username)
        self.assertEqual(self.count("skills", 'WHERE "user" = ?', (uid,)), 0)
        self.assertEqual(self.count("lc_import", 'WHERE "user" = ?', (uid,)), 0)


class ImportRouteTest(RouteBase):
    def test_success_stores_exactly_what_the_equivalent_paste_stores(self):
        b = self.signup("ravi")
        with opening(answer()) as opened:
            r = self.post(self.a)
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(opened.call_count, 1)
        pasted = b.post("/api/me/skills", json={"text": PASTE, "difficulty": EXPECTED_SPLIT})
        self.assertEqual(pasted.status_code, 200)
        got, same = r.json(), pasted.json()
        # Everything the paste route returns, with the same values ...
        self.assertEqual({k: got[k] for k in same}, same)
        self.assertEqual(got["difficulty_carried_forward"], False)
        # ... plus what the page needs to say where it came from.
        self.assertEqual({k: got[k] for k in got if k not in same},
                         {"source": "leetcode-import", "username": "asha_lc", "topics": len(EXPECTED),
                          # The fixture lists no recent accepted submissions: said, and nothing marked.
                          "recent": {"status": "empty", "detail": web.LC_RECENT["empty"], "listed": 0, "known": 0,
                                     "marked": []}})
        a_id, b_id = self.uid("asha"), self.uid("ravi")
        self.assertEqual(self.store.get_skills(a_id), self.store.get_skills(b_id))
        self.assertEqual(self.store.get_skills(a_id), (EXPECTED, EXPECTED_SPLIT))
        strip = lambda rows: [{k: v for k, v in row.items() if k != "ts"} for row in rows]
        self.assertEqual(strip(self.store.skills_history(a_id)), strip(self.store.skills_history(b_id)))
        # The report, the history and the export read it like any snapshot.
        rep_a, rep_b = self.a.get("/api/me/report").json(), b.get("/api/me/report").json()
        for key in ("has_skills", "difficulty", "gaps", "missing_goal_topics", "off_goal", "practice"):
            self.assertEqual(rep_a[key], rep_b[key], key)
        # The findings are the same too, with the same numbers behind them. Only the sentence about goal
        # topics that are absent differs: after a paste a group may have been left closed, after an import
        # LeetCode's answer did not hold them, and the report must not tell that person to press "Show more".
        plain = lambda rep: [{k: v for k, v in i.items() if k != "text" or i["kind"] != "zero-core"} for i in rep["insights"]]
        self.assertEqual(plain(rep_a), plain(rep_b))
        for rep, words, never in ((rep_a, "not listed by LeetCode for that username", "paste"), (rep_b, "not in your paste", "not listed")):
            texts = [i["text"] for i in rep["insights"] if i["kind"] == "zero-core"]
            self.assertEqual(len(texts), 1)
            self.assertIn(words, texts[0])
            self.assertNotIn(never, texts[0])
        self.assertTrue(rep_a["has_skills"])
        self.assertEqual(len(self.a.get("/api/me/history").json()["points"]), 1)
        export = self.a.get("/api/me/export").json()
        self.assertEqual([(s["solved"], s["difficulty"]) for s in export["skills"]], [(EXPECTED, EXPECTED_SPLIT)])
        self.assertEqual(export["lc_import"]["username"], "asha_lc")
        # Where it came from: noted for the import, absent for the paste.
        last = rep_a["leetcode_import"]["last"]
        self.assertEqual((last["username"], last["current"]), ("asha_lc", True))
        self.assertEqual(last["imported"], rep_a["skills_saved"])
        self.assertEqual(rep_b["leetcode_import"], {"enabled": True, "last": None})

    def test_a_paste_after_an_import_makes_the_import_no_longer_current(self):
        with opening(answer()):
            self.post(self.a)
        self.assertEqual(self.a.post("/api/me/skills", json={"text": "Array x91"}).status_code, 200)
        last = self.a.get("/api/me/report").json()["leetcode_import"]["last"]
        self.assertEqual((last["username"], last["current"]), ("asha_lc", False))
        self.clock += web.LC_COOLDOWN + 1
        with opening(answer()):
            self.assertEqual(self.post(self.a, "Other-Name").status_code, 200)
        last = self.a.get("/api/me/report").json()["leetcode_import"]["last"]
        self.assertEqual((last["username"], last["current"]), ("Other-Name", True))
        self.assertEqual(self.count("lc_import"), 1)                # replaced, not appended
        self.assertEqual(self.count("skills"), 3)                   # every save is a new snapshot

    def test_difficulty_missing_from_the_answer_is_carried_forward_like_an_empty_paste_box(self):
        self.a.post("/api/me/skills", json={"text": "Array x1", "difficulty": {"Easy": 1, "Medium": 2, "Hard": 3}})
        with opening(answer(submitStatsGlobal=None)):
            r = self.post(self.a).json()
        self.assertEqual((r["difficulty"], r["difficulty_carried_forward"]), ({"Easy": 1, "Medium": 2, "Hard": 3}, True))
        self.assertEqual(self.store.get_skills(self.uid("asha")), (EXPECTED, {"Easy": 1, "Medium": 2, "Hard": 3}))

    def test_each_failure_has_its_own_code_status_and_fixed_sentence_and_saves_nothing(self):
        page = ("<html>" + MARK + "</html>").encode()
        cases = [("unknown_user", 404, {"data": {"matchedUser": None}, "errors": [{"message": MARK}]}),
                 ("refused", 502, http_error(403)), ("refused", 502, http_error(429)),
                 ("refused", 502, FakeResponse(page, "text/html")),
                 ("unavailable", 502, TimeoutError(MARK)), ("unavailable", 502, urllib.error.URLError(MARK)),
                 ("unavailable", 502, http_error(503)),
                 ("unexpected", 502, FakeResponse(b"{" + MARK.encode())),
                 ("unexpected", 502, with_tag(tagName="Trie", problemsSolved=-5)),
                 ("unexpected", 502, FakeResponse(b"x" * (leetcode.MAX_BODY + 5))),
                 ("no_topics", 422, answer({"advanced": []}))]
        sentences = {}
        per_ip = mock.patch.object(web, "LC_MAX_PER_IP", 100)      # eleven lookups from one address in this test
        per_ip.start()
        self.addCleanup(per_ip.stop)
        for code, status, result in cases:
            with self.subTest(code=code, result=result):
                self.clock += web.LC_COOLDOWN + 1
                quiet = code == "no_topics"      # LeetCode answered properly: nothing to log
                with opening(result) as opened, \
                        (contextlib.nullcontext() if quiet else self.assertLogs("prepgap", "WARNING")) as logs:
                    r = self.post(self.a, "Typed_Name")
                self.assertEqual(opened.call_count, 1)
                self.assertEqual((r.status_code, r.json()["code"]), (status, code), r.text)
                self.assertEqual(r.json(), {"detail": web.LC_ERRORS[code][1], "code": code})
                self.assertNotIn(MARK, r.text)                # nothing of the response
                self.assertNotIn("Typed_Name", r.text)        # nothing the user typed
                if not quiet:
                    self.assertNotIn(MARK, " ".join(logs.output))
                    self.assertNotIn("Typed_Name", " ".join(logs.output))
                sentences[code] = r.json()["detail"]
                self.assertNothingSaved()
        self.assertEqual(len(set(sentences.values())), len(sentences))      # distinct
        self.assertFalse(self.a.get("/api/me/report").json()["has_skills"])
        # A 502, never a 503: the page's network layer repeats a request that got a 503.
        self.assertNotIn(503, {status for status, _ in web.LC_ERRORS.values()})

    def test_the_sentences_are_plain_and_say_what_to_do(self):
        self.assertEqual(set(web.LC_ERRORS), {"not_available", "bad_username", "unknown_user", "refused",
                                              "unavailable", "unexpected", "no_topics"})
        self.assertEqual(set(web.LC_LIMITED), {"cooldown", "daily", "address", "global"})
        for code, (_, sentence) in web.LC_ERRORS.items():
            self.assertRegex(sentence, r"^[A-Z].*\.$", code)
        for code in ("not_available", "unknown_user", "refused", "unavailable", "unexpected"):
            self.assertIn("aste your Skills panel instead", web.LC_ERRORS[code][1], code)
        for sentence in web.LC_LIMITED.values():
            self.assertIn("aste your Skills panel instead", sentence)

    def test_a_bad_username_is_refused_before_anything_else_happens(self):
        with opening(answer()) as opened:
            for name in UsernameTest.BAD:
                if isinstance(name, bytes):
                    continue
                with self.subTest(name=repr(name)):
                    r = self.a.post(ROUTE, json={"username": name})
                    self.assertEqual((r.status_code, r.json()), (422, {"detail": web.LC_ERRORS["bad_username"][1],
                                                                       "code": "bad_username"}))
            for body in ({}, {"user": "asha_lc"}, {"username": None}, {"name": "asha_lc", "username": ""}):
                r = self.a.post(ROUTE, json=body)
                self.assertEqual((r.status_code, r.json()["code"]), (422, "bad_username"), body)
        self.assertEqual(opened.call_count, 0)
        self.assertEqual(self.events(), 0)            # no request went out, so no limit was used up
        self.assertNothingSaved()

    def test_it_needs_a_session_and_the_page_s_own_origin(self):
        with opening(answer()) as opened:
            r = self.client().post(ROUTE, json={"username": "asha_lc"})
            self.assertEqual((r.status_code, r.json()), (401, {"detail": web.NOT_SIGNED_IN}))
            for headers in ({"Origin": "https://evil.example"}, {"Origin": "null"},
                            {"Origin": "https://leetcode.com"}, {"Origin": "http://testserver:8000"}):
                r = self.post(self.a, headers=headers)
                self.assertEqual(r.status_code, 403, headers)
            self.assertEqual(self.a.get(ROUTE).status_code, 405)         # a link or an image cannot start one
        self.assertEqual(opened.call_count, 0)
        self.assertEqual(self.events(), 0)
        self.assertNothingSaved()

    def test_two_users_do_not_see_or_change_each_other(self):
        b = self.signup("ravi")
        with opening(answer()):
            self.assertEqual(self.post(self.a, "asha_lc").status_code, 200)
        rep = b.get("/api/me/report").json()
        self.assertEqual((rep["has_skills"], rep["leetcode_import"]["last"]), (False, None))
        self.assertNotIn("asha_lc", b.get("/api/me/export").text)
        before = (self.store.get_skills(self.uid("asha")), self.store.get_lc_import(self.uid("asha")))
        with opening(answer({"advanced": [("Trie", 1)]}, {"Easy": 1, "Medium": 0, "Hard": 0})):
            # Naming A in every way a request can: only the session decides whose rows are written.
            r = b.post(ROUTE + f"?user={self.uid('asha')}", headers={"X-User": self.uid("asha")},
                       json={"username": "ravi_lc", "user": self.uid("asha"), "user_id": int(self.uid("asha"))})
        self.assertEqual(r.status_code, 200)
        self.assertEqual((self.store.get_skills(self.uid("asha")), self.store.get_lc_import(self.uid("asha"))), before)
        self.assertEqual(self.store.get_skills(self.uid("ravi")), ({"Trie": 1}, {"Easy": 1, "Medium": 0, "Hard": 0}))
        self.assertEqual(self.store.get_lc_import(self.uid("ravi"))["username"], "ravi_lc")
        # Deleting A removes A's note and counters, and leaves B's.
        self.assertEqual(self.a.post("/api/auth/delete", json={"password": PW}).status_code, 200)
        self.assertEqual(self.count("lc_import"), 1)
        self.assertEqual(self.events("lc-user:"), 1)
        self.assertEqual(self.events("lc-day:"), 1)

    def test_the_outbound_call_runs_off_the_event_loop(self):
        import asyncio
        import inspect
        route = next(r for r in self.app.routes if getattr(r, "path", "") == ROUTE)
        self.assertEqual(route.methods, {"POST"})
        self.assertFalse(inspect.iscoroutinefunction(route.endpoint))     # plain def: FastAPI runs it on a worker thread
        seen = {}

        def record(request, timeout):
            try:
                asyncio.get_running_loop()
                seen["loop"] = True
            except RuntimeError:
                seen["loop"] = False
            return FakeResponse(answer())
        with mock.patch.object(leetcode, "_open", side_effect=record):
            self.assertEqual(self.post(self.a).status_code, 200)
        self.assertEqual(seen, {"loop": False})


class LimitsTest(RouteBase):
    def limited(self, r, kind):
        self.assertEqual(r.status_code, 429, r.text)
        body = r.json()
        self.assertEqual((body["code"], body["limit"], body["detail"]), ("limited", kind, web.LC_LIMITED[kind]))
        self.assertEqual(r.headers["retry-after"], str(body["retry_after"]))
        self.assertGreaterEqual(body["retry_after"], 1)
        return body["retry_after"]

    def test_the_numbers(self):
        self.assertEqual((web.LC_COOLDOWN, web.LC_MAX_PER_DAY, web.LC_DAY), (60, 20, 86400))
        self.assertEqual((web.LC_MAX_GLOBAL, web.LC_GLOBAL_WINDOW), (30, 60))
        # A class behind one address gets through; one address still cannot take a tenth of what
        # the whole app allows itself in the same time.
        self.assertEqual(web.LC_MAX_PER_IP, 30)
        self.assertLess(web.LC_MAX_PER_IP * 10, web.LC_MAX_GLOBAL * auth.THROTTLE_WINDOW // web.LC_GLOBAL_WINDOW)

    def test_cooldown_one_import_a_minute_per_account(self):
        with opening(answer()) as opened:
            self.assertEqual(self.post(self.a).status_code, 200)
            self.clock += 20
            self.assertEqual(self.limited(self.post(self.a), "cooldown"), 40)
            self.assertEqual(opened.call_count, 1)                 # the limit came BEFORE the call
            self.assertEqual(self.count("skills"), 1)
            self.clock += 39
            self.assertEqual(self.limited(self.post(self.a), "cooldown"), 1)
            self.clock += 1
            self.assertEqual(self.post(self.a).status_code, 200)
            self.assertEqual(opened.call_count, 2)
        # A refused attempt recorded nothing: one row per limit for each of the two calls that went out.
        self.assertEqual(self.events(), 8)

    def test_a_failed_lookup_counts_all_the_same(self):
        for failure in (http_error(403), TimeoutError(), b"not json"):
            with self.subTest(failure=failure):
                self.clock += web.LC_COOLDOWN + 1
                before = self.events()
                with opening(failure), self.assertLogs("prepgap", "WARNING"):
                    self.assertGreaterEqual(self.post(self.a).status_code, 400)
                self.assertEqual(self.events(), before + 4)        # cooldown, daily, address, global
                with opening(answer()) as opened:
                    self.limited(self.post(self.a), "cooldown")
                self.assertEqual(opened.call_count, 0)
        self.assertNothingSaved()

    def test_a_mistyped_username_can_be_corrected_at_once(self):
        # "LeetCode does not know that username" gives back the cooldown slot, and only that one.
        with opening({"data": {"matchedUser": None}}), self.assertLogs("prepgap", "WARNING"):
            r = self.post(self.a, "asha_lx")
        self.assertEqual((r.status_code, r.json()["code"]), (404, "unknown_user"))
        self.assertEqual(self.events("lc-user:"), 0)
        self.assertEqual((self.events("lc-day:"), self.events("lc-ip:"), self.events("lc-global")), (1, 1, 1))
        with opening(answer()) as opened:
            self.assertEqual(self.post(self.a, "asha_lc").status_code, 200)      # the same second
            self.assertEqual(opened.call_count, 1)
            # The import that worked starts the minute as before.
            self.assertEqual(self.limited(self.post(self.a, "asha_lc"), "cooldown"), web.LC_COOLDOWN)
        self.assertEqual(self.events("lc-user:"), 1)

    def test_guessing_at_usernames_is_still_bounded(self):
        # No cooldown between unknown names, so the other three limits are what stops a run of them.
        with opening({"data": {"matchedUser": None}}) as opened, self.assertLogs("prepgap", "WARNING"):
            for i in range(web.LC_MAX_PER_DAY):
                self.assertEqual(self.post(self.a, f"guess{i}").status_code, 404)
                self.clock += 3                                                  # slower than the global cap
            self.limited(self.post(self.a, "guess-more"), "daily")
            self.assertEqual(opened.call_count, web.LC_MAX_PER_DAY)
        # Another account at the same address: the run above counted against the address as well.
        b = self.signup("ravi")
        with mock.patch.object(web, "LC_MAX_PER_IP", web.LC_MAX_PER_DAY), opening(answer()) as opened:
            self.limited(self.post(b, "guess0"), "address")
            self.assertEqual(opened.call_count, 0)
        self.assertNothingSaved()

    def test_giving_back_the_cooldown_leaves_other_accounts_alone(self):
        b = self.signup("ravi")
        with opening(answer()):
            self.assertEqual(self.post(b).status_code, 200)
        with opening({"data": {"matchedUser": None}}), self.assertLogs("prepgap", "WARNING"):
            self.assertEqual(self.post(self.a, "nobody").status_code, 404)      # the same second as b's import
        with opening(answer()) as opened:
            self.limited(self.post(b), "cooldown")                              # b's minute still runs
            self.assertEqual(opened.call_count, 0)

    def test_daily_cap_per_account(self):
        with mock.patch.object(web, "LC_MAX_PER_DAY", 3), mock.patch.object(web, "LC_MAX_PER_IP", 100), \
                opening(answer()) as opened:
            for _ in range(3):
                self.assertEqual(self.post(self.a).status_code, 200)
                self.clock += 3600
            # An hour after the third: the cooldown is long over, the day is not.
            wait = self.limited(self.post(self.a), "daily")
            self.assertEqual(wait, web.LC_DAY - 3 * 3600)
            self.assertEqual(opened.call_count, 3)
            self.clock += 1
            # A sign-in sweeps old counters; the day's imports must survive it.
            self.assertEqual(self.login(self.client(), "asha").status_code, 200)
            self.assertEqual(self.events("lc-day:"), 3)
            self.assertEqual(self.events("lc-user:"), 0)           # the short ones are swept as before
            self.limited(self.post(self.a), "daily")
            # Another account has its own day.
            b = self.signup("ravi")
            self.assertEqual(self.post(b).status_code, 200)
            # A day after the first import one slot is free again.
            self.clock += web.LC_DAY - 3 * 3600 + 1
            self.assertEqual(self.post(self.a).status_code, 200)
            self.login(self.client(), "asha")
            self.assertEqual(self.events("lc-day:" + self.uid("asha")), 3)    # the first one is swept after its day

    def test_per_address_cap_across_accounts(self):
        clients = [self.a] + [self.signup(f"user{i}") for i in range(3)]
        with mock.patch.object(web, "LC_MAX_PER_IP", 3), opening(answer()) as opened:
            for c in clients[:3]:
                self.assertEqual(self.post(c).status_code, 200)
            wait = self.limited(self.post(clients[3]), "address")          # a fresh account, same address
            self.assertEqual(wait, auth.THROTTLE_WINDOW)
            self.assertEqual(opened.call_count, 3)
            self.assertNothingSaved("user2")
            self.clock += auth.THROTTLE_WINDOW + 1
            self.assertEqual(self.post(clients[3]).status_code, 200)

    def test_the_address_is_the_one_the_other_limits_use(self):
        with opening(answer()):
            self.post(self.a)
        self.assertEqual(self.count("auth_events", "WHERE key = 'lc-ip:testclient'"), 1)

    def test_global_cap_across_all_users(self):
        clients = [self.a] + [self.signup(f"user{i}") for i in range(3)]
        with mock.patch.object(web, "LC_MAX_GLOBAL", 3), opening(answer()) as opened:
            for c in clients[:3]:
                self.assertEqual(self.post(c).status_code, 200)
            self.clock += 10
            self.assertEqual(self.limited(self.post(clients[3]), "global"), web.LC_GLOBAL_WINDOW - 10)
            self.assertEqual(opened.call_count, 3)
            self.assertEqual(self.count("auth_events", "WHERE key = 'lc-global'"), 3)
            self.clock += web.LC_GLOBAL_WINDOW
            self.assertEqual(self.post(clients[3]).status_code, 200)

    def test_the_global_cap_does_not_depend_on_the_address(self):
        # Three different addresses (production reads them from the proxy's header), one shared budget.
        with mock.patch.dict(os.environ, {"PREPGAP_ENV": "production", "DATABASE_URL": "", "PREPGAP_DB": "",
                                          "PREPGAP_BASE_URL": "https://testserver",
                                          "PREPGAP_CLIENT_IP_HEADER": "CF-Connecting-IP"}):
            app = support.new_app(self, self.database)
        base = "https://testserver"
        made = []
        for i in range(3):
            c = TestClient(app, base_url=base, headers={"CF-Connecting-IP": f"203.0.113.{i + 1}"})
            r = c.post("/api/auth/signup", json={"username": f"far{i}", "password": PW})
            self.assertEqual(r.status_code, 201, r.text)
            made.append(c)
        with mock.patch.object(web, "LC_MAX_GLOBAL", 2), mock.patch.object(web, "LC_MAX_PER_IP", 1), \
                opening(answer()) as opened:
            self.assertEqual(self.post(made[0]).status_code, 200)
            self.assertEqual(self.post(made[1]).status_code, 200)
            self.limited(self.post(made[2]), "global")
            self.assertEqual(opened.call_count, 2)
        self.assertEqual(self.count("auth_events", "WHERE substr(key, 1, 15) = 'lc-ip:203.0.113'"), 2)

    def test_parallel_presses_cannot_all_get_through(self):
        import threading
        gate = threading.Barrier(6)
        results = []

        def press():
            gate.wait()
            results.append(self.post(self.a).status_code)
        with opening(answer()) as opened:
            threads = [threading.Thread(target=press) for _ in range(6)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
        self.assertEqual(sorted(results), [200] + [429] * 5)
        self.assertEqual(opened.call_count, 1)


class SwitchedOffTest(RouteBase):
    ENV = {"PREPGAP_LEETCODE_IMPORT": "off"}

    def setUp(self):
        Base.setUp(self)              # keep the variable: RouteBase.setUp removes it
        self.a = self.signup("asha")

    def test_the_route_answers_not_available_and_asks_nobody(self):
        with opening(answer()) as opened:
            r = self.post(self.a)
            self.assertEqual((r.status_code, r.json()),
                             (404, {"detail": web.LC_ERRORS["not_available"][1], "code": "not_available"}))
            self.assertEqual(self.a.post(ROUTE, json={"username": "../bad"}).json()["code"], "not_available")
        self.assertEqual(opened.call_count, 0)
        self.assertEqual(self.events(), 0)
        self.assertNothingSaved()

    def test_the_page_is_told_through_the_report(self):
        self.assertEqual(self.a.get("/api/me/report").json()["leetcode_import"], {"enabled": False, "last": None})
        # The paste still works.
        self.assertEqual(self.a.post("/api/me/skills", json={"text": PASTE}).status_code, 200)

    def test_a_value_nobody_defined_is_off_as_well(self):
        with mock.patch.dict(os.environ, {"PREPGAP_LEETCODE_IMPORT": "disabled"}), self.assertLogs("prepgap", "WARNING"):
            unclear = TestClient(support.new_app(self, self.database), base_url=self.BASE_URL)
        unclear.post("/api/auth/login", json={"username": "asha", "password": PW})
        self.assertFalse(unclear.get("/api/me/report").json()["leetcode_import"]["enabled"])
        with opening(answer()) as opened:
            self.assertEqual(self.post(unclear).json()["code"], "not_available")
        self.assertEqual(opened.call_count, 0)

    def test_the_switch_is_read_at_start_up(self):
        with mock.patch.dict(os.environ, {"PREPGAP_LEETCODE_IMPORT": "on"}):
            on = TestClient(support.new_app(self, self.database), base_url=self.BASE_URL)
        on.post("/api/auth/login", json={"username": "asha", "password": PW})
        self.assertTrue(on.get("/api/me/report").json()["leetcode_import"]["enabled"])


if __name__ == "__main__":
    unittest.main()
