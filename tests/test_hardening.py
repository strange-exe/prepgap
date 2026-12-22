"""Regression tests for the security audit. One class per finding.

Each test here failed against the code as it was before the fix; the class
docstring says what went wrong. No network is used. Where a finding was a
race, real threads are used and the password hash is slowed down a little,
so the old behaviour (count only after the hash) would show reliably.
"""
import pathlib
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest import mock

from fastapi.testclient import TestClient

import support
import test_auth
import test_oauth
from prepgap import auth, cf, config, importer, oauth, web
from prepgap.report import gaps

PW = test_auth.PW
ROOT = pathlib.Path(__file__).parent.parent
JSON = {"Content-Type": "application/json"}


def slow_hash(seconds=0.05):
    """auth._scrypt, but slow enough that parallel requests overlap."""
    real = auth._scrypt

    def slow(*args, **kwargs):
        time.sleep(seconds)
        return real(*args, **kwargs)
    return mock.patch.object(auth, "_scrypt", slow)


def parallel(n, fn):
    """Run fn(i) for i in 0..n-1 on n threads that start together."""
    gate = threading.Barrier(n)

    def run(i):
        gate.wait()
        return fn(i)
    with ThreadPoolExecutor(n) as pool:
        return list(pool.map(run, range(n)))


class ThrottleRaceTest(test_auth.Base):
    """The limits were "check, hash for 0.2 s, then count": a parallel burst
    all read the old count. 100 requests got 44 guesses against a limit of 5."""

    def test_a_parallel_burst_gets_no_more_guesses_than_the_limit(self):
        self.signup("asha")
        with slow_hash():
            codes = parallel(20, lambda i: self.login(self.client(), "asha", f"wrong password {i}").status_code)
        self.assertEqual(sorted(codes), [401] * auth.MAX_FAILS_PER_USER + [429] * (20 - auth.MAX_FAILS_PER_USER))
        self.assertEqual(self.count("auth_events", "WHERE key = 'login-user:asha'"), auth.MAX_FAILS_PER_USER)

    def test_a_parallel_burst_of_signups_stops_at_the_limit(self):
        with mock.patch.object(auth, "MAX_SIGNUPS_PER_IP", 3), slow_hash():
            codes = parallel(12, lambda i: self.client().post(
                "/api/auth/signup", json={"username": f"user{i}", "password": PW}).status_code)
        self.assertEqual(sorted(codes), [201] * 3 + [429] * 9)
        self.assertEqual(self.count("users"), 3)

    def test_a_correct_password_is_not_left_behind_as_a_failure(self):
        # The failure slots are reserved before the hash; success gives them back.
        self.signup("asha")
        for _ in range(3):
            self.assertEqual(self.login(self.client(), "asha").status_code, 200)
        self.assertEqual(self.count("auth_events", "WHERE key NOT LIKE 'login-try-ip:%' AND key NOT LIKE 'signup-ip:%'"), 0)

    def test_a_success_gives_back_one_slot_not_every_failure_of_that_second(self):
        # Otherwise a client with one valid account could wipe its address's
        # failure count by logging in between guesses.
        self.signup("asha")
        for i in range(4):
            self.login(self.client(), f"other{i}", "wrong password")
        self.assertEqual(self.login(self.client(), "asha").status_code, 200)      # same second (the clock is frozen)
        self.assertEqual(self.count("auth_events", "WHERE key LIKE 'login-ip:%'"), 4)

    def test_reserve_is_all_or_nothing(self):
        s = self.store
        self.assertIsNone(s.reserve_events([("a", 1, 60), ("b", 5, 60)], 1000))
        self.assertEqual(s.reserve_events([("b", 5, 60), ("a", 1, 60)], 1010), (60, 1000))
        self.assertEqual(s.count_events("b", 0)[0], 1)          # "b" was not counted for the refused request
        self.assertIsNone(s.reserve_events([("a", 1, 60)], 1061))  # the window has passed


