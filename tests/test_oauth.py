"""Sign in with Google / GitHub, tested against an in-process fake provider.

No network: oauth._request (the one function that would open a connection) is
replaced by FakeProvider.request. The fake behaves like the real thing where
it matters to us: it only gives a token for a code it issued, to the right
client secret, redirect_uri and PKCE verifier, and each code works once.

What this file can NOT show: that the real Google and GitHub accept the
requests this app builds. That needs real credentials (see the README).
"""
import io
import logging
import os
import unittest
from unittest import mock
from urllib.parse import parse_qs, urlsplit

import support
import test_auth                      # for its Base class (temp database, tiny scrypt, movable clock)
from prepgap import auth, oauth
from prepgap.web import create_app

# Made-up values. They only have to be recognisable if they leak into a log.
BASE = "https://prepgap.example"
ENV = {"PREPGAP_BASE_URL": BASE,
       "GOOGLE_CLIENT_ID": "google-client-id", "GOOGLE_CLIENT_SECRET": "google-secret-NOT-REAL",
       "GITHUB_CLIENT_ID": "github-client-id", "GITHUB_CLIENT_SECRET": "github-secret-NOT-REAL"}
FAKE = {
    "google": oauth.Endpoints("https://google.fake/authorize", "https://google.fake/token",
                              "https://google.fake/userinfo", "openid email profile", True),
    "github": oauth.Endpoints("https://github.fake/authorize", "https://github.fake/token",
                              "https://github.fake/user", "read:user", False),
}
ASHA_G = {"sub": "g-1001", "name": "Asha Rao", "email": "asha@example.com", "email_verified": True}
ASHA_GH = {"id": 2002, "login": "Asha-Rao", "email": "asha@example.com"}


class FakeProvider:
    """Both fake providers. Hands out codes, trades them for tokens, answers userinfo."""

    def __init__(self):
        self.codes = {}          # code -> (provider, person, the authorize params)
        self.tokens = {}         # access token -> (provider, person)
        self.calls = []          # every (url, form, bearer) the app sent
        self.fail = None         # "token" or "userinfo": answer that step with an error
        self.n = 0

    def approve(self, location: str, person: dict) -> tuple[str, dict]:
        """The person approves at the provider. Returns (code, authorize params)."""
        url = urlsplit(location)
        params = {k: v[0] for k, v in parse_qs(url.query).items()}
        provider = url.hostname.split(".")[0]
        self.n += 1
        code = f"code-{self.n}-ONE-TIME"
        self.codes[code] = (provider, person, params)
        return code, params

    def request(self, url, form=None, bearer=None):
        self.calls.append((url, form, bearer))
        provider = urlsplit(url).hostname.split(".")[0]
        if url == FAKE[provider].token:
            if self.fail == "token":
                raise oauth.OAuthError("HTTP 400")
            issued = self.codes.pop(form["code"], None)          # pop: a code works once
            if issued is None or issued[0] != provider:
                return {"error": "bad_verification_code"}        # GitHub style: 200 with an error
            params = issued[2]
            ok = (form["client_id"] == ENV[f"{provider.upper()}_CLIENT_ID"]
                  and form["client_secret"] == ENV[f"{provider.upper()}_CLIENT_SECRET"]
                  and form["redirect_uri"] == params["redirect_uri"]
                  and form["grant_type"] == "authorization_code")
            if FAKE[provider].pkce:
                ok = ok and oauth.challenge(form.get("code_verifier", "")) == params.get("code_challenge")
            if not ok:
                return {"error": "invalid_grant"}
            self.n += 1
            token = f"access-token-{self.n}-SECRET"
            self.tokens[token] = (provider, issued[1])
            return {"access_token": token, "token_type": "bearer"}
        if url == FAKE[provider].userinfo:
            if self.fail == "userinfo" or self.tokens.get(bearer, (None,))[0] != provider:
                raise oauth.OAuthError("HTTP 401")
            return dict(self.tokens[bearer][1])
        raise AssertionError(f"unexpected call to {url}")


class OAuthBase(test_auth.Base):
    ENV = ENV
    APP = {"oauth_endpoints": FAKE}

    def setUp(self):
        self.fake = FakeProvider()
        p = mock.patch.object(oauth, "_request", self.fake.request)
        p.start()
        self.addCleanup(p.stop)
        super().setUp()

    def start(self, provider, c=None):
        # /start is a POST that answers with the provider address as JSON (a GET
        # link could be triggered by any website). The page then navigates
        # there itself; for the tests the address is filed under "location".
        r = (c or self.c).post(f"/api/auth/{provider}/start", json={})
        self.assertEqual(r.status_code, 200, r.text)
        r.headers["location"] = r.json()["url"]
        return r

    def sign_in(self, provider, person, c=None):
        """The whole round trip for one browser. Returns the callback response."""
        c = c or self.c
        code, params = self.fake.approve(self.start(provider, c).headers["location"], person)
        return c.get(f"/api/auth/{provider}/callback", params={"code": code, "state": params["state"]},
                     follow_redirects=False)

    def nothing_created(self):
        return (self.count("users"), self.count("identities"), self.count("sessions")) == (0, 0, 0)


