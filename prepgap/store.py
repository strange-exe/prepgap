"""Persistence: every query the app runs, written once.

Two engines sit behind this one class (see db.py): a SQLite file for local
use and tests (no server to run; pass ":memory:" for a throwaway database),
and Postgres when the app is deployed, because a free web host's disk is
wiped on every restart. The SQL below is the subset both engines accept.

Why a database and not JSON files: we need history (skills snapshots over
time) and per-problem rows that are updated independently.

What is stored is only what the user typed or clicked in this app. Nothing
here is fetched from LeetCode.

Accounts: `users` holds a username and a password HASH (never the password,
see auth.py); `sessions` holds a SHA-256 of each session token (never the
token); `identities` links a Google or GitHub user id to an account (no email,
no provider token). In every data table, `user` is the account's numeric id as a string.
(`user` is a reserved word in Postgres, where a bare `user` means "the database
role I am connected as". So every query writes it in double quotes, "user",
which both engines read as the column name.)
The web layer takes that id from the session only, so a request has no way to
name somebody else's rows.
"""
import json
from datetime import datetime, timezone

from . import db
from .db import IntegrityError

STATUSES = ("todo", "attempting", "solved")
# Snapshots kept per user. The table is append-only so progress over time can
# be shown later, but without a cap anyone able to POST could grow the file
# without bound. 200 pastes is years of weekly use. PROVISIONAL number.
MAX_SNAPSHOTS = 200

# Created at every start with CREATE ... IF NOT EXISTS: running it twice changes
# nothing. That is a deliberate simplification, not a migration tool: it can add
# a missing table but can never alter an existing one (see README, "Database").
# BIGINT for seconds-since-1970 and for user ids: Postgres' INTEGER is 32 bits
# and runs out in 2038; in SQLite every integer is 64 bits already.
_SCHEMA = """
CREATE TABLE IF NOT EXISTS profile ("user" TEXT PRIMARY KEY, data TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS cf_handle ("user" TEXT PRIMARY KEY, handle TEXT NOT NULL);
-- The picture address a provider reported at the last sign-in (oauth.picture_url
-- has checked it). Its own table because `users` already exists in deployed
-- databases and this schema can only add tables, never columns.
CREATE TABLE IF NOT EXISTS avatars ("user" TEXT PRIMARY KEY, url TEXT NOT NULL);
-- Append-only: every paste of the skills panel is a new row, so progress over
-- time can be plotted later. get_skills reads the newest row.
CREATE TABLE IF NOT EXISTS skills (
    id {autoid},
    "user" TEXT NOT NULL, ts TEXT NOT NULL,
    solved TEXT NOT NULL, difficulty TEXT);
CREATE TABLE IF NOT EXISTS progress (
    "user" TEXT NOT NULL, slug TEXT NOT NULL,
    status TEXT NOT NULL, updated TEXT NOT NULL,
    PRIMARY KEY ("user", slug));
-- Append-only log of hint reveals. Kept separate from `progress` so that
-- changing a status can never erase the fact that a hint was used.
CREATE TABLE IF NOT EXISTS hint_log (
    id {autoid},
    "user" TEXT NOT NULL, slug TEXT NOT NULL,
    level INTEGER NOT NULL, ts TEXT NOT NULL);
-- {autoid} is filled in per engine (db.py). Both forms never hand an id out
-- twice, so rows that somehow outlived a deleted account can never become a
-- new user's data.
-- password_hash may be NULL for accounts that only sign in through a provider.
CREATE TABLE IF NOT EXISTS users (
    id {autoid},
    username TEXT NOT NULL UNIQUE,
    password_hash TEXT,
    created TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS sessions (
    token_hash TEXT PRIMARY KEY,
    user_id BIGINT NOT NULL,
    created BIGINT NOT NULL, expires BIGINT NOT NULL);
-- One row per counted attempt (a failed login, a signup, a login try, ...). Kept in the
-- database, not in memory, so a restart does not hand an attacker fresh tries.
CREATE TABLE IF NOT EXISTS auth_events (key TEXT NOT NULL, ts BIGINT NOT NULL);
CREATE INDEX IF NOT EXISTS auth_events_key ON auth_events (key, ts);
-- Provider sign-in: which account a Google or GitHub user maps to. `subject`
-- is the provider's own permanent id for the person. UNIQUE(provider, subject)
-- means one provider account can never point at two users. There is no email
-- column on purpose: accounts are never matched by email (see oauth.py).
CREATE TABLE IF NOT EXISTS identities (
    provider TEXT NOT NULL, subject TEXT NOT NULL,
    user_id BIGINT NOT NULL, created TEXT NOT NULL,
    UNIQUE (provider, subject));
"""