class BodyLimitTest(test_auth.Base):
    """Nothing capped the request body. One unauthenticated login with a
    150 MB password was read and parsed (450 MB of memory) and answered 401."""

    def assert_refused(self, r):
        self.assertEqual((r.status_code, r.json()), (413, {"detail": "That request is too large."}))
        self.assertIn("default-src 'self'", r.headers["content-security-policy"])
        self.assertEqual(r.headers["x-content-type-options"], "nosniff")
        self.assertEqual(r.headers["cache-control"], "no-store")

    def test_a_large_body_is_refused_before_it_is_read(self):
        big = '{"username": "asha", "password": "%s"}' % ("A" * 1_000_000)
        with mock.patch.object(auth, "_scrypt") as hashed:
            for path in ("/api/auth/login", "/api/auth/signup", "/api/me/skills"):
                self.assert_refused(self.c.post(path, content=big, headers=JSON))
            hashed.assert_not_called()
        self.assertEqual(self.count("auth_events"), 0)          # refused before the route: nothing was counted

    def test_a_body_without_content_length_is_cut_off_at_the_cap(self):
        # Chunked transfer encoding announces no size, so the bytes are counted.
        def chunks():
            yield b'{"username": "asha", "password": "'
            for _ in range(40):
                yield b"A" * 4096
            yield b'"}'
        r = self.c.post("/api/auth/login", content=chunks(), headers=JSON)
        self.assertNotIn("content-length", r.request.headers)
        self.assert_refused(r)
        r = self.c.post("/api/auth/login", content="x", headers={**JSON, "Content-Length": "abc"})
        self.assertIn(r.status_code, (400, 413))                # a size that is not a number is not read either

    def test_the_largest_honest_body_still_fits(self):
        c = self.signup("asha")
        text = "Array x30\n" + "Heap (Priority Queue) x9\n" * 790
        self.assertGreater(len(text), 19_000)
        self.assertEqual(c.post("/api/me/skills", json={"text": text}).status_code, 200)
        self.assertGreater(web.MAX_BODY, 3 * 20_000)            # the paste limit, even in 3-byte characters


class ForwardedForProductionTest(test_auth.Base):
    """Production believed the FIRST X-Forwarded-For entry, which is the part a
    client writes when the proxy appends: every per-address limit could be dodged."""
    ENV = {"PREPGAP_ENV": "production"}
    BASE_URL = "https://testserver"

    def wrong_login(self, forwarded, username="ghost"):   # not `fail`: that name is unittest's own
        return self.client().post("/api/auth/login", json={"username": username, "password": "wrong password"},
                                  headers={"X-Forwarded-For": forwarded}).status_code

    def keys(self):
        return {r[0] for r in self.store._read("SELECT key FROM auth_events WHERE key LIKE 'login-ip:%'", ())}

    def test_a_forged_first_entry_does_not_change_the_throttle_key(self):
        with mock.patch.object(auth, "MAX_FAILS_PER_IP", 2):
            codes = [self.wrong_login(f"198.51.100.{i}, 203.0.113.9", f"user{i}") for i in range(3)]
        self.assertEqual(codes, [401, 401, 429])
        self.assertEqual(self.keys(), {"login-ip:203.0.113.9"})   # the entry the proxy wrote, not the client's

    def test_different_real_clients_are_counted_separately(self):
        with mock.patch.object(auth, "MAX_FAILS_PER_IP", 1):
            self.assertEqual([self.wrong_login("203.0.113.9"), self.wrong_login("203.0.113.10"), self.wrong_login("203.0.113.9")],
                             [401, 401, 429])

    def test_entries_are_counted_from_the_right(self):
        pick = config.client_address
        self.assertEqual(pick(["6.6.6.6, 203.0.113.9"], "10.0.0.1", 1), "203.0.113.9")
        self.assertEqual(pick(["6.6.6.6, 203.0.113.9, 10.9.9.9"], "10.0.0.1", 2), "203.0.113.9")
        self.assertEqual(pick(["6.6.6.6", "203.0.113.9"], "10.0.0.1", 1), "203.0.113.9")     # two header lines
        self.assertEqual(pick(["2001:DB8::1"], "10.0.0.1", 1), "2001:db8::/64")
        # Not through the expected proxies, or not an address: the socket's peer.
        for header in ([], [""], ["not an address"], ["x" * 5000], ["1.2.3.4, "]):
            self.assertEqual(pick(header, "10.0.0.1", 1), "10.0.0.1", header)
        self.assertEqual(pick(["203.0.113.9"], "10.0.0.1", 2), "10.0.0.1")                   # fewer entries than hops

    def test_junk_in_the_header_cannot_become_a_key(self):
        self.wrong_login("x" * 3000)
        self.assertEqual(self.keys(), {"login-ip:testclient"})

    def test_the_number_of_hops_is_a_checked_setting(self):
        self.assertEqual(config.trusted_proxy_hops({}), 1)
        self.assertEqual(config.trusted_proxy_hops({"PREPGAP_TRUSTED_PROXY_HOPS": " 2 "}), 2)
        for bad in ("0", "-1", "two", "1.5", "99"):
            env = {**test_deploy_prod(), "PREPGAP_TRUSTED_PROXY_HOPS": bad}
            self.assertIsNone(config.trusted_proxy_hops(env), bad)
            self.assertTrue(any("PREPGAP_TRUSTED_PROXY_HOPS" in p for p in config.production_problems(env)), bad)
        self.assertEqual(config.production_problems(test_deploy_prod()), [])

    def test_uvicorn_is_never_told_to_trust_the_header(self):
        for env in ({}, test_deploy_prod(), {**test_deploy_prod(), "PREPGAP_FORWARDED_ALLOW_IPS": "*"}):
            options = config.server_options(env)
            self.assertIs(options["proxy_headers"], False)
            self.assertNotIn("forwarded_allow_ips", options)