class DisabledTest(test_auth.Base):
    """No environment at all: the feature is off and says so."""

    def test_off_by_default(self):
        # Base patches os.environ with nothing extra; make sure the developer's own shell does not leak in.
        with mock.patch.dict(os.environ, clear=True):
            app = support.new_app(self)
            c = test_auth.TestClient(app)
            self.assertEqual(c.get("/api/auth/providers").json(), {"google": False, "github": False})
            for provider in ("google", "github", "gitlab"):
                for step in ("start", "callback?code=x&state=y"):
                    r = (c.post(f"/api/auth/{provider}/{step}", json={}) if step == "start"
                         else c.get(f"/api/auth/{provider}/{step}", follow_redirects=False))
                    self.assertEqual((r.status_code, r.json()), (404, {"detail": "not configured"}), (provider, step))
                    self.assertNotIn("set-cookie", r.headers)

    def test_a_provider_needs_both_of_its_values_and_the_base_url(self):
        full = {"PREPGAP_BASE_URL": BASE, "GOOGLE_CLIENT_ID": "id", "GOOGLE_CLIENT_SECRET": "s"}
        self.assertEqual(set(oauth.load(full)), {"google"})                      # GitHub stays off on its own
        with mock.patch.object(oauth, "log"):                                    # the "providers are OFF" warning is expected here
            for missing in full:
                env = {k: v for k, v in full.items() if k != missing}
                self.assertEqual(oauth.load(env), {}, missing)
                self.assertEqual(oauth.load({**full, missing: "   "}), {}, missing)  # blank is not "set"
        self.assertEqual(oauth.load({}), {})

    def test_base_url_must_be_a_bare_https_origin(self):
        cfg = {"GITHUB_CLIENT_ID": "cid-VALUE", "GITHUB_CLIENT_SECRET": "sec-VALUE"}
        for bad in ("http://prepgap.example", "prepgap.example", "https://prepgap.example/app",
                    "https://prepgap.example/?x=1", "ftp://prepgap.example", "https://user@prepgap.example"):
            with self.assertLogs("prepgap.oauth", "WARNING") as logs:
                self.assertEqual(oauth.load({**cfg, "PREPGAP_BASE_URL": bad}), {}, bad)
            self.assertIn("github", logs.output[0])
            self.assertNotIn("VALUE", logs.output[0])                            # provider names, never the values
        for good, uri in (("https://prepgap.example/", "https://prepgap.example/api/auth/github/callback"),
                          ("http://localhost:8000", "http://localhost:8000/api/auth/github/callback"),
                          ("http://127.0.0.1:8782", "http://127.0.0.1:8782/api/auth/github/callback")):
            self.assertEqual(oauth.load({**cfg, "PREPGAP_BASE_URL": good})["github"].redirect_uri, uri)


class StartTest(OAuthBase):
    def cookies(self, r):
        out = {}
        for line in r.headers.get_list("set-cookie"):
            name, _, rest = line.partition("=")
            value, *attrs = [p.strip() for p in rest.split(";")]
            out[name] = (value, {a.lower() for a in attrs})
        return out

    def test_providers_are_listed_once_configured(self):
        self.assertEqual(self.c.get("/api/auth/providers").json(), {"google": True, "github": True})
        self.assertEqual(self.c.post("/api/auth/gitlab/start", json={}).status_code, 404)

    def test_google_start_redirects_with_state_pkce_and_fixed_redirect_uri(self):
        # A forged Host header must not move the callback: it comes from PREPGAP_BASE_URL.
        r = self.c.post("/api/auth/google/start", json={}, headers={"Host": "evil.example"})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(set(r.json()), {"url"})
        r.headers["location"] = r.json()["url"]
        url = urlsplit(r.headers["location"])
        self.assertEqual(f"{url.scheme}://{url.netloc}{url.path}", FAKE["google"].authorize)
        q = {k: v[0] for k, v in parse_qs(url.query).items()}
        cookies = self.cookies(r)
        state, flags = cookies["prepgap_oauth_state_google"]
        verifier, v_flags = cookies["prepgap_oauth_pkce_google"]
        self.assertEqual(q, {"response_type": "code", "client_id": "google-client-id", "scope": "openid email profile",
                             "redirect_uri": BASE + "/api/auth/google/callback", "state": state,
                             "code_challenge": oauth.challenge(verifier), "code_challenge_method": "S256"})
        self.assertNotIn("evil.example", r.headers["location"])
        self.assertNotIn("secret", r.headers["location"].lower())               # the client secret never goes to the browser
        self.assertNotIn(verifier, r.headers["location"])                       # only its hash does
        for f in (flags, v_flags):
            self.assertLessEqual({"httponly", "samesite=lax", "max-age=600", "path=/"}, f)
            self.assertNotIn("secure", f)                                        # plain-http development
        self.assertGreaterEqual(len(state), 43)                                 # 32 random bytes, base64url
        self.assertGreaterEqual(len(verifier), 43)
        self.assertNotEqual(state, self.cookies(self.start("google"))["prepgap_oauth_state_google"][0])   # new every time

    def test_github_start_has_no_pkce_and_asks_for_no_email(self):
        r = self.start("github")
        q = {k: v[0] for k, v in parse_qs(urlsplit(r.headers["location"]).query).items()}
        self.assertEqual(q["scope"], "read:user")
        self.assertEqual(q["redirect_uri"], BASE + "/api/auth/github/callback")
        self.assertNotIn("code_challenge", q)
        # The provider is in the cookie NAME (the path must be "/" for the
        # __Host- prefix used in production), so each callback reads its own.
        self.assertEqual(set(self.cookies(r)), {"prepgap_oauth_state_github"})
        self.assertIn("path=/", self.cookies(r)["prepgap_oauth_state_github"][1])

    def test_pkce_challenge_is_s256(self):
        # The test vector from RFC 7636, appendix B.
        self.assertEqual(oauth.challenge("dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk"),
                         "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM")


