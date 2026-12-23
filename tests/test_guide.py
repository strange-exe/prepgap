"""The paste guide: "Where do I find this?", the screenshot, the link to LeetCode
and the note after a paste that looks cut short.

Three kinds of test. Markup guards read the page's own files (as tests/test_ux.py
does). The rules (which username is accepted, when a paste is doubted) run under
node through tests/guide_harness.js. And one class holds the project's first rule:
prepgap links to leetcode.com, and requests it from one module only, at one fixed
address (NoRequestToLeetCodeTest). Nothing here uses the network.
"""
import json
import os
import pathlib
import re
import shutil
import subprocess
import unittest

import test_levels as levels

ROOT = pathlib.Path(__file__).parent.parent
STATIC = ROOT / "prepgap" / "static"
NODE = shutil.which("node")


def read(name):
    return (STATIC / name).read_text(encoding="utf-8")


def block(text, start, end):
    """The part of `text` from `start` up to the next `end`."""
    i = text.index(start)
    return text[i:text.index(end, i + len(start))]


class GuideMarkupTest(unittest.TestCase):
    def setUp(self):
        self.page, self.js, self.css = read("index.html"), read("app.js"), read("app.css")
        self.card = block(self.page, '<form class="card" id="skillsForm"', "</form>")
        self.guide = block(self.card, '<details class="more find" id="findGuide">', "</details>")

    def test_the_guide_is_a_native_disclosure_inside_the_paste_card(self):
        # <details>/<summary> is reachable by keyboard and announces open or closed by itself.
        self.assertIn("<summary>Where do I find this?</summary>", self.guide)
        # Closed in the markup: app.js opens it for someone who has not pasted their own panel.
        self.assertNotRegex(self.card, r"<details[^>]*\sopen")
        self.assertIn('$("findGuide").open = !rep.has_skills || !!rep.example_data;', self.js)
        # It comes before the box it explains, and there is one guide in the whole page.
        self.assertLess(self.card.index('id="findGuide"'), self.card.index('id="skills"'))
        self.assertEqual(self.page.count("Where do I find this?"), 1)
        self.assertEqual(self.page.count('id="findSteps"'), 1)

    def test_the_steps_are_numbered_and_say_what_is_known(self):
        steps = re.findall(r'<li id="findStep(\d)" tabindex="-1">(.*?)</li>', self.guide)
        self.assertEqual([n for n, _ in steps], list("123456"))
        text = " ".join(body for _, body in steps)
        for words in ("Open your own LeetCode profile", "menu under your picture at the top right", "leetcode.com/u/your-username/",
                      "Look for the heading &ldquo;Skills&rdquo;", "Press every &ldquo;Show more&rdquo;",
                      "Advanced, Intermediate and Fundamental", "Select all three groups", "Copy it", "Paste it into the box below"):
            self.assertIn(words, text)
        # The phone case, worded as what may happen, not as a fact about LeetCode's layout.
        self.assertIn("On a phone it may be further down the page", text)
        self.assertIn("press and hold the first word", text)
        self.assertIn("usually in the left column", text)
        # No positions in pixels, and no claim to be LeetCode's own instructions.
        self.assertNotRegex(text, r"\d\s*px|pixels")
        # No claim of a tie to LeetCode. The one sentence that denies it is allowed, and must be there once.
        denial = "prepgap is not affiliated with LeetCode."
        self.assertEqual(self.guide.count(denial), 1)
        self.assertNotRegex(self.guide.replace(denial, ""), r"(?i)official|partner|affiliat")
        # The layout is known from one set of screenshots only (code never requests the page), so a detail
        # of it is said as what is usual or what may happen, never flatly.
        self.assertIn("A group may be cut short until you press its &ldquo;Show more&rdquo;.", text)
        self.assertNotIn("Each one is cut short", text)
        self.assertNotIn("profile summary", self.guide)
        for flat in re.findall(r"[^.]*\b(?:left column|further down)\b[^.]*\.", text):
            self.assertRegex(flat, r"\b(usually|may)\b")

    def test_a_step_number_is_drawn_inside_the_step_so_the_focus_ring_goes_round_it(self):
        # An outside list marker sat under the ring's left edge. The number is a counter in the step's own box.
        self.assertIn(".find-steps { display: grid; gap: 6px; padding: 0; list-style: none; counter-reset: find-step;", self.css)
        self.assertIn('.find-steps li::before { content: counter(find-step) "."; position: absolute; left: 10px;', self.css)
        item = re.search(r"\.find-steps li \{([^}]*)\}", self.css).group(1)
        self.assertIn("position: relative;", item)
        self.assertIn("counter-increment: find-step;", item)
        left = int(re.search(r"padding: 3px 8px 3px (\d+)px;", item).group(1))
        self.assertGreaterEqual(left, 28)   # room for "6." at 10 px from the edge, clear of the 2 px ring
        self.assertNotIn(".find-steps li::marker", self.css)
        # With its markers off, a list keeps being a list for every screen reader only if it says so.
        self.assertIn('<ol class="find-steps" id="findSteps" role="list">', self.guide)

    def test_the_picture_is_a_local_screenshot_with_a_text_alternative(self):
        fig = block(self.guide, '<figure class="find-fig">', "</figure>")
        img = re.search(r"<img [^>]*>", fig).group(0)
        # Served by this site (the Content-Security-Policy allows no other picture here), with its size
        # given so the steps do not jump when it loads.
        self.assertIn('src="/static/skills-panel.png"', img)
        self.assertRegex(img, r'width="\d+" height="\d+"')
        self.assertTrue((STATIC / "skills-panel.png").is_file())
        self.assertLess((STATIC / "skills-panel.png").stat().st_size, 60_000)
        # The text alternative carries what the markers show, in the same order.
        alt = re.search(r'alt="([^"]*)"', img).group(1)
        self.assertRegex(alt, r"Marker 1[^.]*Skills.*Marker 2[^.]*Show less.*Marker 3[^.]*Show more")
        for group in ("Advanced", "Intermediate", "Fundamental"):
            self.assertIn(group, alt)
        # The caption says whose page it is, and that prepgap is not part of LeetCode.
        self.assertIn("A screenshot of a LeetCode profile, with markers added.", fig)
        self.assertIn("prepgap is not affiliated with LeetCode.", fig)
        self.assertIn("LeetCode may change its page.", fig)
        self.assertEqual(re.findall(r"<b>(\d)</b>", fig), ["1", "2", "3"])
        self.assertNotRegex(fig, r"(?i)\sstyle=|<svg")

    def test_the_guide_takes_every_colour_from_the_tokens(self):
        rules = self.css[self.css.index("/* The paste guide"):]
        self.assertIn(".find-fig img {", rules)
        self.assertNotRegex(rules, r"#[0-9a-fA-F]{3,8}\b|rgba?\(|hsla?\(")
        tokens = read("tokens.css")
        for name in set(re.findall(r"var\((--[a-z0-9-]+)\)", rules)):
            self.assertGreaterEqual(tokens.count(name + ":"), 2, f"{name} must be set in both themes")

    def test_the_link_out_is_a_plain_new_tab_anchor(self):
        tag = re.search(r'<a [^>]*id="lcOpen"[^>]*>', self.card).group(0)
        self.assertIn('href="https://leetcode.com/"', tag)
        self.assertIn('target="_blank"', tag)
        self.assertIn('rel="noopener noreferrer"', tag)
        self.assertIn('<span id="lcOpenText">Open LeetCode</span>', self.card)
        self.assertIn('<span class="vh">, opens in a new tab</span></a>', self.card)
        # Without a username the way to the profile is said in words.
        self.assertIn("Then open the menu under your picture at the top right and go to your profile.", self.card)
        # It stays outside the disclosure, so a returning user has it without opening the guide.
        self.assertLess(self.card.index('id="lcOpen"'), self.card.index('id="findGuide"'))
        paint = block(self.js, "function paintLc(name) {", "\n}")
        self.assertIn('$("lcOpen").href = mine ? p.url : LC_HOME;', paint)
        self.assertIn('"Open my LeetCode profile" : "Open LeetCode"', paint)

    def test_the_username_box_says_what_it_is_for_and_is_not_a_form_field(self):
        tag = re.search(r'<input [^>]*id="lcUser"[^>]*>', self.guide).group(0)
        self.assertIn('<label for="lcUser">Your LeetCode username <span class="help">(optional)</span></label>', self.guide)
        self.assertIn('aria-describedby="lcUserHelp lcUserErr"', tag)
        # No name attribute and never a password box: it is not part of what the paste form sends.
        self.assertNotRegex(tag, r'\sname=|type="password"')
        self.assertIn('autocomplete="off"', tag)
        help_text = block(self.guide, '<p class="help" id="lcUserHelp">', "</p>")
        for words in ("Only used to turn the button above into a link", "It is not a password", "kept in this browser only",
                      "not saved to your prepgap account", "prepgap sends nothing to LeetCode"):
            self.assertIn(words, help_text)
        self.assertIn('<p id="lcUserErr" class="err" role="alert"></p>', self.guide)
        self.assertIn('<p id="lcUserMsg" class="msg" role="status"></p>', self.guide)
        # Enter in the box makes the link; it must not save the paste.
        self.assertIn('$("lcUser").addEventListener("keydown", ev => { if (ev.key === "Enter") { ev.preventDefault(); setLcUser(); } });', self.js)

    def test_the_username_stays_in_this_browser_and_leaves_with_the_account(self):
        guide_js = block(self.js, "// ---- the paste guide", "// ---- theme toggle")
        # Kept next to the prepgap account that typed it, and shown to that account only. What that means is
        # held by behaviour, not by this text: lcRead and lcWrite run under node (tests/guide_harness.js).
        # Here: the page reaches storage through those two and nothing else, with the signed-in account.
        self.assertIn("try { return lcRead(localStorage, me && me.username); } catch (e) { return \"\"; }", guide_js)
        self.assertIn("try { return lcWrite(localStorage, me && me.username, name); }", guide_js)
        self.assertEqual(self.js.count("LC_KEY"), 5)          # its definition, and four uses inside lcRead and lcWrite
        rules = block(self.js, "// guide:begin", "// guide:end")
        self.assertEqual(rules.count("LC_KEY"), 5)
        self.assertNotIn("prepgap-lc-user", self.js.replace('const LC_KEY = "prepgap-lc-user";', ""))
        self.assertNotRegex(rules, r"\blocalStorage\b|\bme\b|\$\(")   # the rules take the storage and the account as arguments
        # Signing in as someone else drops what the person before left, before the report is asked for.
        show = block(self.js, "function showApp(user) {", "\n}")
        self.assertLess(show.index("me = user;"), show.index("lcSaved();"))
        self.assertLess(show.index("lcSaved();"), show.index("loadReport()"))
        # Never sent to prepgap's server.
        self.assertNotRegex(guide_js, r"\bapi\(|fetch\(")
        for body in re.findall(r'api\("[^"]+",\s*(\{[^}]*\}|\w+)', self.js):
            self.assertNotIn("lc", body.lower().replace("calc", ""))
        # A sign-out and a deleted account remove it; resetting the page takes it off the screen.
        self.assertIn('lcStore("");   // a sign-out leaves nothing behind', block(self.js, "async function signOut(opener) {", "\n}"))
        self.assertIn('lcStore("");\n  showSignedOut(`The account ${name} and its data were deleted.`);', self.js)
        reset = block(self.js, "function resetApp() {", "\n}")
        self.assertIn('"deleteUser", "lcUser"]', reset)
        self.assertIn('paintLc(""); showPasteCheck(null); $("findGuide").open = false;', reset)

    def test_a_doubted_paste_is_saved_first_and_only_then_remarked_on(self):
        save = block(self.js, 'onSubmit("skillsForm", "saveSkills"', "\n});")
        self.assertLess(save.index('api("/api/me/skills", body)'), save.index("pasteDoubts(body.text, r.parsed)"))
        # The note is not an error: nothing is thrown and the field is not marked invalid for it.
        self.assertNotIn("throw", save[save.index("pasteDoubts("):])
        self.assertIn("showPasteCheck(own ? doubt : null);", save)
        # What is sent is still the text and the optional counts, nothing else.
        self.assertIn('const body = {text: $("skills").value};', save)
        # Only the strong sign (the words "Show more" still in the paste) reopens the guide or is named in a
        # message. A few topics or a missing group gets the quiet note and nothing else.
        self.assertIn("loud = own && !!doubt && doubt.strong;", save)
        self.assertIn('if (own) $("findGuide").open = loud;', save)
        self.assertIn('toast(done + (loud ? " The paste may be cut short." : ""), loud ? {action:', save)
        self.assertIn('return done + (loud ? " It may be cut short: see the note under the box." : "");', save)
        self.assertNotRegex(save, r"own && doubt \?")
        # On the first run the report opens; the toast carries the way back to the note.
        self.assertIn('{label: "See why", name: "See why the paste may be cut short"', save)
        note = block(self.card, '<div class="paste-check" id="pasteCheck" hidden>', "</div>")
        self.assertIn('<button class="btn btn-quiet btn-sm" id="pasteCheckGo" type="button">Show me that step</button>', note)
        # The button opens the guide and moves focus to the step, which can take it.
        go = block(self.js, "function showFindStep(n) {", "\n}")
        self.assertIn('$("findGuide").open = true;', go)
        self.assertIn("step.focus({preventScroll: true});", go)
        self.assertIn(".find-steps li:focus-visible { outline: 2px solid var(--ink);", self.css)
        # Typing a new paste removes the note about the old one.
        self.assertIn('$("skills").addEventListener("input", () => { showPasteCheck(null);', self.js)

    def test_the_empty_states_lead_to_the_one_guide(self):
        empties = re.findall(r'<div class="empty card" data-empty hidden>.*?</div>', self.page, re.S)
        self.assertEqual(len(empties), 3)
        for box in empties:
            self.assertIn("The paste step shows where to find the panel.", box)
            self.assertIn('<a class="btn btn-primary" href="#plan" data-go="plan">Set up your plan</a>', box)
            self.assertNotIn("findStep", box)