def test_deploy_prod():
    # Made-up values (the password is the word "password").
    return {"PREPGAP_ENV": "production", "PREPGAP_BASE_URL": "https://prepgap.example",
            "DATABASE_URL": "postgresql://user:password@db.example/prepgap"}


class LockoutTest(test_auth.Base):
    """Five anonymous failed logins locked a username for everybody, and also
    stopped the signed-in owner from deleting the account."""
    ENV = {"PREPGAP_ENV": "production"}       # so that the test can come from different addresses
    BASE_URL = "https://testserver"

    def login_from(self, address, username, password=PW):
        return self.client().post("/api/auth/login", json={"username": username, "password": password},
                                  headers={"X-Forwarded-For": address})

    def test_a_stranger_cannot_lock_the_owner_out_of_signing_in(self):
        self.signup("asha")
        codes = [self.login_from("198.51.100.7", "asha", "wrong password").status_code for _ in range(6)]
        self.assertEqual(codes, [401] * 5 + [429])                             # the stranger is locked ...
        self.assertEqual(self.login_from("198.51.100.7", "asha").status_code, 429)   # ... even with the right password
        self.assertEqual(self.login_from("203.0.113.5", "asha").status_code, 200)    # the owner, elsewhere, is not

    def test_guessing_from_many_addresses_still_hits_a_per_username_cap(self):
        self.signup("asha")
        with mock.patch.object(auth, "MAX_FAILS_PER_USER_ANY_ADDRESS", 7):
            codes = [self.login_from(f"198.51.100.{i // 4}", "asha", "wrong password").status_code for i in range(8)]
            self.assertEqual(codes, [401] * 7 + [429])
            self.assertEqual(self.login_from("203.0.113.5", "asha").status_code, 429)
        self.assertGreater(auth.MAX_FAILS_PER_USER_ANY_ADDRESS, auth.MAX_FAILS_PER_IP)   # one address cannot reach it alone

    def test_a_stranger_cannot_block_the_owner_from_deleting_the_account(self):
        owner = self.signup("asha")
        for _ in range(6):
            self.login(self.client(), "asha", "wrong password")                # same address as the owner, even
        r = owner.post("/api/auth/delete", json={"password": PW})
        self.assertEqual((r.status_code, r.json()), (200, {"deleted": True}))

    def test_wrong_guesses_at_the_delete_prompt_are_still_limited_and_leave_no_rows(self):
        owner = self.signup("asha")
        codes = [owner.post("/api/auth/delete", json={"password": "not the password"}).status_code for _ in range(6)]
        self.assertEqual(codes, [403] * 5 + [429])
        self.assertEqual(owner.post("/api/auth/delete", json={"password": PW}).status_code, 429)
        self.assertEqual(self.login(self.client(), "asha").status_code, 200)   # the prompt's lock is not a login lock
        self.login(self.client(), "asha", "wrong password")
        self.clock += auth.THROTTLE_WINDOW
        self.assertEqual(owner.post("/api/auth/delete", json={"password": PW}).status_code, 200)
        left = self.store._read("SELECT key FROM auth_events WHERE key LIKE 'delete-user:%' OR key LIKE 'login-user:%' "
                                "OR key LIKE 'login-pair:%'", ())
        self.assertEqual(left, [])                                             # nothing outlives the account


