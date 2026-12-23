"""The page's request layer (prepgap/static/net.js) and what the page does
while the server is slow, asleep or unreachable.

The free host stops the server after a while without visitors, so the first
request afterwards is slow or is answered by a proxy. net.js is the one place
that decides how long to wait, what may be repeated and what the person is
told. It takes the browser's fetch, timers, clock and online state as
arguments, so NetRulesTest runs it under node (tests/net_harness.js) with
fakes: no network and no real waiting.

The page itself is not executed in tests. PageWaitingTest guards the markup
and the call sites, in the style of tests/test_web.py.
"""
import json
import os
import pathlib
import re
import shutil
import subprocess
import unittest

ROOT = pathlib.Path(__file__).parent.parent
STATIC = ROOT / "prepgap" / "static"
HARNESS = pathlib.Path(__file__).parent / "net_harness.js"
NODE = shutil.which("node")


class NetRulesTest(unittest.TestCase):
    def test_node_is_present_where_it_must_be(self):
        # A machine without node skips the next test. On CI that would hide a
        # broken request layer behind a green run, so there it is a failure.
        if os.environ.get("CI"):
            self.assertIsNotNone(NODE, "node is not installed, so net.js was not tested")

    @unittest.skipUnless(NODE, "node is not installed")
    def test_retry_timeout_offline_and_wording_rules(self):
        done = subprocess.run([NODE, str(HARNESS)], capture_output=True, text=True, timeout=120)
        self.assertEqual(done.returncode, 0, done.stderr)
        results = json.loads(done.stdout)
        self.assertGreaterEqual(len(results), 21)
        for case in results:
            with self.subTest(case["name"]):
                self.assertTrue(case["ok"], case.get("error"))
        # The promises this file's docstring and the README make are each a named case.
        names = " | ".join(case["name"] for case in results)
        for promised in ("a POST is sent exactly once", "retries stop at the budget", "Retry-After is honoured",
                         "aborted at the time limit", "offline: a POST fails at once", "never called slow",
                         "status text and HTML never become the message", "warm asks /healthz once"):
            self.assertIn(promised, names)


class PageWaitingTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.js = (STATIC / "app.js").read_text(encoding="utf-8")
        cls.net = (STATIC / "net.js").read_text(encoding="utf-8")
        cls.page = (STATIC / "index.html").read_text(encoding="utf-8")
        cls.css = (STATIC / "app.css").read_text(encoding="utf-8")

    def test_every_request_goes_through_net_js(self):
        self.assertEqual(self.js.count("fetch("), 0)
        self.assertNotIn("XMLHttpRequest", self.js + self.net)
        self.assertNotIn("sendBeacon", self.js + self.net)
        self.assertIn("window.prepgapNet.create()", self.js)
        self.assertLess(self.page.index('src="/static/net.js"'), self.page.index('src="/static/app.js"'))
        # The only addresses net.js itself names: it asks for what it is given, plus the public health check.
        self.assertEqual(re.findall(r'doFetch\(("[^"]*"|\w+)', self.net), ["path", '"/healthz"'])

    def test_no_proxy_or_developer_wording_reaches_the_person(self):
        for text in (self.js, self.net):
            self.assertNotIn("statusText", text)
            self.assertNotIn("Check that it is running", text)
        self.assertNotIn("almost there", (self.js + self.page).lower())      # no promise about a wait nobody can measure
        self.assertNotIn("The server answered with an error (HTTP ${e.status})", self.js)   # the report error is net.js's sentence

    def test_the_waking_sentence_is_written_once_and_is_honest(self):
        self.assertEqual(self.js.count("It sleeps when nobody has used it for a while"), 1)
        self.assertIn("can take up to a minute", self.js)
        for slot in ("#bootMsg", "#reportMsg", "#loadText"):
            self.assertIn(slot[1:], self.js)
        # It is a status, read out politely, never an alert; and each slot it is written to exists in the page.
        for slot in ('<p id="bootMsg" class="msg" role="status">', '<p id="reportMsg" class="vh" role="status">',
                     '<p id="signupWait" class="msg" role="status">', '<p id="loginWait" class="msg" role="status">',
                     '<p id="providerMsg" class="msg" role="status">', '<p id="offline" class="offline" role="status">'):
            self.assertIn(slot, self.page)
        self.assertNotRegex(self.js, r'set(Err|Msg)\("\w+Err", WAKING')

    def test_only_a_request_that_is_safe_to_repeat_is_repeated(self):
        # net.js repeats GETs. The one POST marked repeatable is the start of a provider sign-in.
        self.assertEqual(self.js.count("retry: true"), 1)
        self.assertRegex(self.js, r'api\("/api/auth/" \+ btn\.dataset\.provider \+ "/start", \{\}, \{retry: true')
        self.assertIn("const retry = opts.retry === undefined ? !post : !!opts.retry;", self.net)

    def test_a_late_session_reply_cannot_undo_a_sign_in(self):
        boot = self.js[self.js.index("async function boot(again) {"):self.js.index('$("bootRetry").addEventListener')]
        self.assertIn("const asked = epoch", boot)
        self.assertGreaterEqual(boot.count("if (asked !== epoch) return;"), 2)      # after a failure and after an answer
        # A browser that is looking at the landing page keeps it when the check fails.
        self.assertIn("if (!loader) return sayAuthError();", boot)
        self.assertNotIn('showView("boot")', boot)
        # The reason for a failed provider sign-in is read from the address bar once, not on every retry.
        self.assertIn("if (authError === null) authError = takeAuthError();", boot)
        self.assertEqual(self.js.count("takeAuthError()"), 2)                        # the definition and that one call

    def test_start_up_asks_its_three_questions_together(self):
        init = self.js[self.js.index("(function init() {"):]
        self.assertIn("loadRoles(); loadProviders(); boot();", init)
        self.assertNotIn("await", init)
        self.assertIn("net.warm(true);", init)                                       # wakes the database for a first visit
        self.assertIn('document.addEventListener("visibilitychange", () => { if (document.visibilityState === "visible") net.warm(); });', self.js)

    def test_typed_values_survive_a_failed_submit(self):
        # The sign-in fields are cleared in exactly two places: after signing in and after signing out.
        self.assertEqual(self.js.count("clearAuthForms();"), 2)
        for owner in ("function showSignedOut(", "function showApp("):
            body = self.js[self.js.index(owner):]
            self.assertIn("clearAuthForms();", body[:body.index("\n}\n")])
        # A submit that is already running, or is switched off while another sign-in runs, does nothing.
        self.assertIn('if (isBusy(btn) || btn.getAttribute("aria-disabled") === "true") return;', self.js)
        # An unknown outcome is called that, and a lost sign-up is checked before it is called a failure.
        self.assertIn("We could not confirm whether the account was created.", self.js)
        self.assertIn("That username already exists. If you just created it, sign in instead.", self.js)
        self.assertEqual(self.js.count("await confirmSession(e, username)"), 2)      # sign in and sign up

    def test_provider_buttons_hold_their_place(self):
        block = self.page[self.page.index('<div id="providers"'):self.page.index('<p class="cta-fine">')]
        self.assertIn('<div id="providers" class="providers">', block)               # in the page from the start
        self.assertEqual(block.count('aria-disabled="true" aria-describedby="providerMsg"'), 2)   # and off until checked
        self.assertNotIn("<li id=\"p-google\" hidden", block)
        self.assertIn('id="providerRetry"', block)
        self.assertIn("Signing in with a password does not need it.", self.js)

    def test_offline_is_a_state_with_its_own_line(self):
        self.assertIn('addEventListener("offline", paintOffline);', self.js)
        self.assertIn('addEventListener("online", ', self.js)
        self.assertIn("navigator.onLine === false", self.js)
        self.assertLess(self.page.index('id="offline"'), self.page.index('id="toast"'))   # the toast is lifted above it by a sibling rule

    def test_new_styles_use_tokens_and_move_only_where_motion_is_allowed(self):
        start, end = self.css.index(".boot-in .msg"), self.css.index("/* messages. An error is a sentence")
        rules = self.css[start:end]
        for needed in (".boot-bar", '.btn[aria-busy="true"]::after', ".offline", ".prov-note"):
            self.assertIn(needed, rules)
        self.assertNotRegex(rules, r"#[0-9a-fA-F]{3,8}\b|rgba?\(")                    # colours come from tokens.css only
        for line in rules.splitlines():
            if "animation:" in line:
                self.assertTrue(line.startswith("html.motion "), line)              # reduced motion: nothing here moves


if __name__ == "__main__":
    unittest.main()
