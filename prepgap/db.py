"""The two database engines behind Store: SQLite (local use, tests) and
Postgres (deployment, e.g. Neon).

Store writes every query ONCE, in one SQL dialect, and hands it to one of the
two adapters below. Only what really differs between the engines lives here:

  placeholders    Store writes `?`; psycopg wants `%s` (see to_format_style).
  auto ids        `{autoid}` in a migration becomes AUTOINCREMENT or IDENTITY.
  schema changes  schema_change(): one transaction under an engine-level lock.
  connections     SQLite: one connection and a lock. Postgres: a few short-lived
                  connections that are replaced when the server dropped them.
  errors          both drivers' errors become IntegrityError / Unavailable.
  introspection   tables() and columns() (used by tests that guard the schema).

What does NOT differ, so needs no adapter code:
  upsert          `INSERT ... ON CONFLICT (col) DO UPDATE SET x = excluded.x`
                  is the same text in SQLite (3.24+) and Postgres.
  new row ids     `INSERT ... RETURNING id` works in SQLite (3.35+) and Postgres.
  timestamps      Store computes them in Python (ISO text, or whole seconds as
                  an integer) and stores plain values, so no engine's date
                  functions or time zone settings are involved.

Values are always passed as parameters, in both adapters. Nothing in this file
builds SQL from a value.
"""
import functools
import logging
import sqlite3
import threading
import time

log = logging.getLogger("prepgap.db")


class IntegrityError(Exception):
    """A UNIQUE / PRIMARY KEY constraint refused the write. Carries no detail:
    the driver's own message can quote the offending value (a username)."""


class Unavailable(Exception):
    """The database could not be reached (after one retry). The web layer
    answers 503. Carries no detail: a driver message can name the host."""


@functools.lru_cache(maxsize=256)
def to_format_style(sql: str) -> str:
    """Rewrite `?` placeholders as psycopg's `%s`.

    A `?` inside a quoted SQL string is text, not a placeholder, and is left
    alone. A literal `%` is doubled, because psycopg reads a single `%` as the
    start of a placeholder. This only moves placeholder MARKERS around: the
    values still travel separately from the SQL text.
    """
    out, quote = [], None
    for ch in sql:
        if quote:
            quote = None if ch == quote else quote
        elif ch in "'\"":
            quote = ch
        elif ch == "?":
            out.append("%s")
            continue
        out.append("%%" if ch == "%" else ch)
    return "".join(out)


# --- SQLite ---------------------------------------------------------------------
class _SqliteTx:
    def __init__(self, conn: sqlite3.Connection):
        self._conn = conn

    def execute(self, sql: str, args: tuple = ()) -> None:
        self._conn.execute(sql, args)

    def query(self, sql: str, args: tuple = ()) -> list[tuple]:
        return self._conn.execute(sql, args).fetchall()


