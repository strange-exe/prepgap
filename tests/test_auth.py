"""Accounts, sessions and the request guards, tested over HTTP in-process.

No network is used. The password hash runs with a tiny scrypt N in most tests
(the real setting costs ~0.1 s per hash); HashingTest checks the real one.
Time is moved by replacing auth.now, never by sleeping.
"""
import hashlib
import os
import pathlib
import re
import tempfile
import unittest
from unittest import mock

from fastapi.testclient import TestClient

import support
from prepgap import auth, cf, leetcode, web
from prepgap.store import USER_TABLES, Store

PW = "correct horse battery"      # a made-up test value, not a real credential
OTHER_PW = "another long passphrase"
SAMPLE = (pathlib.Path(__file__).parent.parent / "data" / "skills_sample.txt").read_text()
DAY = 24 * 3600


class HashingTest(unittest.TestCase):
    def test_format_parameters_and_verify(self):
        stored = auth.hash_password(PW)
        scheme, n, r, p, salt, digest = stored.split("$")
        # Self-describing, with the OWASP-listed setting.
        self.assertEqual((scheme, n, r, p), ("scrypt", "32768", "8", "3"))
        import base64
        self.assertEqual(len(base64.b64decode(salt)), 16)
        self.assertEqual(len(base64.b64decode(digest)), 32)
        self.assertNotIn(PW, stored)
        self.assertTrue(auth.verify_password(PW, stored))
        self.assertFalse(auth.verify_password(PW + "x", stored))
        # A per-user salt: the same password never hashes to the same string.
        self.assertNotEqual(stored, auth.hash_password(PW))

    def test_old_parameters_still_verify_after_a_raise(self):
        with mock.patch.object(auth, "SCRYPT_N", 2 ** 4):
            old = auth.hash_password(PW)
        self.assertTrue(old.startswith("scrypt$16$"))
        with mock.patch.object(auth, "SCRYPT_N", 2 ** 5):
            self.assertTrue(auth.verify_password(PW, old))      # verified with the stored N, not the current one
            self.assertTrue(auth.hash_password(PW).startswith("scrypt$32$"))

    def test_bad_input_never_verifies(self):
        with mock.patch.object(auth, "SCRYPT_N", 2 ** 4):
            stored = auth.hash_password(PW)
            for bad in ("", "plain", "md5$1$2$3$4$5", "scrypt$x$8$3$AAAA$AAAA", "scrypt$16$8$3$!!$!!"):
                self.assertFalse(auth.verify_password(PW, bad), bad)
            self.assertFalse(auth.verify_password(PW, None))
            self.assertFalse(auth.verify_password("x" * 257, stored))

    def test_missing_user_costs_one_hash_too(self):
        # The timing defence: "no such user" must do the same work as "wrong password".
        with mock.patch.object(auth, "SCRYPT_N", 2 ** 4):
            stored = auth.hash_password(PW)
            auth.verify_password("x", None)                      # builds the cached dummy hash
            with mock.patch.object(auth, "_scrypt", wraps=auth._scrypt) as spy:
                auth.verify_password("wrong", stored)
                auth.verify_password("wrong", None)
                auth.verify_password("y" * 300, stored)          # oversized: still one (cheap-input) hash
            self.assertEqual(spy.call_count, 3)
            self.assertEqual({c.args[2:] for c in spy.call_args_list}, {(16, 8, 3, 32)})
            self.assertNotIn("y" * 300, [c.args[0] for c in spy.call_args_list])   # the long input was not hashed

    def test_rules(self):
        for ok in ("abc", "a_b-c9", "x" * 32):
            self.assertTrue(auth.valid_username(ok), ok)
        for bad in ("ab", "x" * 33, "Asha", "a b", "a.b", "a@b", "", "abc\n", "ásha"):
            self.assertFalse(auth.valid_username(bad), repr(bad))
        self.assertEqual(auth.normalise_username("  Asha "), "asha")
        self.assertFalse(auth.valid_password("x" * 9))
        self.assertTrue(auth.valid_password("x" * 10))           # length is the only rule
        self.assertTrue(auth.valid_password("x" * 256))
        self.assertFalse(auth.valid_password("x" * 257))

    def test_tokens(self):
        a, b = auth.new_session_token(), auth.new_session_token()
        self.assertNotEqual(a, b)
        self.assertGreaterEqual(len(a), 43)                      # 32 bytes, base64url
        self.assertEqual(auth.token_hash(a), hashlib.sha256(a.encode()).hexdigest())


class Base(unittest.TestCase):
    ENV = {}                  # extra environment for create_app
    APP = {}                  # extra arguments for create_app
    BASE_URL = "http://testserver"

    def setUp(self):
        for p in (mock.patch.object(auth, "SCRYPT_N", 2 ** 4),
                  mock.patch.dict(os.environ, self.ENV)):
            p.start()
            self.addCleanup(p.stop)
        self.clock = auth.now()
        p = mock.patch.object(auth, "now", lambda: self.clock)   # tests move self.clock
        p.start()
        self.addCleanup(p.stop)
        self.database = support.new_database(self)
        self.app = support.new_app(self, self.database, **self.APP)
        self.store = self.app.state.store
        self.c = self.client()

    def client(self):
        return TestClient(self.app, base_url=self.BASE_URL)

    def signup(self, username, password=PW, client=None):
        c = client or self.client()
        r = c.post("/api/auth/signup", json={"username": username, "password": password})
        self.assertEqual(r.status_code, 201, r.text)
        return c

    def login(self, c, username, password=PW):
        return c.post("/api/auth/login", json={"username": username, "password": password})

    def uid(self, username):
        return str(self.store.get_user_by_name(username)["id"])

    def count(self, table, where="", args=()):
        return self.store._read(f"SELECT COUNT(*) FROM {table} {where}", args)[0][0]


