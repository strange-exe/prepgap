"""Everything prepgap asks of LeetCode: four fixed questions about public data.

All four are an HTTPS POST to URL below with one of the QUERY_* texts, and
nothing else is ever sent:

  QUERY_IMPORT    a user's public solved counts by topic and difficulty, and
                  the titles of their most recent accepted submissions (at
                  most RECENT_LIMIT, often none: a profile can hide them).
                  One variable from outside: the username the signed-in
                  person typed. Sent when that person presses a button
                  (web.py, /api/me/leetcode/import), never on a schedule and
                  never twice for one press.
  QUERY_DAILY     which problem is today's daily problem.
  QUERY_PROBLEMS  the first PROBLEMS_LIMIT problems that carry one topic tag.
                  One variable from outside: a tag slug, and the caller only
                  passes slugs from the known tag list.
  QUERY_TAGS      the names and slugs of the topic tags.

The last three answers are the same for everybody, so the server keeps one
shared copy of each (lccache.py) and asks again only when that copy is old:
about once a day, or once a week for the tags. This module does no caching
and no scheduling; it sends one request each time one of its fetch_*
functions is called.

What is asked for is metadata only: titles, slugs, difficulty, the paid-only
flag, tag names, a date. No query here names a problem statement, a hint, a
solution, a code snippet, a company tag or anything about another user, and
a test holds the four texts to that.

What is never done here:
  - no cookie, session token, CSRF token or password is asked for, sent or kept;
  - no HTML page is requested;
  - no redirect is followed, no retry is made, and a refusal (403, 429, a
    bot-check page) is reported as a refusal: nothing tries to get round it;
  - the User-Agent says what this program is. It does not imitate a browser.

Nothing from the input reaches the URL or a query text: a username is checked
against USERNAME and a tag slug against TAG_SLUG first, and each then travels
only as a JSON variable in the body.

Every answer is public data chosen by LeetCode and is treated as untrusted
text: size-capped, parsed as JSON, and every field is type- and range-checked
before a single value is used. Error messages are fixed sentences; they never
quote the response.

The whole exchange has a time limit (BUDGET), not only each step of it: an
answer that arrives a byte at a time would otherwise hold a worker thread of
the server for hours. When the limit passes the connection is shut and the
call is reported as "unavailable". Shutting a connection is all that the
`socket` module is used for here; nothing in this file opens one by hand.

Tests replace `_open`, the one function that opens a connection, so the test
suite never contacts LeetCode. A test also checks that this module is the
only one in the project that names the address.
"""
import datetime
import http.client
import json
import re
import socket
import threading
import time
import urllib.error
import urllib.request

from .importer import MAX_COUNT, as_pasted

URL = "https://leetcode.com/graphql"
REFERER = "https://leetcode.com/"
# The four texts, each sent exactly as written. tests/test_leetcode.py pins
# every one of them and checks what none of them may contain.
QUERY_IMPORT = ("query skillStats($username: String!, $limit: Int!) { matchedUser(username: $username) { "
                "tagProblemCounts { advanced { tagName problemsSolved } intermediate { tagName problemsSolved } "
                "fundamental { tagName problemsSolved } } "
                "submitStatsGlobal { acSubmissionNum { difficulty count } } } "
                "recentAcSubmissionList(username: $username, limit: $limit) { title titleSlug timestamp } }")
QUERY_DAILY = ("query daily { activeDailyCodingChallengeQuestion { date link question { questionFrontendId title "
               "titleSlug difficulty isPaidOnly topicTags { name slug } } } }")
QUERY_PROBLEMS = ("query getProblems($categorySlug: String, $limit: Int, $skip: Int, $filters: QuestionListFilterInput) { "
                  "problemsetQuestionList: questionList(categorySlug: $categorySlug, limit: $limit, skip: $skip, "
                  "filters: $filters) { total: totalNum questions: data { difficulty questionFrontendId isPaidOnly "
                  "title titleSlug topicTags { name slug } } } }")