class Sqlite:
    dialect = "sqlite"
    # AUTOINCREMENT: an id is never handed out twice, so rows that somehow
    # outlived a deleted account can never become a new user's data.
    AUTOID = "INTEGER PRIMARY KEY AUTOINCREMENT"

    def __init__(self, path: str):
        # One connection for the object's lifetime: a ":memory:" database
        # disappears when its connection closes, so reconnecting per call
        # would lose everything. check_same_thread=False + a lock lets a
        # threaded web server share that one connection safely.
        self._conn = sqlite3.connect(path, check_same_thread=False)
        self._lock = threading.Lock()

    def schema_change(self, fn):
        """Call fn(tx) inside ONE transaction that may change the schema, and
        return its result (used by migrations.py).

        Not run(): Python's sqlite3 opens a transaction by itself only before
        INSERT/UPDATE/DELETE, so under run() each CREATE or ALTER would be
        committed on its own and a migration that failed half-way would stay
        half applied. An explicit BEGIN makes the DDL part of the transaction.
        IMMEDIATE takes the file's write lock at once: a second process that
        starts at the same moment waits here (up to sqlite3's 5 s default,
        then fails with "database is locked"; starting it again is safe) and
        afterwards sees what the first one did.
        """
        with self._lock:
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                result = fn(_SqliteTx(self._conn))
                self._conn.commit()
                return result
            except BaseException:
                self._conn.rollback()
                raise

    def run(self, fn):
        """Call fn(tx) inside ONE transaction and return its result."""
        try:
            # `with self._conn` commits on success and rolls back on an exception.
            with self._lock, self._conn:
                return fn(_SqliteTx(self._conn))
        except sqlite3.IntegrityError as e:
            raise IntegrityError() from e

    def tables(self) -> list[str]:
        return [r[0] for r in self.run(lambda tx: tx.query(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"))]

    def columns(self, table: str) -> list[str]:
        if table not in self.tables():       # the name goes into the SQL text below, so it must be a real table
            raise ValueError(f"no such table: {table!r}")
        return [r[1] for r in self.run(lambda tx: tx.query(f"PRAGMA table_info({table})"))]

    def close(self) -> None:
        self._conn.close()


# --- Postgres -------------------------------------------------------------------
def pg_conninfo(url: str, require_tls: bool) -> dict:
    """DATABASE_URL as connection parameters, with our two safety settings."""
    from psycopg.conninfo import conninfo_to_dict
    params = conninfo_to_dict(url)
    # The connection crosses the public internet to the database host, and it
    # carries the database password and every row. `require` = refuse to talk
    # without TLS. (libpq's own default, `prefer`, silently falls back to
    # plaintext.) A stricter setting in the URL (verify-full) is kept.
    if require_tls and params.get("sslmode") not in ("require", "verify-ca", "verify-full"):
        params["sslmode"] = "require"
    # A suspended Neon database needs a moment to wake up; without a limit a
    # dead host would hang a worker thread for minutes.
    params.setdefault("connect_timeout", 15)
    return params


class _PgTx:
    def __init__(self, conn):
        self._conn = conn
        self.completed = 0      # statements the server has answered in this transaction

    def execute(self, sql: str, args: tuple = ()) -> None:
        self._conn.execute(to_format_style(sql), args)
        self.completed += 1

    def query(self, sql: str, args: tuple = ()) -> list[tuple]:
        rows = self._conn.execute(to_format_style(sql), args).fetchall()
        self.completed += 1
        return rows


class Postgres:
    """Short-lived connections, a few kept warm.

    Why not one long-lived connection, as with SQLite: a hosted Postgres drops
    connections. Neon suspends its compute after 5 idle minutes and every open
    connection dies with it; the next query on such a connection fails. So:
      - a returned connection is kept for reuse (a new TLS connection costs
        far more than a query), but only MAX_IDLE of them and only for
        MAX_IDLE_SECONDS, which is below Neon's 5 minutes;
      - if the FIRST statement of a transaction fails with a connection error,
        the connection is thrown away and the whole transaction runs once more
        on a fresh one. Nothing had been done yet, so running it again cannot
        apply anything twice. A failure later in the transaction (or at
        COMMIT) is NOT retried: we could not know what the server applied.
    MAX_OPEN caps how many connections this process holds at once, so a burst
    of requests cannot exhaust the database's connection limit.
    (psycopg_pool is the maintained library for this job and the right choice
    once there is more traffic; this is ~60 readable lines instead of a
    dependency. PROVISIONAL numbers.)
    """
    dialect = "postgres"
    # An identity column draws from a sequence, which never hands a value out
    # twice: the same guarantee AUTOINCREMENT gives on SQLite. ALWAYS = an
    # INSERT cannot choose its own id.
    AUTOID = "BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY"
    MAX_OPEN = 5
    MAX_IDLE = 2
    MAX_IDLE_SECONDS = 240
    # Any fixed number: all prepgap processes use the same one to take turns
    # changing the schema (see schema_change).
    SCHEMA_LOCK = 0x70726570

    def __init__(self, url: str, require_tls: bool = False, connect=None):
        import psycopg   # imported here: local SQLite use never needs the driver installed
        self._errors = psycopg
        params = pg_conninfo(url, require_tls)
        # prepare_threshold=None: never use server-side prepared statements.
        # Neon's pooled connection string goes through PgBouncer, which hands
        # each transaction to whichever server connection is free; a statement
        # prepared on one of them does not exist on the next.
        self._connect = connect or (lambda: psycopg.connect(**params, prepare_threshold=None))
        self._idle: list[tuple[object, float]] = []
        self._lock = threading.Lock()
        self._slots = threading.BoundedSemaphore(self.MAX_OPEN)

    # -- connection bookkeeping --
    def _checkout(self):
        while True:
            with self._lock:
                if not self._idle:
                    break
                conn, since = self._idle.pop()
            if not conn.closed and time.monotonic() - since < self.MAX_IDLE_SECONDS:
                return conn
            self._discard(conn)
        return self._connect()

    def _checkin(self, conn) -> None:
        with self._lock:
            if len(self._idle) < self.MAX_IDLE:
                self._idle.append((conn, time.monotonic()))
                return
        self._discard(conn)

    @staticmethod
    def _discard(conn) -> None:
        try:
            conn.close()
        except Exception:      # it is being thrown away because it is broken
            pass

    def _drop_idle(self) -> None:
        with self._lock:
            idle, self._idle = self._idle, []
        for conn, _ in idle:
            self._discard(conn)

    def run(self, fn):
        """Call fn(tx) inside ONE transaction and return its result."""
        with self._slots:
            for attempt in (1, 2):
                conn, tx = None, None
                try:
                    conn = self._checkout()
                    tx = _PgTx(conn)
                    # psycopg opens the transaction with the first statement;
                    # commit() makes all of fn's statements take effect together.
                    result = fn(tx)
                    conn.commit()
                except self._errors.OperationalError as e:
                    # The connection is gone (or could not be opened).
                    if conn is not None:
                        self._discard(conn)
                    self._drop_idle()       # its idle siblings died at the same moment
                    if attempt == 1 and (tx is None or tx.completed == 0):
                        continue            # nothing was applied: safe to run again
                    # Type name only: the message can contain the host name.
                    log.warning("Database unavailable (%s).", type(e).__name__)
                    raise Unavailable() from e
                except BaseException as e:
                    # Any other failure (a constraint, a bug in fn): undo this
                    # transaction; the connection itself is still good.
                    try:
                        conn.rollback()
                        self._checkin(conn)
                    except Exception:
                        self._discard(conn)
                    if isinstance(e, self._errors.IntegrityError):
                        raise IntegrityError() from e
                    raise
                else:
                    self._checkin(conn)
                    return result

    def schema_change(self, fn):
        """Call fn(tx) inside ONE transaction that may change the schema, and
        return its result (used by migrations.py). DDL is transactional in
        Postgres: if fn raises, none of its statements take effect.

        run() retries only when the very first statement failed, so a retry
        cannot apply a migration twice. A failure at COMMIT raises Unavailable
        and the start fails; the next start reads the recorded versions again.
        """
        def work(tx):
            # psycopg hands text back as bytes from a database whose encoding is
            # SQL_ASCII ("no encoding"). Say so at start-up, not as a puzzling
            # error on the first login. Neon databases are UTF8.
            encoding = tx.query("SHOW server_encoding")[0][0]
            if encoding != "UTF8":
                raise RuntimeError("prepgap needs a UTF8 Postgres database (CREATE DATABASE ... ENCODING 'UTF8').")
            # Two processes starting together must not both apply the same
            # migration (and CREATE TABLE IF NOT EXISTS is not safe against a
            # parallel CREATE in Postgres). This lock makes them take turns: the
            # second waits here, then finds the first one's work recorded. It is
            # released when the transaction ends, so it also works through a
            # transaction-mode pooler (PgBouncer).
            tx.execute("SELECT pg_advisory_xact_lock(?)", (self.SCHEMA_LOCK,))
            return fn(tx)
        return self.run(work)

    def tables(self) -> list[str]:
        return [r[0] for r in self.run(lambda tx: tx.query(
            "SELECT table_name FROM information_schema.tables WHERE table_schema = current_schema()"))]

    def columns(self, table: str) -> list[str]:
        return [r[0] for r in self.run(lambda tx: tx.query(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_schema = current_schema() AND table_name = ? ORDER BY ordinal_position", (table,)))]

    def close(self) -> None:
        self._drop_idle()


def _statements(script: str) -> list[str]:
    """Split a schema script into single statements (comment lines removed).
    psycopg sends one statement per call when parameters are in use, and one
    at a time also gives a clearer error. Good enough for our schema: it has
    no semicolons inside strings."""
    lines = [line for line in script.splitlines() if not line.strip().startswith("--")]
    return [s.strip() for s in "\n".join(lines).split(";") if s.strip()]