class NoRequestToLeetCodeTest(unittest.TestCase):
    """prepgap links to leetcode.com and asks it ONE thing, from one module.

    Until the import by username existed this class held "never requests it".
    The rule is now narrower, not gone: prepgap/leetcode.py is the only code
    that names an address to fetch, it names exactly one, and nothing else in
    the project (Python or page script) requests leetcode.com at all.
    tests/test_leetcode.py holds what that one request may contain."""
    FETCH_WORDS = r"urlopen|requests\.|httpx|urllib|\.get\(|\.post\(|fetch|\.open\(|Request\("
    THE_MODULE = "leetcode.py"

    def test_only_leetcode_py_names_a_leetcode_address_to_fetch(self):
        checked = 0
        for path in sorted((ROOT / "prepgap").glob("*.py")):
            if path.name == self.THE_MODULE:
                continue
            text = path.read_text(encoding="utf-8")
            self.assertNotIn("graphql", text.lower(), path.name)
            for line in text.splitlines():
                if "leetcode.com" in line.lower():
                    checked += 1
                    with self.subTest(file=path.name, line=line.strip()[:80]):
                        self.assertNotRegex(line, self.FETCH_WORDS)
        self.assertGreater(checked, 0)      # the loop looked at real lines (catalog.py and report.py build links)

    def test_leetcode_py_names_exactly_one_address_and_its_referer(self):
        text = (ROOT / "prepgap" / self.THE_MODULE).read_text(encoding="utf-8")
        named = re.findall(r"""["'](https?://[^"']*leetcode[^"']*)["']""", text)
        self.assertEqual(named, ["https://leetcode.com/graphql", "https://leetcode.com/"])
        self.assertEqual(len(re.findall(r"leetcode\.com", text)), 2)
        # The address is a constant: nothing is formatted, joined or added to it.
        self.assertRegex(text, r'(?m)^URL = "https://leetcode\.com/graphql"$')
        self.assertNotRegex(text, r"URL\s*[+%]|URL\.format|f\"[^\"]*\{[^}]*\}[^\"]*leetcode|urljoin|urlencode|quote\(")
        self.assertEqual(len(re.findall(r"Request\(", text)), 1)
        self.assertIn("urllib.request.Request(URL, data=body, method=\"POST\"", text)

    def test_the_address_is_named_nowhere_else_in_the_project(self):
        for path in sorted((ROOT / "prepgap").rglob("*")):
            if path.suffix in (".py", ".js", ".html", ".css", ".json") and path.name != self.THE_MODULE:
                with self.subTest(file=path.name):
                    self.assertNotIn("leetcode.com/graphql", path.read_text(encoding="utf-8").lower())
        for name in ("requirements.txt", "render.yaml", ".env.example"):
            self.assertNotIn("graphql", (ROOT / name).read_text(encoding="utf-8").lower(), name)

    def test_only_web_py_uses_the_module_and_only_from_the_import_route(self):
        users = [p.name for p in sorted((ROOT / "prepgap").glob("*.py"))
                 if p.name != self.THE_MODULE and re.search(r"\bleetcode\b", re.sub(r"leetcode_\w+|\w+_leetcode", "", "\n".join(
                     line for line in p.read_text(encoding="utf-8").splitlines() if re.match(r"\s*(from|import)\s", line))))]
        self.assertEqual(users, ["web.py"])
        web = (ROOT / "prepgap" / "web.py").read_text(encoding="utf-8")
        self.assertEqual(len(re.findall(r"leetcode\.fetch_skills\(", web)), 1)
        self.assertNotRegex(web, r"leetcode\._open|leetcode\.build_request|leetcode\.URL")
        route = block(web, '@app.post("/api/me/leetcode/import")', "@app.get(")
        self.assertIn("leetcode.fetch_skills(", route)

    def test_page_scripts_never_request_leetcode(self):
        # The browser talks to this site only (the CSP says connect-src 'self'): the import goes through the server.
        for name in ("app.js", "landing.js", "net.js", "theme.js"):
            for line in read(name).splitlines():
                if "leetcode.com" in line.lower():
                    with self.subTest(file=name, line=line.strip()[:80]):
                        self.assertNotRegex(line, r"fetch\(|XMLHttpRequest|sendBeacon|WebSocket|EventSource|\bapi\(|\.src\s*=")

    def test_the_browser_policy_still_allows_no_other_host_to_be_contacted(self):
        from prepgap import web
        self.assertIn("connect-src 'self';", web.CSP)
        self.assertIn("default-src 'self';", web.CSP)
        self.assertNotIn("leetcode", web.CSP)

    def test_the_page_uses_leetcode_addresses_in_anchors_only(self):
        page = read("index.html")
        for tag in re.findall(r"<[a-zA-Z][^>]*leetcode\.com[^>]*>", page):
            with self.subTest(tag=tag[:80]):
                self.assertRegex(tag, r"^<a\s")
                self.assertIn('rel="noopener noreferrer"', tag)
        self.assertNotRegex(page, r"""(?i)(src|action|srcset|poster|data|formaction|ping)\s*=\s*["'][^"']*leetcode""")
        self.assertNotRegex(page, r"""(?i)<(link|script|img|iframe|form|meta)\b[^>]*https?://[^>]*leetcode""")
        for name in ("app.css", "ui.css", "tokens.css", "landing.css"):
            self.assertNotIn("leetcode", read(name).lower(), name)

    def test_scripts_only_build_leetcode_addresses_for_links(self):
        # The page's own requests all go through api() (net.js) to a path on this site.
        js = read("app.js")
        for name in ("app.js", "landing.js", "theme.js"):
            text = read(name)
            self.assertIsNone(re.search(r"\bfetch\(|XMLHttpRequest|sendBeacon|WebSocket|EventSource|importScripts|window\.open", text), name)
        for path in re.findall(r"""\bapi\(\s*(["'`][^"'`]*)""", js):
            self.assertTrue(path[1:].startswith("/api/"), path)
        self.assertNotIn("leetcode", read("net.js").lower())
        # The one image the script loads is the account picture, never a LeetCode address.
        self.assertEqual(js.count("new Image()"), 1)
        # Every line that writes a leetcode.com address builds a link (ext, titleLink, the guide) or is a comment or a sentence.
        for line in js.splitlines():
            if "https://leetcode.com" in line:
                with self.subTest(line=line.strip()[:80]):
                    self.assertRegex(line, r'const LC_HOME = "https://leetcode\.com/";|"https://leetcode\.com/tag/" \+ encodeURIComponent\(')
        self.assertIn('return {name, url: LC_HOME + "u/" + encodeURIComponent(name) + "/"};', js)