QUERY_TAGS = "query questionTopicTags { questionTopicTags { edges { node { name slug } } } }"
QUERIES = (QUERY_IMPORT, QUERY_DAILY, QUERY_PROBLEMS, QUERY_TAGS)
# Honest on purpose: LeetCode can see who is asking and block it by name.
USER_AGENT = "prepgap/1 (+https://prepgap.abhinesh.codes)"
TIMEOUT = 8.0                # seconds for ONE step: the connect, then each single read. Not a total.
BUDGET = 12.0                # seconds for the WHOLE exchange, however the answer trickles in (see _Exchange)
CHUNK = 16 * 1024            # the body is read in pieces so the clock is looked at between them
MAX_BODY = 256 * 1024        # the expected answer is a few kB; never read megabytes into memory
MAX_TAGS = 200               # LeetCode has well under 100 topic tags. PROVISIONAL bound.
MAX_NAME = 60                # the longest tag name believed, like a topic in web.TargetIn
GROUPS = ("advanced", "intermediate", "fundamental")   # the panel's order, top to bottom
LEVELS = ("Easy", "Medium", "Hard")
RECENT_LIMIT = 20            # recent accepted submissions asked for with an import; LeetCode keeps about that many
PROBLEMS_LIMIT = 50          # problems asked for per topic, in ONE request: no paging
MAX_TITLE = 200              # the longest problem title believed. PROVISIONAL bound.
MAX_PROBLEM_TAGS = 30        # tags on one problem. PROVISIONAL bound.
MAX_TOTAL = 100_000          # "how many problems carry this tag", as LeetCode counts them
# A submission time is believed between these: seconds since 1970, from
# 2010-01-01 (a sanity bound, not a fact about LeetCode) to one day past the
# moment the answer is read (clocks differ a little).
RECENT_EARLIEST = 1_262_304_000
RECENT_AHEAD = 24 * 3600

# A problem slug, and the form every problem link is built on (catalog.problem_url).
SLUG_PATTERN = r"^[a-z0-9-]{1,120}$"
_SLUG = re.compile(SLUG_PATTERN[1:-1])
# A topic tag slug: the same alphabet, shorter.
TAG_SLUG_PATTERN = r"^[a-z0-9-]{1,60}$"
_TAG_SLUG = re.compile(TAG_SLUG_PATTERN[1:-1])
_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
_NUMBER = re.compile(r"[0-9]{1,6}")

# The same rule as LC_NAME in static/app.js (a test compares the two texts):
# letters, digits, underscore, hyphen; 1 to 40 characters. ASCII only.
USERNAME_PATTERN = r"^[A-Za-z0-9_-]{1,40}$"
_USERNAME = re.compile(USERNAME_PATTERN[1:-1])   # used with fullmatch: "$" alone would accept a trailing newline


class LeetCodeError(Exception):
    """Base class. `code` is the machine-readable reason the page branches on."""
    code = "unexpected"


class BadUsername(LeetCodeError):
    """The text is not a username this app will send. No request was made."""
    code = "bad_username"


class BadTopic(LeetCodeError):
    """The text is not in the form of a topic tag slug. No request was made."""
    code = "unknown_topic"


class UnknownUser(LeetCodeError):
    """LeetCode answered, and it has no such user."""
    code = "unknown_user"


class Refused(LeetCodeError):
    """LeetCode declined to answer this program: 403, 429 or a bot-check page."""
    code = "refused"


class Unavailable(LeetCodeError):
    """No usable answer arrived: timeout, network failure, 5xx, a redirect."""
    code = "unavailable"


class Unexpected(LeetCodeError):
    """An answer arrived but is not the shape this code was written for."""
    code = "unexpected"


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    # A redirect would send the request to an address this module did not
    # choose (another host, a login page). It is not followed: urllib then
    # raises the 3xx as an HTTPError, which _ask reports as "unavailable".
    def redirect_request(self, *args, **kwargs):
        return None


_now = time.monotonic        # tests replace it to move the clock
_wall = time.time            # the time of day, for the range check on submission times
_running = threading.local()  # .exchange: the _Exchange of the call this thread is making, if any