class ProductionCookieTest(OAuthBase):
    ENV = {**ENV, "PREPGAP_ENV": "production"}
    BASE_URL = "https://testserver"

    def test_flow_cookies_are_secure_and_the_flow_still_works(self):
        r = self.start("google")
        cookies = r.headers.get_list("set-cookie")
        self.assertEqual(len(cookies), 2)
        for line in cookies:
            # __Host-: only this exact host can set the cookie. A sibling
            # subdomain cannot plant its own state (that needs Domain=, which
            # the prefix forbids). The prefix also demands Secure and Path=/.
            self.assertRegex(line, r"^__Host-prepgap_oauth_(state|pkce)_google=")
            attrs = [p.strip().lower() for p in line.split(";")[1:]]
            self.assertIn("secure", attrs)
            self.assertIn("path=/", attrs)
            self.assertFalse([a for a in attrs if a.startswith("domain")])
        r = self.sign_in("google", ASHA_G)
        self.assertEqual(r.headers["location"], "/")
        self.assertTrue(any(c.startswith("__Host-prepgap_session=") for c in r.headers.get_list("set-cookie")))
        self.assertEqual(self.c.get("/api/auth/me").status_code, 200)


class StateTest(OAuthBase):
    def assert_state_error(self, r):
        self.assertEqual((r.status_code, r.headers["location"]), (303, "/?auth_error=state"))
        self.assertEqual(self.fake.calls, [])            # refused BEFORE any call to the provider
        self.assertTrue(self.nothing_created())

    def test_wrong_state_is_rejected(self):
        code, params = self.fake.approve(self.start("google").headers["location"], ASHA_G)
        for state in ("not-the-state", params["state"][:-1], params["state"] + "x", params["state"].upper(), "é"):
            # A fresh /start each round: any callback, rejected or not, uses the cookie up.
            self.start("google")
            self.assert_state_error(self.c.get("/api/auth/google/callback", params={"code": code, "state": state},
                                               follow_redirects=False))

    def test_missing_state_is_rejected(self):
        code, params = self.fake.approve(self.start("google").headers["location"], ASHA_G)
        # 1. No state in the URL.
        self.assert_state_error(self.c.get("/api/auth/google/callback", params={"code": code}, follow_redirects=False))
        # 2. The right state in the URL but no cookie: a browser that never started this
        #    sign-in. This is the "login CSRF" case the state exists for.
        victim = self.client()
        self.assert_state_error(victim.get("/api/auth/google/callback", params={"code": code, "state": params["state"]},
                                           follow_redirects=False))
        self.assertEqual(victim.get("/api/auth/me").json()["user"], None)

    def test_state_is_single_use(self):
        code, params = self.fake.approve(self.start("google").headers["location"], ASHA_G)
        url = {"code": code, "state": params["state"]}
        first = self.c.get("/api/auth/google/callback", params=url, follow_redirects=False)
        self.assertEqual(first.headers["location"], "/")
        cleared = [c for c in first.headers.get_list("set-cookie") if c.startswith("prepgap_oauth_")]
        self.assertEqual(len(cleared), 2)
        for line in cleared:                              # both flow cookies are told to go
            self.assertIn("Max-Age=0", line)
            self.assertRegex(line, r"Path=/(;|$)")
        calls = len(self.fake.calls)
        replay = self.c.get("/api/auth/google/callback", params=url, follow_redirects=False)
        # The replay does nothing: no call to the provider, no new account, no
        # new session. The browser is already signed in (the first callback
        # did that), so it is sent to the app WITHOUT an error. A host waking
        # from sleep can deliver the callback twice, and "that attempt
        # expired" on top of a working sign-in was a false alarm.
        self.assertEqual((replay.status_code, replay.headers["location"]), (303, "/"))
        self.assertEqual(len(self.fake.calls), calls)
        self.assertEqual((self.count("users"), self.count("identities"), self.count("sessions")), (1, 1, 1))
        self.assertNotIn("prepgap_session=", replay.headers.get("set-cookie", ""))
        # The same replay from a browser that is NOT signed in is still refused.
        self.c.post("/api/auth/logout", json={})
        again = self.c.get("/api/auth/google/callback", params=url, follow_redirects=False)
        self.assertEqual(again.headers["location"], "/?auth_error=state")
        self.assertEqual(self.c.get("/api/auth/me").json()["user"], None)

    def test_a_failed_callback_uses_the_state_up_too(self):
        code, params = self.fake.approve(self.start("google").headers["location"], ASHA_G)
        self.c.get("/api/auth/google/callback", params={"code": code, "state": "wrong"}, follow_redirects=False)
        r = self.c.get("/api/auth/google/callback", params={"code": code, "state": params["state"]}, follow_redirects=False)
        self.assert_state_error(r)

    def test_state_of_one_provider_does_not_work_at_the_other(self):
        code, params = self.fake.approve(self.start("google").headers["location"], ASHA_G)
        r = self.c.get("/api/auth/github/callback", params={"code": code, "state": params["state"]}, follow_redirects=False)
        self.assert_state_error(r)                        # the cookie is named for Google; GitHub's callback reads another

    def test_state_expires_with_its_cookie(self):
        self.assertEqual(oauth.STATE_SECONDS, 600)
        self.assertIn("Max-Age=600", self.start("google").headers["set-cookie"])


