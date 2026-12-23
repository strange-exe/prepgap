"""Web layer: a thin FastAPI app over the pure modules.

Design rule: no scoring logic lives here. Each endpoint reads from the Store,
calls the same functions the CLI and tests use (gaps, insights, problems_for,
cf.*) and shapes the result as JSON. That keeps the logic testable without a
server, and keeps this file about HTTP concerns only: validation and status codes.

SECURITY MODEL, stated up front:
- Accounts are a username and a password (auth.py). A session cookie says who
  is asking. Data routes live under /api/me/ and take the user ONLY from that
  session (`user_key` below): there is no user name or id in any URL or body,
  so there is nothing a client could change to reach another user's rows.
- One middleware (`guard`) runs before every route. It rejects cross-site
  writes (CSRF), refuses /api/me/* without a session, and adds the security
  headers to every response.
- "Sign in with Google / GitHub" (oauth.py) is off until configured in the
  environment. Its callback is the only GET that changes anything; the
  `state` cookie check protects it (see `oauth_callback`).
- Limits come before work: request bodies are capped before they are read
  (`BodyLimit`), and every counted attempt is recorded BEFORE the slow
  password hash, in one transaction with the check (`reserve`).
- No email, so no password reset. Not built: email verification, 2FA, a
  password-breach check, an admin view. TLS is the deployment's job: run it
  behind an HTTPS proxy with PREPGAP_ENV=production (config.py).
- LeetCode gets four kinds of request, from the server only, all in
  leetcode.py and all for public data: (1) the solved counts and the recent
  accepted submissions of a username the signed-in user typed, when they
  press the button (/api/me/leetcode/import); and three lists that are the
  same for everybody and are kept in a shared copy (lccache.py), renewed
  about once a day when a signed-in user's request needs one and the copy is
  old: (2) today's daily problem, (3) the problems of one topic tag, (4) the
  topic tags. PREPGAP_LEETCODE_IMPORT=off stops all four. No LeetCode login,
  cookie or token exists anywhere in the app. Everything else is text the
  user pastes and links the user opens. Codeforces is called through its
  official public API.
- Weights, targets and thresholds are PROVISIONAL (see goals.py, insights.py);
  every report carries "provisional": true so a client cannot forget to say so.
"""
import hashlib
import hmac
import logging
import os
import pathlib
import re
import threading
import time
import traceback
import urllib.error
from datetime import datetime, timezone
from typing import Annotated, Any
from urllib.parse import urlsplit

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, StrictInt

from . import auth, cf, config, db, leetcode, oauth
from .catalog import DIFFICULTIES, load_catalog, problem_url, problems_for
from .goals import (MAX_TARGET_OVERRIDES, PRESETS, TARGET_MAX, TARGET_MIN, Profile, base_goal, build_goal,
                    canonical, is_known, known_topics, profile_from_dict, profile_to_dict, suggest)
from .history import timeline
from .importer import label, parse_skills, relabel
from .insights import insights
from .lccache import SharedCache
from .report import gaps, leetcode_topic_url, off_goal, practice_topics
from .store import MAX_SNAPSHOTS, STATUSES, Store
from .tags import TagList, load_seed

STATIC = pathlib.Path(__file__).parent / "static"
EXAMPLE_SKILLS = pathlib.Path(__file__).parent.parent / "data" / "skills_sample.txt"
TOP_GAPS = 6          # how many gap topics get a practice list
PER_TOPIC = 3         # problems shown per topic: a short list is one a person finishes
# Codeforces call spacing (1 call / 2 s) is enforced process-wide in cf._get.
# The two limits below protect THIS server: a sync holds a worker thread for
# several seconds, and accounts are free to create.
CF_COOLDOWN = 60.0    # seconds one account must wait between syncs. PROVISIONAL.
CF_WEAK_SHOWN = 3     # weak tags that get suggestions (each costs one API call)
# Syncs per client address per auth.THROTTLE_WINDOW, across ALL accounts. The
# cooldown above is per account and accounts are free, so without this a
# handful of fresh accounts taking turns could hold the one upstream slot
# permanently. A budget, not a cooldown: a campus shares one address. PROVISIONAL.
CF_MAX_PER_IP = 10
CF_WAIT = 10.0        # seconds a request waits for the upstream slot before giving up
CF_WAITERS = 3        # requests allowed to wait at once; each one parks a worker thread
# --- import of public LeetCode skill counts by username (leetcode.py) ---------
# Every limit is taken BEFORE the request goes out, all in one transaction
# (Store.reserve_events), and a failed lookup keeps its slots: it used LeetCode
# all the same. All four numbers are PROVISIONAL: chosen by reasoning, not
# measured, and LeetCode publishes no limit to compare them with.
#
# The one exception: after "LeetCode does not know that username" the
# account's COOLDOWN slot is given back (the other three are kept). A mistyped
# name is the commonest first-run mistake and the answer tells the person to
# check the spelling; making them wait a minute before the corrected name is
# accepted sent them to the paste for nothing. What still bounds guessing at
# names: that lookup counted towards the day, the address and the global cap.
LC_COOLDOWN = 60            # seconds one account waits between imports
LC_DAY = 24 * 3600
LC_MAX_PER_DAY = 20         # imports per account per LC_DAY
# Per client address per auth.THROTTLE_WINDOW (15 minutes), across accounts.
# WHY it exists: accounts are free, so without it one machine could take the
# whole global budget below with a handful of accounts. WHY 30 and not the 10
# it first was: a class, a lab or a hostel shares one address, and at 10 the
# eleventh student in a quarter of an hour was turned away from the main way
# in. 30 lets a class-sized group through, and is still under a fifteenth of
# what the global cap passes in the same time (30 a minute = 450), so one
# address cannot starve the rest. What LeetCode receives is bounded by the
# global cap either way.
LC_MAX_PER_IP = 30
LC_GLOBAL_WINDOW = 60
LC_MAX_GLOBAL = 30          # across ALL users per LC_GLOBAL_WINDOW: what the app as a whole sends LeetCode
# code -> (HTTP status, the sentence). Fixed text: nothing from LeetCode's
# answer and nothing the user typed is ever put into one. The page branches
# on the code, never on the words.
LC_ERRORS = {
    "not_available": (404, "Importing by LeetCode username is switched off on this server. "
                           "Paste your Skills panel instead."),
    "bad_username": (422, "That is not a LeetCode username this app can look up. Use letters, digits, "
                          "_ and - only, at most 40 characters."),
    "unknown_user": (404, "LeetCode does not know that username. Check the spelling, or paste your Skills panel instead."),
    "refused": (502, "LeetCode refused the request from this server. Paste your Skills panel instead."),
    "unavailable": (502, "LeetCode did not answer. Try again in a minute, or paste your Skills panel instead."),
    "unexpected": (502, "LeetCode answered in a form this app does not understand. Paste your Skills panel instead."),
    "no_topics": (422, "LeetCode lists no solved topics for that username, so nothing was saved."),
}
# code "limited" (429), one sentence per limit. How long to wait is in the
# Retry-After header and in "retry_after" (seconds), not in the sentence.
LC_LIMITED = {
    "cooldown": "LeetCode was asked for this account a moment ago. Wait a minute, or paste your Skills panel instead.",
    "daily": "This account has reached today\u2019s limit for imports. Paste your Skills panel instead, or try again tomorrow.",
    "address": "Too many imports came from your network in a short time. Try again later, or paste your Skills panel instead.",
    "global": "prepgap is asking LeetCode as often as it allows itself right now. Try again in a minute, "
              "or paste your Skills panel instead.",
}
# What an import says about the recent accepted submissions that came with
# the counts ("recent.status" in its answer). Fixed sentences, like the rest.
# "empty" is worded with care: LeetCode sends an empty list for a profile that
# hides its recent submissions, so it never means that nothing was solved.
LC_RECENT = {
    "marked": "Problems from your recent accepted submissions on LeetCode were marked solved here. "
              "You can undo each one.",
    "nothing_new": "LeetCode listed recent accepted submissions for that username. None of them is a problem "
                   "prepgap could newly mark solved.",
    "empty": "LeetCode listed no recent accepted submissions for that username. That is also what it sends "
             "when a profile hides them, so nothing was marked solved and nothing was unmarked.",
    "dropped": "The list of recent accepted submissions came in a form this app does not understand, so it "
               "was left out. Your solved counts were saved as usual.",
}
# --- the shared lists: daily problem, problems of a topic, topic tags ----------
# (lccache.py holds the rules for when LeetCode is asked; these are only how
# old a copy may be.) PROVISIONAL numbers, as everywhere.
LC_TOPIC_AGE = 24 * 3600        # a topic's problem list is asked for at most once a day
LC_TAGS_AGE = 7 * 24 * 3600     # the tag list at most once a week
# The daily problem is fresh while its date is today's (UTC), whatever its age.
# If LeetCode answers but still names another day (just after midnight, or
# this server's clock is off), it is asked again after this long, not sooner.
LC_DAILY_RECHECK = 3600
LC_TOPIC_SHOWN = 20             # problems of a topic sent to the page
# code -> (HTTP status, the sentence), for the two list routes.
LC_LIST_ERRORS = {
    "not_available": (404, "Problem lists from LeetCode are switched off on this server."),
    "unknown_topic": (404, "That is not a LeetCode topic prepgap knows."),
    "bad_difficulty": (422, "Difficulty must be Easy, Medium or Hard."),
}
# Answered with 200 and "available": false, never with an error status: the
# page asks on an ordinary view and should just leave the section out. (And
# a 503 would make net.js send the request again by itself.)
LC_LIST_UNAVAILABLE = "This list from LeetCode is not available right now."
# A problem that is not in the catalogue can be tracked only if a cached
# answer from LeetCode has named it.
UNKNOWN_PROBLEM = "That problem is no longer in the list. Reload the page."

# The largest request body read into memory, in bytes. The biggest honest body
# is the 20,000-character skills paste (about 20 kB; 60 kB if every character
# were a 3-byte one). See BodyLimit.
MAX_BODY = 64 * 1024