class AccountFlowTest(Base):
    def test_signup_me_logout_login(self):
        self.assertEqual(self.c.get("/api/auth/me").json()["user"], None)
        r = self.c.post("/api/auth/signup", json={"username": "Asha", "password": PW})
        self.assertEqual(r.status_code, 201)
        self.assertEqual(r.json(), {"user": {"username": "asha", "has_password": True, "avatar": None}})   # stored lowercased
        self.assertEqual(self.c.get("/api/auth/me").json()["user"]["username"], "asha")     # signup signs in
        self.assertEqual(self.c.get("/api/me/report").status_code, 200)

        self.assertEqual(self.c.post("/api/auth/logout", json={}).status_code, 200)
        self.assertEqual(self.c.get("/api/auth/me").json()["user"], None)
        self.assertEqual(self.c.get("/api/me/report").status_code, 401)
        self.assertEqual(self.c.post("/api/auth/logout", json={}).status_code, 200)        # harmless when signed out

        r = self.login(self.c, " ASHA ")                                                  # case and spaces forgiven
        self.assertEqual((r.status_code, r.json()["user"]["username"]), (200, "asha"))
        self.assertEqual(self.c.get("/api/auth/me").status_code, 200)

    def test_nothing_secret_is_stored_or_returned(self):
        c = self.signup("asha")
        token = c.cookies.get("prepgap_session")
        (name, stored), = self.store._read("SELECT username, password_hash FROM users", ())
        self.assertTrue(stored.startswith("scrypt$"))
        self.assertNotIn(PW, stored)
        (th,), = self.store._read("SELECT token_hash FROM sessions", ())
        self.assertNotEqual(th, token)                                      # the token itself is not in the database
        self.assertEqual(th, hashlib.sha256(token.encode()).hexdigest())
        for r in (c.get("/api/auth/me"), self.login(c, "asha")):
            self.assertNotIn("scrypt", r.text)
            self.assertNotIn(PW, r.text)
            self.assertEqual(set(r.json()["user"]), {"username", "has_password", "avatar"})

    def test_signup_validation(self):
        post = lambda u, p: self.c.post("/api/auth/signup", json={"username": u, "password": p})
        for bad in ("ab", "x" * 33, "a b", "a.b", "a/b", "ásha"):
            r = post(bad, PW)
            self.assertEqual(r.status_code, 422, bad)
            self.assertIn("Username", r.json()["detail"])
        r = post("asha", "x" * 9)
        self.assertEqual(r.status_code, 422)
        self.assertIn("Password", r.json()["detail"])
        with mock.patch.object(auth, "_scrypt") as hashed:
            self.assertEqual(post("asha", "x" * 257).status_code, 422)     # too long: rejected ...
            hashed.assert_not_called()                                      # ... before any hashing
        self.assertEqual(self.count("users"), 0)
        self.assertEqual(post("asha", "0123456789").status_code, 201)      # ten characters, no composition rules
        self.assertEqual(post("ravi", "é" * 10).status_code, 201)          # characters are counted, not bytes
        self.assertEqual(self.c.post("/api/auth/signup", json={"username": "x"}).status_code, 422)   # no password field

    def test_taken_username_is_a_clear_409(self):
        self.signup("asha")
        for name in ("asha", "ASHA"):
            r = self.client().post("/api/auth/signup", json={"username": name, "password": OTHER_PW})
            self.assertEqual(r.status_code, 409)
            self.assertIn("taken", r.json()["detail"])
            self.assertNotIn("set-cookie", r.headers)
        self.assertEqual(self.count("users"), 1)
        self.assertEqual(self.login(self.client(), "asha", OTHER_PW).status_code, 401)   # the password was not replaced

    def test_wrong_password_and_unknown_user_are_identical(self):
        self.signup("asha")
        with mock.patch.object(auth, "_scrypt", wraps=auth._scrypt) as spy:
            wrong = self.login(self.client(), "asha", "not the password")
            n_wrong = spy.call_count
            unknown = self.login(self.client(), "nobody", "not the password")
            n_unknown = spy.call_count - n_wrong
            malformed = self.login(self.client(), "no such user!", "not the password")
        self.assertEqual((wrong.status_code, unknown.status_code, malformed.status_code), (401, 401, 401))
        self.assertEqual(wrong.content, unknown.content)
        self.assertEqual(wrong.content, malformed.content)
        self.assertEqual(wrong.json(), {"detail": "Wrong username or password."})
        self.assertEqual(sorted(wrong.headers), sorted(unknown.headers))
        self.assertNotIn("set-cookie", wrong.headers)
        self.assertEqual(n_wrong, n_unknown)       # same hashing work, so the same time
        self.assertEqual(n_wrong, 1)

    def test_login_rotates_the_token_and_logout_kills_it(self):
        c = self.signup("asha")
        first = c.cookies.get("prepgap_session")
        self.assertEqual(self.login(c, "asha").status_code, 200)
        second = c.cookies.get("prepgap_session")
        self.assertNotEqual(first, second)
        self.assertEqual(self.count("sessions"), 1)          # the pre-login session was dropped, not kept alive
        replay = self.client()
        replay.cookies.set("prepgap_session", first)
        self.assertEqual(replay.get("/api/auth/me").json()["user"], None)

        r = c.post("/api/auth/logout", json={})
        self.assertRegex(r.headers["set-cookie"], r'prepgap_session=("")?;.*Max-Age=0')   # cookie cleared
        self.assertEqual(self.count("sessions"), 0)          # and the row is gone, which is what matters:
        replay.cookies.set("prepgap_session", second)        # a copied cookie no longer works
        self.assertEqual(replay.get("/api/auth/me").json()["user"], None)

    def test_two_devices_have_separate_sessions(self):
        a = self.signup("asha")
        b = self.client()
        self.login(b, "asha")
        a.post("/api/auth/logout", json={})
        self.assertEqual(b.get("/api/auth/me").status_code, 200)

    def test_session_expires_after_14_days_and_is_purged(self):
        c = self.signup("asha")
        self.clock += 14 * DAY - 5
        self.assertEqual(c.get("/api/auth/me").status_code, 200)
        self.clock += 5
        self.assertEqual(c.get("/api/auth/me").json()["user"], None)     # the SERVER says no; the cookie is still sent
        self.assertEqual(c.get("/api/me/report").status_code, 401)
        self.assertEqual(self.count("sessions"), 1)
        self.signup("ravi")
        self.login(self.client(), "ravi")                            # any login sweeps expired rows
        self.assertEqual(self.count("sessions", "WHERE user_id = ?", (int(self.uid("asha")),)), 0)

    def test_garbage_cookies_are_just_signed_out(self):
        for value in ("x", "a" * 500, "' OR 1=1 --"):
            c = self.client()
            c.cookies.set("prepgap_session", value)
            self.assertEqual(c.get("/api/auth/me").json(), {"user": None}, value)
            self.assertEqual(c.get("/api/me/report").status_code, 401, value)