class SurrogatePasswordTest(test_auth.Base):
    """A password holding half of a UTF-16 pair cannot be encoded for hashing:
    signup crashed with a 500, and login skipped the hash (a faster answer)."""
    BODY = b'{"username": "asha", "password": "\\ud800aaaaaaaaaaaa"}'

    def test_signup_answers_422_with_the_password_rule(self):
        r = self.c.post("/api/auth/signup", content=self.BODY, headers=JSON)
        self.assertEqual((r.status_code, r.json()), (422, {"detail": auth.PASSWORD_RULE}))
        self.assertEqual(self.count("users"), 0)
        self.assertFalse(auth.valid_password("\ud800" + "a" * 12))

    def test_login_still_costs_one_hash(self):
        self.signup("asha")
        stored = self.store.get_user_by_name("asha")["password_hash"]
        # Spy on the hash function itself: the old code did call auth._scrypt,
        # which then failed on .encode() before any hashing happened.
        with mock.patch.object(auth.hashlib, "scrypt", wraps=auth.hashlib.scrypt) as spy:
            self.assertFalse(auth.verify_password("\ud800" + "a" * 12, stored))
            self.assertFalse(auth.verify_password("\ud800" + "a" * 12, None))
            self.assertEqual(spy.call_count, 2)
            r = self.c.post("/api/auth/login", content=self.BODY, headers=JSON)
            self.assertEqual((r.status_code, spy.call_count), (401, 3))


class FlowCookieTest(test_oauth.OAuthBase):
    """In production the state cookie was __Secure-…, which a sibling subdomain
    may set with Domain=. Whoever can plant the cookie can pass the state check
    and sign the victim in to their own account.

    What a unit test can show is the cookie the server sends. That browsers
    refuse a planted __Host- cookie is the browsers' rule (RFC 6265bis), not
    something this test can exercise."""
    ENV = {**test_oauth.ENV, "PREPGAP_ENV": "production"}
    BASE_URL = "https://testserver"

    def test_flow_cookies_carry_the_host_prefix(self):
        r = self.start("google")
        lines = r.headers.get_list("set-cookie")
        self.assertEqual(sorted(l.split("=")[0] for l in lines),
                         ["__Host-prepgap_oauth_pkce_google", "__Host-prepgap_oauth_state_google"])
        for line in lines:
            attrs = {a.strip().lower() for a in line.split(";")[1:]}
            self.assertLessEqual({"secure", "httponly", "path=/", "samesite=lax"}, attrs)
            self.assertFalse([a for a in attrs if a.startswith("domain")])

    def test_a_cookie_under_the_old_names_is_not_accepted(self):
        code, params = self.fake.approve(self.start("github").headers["location"], test_oauth.ASHA_GH)
        victim = self.client()
        for name in ("__Secure-prepgap_oauth_state", "prepgap_oauth_state", "prepgap_oauth_state_github",
                     "__Host-prepgap_oauth_state_google"):
            victim.cookies.set(name, params["state"])
            r = victim.get("/api/auth/github/callback", params={"code": code, "state": params["state"]},
                           follow_redirects=False)
            self.assertEqual(r.headers["location"], "/?auth_error=state", name)
        self.assertEqual(self.fake.calls, [])
        self.assertEqual(victim.get("/api/auth/me").json()["user"], None)


class OAuthCallbackBudgetTest(test_oauth.OAuthBase):
    """Callbacks were counted BEFORE the state check, so any web page could
    spend a visitor's (and their whole network's) budget with <img> tags."""

    def test_callbacks_without_a_valid_state_are_not_counted(self):
        for i in range(oauth.MAX_CALLBACKS_PER_IP + 5):
            r = self.client().get(f"/api/auth/github/callback?n={i}", follow_redirects=False)
            self.assertEqual(r.headers["location"], "/?auth_error=state")
        self.assertEqual(self.count("auth_events"), 0)
        self.assertEqual(self.sign_in("github", test_oauth.ASHA_GH).headers["location"], "/")

    def test_new_provider_accounts_are_reserved_under_the_signup_limit(self):
        with mock.patch.object(auth, "MAX_SIGNUPS_PER_IP", 2):
            where = parallel(6, lambda i: self.sign_in("google", {"sub": f"g-{i}", "name": "user"},
                                                       self.client()).headers["location"])
        self.assertEqual(sorted(where), ["/"] * 2 + ["/?auth_error=limit"] * 4)
        self.assertEqual(self.count("users"), 2)