# One wording for "no such user" and "wrong password". Two different messages
# would let anyone test which usernames exist, one request at a time.
BAD_LOGIN = "Wrong username or password."
NOT_SIGNED_IN = "Sign in to continue."
DB_DOWN = "The database is not reachable right now. Try again in a moment."
BUSY = "The server is busy right now. Try again in a few seconds."
TOO_LARGE = "That request is too large."
SERVER_ERROR = "Something went wrong on the server. Try again."
# The page tells these two apart by their words (app.js): only an unknown handle marks the field.
# The attempt counts toward the cooldown (it used the upstream API), so the sentence says when the next one is possible.
CF_UNKNOWN_HANDLE = "Codeforces request failed: it does not know that handle. Check the spelling, then try again in a minute."
# Said during the cooldown. Not "Synced": the attempt before may have failed (a misspelt handle), and it counts all the same.
CF_ASKED = "Codeforces was asked a moment ago."
CF_FAILED = "Codeforces request failed. It may be busy or down. Try again in a minute."


def _count(n: int, one: str, many: str) -> str:
    """'1 minute', '2 minutes': a real singular, never '1 minutes'."""
    return f"{n} {one if n == 1 else many}"

# Content-Security-Policy: the browser refuses to run or load anything this
# list does not allow. Scripts and styles come only from our own files
# ('self'): there is no 'unsafe-inline', so even if a bug ever let user text
# reach the page as markup, an injected <script> or onclick= would not run.
# That is why the page's JS and CSS live in /static/ files and not inline.
#   frame-ancestors 'none'  nobody may put this page in a frame (clickjacking)
#   base-uri 'none'         an injected <base> cannot redirect our relative URLs
#   form-action 'self'      a form here cannot post (say, a password) elsewhere
#   object-src 'none'       no plugins
# img-src: this site plus the hosts a provider profile picture may come from
# (oauth.AVATAR_HOSTS). Images only; scripts, styles and requests stay 'self'.
CSP = ("default-src 'self'; script-src 'self'; style-src 'self'; "
       "img-src 'self' " + " ".join(f"https://{h}" for h in oauth.AVATAR_HOSTS) + "; font-src 'self'; "
       "connect-src 'self'; object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'")
SAFE_METHODS = ("GET", "HEAD", "OPTIONS")
# Codeforces handles: letters, digits, underscore, hyphen, dot; 3-24 characters.
_HANDLE = re.compile(r"[A-Za-z0-9_.-]{3,24}")


# --- request bodies. The bounds exist so one request cannot store megabytes. ---
class ProfileIn(BaseModel):
    role: str = "sde-general"
    weeks: int = Field(12, ge=1, le=104)
    companies: dict[str, list[str]] = Field(default_factory=dict)
    # The spellings the user has confirmed they mean as typed. Absent (None):
    # save whatever was sent, as before. Present: an unknown topic that is
    # not in this list is NOT saved; the reply names it (see save_profile).
    keep_unknown: Annotated[list[Annotated[str, Field(max_length=60)]], Field(max_length=600)] | None = None


# One topic per request, not a {topic: target} map: the 422 handler repeats the
# string parts of an error's location, and a map key is user text.
class TargetIn(BaseModel):
    topic: str = Field(min_length=1, max_length=60)
    # StrictInt: a plain int field also accepts true (as 1), "20" and 20.0.
    # null means "back to the estimate".
    target: Annotated[StrictInt, Field(ge=TARGET_MIN, le=TARGET_MAX)] | None = None


class TargetsResetIn(BaseModel):
    pass


class SkillsIn(BaseModel):
    text: str = Field(max_length=20_000)
    # An upper bound as well: Python integers have no size limit, so without
    # one a 38-digit "Easy" count was accepted and stored.
    difficulty: dict[str, Annotated[int, Field(le=100_000)]] | None = None


# `Any`, checked by hand (leetcode.valid_username): every wrong value, a
# number or a missing field included, then gets the same code "bad_username"
# instead of a schema error the page would have to treat separately.
class LeetCodeImportIn(BaseModel):
    username: Any = None


class ProgressIn(BaseModel):
    slug: str
    status: str


class HintIn(BaseModel):
    slug: str
    level: int


class CodeforcesIn(BaseModel):
    handle: str


# No Field(max_length=...) on the password: pydantic's error reply echoes the
# rejected input back, and a password should not travel more than it must.
# The length is checked by hand in auth.valid_password instead.
class CredentialsIn(BaseModel):
    username: str
    password: str


# One of the two, depending on the account: the password, or (for an account
# that signs in through a provider and has no password) the typed username.
class DeleteIn(BaseModel):
    password: str | None = None
    username: str | None = None


def csrf_problem(request: Request) -> tuple[int, str] | None:
    """Why a state-changing /api request must be refused, or None if it is fine.

    CSRF = another site makes the visitor's browser send a request here, and
    the browser helpfully attaches our cookie. Three layers stop that:

    1. The session cookie is SameSite=Lax, so browsers do not attach it to a
       cross-SITE POST at all. But "site" is wider than "origin": a page on
       another port or a sibling subdomain counts as the same site.
    2. So we also compare the Origin header (which page sent this?) with the
       Host header (which server was asked?). Browsers set Origin on every
       cross-origin POST and page scripts cannot forge it. Referer is the
       fallback when Origin is absent. If neither is present the request did
       not come from a page in a browser (curl, a test client), and such a
       client has no victim's cookie to abuse.
    3. The body must be application/json. An HTML <form> cannot send that
       type, and a cross-origin fetch() with it triggers a CORS preflight,
       which this app never approves (it sends no CORS headers).

    Together these cover every way a foreign page can make a browser write to
    this API, without the bookkeeping of a per-form CSRF token. It relies on
    two rules kept elsewhere: GET never changes anything, and no CORS headers
    are ever added.
    """
    host = request.headers.get("host", "").lower()
    source = request.headers.get("origin") or request.headers.get("referer")
    if source is not None and urlsplit(source).netloc.lower() != host:
        # Also catches "Origin: null" (sandboxed frames, some redirects).
        return 403, "Cross-origin request refused."
    if request.headers.get("content-type", "").split(";")[0].strip().lower() != "application/json":
        return 415, "Send the request body as application/json."
    return None


