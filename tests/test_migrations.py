"""Schema migrations (prepgap/migrations.py and db.schema_change).

The promise under test: a database that already holds real rows comes through
a start of the new code with every row intact, a migration is applied exactly
once, a failed one leaves no trace, and a database newer than the code is
refused untouched.

The engine tests run on SQLite by default and on Postgres when
PREPGAP_TEST_DATABASE_URL is set (see support.py). No network either way.
"""
import hashlib
import pathlib
import re
import threading
import time
import unittest
from datetime import datetime
from unittest import mock

import support
from prepgap import db, migrations
from prepgap.store import USER_TABLES, Store

ROOT = pathlib.Path(__file__).parent.parent

# The schema exactly as the app created it at every start BEFORE migrations
# existed (prepgap/store.py at commit 8927379, comments removed). Frozen here
# on purpose and never built from migrations.BASELINE: this is what deployed
# databases look like, whatever the code says later.
LEGACY_SCHEMA = """
CREATE TABLE IF NOT EXISTS profile ("user" TEXT PRIMARY KEY, data TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS cf_handle ("user" TEXT PRIMARY KEY, handle TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS avatars ("user" TEXT PRIMARY KEY, url TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS skills (
    id {autoid},
    "user" TEXT NOT NULL, ts TEXT NOT NULL,
    solved TEXT NOT NULL, difficulty TEXT);
CREATE TABLE IF NOT EXISTS progress (
    "user" TEXT NOT NULL, slug TEXT NOT NULL,
    status TEXT NOT NULL, updated TEXT NOT NULL,
    PRIMARY KEY ("user", slug));
CREATE TABLE IF NOT EXISTS hint_log (
    id {autoid},
    "user" TEXT NOT NULL, slug TEXT NOT NULL,
    level INTEGER NOT NULL, ts TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS users (
    id {autoid},
    username TEXT NOT NULL UNIQUE,
    password_hash TEXT,
    created TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS sessions (
    token_hash TEXT PRIMARY KEY,
    user_id BIGINT NOT NULL,
    created BIGINT NOT NULL, expires BIGINT NOT NULL);
CREATE TABLE IF NOT EXISTS auth_events (key TEXT NOT NULL, ts BIGINT NOT NULL);
CREATE INDEX IF NOT EXISTS auth_events_key ON auth_events (key, ts);
CREATE TABLE IF NOT EXISTS identities (
    provider TEXT NOT NULL, subject TEXT NOT NULL,
    user_id BIGINT NOT NULL, created TEXT NOT NULL,
    UNIQUE (provider, subject));
"""
LEGACY_TABLES = {"profile", "cf_handle", "avatars", "skills", "progress", "hint_log",
                 "users", "sessions", "auth_events", "identities"}
TS = "2026-11-30T09:15:00+00:00"

# Rows as the old code wrote them: at least one in EVERY table, two users, a
# NULL, non-ASCII text, a 64-bit integer and a duplicate auth_events row
# (that table has no key, so duplicates are legal and must both survive).
LEGACY_ROWS = [
    ("INSERT INTO users (username, password_hash, created) VALUES (?, ?, ?)", ("asha", "scrypt$1$aaaa$bbbb", TS)),
    ("INSERT INTO users (username, password_hash, created) VALUES (?, ?, ?)", ("ravi-gh", None, TS)),
    ('INSERT INTO profile ("user", data) VALUES (?, ?)',
     ("1", '{"role": "backend", "weeks": 8, "companies": {"Acme \u2713": ["Graph"]}}')),
    ('INSERT INTO cf_handle ("user", handle) VALUES (?, ?)', ("1", "tourist")),
    ('INSERT INTO avatars ("user", url) VALUES (?, ?)', ("2", "https://avatars.githubusercontent.com/u/1?v=4")),
    ('INSERT INTO skills ("user", ts, solved, difficulty) VALUES (?, ?, ?, ?)',
     ("1", TS, '{"Array": 40, "Graph": 3}', '{"Easy": 20, "Medium": 20, "Hard": 3}')),
    ('INSERT INTO skills ("user", ts, solved, difficulty) VALUES (?, ?, ?, ?)',
     ("1", "2026-12-07T09:15:00+00:00", '{"Array": 44, "Graph": 9}', None)),
    ('INSERT INTO skills ("user", ts, solved, difficulty) VALUES (?, ?, ?, ?)', ("2", TS, '{"Trie": 1}', None)),
    ('INSERT INTO progress ("user", slug, status, updated) VALUES (?, ?, ?, ?)', ("1", "two-sum", "solved", TS)),
    ('INSERT INTO progress ("user", slug, status, updated) VALUES (?, ?, ?, ?)', ("2", "two-sum", "todo", TS)),
    ('INSERT INTO hint_log ("user", slug, level, ts) VALUES (?, ?, ?, ?)', ("1", "course-schedule", 2, TS)),
    ("INSERT INTO sessions (token_hash, user_id, created, expires) VALUES (?, ?, ?, ?)",
     ("ab" * 32, 1, 1796000000, 5000000000)),          # expires is past 2^32: needs the BIGINT column
    ("INSERT INTO auth_events (key, ts) VALUES (?, ?)", ("login-user:asha", 1796000000)),
    ("INSERT INTO auth_events (key, ts) VALUES (?, ?)", ("login-user:asha", 1796000000)),
    ("INSERT INTO identities (provider, subject, user_id, created) VALUES (?, ?, ?, ?)", ("github", "424242", 2, TS)),
]