class OAuthStartTest(test_oauth.OAuthBase):
    """/start was a GET: any site could send a visitor there, and a provider
    that already knew the app bounced them back into a different session."""

    def test_start_cannot_be_triggered_by_a_link_or_a_foreign_page(self):
        victim = self.signup("victim")
        r = victim.get("/api/auth/github/start", follow_redirects=False)       # <a href>, <img>, location = ...
        self.assertEqual(r.status_code, 405)
        self.assertNotIn("set-cookie", r.headers)
        self.assertNotIn("location", r.headers)
        for headers in ({"Origin": "https://evil.example"}, {"Origin": "null"}, {"Referer": "https://evil.example/x"}):
            r = victim.post("/api/auth/github/start", json={}, headers=headers)
            self.assertEqual(r.status_code, 403, headers)
            self.assertNotIn("set-cookie", r.headers)
        # An HTML form cannot send JSON, so a cross-site <form method=post> fails too.
        r = victim.post("/api/auth/github/start", content="", headers={"Content-Type": "application/x-www-form-urlencoded"})
        self.assertEqual(r.status_code, 415)
        self.assertEqual(victim.get("/api/auth/me").json()["user"]["username"], "victim")
        self.assertEqual(self.fake.calls, [])

    def test_the_page_starts_a_sign_in_with_a_same_origin_post(self):
        r = self.c.post("/api/auth/github/start", json={}, headers={"Origin": self.BASE_URL})
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.json()["url"].startswith(test_oauth.FAKE["github"].authorize + "?"))
        self.assertEqual(r.headers["cache-control"], "no-store")
        js, page = self.c.get("/static/app.js").text, self.c.get("/").text
        self.assertNotIn('href="/api/auth/', page)                             # no link that a GET could follow
        self.assertRegex(page, r'<button[^>]*type="button"[^>]*data-provider="google"')
        self.assertRegex(page, r'<button[^>]*type="button"[^>]*data-provider="github"')
        self.assertIn('"/api/auth/" + ', js)


class ErrorReplyTest(test_auth.Base):
    """An unhandled exception escaped the guard, so the 500 had no security
    headers; and the stock 422 reply echoed the rejected input back."""

    def assert_headers(self, r):
        self.assertIn("frame-ancestors 'none'", r.headers["content-security-policy"])
        self.assertEqual(r.headers["x-content-type-options"], "nosniff")
        self.assertEqual(r.headers["x-frame-options"], "DENY")
        self.assertEqual(r.headers["referrer-policy"], "no-referrer")
        self.assertEqual(r.headers["cache-control"], "no-store")

    def test_nan_in_a_body_is_a_422_with_headers(self):
        for body in ('{"username": NaN, "password": "x"}', '{"username": Infinity, "password": "x"}'):
            r = self.c.post("/api/auth/login", content=body, headers=JSON)
            self.assertEqual(r.status_code, 422, body)
            self.assert_headers(r)
        c = self.signup("asha")
        for value in ("1e400", "Infinity", "NaN"):
            r = c.post("/api/me/skills", content='{"text": "Array x3", "difficulty": {"Easy": %s}}' % value, headers=JSON)
            self.assertEqual(r.status_code, 422, value)
            self.assert_headers(r)

    def test_a_422_does_not_echo_what_was_sent(self):
        r = self.c.post("/api/auth/login", json={"password": "a-typed-password-NOT-REAL"})
        self.assertEqual(r.status_code, 422)
        self.assertNotIn("NOT-REAL", r.text)
        self.assertEqual(r.json(), {"detail": [{"loc": ["body", "username"], "msg": "Field required", "type": "missing"}]})
        r = self.c.post("/api/auth/signup", json={"username": ["a-typed-name-NOT-REAL"], "password": {"x": "NOT-REAL"}})
        self.assertEqual(r.status_code, 422)
        self.assertNotIn("NOT-REAL", r.text)
        self.assertEqual({tuple(d) for d in r.json()["detail"]}, {("loc", "msg", "type")})

    def test_an_unhandled_error_is_a_500_with_headers_and_no_detail(self):
        c = self.signup("asha")
        with mock.patch.object(self.store, "get_profile", side_effect=RuntimeError("secret detail NOT-REAL")), \
                self.assertLogs("prepgap", "ERROR") as logs:
            r = c.get("/api/me/report")
        self.assertEqual((r.status_code, r.json()), (500, {"detail": "Something went wrong on the server. Try again."}))
        self.assert_headers(r)
        logged = "\n".join(logs.output)
        self.assertIn("Unhandled RuntimeError in GET /api/me/report", logged)   # enough to find the bug ...
        self.assertIn("web.py", logged)
        self.assertNotIn("NOT-REAL", logged)                                    # ... without the message's content