class SignInTest(OAuthBase):
    def test_first_sign_in_creates_user_identity_and_session(self):
        r = self.sign_in("google", ASHA_G)
        self.assertEqual((r.status_code, r.headers["location"]), (303, "/"))
        self.assertEqual(self.store._read("SELECT provider, subject, user_id FROM identities", ()),
                         [("google", "g-1001", int(self.uid("asha-rao")))])
        self.assertEqual(self.store.get_user_by_name("asha-rao")["password_hash"], None)
        self.assertEqual(self.count("sessions"), 1)
        self.assertEqual(self.c.get("/api/auth/me").json(), {"user": {"username": "asha-rao", "has_password": False, "avatar": None}})
        self.assertEqual(self.c.get("/api/me/report").status_code, 200)
        # The session cookie has the same flags as after a password login.
        session = [c for c in r.headers.get_list("set-cookie") if c.startswith("prepgap_session=")][0]
        self.assertLessEqual({"httponly", "samesite=lax", "path=/", f"max-age={14 * test_auth.DAY}"},
                             {p.strip().lower() for p in session.split(";")[1:]})
        # What the app sent the provider: one exchange (with the secret and the verifier), one question.
        (token_url, form, _), (info_url, no_form, bearer) = self.fake.calls
        self.assertEqual((token_url, info_url, no_form), (FAKE["google"].token, FAKE["google"].userinfo, None))
        self.assertEqual(form["redirect_uri"], BASE + "/api/auth/google/callback")
        self.assertEqual(form["client_secret"], ENV["GOOGLE_CLIENT_SECRET"])
        self.assertIn("code_verifier", form)
        self.assertIn(bearer, self.fake.tokens)

    def test_nothing_from_the_provider_is_stored_except_the_id(self):
        self.sign_in("google", ASHA_G)
        self.sign_in("github", ASHA_GH, self.client())
        dump = repr([self.store._read(f"SELECT * FROM {t}", ()) for t in self.store.tables()])
        self.assertIn("g-1001", dump)
        for absent in ("asha@example.com", "example.com", "access-token", "ONE-TIME", "NOT-REAL"):
            self.assertNotIn(absent, dump)
        columns = set(self.store.columns("identities"))
        self.assertEqual(columns, {"provider", "subject", "user_id", "created"})          # no email, no token
        with self.assertRaises(Exception):                                                # UNIQUE(provider, subject)
            self.store._write("INSERT INTO identities VALUES ('google', 'g-1001', 999, 'now')", ())

    def test_second_sign_in_reuses_the_user_and_rotates_the_session(self):
        self.sign_in("github", ASHA_GH)
        first = self.c.cookies.get("prepgap_session")
        self.c.post("/api/me/skills", json={"text": "Array x4"})
        # Later, on another device, and after renaming themselves at GitHub: same numeric id, same account.
        other = self.client()
        self.assertEqual(self.sign_in("github", {**ASHA_GH, "login": "renamed", "email": "new@example.com"}, other).headers["location"], "/")
        self.assertEqual((self.count("users"), self.count("identities")), (1, 1))
        self.assertEqual(other.get("/api/auth/me").json()["user"]["username"], "asha-rao")
        self.assertTrue(other.get("/api/me/report").json()["has_skills"])
        # Signing in again in the first browser replaces its session token (no fixation).
        self.sign_in("github", ASHA_GH)
        self.assertNotEqual(self.c.cookies.get("prepgap_session"), first)
        self.assertEqual(self.count("sessions"), 2)
        stale = self.client()
        stale.cookies.set("prepgap_session", first)
        self.assertEqual(stale.get("/api/auth/me").json()["user"], None)

    def test_same_email_at_two_providers_is_two_separate_users(self):
        a, b = self.client(), self.client()
        self.sign_in("google", ASHA_G, a)
        self.sign_in("github", ASHA_GH, b)                # same email, same name
        self.assertEqual((self.count("users"), self.count("identities")), (2, 2))
        names = (a.get("/api/auth/me").json()["user"]["username"], b.get("/api/auth/me").json()["user"]["username"])
        self.assertEqual(names, ("asha-rao", "asha-rao-2"))
        a.post("/api/me/skills", json={"text": "Array x4"})
        self.assertFalse(b.get("/api/me/report").json()["has_skills"])     # nothing is shared between them

    def test_same_subject_string_at_two_providers_is_two_users(self):
        self.sign_in("google", {"sub": "42", "name": "one"}, self.client())
        self.sign_in("github", {"id": 42, "login": "two"}, self.client())
        self.assertEqual(self.count("users"), 2)

    def test_a_provider_name_never_reaches_an_existing_password_account(self):
        owner = self.signup("asha-rao")
        owner.post("/api/me/skills", json={"text": "Array x4"})
        self.sign_in("google", ASHA_G)                    # a stranger whose display name gives the same username
        me = self.c.get("/api/auth/me").json()["user"]
        self.assertEqual(me, {"username": "asha-rao-2", "has_password": False, "avatar": None})
        self.assertFalse(self.c.get("/api/me/report").json()["has_skills"])
        self.assertEqual(self.login(self.client(), "asha-rao").status_code, 200)   # the owner's password still works

    def test_username_collisions_get_a_numeric_suffix(self):
        for i in range(4):
            self.sign_in("google", {"sub": f"g-{i}", "name": "Asha Rao"}, self.client())
        names = [r[0] for r in self.store._read("SELECT username FROM users ORDER BY id", ())]
        self.assertEqual(names, ["asha-rao", "asha-rao-2", "asha-rao-3", "asha-rao-4"])

    def test_generated_usernames_always_pass_the_username_rules(self):
        for hint, want in (("Asha Rao", "asha-rao"), ("José  Núñez", "jose-nunez"), ("octo_cat-9", "octo_cat-9"),
                           ("  --Weird!!Name--  ", "weird-name"), ("x" * 50, "x" * 32), ("ab", "github-user"),
                           ("", "github-user"), ("李雷", "github-user"), ("<script>alert(1)</script>", "script-alert-1-script"),
                           ("a" * 31 + "!b", "a" * 31)):
            self.assertEqual(oauth.username_base(hint, "github"), want, hint)
            self.assertTrue(auth.valid_username(oauth.username_base(hint, "github")), hint)
        gen = oauth.username_candidates("x" * 50, "google")
        firsts = [next(gen) for _ in range(1005)]
        self.assertEqual(firsts[:3], ["x" * 32, "x" * 30 + "-2", "x" * 30 + "-3"])        # the suffix fits inside 32
        self.assertTrue(all(auth.valid_username(n) for n in firsts))
        self.sign_in("github", {"id": 7, "login": None})
        self.assertEqual(self.c.get("/api/auth/me").json()["user"]["username"], "github-user")

    def test_password_login_fails_cleanly_for_a_provider_account(self):
        self.sign_in("google", ASHA_G)
        for guess in ("", "None", "null", test_auth.PW):
            r = self.login(self.client(), "asha-rao", guess)
            self.assertEqual((r.status_code, r.json()), (401, {"detail": "Wrong username or password."}), guess)
        self.assertFalse(auth.verify_password("", None))
        # And nobody can "claim" the name by signing up with a password.
        r = self.client().post("/api/auth/signup", json={"username": "asha-rao", "password": test_auth.PW})
        self.assertEqual(r.status_code, 409)

    def test_profile_picture_follows_the_provider(self):
        google = "https://lh3.googleusercontent.com/a/ACg8ocK-made-up=s96-c"
        github = "https://avatars.githubusercontent.com/u/2002?v=4"
        self.sign_in("google", {**ASHA_G, "picture": google})
        self.assertEqual(self.c.get("/api/auth/me").json()["user"]["avatar"], google)
        other = self.client()
        self.sign_in("github", {**ASHA_GH, "avatar_url": github}, other)
        self.assertEqual(other.get("/api/auth/me").json()["user"]["avatar"], github)
        # Each account has its own; the next sign-in replaces it, and a reply
        # with no picture (or one that fails the check) removes it.
        self.assertEqual(self.c.get("/api/auth/me").json()["user"]["avatar"], google)
        self.sign_in("google", {**ASHA_G, "picture": google + "x"})
        self.assertEqual(self.c.get("/api/auth/me").json()["user"]["avatar"], google + "x")
        self.sign_in("google", {**ASHA_G, "picture": "https://evil.example/a.png"})
        self.assertEqual(self.c.get("/api/auth/me").json()["user"]["avatar"], None)
        self.assertEqual(self.count("avatars"), 1)          # only the GitHub account's row is left
        # The page may load pictures from exactly the hosts the check accepts.
        csp = self.c.get("/").headers["content-security-policy"]
        img = [part for part in csp.split("; ") if part.startswith("img-src ")][0].split()[1:]
        self.assertEqual(img, ["'self'"] + [f"https://{h}" for h in oauth.AVATAR_HOSTS])
        for part in csp.split("; "):
            if not part.startswith("img-src "):
                self.assertNotIn("https:", part)

    def test_picture_address_is_checked(self):
        good = ("https://avatars.githubusercontent.com/u/1?v=4", "https://lh3.googleusercontent.com/a/abc=s96-c",
                "https://lh6.googleusercontent.com/-x/photo.jpg")
        for url in good:
            self.assertEqual(oauth.picture_url(url), url)
        bad = (None, 7, True, "", ["https://lh3.googleusercontent.com/a"],
               "http://lh3.googleusercontent.com/a",                    # not https
               "//lh3.googleusercontent.com/a", "javascript:alert(1)", "data:image/png;base64,AAAA",
               "https://evil.example/a.png",
               "https://lh3.googleusercontent.com.evil.example/a",      # the allowed name as a prefix
               "https://evil.example/lh3.googleusercontent.com/a",      # ... and in the path
               "https://lh3.googleusercontent.com@evil.example/a",      # ... and as a user name
               "https://user@lh3.googleusercontent.com/a",
               "https://lh3.googleusercontent.com:8443/a", "https://lh3.googleusercontent.com:x/a",
               "https://lh9.googleusercontent.com/a", "https://LH3.googleusercontent.com/a\n",
               "https://lh3.googleusercontent.com/a b", 'https://lh3.googleusercontent.com/a"onerror="x',
               "https://lh3.googleusercontent.com/a'b", "https://lh3.googleusercontent.com/<script>",
               "https://lh3.googleusercontent.com/\\evil", "https://lh3.googleusercontent.com/é",
               "https://lh3.googleusercontent.com/" + "a" * oauth.AVATAR_MAX)
        for url in bad:
            self.assertIsNone(oauth.picture_url(url), url)

    def test_delete_without_a_password_asks_for_the_username(self):
        self.sign_in("google", ASHA_G)
        self.c.post("/api/me/skills", json={"text": "Array x4"})
        uid = self.uid("asha-rao")
        for body in ({}, {"username": "someone-else"}, {"password": test_auth.PW}, {"password": "asha-rao"}, {"username": ""}):
            r = self.c.post("/api/auth/delete", json=body)
            self.assertEqual((r.status_code, r.json()["detail"]), (403, "That is not this account's username."), body)
        self.assertEqual(self.c.get("/api/auth/me").status_code, 200)
        r = self.c.post("/api/auth/delete", json={"username": " Asha-Rao "})      # normalised like every username
        self.assertEqual((r.status_code, r.json()), (200, {"deleted": True}))
        self.assertEqual((self.count("users"), self.count("identities"), self.count("sessions")), (0, 0, 0))
        self.assertEqual(self.count("skills", 'WHERE "user" = ?', (uid,)), 0)
        self.assertEqual(self.c.get("/api/auth/me").json()["user"], None)
        # Signing in again afterwards is a brand-new, empty account.
        self.sign_in("google", ASHA_G)
        self.assertNotEqual(self.uid("asha-rao"), uid)
        self.assertFalse(self.c.get("/api/me/report").json()["has_skills"])

    def test_a_password_account_cannot_be_deleted_with_just_its_username(self):
        c = self.signup("asha")
        self.assertEqual(c.post("/api/auth/delete", json={"username": "asha"}).status_code, 422)
        self.assertEqual(self.count("users"), 1)