def adapter(test, kw: dict):
    """A bare db adapter on the database `support.new_database` named: no
    Store, so nothing has touched the schema yet."""
    d = db.Postgres(kw["database_url"]) if "database_url" in kw else db.Sqlite(kw["path"])
    test.addCleanup(d.close)
    return d


# Tables added by migrations after the baseline.
LATER_TABLES = {"cf_sync", "lc_import", "lc_cache", "lc_problem", "lc_marked"}
# The versions this code knows, and the number the next migration will get.
KNOWN = [m[0] for m in migrations.MIGRATIONS]
NEXT = len(KNOWN) + 1


def run_script(d, script: str) -> None:
    """Run a schema script the way the pre-migration code did."""
    for statement in db._statements(script.replace("{autoid}", d.AUTOID)):
        d.run(lambda tx, s=statement: tx.execute(s))


def legacy_database(test, schema: str = LEGACY_SCHEMA, rows=LEGACY_ROWS):
    kw = support.new_database(test)
    d = adapter(test, kw)
    run_script(d, schema)
    for sql, args in rows:
        d.run(lambda tx, sql=sql, args=args: tx.execute(sql, args))
    return kw, d


def dump(d, skip=()) -> dict:
    """table -> (column names, every row). Table names come from the engine's
    own catalogue, never from input."""
    out = {}
    for table in sorted(d.tables()):
        if table not in skip:
            rows = d.run(lambda tx, t=table: tx.query(f"SELECT * FROM {t}"))
            out[table] = (d.columns(table), sorted(rows, key=repr))
    return out


def secret_of(kw: dict) -> str:
    return kw.get("database_url") or kw["path"]


class FirstStartOnAnExistingDatabaseTest(unittest.TestCase):
    """The non-negotiable case: today's tables with real rows in them."""

    def test_every_row_in_every_table_survives_the_first_start(self):
        kw, d = legacy_database(self)
        before = dump(d)
        self.assertEqual(set(before), LEGACY_TABLES)
        for table, (_, rows) in before.items():
            self.assertTrue(rows, f"the fixture must put a row in {table}")

        store = Store(**kw)
        self.addCleanup(store.close)

        after = dump(d)
        self.assertEqual(set(after), LEGACY_TABLES | LATER_TABLES | {"schema_migrations"})
        self.assertEqual({t: after[t] for t in before}, before)       # same columns, same rows, table by table
        self.assertEqual(migrations.versions(d), [m[0] for m in migrations.MIGRATIONS])
        for table in LATER_TABLES:
            self.assertEqual(after[table][1], [], table)              # added empty
        # And the app reads that data through its normal queries.
        self.assertEqual(store.get_profile("1")["companies"], {"Acme \u2713": ["Graph"]})
        self.assertEqual(store.get_skills("1"), ({"Array": 44, "Graph": 9}, None))
        self.assertEqual(len(store.skills_history("1")), 2)
        self.assertEqual(store.progress("1")["course-schedule"]["max_hint"], 2)
        self.assertEqual(store.get_cf_handle("1"), "tourist")
        self.assertEqual(store.get_avatar("2"), "https://avatars.githubusercontent.com/u/1?v=4")
        self.assertEqual(store.session_user("ab" * 32, 1796000001)["username"], "asha")
        self.assertEqual(store.identity_user("github", "424242"), 2)
        self.assertEqual(store.count_events("login-user:asha", 0)[0], 2)
        self.assertIsNone(store.get_user_by_name("ravi-gh")["password_hash"])

    def test_a_second_start_changes_nothing(self):
        kw, d = legacy_database(self)
        Store(**kw).close()
        first = dump(d)
        Store(**kw).close()
        Store(**kw).close()
        self.assertEqual(dump(d), first)             # schema_migrations included: same single row, same timestamp
        self.assertEqual(migrations.apply(d), [])

    def test_ids_continue_after_the_existing_rows(self):
        # The id sequences belong to the old tables; nothing may reset them.
        kw, _ = legacy_database(self)
        store = Store(**kw)
        self.addCleanup(store.close)
        self.assertEqual(store.create_user("meera", "hash"), 3)
        self.assertIsNone(store.create_user("asha", "hash"))        # the UNIQUE constraint is still there

    def test_a_database_older_than_the_avatars_table_gains_it_and_keeps_its_rows(self):
        # The only schema change since Postgres support was the `avatars` table.
        older = "\n".join(s + ";" for s in db._statements(LEGACY_SCHEMA) if "avatars" not in s)
        kw, d = legacy_database(self, older, [r for r in LEGACY_ROWS if "avatars" not in r[0]])
        before = dump(d)
        self.assertNotIn("avatars", before)
        Store(**kw).close()
        after = dump(d)
        self.assertEqual({t: after[t] for t in before}, before)
        self.assertEqual(after["avatars"], (["user", "url"], []))

    def test_the_baseline_is_the_schema_deployed_databases_have(self):
        self.assertEqual(db._statements(migrations.BASELINE), db._statements(LEGACY_SCHEMA))


