"""Deployment pieces: the database adapters (db.py), /healthz, and the
production start-up rules (config.py). No network: the Postgres adapter is
driven with fake connections here. Running the whole suite against a real
Postgres is a separate, opt-in run (see support.py).
"""
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import psycopg
from fastapi.testclient import TestClient

import support
from prepgap import auth, config, db, migrations, web
from prepgap.store import Store

ROOT = pathlib.Path(__file__).parent.parent
# Shaped like a Neon string; the host does not exist and nothing connects to it.
FAKE_URL = "postgresql://someone:NOT-A-REAL-PASSWORD@db.invalid/prepgap"
PROD = {"PREPGAP_ENV": "production", "DATABASE_URL": FAKE_URL, "PREPGAP_BASE_URL": "https://prepgap.example"}


class PlaceholderTest(unittest.TestCase):
    def test_question_marks_become_format_placeholders(self):
        self.assertEqual(db.to_format_style("SELECT a FROM t WHERE b = ? AND c > ?"),
                         "SELECT a FROM t WHERE b = %s AND c > %s")

    def test_quoted_text_is_not_a_placeholder(self):
        self.assertEqual(db.to_format_style("""SELECT 'why?', "odd?name" FROM t WHERE x = ?"""),
                         """SELECT 'why?', "odd?name" FROM t WHERE x = %s""")

    def test_percent_is_doubled_so_psycopg_reads_it_as_text(self):
        self.assertEqual(db.to_format_style("SELECT x FROM t WHERE x LIKE 'a%' AND y = ?"),
                         "SELECT x FROM t WHERE x LIKE 'a%%' AND y = %s")

    def test_schema_script_is_split_into_statements(self):
        got = db._statements("-- a comment; with a semicolon\nCREATE TABLE a (x TEXT);\n\nCREATE INDEX i\n  ON a (x);\n")
        self.assertEqual(got, ["CREATE TABLE a (x TEXT)", "CREATE INDEX i\n  ON a (x)"])


class SqliteAdapterTest(unittest.TestCase):
    def setUp(self):
        self.d = db.Sqlite(":memory:")
        self.addCleanup(self.d.close)
        self.create = lambda tx: tx.execute(f"CREATE TABLE IF NOT EXISTS t (id {self.d.AUTOID}, name TEXT UNIQUE)")
        self.d.schema_change(self.create)

    def test_schema_is_idempotent_and_ids_autoincrement(self):
        self.d.schema_change(self.create)
        ids = [self.d.run(lambda tx: tx.query("INSERT INTO t (name) VALUES (?) RETURNING id", (n,)))[0][0] for n in "ab"]
        self.assertEqual(ids, [1, 2])
        self.assertEqual((self.d.tables(), self.d.columns("t")), (["t"], ["id", "name"]))

    def test_a_failed_transaction_leaves_nothing_behind(self):
        def both(tx):
            tx.execute("INSERT INTO t (name) VALUES (?)", ("first",))
            tx.execute("INSERT INTO t (name) VALUES (?)", ("first",))     # UNIQUE refuses this one
        with self.assertRaises(db.IntegrityError):
            self.d.run(both)
        self.assertEqual(self.d.run(lambda tx: tx.query("SELECT COUNT(*) FROM t")), [(0,)])

    def test_a_failed_schema_change_leaves_nothing_behind(self):
        # Under run() the ALTER would be committed on its own (sqlite3 does not
        # open a transaction for DDL); schema_change must undo it.
        def half(tx):
            tx.execute("ALTER TABLE t ADD COLUMN extra TEXT")
            tx.execute("CREATE TABLE other (x TEXT)")
            tx.execute("INSERT INTO t (name) VALUES (?)", ("kept?",))
            raise RuntimeError("stop")
        with self.assertRaisesRegex(RuntimeError, "stop"):
            self.d.schema_change(half)
        self.assertEqual((self.d.tables(), self.d.columns("t")), (["t"], ["id", "name"]))
        self.assertEqual(self.d.run(lambda tx: tx.query("SELECT COUNT(*) FROM t")), [(0,)])
        self.assertEqual(self.d.schema_change(lambda tx: 7), 7)      # the adapter is still usable

    def test_columns_refuses_a_name_that_is_not_a_table(self):
        with self.assertRaises(ValueError):
            self.d.columns("t); DROP TABLE t; --")