class FailureTest(OAuthBase):
    def callback(self, provider="google", person=ASHA_G, **extra):
        code, params = self.fake.approve(self.start(provider).headers["location"], person)
        q = {"code": code, "state": params["state"], **extra}
        return self.c.get(f"/api/auth/{provider}/callback", params={k: v for k, v in q.items() if v is not None},
                          follow_redirects=False)

    def assert_error(self, r, code):
        self.assertEqual((r.status_code, r.headers["location"]), (303, f"/?auth_error={code}"))
        self.assertTrue(self.nothing_created())
        self.assertFalse([c for c in r.headers.get_list("set-cookie") if "prepgap_session" in c])
        self.assertEqual(self.c.get("/api/auth/me").json()["user"], None)

    def test_provider_error_redirects_with_a_code_and_creates_nothing(self):
        self.assert_error(self.callback(code=None, error="access_denied"), "denied")
        self.assert_error(self.callback(code=None, error="server_error", error_description="<b>boom</b>"), "failed")
        self.assert_error(self.callback(code=None), "failed")              # neither a code nor an error
        self.assertEqual(self.fake.calls, [])                              # no exchange was attempted

    def test_token_exchange_failure(self):
        self.fake.fail = "token"
        with self.assertLogs("prepgap.oauth", "WARNING") as logs:
            self.assert_error(self.callback(), "failed")
        self.assertEqual(logs.output, ["WARNING:prepgap.oauth:Sign-in with google failed: token exchange failed (HTTP 400)"])
        self.fake.fail = None
        with self.assertLogs("prepgap.oauth", "WARNING"):
            self.assert_error(self.callback(code="a-code-the-provider-never-issued"), "failed")

    def test_wrong_pkce_verifier_fails_the_exchange(self):
        code, params = self.fake.approve(self.start("google").headers["location"], ASHA_G)
        self.c.cookies.set("prepgap_oauth_pkce_google", "not-the-verifier", domain="testserver.local", path="/")
        with self.assertLogs("prepgap.oauth", "WARNING"):
            r = self.c.get("/api/auth/google/callback", params={"code": code, "state": params["state"]}, follow_redirects=False)
        self.assert_error(r, "failed")

    def test_userinfo_failure_and_bad_profiles(self):
        self.fake.fail = "userinfo"
        with self.assertLogs("prepgap.oauth", "WARNING"):
            self.assert_error(self.callback("github", ASHA_GH), "failed")
        self.fake.fail = None
        for person in ({"login": "no-id"}, {"id": None}, {"id": ""}, {"id": True}, {"id": {"x": 1}}, {"id": "x" * 300}):
            with self.assertLogs("prepgap.oauth", "WARNING"):
                self.assert_error(self.callback("github", person), "failed")

    def test_the_redirect_target_never_comes_from_the_request(self):
        for extra in ({"next": "https://evil.example"}, {"redirect": "//evil.example"}, {"return_to": "https://evil.example"},
                      {"redirect_uri": "https://evil.example"}):
            c = self.client()
            code, params = self.fake.approve(self.start("google", c).headers["location"], {"sub": str(extra), "name": "x y z"})
            r = c.get("/api/auth/google/callback", params={"code": code, "state": params["state"], **extra},
                      headers={"Referer": "https://evil.example/"}, follow_redirects=False)
            self.assertEqual((r.status_code, r.headers["location"]), (303, "/"))
            # A second callback with no state: signed in by now, so the app; signed out, the fixed error.
            r = c.get("/api/auth/google/callback", params={"error": "x", **extra}, follow_redirects=False)
            self.assertEqual(r.headers["location"], "/")
            c.post("/api/auth/logout", json={})
            r = c.get("/api/auth/google/callback", params={"error": "x", **extra}, follow_redirects=False)
            self.assertEqual(r.headers["location"], "/?auth_error=state")
        # The start route takes nothing from the query either.
        loc = self.c.post("/api/auth/google/start?redirect_uri=https://evil.example&state=mine&next=//evil.example",
                          json={"redirect_uri": "https://evil.example", "state": "mine"}).json()["url"]
        self.assertNotIn("evil", loc)
        self.assertNotIn("state=mine", loc)

    def test_callbacks_are_limited_per_address(self):
        with mock.patch.object(oauth, "MAX_CALLBACKS_PER_IP", 3):
            # Three callbacks that pass the state check (the provider reported an
            # error, so no call is made). Callbacks WITHOUT a valid state are
            # not counted any more: see test_hardening.OAuthCallbackBudgetTest.
            for _ in range(3):
                self.callback(code=None, error="server_error")
            self.assert_error(self.callback(), "limit")
            self.assertEqual(self.fake.calls, [])
            self.clock += auth.THROTTLE_WINDOW
            self.assertEqual(self.callback().headers["location"], "/")

    def test_new_accounts_count_toward_the_signup_limit(self):
        with mock.patch.object(auth, "MAX_SIGNUPS_PER_IP", 2):
            for i in range(2):
                self.assertEqual(self.sign_in("google", {"sub": f"g-{i}", "name": "user"}, self.client()).headers["location"], "/")
            r = self.sign_in("google", {"sub": "g-9", "name": "user"}, self.client())
            self.assertEqual(r.headers["location"], "/?auth_error=limit")
            self.assertEqual((self.count("users"), self.count("identities")), (2, 2))
            # People who already have an account are not locked out by it.
            self.assertEqual(self.sign_in("google", {"sub": "g-0", "name": "user"}, self.client()).headers["location"], "/")