class NewDatabaseTest(unittest.TestCase):
    def test_a_new_database_gets_every_table_and_every_version(self):
        kw = support.new_database(self)
        store = support.new_store(self, kw)
        d = adapter(self, kw)
        known = [m[0] for m in migrations.MIGRATIONS]
        self.assertEqual(migrations.versions(d), known)
        self.assertEqual(known, list(range(1, len(known) + 1)))
        self.assertEqual(set(store.tables()), LEGACY_TABLES | LATER_TABLES | {"schema_migrations"})
        self.assertEqual({t for t in store.tables() if "user" in store.columns(t)}, set(USER_TABLES))
        rows = d.run(lambda tx: tx.query("SELECT version, name, applied FROM schema_migrations ORDER BY version"))
        self.assertEqual([(v, n) for v, n, _ in rows], [(m[0], m[1]) for m in migrations.MIGRATIONS])
        self.assertIsNotNone(datetime.fromisoformat(rows[0][2]).tzinfo)

    def test_a_second_start_applies_nothing(self):
        kw = support.new_database(self)
        support.new_store(self, kw)
        d = adapter(self, kw)
        first = dump(d)
        support.new_store(self, kw)
        self.assertEqual(dump(d), first)
        self.assertEqual(migrations.apply(d), [])

    def test_upto_stops_early(self):
        d = adapter(self, support.new_database(self))
        self.assertEqual(migrations.apply(d, upto=0), [])
        self.assertEqual(d.tables(), ["schema_migrations"])
        self.assertEqual(migrations.apply(d, upto=1), [1])
        self.assertEqual(migrations.apply(d, upto=1), [])


class RefusalTest(unittest.TestCase):
    def test_a_database_newer_than_the_code_is_refused_and_left_alone(self):
        kw, d = legacy_database(self)
        Store(**kw).close()
        d.run(lambda tx: tx.execute("INSERT INTO schema_migrations (version, name, applied) VALUES (?, ?, ?)",
                                    (NEXT, "from-a-newer-build", TS)))
        d.run(lambda tx: tx.execute("INSERT INTO schema_migrations (version, name, applied) VALUES (?, ?, ?)",
                                    (999, "from-a-much-newer-build", TS)))
        before = dump(d)
        with self.assertRaises(migrations.SchemaError) as caught:
            Store(**kw)
        message = str(caught.exception)
        self.assertEqual(dump(d), before)
        self.assertIn("999", message)
        self.assertIn("Deploy a newer build", message)
        self.assertIn("was not changed", message)
        # Version numbers only: no connection string, no file path, no row content.
        self.assertNotIn(secret_of(kw), message)
        self.assertFalse(re.search(r"postgres|://|@|\.db|asha|from-a-", message), message)
        self.assertIsInstance(caught.exception, RuntimeError)

    def test_a_hole_in_the_recorded_versions_is_refused(self):
        three = [(1, "baseline", migrations.BASELINE),
                 (2, "two", "CREATE TABLE two (x TEXT);"),
                 (3, "three", "CREATE TABLE three (x TEXT);")]
        d = adapter(self, support.new_database(self))
        migrations.apply(d, three, upto=1)
        d.run(lambda tx: tx.execute("INSERT INTO schema_migrations (version, name, applied) VALUES (?, ?, ?)",
                                    (3, "three", TS)))
        before = dump(d)
        with self.assertRaisesRegex(migrations.SchemaError, "not an unbroken run"):
            migrations.apply(d, three)
        self.assertEqual(dump(d), before)
        self.assertNotIn("two", d.tables())


