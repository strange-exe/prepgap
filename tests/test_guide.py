"""The paste guide: "Where do I find this?", the sketch, the link to LeetCode
and the note after a paste that looks cut short.

Three kinds of test. Markup guards read the page's own files (as tests/test_ux.py
does). The rules (which username is accepted, when a paste is doubted) run under
node through tests/guide_harness.js. And one test holds the project's first rule:
prepgap links to leetcode.com and never requests it. Nothing here uses the network.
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
        self.assertNotRegex(self.guide, r"(?i)official|partner|affiliat")

    def test_the_sketch_is_an_original_inline_drawing_with_a_text_alternative(self):
        fig = block(self.guide, '<figure class="find-fig">', "</figure>")
        svg = block(fig, "<svg", "</svg>")
        self.assertIn('role="img" aria-labelledby="findFigT findFigD"', svg)
        self.assertIn('<title id="findFigT">', svg)
        self.assertRegex(svg, r'<desc id="findFigD">[^<]*Marker 1[^<]*Marker 2[^<]*Marker 3[^<]*Show more')
        # Drawn here from plain shapes: no picture file, no embedded image, nothing fetched.
        self.assertNotRegex(svg, r"(?i)<image|<use|href=|url\(|data:|<foreignObject")
        self.assertNotIn("<img", fig)
        # Colour comes from classes and tokens only.
        self.assertNotRegex(svg, r"""(?i)\sstyle=|\sfill=|\sstroke=|#[0-9a-f]{3,8}\b|rgb""")
        # It says it is a sketch, in the caption and in the description.
        self.assertIn("A sketch, not LeetCode&rsquo;s real page.", fig)
        self.assertIn("Not a picture of LeetCode", svg)
        # The markers are numbers as well as a colour.
        self.assertEqual(re.findall(r'<text class="g-num"[^>]*>(\d)</text>', svg), ["1", "2", "3"])

    def test_the_sketch_and_guide_take_every_colour_from_the_tokens(self):
        rules = self.css[self.css.index("/* The paste guide"):]
        self.assertIn(".find-fig .g-hi {", rules)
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
        # Kept next to the prepgap account that typed it, and shown to that account only.
        self.assertIn('localStorage.setItem(LC_KEY, JSON.stringify({account: me.username, name}))', guide_js)
        self.assertIn("v.account === me.username ? lcProfile(v.name).name", guide_js)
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
    """prepgap links to leetcode.com; it never asks it for anything."""

    def test_python_code_never_names_a_leetcode_address_to_fetch(self):
        for path in sorted((ROOT / "prepgap").glob("*.py")):
            text = path.read_text(encoding="utf-8")
            for line in text.splitlines():
                if "leetcode.com" in line.lower():
                    with self.subTest(file=path.name, line=line.strip()[:80]):
                        self.assertNotRegex(line, r"urlopen|requests\.|httpx|urllib|\.get\(|\.post\(|fetch")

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
        self.assertGreaterEqual(len(results), 12)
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