class SecretsTest(OAuthBase):
    SECRET_MARKS = ("NOT-REAL", "access-token", "SECRET", "ONE-TIME", "code-")

    def test_no_token_code_or_secret_reaches_the_logs(self):
        stream = io.StringIO()
        handler = logging.StreamHandler(stream)
        handler.setFormatter(logging.Formatter("%(name)s %(levelname)s %(message)s %(args)s"))
        # The test client (httpx) logs the URLs it requests, in THIS process. That
        # is the "browser" side of the test, not the app, so it is left out.
        handler.addFilter(lambda rec: not rec.name.startswith("httpx"))
        root = logging.getLogger()
        old = root.level
        root.addHandler(handler)
        root.setLevel(logging.DEBUG)                      # everything, from every logger
        self.addCleanup(lambda: (root.removeHandler(handler), root.setLevel(old)))

        states = []
        def run(provider, person, **extra):
            c = self.client()
            code, params = self.fake.approve(self.start(provider, c).headers["location"], person)
            states.append(params["state"])
            for name in (f"prepgap_oauth_state_{provider}", f"prepgap_oauth_pkce_{provider}"):
                if c.cookies.get(name):
                    states.append(c.cookies.get(name))
            c.get(f"/api/auth/{provider}/callback", params={"code": code, "state": params["state"], **extra},
                  follow_redirects=False)
        run("google", ASHA_G)                             # success
        run("github", ASHA_GH)
        self.fake.fail = "token"
        run("google", ASHA_G)                             # every failure path
        self.fake.fail = "userinfo"
        run("github", ASHA_GH)
        self.fake.fail = None
        run("github", {"login": "no-id"})
        run("google", ASHA_G, error="access_denied")
        oauth.load({"GOOGLE_CLIENT_ID": "google-client-id", "GOOGLE_CLIENT_SECRET": ENV["GOOGLE_CLIENT_SECRET"]})

        logged = stream.getvalue()
        self.assertIn("token exchange failed", logged)    # the failures WERE logged, so the search below means something
        self.assertIn("profile request failed", logged)
        self.assertIn("PREPGAP_BASE_URL", logged)
        for mark in self.SECRET_MARKS + tuple(states) + ("asha@example.com",):
            self.assertNotIn(mark, logged)

    def test_provider_object_does_not_print_its_secret(self):
        p = oauth.load(ENV, FAKE)["google"]
        for text in (repr(p), str(p), f"{p}", repr({"p": p})):
            self.assertNotIn("NOT-REAL", text)

    def test_access_log_filter_blanks_the_callback_query(self):
        f = oauth.RedactQuery()
        def line(path):
            rec = logging.LogRecord("uvicorn.access", logging.INFO, "", 0, '%s - "%s %s HTTP/%s" %d',
                                    ("127.0.0.1:1", "GET", path, "1.1", 303), None)
            self.assertTrue(f.filter(rec))                # the line is kept, only edited
            return rec.getMessage()
        out = line("/api/auth/google/callback?code=ONE-TIME&state=abc")
        self.assertEqual(out, '127.0.0.1:1 - "GET /api/auth/google/callback?[redacted] HTTP/1.1" 303')
        self.assertIn("/api/me/report?x=1", line("/api/me/report?x=1"))     # other routes are untouched
        self.assertIn('"GET /api/auth/me HTTP', line("/api/auth/me"))