class FailingMigrationTest(unittest.TestCase):
    BROKEN = """
    ALTER TABLE users ADD COLUMN nickname TEXT;
    CREATE TABLE half_made (x TEXT);
    UPDATE users SET nickname = username;
    INSERT INTO no_such_table (x) VALUES (1);
    """
    FIXED = """
    ALTER TABLE users ADD COLUMN nickname TEXT;
    UPDATE users SET nickname = username WHERE password_hash IS NOT NULL;
    """

    def test_a_failing_migration_is_rolled_back_and_not_recorded(self):
        kw, d = legacy_database(self)
        Store(**kw).close()
        before = dump(d)
        with self.assertRaises(Exception) as caught:
            migrations.apply(d, migrations.MIGRATIONS + [(NEXT, "broken", self.BROKEN)])
        self.assertNotIsInstance(caught.exception, migrations.SchemaError)
        # The ALTER, the CREATE and the UPDATE before the bad statement are all undone.
        self.assertEqual(dump(d), before)
        self.assertNotIn("nickname", d.columns("users"))
        self.assertNotIn("half_made", d.tables())
        self.assertEqual(migrations.versions(d), KNOWN)
        # The app still starts on it, and a corrected migration then applies cleanly.
        Store(**kw).close()
        self.assertEqual(migrations.apply(d, migrations.MIGRATIONS + [(NEXT, "fixed", self.FIXED)]), [NEXT])
        self.assertEqual(migrations.versions(d), KNOWN + [NEXT])
        after = dump(d, skip=("users", "schema_migrations"))
        self.assertEqual(after, {t: v for t, v in before.items() if t not in ("users", "schema_migrations")})
        self.assertEqual(d.run(lambda tx: tx.query("SELECT id, username, password_hash, created, nickname FROM users ORDER BY id")),
                         [(1, "asha", "scrypt$1$aaaa$bbbb", TS, "asha"), (2, "ravi-gh", None, TS, None)])

    def test_earlier_migrations_stay_applied_when_a_later_one_fails(self):
        d = adapter(self, support.new_database(self))
        chain = migrations.MIGRATIONS[:1] + [(2, "good", "CREATE TABLE good (x TEXT);"), (3, "broken", self.BROKEN)]
        with self.assertRaises(Exception):
            migrations.apply(d, chain)
        self.assertEqual(migrations.versions(d), [1, 2])
        self.assertIn("good", d.tables())
        self.assertNotIn("half_made", d.tables())

    def test_a_function_migration_gets_the_dialect_and_is_rolled_back_on_error(self):
        d = adapter(self, support.new_database(self))
        seen = []

        def body(tx, dialect):
            seen.append(dialect)
            tx.execute("CREATE TABLE by_function (x TEXT)")
            if len(seen) == 1:
                raise RuntimeError("first try fails")
        chain = migrations.MIGRATIONS[:1] + [(2, "by-function", body)]
        with self.assertRaisesRegex(RuntimeError, "first try"):
            migrations.apply(d, chain)
        self.assertNotIn("by_function", d.tables())
        self.assertEqual(migrations.apply(d, chain), [2])
        self.assertEqual(seen, [d.dialect, d.dialect])
        self.assertIn("by_function", d.tables())


class UpgradeTest(unittest.TestCase):
    """What the first real column addition will look like."""
    ADD = [(len(migrations.MIGRATIONS) + 1, "users-display-name", "ALTER TABLE users ADD COLUMN display_name TEXT;")]

    def test_a_column_is_added_to_a_table_that_has_rows(self):
        kw, d = legacy_database(self)
        migrations.apply(d)
        before = dump(d, skip=("users", "schema_migrations"))
        self.assertEqual(migrations.apply(d, migrations.MIGRATIONS + self.ADD), [self.ADD[0][0]])
        self.assertEqual(d.columns("users"), ["id", "username", "password_hash", "created", "display_name"])
        self.assertEqual(d.run(lambda tx: tx.query("SELECT id, username, display_name FROM users ORDER BY id")),
                         [(1, "asha", None), (2, "ravi-gh", None)])
        self.assertEqual(dump(d, skip=("users", "schema_migrations")), before)
        self.assertEqual(migrations.apply(d, migrations.MIGRATIONS + self.ADD), [])

    def test_every_write_the_store_makes_survives_a_new_column_in_every_table(self):
        # During a deploy the old build keeps serving after the new one has
        # migrated. Its INSERTs name their columns, so an added column must
        # not break any of them (a positional INSERT would fail on SQLite).
        widen = "\n".join(f"ALTER TABLE {t} ADD COLUMN added_later TEXT;" for t in sorted(LEGACY_TABLES))
        chain = migrations.MIGRATIONS + [(len(migrations.MIGRATIONS) + 1, "widen-everything", widen)]
        kw, d = legacy_database(self)
        with mock.patch.object(migrations, "MIGRATIONS", chain):
            store = Store(**kw)
        self.addCleanup(store.close)
        for table in LEGACY_TABLES:
            self.assertIn("added_later", d.columns(table))
        store.save_profile("1", {"role": "frontend"})
        store.save_profile("3", {"role": "backend"})
        store.save_skills("3", {"Array": 1}, {"Easy": 1})
        store.set_progress("3", "two-sum", "attempting")
        store.set_progress("1", "two-sum", "todo")
        store.log_hint("3", "two-sum", 1)
        store.set_cf_handle("3", "someone")
        store.set_cf_handle("1", "tourist2")
        store.set_avatar("3", "https://example.invalid/a.png")
        store.set_avatar("2", "https://example.invalid/b.png")
        self.assertEqual(store.create_user("meera", "hash"), 3)
        self.assertEqual(store.create_user_with_identity("google", "777", "dev"), 4)
        store.create_session("cd" * 32, 3, 10, 20, keep=5)
        store.add_event("signup:addr", 100)
        self.assertIsNone(store.reserve_events([("login-user:meera", 5, 60)], 100))
        store.reserve_events([("login-user:meera", 5, 60)], 100)
        store.release_events(["login-user:meera"], 100)
        self.assertEqual(store.count_events("login-user:meera", 0)[0], 1)
        self.assertEqual(store.get_profile("1"), {"role": "frontend"})
        self.assertEqual(store.get_cf_handle("1"), "tourist2")
        self.assertEqual(store.progress("1")["two-sum"]["status"], "todo")
        store.delete_user(3)
        self.assertIsNone(store.get_profile("3"))