def security_headers(production: bool, is_api: bool) -> dict[str, str]:
    """The headers every response carries, whoever writes the response."""
    h = {"Content-Security-Policy": CSP,
         "X-Content-Type-Options": "nosniff",     # do not guess types: a .txt is never run as script
         "Referrer-Policy": "no-referrer",        # outgoing links do not tell other sites our URL
         "X-Frame-Options": "DENY"}               # frame-ancestors for browsers that predate it
    if production:
        # "Only ever use HTTPS for this host, for a year." Sent in production
        # only: on http://localhost it is ignored, and on a real host without
        # TLS it would be a promise the server cannot keep.
        h["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    if is_api:
        # Answers hold personal data: no browser or proxy cache may keep a copy.
        h["Cache-Control"] = "no-store"
    return h


class BodyLimit:
    """Refuse a request body larger than MAX_BODY before it is in memory.

    WHY this is not a pydantic `max_length`: field limits are checked after
    the WHOLE body has been received and parsed. One unauthenticated login
    request with a 150 MB "password" was answered with a polite 401 and cost
    the server 450 MB of memory, enough to get a small instance killed. The
    login throttle did not help either: it also runs after the body is read.

    Two checks, because a client chooses how it announces the size:
      1. Content-Length says the size up front. Too big, or not a number:
         answer 413 without reading a single byte of the body.
      2. With chunked transfer encoding there is no Content-Length. So the
         bytes are counted as they arrive, and past the cap we answer 413,
         stop reading, and tell the app the client has gone away.

    A plain ASGI middleware (not @app.middleware) because it has to stand
    between the server and the code that reads the body.
    """
    def __init__(self, app, production: bool):
        self.app = app
        self.production = production

    async def refuse(self, scope, send) -> None:
        body = b'{"detail":"%s"}' % TOO_LARGE.encode("ascii")
        headers = {"Content-Type": "application/json", "Content-Length": str(len(body)),
                   **security_headers(self.production, scope["path"].startswith("/api/"))}
        await send({"type": "http.response.start", "status": 413,
                    "headers": [(k.lower().encode("ascii"), v.encode("ascii")) for k, v in headers.items()]})
        await send({"type": "http.response.body", "body": body})

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        declared = [v for k, v in scope["headers"] if k == b"content-length"]
        if declared and not (declared[0].isdigit() and int(declared[0]) <= MAX_BODY):
            return await self.refuse(scope, send)
        seen, refused, started = 0, False, False

        async def limited_receive():
            nonlocal seen, refused
            if refused:
                return {"type": "http.disconnect"}
            message = await receive()
            if message["type"] == "http.request":
                seen += len(message.get("body", b""))
                if seen > MAX_BODY:
                    refused = True
                    if not started:
                        await self.refuse(scope, send)
                    # The app is still waiting for the rest of the body. Tell
                    # it the client is gone; whatever it answers is dropped below.
                    return {"type": "http.disconnect"}
            return message

        async def guarded_send(message):
            nonlocal started
            if refused:
                return
            started = started or message["type"] == "http.response.start"
            await send(message)

        await self.app(scope, limited_receive, guarded_send)


def create_app(db_path: str | None = None, oauth_endpoints: dict | None = None,
               database_url: str | None = None) -> FastAPI:
    """Build the app. A factory (not a module-level `app`) so that importing
    this module never creates a database file, and each test gets its own DB.
    `oauth_endpoints` lets tests point "Google" and "GitHub" at a fake.

    Which database: an explicit `db_path` (SQLite) or `database_url` (Postgres)
    wins; that is how tests choose. A real start passes neither, and the
    environment decides: DATABASE_URL if set, otherwise the SQLite file."""
    # The generated /docs page loads scripts from a CDN, which the CSP (and the
    # project's no-CDN rule) forbids. Switched off instead of loosening the policy.
    app = FastAPI(title="prepgap", docs_url=None, redoc_url=None, openapi_url=None)
    # Read once at start-up. "production" means: served over HTTPS.
    production = config.is_production(os.environ)
    # The __Host- prefix makes browsers accept the cookie only with Secure,
    # Path=/ and no Domain, so another subdomain cannot plant or overwrite it.
    # It needs HTTPS, so plain-http development uses the bare name.
    cookie_name = "__Host-prepgap_session" if production else "prepgap_session"
    if db_path or database_url:
        store = Store(db_path, database_url=database_url)
    else:
        if production:
            # Also checked in __main__ (for a tidy message before the server
            # starts); repeated here so that another way of launching the app
            # cannot skip it.
            problems = config.production_problems(os.environ)
            if problems:
                raise RuntimeError(config.refusal(problems))
        env_url = config.database_url(os.environ)
        if env_url:
            # require_tls: in production the connection to the database crosses
            # the internet, so it must be encrypted (see db.pg_conninfo).
            store = Store(database_url=env_url, require_tls=production)
        else:
            store = Store(os.environ.get("PREPGAP_DB", "prepgap.db"))
    # Enabled sign-in providers, read once from the environment. Empty = all off.
    providers = oauth.load(os.environ, oauth_endpoints)
    # An optional second address with its own callback URLs (oauth.load_alt).
    alt_host, alt_providers = oauth.load_alt(os.environ, oauth_endpoints)
    # In production X-Forwarded-For is read counting this many entries from
    # the right (config.client_address explains why from the right).
    proxy_hops = config.trusted_proxy_hops(os.environ) or config.DEFAULT_PROXY_HOPS
    # If set, a CDN header is preferred over X-Forwarded-For (config.CLIENT_IP_HEADERS).
    ip_header = config.client_ip_header(os.environ) or ""
    # Read once at start-up, like everything above. Off: the route answers
    # "not_available" and the report tells the page to hide the import.
    lc_import_on = config.leetcode_import(os.environ)
    if not lc_import_on and not config.leetcode_import_says_off(os.environ):
        # A value nobody defined. The switch exists to STOP the requests, so
        # an unclear value stops them; say so, or the owner would not know why.
        logging.getLogger("prepgap").warning(
            "PREPGAP_LEETCODE_IMPORT has a value this app does not know, so the import from LeetCode is OFF. "
            "Use \"on\" or \"off\".")

    def flow_cookies(provider: str) -> tuple[str, str]:
        """Names of the two short-lived cookies of a sign-in in progress:
        (state, PKCE verifier). `provider` has passed provider_or_404.

        The callback trusts the state cookie to prove "this browser started
        this sign-in", so nobody else may be able to PLANT that cookie. In
        production the name carries the __Host- prefix: browsers then accept
        it only from this exact host, over HTTPS, with Path=/ and no Domain
        attribute. The earlier __Secure- prefix did not stop a sibling
        subdomain (evil.example.com next to app.example.com) from setting the
        cookie with Domain=example.com together with a matching `state` in the
        URL, which signed the victim in to the ATTACKER's account ("cookie
        tossing"). __Host- demands Path=/, so the provider is part of the
        name instead of the path: Google's state still cannot be used at
        GitHub's callback.

        DEVELOPMENT LIMIT: on http://localhost no prefix is possible, and
        cookies are not separated by port, so a page served from another local
        port can still plant these (and the bare session cookie). Do not run
        untrusted local web servers next to a development copy.
        """
        prefix = "__Host-" if production else ""
        return f"{prefix}prepgap_oauth_state_{provider}", f"{prefix}prepgap_oauth_pkce_{provider}"
    # Build the dummy hash now, not during the first login for an unknown user:
    # that one request would otherwise take twice as long as every other.
    auth.verify_password("", None)
    catalog = load_catalog()            # read once: the shipped files do not change at runtime
    # The example the page offers under "Load example data" (the same text as
    # data/skills_sample.txt). A report built from exactly these counts is
    # marked, so nobody mistakes the example for their own profile later.
    try:
        example_solved = parse_skills(EXAMPLE_SKILLS.read_text(encoding="utf-8"))
    except OSError:
        example_solved = {}
    by_slug = {p["slug"]: p for p in catalog}
    # --- the shared copy of public LeetCode lists (lccache.py has the rules) ----
    # auth.now and the cap are read at each use, not bound here, so the limits
    # the import uses are the limits a renewal takes its slot from.
    cache = SharedCache(store, now=lambda: auth.now(),
                        cap=lambda: ("lc-global", LC_MAX_GLOBAL, LC_GLOBAL_WINDOW),
                        errors=leetcode.LeetCodeError, refused=leetcode.Refused, enabled=lc_import_on)
    seed_tags = TagList(load_seed())    # shipped with the code; used until LeetCode's own list has been fetched

    def utc_day(seconds: int) -> str:
        return datetime.fromtimestamp(seconds, timezone.utc).date().isoformat()

    def utc_time(seconds: int | None) -> str | None:
        return None if seconds is None else datetime.fromtimestamp(seconds, timezone.utc).isoformat(timespec="seconds")

    def younger_than(age: int):
        return lambda payload, fetched, now: fetched is not None and 0 <= now - fetched < age

    def listed(p: dict) -> dict:
        """What is kept of one problem LeetCode named: metadata only, tags by name."""
        return {"title": p["title"], "difficulty": p["difficulty"], "paid_only": p["paid_only"],
                "number": p["number"], "tags": [label(t["name"]) for t in p["tags"]]}

    def tags_item() -> dict:
        return {"tags": leetcode.fetch_tags()}

    def daily_item() -> dict:
        found = leetcode.fetch_daily()
        return {"date": found["date"], "slug": found["problem"]["slug"], "problem": listed(found["problem"])}

    def topic_item(tag_slug: str) -> dict:
        # ONE request of leetcode.PROBLEMS_LIMIT problems, no second page.
        # Paid-only problems are left out before anything is stored: a
        # person without a subscription cannot open them.
        found = leetcode.fetch_problems(tag_slug)
        return {"total": found["total"],
                "problems": [{"slug": p["slug"], **listed(p)} for p in found["problems"] if not p["paid_only"]]}

    def tag_list(renew: bool = False) -> TagList:
        """The topic tags: LeetCode's own list once the server has it, the
        shipped seed until then. Only `renew=True` may ask LeetCode (when the
        copy is older than LC_TAGS_AGE); everything else reads what is there."""
        item = cache.get("tags", tags_item, younger_than(LC_TAGS_AGE)) if renew else cache.peek("tags")
        found = TagList(item.payload.get("tags") if isinstance(item.payload, dict) else [], from_leetcode=True)
        return found if found.tags else seed_tags

    def topic_known(topic: str, tags: TagList) -> bool:
        # A preset label or short name, or a name LeetCode has as a tag.
        return is_known(topic) or tags.name(topic) is not None

    def topic_link(topic: str, tags: TagList) -> str:
        # The slug LeetCode listed for the name if there is one; derived from the name otherwise, as before.
        tag = tags.resolve(topic)
        return leetcode_topic_url(topic, tag["slug"] if tag else None)

    def meta(data) -> dict | None:
        """A stored problem's metadata, looked at again before it is sent:
        it was checked when it arrived, and the table is not the code."""
        if not (isinstance(data, dict) and isinstance(data.get("title"), str) and data.get("difficulty") in DIFFICULTIES):
            return None
        tags = data.get("tags")
        number = data.get("number")
        return {"title": data["title"], "difficulty": data["difficulty"], "paid_only": data.get("paid_only") is True,
                "number": number if isinstance(number, str) else None,
                "tags": [label(t) for t in tags if isinstance(t, str)] if isinstance(tags, list) else []}
    # One Codeforces sync at a time for the whole process. Accounts are free to
    # create, so a per-account cooldown alone would not stop someone from tying
    # up every worker thread; this does. A few callers may wait for the slot
    # (see the route); the rest get 429.
    app.state.store = store             # reachable for tests and for a clean shutdown
    cf_busy = threading.Lock()
    cf_waiting = threading.BoundedSemaphore(CF_WAITERS)
    cf_last: dict[str, float] = {}      # user id -> time.monotonic() of last sync

    # --- who is asking --------------------------------------------------------
    def session_lookup(request: Request) -> dict | None:
        token = request.cookies.get(cookie_name)
        return store.session_user(auth.token_hash(token), auth.now()) if token else None

    @app.middleware("http")
    async def guard(request: Request, call_next):
        path = request.url.path
        is_api = path.startswith("/api/")
        response = None
        if is_api:
            if request.method not in SAFE_METHODS:
                problem = csrf_problem(request)
                if problem:
                    response = JSONResponse({"detail": problem[1]}, status_code=problem[0])
            if response is None:
                # The store call blocks briefly, so it runs on a worker thread
                # and the event loop stays free for other requests.
                try:
                    request.state.user = await run_in_threadpool(session_lookup, request)
                except db.Unavailable:
                    response = db_down(request, None)
            if response is None:
                # Enforced HERE as well as in the route dependency: a data route
                # added later without the dependency is still closed, and the
                # answer is 401 before the body is even parsed.
                if path.startswith("/api/me/") and request.state.user is None:
                    response = JSONResponse({"detail": NOT_SIGNED_IN}, status_code=401)
        if response is None:
            try:
                response = await call_next(request)
            except Exception as e:
                # Anything a route did not handle. Caught HERE so the answer
                # still gets the security headers below: the server's built-in
                # fallback reply is written outside this function and carried
                # none of them. The client learns nothing about the cause. The
                # log gets the exception TYPE and the code path, never the
                # message: messages can quote user input (a pasted number, a name).
                logging.getLogger("prepgap").error(
                    "Unhandled %s in %s %s\n%s", type(e).__name__, request.method, path,
                    "".join(traceback.format_tb(e.__traceback__)))
                response = JSONResponse({"detail": SERVER_ERROR}, status_code=500)
        for name, value in security_headers(production, is_api).items():
            response.headers[name] = value
        return response

    # Added after `guard`, so it wraps it: the size check runs before anything else.
    app.add_middleware(BodyLimit, production=production)

    @app.exception_handler(RequestValidationError)
    def invalid_body(request: Request, exc: RequestValidationError):
        # FastAPI's own 422 reply repeats the rejected input ("input": ...).
        # For {"password": "..."} with the username missing, that sent the
        # password straight back; and a NaN in the body crashed the reply
        # itself (NaN is not valid JSON) into a bare 500. Where and what is
        # enough for the page; the input stays out.
        detail = [{"loc": [part for part in err.get("loc", ()) if isinstance(part, (str, int))],
                   "msg": str(err.get("msg", "")), "type": str(err.get("type", ""))}
                  for err in exc.errors()]
        return JSONResponse({"detail": detail}, status_code=422)

    @app.exception_handler(db.Unavailable)
    def db_down(request: Request, exc):
        # 503 = "try again later", with a sentence the page can show. A hosted
        # database that was asleep answers again within seconds. No detail
        # about the failure leaves the server.
        return JSONResponse({"detail": DB_DOWN}, status_code=503, headers={"Retry-After": "5"})

    @app.get("/healthz", include_in_schema=False)
    def healthz():
        """For the host's health check: is the process up AND can it reach its
        database? Public on purpose (the host has no session), so it says
        nothing but yes or no: no version, no counts, no error text."""
        try:
            ok = store.ping()
        except Exception:
            logging.getLogger("prepgap").warning("Health check: the database did not answer.")
            ok = False
        return JSONResponse({"ok": ok}, status_code=200 if ok else 503, headers={"Cache-Control": "no-store"})

    def require_user(request: Request) -> dict:
        user = getattr(request.state, "user", None)
        if user is None:
            raise HTTPException(401, NOT_SIGNED_IN)
        return user

    def user_key(account: dict = Depends(require_user)) -> str:
        """THE one way a data route learns whose data to touch: the account id
        of the session, as the string the Store keys rows by."""
        return str(account["id"])

    def public(account: dict) -> dict:
        # What the page may know about the account. Never the hash.
        return {"username": account["username"], "has_password": account["password_hash"] is not None,
                "avatar": store.get_avatar(str(account["id"]))}

    def set_cookie(response: Response, token: str) -> None:
        response.set_cookie(
            cookie_name, token, max_age=auth.SESSION_SECONDS, path="/",
            httponly=True,        # page scripts cannot read it, so an XSS bug cannot steal the session
            samesite="lax",       # not sent on cross-site POSTs (see csrf_problem)
            secure=production)    # HTTPS only in production; off for http://localhost development

    def clear_cookie(response: Response) -> None:
        response.delete_cookie(cookie_name, path="/", httponly=True, samesite="lax", secure=production)

    def start_session(request: Request, response: Response, user_id: int) -> None:
        # Always a NEW token at sign-in, and the old one (if any) is dropped.
        # Reusing a token that existed before login would let someone who
        # planted it in the victim's browser share the session ("fixation").
        old = request.cookies.get(cookie_name)
        if old:
            store.delete_session(auth.token_hash(old))
        token = auth.new_session_token()
        t = auth.now()
        store.create_session(auth.token_hash(token), user_id, t, t + auth.SESSION_SECONDS,
                             keep=auth.MAX_SESSIONS_PER_USER)
        set_cookie(response, token)

    def client_ip(request: Request) -> str:
        # The socket's peer address. Outside production X-Forwarded-For is NOT
        # read at all: any client can write that header and pick a new
        # "address" for every attempt. In production the peer is the host's
        # proxy, so the address comes from the part of the header that the
        # proxy itself wrote (config.client_address), never from the part a
        # client can write.
        peer = request.client.host if request.client else "unknown"
        if not production:
            return peer
        if ip_header:
            found = config.header_address(request.headers.getlist(ip_header))
            if found:
                return found
        return config.client_address(request.headers.getlist("x-forwarded-for"), peer, proxy_hops)

    def reserve(wanted: list[tuple[str, int, int]], t: int) -> None:
        """Count this attempt under every (key, limit, window), or answer 429.

        Called BEFORE the expensive step (a hash, a call to a provider). The
        check and the record are one transaction (Store.reserve_events), so
        parallel requests cannot all read the same old count."""
        blocked = store.reserve_events(wanted, t)
        if blocked:
            window, oldest = blocked
            wait = max(1, oldest + window - t)
            raise HTTPException(429, f"Too many attempts. Try again in {_count(-(-wait // 60), 'minute', 'minutes')}.",
                                headers={"Retry-After": str(wait)})

    def busy(keys: list[str], t: int) -> HTTPException:
        # The hash queue is full (auth.Busy): nothing was checked, so the
        # attempt is un-counted, and the client is told to come back shortly.
        store.release_events(keys, t)
        return HTTPException(503, BUSY, headers={"Retry-After": "3"})

    # --- accounts ---------------------------------------------------------------
    # Plain `def` endpoints: FastAPI runs them on a worker thread, so the
    # deliberately slow password hash (about 0.1-0.3 s) never blocks the event loop.
    @app.post("/api/auth/signup", status_code=201)
    def signup(body: CredentialsIn, request: Request, response: Response):
        username = auth.normalise_username(body.username)
        if not auth.valid_username(username):
            raise HTTPException(422, auth.USERNAME_RULE)
        if not auth.valid_password(body.password):
            raise HTTPException(422, auth.PASSWORD_RULE)
        t = auth.now()
        ip_key = f"signup-ip:{client_ip(request)}"
        # Reserved before the name check and the hash. Every attempt that gets
        # this far counts, also one that ends in "taken" below: that is what
        # limits testing usernames in bulk through this form.
        reserve([(ip_key, auth.MAX_SIGNUPS_PER_IP, auth.SIGNUP_WINDOW)], t)
        # This answer DOES reveal that a username exists. Accepted: a signup
        # form cannot hide it without email ("check your inbox" is the usual
        # trick), usernames here are public-style handles and not secrets, and
        # telling the person clearly beats a vague failure. The login form
        # stays generic, and the signup limit above slows bulk enumeration.
        taken = HTTPException(409, "That username is taken. Choose another.")
        if store.get_user_by_name(username):
            raise taken                          # checked first so a taken name costs no hash
        try:
            password_hash = auth.hash_password(body.password)
        except auth.Busy:
            raise busy([ip_key], t) from None
        user_id = store.create_user(username, password_hash)
        if user_id is None:
            raise taken                          # lost a race for the name: the UNIQUE constraint decided
        start_session(request, response, user_id)
        return {"user": {"username": username, "has_password": True, "avatar": None}}

    @app.post("/api/auth/login")
    def login(body: CredentialsIn, request: Request, response: Response):
        username = auth.normalise_username(body.username)
        t = auth.now()
        # The import's daily cap counts events up to a day old, so those stay longer.
        store.purge_expired(t, t - max(auth.THROTTLE_WINDOW, auth.SIGNUP_WINDOW), slow=("lc-day:", t - LC_DAY))
        ip = client_ip(request)
        ip_key = f"login-ip:{ip}"
        # Three kinds of counter, all taken together BEFORE the password is
        # looked at. While any is full even the right password gets 429, so
        # the lock leaks nothing about guesses.
        #   tries      every attempt from this address, right or wrong
        #   failures   from this address, for any username (password spraying)
        #   failures   for this username: from this address (the lock a person
        #              meets after five wrong tries) and from all addresses
        #              together (the backstop; see auth.MAX_FAILS_PER_USER_ANY_ADDRESS)
        # The failure slots are RESERVED now and given back on success. Counting
        # only after the 0.2 s hash let a parallel burst try 44 passwords
        # against a limit of 5: every request in the burst read the old count.
        # Known cost: a login still being hashed holds its failure slots, so more
        # than five SIMULTANEOUS logins to one account from one address see 429.
        wanted = [(f"login-try-ip:{ip}", auth.MAX_LOGINS_PER_IP, auth.THROTTLE_WINDOW),
                  (ip_key, auth.MAX_FAILS_PER_IP, auth.THROTTLE_WINDOW)]
        # Only well-formed usernames get a counter, so the key cannot be a
        # megabyte of junk. A malformed one still fails below like any other.
        # The counters exist whether or not the account does, so the 429
        # itself does not reveal which names are real.
        named = auth.valid_username(username)
        pair_key, name_key = f"login-pair:{username}|{ip}", f"login-user:{username}"
        if named:
            wanted += [(pair_key, auth.MAX_FAILS_PER_USER, auth.THROTTLE_WINDOW),
                       (name_key, auth.MAX_FAILS_PER_USER_ANY_ADDRESS, auth.THROTTLE_WINDOW)]
        reserve(wanted, t)
        account = store.get_user_by_name(username) if named else None
        try:
            # verify_password always spends one full hash, user or no user (see auth.py).
            ok = auth.verify_password(body.password, account["password_hash"] if account else None)
        except auth.Busy:
            raise busy([key for key, _, _ in wanted], t) from None
        if not ok:
            raise HTTPException(401, BAD_LOGIN)      # the reserved slots stay: they are the failure record
        # Correct password: this was not a failure. Give back exactly the two
        # shared slots this request took, and forget this address's earlier
        # wrong tries for the name. The "tries" slot stays.
        store.release_events([ip_key, name_key], t)
        store.clear_events(pair_key)
        start_session(request, response, account["id"])
        return {"user": public(account)}

    @app.post("/api/auth/logout")
    def logout(request: Request, response: Response):
        # Deleting the ROW is what ends the session; clearing the cookie only
        # tidies the browser. A copied token is useless once its row is gone.
        token = request.cookies.get(cookie_name)
        if token:
            store.delete_session(auth.token_hash(token))
        clear_cookie(response)
        return {"ok": True}

    @app.get("/api/auth/me")
    def me(request: Request):
        # "Is anyone signed in?" is a question, not a protected resource: with
        # no valid session the answer is 200 and {"user": null}, so the page's
        # first request does not log an error in the browser console. Every
        # data route still answers 401 (require_user).
        account = getattr(request.state, "user", None)
        return {"user": public(account) if account is not None else None}

    @app.post("/api/auth/delete")
    def delete_account(body: DeleteIn, response: Response, account: dict = Depends(require_user)):
        if account["password_hash"] is None:
            # A provider-only account has no password to ask for. Typing the
            # username is NOT authentication (anyone at the open session can
            # read it off the page): it only makes deletion a deliberate act
            # and not a stray click. Sending the person through the provider
            # again would be the stronger check; that is not built.
            typed = auth.normalise_username(body.username or "")
            if not hmac.compare_digest(typed.encode("utf-8"), account["username"].encode("utf-8")):
                raise HTTPException(403, "That is not this account's username.")
        else:
            # The password is asked for again: a session left open on a shared
            # computer (or a stolen cookie) must not be enough to destroy the account.
            # Wrong guesses are limited like logins, but under a key of their own
            # that only this account's sessions can advance. Sharing the login
            # counter meant a stranger who failed five logins for this
            # username also blocked the owner from deleting the account.
            if body.password is None:
                raise HTTPException(422, "Enter your password to confirm.")
            t = auth.now()
            key = f"delete-user:{account['id']}"
            reserve([(key, auth.MAX_FAILS_PER_USER, auth.THROTTLE_WINDOW)], t)
            try:
                ok = auth.verify_password(body.password, account["password_hash"])
            except auth.Busy:
                raise busy([key], t) from None
            if not ok:
                # 403, not 401: the session is valid, the confirmation is not. The
                # page treats 401 as "signed out" everywhere.
                raise HTTPException(403, "Wrong password.")
        store.delete_user(account["id"])   # all data rows, all sessions, identities, the user row
        clear_cookie(response)
        return {"deleted": True}

    # --- sign in with a provider (oauth.py explains the flow) ---------------------
    def providers_for(request: Request) -> dict[str, oauth.Provider]:
        # The Host header only CHOOSES between the two configured sets; it is
        # never copied into a callback address. A forged or unknown Host gets
        # the main set, whose callback is PREPGAP_BASE_URL.
        if alt_host and request.headers.get("host", "").lower() == alt_host:
            return alt_providers
        return providers

    def provider_or_404(name: str, request: Request) -> oauth.Provider:
        available = providers_for(request)
        if name not in available:
            # The same answer for "switched off" and "no such provider".
            raise HTTPException(404, "not configured")
        return available[name]

    def flow_cookie(response: Response, name: str, value: str) -> None:
        response.set_cookie(
            name, value, max_age=oauth.STATE_SECONDS,
            path="/",             # required by the __Host- prefix (see flow_cookies)
            httponly=True,
            # Lax, not Strict: the browser ARRIVES at the callback from the
            # provider's site, and a Strict cookie is not sent on that navigation.
            samesite="lax",
            secure=production)

    def auth_redirect(provider: str, error: str | None = None) -> RedirectResponse:
        # Both targets are fixed strings written here. Nothing from the request
        # (no "next=" or "return_to=" parameter) decides where the browser goes,
        # so this route cannot be used to bounce people to another site.
        # 303 = "now GET this other page".
        response = RedirectResponse("/" if error is None else f"/?auth_error={error}", status_code=303)
        # Single use: whatever happened, the state and verifier are gone, so
        # replaying the same callback URL finds no cookie to match.
        for name in flow_cookies(provider):
            response.delete_cookie(name, path="/", httponly=True, samesite="lax", secure=production)
        return response

    @app.get("/api/auth/providers")
    def auth_providers(request: Request):
        # Public: the sign-in view asks which buttons to show. Names only.
        available = providers_for(request)
        return {name: name in available for name in oauth.ENDPOINTS}

    # POST, not GET. As a GET link, ANY website could send a visitor here
    # (<a>, <img>, a redirect): the provider, already authorised, bounced the
    # browser straight back and the visitor's current session was replaced
    # without a single click inside this app. A POST goes through csrf_problem
    # like every other write, so only this app's own page can start a
    # sign-in. The page then navigates to the returned address itself.
    @app.post("/api/auth/{provider}/start")
    def oauth_start(provider: str, request: Request, response: Response):
        p = provider_or_404(provider, request)
        state_cookie, pkce_cookie = flow_cookies(provider)
        state = oauth.new_state()
        verifier = oauth.new_verifier() if p.endpoints.pkce else None
        flow_cookie(response, state_cookie, state)
        if verifier:
            flow_cookie(response, pkce_cookie, verifier)
        # The address is built from configuration only (oauth.authorize_url);
        # nothing in the request can change where the page is sent.
        return {"url": oauth.authorize_url(p, state, verifier)}

    # A plain `def` on purpose: the two calls to the provider block for up to a
    # few seconds, and FastAPI runs `def` routes on a worker thread, so the
    # event loop keeps serving everyone else meanwhile.
    @app.get("/api/auth/{provider}/callback")
    def oauth_callback(provider: str, request: Request):
        """The provider sent the browser back here.

        This GET creates a session, which breaks the rule "GET never changes
        anything" that csrf_problem relies on. It is safe for a different
        reason: nothing happens unless the `state` in the URL equals the cookie
        this same browser received at /start. A foreign page cannot read that
        cookie, and in production cannot set it either (flow_cookies explains
        the __Host- prefix and what remains open on http://localhost).
        """
        p = provider_or_404(provider, request)
        state_cookie, pkce_cookie = flow_cookies(provider)
        q = request.query_params
        t = auth.now()
        ip = client_ip(request)
        # State FIRST, before looking at anything else in the URL and before
        # anything is counted: a request that fails this check did not come
        # from a sign-in this browser started. It costs the server nothing
        # (no call to the provider), so it must not use up the budget below.
        # Counting it let any web page spend a visitor's whole budget with
        # 30 <img> tags and lock provider sign-in for their entire network.
        if not oauth.state_matches(request.cookies.get(state_cookie), q.get("state")):
            # A browser that is ALREADY signed in gets the app, not an error.
            # This is the same callback arriving a second time: the first one
            # signed the person in and used the state up, and a retry followed
            # (it happens when the host was asleep and the first answer was
            # slow). Nothing is done for this request either way: no call to
            # the provider, no new session, and the session it carries was
            # checked by the middleware like on any other page.
            signed_in = getattr(request.state, "user", None) is not None
            return auth_redirect(provider, None if signed_in else oauth.ERR_STATE)
        # From here on the request may make us call the provider: count it.
        if store.reserve_events([(f"oauth-ip:{ip}", oauth.MAX_CALLBACKS_PER_IP, auth.THROTTLE_WINDOW)], t):
            return auth_redirect(provider, oauth.ERR_LIMIT)
        if q.get("error"):
            # The provider's own error text is not shown or logged, only sorted
            # into "the person said no" and "anything else".
            return auth_redirect(provider, oauth.ERR_DENIED if q.get("error") == "access_denied" else oauth.ERR_FAILED)
        code = q.get("code")
        if not code or len(code) > 2048:
            return auth_redirect(provider, oauth.ERR_FAILED)
        try:
            token = oauth.exchange_code(p, code, request.cookies.get(pkce_cookie))
            subject, hint, picture = oauth.fetch_identity(p, token)
        except oauth.OAuthError as e:
            # OAuthError messages name the step only (see oauth.py): no code,
            # token or secret can reach this log line.
            logging.getLogger("prepgap.oauth").warning("Sign-in with %s failed: %s", provider, e)
            return auth_redirect(provider, oauth.ERR_FAILED)
        finally:
            # The access token was needed for one question. It is not stored,
            # not logged and not kept in a variable past this point.
            token = None
        user_id = store.identity_user(provider, subject)
        if user_id is None:
            # First sign-in: a new account. It counts toward the same
            # per-address limit as password signups, reserved before the row
            # is created (as in `signup`).
            if store.reserve_events([(f"signup-ip:{ip}", auth.MAX_SIGNUPS_PER_IP, auth.SIGNUP_WINDOW)], t):
                return auth_redirect(provider, oauth.ERR_LIMIT)
            for username in oauth.username_candidates(hint, provider):
                user_id = store.create_user_with_identity(provider, subject, username)
                if user_id is None:
                    # Either the name is taken (try the next one), or a parallel
                    # request just created this very identity (use it).
                    user_id = store.identity_user(provider, subject)
                if user_id is not None:
                    break
        # The picture is refreshed at every provider sign-in, so a changed or
        # removed one follows within one sign-in.
        store.set_avatar(str(user_id), picture)
        response = auth_redirect(provider)
        start_session(request, response, user_id)   # the same rotation as a password login
        return response

    def known(slug: str) -> dict:
        # A catalogue problem: the only kind that has hints.
        if slug not in by_slug:
            raise HTTPException(404, UNKNOWN_PROBLEM)
        return by_slug[slug]

    def trackable(slug: str) -> None:
        """Refuse a status for anything that is not a real, known problem:
        otherwise progress rows could be filled with arbitrary strings that
        no report ever shows. Known means: in the catalogue, or named by an
        answer from LeetCode that the server has cached (a topic's list, the
        daily problem). The slug is checked against the slug form BEFORE it
        is looked up, and a link is only ever built from a slug that passed
        both. The lookup is shared data: it says nothing about any user."""
        if slug in by_slug:
            return
        if not leetcode.valid_slug(slug) or meta(store.known_problems([slug]).get(slug)) is None:
            raise HTTPException(404, UNKNOWN_PROBLEM)

    def listed_view(slug: str, m: dict, prog: dict) -> dict:
        """A problem LeetCode named, in the shape of problem_view so the page
        can draw both alike. It has no hints: prepgap's hints exist for the
        catalogue only, and LeetCode's own are never asked for."""
        row = prog.get(slug, {})
        return {"slug": slug, "title": m["title"], "difficulty": m["difficulty"], "url": problem_url(slug),
                "status": row.get("status", "todo"), "max_hint": row.get("max_hint", 0) if slug in by_slug else 0,
                "hints": [], "number": m["number"], "tags": m["tags"], "paid_only": m["paid_only"],
                # True: prepgap has its own hints for it, under Practice.
                "in_catalogue": slug in by_slug}

    def problem_view(p: dict, prog: dict) -> dict:
        row = prog.get(p["slug"], {})
        max_hint = row.get("max_hint", 0)
        return {"slug": p["slug"], "title": p["title"], "difficulty": p["difficulty"],
                "url": problem_url(p["slug"]), "status": row.get("status", "todo"),
                "max_hint": max_hint,
                # Hints the user ALREADY revealed are sent back so a page reload
                # does not hide them. Unrevealed hints never leave the server
                # except through /hint, which is what makes the log trustworthy.
                "hints": p["hints"][:max_hint]}

    def goal_for(user: str) -> tuple[Profile, dict]:
        profile = profile_from_dict(store.get_profile(user) or {})
        return profile, build_goal(profile)

    # Each /static/ address in the page carries a fingerprint of the file's
    # content (?v=...). A CDN or browser that kept an old app.js under the
    # plain name would otherwise pair it with a new index.html and break the
    # page (seen behind Cloudflare on 2026-12-22). New content = new address.
    def stamp(match: re.Match) -> str:
        target = (STATIC / match.group(2)).resolve()
        if STATIC.resolve() not in target.parents or not target.is_file():
            return match.group(0)
        tag = hashlib.sha256(target.read_bytes()).hexdigest()[:12]
        return f'{match.group(1)}="/static/{match.group(2)}?v={tag}"'

    index_html = re.sub(r'(src|href)="/static/([A-Za-z0-9_./-]+)"', stamp,
                        (STATIC / "index.html").read_text(encoding="utf-8"))

    @app.get("/", include_in_schema=False)
    def index():
        # The page itself is always fetched fresh, so it names the current files.
        return HTMLResponse(index_html, headers={"Cache-Control": "no-cache"})

    # The page's script, stylesheet and one self-hosted font (with its licence
    # text). Everything under static/ is public by design: keep nothing else there.
    app.mount("/fonts", StaticFiles(directory=STATIC / "fonts"), name="fonts")
    app.mount("/static", StaticFiles(directory=STATIC), name="static")

    @app.get("/api/roles")
    def roles():
        # `topics` are the labels the presets know, so the page can show the
        # user which spellings will match a pasted Skills panel.
        return {"roles": sorted(PRESETS), "topics": known_topics()}

    @app.post("/api/me/profile")
    def save_profile(body: ProfileIn, user: str = Depends(user_key)):
        if body.role not in PRESETS:
            raise HTTPException(422, "That role type is not available. Choose one from the list.")
        if len(body.companies) > 20 or any(len(c) > 60 or len(ts) > 30 or any(len(t) > 60 for t in ts)
                                           for c, ts in body.companies.items()):
            raise HTTPException(422, "A goal can hold at most 20 companies, 30 topics for each, "
                                     "and 60 characters in a name.")
        # Unknown topics are allowed (LeetCode has more labels than our presets),
        # but a typo becomes a goal topic that no paste can ever match, ranked
        # and counted as missing. So the page asks first: it sends the
        # spellings already confirmed, and anything else unknown comes back
        # with the nearest known label, with nothing saved.
        # A name LeetCode has as a topic tag is known too ("Monotonic Stack"
        # once the server holds LeetCode's list), and is saved in LeetCode's
        # spelling so that the Skills panel's label matches it. Read from the
        # stored copy only: saving a goal sends LeetCode nothing. No weight
        # and no target of a preset topic changes through this.
        tags = tag_list()
        companies = {c: [t if is_known(t) else (tags.name(t) or t) for t in ts] for c, ts in body.companies.items()}
        unknown = sorted({" ".join(t.split()) for ts in companies.values() for t in ts
                          if t.strip() and not topic_known(t, tags)})
        if body.keep_unknown is not None:
            kept = {" ".join(k.split()).lower() for k in body.keep_unknown}
            ask = [t for t in unknown if t.lower() not in kept]
            if ask:
                return {"saved": False, "unknown_topics": unknown, "dropped_targets": [],
                        "confirm": [{"topic": t, "suggestion": suggest(t)} for t in ask]}
        dropped: list[str] = []

        def change(stored: dict) -> dict:
            # The form sends role, weeks and companies; targets the user
            # edited are stored in the same row and must survive this save.
            profile = Profile(role=body.role, weeks=body.weeks, companies=companies)
            base = base_goal(profile)
            kept = profile_from_dict(stored).targets
            # An edited target whose topic left the goal (another role, a
            # company topic removed) goes with it, and the reply says so.
            # Keeping it would leave a number the user can neither see nor
            # reset, waiting to come back with the topic.
            profile.targets = {t: n for t, n in kept.items() if t in base}
            dropped[:] = sorted(t for t in kept if t not in base)
            return profile_to_dict(profile)
        saved = store.update_profile(user, change)
        return {"saved": True, "profile": saved, "unknown_topics": unknown, "dropped_targets": dropped}

    @app.post("/api/me/targets")
    def set_target(body: TargetIn, user: str = Depends(user_key)):
        """Set the user's own target for ONE topic of their goal, or (target
        null, or the estimate typed back) return it to the estimate."""
        topic = canonical(body.topic)      # "dp" lands on "Dynamic Programming"
        out: dict = {}

        def change(stored: dict) -> dict:
            profile = profile_from_dict(stored)
            base = base_goal(profile)
            # "A topic of this user's goal" is the whole rule for what may be
            # stored: preset labels plus what they saved under a company.
            if topic not in base:
                raise HTTPException(422, "That topic is not in your goal. Add it under a company first, "
                                         "or choose another role.")
            estimate = base[topic][1]
            if body.target is None or body.target == estimate:
                profile.targets.pop(topic, None)
            else:
                if topic not in profile.targets and len(profile.targets) >= MAX_TARGET_OVERRIDES:
                    raise HTTPException(422, f"At most {MAX_TARGET_OVERRIDES} edited targets. Reset one first.")
                profile.targets[topic] = body.target
            out.update(topic=topic, target=profile.targets.get(topic, estimate), estimate=estimate,
                       edited=topic in profile.targets, targets=dict(profile.targets))
            return profile_to_dict(profile)
        store.update_profile(user, change)
        return out

    @app.post("/api/me/targets/reset")
    def reset_targets(body: TargetsResetIn, user: str = Depends(user_key)):
        """Every edited target back to its estimate."""
        was: list[str] = []

        def change(stored: dict) -> dict:
            profile = profile_from_dict(stored)
            was[:] = sorted(profile.targets)
            profile.targets = {}
            return profile_to_dict(profile)
        store.update_profile(user, change)
        return {"targets": {}, "reset": was}

    @app.post("/api/me/skills")
    def save_skills(body: SkillsIn, user: str = Depends(user_key)):
        solved = parse_skills(body.text)
        if not solved:
            # Storing an empty snapshot would silently turn every topic into a
            # 100% gap; better to tell the user the paste did not parse.
            raise HTTPException(422, "No topics were found in that paste. Each line should look like "
                                     "“Trie x2”. Copy the Skills panel from your LeetCode profile "
                                     "and paste it again.")
        if body.difficulty:
            difficulty = {k: body.difficulty.get(k, 0) for k in ("Easy", "Medium", "Hard")}
            if min(difficulty.values()) < 0:
                raise HTTPException(422, "Difficulty counts must be whole numbers, 0 or more.")
        else:
            difficulty = None
        return store_snapshot(user, solved, difficulty)

    def store_snapshot(user: str, solved: dict[str, int], given: dict | None, lc_username: str | None = None) -> dict:
        """Save a new skills snapshot and build the reply. THE one path for a
        paste and for an import, so history, the report and the export cannot
        tell them apart except by the note in lc_import."""
        solved = relabel(solved)     # LeetCode's newer topic names -> prepgap's labels
        if given:
            difficulty = given
        else:
            # Not given this time: carry the last saved split forward. Storing
            # None would silently switch the difficulty-mix insight off just
            # because the user re-pasted their topics with the boxes empty.
            difficulty = store.get_skills(user)[1]
        store.save_skills(user, solved, difficulty, lc_username)
        # Goal topics the paste does not mention are counted as 0. Returning
        # them makes a parse miss or a collapsed "Show more" visible at once.
        missing = sorted(t for t in goal_for(user)[1] if t not in solved)
        return {"parsed": len(solved), "solved": solved, "difficulty": difficulty,
                "difficulty_carried_forward": not given and difficulty is not None,
                "missing_goal_topics": missing}

    def lc_error(code: str, **extra) -> JSONResponse:
        status, sentence = LC_ERRORS[code]
        return JSONResponse({"detail": sentence, "code": code, **extra}, status_code=status)

    @app.post("/api/me/leetcode/import")
    def leetcode_import(body: LeetCodeImportIn, request: Request, user: str = Depends(user_key)):
        """Fetch the public skill counts of one LeetCode username and store
        them as a new snapshot, exactly as a paste would be stored.

        A plain `def`: FastAPI runs it on a worker thread, so the outbound
        call never blocks the event loop. It holds that thread for at most
        about leetcode.BUDGET seconds, however slowly LeetCode answers
        (leetcode.TIMEOUT alone bounds one step of the exchange, not the sum).
        The account comes from the session; the username in the body is a
        LEETCODE name and selects nothing in this app's database."""
        if not lc_import_on:
            return lc_error("not_available")
        name = body.username
        if not leetcode.valid_username(name):
            return lc_error("bad_username")     # no request was made, so no limit is touched
        t = auth.now()
        # Order = which sentence is given when several are full: the account's
        # own limits first, since those are the ones the person can act on.
        wanted = [("cooldown", f"lc-user:{user}", 1, LC_COOLDOWN),
                  ("daily", f"lc-day:{user}", LC_MAX_PER_DAY, LC_DAY),
                  ("address", f"lc-ip:{client_ip(request)}", LC_MAX_PER_IP, auth.THROTTLE_WINDOW),
                  ("global", "lc-global", LC_MAX_GLOBAL, LC_GLOBAL_WINDOW)]
        if store.reserve_events([w[1:] for w in wanted], t):
            # Nothing was recorded. Which limit it was is read again here, only
            # to choose the sentence; the decision itself was the transaction above.
            for kind, key, limit, window in wanted:
                count, oldest = store.count_events(key, t - window)
                if count >= limit:
                    wait = max(1, (oldest if oldest is not None else t) + window - t)
                    return JSONResponse({"detail": LC_LIMITED[kind], "code": "limited", "limit": kind,
                                         "retry_after": wait},
                                        status_code=429, headers={"Retry-After": str(wait)})
            # The slot freed up between the two reads: say "a moment", honestly.
            return JSONResponse({"detail": LC_LIMITED["cooldown"], "code": "limited", "limit": "cooldown",
                                 "retry_after": 1}, status_code=429, headers={"Retry-After": "1"})
        try:
            found = leetcode.fetch_skills(name)
        except leetcode.LeetCodeError as e:
            # The class name only: the message is short and fixed, but the log
            # needs no more than which of the five it was.
            logging.getLogger("prepgap").warning("LeetCode import failed: %s", type(e).__name__)
            if isinstance(e, leetcode.UnknownUser):
                # Only the cooldown, and only this answer (see LC_COOLDOWN):
                # the corrected name can be tried at once.
                store.release_events([f"lc-user:{user}"], t)
            return lc_error(e.code if e.code in LC_ERRORS else "unexpected")
        if not found["skills"]:
            # As for an empty paste: an empty snapshot would hide the difference
            # between "nothing solved" and "nothing known".
            return lc_error("no_topics")
        saved = store_snapshot(user, found["skills"], found["difficulty"], lc_username=name)
        return {**saved, "source": "leetcode-import", "username": name, "topics": len(found["skills"]),
                "recent": mark_recent(user, found["recent"])}

    def mark_recent(user: str, recent: list[dict] | None) -> dict:
        """Mark as solved the known problems among the recent accepted
        submissions that came with an import, and say what was done.

        {"status", "detail", "listed", "known", "marked": [{"slug", "title",
        "url", "was"}]}; "was" is the status the problem had here before the
        mark ("todo", "attempting" or null for none), which is what an Undo
        puts back. `status` is "dropped" (that part of the answer was
        malformed and left out), "empty" (LeetCode listed none, which is also
        what a hidden list looks like), "marked" or "nothing_new". Only
        `marked` problems changed; the page offers Undo for each through
        POST /api/me/progress. Store.mark_solved_from_import
        holds the rule for what is marked and what is left alone."""
        def said(status: str, **more) -> dict:
            return {"status": status, "detail": LC_RECENT[status], "listed": 0, "known": 0, "marked": [], **more}
        if recent is None:
            return said("dropped")
        if not recent:
            return said("empty")
        accepted: dict[str, int] = {}
        for row in recent:                   # a problem accepted twice: the later time counts
            accepted[row["slug"]] = max(row["timestamp"], accepted.get(row["slug"], 0))
        # Titles come from what prepgap holds for the slug, not from this answer.
        titles = {s: by_slug[s]["title"] for s in accepted if s in by_slug}
        for slug, data in store.known_problems(s for s in accepted if s not in by_slug).items():
            m = meta(data)
            if m is not None:
                titles[slug] = m["title"]
        marked = store.mark_solved_from_import(user, {s: accepted[s] for s in titles}) if titles else {}
        return said("marked" if marked else "nothing_new", listed=len(recent), known=len(titles),
                    marked=[{"slug": s, "title": titles[s], "url": problem_url(s), "was": was}
                            for s, was in marked.items()])

    def list_error(code: str) -> JSONResponse:
        status, sentence = LC_LIST_ERRORS[code]
        return JSONResponse({"detail": sentence, "code": code}, status_code=status)

    def list_unavailable() -> dict:
        return {"available": False, "code": "unavailable", "detail": LC_LIST_UNAVAILABLE}

    # The two routes below are GETs that can make the SERVER ask LeetCode, but
    # only for a shared item whose copy is old, at most once for everybody
    # (lccache.py). They change nothing that belongs to a user, so the rule
    # "a GET never changes anything of yours" (csrf_problem) still holds: a
    # foreign page that sent a visitor here could at most cause the renewal
    # that the next ordinary view would have caused anyway.
    # Plain `def`: a renewal blocks for up to leetcode.BUDGET seconds and
    # FastAPI runs these on a worker thread.
    @app.get("/api/me/leetcode/daily")
    def leetcode_daily(user: str = Depends(user_key)):
        """Today's daily problem as LeetCode names it, from the shared copy,
        with what it means for THIS user: their status for it, and which of
        its topics are in their goal and still under target.

        LeetCode's day is the UTC day. A copy that names another day is
        stale whatever its age; it is still sent, marked "stale": true with
        its own date, so the page can hide it or say which day it was."""
        if not lc_import_on:
            return list_error("not_available")
        item = cache.get("daily", daily_item,
                         lambda payload, fetched, now: isinstance(payload, dict) and payload.get("date") == utc_day(now),
                         # An answer about one UTC day does not hold back the question about the next.
                         recheck=LC_DAILY_RECHECK, recheck_by=(auth.now() // 86400 + 1) * 86400,
                         problems=lambda payload: {payload["slug"]: payload["problem"]})
        payload = item.payload if isinstance(item.payload, dict) else {}
        slug, m, day = payload.get("slug"), meta(payload.get("problem")), payload.get("date")
        if m is None or not leetcode.valid_slug(slug) or not isinstance(day, str):
            return list_unavailable()
        profile, goal = goal_for(user)
        solved, _ = store.get_skills(user)
        rows = {r["topic"]: r for r in gaps(solved, goal)}
        in_goal = [t for t in m["tags"] if t in rows]
        return {"available": True, "date": day, "stale": item.stale, "fetched": utc_time(item.fetched),
                "problem": listed_view(slug, m, store.progress(user)),
                "goal": {
                    # Without saved counts every gap is 100%, which is not a
                    # finding: the page then names the goal topics only.
                    "has_skills": bool(solved),
                    "in_goal": in_goal,
                    "under_target": [{"topic": t, "solved": rows[t]["solved"], "target": rows[t]["target"],
                                      "in_paste": rows[t]["in_paste"]}
                                     for t in in_goal if rows[t]["priority"] > 0] if solved else []},
                "provisional": True}

    @app.get("/api/me/leetcode/problems")
    def leetcode_problems(request: Request, user: str = Depends(user_key)):
        """Up to LC_TOPIC_SHOWN problems of one topic, from the shared copy
        of that topic's list, with this user's status for each.

        ?topic= is a tag's name, a short name ("dp") or its slug, and must
        resolve to a tag of the known list: nothing else is ever sent on, and
        what is sent is the slug from that list, never the typed text.
        ?difficulty=Easy|Medium|Hard narrows what is SHOWN from the stored
        list; it is not sent to LeetCode. The parameters are read by hand so
        that every wrong value gets a fixed answer that repeats no input."""
        if not lc_import_on:
            return list_error("not_available")
        query = request.query_params
        level = query.get("difficulty")
        if level is not None and level not in DIFFICULTIES:
            return list_error("bad_difficulty")
        tag = tag_list(renew=True).resolve(query.get("topic"))
        if tag is None:
            return list_error("unknown_topic")
        item = cache.get("problems:" + tag["slug"], lambda: topic_item(tag["slug"]), younger_than(LC_TOPIC_AGE),
                         problems=lambda payload: {p["slug"]: {k: v for k, v in p.items() if k != "slug"}
                                                   for p in payload["problems"]})
        payload = item.payload if isinstance(item.payload, dict) else None
        if payload is None or not isinstance(payload.get("problems"), list):
            return list_unavailable()
        prog = store.progress(user)
        held = [(p.get("slug"), meta(p)) for p in payload["problems"] if isinstance(p, dict)]
        held = [(slug, m) for slug, m in held if m is not None and leetcode.valid_slug(slug) and not m["paid_only"]]
        fits = [(slug, m) for slug, m in held if level is None or m["difficulty"] == level]
        total = payload.get("total")
        return {"available": True,
                "topic": {"name": tag["name"], "slug": tag["slug"], "url": leetcode_topic_url(tag["name"], tag["slug"])},
                "difficulty": level, "stale": item.stale, "fetched": utc_time(item.fetched),
                # How many problems LeetCode counts under the tag (paid ones
                # included), how many free ones of the first
                # leetcode.PROBLEMS_LIMIT the server holds, and how many of
                # those fit the difficulty asked for. The page can say "20 of
                # 37 held, 61 on LeetCode" and link out for the rest.
                "total": total if isinstance(total, int) and not isinstance(total, bool) else None,
                "held": len(held), "matching": len(fits), "limit": LC_TOPIC_SHOWN,
                "problems": [listed_view(slug, m, prog) for slug, m in fits[:LC_TOPIC_SHOWN]]}

    @app.get("/api/me/report")
    def report(user: str = Depends(user_key)):
        profile, goal = goal_for(user)
        solved, difficulty = store.get_skills(user)
        prog = store.progress(user)
        rows = gaps(solved, goal)
        # Mark the targets the user set themselves, next to the estimate each
        # replaced. Added here, not in report.gaps: the scoring only needs the
        # goal, and the CLI has no edited targets.
        estimates = base_goal(profile)
        tags = tag_list()       # the stored copy or the seed: building a report sends LeetCode nothing
        for r in rows:
            r["estimate"] = estimates[r["topic"]][1]
            r["edited"] = r["topic"] in profile.targets
            # A label that neither a preset nor LeetCode's tag list knows: the
            # user typed it under a company. The page marks it and builds no
            # LeetCode link for it (the tag page of a made-up name does not exist).
            r["custom"] = not topic_known(r["topic"], tags)
            # The topic's page on LeetCode, with the slug LeetCode's tag list
            # has for the name when it has one, so that the gap table links
            # where the practice list does. None for a typed topic.
            r["topic_url"] = None if r["custom"] else topic_link(r["topic"], tags)
        done = {s for s, r in prog.items() if r["status"] == "solved"}
        # Solved problems that are not in the catalogue: ones LeetCode named
        # in a cached list (the problems of a topic, the daily problem). Their
        # titles come from the shared table; a slug it does not hold is not shown.
        beyond = {slug: m for slug, m in ((slug, meta(data)) for slug, data in store.known_problems(
            s for s in done if s not in by_slug and leetcode.valid_slug(s)).items()) if m is not None}
        marks = store.import_marks(user)

        def solved_view(slug: str) -> dict:
            view = ({**problem_view(by_slug[slug], prog), "in_catalogue": True} if slug in by_slug
                    else listed_view(slug, beyond[slug], prog))
            # True while this "solved" is the doing of an import (the recent
            # accepted submissions LeetCode listed) and the user has not
            # changed it since.
            view["marked_by_import"] = slug in marks
            return view
        practice = []
        shown = set(done)  # also skip problems already listed under an earlier topic:
        # one problem often carries several of the top-gap tags.
        # practice_topics drops topics whose target is met and lists only one
        # topic from each hand-chosen overlap group (see report.OVERLAP_GROUPS).
        for entry in practice_topics(rows, TOP_GAPS) if solved else []:
            r = entry["row"]
            picks = problems_for(r["topic"], shown, PER_TOPIC, solved.get(r["topic"], 0), catalog=catalog)
            shown |= {p["slug"] for p in picks}
            practice.append({"topic": r["topic"], "custom": r["custom"],
                             "topic_url": None if r["custom"] else topic_link(r["topic"], tags),
                             "also_counts_toward": entry["also"],
                             # Problems of this topic the user marked solved HERE. They
                             # leave `problems` (see solved_here), so without this count
                             # the page's progress ring could never show a solved arc.
                             "solved_here_count": sum(1 for s in done if s in by_slug and (
                                 by_slug[s]["primary"] == r["topic"] or r["topic"] in by_slug[s]["topics"]))
                             + sum(1 for m in beyond.values() if r["topic"] in m["tags"]),
                             "problems": [problem_view(p, prog) for p in picks]})
        # Whether the counts on screen came from an import and not from a paste:
        # the insight about absent topics is worded for the one or the other.
        lc_last = store.get_lc_import(user)
        imported = bool(lc_last and lc_last["current"]) and solved != example_solved
        return {
            "profile": profile_to_dict(profile),
            # Without a paste every gap is 100%, which is not a finding. The
            # flag lets the page show "paste first" instead of a fake ranking.
            "has_skills": bool(solved),
            "difficulty": difficulty,   # so the page can refill the three boxes after a reload
            # When the paste behind this report was saved (UTC), so the page can
            # date it and say when it is getting old. null without a paste.
            "skills_saved": store.skills_saved_at(user) if solved else None,
            # True when the saved counts are exactly the page's example data.
            "example_data": bool(solved) and solved == example_solved,
            "gaps": rows,
            "edited_targets": sum(1 for r in rows if r["edited"]),
            "target_limits": {"min": TARGET_MIN, "max": TARGET_MAX},   # PROVISIONAL bounds, see goals.py
            "missing_goal_topics": sorted(r["topic"] for r in rows if not r["in_paste"]) if solved else [],
            # Pasted topics the goal does not ask for, largest first, so the page
            # can draw where the effort went from real counts. These are
            # TAG-COUNTS (one problem carries several tags), not problems.
            "off_goal": [{"topic": t, "solved": n} for t, n in off_goal(solved, goal)],
            "insights": insights(solved, goal, difficulty, prog, catalog, imported=imported) if solved else [],
            "practice": practice,
            # Solved problems drop out of `practice`; list them separately so a
            # mis-click can be undone and the user sees what they tracked.
            "solved_here": [solved_view(s) for s in sorted(done) if s in by_slug or s in beyond],
            "cf_handle": store.get_cf_handle(user),
            # The last finished Codeforces sync and when it ran, or null. It is
            # a stored copy: nothing is asked of Codeforces to build a report.
            "cf_sync": store.get_cf_sync(user),
            # Whether the import by LeetCode username is on (the page hides it
            # when not), and the last import of this account: {"username",
            # "imported", "current"} or null. `current` is true while the
            # newest snapshot is the one that import stored.
            "leetcode_import": {"enabled": lc_import_on, "last": lc_last},
            # The names of LeetCode's topic tags the goal form recognises
            # beyond the preset labels, so that the page can SHOW them (the
            # form says they are recognised). Empty until the server holds
            # LeetCode's own list: the shipped seed adds no name. Read from
            # the stored copy; LeetCode is not asked.
            "lc_topic_names": [n for n in tags.names() if not is_known(n)] if tags.from_leetcode else [],
            "provisional": True,
        }

    @app.get("/api/me/history")
    def history(user: str = Depends(user_key)):
        # Every saved paste, one point per UTC day, scored against the goal as
        # it is NOW (edited targets included). Nothing in the request names a
        # user, and no upstream call is made: at most MAX_SNAPSHOTS rows.
        return {**timeline(store.skills_history(user), goal_for(user)[1]),
                "max_snapshots": MAX_SNAPSHOTS, "provisional": True}

    @app.get("/api/me/export")
    def export(account: dict = Depends(require_user)):
        """Everything this account stored, as a file to keep. The account
        comes from the session like on every /api/me/ route; nothing in the
        request can name another one. A GET that changes nothing.

        Content-Disposition makes a browser save it instead of showing it; the
        guard adds Cache-Control: no-store, as for every /api/ answer. The file
        name is fixed text and a date: no user text goes into a header."""
        data = store.export_user(account["id"])
        day = datetime.now(timezone.utc).date().isoformat()
        body = {"format": "prepgap-export", "version": 1,
                "exported": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "note": "Everything prepgap stores for this account. Targets and weights are estimates. "
                        "Not included: the password (only a hash is stored), sign-in sessions, "
                        "and the provider's id for a Google or GitHub sign-in.",
                "account": data["account"], **data["tables"]}
        return JSONResponse(body, headers={"Content-Disposition": f'attachment; filename="prepgap-export-{day}.json"'})

    @app.post("/api/me/progress")
    def set_progress(body: ProgressIn, user: str = Depends(user_key)):
        """The user's own status for one problem. Also the Undo of a mark an
        import made: any status set here replaces it and removes the note
        that the import set it (Store.set_progress)."""
        trackable(body.slug)
        if body.status not in STATUSES:
            raise HTTPException(422, "That status is not valid. Choose To do, Attempting or Solved.")
        store.set_progress(user, body.slug, body.status)
        return {"slug": body.slug, "status": body.status}

    @app.post("/api/me/hint")
    def reveal_hint(body: HintIn, user: str = Depends(user_key)):
        p = known(body.slug)
        if body.level not in (1, 2, 3):
            raise HTTPException(422, "A problem has hints 1, 2 and 3 only.")
        row = store.progress(user).get(body.slug, {})
        seen = row.get("max_hint", 0)
        if body.level > seen + 1:
            # The ladder must be climbed in order: hint 3 is close to the
            # solution, and jumping to it would also make "deepest hint used"
            # meaningless as a measure of how much help was needed.
            raise HTTPException(409, f"Open hint {seen + 1} first.")
        if body.level > seen:
            # Log only a NEW level. Re-reading an old hint changes nothing that
            # is measured (max level per problem), and not logging it bounds
            # the table at 3 rows per problem per user.
            store.log_hint(user, body.slug, body.level)
        if row.get("status", "todo") == "todo":
            # Asking for a hint means working on it. Written as a real status
            # (not just implied) so an explicit "todo" set earlier does not
            # come back after a reload while the page shows "Attempting".
            store.set_progress(user, body.slug, "attempting")
        return {"slug": body.slug, "level": body.level, "hint": p["hints"][body.level - 1]}

    @app.post("/api/me/codeforces")
    def codeforces(body: CodeforcesIn, request: Request, user: str = Depends(user_key)):
        # A plain `def` endpoint: FastAPI runs it in a worker thread, so the
        # deliberate sleeps below do not freeze other requests.
        handle = body.handle.strip()
        if not _HANDLE.fullmatch(handle):
            raise HTTPException(422, "Enter a Codeforces handle: 3 to 24 letters, digits, dots, hyphens or underscores.")
        now = time.monotonic()
        last = cf_last.get(user)
        if last is not None and now - last < CF_COOLDOWN:
            raise HTTPException(429, CF_ASKED + " Try again in "
                                         f"{_count(int(CF_COOLDOWN - (now - last)) + 1, 'second', 'seconds')}.")
        # One upstream slot (see cf_busy above). A caller WAITS briefly for it
        # instead of failing at once: a sync takes 2-8 s, so honest people
        # queue behind each other and all get an answer. Only CF_WAITERS may
        # wait at a time, because each waiter holds a worker thread.
        if not cf_waiting.acquire(blocking=False):
            raise HTTPException(429, "Codeforces syncs are queued up. Try again in a few seconds.")
        try:
            got = cf_busy.acquire(timeout=CF_WAIT)
        finally:
            cf_waiting.release()
        if not got:
            raise HTTPException(429, "Another Codeforces sync is running. Try again in a few seconds.")
        try:
            now = time.monotonic()
            last = cf_last.get(user)
            if last is not None and now - last < CF_COOLDOWN:   # again: this account may have synced while we waited
                raise HTTPException(429, CF_ASKED + " Try again in "
                                         f"{_count(int(CF_COOLDOWN - (now - last)) + 1, 'second', 'seconds')}.")
            # Per ADDRESS, across accounts (see CF_MAX_PER_IP), counted in the
            # database so that making a new account does not reset it.
            reserve([(f"cf-ip:{client_ip(request)}", CF_MAX_PER_IP, auth.THROTTLE_WINDOW)], auth.now())
            cf_last[user] = now   # set before the calls: a failed attempt still used the upstream API
            if len(cf_last) > 10_000:   # accounts are free to create; do not let this dict grow forever
                cache = (user, now)
                cf_last.clear()
                cf_last[cache[0]] = cache[1]
            subs = cf.fetch_status(handle)
            level = cf.level(subs)
            # rank_weak, not the raw-rate baseline: it needs 8+ attempted
            # problems, ignores tags solved 100%, and ranks by an upper bound
            # so a 0-of-3 tag cannot outrank a 40-of-110 one.
            weak = cf.rank_weak(cf.tag_stats(subs))[:CF_WEAK_SHOWN]
            exclude = cf.solved_keys(subs)
            suggestions = []
            if weak:
                # Band: from the median rating of solved problems to 200 above
                # it, so the picks stretch a little. PROVISIONAL choice.
                for w in weak:
                    suggestions.append({"for": w["tag"], "cf_tag": w["tag"], "basis": "weak-tag",
                                        "lo": level, "hi": level + 200,
                                        "problems": cf.suggest_tag(w["tag"], level, level + 200, 3, exclude)})
            else:
                # No tag qualifies as weak: fall back to the user's top
                # LeetCode gaps at the entry band. Topics without a CF tag and
                # topics whose target is met are skipped. cf_tag is returned so
                # the page can show which (approximate) tag was really queried.
                solved, _ = store.get_skills(user)
                topics = [r["topic"] for r in gaps(solved, goal_for(user)[1])
                          if r["priority"] > 0 and r["topic"] in cf.TAG_MAP] if solved else []
                seen_tags = set()
                for topic in topics:
                    tag = cf.TAG_MAP[topic]
                    if tag in seen_tags:
                        continue  # Hash Table / Stack / Heap all map to "data structures": ask once
                    seen_tags.add(tag)
                    suggestions.append({"for": topic, "cf_tag": tag, "basis": "gap-topic", "lo": 800, "hi": 1200,
                                        "problems": cf.suggest(topic, 800, 1200, 3, exclude)})
                    if len(suggestions) == CF_WEAK_SHOWN:
                        break
        except (OSError, RuntimeError, ValueError, KeyError, TypeError, AttributeError) as e:
            # OSError covers URLError/HTTPError/timeouts; RuntimeError is the
            # API's own status=FAILED; the rest are an unexpected body shape.
            # 502 = "the upstream service failed", so the page can say whose fault it is.
            # The exception text ("<urlopen error ...>") is for the log, not the page. One case
            # is worth its own sentence: Codeforces answers an unknown handle with HTTP 400.
            # (Its API can also say so in a FAILED body: "handle: User with handle x not found".)
            unknown = ((isinstance(e, urllib.error.HTTPError) and e.code == 400)
                       or (isinstance(e, RuntimeError) and "not found" in str(e).lower()))
            # The type only: the text can hold the handle, which is the user's own input.
            logging.getLogger("prepgap").warning("Codeforces sync failed: %s", type(e).__name__)
            raise HTTPException(502, CF_UNKNOWN_HANDLE if unknown else CF_FAILED) from e
        finally:
            cf_busy.release()
        result = {"handle": handle, "level": level, "weak_tags": weak, "suggestions": suggestions,
                  "min_attempted": cf.RANK_MIN_ATTEMPTED,
                  "note": "Tags are ranked by a cautious estimate of your solve rate: the highest rate "
                          "that still fits your results (the top of a 95% interval). So a tag with only a "
                          "few failed attempts is not called weak. Two limits: harder problems lower the "
                          "rate whatever the tag, and this ranking has not been checked against real results."}
        # Saved only after a successful sync, handle and result together. The
        # result is kept so a reload shows it again: a new sync costs about 8
        # seconds and is allowed once a minute. It is the user's own public
        # Codeforces data and goes with the account (store.USER_TABLES).
        synced = store.save_cf_sync(user, handle, result)
        return {**result, "synced": synced}

    return app