class ThrottleTest(Base):
    # Not named `fail`: unittest's assertIn, assertGreater and others report
    # a failure by calling self.fail_login(), so a helper of that name silently
    # turned those assertions into no-ops in this class.
    def fail_login(self, username, n, c=None):
        return [self.login(c or self.client(), username, "wrong password").status_code for _ in range(n)]

    def test_five_failures_lock_the_username_for_the_window(self):
        self.signup("asha")
        self.assertEqual(self.fail_login("asha", 5), [401] * 5)
        r = self.login(self.client(), "asha")                        # the RIGHT password, sixth attempt
        self.assertEqual(r.status_code, 429)
        self.assertEqual(int(r.headers["retry-after"]), 15 * 60)
        self.assertIn("Too many attempts", r.json()["detail"])
        self.assertNotIn("set-cookie", r.headers)
        with mock.patch.object(auth, "_scrypt") as hashed:           # throttled attempts do not even hash
            self.login(self.client(), "asha")
            hashed.assert_not_called()
        self.clock += 600
        r = self.login(self.client(), "asha")
        self.assertEqual((r.status_code, int(r.headers["retry-after"])), (429, 300))   # counts down, not extended by tries
        self.clock += 300
        self.assertEqual(self.login(self.client(), "asha").status_code, 200)

    def test_lock_is_per_username_and_same_for_unknown_names(self):
        self.signup("asha")
        self.signup("ravi")
        self.fail_login("asha", 5)
        self.assertEqual(self.login(self.client(), "ravi").status_code, 200)
        # A name with no account locks the same way, so a 429 does not reveal which names exist.
        self.assertEqual(self.fail_login("ghost", 6), [401] * 5 + [429])

    def test_success_clears_the_username_counter(self):
        self.signup("asha")
        self.fail_login("asha", 4)
        self.assertEqual(self.login(self.client(), "asha").status_code, 200)
        self.assertEqual(self.fail_login("asha", 4), [401] * 4)            # would be 429 if the first four still counted
        self.assertEqual(self.login(self.client(), "asha").status_code, 200)

    def test_looser_limit_per_client_address(self):
        self.signup("asha")
        with mock.patch.object(auth, "MAX_FAILS_PER_IP", 6):
            codes = [self.login(self.client(), f"user{i}", "wrong password").status_code for i in range(7)]
            self.assertEqual(codes, [401] * 6 + [429])               # six different usernames, one address
            self.assertEqual(self.login(self.client(), "asha").status_code, 429)
            self.clock += 15 * 60
            self.assertEqual(self.login(self.client(), "asha").status_code, 200)
        self.assertGreater(auth.MAX_FAILS_PER_IP, auth.MAX_FAILS_PER_USER)

    def test_counters_live_in_the_database(self):
        self.signup("asha")
        self.fail_login("asha", 5)
        self.assertEqual(self.count("auth_events", "WHERE key = 'login-user:asha'"), 5)
        other = TestClient(support.new_app(self, self.database))     # a second server on the same database
        self.assertEqual(self.login(other, "asha").status_code, 429)   # a "restarted" server still remembers
        self.clock += 3601
        self.login(self.client(), "asha")
        # Old rows are swept on a later login. (That login itself is counted as
        # one "try" for the address, so the table is not empty: nothing OLD is left.)
        self.assertEqual(self.count("auth_events", "WHERE ts < ?", (self.clock,)), 0)
        self.assertEqual(self.count("auth_events", "WHERE key LIKE 'login-user:%' OR key LIKE 'login-ip:%'"), 0)

    def test_signup_limit_per_address(self):
        with mock.patch.object(auth, "MAX_SIGNUPS_PER_IP", 2):
            self.signup("user1")
            self.signup("user2")
            r = self.client().post("/api/auth/signup", json={"username": "user3", "password": PW})
            self.assertEqual(r.status_code, 429)
            self.assertIn("retry-after", r.headers)
        self.assertEqual(self.count("users"), 2)


class CookieDevTest(Base):
    def test_cookie_flags_without_production(self):
        for r in (self.c.post("/api/auth/signup", json={"username": "asha", "password": PW}), self.login(self.c, "asha")):
            cookie = r.headers["set-cookie"]
            self.assertTrue(cookie.startswith("prepgap_session="))
            parts = {p.strip().lower() for p in cookie.split(";")[1:]}
            self.assertLessEqual({"httponly", "samesite=lax", "path=/", f"max-age={14 * DAY}"}, parts)
            self.assertNotIn("secure", parts)                # http://localhost development must still work
            self.assertFalse(any(p.startswith("domain") for p in parts))
        self.assertNotIn("strict-transport-security", self.c.get("/").headers)