class _Exchange:
    """The time limit of one call: BUDGET seconds from start to finish.

    WHY this exists: TIMEOUT is a socket timeout, so it bounds the connect
    and each single read, never the sum. A peer that sends one byte every few
    seconds passes every such check for as long as it likes, and each import
    holds a worker thread of the server meanwhile. Here a timer shuts the
    connection when the budget is spent, which ends a read that is waiting
    (headers or body) at once; _ask then reports "unavailable".
    """

    def __init__(self, seconds: float):
        self.deadline = _now() + seconds
        self._spent = threading.Event()
        self._socks: list = []
        self._timer = threading.Timer(seconds, self._shut)
        self._timer.daemon = True

    def __enter__(self):
        _running.exchange = self
        self._timer.start()
        return self

    def __exit__(self, *exc):
        self._timer.cancel()
        _running.exchange = None
        return False

    def spent(self) -> bool:
        return self._spent.is_set() or _now() >= self.deadline

    def watch(self, sock) -> None:
        """Called once the connection exists. The order (add, then look)
        pairs with _shut (mark, then go through the list): whichever side
        runs second sees the other, so a late connection is shut as well."""
        self._socks.append(sock)
        if self._spent.is_set():
            _shut(sock)

    def _shut(self) -> None:
        self._spent.set()
        for sock in list(self._socks):
            _shut(sock)


def _shut(sock) -> None:
    # The plain shutdown of the base class, also for a TLS connection: it
    # ends the connection underneath and leaves the TLS object to the thread
    # that is reading, which then sees the end of the stream or an error.
    try:
        socket.socket.shutdown(sock, socket.SHUT_RDWR)
    except (OSError, ValueError, TypeError):
        pass                     # already closed: nothing left to end


class _Watched:
    """Mixed into the connection class: tells the running _Exchange which
    connection to shut when the time is up. Adds nothing to what is sent."""

    def connect(self):
        super().connect()
        exchange = getattr(_running, "exchange", None)
        if exchange is not None:
            exchange.watch(self.sock)


class _Connection(_Watched, http.client.HTTPSConnection):
    pass


class _Handler(urllib.request.HTTPSHandler):
    def https_open(self, req):
        return self.do_open(_Connection, req, context=self._context)


# No HTTPCookieProcessor: nothing is stored between calls and no cookie is sent.
_opener = urllib.request.build_opener(_NoRedirect, _Handler)


def _open(request: urllib.request.Request, timeout: float):
    """THE function that opens a connection to LeetCode. Tests replace it."""
    return _opener.open(request, timeout=timeout)


def valid_username(name) -> bool:
    return isinstance(name, str) and _USERNAME.fullmatch(name) is not None


def valid_slug(slug) -> bool:
    """A problem slug this app will store, look up or build a link from."""
    return isinstance(slug, str) and _SLUG.fullmatch(slug) is not None


def valid_tag_slug(slug) -> bool:
    return isinstance(slug, str) and _TAG_SLUG.fullmatch(slug) is not None


def _request(query: str, variables: dict) -> urllib.request.Request:
    """THE place a request is built: the fixed address, one of the fixed
    texts, and variables that the callers below have checked."""
    if query not in QUERIES:
        raise ValueError("not one of the fixed query texts")
    body = json.dumps({"query": query, "variables": variables}).encode("ascii")
    return urllib.request.Request(URL, data=body, method="POST", headers={
        "Content-Type": "application/json", "Referer": REFERER,
        "User-Agent": USER_AGENT, "Accept": "application/json"})


def build_request(username: str) -> urllib.request.Request:
    """The request for one username. Raises BadUsername before anything is built."""
    if not valid_username(username):
        raise BadUsername("not a username")
    return _request(QUERY_IMPORT, {"username": username, "limit": RECENT_LIMIT})


def _count(value, limit: int = MAX_COUNT) -> int:
    # bool is a subclass of int in Python: true must not be read as 1.
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= limit:
        raise Unexpected("a count is not a whole number in range")
    return value


def _skills(counts) -> dict[str, int]:
    if not isinstance(counts, dict):
        raise Unexpected("tagProblemCounts is not an object")
    out: dict[str, int] = {}
    seen = 0
    for group in GROUPS:
        rows = counts.get(group)
        if rows is None:
            continue
        if not isinstance(rows, list):
            raise Unexpected("a tag group is not a list")
        seen += len(rows)
        if seen > MAX_TAGS:
            raise Unexpected("too many tags")
        for row in rows:
            if not isinstance(row, dict):
                raise Unexpected("a tag is not an object")
            name = row.get("tagName")
            if not isinstance(name, str) or not 0 < len(name) <= MAX_NAME:
                raise Unexpected("a tag name is not a short string")
            n = _count(row.get("problemsSolved"))
            # Exactly what a paste of the line "Name x12" would have stored,
            # so an import and a paste of the same profile are the same
            # snapshot. A name a paste could not have stored (characters
            # outside the importer's set) is left out, not guessed at.
            kept = as_pasted(name, n)
            if kept is not None:
                out[kept[0]] = kept[1]
    return out