class CfSyncMigrationTest(unittest.TestCase):
    """Version 2: the table that keeps the last Codeforces sync."""

    def test_it_is_added_to_a_database_with_rows_and_changes_none_of_them(self):
        kw = support.new_database(self)
        d = adapter(self, kw)
        self.assertEqual(migrations.apply(d, upto=1), [1])
        for sql, args in LEGACY_ROWS:
            d.run(lambda tx, sql=sql, args=args: tx.execute(sql, args))
        before = dump(d, skip=("schema_migrations",))
        self.assertNotIn("cf_sync", before)

        self.assertEqual(migrations.apply(d, upto=2), [2])

        after = dump(d, skip=("schema_migrations",))
        self.assertEqual({t: after[t] for t in before}, before)
        self.assertEqual(after["cf_sync"], (["user", "synced", "result"], []))
        self.assertEqual(migrations.MIGRATIONS[1][:2], (2, "cf-sync"))
        # The store reads and writes it, and an existing handle is still there without a result.
        store = Store(**kw)
        self.addCleanup(store.close)
        self.assertEqual(store.get_cf_handle("1"), "tourist")
        self.assertIsNone(store.get_cf_sync("1"))
        ts = store.save_cf_sync("1", "petr", {"handle": "petr", "level": 1900})
        self.assertEqual(store.get_cf_sync("1"), {"synced": ts, "result": {"handle": "petr", "level": 1900}})
        self.assertEqual(store.get_cf_handle("1"), "petr")
        store.save_cf_sync("1", "petr", {"handle": "petr", "level": 2000})      # replaced, not appended
        self.assertEqual(len(d.run(lambda tx: tx.query("SELECT * FROM cf_sync"))), 1)
        self.assertIsNone(store.get_cf_sync("2"))


class LcImportMigrationTest(unittest.TestCase):
    """Version 3: the note of the last import by LeetCode username."""

    def test_it_is_added_to_a_database_with_rows_and_changes_none_of_them(self):
        kw = support.new_database(self)
        d = adapter(self, kw)
        self.assertEqual(migrations.apply(d, upto=2), [1, 2])
        for sql, args in LEGACY_ROWS:
            d.run(lambda tx, sql=sql, args=args: tx.execute(sql, args))
        d.run(lambda tx: tx.execute('INSERT INTO cf_sync ("user", synced, result) VALUES (?, ?, ?)',
                                    ("1", "2026-01-01T00:00:00+00:00", "{}")))
        before = dump(d, skip=("schema_migrations",))
        self.assertNotIn("lc_import", before)

        self.assertEqual(migrations.apply(d, upto=3), [3])

        after = dump(d, skip=("schema_migrations",))
        self.assertEqual({t: after[t] for t in before}, before)          # the skills table included: same columns, same rows
        self.assertEqual(after["lc_import"], (["user", "username", "imported", "skills_id"], []))
        self.assertEqual(migrations.MIGRATIONS[2][:2], (3, "lc-import"))
        # The store reads and writes it. Snapshots from before the migration were pasted: no note.
        store = Store(**kw)
        self.addCleanup(store.close)
        self.assertIsNone(store.get_lc_import("1"))
        old = store.get_skills("1")
        store.save_skills("1", {"Trie": 3}, None, lc_username="some_name")
        note = store.get_lc_import("1")
        self.assertEqual((note["username"], note["current"]), ("some_name", True))
        self.assertEqual(note["imported"], store.skills_saved_at("1"))
        self.assertEqual(store.get_skills("1"), ({"Trie": 3}, None))
        store.save_skills("1", old[0], old[1])                           # a paste: the note stays, no longer current
        self.assertEqual((store.get_lc_import("1")["username"], store.get_lc_import("1")["current"]), ("some_name", False))
        store.save_skills("1", {"Trie": 4}, None, lc_username="other-name")   # replaced, not appended
        self.assertEqual(len(d.run(lambda tx: tx.query("SELECT * FROM lc_import"))), 1)
        self.assertEqual((store.get_lc_import("1")["username"], store.get_lc_import("1")["current"]), ("other-name", True))
        self.assertIsNone(store.get_lc_import("2"))
        # It goes with the account: the export has it, and deleting the account removes it.
        self.assertIn("lc_import", USER_TABLES)


