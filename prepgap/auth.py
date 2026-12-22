"""Accounts: password hashing, session tokens and the rules around them.

This module holds no HTTP and no SQL. It is plain functions that web.py calls
and that tests can call directly. The storage side (users, sessions and the
login-attempt log) lives in store.py.

The account model, in one paragraph: a username and a password, nothing else.
There is NO email address, so there is NO password reset: a forgotten password
means a lost account. That is a deliberate limit of a learning project (no
mail server, no personal data beyond a chosen name), and the page says so next
to the sign-up form.
"""
import base64
import hashlib
import hmac
import os
import re
import secrets
import threading
import time

# --- input rules --------------------------------------------------------------
# Usernames are stored lowercased so "Asha" and "asha" cannot be two accounts
# that people confuse with each other.
USERNAME_RE = re.compile(r"[a-z0-9_-]{3,32}")
USERNAME_RULE = "Username must be 3 to 32 characters: a-z, 0-9, _ or -."
# Length is the only password rule. Composition rules ("one digit, one symbol")
# push people toward predictable patterns; NIST SP 800-63B advises against them.
PASSWORD_MIN = 10
# An upper bound, because hashing cost grows with input size and an attacker
# could otherwise send megabytes per login attempt (a hashing denial of service).
# Longer input is REJECTED, never silently truncated: truncation would make two
# different passwords equal.
PASSWORD_MAX = 256
PASSWORD_RULE = f"Password must be {PASSWORD_MIN} to {PASSWORD_MAX} characters."

# --- scrypt parameters ----------------------------------------------------------
# N=2^15, r=8, p=3 is one of the settings listed in the OWASP Password Storage
# Cheat Sheet. Memory per hash is about 128 * N * r bytes = 32 MiB, which is what
# makes guessing on GPUs expensive. Module-level so tests can lower N for speed;
# production code never changes them at runtime.
SCRYPT_N = 2 ** 15
SCRYPT_R = 8
SCRYPT_P = 3
SALT_BYTES = 16
HASH_BYTES = 32
# Each hash holds ~32 MiB while it runs, and requests run on a thread pool. This
# cap stops a burst of logins from allocating gigabytes at once; extra requests
# wait their turn.
_hash_slots = threading.BoundedSemaphore(4)
# How many requests may be hashing OR waiting for a slot. Without this second
# cap the queue itself was the problem: every waiting request parks one of the
# server's ~40 worker threads, and 300 parallel logins left none for anybody
# else for 16 seconds. Past this number a request is refused at once (Busy)
# and its thread goes back to work. PROVISIONAL number.
HASH_QUEUE = 12
_hash_queue = threading.BoundedSemaphore(HASH_QUEUE)


class Busy(Exception):
    """Too many password hashes are already running or queued. The web layer
    answers 503 "try again in a few seconds"."""


# --- sessions and throttling ----------------------------------------------------
SESSION_SECONDS = 14 * 24 * 3600   # fixed lifetime: a session is not extended by use
THROTTLE_WINDOW = 15 * 60          # seconds
# Failures for one username FROM ONE CLIENT ADDRESS inside the window. Keyed on
# the pair, not on the username alone: with a username-only lock, anybody
# could keep any account locked out for good with five requests every 15
# minutes, and there is no password reset to get back in.
MAX_FAILS_PER_USER = 5
# The backstop for guessing spread over many addresses: failures for one
# username from ALL addresses together. Much higher than 5 so that one
# stranger cannot reach it alone (the per-address limit below stops them at
# 30); REMAINING COST: about ten cooperating addresses can still lock a
# username for the window, and a distributed attacker gets up to 50 guesses
# per window instead of 5. Against a 10+ character password both numbers are
# far from enough. PROVISIONAL number.
MAX_FAILS_PER_USER_ANY_ADDRESS = 50
# Looser, because many people can share one address (a campus NAT). It limits
# one client trying a few passwords against many different usernames.
MAX_FAILS_PER_IP = 30
# EVERY login attempt per address, right or wrong. The failure limits above
# never count a correct password, so one valid account could otherwise ask
# for unlimited 32 MiB hashes and unlimited new session rows. Shared by
# everyone behind one address, hence looser than the failure limit. PROVISIONAL.
MAX_LOGINS_PER_IP = 60
# Live sessions kept per account; signing in on one more device ends the
# oldest. Bounds the sessions table per account. PROVISIONAL number.
MAX_SESSIONS_PER_USER = 10
SIGNUP_WINDOW = 3600
MAX_SIGNUPS_PER_IP = 20            # each signup costs a hash and a row. PROVISIONAL number.