def _difficulty(stats) -> dict[str, int] | None:
    """{"Easy", "Medium", "Hard"} or None when the answer does not carry all three."""
    if stats is None:
        return None
    if not isinstance(stats, dict):
        raise Unexpected("submitStatsGlobal is not an object")
    rows = stats.get("acSubmissionNum")
    if rows is None:
        return None
    if not isinstance(rows, list) or len(rows) > 16:
        raise Unexpected("acSubmissionNum is not a short list")
    found: dict[str, int] = {}
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get("difficulty"), str):
            raise Unexpected("a difficulty row is not an object with a name")
        n = _count(row.get("count"))
        if row["difficulty"] in LEVELS:
            found[row["difficulty"]] = n
    return {k: found[k] for k in LEVELS} if len(found) == len(LEVELS) else None


def _text(value, limit: int, what: str) -> str:
    """A short one-line text: runs of white space become one space, and a
    control character anywhere refuses the value. It is DATA for the page
    (shown with textContent), never markup, so nothing else is stripped."""
    if not isinstance(value, str):
        raise Unexpected(f"{what} is not text")
    text = " ".join(value.split())
    if not 0 < len(text) <= limit or any(ord(ch) < 32 or ord(ch) == 127 for ch in text):
        raise Unexpected(f"{what} is not a short line of text")
    return text


def _slug(value) -> str:
    if not valid_slug(value):
        raise Unexpected("a problem slug is not in the expected form")
    return value


def _topic_tags(rows) -> list[dict]:
    """[{"name", "slug"}] of one problem. null is "no tags"."""
    if rows is None:
        return []
    if not isinstance(rows, list) or len(rows) > MAX_PROBLEM_TAGS:
        raise Unexpected("topicTags is not a short list")
    out = []
    for row in rows:
        if not isinstance(row, dict) or not valid_tag_slug(row.get("slug")):
            raise Unexpected("a topic tag is not an object with a slug")
        out.append({"name": _text(row.get("name"), MAX_NAME, "a tag name"), "slug": row["slug"]})
    return out


def _question(q) -> dict:
    """One problem's metadata, every field checked. The answer's own "link"
    and anything else it carries are ignored: links are built from the slug."""
    if not isinstance(q, dict):
        raise Unexpected("a question is not an object")
    if q.get("difficulty") not in LEVELS:
        raise Unexpected("a difficulty is not Easy, Medium or Hard")
    if not isinstance(q.get("isPaidOnly"), bool):
        raise Unexpected("isPaidOnly is not true or false")
    number = q.get("questionFrontendId")
    if not isinstance(number, str) or _NUMBER.fullmatch(number) is None:
        raise Unexpected("a question number is not a short run of digits")
    return {"slug": _slug(q.get("titleSlug")), "title": _text(q.get("title"), MAX_TITLE, "a title"),
            "difficulty": q["difficulty"], "paid_only": q["isPaidOnly"], "number": number,
            "tags": _topic_tags(q.get("topicTags"))}


def _recent(rows, now: float) -> list[dict]:
    """[{"slug", "title", "timestamp"}], newest as LeetCode listed them.

    null, a missing field and [] are all "nothing listed": LeetCode sends an
    empty list for a profile that hides its recent submissions, so an empty
    result never means that nothing was solved."""
    if rows is None:
        return []
    if not isinstance(rows, list) or len(rows) > RECENT_LIMIT:
        raise Unexpected("recentAcSubmissionList is not a short list")
    out = []
    for row in rows:
        if not isinstance(row, dict):
            raise Unexpected("a submission is not an object")
        when = row.get("timestamp")
        # Seconds since 1970, as a number or as its digits in a string.
        if isinstance(when, str) and when.isascii() and when.isdigit() and len(when) <= 12:
            when = int(when)
        if isinstance(when, bool) or not isinstance(when, int) or not RECENT_EARLIEST <= when <= now + RECENT_AHEAD:
            raise Unexpected("a submission time is not in range")
        out.append({"slug": _slug(row.get("titleSlug")), "title": _text(row.get("title"), MAX_TITLE, "a title"),
                    "timestamp": when})
    return out


