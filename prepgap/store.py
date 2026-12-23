"""Persistence: every query the app runs, written once.

Two engines sit behind this one class (see db.py): a SQLite file for local
use and tests (no server to run; pass ":memory:" for a throwaway database),
and Postgres when the app is deployed, because a free web host's disk is
wiped on every restart. The SQL below is the subset both engines accept.

Why a database and not JSON files: we need history (skills snapshots over
time) and per-problem rows that are updated independently.

What is stored is what the user typed or clicked in this app, plus two
things fetched at the user's request: the result of a Codeforces sync, and
the public LeetCode skill counts of a username the user typed (leetcode.py;
stored as an ordinary skills snapshot).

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

from . import db, migrations
from .db import IntegrityError

STATUSES = ("todo", "attempting", "solved")
# Snapshots kept per user. The table is append-only so progress over time can
# be shown later, but without a cap anyone able to POST could grow the file
# without bound. 200 pastes is years of weekly use. PROVISIONAL number.
MAX_SNAPSHOTS = 200

# The tables themselves are defined in migrations.py (version 1 is the schema
# this file used to create at every start).

# Every table keyed by `user`. delete_user empties all of them; a test checks
# that no table with a `user` column is missing from this list.
USER_TABLES = ("profile", "cf_handle", "cf_sync", "avatars", "skills", "lc_import", "progress", "hint_log")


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
        # Creates the tables on a new database, applies whatever migrations an
        # older one is missing, and raises migrations.SchemaError (the app
        # does not start) on a database newer than this code.
        try:
            migrations.apply(self._db)
        except BaseException:
            self._db.close()        # nobody will get this object, so nobody else can close it
            raise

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

    def update_profile(self, user: str, change) -> dict:
        """Read the stored profile ({} when none), pass it to `change`, store
        and return what `change` returns: one transaction, one user at a time.

        Two routes write parts of the same JSON (the plan form, and a single
        edited target). With a plain read followed by save_profile, two tabs
        saving at once could each write back the other's old half. `change`
        may raise to refuse: nothing is stored then.
        """
        def work(tx):
            self._lock_keys(tx, [f"profile:{user}"])
            rows = tx.query('SELECT data FROM profile WHERE "user" = ?', (user,))
            new = change(json.loads(rows[0][0]) if rows else {})
            tx.execute('INSERT INTO profile ("user", data) VALUES (?, ?) '
                       'ON CONFLICT("user") DO UPDATE SET data = excluded.data',
                       (user, json.dumps(new)))
            return new
        return self._db.run(work)

    def get_profile(self, user: str) -> dict | None:
        rows = self._read('SELECT data FROM profile WHERE "user" = ?', (user,))
        return json.loads(rows[0][0]) if rows else None

    # --- skills snapshots --------------------------------------------------
    def save_skills(self, user: str, solved: dict[str, int], difficulty: dict | None = None,
                    lc_username: str | None = None) -> None:
        """Store a new snapshot. `lc_username` is given when the counts came
        from an import by LeetCode username instead of a paste; the note of
        that is written in the same transaction as the snapshot it describes."""
        ts = _now()

        def save(tx):
            tx.execute('INSERT INTO skills ("user", ts, solved, difficulty) VALUES (?, ?, ?, ?)',
                       (user, ts, json.dumps(solved),
                        None if difficulty is None else json.dumps(difficulty)))
            if lc_username is not None:
                newest = tx.query('SELECT MAX(id) FROM skills WHERE "user" = ?', (user,))[0][0]
                tx.execute('INSERT INTO lc_import ("user", username, imported, skills_id) VALUES (?, ?, ?, ?) '
                           'ON CONFLICT("user") DO UPDATE SET username = excluded.username, '
                           'imported = excluded.imported, skills_id = excluded.skills_id',
                           (user, lc_username, ts, newest))
            # Prune: keep only this user's newest MAX_SNAPSHOTS rows.
            tx.execute('DELETE FROM skills WHERE "user" = ? AND id NOT IN '
                       '(SELECT id FROM skills WHERE "user" = ? ORDER BY id DESC LIMIT ?)',
                       (user, user, MAX_SNAPSHOTS))
        self._db.run(save)

    def get_lc_import(self, user: str) -> dict | None:
        """The last import by LeetCode username: {"username", "imported",
        "current"}, or None if there never was one. `current` is True while
        the newest snapshot is still the one that import stored (False once a
        paste has been saved after it)."""
        def read(tx):
            rows = tx.query('SELECT username, imported, skills_id FROM lc_import WHERE "user" = ?', (user,))
            if not rows:
                return None
            newest = tx.query('SELECT MAX(id) FROM skills WHERE "user" = ?', (user,))[0][0]
            return {"username": rows[0][0], "imported": rows[0][1], "current": newest == rows[0][2]}
        return self._db.run(read)

    def get_skills(self, user: str) -> tuple[dict[str, int], dict | None]:
        # ORDER BY id, not ts: two saves in the same second share a timestamp,
        # but the autoincrement id always reflects insertion order.
        rows = self._read('SELECT solved, difficulty FROM skills WHERE "user" = ? '
                          "ORDER BY id DESC LIMIT 1", (user,))
        if not rows:
            return {}, None
        solved, difficulty = rows[0]
        return json.loads(solved), (json.loads(difficulty) if difficulty else None)

    def skills_saved_at(self, user: str) -> str | None:
        """When the newest snapshot was stored (UTC, ISO), or None without one."""
        rows = self._read('SELECT ts FROM skills WHERE "user" = ? ORDER BY id DESC LIMIT 1', (user,))
        return rows[0][0] if rows else None

    def skills_history(self, user: str, limit: int = MAX_SNAPSHOTS) -> list[dict]:
        """The newest `limit` snapshots, oldest first (for the progress-over-time view).

        Ordered by id like get_skills: two saves can share a second. The LIMIT
        bounds the read even for rows that were stored before save_skills
        started pruning.
        """
        rows = self._read('SELECT ts, solved, difficulty FROM skills WHERE "user" = ? '
                          "ORDER BY id DESC LIMIT ?", (user, limit))
        return [{"ts": ts, "solved": json.loads(s), "difficulty": json.loads(d) if d else None}
                for ts, s, d in reversed(rows)]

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

    def save_cf_sync(self, user: str, handle: str, result: dict) -> str:
        """Remember a finished sync: the handle and what the sync returned, in
        one transaction, so the page never shows one handle with another's
        result. Returns the time it was stored (UTC, ISO)."""
        ts = _now()

        def save(tx):
            tx.execute('INSERT INTO cf_handle ("user", handle) VALUES (?, ?) '
                       'ON CONFLICT("user") DO UPDATE SET handle = excluded.handle', (user, handle))
            tx.execute('INSERT INTO cf_sync ("user", synced, result) VALUES (?, ?, ?) '
                       'ON CONFLICT("user") DO UPDATE SET synced = excluded.synced, result = excluded.result',
                       (user, ts, json.dumps(result)))
        self._db.run(save)
        return ts

    def get_cf_sync(self, user: str) -> dict | None:
        """{"synced": time, "result": what the sync returned}, or None."""
        rows = self._read('SELECT synced, result FROM cf_sync WHERE "user" = ?', (user,))
        return {"synced": rows[0][0], "result": json.loads(rows[0][1])} if rows else None

    # --- everything one account stored, for the user to take away ---------------
    def export_user(self, user_id: int) -> dict:
        """Every row this account stored, in one consistent read.

        One entry per table in USER_TABLES (a test checks that none is
        missing), plus the account row and the names of linked providers.
        Left out on purpose: the password hash, session token hashes, the
        provider's id for the person, and the attempt counters (auth_events),
        which are keyed by address or by name and are not the user's data.
        Every query filters on this one id; nothing else reaches the result.
        """
        user = str(user_id)

        def read(tx):
            def rows(sql):
                return tx.query(sql, (user,))
            account = tx.query("SELECT username, created, password_hash IS NOT NULL FROM users WHERE id = ?", (user_id,))
            one = lambda found: found[0][0] if found else None
            profile = one(rows('SELECT data FROM profile WHERE "user" = ?'))
            sync = rows('SELECT synced, result FROM cf_sync WHERE "user" = ?')
            lc = rows('SELECT username, imported FROM lc_import WHERE "user" = ?')
            return {
                "account": {"username": account[0][0], "created": account[0][1], "has_password": bool(account[0][2]),
                            "sign_in_with": [p for (p,) in tx.query(
                                "SELECT provider FROM identities WHERE user_id = ? ORDER BY provider", (user_id,))]}
                           if account else None,
                "tables": {
                    "profile": json.loads(profile) if profile else None,
                    "skills": [{"saved": ts, "solved": json.loads(s), "difficulty": json.loads(d) if d else None}
                               for ts, s, d in rows('SELECT ts, solved, difficulty FROM skills WHERE "user" = ? ORDER BY id')],
                    "progress": [{"slug": slug, "status": status, "updated": updated} for slug, status, updated in
                                 rows('SELECT slug, status, updated FROM progress WHERE "user" = ? ORDER BY slug')],
                    "hint_log": [{"slug": slug, "level": level, "time": ts} for slug, level, ts in
                                 rows('SELECT slug, level, ts FROM hint_log WHERE "user" = ? ORDER BY id')],
                    "lc_import": {"username": lc[0][0], "imported": lc[0][1]} if lc else None,
                    "cf_handle": one(rows('SELECT handle FROM cf_handle WHERE "user" = ?')),
                    "cf_sync": {"synced": sync[0][0], "result": json.loads(sync[0][1])} if sync else None,
                    "avatars": one(rows('SELECT url FROM avatars WHERE "user" = ?')),
                },
            }
        return self._db.run(read)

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
            # The account's own import counters (web.py: lc-user, lc-day). The
            # per-address and global ones name no account and stay.
            tx.execute("DELETE FROM auth_events WHERE key = ? OR key = ?",
                       (f"lc-user:{user_id}", f"lc-day:{user_id}"))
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

    def purge_expired(self, now: int, events_before: int, slow: tuple[str, int] | None = None) -> None:
        """Housekeeping, called on logins: there is no background job.

        `slow` is (key prefix, before): events whose key starts with that
        prefix belong to a longer window (the daily cap on imports) and are
        kept until `before` instead of `events_before`."""
        def purge(tx):
            tx.execute("DELETE FROM sessions WHERE expires <= ?", (now,))
            if slow is None:
                tx.execute("DELETE FROM auth_events WHERE ts < ?", (events_before,))
            else:
                prefix, before = slow
                # substr(), not LIKE: "_" and "%" in a prefix would be wildcards.
                tx.execute("DELETE FROM auth_events WHERE (ts < ? AND substr(key, 1, ?) <> ?) OR ts < ?",
                           (events_before, len(prefix), prefix, min(before, events_before)))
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