class LcCacheMigrationTest(unittest.TestCase):
    """Versions 4 and 5: the shared copy of public LeetCode lists (nobody's
    data), and the per-user note of which "solved" marks an import made."""

    def upgraded(self):
        kw = support.new_database(self)
        d = adapter(self, kw)
        self.assertEqual(migrations.apply(d, upto=3), [1, 2, 3])
        for sql, args in LEGACY_ROWS:
            d.run(lambda tx, sql=sql, args=args: tx.execute(sql, args))
        d.run(lambda tx: tx.execute('INSERT INTO lc_import ("user", username, imported, skills_id) VALUES (?, ?, ?, ?)',
                                    ("1", "some_name", "2026-01-01T00:00:00+00:00", 1)))
        return kw, d, dump(d, skip=("schema_migrations",))

    def test_the_two_shared_tables_are_added_and_no_row_changes(self):
        kw, d, before = self.upgraded()
        self.assertEqual(migrations.apply(d, upto=4), [4])
        after = dump(d, skip=("schema_migrations",))
        self.assertEqual({t: after[t] for t in before}, before)          # the progress table included
        self.assertEqual(after["lc_cache"], (["key", "payload", "fetched", "attempted"], []))
        self.assertEqual(after["lc_problem"], (["slug", "data", "seen"], []))
        self.assertEqual(migrations.MIGRATIONS[3][:2], (4, "lc-cache"))
        # Not anybody's data: no user column, so neither the export nor the account deletion knows them.
        for table in ("lc_cache", "lc_problem"):
            self.assertNotIn("user", d.columns(table))
            self.assertNotIn(table, USER_TABLES)
        self.assertEqual(migrations.apply(d), list(range(5, len(migrations.MIGRATIONS) + 1)))
        store = Store(**kw)
        self.addCleanup(store.close)
        self.assertIsNone(store.cache_get("daily"))
        self.assertEqual(store.cache_claim("daily", 1000, lambda n: 600, ("lc-global", 30, 60)), (None, 1, 0))
        self.assertTrue(store.cache_store("daily", {"date": "2026-01-01"}, 1000, {"made-up-problem": {"title": "Made Up"}}))
        self.assertEqual(store.cache_get("daily"), {"payload": {"date": "2026-01-01"}, "fetched": 1000, "attempted": 1000})
        self.assertEqual(store.known_problems(["made-up-problem", "another"]), {"made-up-problem": {"title": "Made Up"}})
        # Deleting an account leaves the shared rows where they are.
        store.delete_user(1)
        self.assertIsNotNone(store.cache_get("daily"))
        self.assertEqual(len(store.known_problems(["made-up-problem"])), 1)

    def test_the_back_off_columns_are_added_and_no_row_changes(self):
        kw, d, _ = self.upgraded()
        self.assertEqual(migrations.apply(d, upto=5), [4, 5])
        rows = [("daily", '{"date": "2026-01-01"}', 1000, 1000), ("problems:array", None, None, 2000), ("!pause", None, None, 3000)]
        for row in rows:
            d.run(lambda tx, row=row: tx.execute(
                "INSERT INTO lc_cache (key, payload, fetched, attempted) VALUES (?, ?, ?, ?)", row))
        before = dump(d, skip=("schema_migrations",))
        self.assertEqual(migrations.apply(d, upto=6), [6])
        self.assertEqual(migrations.MIGRATIONS[5][:2], (6, "lc-backoff"))
        after = dump(d, skip=("schema_migrations",))
        self.assertEqual({t: after[t] for t in before if t != "lc_cache"}, {t: before[t] for t in before if t != "lc_cache"})
        self.assertEqual(after["lc_cache"], (["key", "payload", "fetched", "attempted", "failures", "hold"],
                                             sorted((r + (0, 0) for r in rows), key=repr)))
        # A build from before the migration still writes its four columns (it keeps serving during a deploy).
        d.run(lambda tx: tx.execute("INSERT INTO lc_cache (key, payload, fetched, attempted) VALUES (?, NULL, NULL, ?) "
                                    "ON CONFLICT(key) DO UPDATE SET attempted = excluded.attempted", ("tags", 4000)))
        store = Store(**kw)
        self.addCleanup(store.close)
        self.assertEqual(store.cache_state("tags"), {"attempted": 4000, "failures": 0, "hold": 0})
        # Rows from before: the copy is still served, nothing is on hold, and the pause that was set still counts.
        self.assertEqual(store.cache_get("daily")["payload"], {"date": "2026-01-01"})
        cap = ("lc-global", 30, 60)
        self.assertEqual(store.cache_claim("daily", 2999, lambda n: 600, cap), ("paused", 0, 0))
        self.assertEqual(store.cache_claim("daily", 3000, lambda n: 600, cap), (None, 1, 0))
        self.assertEqual(store.cache_state("daily"), {"attempted": 3000, "failures": 1, "hold": 3600})
        self.assertNotIn("user", d.columns("lc_cache"))

    def test_the_undone_flag_is_added_and_marks_from_before_stay_marks(self):
        kw, d, _ = self.upgraded()
        self.assertEqual(migrations.apply(d, upto=6), [4, 5, 6])
        d.run(lambda tx: tx.execute('INSERT INTO lc_marked ("user", slug, submitted, marked) VALUES (?, ?, ?, ?)',
                                    ("1", "made-up-one", 1_750_000_000, "2026-01-01T00:00:00+00:00")))
        before = dump(d, skip=("schema_migrations",))
        self.assertEqual(migrations.apply(d, upto=7), [7])
        self.assertEqual(migrations.MIGRATIONS[6][:2], (7, "lc-marked-undone"))
        after = dump(d, skip=("schema_migrations",))
        self.assertEqual({t: after[t] for t in before if t != "lc_marked"}, {t: before[t] for t in before if t != "lc_marked"})
        self.assertEqual(after["lc_marked"], (["user", "slug", "submitted", "marked", "undone"],
                                              [("1", "made-up-one", 1_750_000_000, "2026-01-01T00:00:00+00:00", 0)]))
        store = Store(**kw)
        self.addCleanup(store.close)
        self.assertEqual(list(store.import_marks("1")), ["made-up-one"])                 # still the import's mark
        store.set_progress("1", "made-up-one", "todo")
        self.assertEqual(store.import_marks("1"), {})
        self.assertEqual(d.run(lambda tx: tx.query("SELECT slug, submitted, undone FROM lc_marked")),
                         [("made-up-one", 1_750_000_000, 1)])                            # kept: which submission was acted on
        export = store.export_user(1)["tables"]["lc_marked"]
        self.assertEqual([(m["slug"], m["status_changed_since"]) for m in export], [("made-up-one", True)])
        store.delete_user(1)
        self.assertEqual(d.run(lambda tx: tx.query("SELECT COUNT(*) FROM lc_marked")), [(0,)])

    def test_the_table_of_import_marks_is_added_and_no_row_changes(self):
        kw, d, before = self.upgraded()
        self.assertEqual(migrations.apply(d, upto=4), [4])
        before = dump(d, skip=("schema_migrations",))
        self.assertEqual(migrations.apply(d, upto=5), [5])
        after = dump(d, skip=("schema_migrations",))
        self.assertEqual({t: after[t] for t in before}, before)
        self.assertEqual(after["lc_marked"], (["user", "slug", "submitted", "marked"], []))
        self.assertEqual(migrations.MIGRATIONS[4][:2], (5, "lc-marked"))
        self.assertIn("lc_marked", USER_TABLES)
        store = Store(**kw)
        self.addCleanup(store.close)
        # Statuses from before the migration were set by the user: no note, and they are read as before.
        old = store.progress("1")
        self.assertTrue(old)
        self.assertEqual(store.import_marks("1"), {})
        fresh = next(s for s in ("made-up-one", "made-up-two") if s not in old)
        self.assertEqual(store.mark_solved_from_import("1", {fresh: 1_750_000_000}), {fresh: None})
        self.assertEqual(store.progress("1")[fresh]["status"], "solved")
        self.assertEqual(store.import_marks("1")[fresh]["submitted"], 1_750_000_000)
        self.assertEqual({s: r for s, r in store.progress("1").items() if s != fresh}, old)
        # The user's own change takes the note away again; another user never had one.
        store.set_progress("1", fresh, "todo")
        self.assertEqual(store.import_marks("1"), {})
        self.assertEqual(store.import_marks("2"), {})
        # The same submission does not mark it again; a later one does. It goes with the account.
        self.assertEqual(store.mark_solved_from_import("1", {fresh: 1_750_000_000}), {})
        self.assertEqual(store.mark_solved_from_import("1", {fresh: 1_750_000_000 + 10 ** 9}), {fresh: "todo"})
        self.assertEqual(len(store.import_marks("1")), 1)
        store.delete_user(1)
        self.assertEqual(d.run(lambda tx: tx.query("SELECT COUNT(*) FROM lc_marked")), [(0,)])