class TwoAddressesTest(OAuthBase):
    """PREPGAP_ALT_BASE_URL: the same app under a second address."""
    ALT = "https://alt.example"
    ENV = {**ENV, "PREPGAP_ALT_BASE_URL": ALT,
           "ALT_GITHUB_CLIENT_ID": "alt-github-id", "ALT_GITHUB_CLIENT_SECRET": "alt-github-secret-NOT-REAL"}

    def params(self, provider, host):
        r = self.c.post(f"/api/auth/{provider}/start", json={}, headers={"Host": host})
        self.assertEqual(r.status_code, 200, r.text)
        return {k: v[0] for k, v in parse_qs(urlsplit(r.json()["url"]).query).items()}

    def test_each_address_gets_its_own_callback(self):
        q = self.params("google", "alt.example")
        self.assertEqual((q["client_id"], q["redirect_uri"]),
                         ("google-client-id", self.ALT + "/api/auth/google/callback"))   # Google: same client
        q = self.params("github", "alt.example")
        self.assertEqual((q["client_id"], q["redirect_uri"]),
                         ("alt-github-id", self.ALT + "/api/auth/github/callback"))      # an ALT_ client overrides the main one
        q = self.params("github", "prepgap.example")
        self.assertEqual((q["client_id"], q["redirect_uri"]),
                         ("github-client-id", BASE + "/api/auth/github/callback"))

    def test_an_unknown_host_still_gets_the_main_callback(self):
        q = self.params("google", "evil.example")
        self.assertEqual(q["redirect_uri"], BASE + "/api/auth/google/callback")

    def test_load_alt(self):
        host, found = oauth.load_alt(self.ENV, FAKE)
        self.assertEqual((host, set(found)), ("alt.example", {"google", "github"}))
        self.assertNotIn("NOT-REAL", repr(found))
        # Without ALT_ values the main client is reused on the second address.
        env = {k: v for k, v in self.ENV.items() if not k.startswith("ALT_")}
        again = oauth.load_alt(env, FAKE)[1]
        self.assertEqual((again["github"].client_id, again["github"].redirect_uri),
                         ("github-client-id", self.ALT + "/api/auth/github/callback"))
        for bad in ("", "http://alt.example", "https://alt.example/app", BASE):
            self.assertEqual(oauth.load_alt({**self.ENV, "PREPGAP_ALT_BASE_URL": bad}, FAKE), ("", {}), bad)