class CountBoundsTest(test_auth.Base):
    """Solved counts had no upper bound: 5,000 digits crashed the save with a
    500, and 400 digits were stored and then broke every later report."""

    def setUp(self):
        super().setUp()
        self.c = self.signup("asha")

    def test_absurd_counts_are_not_accepted(self):
        for digits in ("9" * 5000, "9" * 400, "100001", "9" * 7):
            r = self.c.post("/api/me/skills", json={"text": "Array x" + digits})
            self.assertEqual(r.status_code, 422, len(digits))
        self.assertEqual(self.count("skills"), 0)
        self.assertEqual(self.c.get("/api/me/report").status_code, 200)

    def test_an_out_of_range_chip_is_skipped_and_the_rest_is_kept(self):
        self.assertEqual(importer.parse_skills("Array x30 Trie x" + "9" * 400 + " Graph x100,000\nStack\nx" + "9" * 50),
                         {"Array": 30, "Graph": 100_000})
        self.assertEqual(importer.MAX_COUNT, 100_000)

    def test_difficulty_counts_have_an_upper_bound(self):
        for bad in (10 ** 38, 100_001):
            r = self.c.post("/api/me/skills", json={"text": "Array x3", "difficulty": {"Easy": bad, "Medium": 1, "Hard": 1}})
            self.assertEqual(r.status_code, 422, bad)
        r = self.c.post("/api/me/skills", content='{"text": "Array x3", "difficulty": {"Easy": %s}}' % ("9" * 5000), headers=JSON)
        self.assertIn(r.status_code, (400, 422))
        ok = self.c.post("/api/me/skills", json={"text": "Array x3", "difficulty": {"Easy": 100_000, "Medium": 0, "Hard": 0}})
        self.assertEqual(ok.status_code, 200)

    def test_a_huge_count_already_in_the_database_does_not_break_the_report(self):
        uid = self.uid("asha")
        self.store.save_skills(uid, {"Array": int("9" * 400), "Graph": 2})     # as saved before the bound existed
        r = self.c.get("/api/me/report")
        self.assertEqual(r.status_code, 200)
        array = next(g for g in r.json()["gaps"] if g["topic"] == "Array")
        self.assertEqual((array["gap"], array["priority"]), (0, 0))
        self.assertEqual(gaps({"A": 10 ** 400, "B": 5}, {"A": (2, 10), "B": (2, 10)})[0]["gap"], 0.5)


class ImporterCostTest(unittest.TestCase):
    """The chip regex was quadratic: one 20,000-character line with no count
    took about 4 seconds, holding Python's global lock (the server froze)."""

    def test_a_long_line_parses_in_linear_time(self):
        for text in ("a" * 20_000, "a " * 10_000, "x " * 10_000, "x" * 20_000, "a(" * 10_000, "\n".join(["a" * 199] * 100)):
            start = time.perf_counter()
            self.assertEqual(importer.parse_skills(text), {})
            # Measured: under 3 ms. The old code needed 2.4-3.7 s for these.
            self.assertLess(time.perf_counter() - start, 0.25, text[:6])

    def test_the_rewrite_reads_chips_as_before(self):
        cases = {"Dynamic Programming x17": {"Dynamic Programming": 17},
                 "Backtracking x6 Quickselect x2": {"Backtracking": 6, "Quickselect": 2},
                 "Heap (Priority Queue) x9   Matrix ×1,024": {"Heap (Priority Queue)": 9, "Matrix": 1024},
                 "320 problems: Array X5": {"Array": 5},
                 "Advanced Trie x 2": {"Trie": 2},
                 "3D Tree x4": {"D Tree": 4},
                 "Dynamic\tProgramming x5": {"Programming": 5},
                 "Trie\n\nx2": {"Trie": 2},
                 "x12": {}, "Array x": {}, ": x5": {}}
        for text, expected in cases.items():
            self.assertEqual(importer.parse_skills(text), expected, text)