def now() -> int:
    """Current time in whole seconds. A function so tests can replace it."""
    return int(time.time())


def normalise_username(raw: str) -> str:
    return raw.strip().lower()


def valid_username(username: str) -> bool:
    return bool(USERNAME_RE.fullmatch(username))


def _encodable(password: str) -> bool:
    # JSON can carry half of a UTF-16 pair ("\ud800") and Python keeps it in the
    # str, but such text has no UTF-8 form, so it cannot be hashed. No keyboard
    # or password manager produces it; it is malformed input, not a password.
    try:
        password.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def valid_password(password: str) -> bool:
    return PASSWORD_MIN <= len(password) <= PASSWORD_MAX and _encodable(password)


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def _scrypt(password: str, salt: bytes, n: int, r: int, p: int, dklen: int) -> bytes:
    # maxmem must cover 128*N*r (the big table) plus 128*r*p; OpenSSL's default
    # of 32 MiB is just too small for N=2^15, r=8. Doubling leaves headroom.
    maxmem = 2 * 128 * r * (n + p + 2)
    if not _hash_queue.acquire(blocking=False):
        raise Busy()           # refuse now instead of parking this worker thread
    try:
        with _hash_slots:
            return hashlib.scrypt(password.encode("utf-8"), salt=salt, n=n, r=r, p=p,
                                  dklen=dklen, maxmem=maxmem)
    finally:
        _hash_queue.release()


def hash_password(password: str) -> str:
    """Return "scrypt$N$r$p$salt_b64$hash_b64".

    The parameters are stored next to the hash, so they can be raised later:
    old hashes still verify with the numbers they were made with. The salt is
    random per user, so two users with the same password get different hashes
    and one precomputed table cannot be used against all of them.
    """
    salt = os.urandom(SALT_BYTES)
    digest = _scrypt(password, salt, SCRYPT_N, SCRYPT_R, SCRYPT_P, HASH_BYTES)
    return f"scrypt${SCRYPT_N}${SCRYPT_R}${SCRYPT_P}${_b64(salt)}${_b64(digest)}"


def _verify(password: str, stored: str) -> bool:
    try:
        scheme, n, r, p, salt_b64, hash_b64 = stored.split("$")
        if scheme != "scrypt":
            return False
        salt, expected = base64.b64decode(salt_b64), base64.b64decode(hash_b64)
        digest = _scrypt(password, salt, int(n), int(r), int(p), len(expected))
    except (ValueError, TypeError):
        return False   # a malformed stored value never verifies
    # compare_digest takes the same time wherever the first difference is. A
    # plain == stops at the first wrong byte, which leaks how much matched.
    return hmac.compare_digest(digest, expected)


_dummy: dict[tuple, str] = {}


def _dummy_hash() -> str:
    # A real hash of a random value nobody knows, made with the CURRENT
    # parameters (cached per parameter set) so it costs what a real check costs.
    key = (SCRYPT_N, SCRYPT_R, SCRYPT_P)
    if key not in _dummy:
        _dummy[key] = hash_password(secrets.token_urlsafe(32))
    return _dummy[key]


def verify_password(password: str, stored: str | None) -> bool:
    """Check a password. `stored` is None when there is nothing to check against:
    the username does not exist, or the account has no password (OAuth-only).

    In that case we STILL run one full scrypt, against a dummy hash, and return
    False. Otherwise "unknown user" would answer in a millisecond and "wrong
    password" in a third of a second, and the response time alone would tell an
    attacker which usernames exist.
    """
    if len(password) > PASSWORD_MAX or not _encodable(password):
        # Never hash oversized input, and text that cannot be encoded cannot be
        # hashed at all. Neither can be a valid password, but both still take
        # the dummy-hash path below, so they cost the same time as any other
        # wrong password and the answer tells nothing apart.
        password = ""
        stored = None
    if stored is None:
        _verify(password, _dummy_hash())
        return False
    return _verify(password, stored)


def new_session_token() -> str:
    # 32 random bytes from the OS (256 bits): not guessable, unlike a counter,
    # a timestamp or anything derived from the username.
    return secrets.token_urlsafe(32)


def token_hash(token: str) -> str:
    """What the database stores instead of the token.

    If the database file leaks (a backup, a copied .db), a stored token could be
    put straight into a cookie to become that user. A SHA-256 of it cannot. A
    fast, unsalted hash is fine HERE, unlike for passwords, because the input
    is 256 random bits: there is nothing to guess or to look up in a table.
    """
    return hashlib.sha256(token.encode("ascii", "replace")).hexdigest()