def _decode(body: bytes, content_type: str) -> dict:
    """The answer as a JSON object, or Refused / Unexpected. Pure: no network."""
    if len(body) > MAX_BODY:
        raise Unexpected("answer too large")
    # A page instead of JSON is what a bot check looks like.
    if "html" in content_type.lower() or body.lstrip()[:1] == b"<":
        raise Refused("a page came back instead of data")
    try:
        answer = json.loads(body)
    except (ValueError, RecursionError):
        raise Unexpected("answer is not JSON") from None
    if not isinstance(answer, dict):
        raise Unexpected("answer is not an object")
    return answer


def _field(answer: dict, name: str):
    """data[name] of an answer that must carry it as an object."""
    data = answer.get("data")
    if not isinstance(data, dict) or not isinstance(data.get(name), dict):
        raise Unexpected("the expected field is not in the answer")
    return data[name]


def parse_answer(body: bytes, content_type: str = "", now: float | None = None) -> dict:
    """Turn the import's response body into {"skills": {...}, "difficulty":
    {...} | None, "recent": [...] | None}.

    `recent` is None when that part of the answer was not in the expected
    form: the part is dropped and the counts are still used, because the
    counts are what the person asked for. Everything else that is wrong
    refuses the whole answer.

    Pure: no network. Raises UnknownUser, Refused or Unexpected."""
    answer = _decode(body, content_type)
    data = answer.get("data")
    errors = answer.get("errors")
    if isinstance(data, dict) and "matchedUser" in data and data["matchedUser"] is None:
        raise UnknownUser("no such user")
    if not isinstance(data, dict) or "matchedUser" not in data:
        # ASSUMPTION (not checked against the live service): an unknown name
        # may also come back with no data and an error saying the user does
        # not exist. The text is looked at, never repeated.
        if isinstance(errors, list) and any(
                isinstance(e, dict) and isinstance(e.get("message"), str)
                and "does not exist" in e["message"].lower() for e in errors[:20]):
            raise UnknownUser("no such user")
        raise Unexpected("no matchedUser in the answer")
    user = data["matchedUser"]
    if not isinstance(user, dict):
        raise Unexpected("matchedUser is not an object")
    found = {"skills": _skills(user.get("tagProblemCounts")),
             "difficulty": _difficulty(user.get("submitStatsGlobal"))}
    try:
        found["recent"] = _recent(data.get("recentAcSubmissionList"), _wall() if now is None else now)
    except Unexpected:
        found["recent"] = None
    return found


def parse_daily(body: bytes, content_type: str = "") -> dict:
    """{"date": "YYYY-MM-DD", "problem": {...}} from the daily answer. Pure."""
    daily = _field(_decode(body, content_type), "activeDailyCodingChallengeQuestion")
    day = daily.get("date")
    if not isinstance(day, str) or _DATE.fullmatch(day) is None:
        raise Unexpected("the date is not YYYY-MM-DD")
    try:
        datetime.date.fromisoformat(day)
    except ValueError:
        raise Unexpected("the date is not a day of the calendar") from None
    return {"date": day, "problem": _question(daily.get("question"))}


def parse_problems(body: bytes, content_type: str = "") -> dict:
    """{"total": n, "problems": [...]} from a topic's answer. Pure."""
    found = _field(_decode(body, content_type), "problemsetQuestionList")
    rows = found.get("questions")
    if not isinstance(rows, list) or len(rows) > PROBLEMS_LIMIT:
        raise Unexpected("questions is not a list of the size asked for")
    return {"total": _count(found.get("total"), MAX_TOTAL), "problems": [_question(q) for q in rows]}


def parse_tags(body: bytes, content_type: str = "") -> list[dict]:
    """[{"name", "slug"}] from the tag answer, each slug once. Pure."""
    edges = _field(_decode(body, content_type), "questionTopicTags").get("edges")
    if not isinstance(edges, list) or not 0 < len(edges) <= MAX_TAGS:
        raise Unexpected("edges is not a list of a believable size")
    out, seen = [], set()
    for edge in edges:
        node = edge.get("node") if isinstance(edge, dict) else None
        if not isinstance(node, dict) or not valid_tag_slug(node.get("slug")):
            raise Unexpected("a tag is not an object with a slug")
        if node["slug"] not in seen:
            seen.add(node["slug"])
            out.append({"name": _text(node.get("name"), MAX_NAME, "a tag name"), "slug": node["slug"]})
    return out