class FakeConn:
    """Just enough of a psycopg connection. `script` lists what each execute
    does: an exception to raise, or rows to return."""

    def __init__(self, script=()):
        self.script, self.sql, self.closed = list(script), [], False
        self.commits = self.rollbacks = 0

    def execute(self, sql, args=()):
        self.sql.append(sql)
        step = self.script.pop(0) if self.script else []
        if isinstance(step, Exception):
            raise step
        return mock.Mock(fetchall=lambda: step)

    def commit(self):
        self.commits += 1

    def rollback(self):
        self.rollbacks += 1

    def close(self):
        self.closed = True


class PostgresAdapterTest(unittest.TestCase):
    def adapter(self, *conns):
        self.made = list(conns)
        self.opened = []

        def connect():
            self.opened.append(self.made.pop(0))
            return self.opened[-1]
        return db.Postgres(FAKE_URL, connect=connect)

    def test_placeholders_are_translated_and_the_connection_is_reused(self):
        conn = FakeConn([[(7,)], []])
        d = self.adapter(conn)
        self.assertEqual(d.run(lambda tx: tx.query("SELECT ? + 1", (6,))), [(7,)])
        d.run(lambda tx: tx.execute("DELETE FROM t WHERE x = ?", (1,)))
        self.assertEqual(conn.sql, ["SELECT %s + 1", "DELETE FROM t WHERE x = %s"])
        self.assertEqual((conn.commits, len(self.opened)), (2, 1))

    def test_a_dropped_connection_is_replaced_and_the_transaction_runs_again(self):
        # What a suspended Neon database looks like: the kept connection fails on first use.
        dead, fresh = FakeConn([psycopg.OperationalError("server closed the connection")]), FakeConn([[(1,)]])
        d = self.adapter(dead, fresh)
        self.assertEqual(d.run(lambda tx: tx.query("SELECT 1")), [(1,)])
        self.assertTrue(dead.closed)
        self.assertEqual((dead.commits, fresh.commits), (0, 1))

    def test_no_retry_once_a_statement_has_run(self):
        # The first INSERT was accepted, then the line dropped. Running the
        # function again could insert twice, so the caller gets an error.
        conn, spare = FakeConn([[], psycopg.OperationalError("gone")]), FakeConn()
        d = self.adapter(conn, spare)

        def two(tx):
            tx.execute("INSERT INTO t VALUES (?)", (1,))
            tx.execute("INSERT INTO t VALUES (?)", (2,))
        with self.assertLogs("prepgap.db", "WARNING") as logs:
            with self.assertRaises(db.Unavailable):
                d.run(two)
        self.assertEqual(self.opened, [conn])                      # the spare was never opened
        self.assertNotIn("gone", "".join(logs.output))             # the driver's message is not logged

    def test_two_failures_in_a_row_mean_unavailable(self):
        def connect():
            raise psycopg.OperationalError("could not translate host name db.invalid")
        d = db.Postgres(FAKE_URL, connect=connect)
        with self.assertLogs("prepgap.db", "WARNING") as logs:
            with self.assertRaises(db.Unavailable) as caught:
                d.run(lambda tx: tx.query("SELECT 1"))
        self.assertEqual(str(caught.exception), "")
        self.assertNotIn("db.invalid", "".join(logs.output))

    def test_constraint_violation_rolls_back_and_keeps_the_connection(self):
        conn = FakeConn([psycopg.errors.UniqueViolation("Key (username)=(asha) already exists"), [(1,)]])
        d = self.adapter(conn)
        with self.assertRaises(db.IntegrityError) as caught:
            d.run(lambda tx: tx.execute("INSERT INTO users VALUES (?)", ("asha",)))
        self.assertNotIn("asha", str(caught.exception))
        self.assertEqual((conn.rollbacks, conn.closed), (1, False))
        d.run(lambda tx: tx.query("SELECT 1"))                     # same connection, still usable
        self.assertEqual(len(self.opened), 1)

    def test_idle_connections_are_dropped_before_neon_would_drop_them(self):
        old, new = FakeConn(), FakeConn()
        d = self.adapter(old, new)
        d.run(lambda tx: tx.query("SELECT 1"))
        with mock.patch.object(db.time, "monotonic", lambda: 10 ** 9):    # much later
            d.run(lambda tx: tx.query("SELECT 1"))
        self.assertTrue(old.closed)
        self.assertEqual(self.opened, [old, new])
        d.close()
        self.assertTrue(new.closed)

    def test_a_schema_change_checks_the_encoding_then_takes_the_start_up_lock(self):
        conn = FakeConn([[("UTF8",)], [], [(5,)]])
        d = self.adapter(conn)
        self.assertEqual(d.schema_change(lambda tx: tx.query("SELECT ?", (5,))), [(5,)])
        self.assertEqual(conn.sql[0], "SHOW server_encoding")
        self.assertIn("pg_advisory_xact_lock", conn.sql[1])
        self.assertEqual((conn.sql[2:], conn.commits), (["SELECT %s"], 1))

    def test_a_failed_schema_change_is_rolled_back(self):
        conn = FakeConn([[("UTF8",)]])
        d = self.adapter(conn)

        def boom(tx):
            tx.execute("ALTER TABLE t ADD COLUMN x TEXT")
            raise ValueError("bad migration")
        with self.assertRaises(ValueError):
            d.schema_change(boom)
        self.assertEqual((conn.commits, conn.rollbacks), (0, 1))

    def test_a_new_database_gets_the_baseline_in_one_transaction(self):
        # SHOW, lock, CREATE version table, SELECT (no rows), baseline, INSERT version.
        conn = FakeConn([[("UTF8",)]])
        d = self.adapter(conn)
        script = "-- note\nCREATE TABLE IF NOT EXISTS t (id {autoid}, n TEXT);\nCREATE INDEX IF NOT EXISTS i ON t (n);"
        self.assertEqual(migrations.apply(d, [(1, "baseline", script)]), [1])
        self.assertEqual(conn.sql[0], "SHOW server_encoding")
        self.assertIn("pg_advisory_xact_lock", conn.sql[1])
        self.assertIn("CREATE TABLE IF NOT EXISTS schema_migrations", conn.sql[2])
        self.assertEqual(conn.sql[3], "SELECT version FROM schema_migrations")
        self.assertEqual(conn.sql[4], "CREATE TABLE IF NOT EXISTS t (id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY, n TEXT)")
        self.assertEqual(conn.sql[5], "CREATE INDEX IF NOT EXISTS i ON t (n)")
        self.assertTrue(conn.sql[6].startswith("INSERT INTO schema_migrations (version, name, applied) VALUES (%s, %s, %s)"))
        self.assertEqual((len(conn.sql), conn.commits, conn.rollbacks), (7, 1, 0))

    def test_an_up_to_date_database_is_sent_no_schema_statement(self):
        # A normal start: four statements, none of them from a migration.
        conn = FakeConn([[("UTF8",)], [], [], [(m[0],) for m in migrations.MIGRATIONS]])
        d = self.adapter(conn)
        self.assertEqual(migrations.apply(d), [])
        self.assertEqual((len(conn.sql), conn.commits), (4, 1))
        self.assertEqual(conn.sql[3], "SELECT version FROM schema_migrations")
        self.assertFalse([s for s in conn.sql if s.startswith(("ALTER", "INSERT", "UPDATE", "DELETE", "DROP"))])

    def test_a_newer_database_is_refused_before_any_migration_statement(self):
        conn = FakeConn([[("UTF8",)], [], [], [(1,), (2,)]])
        d = self.adapter(conn)
        with self.assertRaises(migrations.SchemaError) as caught:
            migrations.apply(d, [(1, "baseline", "CREATE TABLE IF NOT EXISTS t (n TEXT);")])
        self.assertEqual((len(conn.sql), conn.commits, conn.rollbacks), (4, 0, 1))
        self.assertNotIn("NOT-A-REAL-PASSWORD", str(caught.exception))
        self.assertNotIn("db.invalid", str(caught.exception))

    def test_a_database_that_is_not_utf8_is_refused(self):
        d = self.adapter(FakeConn([[("SQL_ASCII",)]]))
        with self.assertRaisesRegex(RuntimeError, "UTF8"):
            d.schema_change(lambda tx: tx.execute("CREATE TABLE IF NOT EXISTS t (n TEXT)"))
        with self.assertRaisesRegex(RuntimeError, "UTF8"):
            migrations.apply(self.adapter(FakeConn([[("SQL_ASCII",)]])))

    def test_tls_is_required_when_asked_and_a_stricter_setting_is_kept(self):
        self.assertEqual(db.pg_conninfo(FAKE_URL, require_tls=True)["sslmode"], "require")
        self.assertEqual(db.pg_conninfo(FAKE_URL + "?sslmode=disable", require_tls=True)["sslmode"], "require")
        self.assertEqual(db.pg_conninfo(FAKE_URL + "?sslmode=verify-full", require_tls=True)["sslmode"], "verify-full")
        self.assertNotIn("sslmode", db.pg_conninfo(FAKE_URL, require_tls=False))       # a local test server has no TLS
        self.assertEqual(db.pg_conninfo(FAKE_URL, False)["connect_timeout"], 15)


