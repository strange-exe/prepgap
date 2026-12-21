"""A fresh, empty database for each test, on either engine.

Default: a SQLite file in a temporary directory (no server, no network).

With PREPGAP_TEST_DATABASE_URL set to a Postgres you run yourself, the same
tests run against that server instead:

    PREPGAP_TEST_DATABASE_URL=postgresql://user@127.0.0.1:5432/prepgap_test \
        python3 -m unittest discover -s tests

Each test then gets its own Postgres SCHEMA (a namespace inside the database),
dropped afterwards, so tests cannot see each other's rows and the database is
left as it was found. Use a throwaway local database, never a real one.
"""
import os
import secrets
import tempfile

from prepgap import web
from prepgap.store import Store

PG_URL = os.environ.get("PREPGAP_TEST_DATABASE_URL")


def new_database(test) -> dict:
    """Keyword arguments naming a new empty database. The same dict works for
    Store(**kw) and, via new_app, for create_app."""
    if not PG_URL:
        tmp = tempfile.TemporaryDirectory()
        test.addCleanup(tmp.cleanup)
        return {"path": os.path.join(tmp.name, "t.db")}
    import psycopg
    from psycopg.conninfo import make_conninfo
    schema = "t_" + secrets.token_hex(8)     # generated here, hex only: safe to put in the statement

    def admin(sql):
        with psycopg.connect(PG_URL, autocommit=True) as conn:
            conn.execute(sql)
    admin(f"CREATE SCHEMA {schema}")
    test.addCleanup(admin, f"DROP SCHEMA {schema} CASCADE")
    # search_path: every unqualified table name in this connection means
    # "the table in this test's schema".
    return {"database_url": make_conninfo(PG_URL, options=f"-c search_path={schema}")}


def new_store(test, database: dict | None = None) -> Store:
    store = Store(**(database or new_database(test)))
    test.addCleanup(store.close)
    return store


def new_app(test, database: dict | None = None, **kwargs):
    """create_app on a new database (or on `database`, to share one)."""
    database = dict(database or new_database(test))
    if "path" in database:
        database["db_path"] = database.pop("path")
    app = web.create_app(**database, **kwargs)
    test.addCleanup(app.state.store.close)
    return app