class CookieProductionTest(Base):
    ENV = {"PREPGAP_ENV": "production"}
    BASE_URL = "https://testserver"

    def test_cookie_flags_in_production(self):
        r = self.c.post("/api/auth/signup", json={"username": "asha", "password": PW})
        cookie = r.headers["set-cookie"]
        self.assertTrue(cookie.startswith("__Host-prepgap_session="))
        parts = {p.strip().lower() for p in cookie.split(";")[1:]}
        self.assertLessEqual({"httponly", "samesite=lax", "path=/", "secure", f"max-age={14 * DAY}"}, parts)
        self.assertFalse(any(p.startswith("domain") for p in parts))    # required by the __Host- prefix
        self.assertEqual(self.c.get("/api/auth/me").status_code, 200)
        out = self.c.post("/api/auth/logout", json={}).headers["set-cookie"].lower()
        self.assertIn("secure", out)                                    # a __Host- cookie can only be cleared with Secure
        self.assertEqual(self.c.get("/api/auth/me").json()["user"], None)
        for path in ("/", "/api/roles"):
            self.assertIn("max-age=31536000", self.c.get(path).headers["strict-transport-security"])


class IsolationTest(Base):
    """User B tries every route; user A's rows must not be readable or changed."""
    SLUG = "invert-binary-tree"
    MARKED = "group-anagrams"      # the problem A's import marked solved

    def setUp(self):
        super().setUp()
        self.a = self.signup("asha")
        self.b = self.signup("ravi")
        self.a.post("/api/me/profile", json={"role": "backend", "weeks": 7, "companies": {"Acme": ["Trie"]}})
        # An import by LeetCode username (the fetch is a fake), BEFORE the paste below: A's newest
        # snapshot stays the paste, and A has a row in lc_import. The answer also lists one recent accepted
        # submission of a catalogue problem, so A has a mark an import made (a row in lc_marked).
        found = {"skills": {"Array": 2}, "difficulty": None,
                 "recent": [{"slug": self.MARKED, "title": "anything", "timestamp": 1_750_000_000}]}
        with mock.patch.object(leetcode, "fetch_skills", return_value=found):
            r = self.a.post("/api/me/leetcode/import", json={"username": "asha_lc"})
            self.assertEqual((r.status_code, [m["slug"] for m in r.json()["recent"]["marked"]]), (200, [self.MARKED]))
        self.a.post("/api/me/skills", json={"text": SAMPLE, "difficulty": {"Easy": 5, "Medium": 4, "Hard": 3}})
        self.a.post("/api/me/progress", json={"slug": self.SLUG, "status": "solved"})
        self.a.post("/api/me/hint", json={"slug": "two-sum", "level": 1})
        # A target A set by hand (the estimate for Graph is 9 here).
        self.assertEqual(self.a.post("/api/me/targets", json={"topic": "Graph", "target": 20}).status_code, 200)
        # A picture arrives only with a provider sign-in; here it is stored directly.
        self.store.set_avatar(self.uid("asha"), "https://avatars.githubusercontent.com/u/1?v=4")
        with mock.patch.object(cf, "fetch_status", return_value=[]), mock.patch.object(cf, "suggest", return_value=[]):
            self.assertEqual(self.a.post("/api/me/codeforces", json={"handle": "asha_cf"}).status_code, 200)

    def snapshot(self, uid):
        return {t: self.store._read(f'SELECT * FROM {t} WHERE "user" = ? ORDER BY 1, 2', (uid,)) for t in USER_TABLES}

    def test_b_reads_nothing_of_a(self):
        rep = self.b.get("/api/me/report").json()
        self.assertFalse(rep["has_skills"])
        self.assertEqual(rep["profile"], {"role": "sde-general", "weeks": 12, "companies": {}, "targets": {}})
        # A's edited target is A's: B's Graph row is the plain estimate.
        graph = next(g for g in rep["gaps"] if g["topic"] == "Graph")
        self.assertEqual((graph["target"], graph["estimate"], graph["edited"], rep["edited_targets"]), (15, 15, False, 0))
        self.assertEqual((rep["solved_here"], rep["cf_handle"], rep["difficulty"]), ([], None, None))
        self.assertIsNone(rep["cf_sync"])
        # The history is B's own too: A pasted, B did not.
        hist = self.b.get("/api/me/history")
        self.assertEqual((hist.status_code, hist.json()["points"], hist.json()["snapshots"]), (200, [], 0))
        self.assertEqual(len(self.a.get("/api/me/history").json()["points"]), 1)
        self.assertNotIn("asha", self.b.get("/api/me/report").text)
        self.assertNotIn("Acme", self.b.get("/api/me/report").text)
        # Hints A revealed are not revealed for B: B starts the ladder at 1.
        self.assertEqual(self.b.post("/api/me/hint", json={"slug": "two-sum", "level": 2}).status_code, 409)

    def test_b_cannot_address_a_by_any_route(self):
        a_id, b_id = self.uid("asha"), self.uid("ravi")
        before = self.snapshot(a_id)
        self.assertTrue(all(before.values()))            # A has rows in every table, so "unchanged" means something
        # 1. The old URL scheme, with A's name and A's id.
        for who in ("asha", a_id):
            self.assertEqual(self.b.get(f"/api/{who}/report").status_code, 404)
            self.assertEqual(self.b.get(f"/api/{who}/history").status_code, 404)
            for route in ("profile", "skills", "progress", "hint", "codeforces", "targets", "targets/reset",
                          "leetcode/import"):
                self.assertEqual(self.b.post(f"/api/{who}/{route}", json={}).status_code, 404)
        # 2. Smuggling a user into the query string or the body: ignored, the session decides.
        extra = {"user": a_id, "user_id": int(a_id), "username": "asha"}
        q = f"?user={a_id}&user_id={a_id}&username=asha"
        self.assertFalse(self.b.get("/api/me/report" + q).json()["has_skills"])
        self.assertEqual(self.b.get("/api/me/history" + q).json()["points"], [])
        self.assertEqual(self.b.get("/api/me/history", headers={"X-User": a_id}).json()["points"], [])
        self.assertEqual(self.b.post("/api/me/profile" + q, json={"role": "competitive", "weeks": 2, **extra}).status_code, 200)
        self.assertEqual(self.b.post("/api/me/skills" + q, json={"text": "Array x1", **extra}).status_code, 200)
        self.assertEqual(self.b.post("/api/me/progress" + q, json={"slug": self.SLUG, "status": "todo", **extra}).status_code, 200)
        self.assertEqual(self.b.post("/api/me/hint" + q, json={"slug": "two-sum", "level": 1, **extra}).status_code, 200)
        r = self.b.post("/api/me/targets" + q, json={"topic": "Graph", "target": 31, **extra})
        self.assertEqual((r.status_code, r.json()["targets"]), (200, {"Graph": 31}))
        r = self.b.post("/api/me/targets/reset" + q, json=extra)
        self.assertEqual((r.status_code, r.json()), (200, {"targets": {}, "reset": ["Graph"]}))
        self.assertEqual(self.b.post("/api/me/targets" + q, json={"topic": "Trie", "target": 2, **extra}).status_code, 200)
        with mock.patch.object(cf, "fetch_status", return_value=[]), mock.patch.object(cf, "suggest", return_value=[]):
            self.assertEqual(self.b.post("/api/me/codeforces" + q, json={"handle": "ravi_cf", **extra}).status_code, 200)
        # (Here "username" is a LeetCode name, not an account: it selects no row of this app.)
        found = {"skills": {"Array": 1}, "difficulty": None,
                 "recent": [{"slug": self.MARKED, "title": "anything", "timestamp": 1_750_000_000}]}
        with mock.patch.object(leetcode, "fetch_skills", return_value=found):
            r = self.b.post("/api/me/leetcode/import" + q, json={**extra, "username": "ravi_lc"})
            self.assertEqual((r.status_code, r.json()["username"]), (200, "ravi_lc"))
            self.assertEqual([m["slug"] for m in r.json()["recent"]["marked"]], [self.MARKED])   # B's mark, in B's rows
        # 3. Headers that name A change nothing either: the report is still B's.
        rep = self.b.get("/api/me/report", headers={"X-User": a_id, "Authorization": "Bearer asha"}).json()
        self.assertEqual((rep["profile"]["role"], rep["cf_handle"]), ("competitive", "ravi_cf"))
        # Every write above landed on B ...
        after_b = self.snapshot(b_id)
        # ("avatars" has no route that writes it: only a provider sign-in does.
        # So B, who wrote through routes alone, must have none.)
        self.assertEqual(after_b.pop("avatars"), [])
        self.assertTrue(all(after_b.values()))
        self.assertEqual(self.store.get_cf_handle(b_id), "ravi_cf")
        # ... and A's rows are byte-for-byte what they were.
        self.assertEqual(self.snapshot(a_id), before)
        rep = self.a.get("/api/me/report").json()
        self.assertEqual(rep["profile"], {"role": "backend", "weeks": 7, "companies": {"Acme": ["Trie"]},
                                          "targets": {"Graph": 20}})
        self.assertEqual(rep["cf_handle"], "asha_cf")
        self.assertEqual([(p["slug"], p["marked_by_import"]) for p in rep["solved_here"]],
                         [(self.MARKED, True), (self.SLUG, False)])
        self.assertEqual(self.store.progress(a_id)["two-sum"]["max_hint"], 1)

    def test_export_holds_every_row_of_the_asker_and_nothing_of_anyone_else(self):
        a_id, b_id = self.uid("asha"), self.uid("ravi")
        self.b.post("/api/me/skills", json={"text": "Array x3"})
        self.b.post("/api/me/progress", json={"slug": "valid-anagram", "status": "attempting"})
        self.b.post("/api/me/profile", json={"role": "competitive", "weeks": 2, "companies": {"Bravo": ["Graph"]}})
        before = (self.snapshot(a_id), self.snapshot(b_id))
        r = self.a.get("/api/me/export")
        self.assertEqual(r.status_code, 200)
        # Saved as a file, never cached, and typed as JSON so nothing can run it.
        self.assertRegex(r.headers["content-disposition"], r'^attachment; filename="prepgap-export-\d{4}-\d\d-\d\d\.json"$')
        self.assertEqual(r.headers["cache-control"], "no-store")
        self.assertEqual(r.headers["content-type"], "application/json")
        self.assertEqual(r.headers["x-content-type-options"], "nosniff")
        a = r.json()
        self.assertEqual((a["format"], a["version"]), ("prepgap-export", 1))
        self.assertEqual(a["account"]["username"], "asha")
        self.assertEqual((a["account"]["has_password"], a["account"]["sign_in_with"]), (True, []))
        self.assertEqual(a["profile"], {"role": "backend", "weeks": 7, "companies": {"Acme": ["Trie"]}, "targets": {"Graph": 20}})
        self.assertEqual(len(a["skills"]), 2)            # the import of the fixture, then the paste
        self.assertEqual((a["skills"][0]["solved"], a["skills"][0]["difficulty"]), ({"Array": 2}, None))
        self.assertEqual(a["skills"][1]["difficulty"], {"Easy": 5, "Medium": 4, "Hard": 3})
        self.assertEqual(a["skills"][1]["solved"], self.store.get_skills(a_id)[0])
        self.assertEqual(a["lc_import"]["username"], "asha_lc")
        self.assertEqual({(p["slug"], p["status"]) for p in a["progress"]},
                         {(self.SLUG, "solved"), ("two-sum", "attempting"), (self.MARKED, "solved")})
        self.assertEqual([(m["slug"], m["accepted_on_leetcode"]) for m in a["lc_marked"]],
                         [(self.MARKED, "2025-06-15T15:06:40+00:00")])
        self.assertEqual([(h["slug"], h["level"]) for h in a["hint_log"]], [("two-sum", 1)])
        self.assertEqual((a["cf_handle"], a["cf_sync"]["result"]["handle"]), ("asha_cf", "asha_cf"))
        self.assertEqual(a["avatars"], "https://avatars.githubusercontent.com/u/1?v=4")
        # B's file is B's: none of A's names, topics or handle, by any way of asking.
        for path, headers in (("/api/me/export", {}), (f"/api/me/export?user={a_id}&user_id={a_id}&username=asha", {}),
                              ("/api/me/export", {"X-User": a_id, "Authorization": "Bearer asha"})):
            r = self.b.get(path, headers=headers)
            b = r.json()
            self.assertEqual((r.status_code, b["account"]["username"]), (200, "ravi"), path)
            self.assertEqual(b["profile"]["companies"], {"Bravo": ["Graph"]})
            self.assertEqual([s["solved"] for s in b["skills"]], [{"Array": 3}])
            self.assertEqual((b["progress"][0]["slug"], b["hint_log"], b["cf_handle"], b["cf_sync"], b["avatars"]),
                             ("valid-anagram", [], None, None, None))
            for theirs in ("asha", "Acme", "asha_cf", "asha_lc", "avatars.githubusercontent.com", self.SLUG):
                self.assertNotIn(theirs, r.text, (path, theirs))
        self.assertNotIn("ravi", self.a.get("/api/me/export").text)
        self.assertNotIn("Bravo", self.a.get("/api/me/export").text)
        # The old URL scheme does not exist, and nobody is 401 (GuardTest walks every route too).
        for who in ("asha", a_id):
            self.assertEqual(self.b.get(f"/api/{who}/export").status_code, 404)
        self.assertEqual(self.client().get("/api/me/export").status_code, 401)
        # Reading changed nothing.
        self.assertEqual((self.snapshot(a_id), self.snapshot(b_id)), before)

    def test_export_leaves_out_secrets(self):
        # No password hash, no session token or its hash, no counters.
        token = self.a.cookies.get("prepgap_session")
        text = self.a.get("/api/me/export").text
        stored = self.store.get_user_by_name("asha")["password_hash"]
        for secret in (stored, stored.split("$")[-1], token, auth.token_hash(token), "password_hash", "token_hash", "login-user"):
            self.assertNotIn(secret, text)

    def test_export_reads_every_per_user_table(self):
        # A guard for the future: add a per-user table, forget the export, and this fails.
        data = self.store.export_user(int(self.uid("asha")))
        self.assertEqual(set(data["tables"]), set(USER_TABLES))
        for table, value in data["tables"].items():
            self.assertTrue(value, table)                # A has a row in every one of them
        # An account with nothing stored exports empty values, not an error.
        empty = self.store.export_user(int(self.uid("ravi")))
        self.assertEqual(empty["tables"], {"profile": None, "skills": [], "progress": [], "hint_log": [],
                                           "cf_handle": None, "cf_sync": None, "avatars": None, "lc_import": None,
                                           "lc_marked": []})
        self.assertIsNone(self.store.export_user(987654)["account"])

    def test_data_is_keyed_by_account_id_not_by_name(self):
        users = {r[0] for t in USER_TABLES for r in self.store._read(f'SELECT DISTINCT "user" FROM {t}', ())}
        self.assertEqual(users, {self.uid("asha")})
        self.assertTrue(self.uid("asha").isdigit())

    def test_delete_requires_the_password(self):
        before = self.snapshot(self.uid("asha"))
        r = self.a.post("/api/auth/delete", json={"password": "not the password"})
        self.assertEqual((r.status_code, r.json()["detail"]), (403, "Wrong password."))
        self.assertEqual(self.a.post("/api/auth/delete", json={}).status_code, 422)
        self.assertEqual(self.b.post("/api/auth/delete", json={"password": "not the password"}).status_code, 403)
        self.assertEqual(self.client().post("/api/auth/delete", json={"password": PW}).status_code, 401)
        self.assertEqual(self.snapshot(self.uid("asha")), before)
        self.assertEqual(self.a.get("/api/auth/me").status_code, 200)     # still signed in, 403 is not 401
        # Guessing the password through this form is throttled like the login form.
        for _ in range(4):
            self.a.post("/api/auth/delete", json={"password": "not the password"})
        self.assertEqual(self.a.post("/api/auth/delete", json={"password": PW}).status_code, 429)
        self.assertEqual(self.count("users"), 2)

    def test_delete_removes_every_row_of_that_user_and_only_that_user(self):
        self.b.post("/api/me/skills", json={"text": "Array x3"})
        self.b.post("/api/me/progress", json={"slug": self.SLUG, "status": "attempting"})
        a_id, b_id = self.uid("asha"), self.uid("ravi")
        b_before = self.snapshot(b_id)
        # The fixture gives A a row in EVERY per-user table (the last Codeforces sync included),
        # so "0 rows afterwards" below is a statement about each of them.
        for table, rows in self.snapshot(a_id).items():
            self.assertTrue(rows, table)
        second_device = self.client()
        self.login(second_device, "asha")
        self.login(self.client(), "asha", "wrong password")              # leaves a failure row behind

        r = self.a.post("/api/auth/delete", json={"password": PW})
        self.assertEqual((r.status_code, r.json()), (200, {"deleted": True}))
        self.assertIn("Max-Age=0", r.headers["set-cookie"])
        for table in USER_TABLES:
            self.assertEqual(self.count(table, 'WHERE "user" = ?', (a_id,)), 0, table)
        self.assertEqual(self.count("users", "WHERE id = ?", (int(a_id),)), 0)
        self.assertEqual(self.count("sessions", "WHERE user_id = ?", (int(a_id),)), 0)
        self.assertEqual(self.count("auth_events", "WHERE key = 'login-user:asha'"), 0)
        # Every session of the account is dead, on every device.
        self.assertEqual(self.a.get("/api/auth/me").json()["user"], None)
        self.assertEqual(second_device.get("/api/me/report").status_code, 401)
        self.assertEqual(self.login(self.client(), "asha").status_code, 401)
        # The other user is untouched and still signed in.
        self.assertEqual(self.snapshot(b_id), b_before)
        self.assertEqual(self.b.get("/api/auth/me").json()["user"]["username"], "ravi")
        # The name is free again, and the new account starts empty with a NEW id.
        again = self.signup("asha", OTHER_PW)
        self.assertNotIn(self.uid("asha"), (a_id, b_id))
        rep = again.get("/api/me/report").json()
        self.assertFalse(rep["has_skills"])
        # The edited target went with the account (it lives in the profile row).
        self.assertEqual((rep["profile"]["targets"], rep["edited_targets"]), ({}, 0))

    def test_every_table_with_a_user_column_is_deleted_from(self):
        # A guard for the future: add a per-user table, forget delete_user, and this fails.
        s = support.new_store(self)
        keyed = {t for t in s.tables() if "user" in s.columns(t)}
        self.assertEqual(keyed, set(USER_TABLES))