class EngineChoiceTest(unittest.TestCase):
    def test_store_needs_one_of_the_two(self):
        with self.assertRaises(ValueError):
            Store()

    def test_without_database_url_the_app_uses_the_sqlite_file(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "local.db")
            with mock.patch.dict(os.environ, {"PREPGAP_DB": path}, clear=True):
                app = web.create_app()
            self.addCleanup(app.state.store.close)
            self.assertEqual(app.state.store.dialect, "sqlite")
            self.assertTrue(os.path.exists(path))

    def test_database_url_selects_postgres_and_production_asks_for_tls(self):
        for env, tls in (({"DATABASE_URL": FAKE_URL}, False), (PROD, True)):
            with mock.patch.dict(os.environ, env, clear=True), mock.patch.object(web, "Store") as store:
                web.create_app()
            store.assert_called_once_with(database_url=FAKE_URL, require_tls=tls)


class HealthTest(unittest.TestCase):
    def setUp(self):
        self.app = support.new_app(self)
        self.c = TestClient(self.app)

    def test_ok_without_a_session(self):
        r = self.c.get("/healthz")
        self.assertEqual((r.status_code, r.json()), (200, {"ok": True}))
        self.assertEqual(r.headers["cache-control"], "no-store")
        self.assertNotIn("set-cookie", r.headers)

    def test_503_and_no_detail_when_the_database_is_down(self):
        with mock.patch.object(self.app.state.store, "ping", side_effect=db.Unavailable()):
            with self.assertLogs("prepgap", "WARNING"):
                r = self.c.get("/healthz")
        self.assertEqual((r.status_code, r.json()), (503, {"ok": False}))

    def test_a_database_outage_is_a_503_the_page_can_show(self):
        fast = mock.patch.object(auth, "SCRYPT_N", 2 ** 4)
        fast.start()
        self.addCleanup(fast.stop)
        self.c.post("/api/auth/signup", json={"username": "asha", "password": "correct horse battery"})
        store = self.app.state.store
        # Once inside a route, once in the middleware's session lookup.
        for method in ("get_profile", "session_user"):
            with mock.patch.object(store, method, side_effect=db.Unavailable()):
                r = self.c.get("/api/me/report")
            self.assertEqual((r.status_code, r.json()), (503, {"detail": web.DB_DOWN}), method)
            self.assertEqual(r.headers["retry-after"], "5")
            self.assertIn("content-security-policy", r.headers)        # still passes through the guard
        # The page's first question gets the same answer, so it knows to ask again in five seconds (net.js).
        with mock.patch.object(store, "session_user", side_effect=db.Unavailable()):
            r = self.c.get("/api/auth/me")
        self.assertEqual((r.status_code, r.json(), r.headers["retry-after"]), (503, {"detail": web.DB_DOWN}, "5"))
        # Without a cookie that question never reaches the database, which is why the page warms it through /healthz.
        with mock.patch.object(store, "session_user", side_effect=db.Unavailable()):
            self.assertEqual(TestClient(self.app).get("/api/auth/me").json(), {"user": None})


