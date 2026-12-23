"""What prepgap/leetcode.py sends and accepts beyond the skill counts: the
recent accepted submissions that ride with an import, the daily problem, the
problems of a topic and the topic tags.

NOTHING here contacts LeetCode or any other host: `leetcode._open` is
replaced by a fake (tests/lc_fake.py). Every title, slug and number in the
fixtures is made up.
"""
import json
import pathlib
import re
import time
import unittest
import urllib.error

import lc_fake
from lc_fake import FakeLeetCode
from prepgap import leetcode
from test_leetcode import EXPECTED, EXPECTED_SPLIT, MARK, FakeResponse, http_error

ROOT = pathlib.Path(__file__).parent.parent
NOW = 1_800_000_000          # the moment the answers are "read" in these tests
OLD = NOW - 3600


class QueryTextTest(unittest.TestCase):
    """The four texts are constants, are exactly what is sent, and ask for metadata only."""

    # What no query may ask for: statements, LeetCode's own hints, solutions, code, company tags,
    # votes, discussion. Compared without regard to case, as parts of words too.
    FORBIDDEN = ("content", "hint", "solution", "snippet", "company", "like", "editorial", "article", "testcase",
                 "discuss", "comment", "stats\"", "acrate", "sampletest", "translated")

    def test_no_query_names_anything_but_metadata(self):
        self.assertEqual(len(leetcode.QUERIES), 4)
        for query in leetcode.QUERIES:
            for word in self.FORBIDDEN:
                with self.subTest(query=query[:30], word=word):
                    self.assertNotIn(word, query.lower())
        # The task's own list, spelled as LeetCode spells the fields.
        for query in leetcode.QUERIES:
            for field in ("content", "hints", "solution", "codeSnippets", "companyTag"):
                self.assertNotIn(field, query)
        # Every field the three list queries ask for, in full.
        fields = lambda q: set(re.findall(r"[A-Za-z]+", q))
        self.assertEqual(fields(leetcode.QUERY_DAILY) - {"query", "daily"},
                         {"activeDailyCodingChallengeQuestion", "date", "link", "question", "questionFrontendId", "title",
                          "titleSlug", "difficulty", "isPaidOnly", "topicTags", "name", "slug"})
        self.assertEqual(fields(leetcode.QUERY_TAGS) - {"query"}, {"questionTopicTags", "edges", "node", "name", "slug"})
        self.assertEqual(fields(leetcode.QUERY_PROBLEMS) - {"query", "getProblems", "String", "Int", "QuestionListFilterInput"},
                         {"categorySlug", "limit", "skip", "filters", "problemsetQuestionList", "questionList", "total",
                          "totalNum", "questions", "data", "difficulty", "questionFrontendId", "isPaidOnly", "title",
                          "titleSlug", "topicTags", "name", "slug"})
        # About the user of an import: counts and the submissions' titles, nothing about anyone else.
        self.assertEqual(leetcode.QUERY_IMPORT.count("$username"), 3)
        self.assertEqual(fields(leetcode.QUERY_IMPORT) & {"profile", "realName", "email", "ranking", "contributions"}, set())

    def test_each_fetch_sends_exactly_its_constant_once(self):
        cases = (("daily", leetcode.fetch_daily, (), leetcode.QUERY_DAILY, {}),
                 ("problems", leetcode.fetch_problems, ("made-up-topic",), leetcode.QUERY_PROBLEMS,
                  {"categorySlug": "", "skip": 0, "limit": 50, "filters": {"tags": ["made-up-topic"]}}),
                 ("tags", leetcode.fetch_tags, (), leetcode.QUERY_TAGS, {}))
        answers = {"daily": lc_fake.daily(), "problems": lc_fake.problems([]), "tags": lc_fake.tags()}
        for kind, fetch, args, text, variables in cases:
            with self.subTest(kind=kind), FakeLeetCode(**answers) as lc:
                fetch(*args)
                self.assertEqual(lc.calls, [(kind, variables)])                 # one request, no second page, no retry
                request = lc.requests[0]
                self.assertEqual(json.loads(request.data), {"query": text, "variables": variables})
                self.assertEqual(request.full_url, "https://leetcode.com/graphql")
                self.assertEqual(request.get_method(), "POST")
                self.assertEqual({k.lower(): v for k, v in request.header_items()},
                                 {"content-type": "application/json", "referer": "https://leetcode.com/",
                                  "user-agent": leetcode.USER_AGENT, "accept": "application/json"})

    def test_the_import_is_still_one_request_and_asks_for_twenty_submissions(self):
        with FakeLeetCode(**{"import": lc_fake.imported()}) as lc:
            leetcode.fetch_skills("someone")
        self.assertEqual(lc.calls, [("import", {"username": "someone", "limit": 20})])

    def test_only_the_fixed_texts_can_be_sent(self):
        source = (ROOT / "prepgap" / "leetcode.py").read_text(encoding="utf-8")
        # Every place a request is built names one of the constants ...
        built = re.findall(r"(?<!def )(?<!\w)_request\(([^,)]*)", source)
        self.assertEqual(sorted(built), ["QUERY_DAILY", "QUERY_IMPORT", "QUERY_PROBLEMS", "QUERY_TAGS"])
        # ... each constant is plain text with nothing put into it ...
        for name in ("QUERY_IMPORT", "QUERY_DAILY", "QUERY_PROBLEMS", "QUERY_TAGS"):
            definition = re.search(r"(?ms)^" + name + r" = (.*?)\n(?=[A-Z_#])", source).group(1)
            self.assertNotRegex(definition, r"""\bf["']|%\s|\.format|\+ *[a-z_]""", name)
            self.assertNotRegex(source, name + r"\s*(\+|%|\.format|\.replace)")
        # ... and the function that builds a request refuses any other text.
        for text in ("query { me }", leetcode.QUERY_TAGS + " ", leetcode.QUERY_DAILY.replace("link", "content"), ""):
            with self.assertRaises(ValueError):
                leetcode._request(text, {})

    def test_a_topic_travels_only_as_a_variable_and_only_in_the_form_of_a_slug(self):
        with FakeLeetCode(problems=lc_fake.problems([])) as lc:
            leetcode.fetch_problems("heap-priority-queue")
            request = lc.requests[0]
            self.assertNotIn("heap-priority-queue", request.full_url)
            self.assertEqual(json.loads(request.data)["query"], leetcode.QUERY_PROBLEMS)
            self.assertNotIn("heap-priority-queue", json.loads(request.data)["query"])
            bad = ("", "Array", "a b", "../x", "a/b", "a\"b", "a}b", "a{b", "$filters", "a\nb", "a" * 61, "\u00e1rray",
                   "array ", " array", "a.b", "a_b", "a%20b", None, 5, True, ["array"], {"slug": "array"}, b"array")
            for slug in bad:
                with self.subTest(slug=repr(slug)):
                    with self.assertRaises(leetcode.BadTopic) as caught:
                        leetcode.fetch_problems(slug)
                    self.assertEqual(caught.exception.code, "unknown_topic")
            self.assertEqual(lc.count(), 1)                    # none of the bad ones reached the network
        for good in ("a", "0", "array", "heap-priority-queue", "a" * 60):
            self.assertTrue(leetcode.valid_tag_slug(good))

    def test_the_slug_rule(self):
        for good in ("two-sum", "a", "3sum", "x" * 120, "a-1-b"):
            self.assertTrue(leetcode.valid_slug(good), good)
        for bad in ("", "Two-Sum", "two sum", "two_sum", "two/sum", "../two-sum", "two-sum/", "two-sum\n", "x" * 121,
                    "two%2dsum", "two.sum", "tw\u00f6-sum", "javascript:alert(1)", "<b>", None, 7, True, ["two-sum"]):
            self.assertFalse(leetcode.valid_slug(bad), repr(bad))


