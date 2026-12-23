"""Schema migrations: the numbered steps that take a database from empty to
the shape this code expects, and the runner that applies the missing ones at
every start.

How it works
  - MIGRATIONS is an ordered list of (version, name, body). The table
    `schema_migrations` records which versions a database has had.
  - Store.__init__ calls apply(). It compares the table with the list and
    runs what is missing, oldest first. On a database that is up to date this
    is a few statements and changes nothing.
  - Each migration runs in ONE transaction together with the row that records
    it (DDL is transactional in both SQLite and Postgres). If any statement
    fails, the whole migration is undone and its version is not recorded, so
    the next start tries it again from a clean state.
  - The transaction holds an engine-level lock (db.schema_change). The
    recorded versions are read INSIDE that lock, so when two processes start
    together one applies the migration and the other finds it done.
  - A database that records a version this code does not know is refused
    (SchemaError) and left untouched: an older build must not run against a
    schema a newer build has already changed.

Only version numbers are tracked. A change made to a database by hand, outside
this file, is not detected.

Rules for adding a migration (append `(n + 1, "short-name", body)`)
  - NEVER edit, reorder or remove an entry that has shipped; a test pins the
    baseline's statements. A new table is a new migration too.
  - During a deploy the old build keeps serving after the new one has
    migrated, so a change must be something the old code survives. That means
    additive only: a new table, a nullable column, or a NOT NULL column with a
    constant DEFAULT. Dropping or renaming needs two releases (stop using it
    first, remove it later).
  - Write the SQL both engines accept:
      no UNIQUE or PRIMARY KEY in ADD COLUMN        (SQLite refuses it)
      no ADD COLUMN IF NOT EXISTS                   (Postgres only; the version
                                                     table already makes a
                                                     migration run once)
      no CREATE INDEX CONCURRENTLY                  (cannot run in a transaction)
      plain UPDATE for backfilling values
    `{autoid}` becomes the engine's auto-id column (db.py). For the rare step
    that really differs per engine, the body may be a function
    `body(tx, dialect)` instead of SQL text.
  - No semicolons inside string literals: the script is split on `;`.
  - Add a test that builds a database at the previous version
    (`apply(database, upto=n)`), inserts rows, applies the new migration and
    checks the rows (tests/test_migrations.py has the pattern).
  - There is no "down" migration and no automatic backup. Take a backup (on
    Neon: a branch or snapshot) before deploying a migration that touches
    existing tables.
"""
from datetime import datetime, timezone

from .db import _statements


class SchemaError(RuntimeError):
    """The database's recorded versions do not fit this code. The message
    holds version numbers only: never a connection string or a row."""


# One row per applied migration. No "user" column: this is not per-user data.
# The PRIMARY KEY is a second safety net: recording a version twice fails and
# rolls that transaction back.
VERSION_TABLE = """CREATE TABLE IF NOT EXISTS schema_migrations (
    version INTEGER PRIMARY KEY, name TEXT NOT NULL, applied TEXT NOT NULL)"""