class GuardTest(Base):
    PUBLIC = {"/api/roles", "/api/auth/signup", "/api/auth/login", "/api/auth/logout",
              # Provider sign-in (tests/test_oauth.py): how a signed-out person gets a session.
              "/api/auth/providers", "/api/auth/{provider}/start", "/api/auth/{provider}/callback"}

    def api_routes(self):
        out = []
        for route in self.app.routes:
            path = getattr(route, "path", "")
            if path.startswith("/api/"):
                out += [(m, path) for m in route.methods if m not in ("HEAD", "OPTIONS")]
        return out

    def test_unauthenticated_is_401_everywhere(self):
        # Walks the app's real route table, so a route added later is covered too.
        routes = self.api_routes()
        # /api/auth/me is the page's "is anyone signed in?" probe: it answers
        # 200 with {"user": null} (so a signed-out page load logs no console
        # error) and gives nothing else away. Every other private route is 401.
        private = [r for r in routes if r[1] not in self.PUBLIC and r[1] != "/api/auth/me"]
        self.assertGreaterEqual(len(private), 7)
        self.assertEqual({p for _, p in private if not p.startswith("/api/me/")}, {"/api/auth/delete"})
        stale = self.client()
        stale.cookies.set("prepgap_session", "not-a-real-token")
        for c in (self.c, stale):
            r = c.get("/api/auth/me")
            self.assertEqual((r.status_code, r.json()), (200, {"user": None}))
        for method, path in private:
            for c in (self.c, stale):
                r = c.request(method, path, json={} if method != "GET" else None)
                self.assertEqual(r.status_code, 401, (method, path))
                self.assertEqual(r.json(), {"detail": "Sign in to continue."})
                self.assertEqual(r.headers["content-type"], "application/json")
        # Valid bodies do not help, a broken body does not change the answer,
        # and unknown paths under /api/me/ do not show whether they exist.
        self.assertEqual(self.c.post("/api/me/skills", json={"text": SAMPLE}).status_code, 401)
        self.assertEqual(self.c.post("/api/me/skills", content="{not json", headers={"Content-Type": "application/json"}).status_code, 401)
        self.assertEqual(self.c.get("/api/me/nothing-here").status_code, 401)
        self.assertEqual(self.count("skills"), 0)
        self.assertEqual(self.c.get("/api/roles").status_code, 200)        # stays public: it holds no user data

    def test_cross_origin_writes_are_rejected(self):
        c = self.signup("asha")
        for headers in ({"Origin": "https://evil.example"},
                        {"Origin": "http://testserver.evil.example"},
                        {"Origin": "http://testserver:8000"},              # same site, other port: still another origin
                        {"Origin": "null"},
                        {"Referer": "https://evil.example/page"},
                        {"Origin": "https://evil.example", "Referer": "http://testserver/"}):
            for path, body in (("/api/me/skills", {"text": SAMPLE}), ("/api/me/profile", {"role": "backend"}),
                               ("/api/me/progress", {"slug": "two-sum", "status": "solved"}),
                               ("/api/me/hint", {"slug": "two-sum", "level": 1}),
                               ("/api/me/targets", {"topic": "Graph", "target": 20}),
                               ("/api/me/targets/reset", {}),
                               ("/api/me/codeforces", {"handle": "tourist"}),
                               ("/api/auth/logout", {}), ("/api/auth/delete", {"password": PW}),
                               ("/api/auth/login", {"username": "asha", "password": PW}),
                               ("/api/auth/signup", {"username": "mallory", "password": PW})):
                r = c.post(path, json=body, headers=headers)
                self.assertEqual(r.status_code, 403, (headers, path))
                self.assertEqual(r.json(), {"detail": "Cross-origin request refused."})
        # Nothing happened: no data, no logout, no deletion, no new account.
        for table in USER_TABLES:
            self.assertEqual(self.count(table), 0, table)
        self.assertEqual((self.count("users"), self.count("sessions")), (1, 1))
        self.assertEqual(c.get("/api/auth/me").status_code, 200)
        # The page's own requests carry the app's origin and pass.
        for headers in ({"Origin": "http://testserver"}, {"Referer": "http://testserver/"}, {}):
            self.assertEqual(c.post("/api/me/skills", json={"text": "Array x2"}, headers=headers).status_code, 200)
        # Reads are not blocked by Origin, but no CORS header ever invites another origin to read the answer.
        r = c.get("/api/me/report", headers={"Origin": "https://evil.example"})
        self.assertEqual(r.status_code, 200)
        self.assertFalse([h for h in r.headers if h.lower().startswith("access-control-")])
        pre = c.options("/api/me/skills", headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "POST"})
        self.assertFalse([h for h in pre.headers if h.lower().startswith("access-control-")])

    def test_non_json_content_type_is_rejected(self):
        c = self.signup("asha")
        body = '{"text": "Array x30"}'
        # The three types an HTML form can send, and no type at all.
        for ctype in ("text/plain", "application/x-www-form-urlencoded", "multipart/form-data; boundary=x", None):
            headers = {"Content-Type": ctype} if ctype else {}
            r = c.post("/api/me/skills", content=body, headers=headers)
            self.assertEqual(r.status_code, 415, ctype)
            self.assertIn("application/json", r.json()["detail"])
            self.assertEqual(c.post("/api/auth/logout", content="", headers=headers).status_code, 415)
            r = self.client().post("/api/auth/login", content='{"username": "asha", "password": "%s"}' % PW, headers=headers)
            self.assertEqual(r.status_code, 415)
        self.assertEqual(self.count("skills"), 0)
        self.assertEqual(c.get("/api/auth/me").status_code, 200)           # the 415 logouts did not log out
        r = c.post("/api/me/skills", content=body, headers={"Content-Type": "application/json; charset=utf-8"})
        self.assertEqual(r.status_code, 200)

    def test_no_api_route_changes_state_on_get(self):
        # The CSRF defence only guards non-GET methods, so this rule must hold.
        for method, path in self.api_routes():
            if method == "GET":
                # The provider callback is the one exception: it creates a session.
                # It is guarded by the `state` cookie instead (tests/test_oauth.py
                # checks that). /start used to be a second one; it is a POST now.
                # The two LeetCode list routes change nothing of the user's either: at most they make
                # the server renew its SHARED copy of a public list (tests/test_lists.py checks that no
                # per-user table is written and that a fresh copy means no request at all).
                self.assertIn(path, ("/api/roles", "/api/auth/me", "/api/me/report", "/api/me/history", "/api/me/export", "/api/auth/providers",
                                     "/api/auth/{provider}/callback", "/api/me/leetcode/daily", "/api/me/leetcode/problems"))
            else:
                self.assertEqual(method, "POST")

    def test_security_headers_on_every_response(self):
        c = self.signup("asha")
        responses = {"/": c.get("/"), "/static/app.js": c.get("/static/app.js"), "/static/app.css": c.get("/static/app.css"),
                     "/fonts/OFL-Archivo.txt": c.get("/fonts/OFL-Archivo.txt"), "/missing": c.get("/missing"),
                     "/api/roles": c.get("/api/roles"), "/api/me/report": c.get("/api/me/report"),
                     "401": self.c.get("/api/me/report"),
                     "403": c.post("/api/me/skills", json={}, headers={"Origin": "https://evil.example"}),
                     "422": c.post("/api/me/skills", json={}),
                     "login-401": self.login(self.client(), "asha", "wrong password")}
        self.assertEqual([r.status_code for r in responses.values()], [200, 200, 200, 200, 404, 200, 200, 401, 403, 422, 401])
        for name, r in responses.items():
            h = r.headers
            csp = dict(part.strip().split(" ", 1) for part in h["content-security-policy"].split(";"))
            self.assertEqual(csp["default-src"], "'self'", name)
            self.assertEqual(csp["script-src"], "'self'", name)
            for directive, value in (("frame-ancestors", "'none'"), ("base-uri", "'none'"),
                                     ("form-action", "'self'"), ("object-src", "'none'")):
                self.assertEqual(csp[directive], value, (name, directive))
            self.assertNotIn("unsafe", h["content-security-policy"], name)   # neither unsafe-inline nor unsafe-eval, anywhere
            self.assertNotIn("*", h["content-security-policy"], name)
            self.assertEqual(h["x-content-type-options"], "nosniff", name)
            self.assertEqual(h["referrer-policy"], "no-referrer", name)
            self.assertNotIn("strict-transport-security", h, name)           # not in production here
            if name.startswith("/api") or name[0].isdigit() or name.startswith("login"):
                self.assertEqual(h["cache-control"], "no-store", name)

    def test_page_works_under_its_own_csp(self):
        # script-src 'self' with no 'unsafe-inline' only works if the page has
        # nothing inline. Check the served page against the served policy.
        r = self.c.get("/")
        csp = r.headers["content-security-policy"]
        script_src = re.search(r"script-src ([^;]*)", csp).group(1)
        self.assertNotIn("unsafe-inline", script_src)
        self.assertNotIn("unsafe-inline", csp)
        scripts = re.findall(r"<script\b([^>]*)>(.*?)</script>", r.text, re.S)
        self.assertEqual(len(scripts), 4)   # theme.js, landing.js, net.js, app.js
        for attrs, body in scripts:
            self.assertRegex(attrs, r'src="/static/[a-z]+\.js\?v=[0-9a-f]{12}"')
            self.assertEqual(body.strip(), "")
        self.assertNotIn("<style", r.text)
        self.assertNotRegex(r.text, r"\sstyle\s*=")
        self.assertNotRegex(r.text, r"\son[a-z]+\s*=")
        self.assertNotIn("javascript:", r.text)
        # The pre-paint theme script is a blocking script in <head>, before the stylesheet.
        self.assertLess(r.text.index("/static/theme.js"), r.text.index("/static/app.css"))
        js = self.c.get("/static/app.js").text
        self.assertNotRegex(js, r"""\bstyle:\s*["']|setAttribute\(\s*["']style""")   # no style="" built in script either

    def test_signed_out_view_is_in_the_page(self):
        page = self.c.get("/").text
        for needle in ('autocomplete="username"', 'autocomplete="current-password"', 'autocomplete="new-password"',
                       'role="tablist"', '<div id="providers" class="providers">',
                       # In place from the start, so a late answer moves nothing, but off until the server says otherwise.
                       '<button class="btn btn-primary btn-lg" type="button" data-provider="google" aria-disabled="true"',
                       '<button class="btn btn-line btn-lg" type="button" data-provider="github" aria-disabled="true"',
                       "never asks for your LeetCode or Codeforces password", "cannot be reset"):
            self.assertIn(needle, page)
        self.assertNotIn("label, not a login", page)
        self.assertNotIn('id="user"', page)
        # Every password field has a label, an error slot it points to, and a show/hide button.
        for field in ("loginPass", "signupPass", "deletePass"):
            self.assertIn(f'<label for="{field}">', page)
            self.assertRegex(page, rf'<input id="{field}"[^>]*type="password"[^>]*aria-describedby="\w+Err')
            self.assertIn(f'data-for="{field}"', page)
        self.assertIn('<label for="deleteUser">', page)
        self.assertNotIn("disabled", page.replace("aria-disabled", ""))


if __name__ == "__main__":
    unittest.main()