def import_with(recent) -> bytes:
    a = lc_fake.imported()
    a["data"]["recentAcSubmissionList"] = recent
    return json.dumps(a).encode()


class RecentSubmissionsTest(unittest.TestCase):
    """The recent accepted submissions in the import's answer."""

    def parse(self, recent):
        return leetcode.parse_answer(import_with(recent), "application/json", now=NOW)

    def test_a_good_list(self):
        rows = [{"title": "Made Up One", "titleSlug": "made-up-one", "timestamp": str(OLD)},
                {"title": "  Made   Up\tTwo ", "titleSlug": "made-up-two", "timestamp": OLD - 5},
                {"title": "Made Up One", "titleSlug": "made-up-one", "timestamp": str(OLD - 9), "lang": "python3", "id": "1"}]
        got = self.parse(rows)
        self.assertEqual(got["recent"], [{"slug": "made-up-one", "title": "Made Up One", "timestamp": OLD},
                                         {"slug": "made-up-two", "title": "Made Up Two", "timestamp": OLD - 5},
                                         {"slug": "made-up-one", "title": "Made Up One", "timestamp": OLD - 9}])
        self.assertEqual((got["skills"], got["difficulty"]), (EXPECTED, EXPECTED_SPLIT))

    def test_null_missing_and_empty_are_all_nothing_listed(self):
        # LeetCode sends an empty list for a profile that hides its recent submissions.
        self.assertEqual(self.parse([])["recent"], [])
        self.assertEqual(self.parse(None)["recent"], [])
        a = lc_fake.imported()
        del a["data"]["recentAcSubmissionList"]
        self.assertEqual(leetcode.parse_answer(json.dumps(a).encode())["recent"], [])
        # An error object next to good data (a field LeetCode would not answer) does not fail the counts.
        a["errors"] = [{"message": "something about recentAcSubmissionList " + MARK}]
        got = leetcode.parse_answer(json.dumps(a).encode())
        self.assertEqual((got["skills"], got["recent"]), (EXPECTED, []))

    def test_a_bad_list_is_dropped_and_the_counts_are_kept(self):
        row = lambda **change: [{**{"title": "Made Up", "titleSlug": "made-up", "timestamp": str(OLD)}, **change}]
        cases = {
            "not a list": {"made-up": 1}, "a string": "made-up", "a number": 3, "true": True,
            "too long": [{"title": "T", "titleSlug": f"p-{i}", "timestamp": OLD} for i in range(leetcode.RECENT_LIMIT + 1)],
            "row not an object": ["made-up"], "row null": [None],
            "slug upper case": row(titleSlug="Made-Up"), "slug with a slash": row(titleSlug="made/up"),
            "slug with dots": row(titleSlug="../made-up"), "slug too long": row(titleSlug="a" * 121),
            "slug empty": row(titleSlug=""), "slug null": row(titleSlug=None), "slug a number": row(titleSlug=7),
            "slug with a newline": row(titleSlug="made-up\n"), "slug a script": row(titleSlug="javascript:alert(1)"),
            "title too long": row(title="T" * (leetcode.MAX_TITLE + 1)), "title empty": row(title=""),
            "title only spaces": row(title="   "), "title null": row(title=None), "title a list": row(title=["x"]),
            "title with a control character": row(title="Made\x00Up"), "title with an escape": row(title="Made\x1b[2JUp"),
            "time negative": row(timestamp=-1), "time zero": row(timestamp=0), "time too early": row(timestamp=leetcode.RECENT_EARLIEST - 1),
            "time in the future": row(timestamp=NOW + leetcode.RECENT_AHEAD + 1), "time a float": row(timestamp=float(OLD)),
            "time true": row(timestamp=True), "time null": row(timestamp=None), "time words": row(timestamp="yesterday"),
            "time signed text": row(timestamp="-5"), "time huge": row(timestamp="9" * 13), "time 400 digits": row(timestamp=10 ** 400),
            "time with spaces": row(timestamp=" " + str(OLD)), "time other digits": row(timestamp="\u0661\u0662\u0663\u0664\u0665\u0666\u0667\u0668\u0669\u0660"),
            "time missing": [{"title": "Made Up", "titleSlug": "made-up"}],
        }
        for label, recent in cases.items():
            with self.subTest(case=label):
                got = self.parse(recent)
                self.assertIsNone(got["recent"])                       # dropped, and said so by None
                self.assertEqual((got["skills"], got["difficulty"]), (EXPECTED, EXPECTED_SPLIT))

    def test_one_bad_row_drops_the_whole_list_not_only_that_row(self):
        rows = lc_fake.recent(("made-up-one", OLD), ("made-up-two", OLD)) + [{"title": "x", "titleSlug": "BAD", "timestamp": OLD}]
        self.assertIsNone(self.parse(rows)["recent"])

    def test_the_bounds_themselves_are_accepted(self):
        full = [{"title": "T" * leetcode.MAX_TITLE, "titleSlug": "a" * 120, "timestamp": NOW + leetcode.RECENT_AHEAD}] + \
               [{"title": "T", "titleSlug": f"p-{i}", "timestamp": leetcode.RECENT_EARLIEST} for i in range(leetcode.RECENT_LIMIT - 1)]
        got = self.parse(full)["recent"]
        self.assertEqual(len(got), leetcode.RECENT_LIMIT)
        self.assertEqual((got[0]["slug"], len(got[0]["title"]), got[0]["timestamp"]), ("a" * 120, 200, NOW + leetcode.RECENT_AHEAD))

    def test_a_title_is_kept_as_text_whatever_it_says(self):
        # Markup in a title is not an error and is not altered: it is data, and the page shows it as text.
        title = "<img src=x onerror=alert(1)> & \"quotes\""
        self.assertEqual(self.parse([{"title": title, "titleSlug": "made-up", "timestamp": OLD}])["recent"][0]["title"], title)

    def test_the_time_is_checked_against_the_clock_when_none_is_given(self):
        soon = int(time.time()) + 60
        with FakeLeetCode(**{"import": lc_fake.imported(lc_fake.recent(("made-up", soon)))}):
            self.assertEqual(leetcode.fetch_skills("someone")["recent"][0]["timestamp"], soon)
        with FakeLeetCode(**{"import": lc_fake.imported(lc_fake.recent(("made-up", soon + 2 * leetcode.RECENT_AHEAD)))}):
            self.assertIsNone(leetcode.fetch_skills("someone")["recent"])

    def test_a_bad_list_never_hides_a_real_failure(self):
        # Unknown user, a refusal and bad counts are still what they were.
        with self.assertRaises(leetcode.UnknownUser):
            leetcode.parse_answer(json.dumps({"data": {"matchedUser": None, "recentAcSubmissionList": "x"}}).encode())
        a = lc_fake.imported(lc_fake.recent(("made-up", OLD)))
        a["data"]["matchedUser"]["tagProblemCounts"]["advanced"][0]["problemsSolved"] = -1
        with self.assertRaises(leetcode.Unexpected):
            leetcode.parse_answer(json.dumps(a).encode(), now=NOW)