class LoginCostTest(test_auth.Base):
    """Only FAILED logins were limited. One valid account could ask for
    unlimited hashes (parking every worker thread) and unlimited session rows."""

    def test_every_login_attempt_counts_toward_a_per_address_limit(self):
        self.signup("asha")
        with mock.patch.object(auth, "MAX_LOGINS_PER_IP", 3):
            codes = [self.login(self.client(), "asha").status_code for _ in range(4)]
            self.assertEqual(codes, [200, 200, 200, 429])
            with mock.patch.object(auth, "_scrypt") as hashed:
                self.assertEqual(self.login(self.client(), "asha").status_code, 429)
                hashed.assert_not_called()
            self.clock += auth.THROTTLE_WINDOW
            self.assertEqual(self.login(self.client(), "asha").status_code, 200)
        self.assertGreater(auth.MAX_LOGINS_PER_IP, auth.MAX_FAILS_PER_IP)

    def test_sessions_per_account_are_capped_and_the_oldest_goes(self):
        first = self.signup("asha")
        other = self.signup("ravi")
        with mock.patch.object(auth, "MAX_SESSIONS_PER_USER", 3):
            clients = []
            for _ in range(5):
                self.clock += 1
                clients.append(self.client())
                self.assertEqual(self.login(clients[-1], "asha").status_code, 200)
        uid = int(self.uid("asha"))
        self.assertEqual(self.count("sessions", "WHERE user_id = ?", (uid,)), 3)
        self.assertEqual([c.get("/api/auth/me").json()["user"] is not None for c in [first] + clients], [False, False, False, True, True, True])
        self.assertEqual(other.get("/api/auth/me").status_code, 200)           # another account's session is untouched

    def test_the_newest_session_survives_even_within_one_second(self):
        self.signup("asha")
        with mock.patch.object(auth, "MAX_SESSIONS_PER_USER", 2):
            for _ in range(4):
                c = self.client()
                self.login(c, "asha")
                self.assertEqual(c.get("/api/auth/me").status_code, 200)       # the clock did not move
        self.assertEqual(self.count("sessions"), 2)

    def test_a_full_hash_queue_refuses_instead_of_parking_the_thread(self):
        self.signup("asha")
        full = threading.BoundedSemaphore(1)
        full.acquire()                                                         # as if the queue were full
        with mock.patch.object(auth, "_hash_queue", full):
            self.assertRaises(auth.Busy, auth.hash_password, PW)
            self.assertRaises(auth.Busy, auth.verify_password, PW, None)
            before = self.count("auth_events")
            r = self.login(self.client(), "asha", "wrong password")
            self.assertEqual((r.status_code, r.headers["retry-after"]), (503, "3"))
            self.assertIn("busy", r.json()["detail"])
            self.assertEqual(self.count("auth_events"), before)                # nothing was checked, nothing is counted
            r = self.client().post("/api/auth/signup", json={"username": "ravi", "password": PW})
            self.assertEqual(r.status_code, 503)
            self.assertEqual((self.count("auth_events"), self.count("users")), (before, 1))
        self.assertEqual(self.login(self.client(), "asha").status_code, 200)   # the slot is given back afterwards

    def test_waiting_hashes_are_bounded(self):
        # 30 parallel logins: at most HASH_QUEUE may be hashing or waiting at
        # any moment; the rest are answered at once.
        self.signup("asha")
        active, peak, lock = 0, 0, threading.Lock()
        real = auth.hashlib.scrypt

        def counted(*args, **kwargs):
            time.sleep(0.05)
            return real(*args, **kwargs)
        real_queue = auth._hash_queue

        class Spy:
            def acquire(self, blocking=True):
                nonlocal active, peak
                got = real_queue.acquire(blocking=blocking)
                if got:
                    with lock:
                        active += 1
                        peak = max(peak, active)
                return got

            def release(self):
                nonlocal active
                with lock:
                    active -= 1
                real_queue.release()
        # (The per-username failure limit is raised here: a login in flight holds
        # a reserved failure slot until its hash is done, and this test is about
        # the queue, not about 30 simultaneous logins to one account.)
        with mock.patch.object(auth.hashlib, "scrypt", counted), mock.patch.object(auth, "_hash_queue", Spy()), \
                mock.patch.object(auth, "MAX_FAILS_PER_USER", 100):
            codes = parallel(30, lambda i: self.login(self.client(), "asha").status_code)
        self.assertLessEqual(peak, auth.HASH_QUEUE)
        self.assertLessEqual(set(codes), {200, 503})
        self.assertGreaterEqual(codes.count(200), 4)