class RealRequestTest(unittest.TestCase):
    """oauth._request itself, without the fake. Still no network: every case
    here fails before a connection would be opened."""

    def test_refuses_anything_but_https(self):
        for url in ("http://provider.example/token", "ftp://provider.example/x", "file:///etc/passwd", "provider.example"):
            with mock.patch.object(oauth._opener, "open") as opened:
                with self.assertRaisesRegex(oauth.OAuthError, "not https"):
                    oauth._request(url, form={"client_secret": "s"})
                opened.assert_not_called()

    def test_errors_carry_no_response_text_and_no_request_data(self):
        import urllib.error
        boom = urllib.error.HTTPError("https://p.example/token", 400, "Bad code-ONE-TIME", {}, io.BytesIO(b"secret echo"))
        for raised, expect in ((boom, "HTTP 400"), (TimeoutError("timed out"), "TimeoutError"),
                               (urllib.error.URLError("refused"), "URLError")):
            with mock.patch.object(oauth._opener, "open", side_effect=raised) as opened:
                with self.assertRaises(oauth.OAuthError) as caught:
                    oauth._request("https://p.example/token", form={"code": "c"}, bearer="tok")
            self.assertEqual(str(caught.exception), expect)
            self.assertEqual(opened.call_args.kwargs["timeout"], oauth.HTTP_TIMEOUT)   # never without a timeout

    def test_reply_must_be_a_small_json_object(self):
        class Reply(io.BytesIO):
            def __enter__(self): return self
            def __exit__(self, *a): return False
        for body, expect in ((b"not json", "not JSON"), (b"[1, 2]", "not a JSON object"),
                             (b"x" * (oauth.MAX_BODY + 10), "too large")):
            with mock.patch.object(oauth._opener, "open", return_value=Reply(body)):
                with self.assertRaisesRegex(oauth.OAuthError, expect):
                    oauth._request("https://p.example/userinfo", bearer="tok")
        with mock.patch.object(oauth._opener, "open", return_value=Reply(b'{"id": 5}')) as opened:
            self.assertEqual(oauth._request("https://p.example/userinfo", bearer="tok"), {"id": 5})
        req = opened.call_args.args[0]
        self.assertEqual(req.get_header("Authorization"), "Bearer tok")     # in a header, never in the URL
        self.assertNotIn("tok", req.full_url)
        self.assertEqual(req.get_method(), "GET")

    def test_redirects_are_not_followed(self):
        # A redirect would re-send the Authorization header to wherever it points.
        handler = [h for h in oauth._opener.handlers if isinstance(h, oauth.urllib.request.HTTPRedirectHandler)]
        self.assertEqual(len(handler), 1)
        self.assertIsNone(handler[0].redirect_request(None, None, 302, "Found", {}, "https://elsewhere.example/"))

    def test_real_endpoints_are_the_documented_ones(self):
        e = oauth.ENDPOINTS
        self.assertEqual((e["google"].scope, e["google"].pkce), ("openid email profile", True))
        self.assertEqual((e["github"].scope, e["github"].userinfo), ("read:user", "https://api.github.com/user"))
        for p in e.values():
            for url in (p.authorize, p.token, p.userinfo):
                self.assertTrue(url.startswith("https://"))


if __name__ == "__main__":
    unittest.main()