class Hostile:
    """Shared by the three list answers: a failed exchange is one of the fixed reasons, with no part of the response."""

    def fetch(self):
        raise NotImplementedError

    KIND = ""

    def assertRaisesClean(self, kind, result):
        with FakeLeetCode(**{self.KIND: result}) as lc, self.assertRaises(kind) as caught:
            self.fetch()
        self.assertIs(type(caught.exception), kind)
        self.assertNotIn(MARK, str(caught.exception))
        self.assertLess(len(str(caught.exception)), 80)
        self.assertEqual(lc.count(), 1)                       # a failure is not followed by another try
        return caught.exception

    def test_refused_unavailable_and_malformed_are_told_apart(self):
        page = ("<!DOCTYPE html><html><title>Just a moment...</title>" + MARK + "</html>").encode()
        for result in (http_error(403), http_error(429), http_error(401), FakeResponse(page, "text/html"),
                       FakeResponse(page, "application/json")):
            with self.subTest(result=result):
                self.assertEqual(self.assertRaisesClean(leetcode.Refused, result).code, "refused")
        for result in (TimeoutError("timed out " + MARK), urllib.error.URLError(MARK), ConnectionResetError(104, "reset"),
                       http_error(500), http_error(503), http_error(302)):
            with self.subTest(result=result):
                self.assertEqual(self.assertRaisesClean(leetcode.Unavailable, result).code, "unavailable")
        for result in (b"", b"{" + MARK.encode(), b"[]", b"null", b"{}", b'{"data": null}', b'{"data": []}', b'{"data": {}}',
                       b'{"errors": [{"message": "Syntax Error"}]}', b"x" * (leetcode.MAX_BODY + 5), http_error(400), http_error(404)):
            with self.subTest(result=str(result)[:40]):
                self.assertEqual(self.assertRaisesClean(leetcode.Unexpected, FakeResponse(result) if isinstance(result, bytes) else result).code,
                                 "unexpected")


