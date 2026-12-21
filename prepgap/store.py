"""Persistence: one SQLite file, stdlib only.

Why SQLite and not JSON files: we need history (skills snapshots over time)
and per-problem rows that are updated independently; a single-file database
gives both with no server to run. Pass ":memory:" for tests.

What is stored is only what the user typed or clicked in this app. Nothing
here is fetched from LeetCode, and there are no passwords or tokens: `user`
is just a local label that separates one person's rows from another's.
"""
import json
import sqlite3
import threading
from datetime import datetime, timezone

STATUSES = ("todo", "attempting", "solved")
# Snapshots kept per user. The table is append-only so progress over time can
# be shown later, but without a cap anyone able to POST could grow the file
# without bound. 200 pastes is years of weekly use. PROVISIONAL number.
MAX_SNAPSHOTS = 200

_SCHEMA = """
CREATE TABLE IF NOT EXISTS profile (user TEXT PRIMARY KEY, data TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS cf_handle (user TEXT PRIMARY KEY, handle TEXT NOT NULL);
-- Append-only: every paste of the skills panel is a new row, so progress over
-- time can be plotted later. get_skills reads the newest row.
CREATE TABLE IF NOT EXISTS skills (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user TEXT NOT NULL, ts TEXT NOT NULL,
    solved TEXT NOT NULL, difficulty TEXT);
CREATE TABLE IF NOT EXISTS progress (
    user TEXT NOT NULL, slug TEXT NOT NULL,
    status TEXT NOT NULL, updated TEXT NOT NULL,
    PRIMARY KEY (user, slug));
-- Append-only log of hint reveals. Kept separate from `progress` so that
-- changing a status can never erase the fact that a hint was used.
CREATE TABLE IF NOT EXISTS hint_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user TEXT NOT NULL, slug TEXT NOT NULL,
    level INTEGER NOT NULL, ts TEXT NOT NULL);
"""


def _now() -> str:
    # UTC ISO-8601 sorts correctly as plain text, so no date parsing is needed.
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Store:
    def __init__(self, path: str):
        # One connection for the object's lifetime: a ":memory:" database
        # disappears when its connection closes, so reconnecting per call
        # would lose everything. check_same_thread=False + a lock lets a
        # threaded web server share that one connection safely.
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._lock = threading.Lock()
        with self._lock, self._db:
            self._db.executescript(_SCHEMA)

    def close(self) -> None:
        self._db.close()

    def _write(self, sql: str, args: tuple) -> None:
        # `with self._db` commits on success and rolls back on an exception.
        with self._lock, self._db:
            self._db.execute(sql, args)

    def _read(self, sql: str, args: tuple) -> list[tuple]:
        with self._lock:
            return self._db.execute(sql, args).fetchall()

    # --- profile (role, timeline, companies) -------------------------------
    def save_profile(self, user: str, profile_dict: dict) -> None:
        self._write("INSERT INTO profile VALUES (?, ?) "
                    "ON CONFLICT(user) DO UPDATE SET data = excluded.data",
                    (user, json.dumps(profile_dict)))

    def get_profile(self, user: str) -> dict | None:
        rows = self._read("SELECT data FROM profile WHERE user = ?", (user,))
        return json.loads(rows[0][0]) if rows else None

    # --- skills snapshots --------------------------------------------------
    def save_skills(self, user: str, solved: dict[str, int], difficulty: dict | None = None) -> None:
        self._write("INSERT INTO skills (user, ts, solved, difficulty) VALUES (?, ?, ?, ?)",
                    (user, _now(), json.dumps(solved),
                     None if difficulty is None else json.dumps(difficulty)))
        # Prune: keep only this user's newest MAX_SNAPSHOTS rows.
        self._write("DELETE FROM skills WHERE user = ? AND id NOT IN "
                    "(SELECT id FROM skills WHERE user = ? ORDER BY id DESC LIMIT ?)",
                    (user, user, MAX_SNAPSHOTS))

    def get_skills(self, user: str) -> tuple[dict[str, int], dict | None]:
        # ORDER BY id, not ts: two saves in the same second share a timestamp,
        # but the autoincrement id always reflects insertion order.
        rows = self._read("SELECT solved, difficulty FROM skills WHERE user = ? "
                          "ORDER BY id DESC LIMIT 1", (user,))
        if not rows:
            return {}, None
        solved, difficulty = rows[0]
        return json.loads(solved), (json.loads(difficulty) if difficulty else None)

    def skills_history(self, user: str) -> list[dict]:
        """All snapshots, oldest first (for a progress-over-time view)."""
        rows = self._read("SELECT ts, solved, difficulty FROM skills WHERE user = ? ORDER BY id", (user,))
        return [{"ts": ts, "solved": json.loads(s), "difficulty": json.loads(d) if d else None}
                for ts, s, d in rows]

    # --- per-problem progress ---------------------------------------------
    def set_progress(self, user: str, slug: str, status: str) -> None:
        if status not in STATUSES:
            raise ValueError(f"status must be one of {STATUSES}, got {status!r}")
        self._write("INSERT INTO progress VALUES (?, ?, ?, ?) ON CONFLICT(user, slug) "
                    "DO UPDATE SET status = excluded.status, updated = excluded.updated",
                    (user, slug, status, _now()))

    def log_hint(self, user: str, slug: str, level: int) -> None:
        if level not in (1, 2, 3):
            raise ValueError(f"hint level must be 1, 2 or 3, got {level!r}")
        self._write("INSERT INTO hint_log (user, slug, level, ts) VALUES (?, ?, ?, ?)",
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
                "SELECT slug, status, updated FROM progress WHERE user = ?", (user,)):
            out[slug] = {"status": status, "max_hint": 0, "updated": updated}
        for slug, max_hint, last in self._read(
                "SELECT slug, MAX(level), MAX(ts) FROM hint_log WHERE user = ? GROUP BY slug", (user,)):
            row = out.setdefault(slug, {"status": "attempting", "max_hint": 0, "updated": last})
            row["max_hint"] = max_hint
            row["updated"] = max(row["updated"], last)
        return out

    # --- Codeforces handle (public username, not a credential) -------------
    def set_cf_handle(self, user: str, handle: str) -> None:
        self._write("INSERT INTO cf_handle VALUES (?, ?) "
                    "ON CONFLICT(user) DO UPDATE SET handle = excluded.handle", (user, handle))

    def get_cf_handle(self, user: str) -> str | None:
        rows = self._read("SELECT handle FROM cf_handle WHERE user = ?", (user,))
        return rows[0][0] if rows else None