class GuideRulesTest(unittest.TestCase):
    """The username rule and the cut-short check, run under node (tests/guide_harness.js)."""

    def test_node_is_present_where_it_must_be(self):
        if os.environ.get("CI"):
            self.assertIsNotNone(NODE, "node is not installed, so the paste guide's rules were not tested")

    @unittest.skipUnless(NODE, "node is not installed")
    def test_the_rules_hold(self):
        done = subprocess.run([NODE, str(pathlib.Path(__file__).parent / "guide_harness.js")], capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        results = json.loads(done.stdout)
        self.assertGreaterEqual(len(results), 21)
        for case in results:
            with self.subTest(case["name"]):
                self.assertTrue(case["ok"], case.get("error"))

    def test_the_page_uses_the_tested_rules(self):
        js = read("app.js")
        for call in ("const p = lcProfile($(\"lcUser\").value);", "pasteDoubts(body.text, r.parsed)", "const p = lcProfile(name), mine = !p.error && !!p.name;"):
            self.assertIn(call, js)

    def test_the_group_names_match_what_the_importer_strips(self):
        # The check looks for the same three section names the parser treats as headings.
        importer = (ROOT / "prepgap" / "importer.py").read_text(encoding="utf-8")
        self.assertIn("advanced|intermediate|fundamental", importer)
        self.assertIn('const LC_GROUPS = ["Advanced", "Intermediate", "Fundamental"];', read("app.js"))


if __name__ == "__main__":
    unittest.main()