def bad_questions() -> dict:
    """Hostile values for one problem, by label -> the changed question."""
    q = lambda **change: lc_fake.question("made-up", **change)
    drop = lambda key: {k: v for k, v in lc_fake.question("made-up").items() if k != key}
    return {
        "not an object": "made-up", "null": None, "a list": [lc_fake.question("made-up")],
        "slug upper case": lc_fake.question("Made-Up"), "slug with a slash": lc_fake.question("made/up"),
        "slug with a query": lc_fake.question("made-up?x=1"), "slug dots": lc_fake.question("../../u/someone"),
        "slug too long": lc_fake.question("a" * 121), "slug empty": lc_fake.question(""), "slug null": q(titleSlug=None),
        "slug a scheme": lc_fake.question("javascript:alert(1)"), "slug missing": drop("titleSlug"),
        "title too long": q(title="T" * (leetcode.MAX_TITLE + 1)), "title empty": q(title=""),
        "title null": {**lc_fake.question("made-up"), "title": None},
        "title a number": q(title=5), "title with a control character": q(title="Made\x07Up"), "title missing": drop("title"),
        "difficulty lower case": q(difficulty="easy"), "difficulty unknown": q(difficulty="Impossible"),
        "difficulty null": q(difficulty=None), "difficulty a number": q(difficulty=1), "difficulty a list": q(difficulty=["Easy"]),
        "paid as text": q(paid="false"), "paid as a number": q(paid=0), "paid null": q(paid=None), "paid missing": drop("isPaidOnly"),
        "number not digits": q(number="12a"), "number a number": q(number=12), "number too long": q(number="1234567"),
        "number empty": q(number=""), "number null": q(number=None),
        "tags not a list": q(topicTags={"name": "Array"}), "tags too many": q(tags=[("Array", f"t-{i}") for i in range(leetcode.MAX_PROBLEM_TAGS + 1)]),
        "tag not an object": q(topicTags=["Array"]), "tag name too long": q(tags=[("A" * (leetcode.MAX_NAME + 1), "array")]),
        "tag name empty": q(tags=[("", "array")]), "tag name null": q(topicTags=[{"name": None, "slug": "array"}]),
        "tag slug upper case": q(tags=[("Array", "Array")]), "tag slug with a slash": q(tags=[("Array", "a/b")]),
        "tag slug too long": q(tags=[("Array", "a" * 61)]), "tag slug missing": q(topicTags=[{"name": "Array"}]),
    }