class ProductionRulesTest(unittest.TestCase):
    def test_complete_settings_pass(self):
        self.assertEqual(config.production_problems(PROD), [])

    def test_each_missing_or_bad_setting_is_named(self):
        cases = {"DATABASE_URL is not set": {"DATABASE_URL": ""},
                 "DATABASE_URL must start with postgresql://": {"DATABASE_URL": "sqlite:///x.db"},
                 "PREPGAP_BASE_URL is not set": {"PREPGAP_BASE_URL": " "},
                 "it must be https in production": {"PREPGAP_BASE_URL": "http://localhost"},
                 "no path": {"PREPGAP_BASE_URL": "https://prepgap.example/app"}}
        for expected, change in cases.items():
            problems = config.production_problems({**PROD, **change})
            self.assertEqual(len(problems), 1, expected)
            self.assertIn(expected, problems[0])
        both = config.refusal(config.production_problems({"PREPGAP_ENV": "production"}))
        self.assertIn("DATABASE_URL", both)
        self.assertIn("PREPGAP_BASE_URL", both)

    def test_the_database_password_is_never_in_the_message(self):
        text = config.refusal(config.production_problems({**PROD, "DATABASE_URL": "mysql://u:NOT-A-REAL-PASSWORD@h/d"}))
        self.assertNotIn("NOT-A-REAL-PASSWORD", text)

    def test_create_app_refuses_and_creates_no_sqlite_file(self):
        with tempfile.TemporaryDirectory() as d:
            env = {"PREPGAP_ENV": "production", "PREPGAP_DB": os.path.join(d, "x.db")}
            with mock.patch.dict(os.environ, env, clear=True):
                with self.assertRaisesRegex(RuntimeError, "DATABASE_URL is not set"):
                    web.create_app()
            self.assertEqual(os.listdir(d), [])

    def test_serve_exits_with_the_reasons_before_starting(self):
        env = {"PATH": os.environ.get("PATH", ""), "PREPGAP_ENV": "production", "PORT": "1"}
        r = subprocess.run([sys.executable, "-m", "prepgap", "serve"], cwd=ROOT, env=env,
                           capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 1)
        self.assertIn("will not start", r.stderr)
        self.assertIn("DATABASE_URL is not set", r.stderr)
        self.assertIn("PREPGAP_BASE_URL is not set", r.stderr)
        self.assertNotIn("Traceback", r.stderr)

    def test_server_options(self):
        self.assertEqual(config.server_options({}), {"host": "127.0.0.1", "port": 8000, "proxy_headers": False})
        self.assertEqual(config.server_options({"PORT": "9999"}, host="0.0.0.0", port=8123),
                         {"host": "0.0.0.0", "port": 8123, "proxy_headers": False})
        # Production no longer hands X-Forwarded-For to uvicorn (which believes
        # the FIRST, client-writable entry): the app reads the header itself,
        # from the right. See test_hardening.ForwardedForProductionTest.
        self.assertEqual(config.server_options({**PROD, "PORT": "10000"}),
                         {"host": "0.0.0.0", "port": 10000, "proxy_headers": False})


