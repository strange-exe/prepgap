"""The landing page (signed out): statements around the example gap map, with the real sign-in wired into it.

The sign-in is not a copy: the hero and the last fold carry their own Google and GitHub buttons, and every
"Sign in" or "Username and password" opens the one existing card (section#auth) in a modal dialog. These tests
keep the promises that come with that move: every provider button is off until the server has answered, says what
happens next to the button that was pressed, and goes away with its provider; the dialog never outlives the landing
page (a modal left open would make the app unclickable); and the page's own script does nothing but motion and the
example ladder (tests/landing_harness.js runs it under node).
"""
import json
import os
import pathlib
import re
import shutil
import subprocess
import unittest

STATIC = pathlib.Path(__file__).parent.parent / "prepgap" / "static"
NODE = shutil.which("node")


def read(name):
    return (STATIC / name).read_text(encoding="utf-8")


def block(text, start, end):
    """The part of `text` from `start` up to the next `end`."""
    i = text.index(start)
    return text[i:text.index(end, i + len(start))]


class SignInWiringTest(unittest.TestCase):
    def setUp(self):
        self.page, self.js, self.css = read("index.html"), read("app.js"), read("landing.css")
        self.land = block(self.page, '<div class="land" id="landing">', "<!-- ============ signed in: the app")

    def test_every_provider_button_is_off_until_checked_and_has_a_label_to_change(self):
        buttons = re.findall(r"<button [^>]*data-provider=\"(\w+)\"[^>]*>(.*?)</button>", self.page)
        self.assertEqual(sorted(p for p, _ in buttons), ["github", "github", "github", "google", "google", "google"])   # hero, last fold, dialog
        for tag in re.findall(r"<button [^>]*data-provider=[^>]*>", self.page):
            self.assertIn('aria-disabled="true"', tag)
        for provider, inner in buttons:
            name = {"google": "Google", "github": "GitHub"}[provider]
            self.assertEqual(inner, f"<span>Continue with {name}</span>")    # resetProvider and "Opening…" write into the span

    def test_the_row_copies_report_next_to_themselves(self):
        rows = re.findall(r"<button [^>]*data-provider=\"\w+\"[^>]*data-msg=\"(\w+)\" data-err=\"(\w+)\"", self.land)
        self.assertEqual(rows, [("heroMsg", "heroErr")] * 2 + [("startMsg", "startErr")] * 2)
        for msg, err in set(rows):
            self.assertIn(f'<p id="{msg}" class="msg" role="status"></p><p id="{err}" class="err" role="alert"></p>', self.land)
        click = block(self.js, "for (const btn of providerButtons) {", "\n}\n")
        self.assertIn('const msgId = btn.dataset.msg || "providerMsg", errId = btn.dataset.err || "providerErr";', click)
        self.assertIn("slow: () => setMsg(msgId,", click)
        self.assertIn("setErr(errId, e.status === 404 ? PROVIDER_OFF : e.message)", click)   # the server's bare "not configured" becomes a sentence
        self.assertNotIn('"providerMsg"', click.replace('btn.dataset.msg || "providerMsg"', ""))
        # Typed sign-in errors and status lines of all three places are cleared together.
        clear = block(self.js, "function clearAuthForms() {", "\n}")
        self.assertIn('"providerErr", "heroErr", "startErr"', clear)
        shown = block(self.js, 'window.addEventListener("pageshow", () => {', "\n});")
        self.assertIn('for (const id of ["providerMsg", "heroMsg", "startMsg"]) setMsg(id, "");', shown)

    def test_an_unconfigured_provider_leaves_the_landing_page_too(self):
        load = block(self.js, "async function loadProviders() {", "\n}")
        self.assertIn("showRowProviders(on);", load)
        self.assertIn("showRowProviders({});", load)                        # the check failed: no button that cannot work
        rows = block(self.js, "function showRowProviders(on) {", "\n}")
        self.assertIn('if (!$("auth").contains(b)) { b.hidden = on[b.dataset.provider] !== true;', rows)
        self.assertIn('$("landing").classList.toggle("no-prov", !any);', rows)
        # With no provider, "Username and password" becomes the main button, so the hero is never empty.
        rule = ".land.no-prov .l-textlink, html:not(.js) .land .l-textlink {"      # also without JavaScript, when no button can work
        self.assertIn("background: var(--ink);", block(self.css, rule, "}"))
        self.assertIn("html:not(.js) .land .signin-row .btn { display: none; }", self.css)
        # The wait is said in the hero and in the dialog, not also in the closing fold: two visible live regions with the
        # same words would be announced twice.
        self.assertIn('provSay("Checking which sign-in options are available\\u2026")', load)
        self.assertIn('function provSay(text) { for (const id of ["providerMsg", "heroMsg"]) setMsg(id, text); }', self.js)
        self.assertNotIn('setMsg("startMsg"', self.js)
        # "Check again" puts the keyboard on a button inside the dialog, not on a hero copy behind the modal.
        self.assertIn('providerButtons.find(b => $("auth").contains(b) && !b.parentElement.hidden)', self.js)

    def test_every_opener_is_a_link_to_the_form_that_works_without_script(self):
        openers = re.findall(r'<a ([^>]*)data-auth="(\w+)">([^<]+)</a>', self.land)
        self.assertEqual([(w, t) for _, w, t in openers],
                         [("login", "Sign in"), ("signup", "Username and password"), ("signup", "Username and password"), ("login", "Sign in")])
        for attrs, _, _ in openers:
            self.assertIn('href="#start"', attrs)
        self.assertIn('<a class="lnav-open" href="#start" data-auth="login">Sign in</a>', self.land)
        self.assertIn('const a = ev.target.closest("a[data-auth]");\n  if (!a || me) return;', self.js)

    def test_the_card_is_a_modal_dialog_that_never_outlives_the_landing_page(self):
        dialog = block(self.land, '<dialog id="authDialog"', "</dialog>")
        self.assertIn('<dialog id="authDialog" class="auth-dlg" aria-labelledby="authTitle">', dialog)
        self.assertNotRegex(dialog, r'<dialog [^>]*class="[^"]*\bdialog\b')   # the delete dialog's rules stay off it
        self.assertIn('<section class="auth" id="auth" aria-label="Account">', dialog)
        self.assertIn('<button class="icon-btn" type="button" id="authClose" aria-label="Close">', dialog)
        self.assertLess(dialog.index('<div id="providers"'), dialog.index('role="tablist"'))
        self.assertIn('<p class="auth-or">Or with a username and password</p>\n    </div>', dialog)   # goes with the providers block
        self.assertEqual(self.page.count('id="auth"'), 1)
        opened = block(self.js, "function openAuth(which, focus = true) {", "\n}")
        self.assertIn("if (!d.open) { authOpener = document.activeElement; d.showModal(); }", opened)
        self.assertNotIn("scrollIntoView", opened)
        show = block(self.js, "function showView(name) {", "\n}")
        close = 'if (name !== "landing" && $("authDialog").open) $("authDialog").close();'
        self.assertIn(close, show)
        self.assertLess(show.index(close), show.index('$("landing").hidden'))   # closed before its block is hidden
        # Focus goes back to the opener, but only on the landing page and only while nobody is signed in. An opener that is
        # not on the landing page (a control of the app after a sign-out or a deletion) gives way to the hero's link, and
        # the notice the dialog showed stays in the hero.
        close = block(self.js, '$("authDialog").addEventListener("close", () => {', "\n});")
        self.assertIn('if (!me && !$("landing").hidden) {', close)
        self.assertIn('authOpener && authOpener.isConnected && $("landing").contains(authOpener) ? authOpener : document.querySelector(".hero a[data-auth]");', close)
        self.assertIn('if (said) setMsg("heroMsg", said);', close)
        # A notice written while the dialog was closed is part of the focused field's description (its live region was not
        # rendered when it changed), and only while it says something.
        self.assertIn("linkNotice();", opened)
        self.assertLess(opened.index("d.showModal()"), opened.index("linkNotice();"))
        self.assertIn('$(id).setAttribute("aria-describedby", said ? "authNotice " + own : own);', self.js)
        # A click on the backdrop does not close it: no handler compares the click target with the dialog.
        self.assertNotRegex(self.js, r"target === \$\(\"authDialog\"\)")
        tabs = block(self.js, "function selectTab(name, focus) {", "\n}")
        self.assertIn('$("authTitle").textContent = name === "login" ? "Sign in" : "Create an account";', tabs)
        # The dialog's fields do not make iOS zoom, and its controls are 44 px on a phone.
        phone = self.css[self.css.index("@media (max-width: 734px) {"):]
        self.assertIn(".auth-dlg .input { font-size: 16px; }", phone)
        self.assertIn(".auth-dlg .seg button, .auth-dlg .pw-toggle { min-height: 44px; }", phone)