class DailyAnswerTest(Hostile, unittest.TestCase):
    KIND = "daily"

    def fetch(self):
        return leetcode.fetch_daily()

    def test_a_good_answer(self):
        tags = (("Hash Table", "hash-table"), ("Made Up Topic", "made-up-topic"))
        with FakeLeetCode(daily=lc_fake.daily("2026-12-23", "made-up-daily", title="Made Up Daily", difficulty="Hard",
                                              number="2262", tags=tags)):
            got = leetcode.fetch_daily()
        self.assertEqual(got, {"date": "2026-12-23", "problem": {
            "slug": "made-up-daily", "title": "Made Up Daily", "difficulty": "Hard", "paid_only": False, "number": "2262",
            "tags": [{"name": "Hash Table", "slug": "hash-table"}, {"name": "Made Up Topic", "slug": "made-up-topic"}]}})

    def test_only_the_checked_fields_come_through(self):
        # Whatever else an answer carries (a statement, hints, a link to somewhere) is never kept.
        a = lc_fake.daily(content="<p>statement " + MARK + "</p>", hints=[MARK], solution={"content": MARK},
                          codeSnippets=[{"code": MARK}], companyTagStats=MARK, likes=5)
        a["data"]["activeDailyCodingChallengeQuestion"]["link"] = "https://evil.example/" + MARK
        a["data"]["activeDailyCodingChallengeQuestion"]["userStatus"] = MARK
        with FakeLeetCode(daily=a):
            got = leetcode.fetch_daily()
        self.assertNotIn(MARK, json.dumps(got))
        self.assertNotIn("evil", json.dumps(got))
        self.assertEqual(set(got), {"date", "problem"})
        self.assertEqual(set(got["problem"]), {"slug", "title", "difficulty", "paid_only", "number", "tags"})
        # A paid-only daily problem is reported with its flag, and no tags is an empty list.
        with FakeLeetCode(daily=lc_fake.daily(paid=True, topicTags=None)):
            got = leetcode.fetch_daily()
        self.assertEqual((got["problem"]["paid_only"], got["problem"]["tags"]), (True, []))

    def test_hostile_values_are_refused_whole(self):
        cases = {label: lc_fake.daily() for label in bad_questions()}
        for label, q in bad_questions().items():
            cases[label]["data"]["activeDailyCodingChallengeQuestion"]["question"] = q
        for label, date in (("date null", None), ("date a number", 20261223), ("date words", "today"), ("date with a time", "2026-12-23T00:00:00"),
                            ("date not a day", "2026-02-30"), ("date month 13", "2026-13-01"), ("date other digits", "\u0662\u0660\u0662\u0666-12-23"),
                            ("date with a newline", "2026-12-23\n"), ("date slashes", "2026/12/23")):
            cases[label] = lc_fake.daily(date)
        cases["no daily"] = {"data": {"activeDailyCodingChallengeQuestion": None}}
        cases["daily a list"] = {"data": {"activeDailyCodingChallengeQuestion": []}}
        for label, body in cases.items():
            with self.subTest(case=label):
                self.assertRaisesClean(leetcode.Unexpected, body)