class TwoStartsAtOnceTest(unittest.TestCase):
    def race(self, work, n=2):
        barrier, errors, results = threading.Barrier(n), [], []

        def go(i):
            try:
                barrier.wait(timeout=10)
                results.append(work(i))
            except BaseException as e:      # reported below, in the test's own thread
                errors.append(e)
        threads = [threading.Thread(target=go, args=(i,)) for i in range(n)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=30)
        self.assertEqual(errors, [])
        self.assertEqual(len(results), n)
        return results

    def test_a_slow_migration_is_applied_by_exactly_one_of_two_starters(self):
        kw = support.new_database(self)
        ran = []

        def slow(tx, dialect):
            ran.append(dialect)
            tx.execute("CREATE TABLE slow_one (x TEXT)")      # not IF NOT EXISTS: a second run would fail
            time.sleep(0.3)
        chain = migrations.MIGRATIONS[:1] + [(2, "slow", slow)]
        adapters = [adapter(self, kw) for _ in range(2)]      # two connections, as two processes would have
        results = self.race(lambda i: migrations.apply(adapters[i], chain))
        self.assertEqual(sorted(v for applied in results for v in applied), [1, 2])   # each version once in total
        self.assertEqual(len(ran), 1)
        self.assertEqual(migrations.versions(adapters[0]), [1, 2])
        rows = adapters[0].run(lambda tx: tx.query("SELECT COUNT(*) FROM schema_migrations"))
        self.assertEqual(rows, [(2,)])

    def test_two_stores_opening_a_new_database_together_both_start(self):
        kw = support.new_database(self)
        stores = self.race(lambda i: Store(**kw), n=3)
        for store in stores:
            self.addCleanup(store.close)
        self.assertEqual(migrations.versions(adapter(self, kw)), [m[0] for m in migrations.MIGRATIONS])
        self.assertTrue(all(s.ping() for s in stores))