class PageScriptTest(unittest.TestCase):
    def setUp(self):
        self.js = read("landing.js")

    def test_the_landing_script_only_moves_the_slab_and_runs_the_example_ladder(self):
        self.assertNotRegex(self.js, r"\bfetch\(|XMLHttpRequest|leetcode|innerHTML|insertAdjacentHTML|localStorage")
        self.assertNotIn("data-theme", self.js)                              # the theme is app.js's alone: no second toggle handler
        self.assertNotIn("showModal", self.js)                               # the dialog is app.js's alone
        self.assertIn("window.prepgapLanding = {start: start};", self.js)
        self.assertLess(len(self.js.encode()), 4096)

    def test_motion_is_one_transform_and_one_opacity_and_only_where_allowed(self):
        css = read("landing.css")
        self.assertIn("@supports (animation-timeline: scroll()) {", css)
        for line in css.splitlines():
            if re.search(r"(?<![(-])\banimation(-timeline)?:", line):
                self.assertTrue(line.strip().startswith("html.motion "), line)
            self.assertNotIn("transition", line)
            self.assertNotIn("filter: blur", line)                          # the floor shadow is a gradient, not a blur
        # Cube heights are fixed: nothing in a face reads a scroll value.
        for face in (".l-ft {", ".l-ff {", ".l-fe {"):
            self.assertNotRegex(block(css, face, "}"), r"var\(--p\)")
        self.assertIn("classList.contains(\"motion\")", self.js)

    def test_node_is_present_where_it_must_be(self):
        if os.environ.get("CI"):
            self.assertIsNotNone(NODE, "node is not installed, so the landing script was not run")

    @unittest.skipUnless(NODE, "node is not installed")
    def test_the_script_behaves_under_node(self):
        done = subprocess.run([NODE, str(pathlib.Path(__file__).parent / "landing_harness.js")], capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        results = json.loads(done.stdout)
        self.assertGreaterEqual(len(results), 8)
        for case in results:
            with self.subTest(case["name"]):
                self.assertTrue(case["ok"], case.get("error"))


class LandingShapeTest(unittest.TestCase):
    def setUp(self):
        self.page = read("index.html")
        self.land = block(self.page, '<div class="land" id="landing">', "<!-- ============ signed in: the app")

    def test_the_old_landing_parts_are_gone(self):
        for gone in ('class="stage"', "data-layer", "pobj", "lcard", 'id="highlights"', "data-hl", "ctl-dots", 'class="sec nums"',
                     'id="hints"', "demo-tab", "bento", "tile", "data-words", "cta-stage", "9:41", "eyebrow", "data-rv", "lnav-links", "lnav-cta"):
            with self.subTest(gone=gone):
                self.assertNotIn(gone, self.land)
        self.assertLess(len(self.land.encode()), 24000)

    def test_one_statement_per_fold_in_the_order_chosen(self):
        heads = re.findall(r'<h[12] id="([a-z-]+)" class="[^"]*">([^<]+)</h[12]>', self.land)
        self.assertEqual(heads[:6], [("hero-h", "Find the gap."), ("focus-h", "What should I fix first?"), ("prac-h", "Hints that stop short."),
                                     ("moved-h", "Import again on a later day, and the problems you added since your first import turn magenta."),
                                     ("priv-h", "Never your LeetCode password."), ("start-h", "Sign in, then type your LeetCode username.")])
        self.assertEqual(self.land.count("<h1"), 1)

    def test_the_object_is_described_and_hidden_from_a_screen_reader(self):
        fig = block(self.land, '<figure class="l-obj"', "</figure>")
        self.assertIn('<div class="l-scene" aria-hidden="true">', fig)
        self.assertIn('<p class="vh">Example gap map:', fig)
        self.assertIn('aria-labelledby="obj-cap"', fig)
        self.assertIn("Example goal:", block(fig, '<figcaption id="obj-cap"', "</figcaption>"))
        # The slab's own label is too small on a phone, so the key carries the same fact there (landing.css shows it).
        self.assertIn('<span class="l-k-t l-k-front">114 missing in the 8 front rows, nothing counted.</span>', fig)
        self.assertIn(".l-k-front { display: block; }", read("landing.css"))
        # The signal colour is a fill in the illustration strip and the logo dot, nowhere else on the landing page.
        css = read("landing.css")
        self.assertEqual(sorted(re.findall(r"([^\n{}]+)\{[^}]*var\(--signal\)", css)), [".l-moved .c-new ", ".land .mark .m-b "])

    def test_the_page_keeps_its_skip_link_footer_and_theme_toggle(self):
        self.assertIn('<a class="skip" id="skip" href="#landMain">Skip to content</a>', self.page)
        self.assertIn('<main id="landMain">', self.land)
        self.assertIn("Not affiliated with LeetCode or Codeforces.", block(self.land, '<footer class="foot">', "</footer>"))
        self.assertIn('data-theme-toggle aria-label="Dark theme" aria-pressed="true"', block(self.land, '<header class="lnav">', "</header>"))
        self.assertIn('<link rel="icon" href="/static/favicon.svg" type="image/svg+xml">', self.page)


if __name__ == "__main__":
    unittest.main()