class ProblemsAnswerTest(Hostile, unittest.TestCase):
    KIND = "problems"

    def fetch(self):
        return leetcode.fetch_problems("made-up-topic")

    def test_a_good_answer(self):
        rows = [lc_fake.question("made-up-one", number="14", tags=(("Array", "array"), ("Trie", "trie"))),
                lc_fake.question("made-up-two", "Made   Up Two", "Medium", paid=True, number="15", tags=())]
        with FakeLeetCode(problems=lc_fake.problems(rows, total=61)):
            got = leetcode.fetch_problems("made-up-topic")
        self.assertEqual(got, {"total": 61, "problems": [
            {"slug": "made-up-one", "title": "Made Up One", "difficulty": "Easy", "paid_only": False, "number": "14",
             "tags": [{"name": "Array", "slug": "array"}, {"name": "Trie", "slug": "trie"}]},
            {"slug": "made-up-two", "title": "Made Up Two", "difficulty": "Medium", "paid_only": True, "number": "15", "tags": []}]})
        with FakeLeetCode(problems=lc_fake.problems([], total=0)):
            self.assertEqual(leetcode.fetch_problems("made-up-topic"), {"total": 0, "problems": []})

    def test_only_the_checked_fields_come_through(self):
        rows = [lc_fake.question("made-up-one", content=MARK, hints=[MARK], codeSnippets=MARK, companyTags=[{"name": MARK}],
                                 acRate=51.5, status="ac", solution={"id": MARK})]
        with FakeLeetCode(problems=lc_fake.problems(rows)):
            got = leetcode.fetch_problems("made-up-topic")
        self.assertNotIn(MARK, json.dumps(got))
        self.assertEqual(set(got["problems"][0]), {"slug", "title", "difficulty", "paid_only", "number", "tags"})

    def test_hostile_values_are_refused_whole(self):
        cases = {label: lc_fake.problems([lc_fake.question("made-up-ok"), q]) for label, q in bad_questions().items()}
        cases.update({
            "more than was asked for": lc_fake.problems([lc_fake.question(f"p-{i}") for i in range(leetcode.PROBLEMS_LIMIT + 1)]),
            "questions null": {"data": {"problemsetQuestionList": {"total": 1, "questions": None}}},
            "questions an object": {"data": {"problemsetQuestionList": {"total": 1, "questions": {}}}},
            "total negative": lc_fake.problems([], total=-1), "total huge": lc_fake.problems([], total=leetcode.MAX_TOTAL + 1),
            "total text": lc_fake.problems([], total="61"), "total true": lc_fake.problems([], total=True),
            "total a float": lc_fake.problems([], total=61.0),
            "total missing": {"data": {"problemsetQuestionList": {"questions": []}}},
            "list null": {"data": {"problemsetQuestionList": None}}, "list a list": {"data": {"problemsetQuestionList": []}},
        })
        for label, body in cases.items():
            with self.subTest(case=label):
                self.assertRaisesClean(leetcode.Unexpected, body)
        # The bound itself: exactly as many as were asked for.
        full = lc_fake.problems([lc_fake.question(f"p-{i}") for i in range(leetcode.PROBLEMS_LIMIT)], total=leetcode.MAX_TOTAL)
        with FakeLeetCode(problems=full):
            self.assertEqual(len(leetcode.fetch_problems("made-up-topic")["problems"]), leetcode.PROBLEMS_LIMIT)


