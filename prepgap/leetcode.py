"""The ONE request prepgap makes to LeetCode: a user's public skill counts.

What is sent, and nothing else: an HTTPS POST to URL below with the fixed
QUERY and one variable, the username the signed-in person typed. It happens
when that person presses a button (web.py, /api/me/leetcode/import), never on
a schedule and never twice for one press.

What is never done here:
  - no cookie, session token, CSRF token or password is asked for, sent or kept;
  - no HTML page, problem data or other query is requested;
  - no redirect is followed, no retry is made, and a refusal (403, 429, a
    bot-check page) is reported as a refusal: nothing tries to get round it;
  - the User-Agent says what this program is. It does not imitate a browser.

Nothing from the input reaches the URL: the username is checked against
USERNAME first and then travels only inside the JSON body.

The answer is public data chosen by LeetCode and is treated as untrusted
text: size-capped, parsed as JSON, and every field is type- and range-checked
before a single value is used. Error messages are fixed sentences; they never
quote the response.

The whole exchange has a time limit (BUDGET), not only each step of it: an
answer that arrives a byte at a time would otherwise hold a worker thread of
the server for hours. When the limit passes the connection is shut and the
import is reported as "unavailable". Shutting a connection is all that the
`socket` module is used for here; nothing in this file opens one by hand.

Tests replace `_open`, the one function that opens a connection, so the test
suite never contacts LeetCode. A test also checks that this module is the
only one in the project that names the address.
"""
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
QUERY = ("query skillStats($username: String!) { matchedUser(username: $username) { "
         "tagProblemCounts { advanced { tagName problemsSolved } intermediate { tagName problemsSolved } "
         "fundamental { tagName problemsSolved } } "
         "submitStatsGlobal { acSubmissionNum { difficulty count } } } }")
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
    # raises the 3xx as an HTTPError, which fetch_skills reports as "unavailable".
    def redirect_request(self, *args, **kwargs):
        return None


_now = time.monotonic        # tests replace it to move the clock
_running = threading.local()  # .exchange: the _Exchange of the call this thread is making, if any


class _Exchange:
    """The time limit of one call: BUDGET seconds from start to finish.

    WHY this exists: TIMEOUT is a socket timeout, so it bounds the connect
    and each single read, never the sum. A peer that sends one byte every few
    seconds passes every such check for as long as it likes, and each import
    holds a worker thread of the server meanwhile. Here a timer shuts the
    connection when the budget is spent, which ends a read that is waiting
    (headers or body) at once; fetch_skills then reports "unavailable".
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


def build_request(username: str) -> urllib.request.Request:
    """The request for one username. Raises BadUsername before anything is built."""
    if not valid_username(username):
        raise BadUsername("not a username")
    body = json.dumps({"query": QUERY, "variables": {"username": username}}).encode("ascii")
    return urllib.request.Request(URL, data=body, method="POST", headers={
        "Content-Type": "application/json", "Referer": REFERER,
        "User-Agent": USER_AGENT, "Accept": "application/json"})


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


def parse_answer(body: bytes, content_type: str = "") -> dict:
    """Turn the response body into {"skills": {...}, "difficulty": {...} | None}.

    Pure: no network. Raises UnknownUser, Refused or Unexpected."""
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
    return {"skills": _skills(user.get("tagProblemCounts")),
            "difficulty": _difficulty(user.get("submitStatsGlobal"))}


def fetch_skills(username: str) -> dict:
    """Public skill counts of one LeetCode username. ONE request, no retry.

    Returns {"skills": {tag name: solved count}, "difficulty": {"Easy": n,
    "Medium": n, "Hard": n} or None}. Tags with a count of 0 are kept as 0,
    as a pasted "Trie x0" would be: the answer lists every tag, so a 0 here
    was measured, unlike a topic that is merely missing from a paste.

    The whole call takes at most about BUDGET seconds, however slowly the
    answer arrives (see _Exchange).

    Raises BadUsername (before any request), UnknownUser, Refused,
    Unavailable or Unexpected. No message holds any part of the response.
    """
    request = build_request(username)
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
    return parse_answer(body, content_type)


def _late() -> Unavailable:
    return Unavailable("no complete answer in time")


def _read(r, exchange: _Exchange) -> bytes:
    """The body, at most MAX_BODY + 1 bytes of it (parse_answer refuses the
    extra byte), read a piece at a time with a look at the clock before each.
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