def _ask(request: urllib.request.Request) -> tuple[bytes, str]:
    """Send ONE request and return (body, content type). No retry.

    Takes at most about BUDGET seconds, however slowly the answer arrives
    (see _Exchange). Raises Refused, Unavailable or Unexpected; no message
    holds any part of the response."""
    with _Exchange(BUDGET) as exchange:
        try:
            with _open(request, TIMEOUT) as r:
                content_type = r.headers.get("Content-Type", "") or ""
                body = _read(r, exchange)
        except LeetCodeError:
            raise
        except (OSError, ValueError, http.client.HTTPException) as e:
            # Out of time: whatever the shut connection made the read raise
            # is one thing to the caller, "no answer".
            raise (_late() if exchange.spent() else _named(e)) from None
        if exchange.spent():
            raise _late()        # a body cut short by the shut connection is not an answer
    return body, content_type


def fetch_skills(username: str) -> dict:
    """Public skill counts of one LeetCode username, and the recent accepted
    submissions LeetCode lists for it. ONE request, no retry.

    Returns {"skills": {tag name: solved count}, "difficulty": {"Easy": n,
    "Medium": n, "Hard": n} or None, "recent": [{"slug", "title",
    "timestamp"}] or None}. Tags with a count of 0 are kept as 0, as a pasted
    "Trie x0" would be: the answer lists every tag, so a 0 here was measured,
    unlike a topic that is merely missing from a paste. `recent` is [] when
    LeetCode lists none (which is also what a hidden list looks like) and
    None when that part of the answer was malformed and has been dropped.

    Raises BadUsername (before any request), UnknownUser, Refused,
    Unavailable or Unexpected. No message holds any part of the response.
    """
    return parse_answer(*_ask(build_request(username)))


def fetch_daily() -> dict:
    """Today's daily problem as LeetCode names it: {"date", "problem"}. ONE
    request, no variables. Raises Refused, Unavailable or Unexpected."""
    return parse_daily(*_ask(_request(QUERY_DAILY, {})))


def fetch_problems(tag_slug: str) -> dict:
    """The first PROBLEMS_LIMIT problems carrying one topic tag: {"total",
    "problems"}. ONE request: no second page is ever asked for.

    The slug travels as a JSON variable only. Raises BadTopic before any
    request when it is not in the form of a tag slug; the caller (web.py)
    passes only slugs from the known tag list."""
    if not valid_tag_slug(tag_slug):
        raise BadTopic("not a tag slug")
    variables = {"categorySlug": "", "skip": 0, "limit": PROBLEMS_LIMIT, "filters": {"tags": [tag_slug]}}
    return parse_problems(*_ask(_request(QUERY_PROBLEMS, variables)))


def fetch_tags() -> list[dict]:
    """The topic tags LeetCode lists: [{"name", "slug"}]. ONE request, no
    variables. Raises Refused, Unavailable or Unexpected."""
    return parse_tags(*_ask(_request(QUERY_TAGS, {})))


def _late() -> Unavailable:
    return Unavailable("no complete answer in time")


def _read(r, exchange: _Exchange) -> bytes:
    """The body, at most MAX_BODY + 1 bytes of it (_decode refuses the extra
    byte), read a piece at a time with a look at the clock before each.
    read1 returns what has arrived instead of waiting to fill the piece, so a
    trickle cannot hide inside one long read. This loop reads ONE answer; it
    never asks again."""
    pieces, size = [], 0
    while size <= MAX_BODY:
        if exchange.spent():
            raise _late()
        piece = r.read1(min(CHUNK, MAX_BODY + 1 - size))
        if not piece:
            break
        pieces.append(piece)
        size += len(piece)
    return b"".join(pieces)


def _named(e: Exception) -> LeetCodeError:
    """Which of the fixed reasons a failed exchange is. None of its text is kept."""
    if isinstance(e, urllib.error.HTTPError):
        # Only the status is used; the error body is never read.
        if e.code in (401, 403, 429):
            return Refused(f"HTTP {e.code}")
        if e.code >= 500 or 300 <= e.code < 400:
            return Unavailable(f"HTTP {e.code}")
        return Unexpected(f"HTTP {e.code}")
    # OSError: URLError, timeouts, TLS and connection failures. ValueError and
    # HTTPException: a reply that is not HTTP at all.
    return Unavailable(type(e).__name__)