class TagsAnswerTest(Hostile, unittest.TestCase):
    KIND = "tags"

    def fetch(self):
        return leetcode.fetch_tags()

    def test_a_good_answer(self):
        with FakeLeetCode(tags=lc_fake.tags([("Array", "array"), ("Made  Up Topic", "made-up-topic"), ("Array again", "array")])):
            got = leetcode.fetch_tags()
        # Each slug once (the first wins), names with their spaces collapsed.
        self.assertEqual(got, [{"name": "Array", "slug": "array"}, {"name": "Made Up Topic", "slug": "made-up-topic"}])

    def test_hostile_values_are_refused_whole(self):
        edge = lambda node: {"data": {"questionTopicTags": {"edges": [{"node": {"name": "Array", "slug": "array"}}, node]}}}
        cases = {
            "no tags at all": lc_fake.tags([]),          # an empty list would make every topic unknown
            "too many": lc_fake.tags([(f"Tag {i}", f"tag-{i}") for i in range(leetcode.MAX_TAGS + 1)]),
            "edges null": {"data": {"questionTopicTags": {"edges": None}}}, "edges an object": {"data": {"questionTopicTags": {"edges": {}}}},
            "tags null": {"data": {"questionTopicTags": None}},
            "edge a string": edge("array"), "edge null": edge(None), "node null": edge({"node": None}), "node a list": edge({"node": []}),
            "slug upper case": edge({"node": {"name": "Trie", "slug": "Trie"}}), "slug with a slash": edge({"node": {"name": "Trie", "slug": "tr/ie"}}),
            "slug too long": edge({"node": {"name": "Trie", "slug": "t" * 61}}), "slug null": edge({"node": {"name": "Trie", "slug": None}}),
            "slug missing": edge({"node": {"name": "Trie"}}), "slug with a quote": edge({"node": {"name": "Trie", "slug": "tr\"ie"}}),
            "name too long": edge({"node": {"name": "T" * (leetcode.MAX_NAME + 1), "slug": "trie"}}),
            "name empty": edge({"node": {"name": "", "slug": "trie"}}), "name null": edge({"node": {"name": None, "slug": "trie"}}),
            "name a number": edge({"node": {"name": 7, "slug": "trie"}}), "name with a control character": edge({"node": {"name": "Tr\x00ie", "slug": "trie"}}),
        }
        for label, body in cases.items():
            with self.subTest(case=label):
                self.assertRaisesClean(leetcode.Unexpected, body)
        full = lc_fake.tags([(f"Tag {i}", f"tag-{i}") for i in range(leetcode.MAX_TAGS)])
        with FakeLeetCode(tags=full):
            self.assertEqual(len(leetcode.fetch_tags()), leetcode.MAX_TAGS)


if __name__ == "__main__":
    unittest.main()