class GitignoreTest(unittest.TestCase):
    """Only `.env` and `*.db` were ignored: `.env.production` (database
    password) or a SQLite journal (password hashes) would be committed."""

    def test_secret_bearing_files_are_ignored(self):
        lines = {l.strip() for l in (ROOT / ".gitignore").read_text().splitlines()}
        for pattern in (".env", ".env.*", "!.env.example", "*.db", "*.db-journal", "*.db-wal", "*.db-shm", "*.sqlite*"):
            self.assertIn(pattern, lines)
        self.assertTrue((ROOT / ".env.example").exists())                      # the template stays in the repository


class CodeforcesSlotTest(unittest.TestCase):
    """The one upstream slot answered 429 to everyone else, and the only other
    limit was per account: a few free accounts could keep the panel unusable."""

    def setUp(self):
        fast = mock.patch.object(auth, "SCRYPT_N", 2 ** 4)
        fast.start()
        self.addCleanup(fast.stop)
        self.app = support.new_app(self)

    def signed_in(self, username):
        c = TestClient(self.app)
        self.assertEqual(c.post("/api/auth/signup", json={"username": username, "password": PW}).status_code, 201)
        return c

    def test_a_second_person_waits_for_the_slot_instead_of_failing(self):
        a, b = self.signed_in("attacker"), self.signed_in("victim01")
        started = threading.Event()

        def slow_fetch(handle):
            started.set()
            time.sleep(0.4)
            return []
        with mock.patch.object(cf, "fetch_status", slow_fetch), mock.patch.object(cf, "suggest", return_value=[]):
            t = threading.Thread(target=lambda: a.post("/api/me/codeforces", json={"handle": "tourist"}))
            t.start()
            self.assertTrue(started.wait(5))
            r = b.post("/api/me/codeforces", json={"handle": "petr"})          # arrives while the slot is taken
            t.join()
        self.assertEqual(r.status_code, 200)

    def test_waiting_is_bounded_in_time_and_in_number(self):
        a, b = self.signed_in("attacker"), self.signed_in("victim01")
        started, release = threading.Event(), threading.Event()

        def stuck_fetch(handle):
            started.set()
            release.wait(5)
            return []
        with mock.patch.object(cf, "fetch_status", stuck_fetch), mock.patch.object(web, "CF_WAIT", 0.1):
            t = threading.Thread(target=lambda: a.post("/api/me/codeforces", json={"handle": "tourist"}))
            t.start()
            self.assertTrue(started.wait(5))
            r = b.post("/api/me/codeforces", json={"handle": "petr"})
            release.set()
            t.join()
        self.assertEqual(r.status_code, 429)
        self.assertIn("Another Codeforces sync", r.json()["detail"])
        self.assertLessEqual(web.CF_WAITERS, 5)                                # each waiter holds a worker thread

    def test_new_accounts_do_not_reset_the_per_address_budget(self):
        with mock.patch.object(cf, "fetch_status", return_value=[]) as fetch, mock.patch.object(web, "CF_MAX_PER_IP", 2):
            codes = [self.signed_in(f"user{i}").post("/api/me/codeforces", json={"handle": "tourist"}).status_code
                     for i in range(4)]
        self.assertEqual(codes, [200, 200, 429, 429])
        self.assertEqual(fetch.call_count, 2)                                  # refused before reaching Codeforces


if __name__ == "__main__":
    unittest.main()


class ClientIpHeader(unittest.TestCase):
    """PREPGAP_CLIENT_IP_HEADER: the address a CDN reports (Render + Cloudflare)."""

    def test_setting(self):
        from prepgap import config
        self.assertEqual(config.client_ip_header({}), "")
        self.assertEqual(config.client_ip_header({"PREPGAP_CLIENT_IP_HEADER": " CF-Connecting-IP "}), "cf-connecting-ip")
        self.assertIsNone(config.client_ip_header({"PREPGAP_CLIENT_IP_HEADER": "X-Forwarded-For"}))

    def test_header_address(self):
        from prepgap import config
        self.assertEqual(config.header_address(["203.0.113.9"]), "203.0.113.9")
        self.assertIsNone(config.header_address([]))
        self.assertIsNone(config.header_address(["203.0.113.9", "203.0.113.10"]))
        self.assertIsNone(config.header_address(["not an address"]))
        # IPv6 is counted per /64: one customer can use any address in theirs.
        self.assertEqual(config.header_address(["2001:db8:1:2:aaaa::1"]),
                         config.header_address(["2001:db8:1:2:bbbb::2"]))
        self.assertNotEqual(config.header_address(["2001:db8:1:2::1"]),
                            config.header_address(["2001:db8:1:3::1"]))