# Every table keyed by `user`. delete_user empties all of them; a test checks
# that no table with a `user` column is missing from this list.
USER_TABLES = ("profile", "cf_handle", "avatars", "skills", "progress", "hint_log")


def _now() -> str:
    # UTC ISO-8601 sorts correctly as plain text, so no date parsing is needed.
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Store:
    def __init__(self, path: str | None = None, *, database_url: str | None = None, require_tls: bool = False):
        """SQLite at `path`, or Postgres at `database_url` when that is given."""
        if database_url:
            self._db = db.Postgres(database_url, require_tls)
        elif path:
            self._db = db.Sqlite(path)
        else:
            raise ValueError("Store needs a SQLite path or a database_url")
        self.dialect = self._db.dialect
        self._db.create_schema(_SCHEMA)

    def close(self) -> None:
        self._db.close()

    # All SQL goes through these two (or through self._db.run for a
    # transaction of several statements). Values are always the `args`
    # tuple, never part of the SQL text.
    def _write(self, sql: str, args: tuple) -> None:
        self._db.run(lambda tx: tx.execute(sql, args))

    def _read(self, sql: str, args: tuple) -> list[tuple]:
        return self._db.run(lambda tx: tx.query(sql, args))

    def ping(self) -> bool:
        """One trivial query: proves the database answers. Used by /healthz."""
        return self._read("SELECT 1", ()) == [(1,)]

    def tables(self) -> list[str]:
        return self._db.tables()

    def columns(self, table: str) -> list[str]:
        return self._db.columns(table)

    # --- profile (role, timeline, companies) -------------------------------
    def save_profile(self, user: str, profile_dict: dict) -> None:
        self._write('INSERT INTO profile ("user", data) VALUES (?, ?) '
                    'ON CONFLICT("user") DO UPDATE SET data = excluded.data',
                    (user, json.dumps(profile_dict)))

    def get_profile(self, user: str) -> dict | None:
        rows = self._read('SELECT data FROM profile WHERE "user" = ?', (user,))
        return json.loads(rows[0][0]) if rows else None

    # --- skills snapshots --------------------------------------------------
    def save_skills(self, user: str, solved: dict[str, int], difficulty: dict | None = None) -> None:
        def save(tx):
            tx.execute('INSERT INTO skills ("user", ts, solved, difficulty) VALUES (?, ?, ?, ?)',
                       (user, _now(), json.dumps(solved),
                        None if difficulty is None else json.dumps(difficulty)))
            # Prune: keep only this user's newest MAX_SNAPSHOTS rows.
            tx.execute('DELETE FROM skills WHERE "user" = ? AND id NOT IN '
                       '(SELECT id FROM skills WHERE "user" = ? ORDER BY id DESC LIMIT ?)',
                       (user, user, MAX_SNAPSHOTS))
        self._db.run(save)

    def get_skills(self, user: str) -> tuple[dict[str, int], dict | None]:
        # ORDER BY id, not ts: two saves in the same second share a timestamp,
        # but the autoincrement id always reflects insertion order.
        rows = self._read('SELECT solved, difficulty FROM skills WHERE "user" = ? '
                          "ORDER BY id DESC LIMIT 1", (user,))
        if not rows:
            return {}, None
        solved, difficulty = rows[0]
        return json.loads(solved), (json.loads(difficulty) if difficulty else None)

    def skills_history(self, user: str) -> list[dict]:
        """All snapshots, oldest first (for a progress-over-time view)."""
        rows = self._read('SELECT ts, solved, difficulty FROM skills WHERE "user" = ? ORDER BY id', (user,))
        return [{"ts": ts, "solved": json.loads(s), "difficulty": json.loads(d) if d else None}
                for ts, s, d in rows]

    # --- per-problem progress ---------------------------------------------
    def set_progress(self, user: str, slug: str, status: str) -> None:
        if status not in STATUSES:
            raise ValueError(f"status must be one of {STATUSES}, got {status!r}")
        self._write('INSERT INTO progress ("user", slug, status, updated) VALUES (?, ?, ?, ?) '
                    'ON CONFLICT("user", slug) DO UPDATE SET status = excluded.status, updated = excluded.updated',
                    (user, slug, status, _now()))

    def log_hint(self, user: str, slug: str, level: int) -> None:
        if level not in (1, 2, 3):
            raise ValueError(f"hint level must be 1, 2 or 3, got {level!r}")
        self._write('INSERT INTO hint_log ("user", slug, level, ts) VALUES (?, ?, ?, ?)',
                    (user, slug, level, _now()))

    def progress(self, user: str) -> dict[str, dict]:
        """slug -> {"status", "max_hint", "updated"}.

        max_hint is the deepest hint ever revealed (0 = none). It is the max,
        not the latest, because a hint once seen cannot be unseen: re-opening
        hint 1 after reading hint 3 does not make the solve more independent.
        A problem with hints but no explicit status is reported as
        "attempting": asking for a hint means the user is working on it.
        """
        out: dict[str, dict] = {}
        for slug, status, updated in self._read(
                'SELECT slug, status, updated FROM progress WHERE "user" = ?', (user,)):
            out[slug] = {"status": status, "max_hint": 0, "updated": updated}
        for slug, max_hint, last in self._read(
                'SELECT slug, MAX(level), MAX(ts) FROM hint_log WHERE "user" = ? GROUP BY slug', (user,)):
            row = out.setdefault(slug, {"status": "attempting", "max_hint": 0, "updated": last})
            row["max_hint"] = max_hint
            row["updated"] = max(row["updated"], last)
        return out

    # --- Codeforces handle (public username, not a credential) -------------
    def set_cf_handle(self, user: str, handle: str) -> None:
        self._write('INSERT INTO cf_handle ("user", handle) VALUES (?, ?) '
                    'ON CONFLICT("user") DO UPDATE SET handle = excluded.handle', (user, handle))

    def get_cf_handle(self, user: str) -> str | None:
        rows = self._read('SELECT handle FROM cf_handle WHERE "user" = ?', (user,))
        return rows[0][0] if rows else None

    # --- profile picture ------------------------------------------------------
    def set_avatar(self, user: str, url: str | None) -> None:
        """Remember the picture address, or forget it when the provider no
        longer reports one (None)."""
        if url is None:
            self._write('DELETE FROM avatars WHERE "user" = ?', (user,))
        else:
            self._write('INSERT INTO avatars ("user", url) VALUES (?, ?) '
                        'ON CONFLICT("user") DO UPDATE SET url = excluded.url', (user, url))

    def get_avatar(self, user: str) -> str | None:
        rows = self._read('SELECT url FROM avatars WHERE "user" = ?', (user,))
        return rows[0][0] if rows else None

    # --- accounts -------------------------------------------------------------
    # Every query below uses ? placeholders: values never become part of the SQL
    # text, so a username like "x'; DROP TABLE users" is just an odd string.
    def create_user(self, username: str, password_hash: str | None) -> int | None:
        """Insert a user; None if the username is taken. The UNIQUE constraint
        decides, not a SELECT beforehand: two signups racing for one name
        cannot both win."""
        try:
            # RETURNING id: the new row's id comes back from the INSERT itself,
            # the same way in both engines.
            return self._read("INSERT INTO users (username, password_hash, created) VALUES (?, ?, ?) RETURNING id",
                              (username, password_hash, _now()))[0][0]
        except IntegrityError:
            return None

    def get_user_by_name(self, username: str) -> dict | None:
        rows = self._read("SELECT id, username, password_hash FROM users WHERE username = ?", (username,))
        return dict(zip(("id", "username", "password_hash"), rows[0])) if rows else None

    def delete_user(self, user_id: int) -> None:
        """Remove the account and every row that belongs to it, in ONE
        transaction: either all of it goes or none of it does."""
        def delete(tx):
            for table in USER_TABLES:   # names come from the constant above, never from input
                tx.execute(f'DELETE FROM {table} WHERE "user" = ?', (str(user_id),))
            # The throttle rows that name this account: its login counters (by
            # username, and by username + address) and its delete-prompt counter.
            # Gone with the account, so a later account that takes the same
            # name does not inherit a lock. substr(), not LIKE: "_" is a legal
            # username character and a wildcard in LIKE.
            for (username,) in tx.query("SELECT username FROM users WHERE id = ?", (user_id,)):
                pair = f"login-pair:{username}|"
                tx.execute("DELETE FROM auth_events WHERE key = ? OR key = ? OR substr(key, 1, ?) = ?",
                           (f"login-user:{username}", f"delete-user:{user_id}", len(pair), pair))
            tx.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,))
            # Without this, signing in with the same provider account later
            # would find a row pointing at a user that no longer exists.
            tx.execute("DELETE FROM identities WHERE user_id = ?", (user_id,))
            tx.execute("DELETE FROM users WHERE id = ?", (user_id,))
        self._db.run(delete)

    # --- provider identities (see oauth.py) -------------------------------------
    def identity_user(self, provider: str, subject: str) -> int | None:
        """The account a provider user signs in to. Looked up by the pair
        (provider, subject) and by nothing else."""
        rows = self._read("SELECT i.user_id FROM identities i JOIN users u ON u.id = i.user_id "
                          "WHERE i.provider = ? AND i.subject = ?", (provider, subject))
        return rows[0][0] if rows else None

    def create_user_with_identity(self, provider: str, subject: str, username: str) -> int | None:
        """A new password-less user plus its identity row, in ONE transaction,
        so there is never a user without an identity or the reverse. None when
        a UNIQUE constraint refused: the username is taken, or the same
        provider user was created by a parallel request (the caller checks
        identity_user again before trying another name)."""
        def create(tx):
            user_id = tx.query("INSERT INTO users (username, password_hash, created) VALUES (?, NULL, ?) RETURNING id",
                               (username, _now()))[0][0]
            tx.execute("INSERT INTO identities (provider, subject, user_id, created) VALUES (?, ?, ?, ?)",
                       (provider, subject, user_id, _now()))
            return user_id
        try:
            return self._db.run(create)
        except IntegrityError:
            return None

    # --- sessions (token_hash is SHA-256 of the cookie value, see auth.py) ----
    def create_session(self, token_hash: str, user_id: int, created: int, expires: int,
                       keep: int | None = None) -> None:
        """Insert a session. With `keep`, the account ends up with at most
        that many: the oldest are dropped first. Without a cap, a script that
        logs in in a loop (never sending its cookie back) adds a row per
        request for 14 days."""
        def create(tx):
            if keep is not None:
                # Delete BEFORE inserting, keeping keep-1 old rows: the new row
                # can then never be the one that is dropped, even when several
                # sessions share one `created` second.
                tx.execute("DELETE FROM sessions WHERE user_id = ? AND token_hash NOT IN "
                           "(SELECT token_hash FROM sessions WHERE user_id = ? ORDER BY created DESC LIMIT ?)",
                           (user_id, user_id, max(keep - 1, 0)))
            tx.execute("INSERT INTO sessions (token_hash, user_id, created, expires) VALUES (?, ?, ?, ?)",
                       (token_hash, user_id, created, expires))
        self._db.run(create)

    def session_user(self, token_hash: str, now: int) -> dict | None:
        """The user a live session belongs to. The expiry is checked HERE, on
        the server: the cookie's own Max-Age is only a hint to the browser."""
        rows = self._read(
            "SELECT u.id, u.username, u.password_hash FROM sessions s JOIN users u ON u.id = s.user_id "
            "WHERE s.token_hash = ? AND s.expires > ?", (token_hash, now))
        return dict(zip(("id", "username", "password_hash"), rows[0])) if rows else None

    def delete_session(self, token_hash: str) -> None:
        self._write("DELETE FROM sessions WHERE token_hash = ?", (token_hash,))

    def purge_expired(self, now: int, events_before: int) -> None:
        """Housekeeping, called on logins: there is no background job."""
        def purge(tx):
            tx.execute("DELETE FROM sessions WHERE expires <= ?", (now,))
            tx.execute("DELETE FROM auth_events WHERE ts < ?", (events_before,))
        self._db.run(purge)

    # --- login / signup attempt log -------------------------------------------
    def add_event(self, key: str, ts: int) -> None:
        self._write("INSERT INTO auth_events (key, ts) VALUES (?, ?)", (key, ts))

    def count_events(self, key: str, since: int) -> tuple[int, int | None]:
        """(how many events since `since`, time of the oldest of them)."""
        rows = self._read("SELECT COUNT(*), MIN(ts) FROM auth_events WHERE key = ? AND ts > ?", (key, since))
        return rows[0][0], rows[0][1]

    def clear_events(self, key: str) -> None:
        self._write("DELETE FROM auth_events WHERE key = ?", (key,))

    def _lock_keys(self, tx, keys) -> None:
        # Makes "count, then insert" one indivisible step per key. SQLite needs
        # nothing: db.Sqlite.run holds one lock for the whole transaction.
        # Postgres runs transactions side by side, so each key is locked by
        # name until the transaction ends; a second request for the same key
        # waits here and then counts the first one's row. Sorted, so two
        # requests locking the same keys cannot deadlock on each other.
        if self.dialect == "postgres":
            for key in sorted(set(keys)):
                tx.execute("SELECT pg_advisory_xact_lock(hashtext(?))", (key,))

    def reserve_events(self, wanted: list[tuple[str, int, int]], ts: int) -> tuple[int, int] | None:
        """Take one slot under EVERY limit, or none at all.

        `wanted` is [(key, limit, window_seconds)]. If each key has fewer than
        `limit` events inside its window, one event per key is recorded at
        `ts` and None is returned. Otherwise nothing is recorded and the
        result is (window, oldest ts) of the first full key, from which the
        caller works out how long to wait.

        WHY check and record in one transaction: the callers spend ~0.2 s on
        a password hash right afterwards. "Check now, record after the hash"
        lets every request that arrives during that 0.2 s see the same old
        count, so a parallel burst got 44 guesses where the limit said 5.
        """
        def reserve(tx):
            self._lock_keys(tx, [key for key, _, _ in wanted])
            for key, limit, window in wanted:
                count, oldest = tx.query("SELECT COUNT(*), MIN(ts) FROM auth_events WHERE key = ? AND ts > ?",
                                         (key, ts - window))[0]
                if count >= limit:
                    return window, (oldest if oldest is not None else ts)   # limit 0: nothing to wait for
            for key, _, _ in wanted:
                tx.execute("INSERT INTO auth_events (key, ts) VALUES (?, ?)", (key, ts))
            return None
        return self._db.run(reserve)

    def release_events(self, keys: list[str], ts: int) -> None:
        """Give back ONE event per key recorded at `ts` (a reservation that
        turned out not to be a failure). Exactly one row, never "all rows of
        that second": otherwise one success would also erase the failures
        other requests recorded in the same second. Rows have no id and
        `DELETE ... LIMIT 1` is not portable, hence delete-all-then-re-insert."""
        def release(tx):
            self._lock_keys(tx, keys)
            for key in keys:
                n = tx.query("SELECT COUNT(*) FROM auth_events WHERE key = ? AND ts = ?", (key, ts))[0][0]
                if n:
                    tx.execute("DELETE FROM auth_events WHERE key = ? AND ts = ?", (key, ts))
                    for _ in range(n - 1):
                        tx.execute("INSERT INTO auth_events (key, ts) VALUES (?, ?)", (key, ts))
        self._db.run(release)