# Version 1: the tables as they were when migrations were introduced. Until
# then the app ran this same script at every start, so databases created
# before `schema_migrations` existed already have these tables (and rows in
# them). Every statement is CREATE ... IF NOT EXISTS for exactly that reason:
# on such a database the baseline creates nothing, changes nothing and is
# simply recorded as applied.
# BIGINT for seconds-since-1970 and for user ids: Postgres' INTEGER is 32 bits
# and runs out in 2038; in SQLite every integer is 64 bits already.
BASELINE = """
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

# Append only. See the rules in the module docstring.
MIGRATIONS = [
    (1, "baseline", BASELINE),
    # The result of the last Codeforces sync, so a reload does not lose it
    # (a sync takes about 8 seconds and is limited to one a minute). One row
    # per user, replaced at every sync; `result` is the JSON the sync route
    # returned. A new table: nothing existing is touched.
    (2, "cf-sync", 'CREATE TABLE cf_sync ("user" TEXT PRIMARY KEY, synced TEXT NOT NULL, result TEXT NOT NULL);'),
    # Where the newest snapshot came from, when it came from an import by
    # LeetCode username: the username used, when, and the id of the skills row
    # it stored. One row per user, replaced at every import. A new table: the
    # skills table itself is not touched, and a snapshot with no row here
    # pointing at it was pasted.
    (3, "lc-import", 'CREATE TABLE lc_import ("user" TEXT PRIMARY KEY, username TEXT NOT NULL, '
                     'imported TEXT NOT NULL, skills_id BIGINT NOT NULL);'),
    # What LeetCode told the SERVER and is the same for every user: today's
    # daily problem, the problems of a topic, the list of topic tags
    # (lccache.py). No "user" column on purpose: none of this is anybody's
    # data, so it is in neither the export nor the account deletion.
    #   lc_cache    one row per item. `payload` is the checked answer as JSON
    #               (NULL until a first answer arrives), `fetched` when it
    #               arrived, `attempted` when LeetCode was last asked for it:
    #               the guard that keeps two workers from asking together and
    #               spaces the tries after a failure. Seconds since 1970.
    #   lc_problem  every problem one of those answers named, by slug: title,
    #               difficulty, paid-only flag and tag names as JSON. It is how
    #               a slug that is not in the catalogue is known to be a real
    #               problem before a status is stored for it.
    # New tables: nothing existing is touched.
    (4, "lc-cache", 'CREATE TABLE lc_cache (key TEXT PRIMARY KEY, payload TEXT, fetched BIGINT, '
                    'attempted BIGINT NOT NULL);'
                    'CREATE TABLE lc_problem (slug TEXT PRIMARY KEY, data TEXT NOT NULL, seen BIGINT NOT NULL);'),
    # Which "solved" marks an import set, from the recent accepted submissions
    # LeetCode listed: the problem, when LeetCode says it was accepted, and
    # when the mark was made. A row is removed as soon as the user sets that
    # problem's status themselves, so a row here means "this status still is
    # the import's doing". A new table: `progress` itself is not touched.
    (5, "lc-marked", 'CREATE TABLE lc_marked ("user" TEXT NOT NULL, slug TEXT NOT NULL, submitted BIGINT NOT NULL, '
                     'marked TEXT NOT NULL, PRIMARY KEY ("user", slug));'),
    # How long an item of the shared copy is left alone while LeetCode does
    # not answer (lccache.py has the rules):
    #   failures  attempts in a row since the item was last renewed; on the
    #             pause row, attempts in a row that LeetCode left unanswered.
    #   hold      the time (seconds since 1970) before which the item is not
    #             asked for again; 0 for none.
    # Two columns with a constant default: a build without them keeps working.
    (6, "lc-backoff", 'ALTER TABLE lc_cache ADD COLUMN failures INTEGER NOT NULL DEFAULT 0;'
                      'ALTER TABLE lc_cache ADD COLUMN hold BIGINT NOT NULL DEFAULT 0;'),
    # lc_marked rows used to be removed when the user set the status
    # themselves. They are kept now and flagged (undone = 1), because the
    # row is also the memory of WHICH accepted submission was acted on: the
    # same submission must not mark a problem again after the user took the
    # mark back. A row with undone = 0 still means "this status is the
    # import's doing". A build from before this migration removes the row
    # instead of flagging it, which is what it always did.
    (7, "lc-marked-undone", 'ALTER TABLE lc_marked ADD COLUMN undone INTEGER NOT NULL DEFAULT 0;'),
]


def check(migrations) -> None:
    """Versions must be exactly 1..n in order, and names unique: the runner
    compares the database's versions with a PREFIX of this list."""
    versions = [m[0] for m in migrations]
    if versions != list(range(1, len(versions) + 1)):
        raise ValueError(f"migration versions must be 1..{len(versions)} in order, got {versions}")
    names = [m[1] for m in migrations]
    if len(set(names)) != len(names):
        raise ValueError("migration names must be unique")


check(MIGRATIONS)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def versions(database) -> list[int]:
    """The versions a database records, ascending. Read-only; for tests and
    diagnostics. Fails if the table does not exist yet."""
    return sorted(r[0] for r in database.run(
        lambda tx: tx.query("SELECT version FROM schema_migrations")))


def apply(database, migrations=None, upto: int | None = None) -> list[int]:
    """Bring `database` (a db.Sqlite or db.Postgres) up to date and return the
    versions applied by THIS call ([] when there was nothing to do).

    One loop turn is one transaction and at most one migration, so a failure
    in migration 3 leaves 1 and 2 applied and recorded. `upto` stops early; it
    exists for tests that need a database at an older version.
    """
    migrations = MIGRATIONS if migrations is None else migrations
    check(migrations)
    last = migrations[-1][0] if migrations else 0
    if upto is not None:
        last = min(last, upto)
    applied: list[int] = []
    while True:
        version = database.schema_change(lambda tx: _step(tx, database, migrations, upto))
        if version is None:
            return applied
        applied.append(version)
        if version >= last:
            # We just recorded the newest version ourselves, inside the lock:
            # another turn would only read that back (one more round trip to a
            # database that may be waking up).
            return applied


def _step(tx, database, migrations, upto) -> int | None:
    """Inside the schema lock: apply the next missing migration and record it.
    Returns its version, or None when nothing is missing."""
    tx.execute(VERSION_TABLE)
    have = sorted(r[0] for r in tx.query("SELECT version FROM schema_migrations"))
    known = [m[0] for m in migrations]
    if have != known[:len(have)]:
        newest_known = known[-1] if known else 0
        if have and have[-1] > newest_known:
            raise SchemaError(
                f"This database is at schema version {have[-1]}; this code knows versions up to "
                f"{newest_known}. Deploy a newer build; the database was not changed.")
        raise SchemaError(
            f"This database records schema versions {have}, which is not an unbroken run from 1. "
            f"This code knows versions 1 to {newest_known}. The database was not changed.")
    todo = [m for m in migrations[len(have):] if upto is None or m[0] <= upto]
    if not todo:
        return None
    version, name, body = todo[0]
    if callable(body):
        body(tx, database.dialect)
    else:
        for statement in _statements(body.replace("{autoid}", database.AUTOID)):
            tx.execute(statement)
    tx.execute("INSERT INTO schema_migrations (version, name, applied) VALUES (?, ?, ?)",
               (version, name, _now()))
    return version