class ForwardedForTest(unittest.TestCase):
    """Outside production nobody reads X-Forwarded-For: not uvicorn
    (config.server_options) and not the app (web.client_ip)."""

    def test_a_made_up_forwarded_address_does_not_dodge_the_limit(self):
        for p in (mock.patch.object(auth, "SCRYPT_N", 2 ** 4), mock.patch.object(auth, "MAX_FAILS_PER_IP", 2)):
            p.start()
            self.addCleanup(p.stop)
        c = TestClient(support.new_app(self))
        codes = [c.post("/api/auth/login", json={"username": f"user{i}", "password": "wrong password"},
                        headers={"X-Forwarded-For": f"203.0.113.{i}"}).status_code for i in range(3)]
        self.assertEqual(codes, [401, 401, 429])


class BlueprintTest(unittest.TestCase):
    """render.yaml and requirements.txt are read as text: no YAML library needed."""

    def test_render_yaml_matches_the_app(self):
        text = (ROOT / "render.yaml").read_text()
        for needed in ("type: web", "runtime: python", "plan: free", "healthCheckPath: /healthz",
                       "buildCommand: pip install -r requirements.txt",
                       "startCommand: python -m prepgap serve --host 0.0.0.0 --port $PORT"):
            self.assertIn(needed, text)
        self.assertNotRegex(text, r"(?m)^databases:")
        this = "%d.%d" % sys.version_info[:2]
        self.assertRegex(text, r"key: PYTHON_VERSION\s+value: \"?%s\.\d+" % this.replace(".", r"\."))
        # Secrets are asked for in the dashboard (sync: false), never written here.
        for key in ("DATABASE_URL", "PREPGAP_BASE_URL", "GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET",
                    "GITHUB_CLIENT_ID", "GITHUB_CLIENT_SECRET"):
            self.assertRegex(text, r"key: %s\s+sync: false" % key)
        self.assertNotRegex(text, r"://[^\s/]+@")          # no connection string with credentials

    def test_requirements_are_pinned(self):
        lines = [l.split("#")[0].strip() for l in (ROOT / "requirements.txt").read_text().splitlines()]
        lines = [l for l in lines if l]
        self.assertTrue(any(l.startswith("psycopg[binary]==") for l in lines))
        for line in lines:
            self.assertIn("==", line)


if __name__ == "__main__":
    unittest.main()