class MigrationListTest(unittest.TestCase):
    """Pure checks: no database."""

    def test_versions_are_one_to_n_and_names_are_unique(self):
        migrations.check(migrations.MIGRATIONS)
        self.assertEqual(migrations.MIGRATIONS[0][:2], (1, "baseline"))
        for bad in ([(2, "a", "")], [(1, "a", ""), (3, "b", "")], [(1, "a", ""), (1, "b", "")],
                    [(2, "a", ""), (1, "b", "")], [(1, "a", ""), (2, "a", "")]):
            with self.assertRaises(ValueError):
                migrations.check(bad)
            with self.assertRaises(ValueError):
                migrations.apply(None, bad)          # refused before the database is touched

    def test_the_baseline_only_creates_what_is_missing(self):
        # It runs on databases that already hold data, so it may contain
        # nothing but CREATE ... IF NOT EXISTS: no ALTER, UPDATE, DELETE or DROP.
        statements = db._statements(migrations.BASELINE)
        self.assertEqual(len(statements), 11)
        for statement in statements:
            self.assertRegex(statement, r"^CREATE (TABLE|INDEX) IF NOT EXISTS ")
            self.assertNotRegex(statement, r"(?i)\b(ALTER|UPDATE|DELETE|DROP|INSERT|TRUNCATE)\b")

    def test_the_baseline_is_frozen(self):
        # A shipped migration is never edited: databases that already recorded
        # it would not get the edit. Change the schema with a NEW migration.
        # (Comments may change; the statements may not.)
        digest = hashlib.sha256("\n".join(db._statements(migrations.BASELINE)).encode()).hexdigest()
        self.assertEqual(digest, "76b75cda2a5f46733853112b72ee6753382fceb9583f3478a74e7bc78f318967")

    def test_no_insert_relies_on_column_positions(self):
        # `INSERT INTO t VALUES (...)` breaks on SQLite the moment a migration
        # adds a column to t. Every INSERT must name its columns.
        for path in sorted((ROOT / "prepgap").glob("*.py")):
            found = re.findall(r"(?i)INSERT\s+INTO\s+\w+\s+VALUES", path.read_text(encoding="utf-8"))
            self.assertEqual(found, [], path.name)

    def test_migrations_never_use_executescript(self):
        # sqlite3's executescript commits first, which would take a migration
        # out of its transaction.
        for name in ("db.py", "migrations.py", "store.py"):
            code = (ROOT / "prepgap" / name).read_text(encoding="utf-8")
            self.assertNotIn(".executescript(", code, name)


if __name__ == "__main__":
    unittest.main()
