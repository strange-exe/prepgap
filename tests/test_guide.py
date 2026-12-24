"""The skills card: the import by LeetCode username first, the paste by hand second,
and the guide to the paste ("Show me where to find it", the screenshot, the link to
LeetCode, the note after a paste that looks cut short), which opens by itself only
when an import fails.

Three kinds of test. Markup guards read the page's own files (as tests/test_ux.py
does). The rules (which username is accepted, when a paste is doubted, what each
failed import leads to) run under node through tests/guide_harness.js. And one class
holds the project's first rule: prepgap links to leetcode.com, and requests it from
one module only, at one fixed address (NoRequestToLeetCodeTest). Nothing here uses
the network.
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
        self.card = block(self.page, '<section class="card lc-card" id="skillsCard"', "</section>")
        self.paste = block(self.card, '<div class="paste-box" id="pasteBox" hidden>', "</form>")
        self.guide = block(self.card, '<details class="more find" id="findGuide">', "</details>")

    def test_the_guide_is_a_native_disclosure_inside_the_paste_by_hand(self):
        # <details>/<summary> is reachable by keyboard and announces open or closed by itself.
        self.assertIn("<summary>Show me where to find it</summary>", self.guide)
        self.assertIn('id="findGuide"', self.paste)
        # Closed in the markup, and no report opens it: not for a first visit, not for the example data.
        self.assertNotRegex(self.card, r"<details[^>]*\sopen")
        self.assertNotIn("!rep.has_skills || !!rep.example_data", self.js)
        # Every place that sets it, and to what. It opens by itself for a failed import (f.guide) and for a
        # paste that still holds "Show more" (loud); "true" is the button under the box that points at a step.
        sets = sorted(re.findall(r'\$\("findGuide"\)\.open = ([^;]+);', self.js))
        self.assertEqual(sets, ["f.guide", "false", "false", "false", "loud", "true"])
        self.assertIn('showPaste(!on); $("findGuide").open = false; clearImportFailure();', block(self.js, "function paintCard(rep) {", "\n}"))
        # It comes before the box it explains, and there is one guide in the whole page.
        self.assertLess(self.card.index('id="findGuide"'), self.card.index('id="skills"'))
        self.assertEqual(self.page.count("Show me where to find it"), 1)
        self.assertNotIn("Where do I find this?", self.page)
        self.assertEqual(self.page.count('id="findSteps"'), 1)
        self.assertEqual(self.page.count("skills-panel.png"), 1)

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
        # The layout is known from one set of screenshots only (no LeetCode page is ever requested), so a
        # detail of it is said as what is usual or what may happen, never flatly.
        self.assertIn("A group may be cut short until you press its &ldquo;Show more&rdquo;.", text)
        self.assertNotIn("Each one is cut short", text)
        self.assertNotIn("profile summary", self.guide)
        for flat in re.findall(r"[^.]*\b(?:left column|further down)\b[^.]*\.", text):
            self.assertRegex(flat, r"\b(usually|may)\b")
        # The username box is no longer under the steps: step 1 points at the one at the top of the card.
        self.assertIn("If your username is in the box at the top of this card", text)
        self.assertNotIn("type it under these steps", text)
        self.assertNotIn("lcUser", self.guide)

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
        # given so the steps do not jump when it loads. Lazy: it is not fetched while the guide is shut.
        self.assertIn('src="/static/skills-panel.png"', img)
        self.assertIn('loading="lazy"', img)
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

    def test_the_card_takes_every_colour_from_the_tokens(self):
        # The card's rules run up to the app-wide identity section, which has its own checks (test_app_tokens).
        rules = self.css[self.css.index("/* The paste guide"):self.css.index("/* ================= Instrument:")]
        for selector in (".find-fig img {", ".lc-fail {", ".paste-box {", ".lc-form {"):
            self.assertIn(selector, rules)
        self.assertNotRegex(rules, r"#[0-9a-fA-F]{3,8}\b|rgba?\(|hsla?\(")
        tokens = read("tokens.css")
        for name in set(re.findall(r"var\((--[a-z0-9-]+)\)", rules)):
            self.assertGreaterEqual(tokens.count(name + ":"), 2, f"{name} must be set in both themes")

    def test_the_link_out_is_a_plain_new_tab_anchor(self):
        tag = re.search(r'<a [^>]*id="lcOpen"[^>]*>', self.paste).group(0)
        self.assertIn('href="https://leetcode.com/"', tag)
        self.assertIn('target="_blank"', tag)
        self.assertIn('rel="noopener noreferrer"', tag)
        self.assertIn('<span id="lcOpenText">Open LeetCode</span>', self.paste)
        self.assertIn('<span class="vh">, opens in a new tab</span></a>', self.paste)
        # Without a username the way to the profile is said in words.
        self.assertIn("Then open the menu under your picture at the top right and go to your profile.", self.paste)
        # It stays outside the disclosure, so someone who pastes has it without opening the steps.
        self.assertLess(self.paste.index('id="lcOpen"'), self.paste.index('id="findGuide"'))
        paint = block(self.js, "function paintLc(name) {", "\n}")
        self.assertIn('$("lcOpen").href = mine ? p.url : LC_HOME;', paint)
        self.assertIn('"Open my LeetCode profile" : "Open LeetCode"', paint)
        # A name LeetCode did not accept is not turned into a link to a profile.
        self.assertIn('paintLc(f.field ? "" : name);', block(self.js, "function showImportFailure(f, name) {", "\n}"))

    def test_the_username_box_says_what_it_is_for(self):
        form = block(self.card, '<form id="lcForm"', "</form>")
        tag = re.search(r'<input [^>]*id="lcUser"[^>]*>', form).group(0)
        self.assertIn('<label for="lcUser">Your LeetCode username</label>', form)
        self.assertNotIn("(optional)", form)
        # The help, a field error and the reason of a failed import are all read with the box.
        self.assertIn('aria-describedby="lcUserErr lcFail lcUserHelp"', tag)
        # Never a password box, and the browser is not asked to fill in a saved login.
        self.assertNotRegex(tag, r'type="password"')
        self.assertIn('autocomplete="off"', tag)
        help_text = block(form, '<p class="help" id="lcUserHelp">', "</p>")
        for words in ("The name at the end of your profile address", "You can paste the whole address"):
            self.assertIn(words, help_text)
        # Kept short on purpose; what is remembered is said in the card's "What prepgap asks LeetCode".
        self.assertLess(len(help_text), 220)
        about = block(self.card, '<details class="more lc-limits" id="lcLimits">', "</details>")
        for words in ("The username is not a password", "This browser remembers it for next time",
                      "prepgap notes with your account which username your last import was for"):
            self.assertIn(words, about)
        # What the old box said is no longer true, so it is gone from the whole page.
        for gone in ("prepgap sends nothing to LeetCode", "not saved to your prepgap account", "Make my link", "Only used to turn the button"):
            self.assertNotIn(gone, self.page)
        self.assertIn('<p id="lcUserErr" class="err" role="alert"></p>', form)
        self.assertIn('<p id="lcMsg" class="msg" role="status"></p>', form)
        # Enter in the box submits its own form (the import), which is not the paste's form.
        self.assertNotIn('id="lcUser"', block(self.card, '<form id="skillsForm"', "</form>"))
        self.assertIn('onSubmit("lcForm", "lcImport",', self.js)

    def test_the_username_is_kept_per_account_and_goes_to_one_route_only(self):
        card_js = block(self.js, "// ---- the skills card", "// ---- theme toggle")
        # Kept next to the prepgap account that typed it, and shown to that account only. What that means is
        # held by behaviour, not by this text: lcRead and lcWrite run under node (tests/guide_harness.js).
        # Here: the page reaches storage through those two and nothing else, with the signed-in account.
        self.assertIn("try { return lcRead(localStorage, me && me.username); } catch (e) { return \"\"; }", card_js)
        self.assertIn("try { return lcWrite(localStorage, me && me.username, name); }", card_js)
        self.assertEqual(self.js.count("LC_KEY"), 5)          # its definition, and four uses inside lcRead and lcWrite
        rules = block(self.js, "// guide:begin", "// guide:end")
        self.assertEqual(rules.count("LC_KEY"), 5)
        self.assertNotIn("prepgap-lc-user", self.js.replace('const LC_KEY = "prepgap-lc-user";', ""))
        self.assertNotRegex(rules, r"\blocalStorage\b|\bme\b|\$\(")   # the rules take the storage and the account as arguments
        # Signing in as someone else drops what the person before left, before the report is asked for.
        show = block(self.js, "function showApp(user) {", "\n}")
        self.assertLess(show.index("me = user;"), show.index("lcSaved();"))
        self.assertLess(show.index("lcSaved();"), show.index("loadReport()"))
        # It is sent to prepgap's own server by exactly one call, the import, as the checked name and nothing else.
        self.assertEqual(re.findall(r'\bapi\("([^"]+)",\s*(\{[^}]*\})', card_js), [("/api/me/leetcode/import", "{username: name}")])
        self.assertNotRegex(card_js, r"\bfetch\(")
        for path, body in re.findall(r'api\("([^"]+)",\s*(\{[^}]*\}|\w+)', self.js):
            if path != "/api/me/leetcode/import":
                self.assertNotIn("lc", body.lower().replace("calc", ""), path)
        # The name that is sent has been through the rule first: the form hands over p.name, the button on
        # Overview a name that lcKnown() checked again.
        submit = block(self.js, 'onSubmit("lcForm", "lcImport"', "\n});")
        self.assertLess(submit.index("if (p.error) throw fieldError("), submit.index("importSkills(p.name,"))
        known = block(self.js, "function lcKnown() {", "\n}")
        self.assertIn("lcProfile(last.username).name", known)
        # A sign-out and a deleted account remove it; resetting the page takes it off the screen.
        self.assertIn('lcStore("");   // a sign-out leaves nothing behind', block(self.js, "async function signOut(opener) {", "\n}"))
        self.assertIn('lcStore("");\n  showSignedOut(`The account ${name} and its data were deleted.`);', self.js)
        reset = block(self.js, "function resetApp() {", "\n}")
        self.assertIn('"deleteUser", "lcUser"]', reset)
        self.assertIn('paintLc(""); showPasteCheck(null); $("findGuide").open = false;', reset)
        self.assertIn("clearImportFailure(); showPaste(false);", reset)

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
        # On the first run the report opens; the toast carries the way back to the note, which sits in the
        # paste by hand, so that is opened on the way.
        self.assertIn('{label: "See why", name: "See why the paste may be cut short"', save)
        self.assertIn('go("plan", {push: true, focus: false}); showPaste(true);', save)
        note = block(self.card, '<div class="paste-check" id="pasteCheck" hidden>', "</div>")
        self.assertIn('<button class="btn btn-quiet btn-sm" id="pasteCheckGo" type="button">Show me that step</button>', note)
        # The button opens the paste by hand and the guide, and moves focus to the step, which can take it.
        go = block(self.js, "function showFindStep(n) {", "\n}")
        self.assertIn('showPaste(true); $("findGuide").open = true;', go)
        self.assertIn("step.focus({preventScroll: true});", go)
        self.assertIn(".find-steps li:focus-visible { outline: 2px solid var(--ink);", self.css)
        # Typing a new paste removes the note about the old one.
        self.assertIn('$("skills").addEventListener("input", () => { showPasteCheck(null);', self.js)

    def test_the_cut_short_check_is_never_shown_after_an_import(self):
        # LeetCode's answer lists every topic, so "press Show more" would be wrong advice after an import.
        run = block(self.js, "async function importSkills(name, say) {", "\n}")
        self.assertNotIn("pasteDoubts(", run)
        self.assertIn('showPasteCheck(null); $("findGuide").open = false;', run)
        self.assertLess(run.index("await loadReport({fillForm: false});"), run.index("showPasteCheck(null);"))
        self.assertEqual(self.js.count("pasteDoubts(body.text, r.parsed)"), 1)      # the paste's save, and nowhere else
        self.assertEqual(len(re.findall(r"showPasteCheck\((?!null\))", self.js)), 2)   # that save, and the function itself
        # The same for the report built on it: an absent topic is "not listed by LeetCode", not "not in your paste".
        self.assertIn('const notIn = () => fromImport() ? "not listed by LeetCode" : "not in your paste";', self.js)
        gaps = block(self.js, "function renderGaps() {", "\n}")
        self.assertIn("fromImport()\n    ? \"The import reads every topic LeetCode lists for the username", gaps)

    def test_the_empty_states_name_both_ways_in(self):
        empties = re.findall(r'<div class="empty card" data-empty hidden>.*?</div>', self.page, re.S)
        self.assertEqual(len(empties), 3)
        for box in empties:
            self.assertIn("You type your LeetCode username, or paste your Skills panel by hand.", box)
            self.assertIn('<a class="btn btn-primary" href="#plan" data-go="plan">Set up your plan</a>', box)
            self.assertNotIn("findStep", box)
            self.assertNotIn("The paste step shows where to find the panel.", box)
            # The username comes first in the sentence, as it does in the card.
            self.assertLess(box.index("username"), box.index("paste your Skills panel by hand"))


class SkillsCardTest(unittest.TestCase):
    """The card "Bring in your LeetCode skills": the import by username is first and primary, the paste by
    hand is second and shut, and the steps with the screenshot open by themselves only when an import fails."""

    def setUp(self):
        self.page, self.js = read("index.html"), read("app.js")
        self.card = block(self.page, '<section class="card lc-card" id="skillsCard"', "</section>")
        self.run = block(self.js, "async function importSkills(name, say) {", "\n}")
        self.fail = block(self.js, "function showImportFailure(f, name) {", "\n}")
        self.paint = block(self.js, "function paintCard(rep) {", "\n}")

    def test_one_name_for_the_card_everywhere(self):
        name = "Bring in your LeetCode skills"
        self.assertIn(f'<h3 class="card-t" id="h-progress" tabindex="-1">{name}</h3>', self.card)
        self.assertIn(f'<li id="setupStep2"><span class="num">2</span>{name}</li>', self.page)
        self.assertNotIn('<span class="num">2</span>Paste your Skills panel', self.page)
        self.assertIn('<span class="num">2</span>LeetCode skills</a></li>', self.page)   # the short form, in the list of sections
        # "Paste your Skills panel" is now the name of the second half only.
        self.assertEqual(self.page.count(">Paste your Skills panel<"), 1)
        self.assertIn('<h4 class="lc-sub" id="h-paste" tabindex="-1">Paste your Skills panel</h4>', self.card)

    def test_the_import_is_first_and_is_the_primary_action(self):
        order = [self.card.index(mark) for mark in ('id="lcForm"', 'id="lcUser"', 'id="lcImport"', 'id="lcFail"', 'id="pasteToggle"',
                                                    'id="pasteBox"', 'id="skillsForm"', 'id="findGuide"', 'id="skills"', 'id="saveSkills"')]
        self.assertEqual(order, sorted(order))
        self.assertIn('<button class="btn btn-primary" id="lcImport" type="submit">Import from LeetCode</button>', self.card)
        # Everything else in the card is quieter: the paste's own button is the small one, the rest are quiet.
        head = self.card[:self.card.index('id="pasteBox"')]
        self.assertEqual(head.count("btn-primary"), 1)
        self.assertIn('<button id="saveSkills" class="btn btn-primary btn-sm" type="submit">Save paste</button>', self.card)
        self.assertEqual(self.card.count("btn-primary"), 2)
        # Two forms, side by side in the card, never one inside the other.
        first = block(self.card, '<form id="lcForm"', "</form>")
        self.assertNotIn("<form", first[5:])
        self.assertEqual(self.card.count("<form"), 2)
        self.assertEqual(self.card.count("</form>"), 2)
        # A returning user's button reads the counts again; the label follows what is saved.
        self.assertIn('$("lcImport").textContent = has && view && !view.rep.example_data ? "Refresh from LeetCode" : "Import from LeetCode";', self.js)
        # The first-run step lands on the card's heading, and the first Tab from there is the username.
        self.assertLess(self.card.index('id="h-progress"'), self.card.index('id="lcUser"'))
        self.assertNotRegex(self.card[:self.card.index('<label for="lcUser">')], r"<(a|button|input|select|textarea|summary)\b")

    def test_the_paste_by_hand_is_shut_by_default(self):
        self.assertIn('<div class="paste-box" id="pasteBox" hidden>', self.card)
        self.assertIn('<button class="btn btn-quiet btn-sm" id="pasteToggle" type="button" aria-expanded="false" aria-controls="pasteBox">Paste it by hand instead</button>', self.card)
        # Everything of the paste is inside the shut region: the box, the steps, the screenshot, the counts.
        box = self.card[self.card.index('id="pasteBox"'):]
        for inside in ('id="skills"', 'id="findGuide"', "skills-panel.png", 'id="easy"', 'id="medium"', 'id="hard"', 'id="saveSkills"', 'id="pasteCheck"', 'id="lcOpen"'):
            self.assertIn(inside, box)
            self.assertNotIn(inside, self.card[:self.card.index('id="pasteBox"')])
        show = block(self.js, "function showPaste(on) {", "\n}")
        self.assertIn('$("pasteBox").hidden = !on;', show)
        self.assertIn('$("pasteToggle").setAttribute("aria-expanded", String(!!on));', show)
        self.assertIn('$("pasteToggle").addEventListener("click", () => showPaste($("pasteBox").hidden));', self.js)
        # A report shuts it (it stays open only where the import is off), and so does a sign-out.
        self.assertIn("showPaste(!on);", self.paint)
        # Who opens it: the person (the button), a failed import, the example data, a link to one of its
        # boxes, and the note about a cut-short paste. Nothing else, and never a timer.
        opens = sorted(set(re.findall(r"showPaste\(([^()]*(?:\([^()]*\))?[^()]*)\)", self.js)))
        self.assertEqual(opens, ['!lcInfo().enabled', '!on', '$("pasteBox").hidden', "f.paste", "false", "on", "true"])
        self.assertEqual(self.js.count("showPaste(true)"), 4)   # example data, a link into it, "See why", "Show me that step"
        # A link to a box of the paste (the Easy box, from an empty figure on Overview) opens it first.
        self.assertIn('if (target && $("pasteBox").contains(target)) showPaste(true);', block(self.js, "function go(id, opt = {}) {", "\n}"))

    def test_the_example_data_still_goes_through_the_paste(self):
        self.assertIn('<button id="example" class="btn btn-quiet btn-sm" type="button" aria-controls="pasteBox">Load example data</button>', self.card)
        fill = block(self.js, '$("example").addEventListener("click", () => {', "\n});")
        self.assertLess(fill.index("showPaste(true);"), fill.index('$("skills").value = EXAMPLE;'))
        self.assertIn('setMsg("skillsMsg", "Example filled in. Nothing is saved until you press Save paste.");', fill)
        self.assertNotRegex(fill, r"\bapi\(|importSkills")

    def test_a_failed_import_opens_the_paste_and_the_guide_and_says_why(self):
        # The reason is announced: the box is a live region that is in the page from the start, and it is
        # filled with text nodes only.
        self.assertIn('<div class="lc-fail" id="lcFail" role="alert"></div>', self.card)
        self.assertIn('$("lcFail").replaceChildren(el("p", {class: "lc-fail-t"}, f.reason),', self.fail)
        self.assertNotRegex(self.fail + self.run, r"innerHTML|insertAdjacentHTML")
        self.assertIn('showPaste(f.paste); $("findGuide").open = f.guide;', self.fail)
        # Focus goes where the person acts next: the name when the name is wrong, else the top of the paste.
        self.assertIn('const to = f.field ? $("lcUser") : f.off ? $("h-paste") : $("pasteToggle");', self.fail)
        self.assertIn("to.focus({preventScroll: true});", self.fail)
        self.assertIn('if (f.field) $("lcUser").setAttribute("aria-invalid", "true");', self.fail)
        # From Overview the failure is shown in the card, where the paste is.
        self.assertIn('if (current !== "plan") go("plan", {push: true, focus: false});', self.fail)
        # The link in it is built by ext(): a plain new-tab anchor to LeetCode's front page.
        self.assertIn('f.link ? ext(LC_HOME, null, "Open LeetCode to look it "', self.fail)
        # It is reached for every failure our server explains, and only for those: an answer without a code
        # (the server did not answer, the session ended) leaves the paste shut, since it would fail too.
        self.assertIn("const f = lcFailure(e, ownCounts());\n    if (f) {", self.run)
        self.assertIn("      else showImportFailure(f, name);\n      e.shown = true; throw e;", self.run)
        self.assertEqual(self.js.count("showImportFailure("), 2)
        self.assertIn("We could not confirm that the import ran: the server did not answer.", self.run)
        # Nothing is retried: one request per press, and a second press while one runs is refused.
        self.assertEqual(self.run.count("api("), 1)
        self.assertNotRegex(self.run, r"retry|setTimeout|setInterval|for \(;;\)|while \(")
        self.assertIn("if (lcRunning) {", self.run)

    def test_every_code_the_server_can_send_is_one_the_page_was_tested_with(self):
        from prepgap import web
        harness = (pathlib.Path(__file__).parent / "guide_harness.js").read_text(encoding="utf-8")
        codes = json.loads(re.search(r"const CODES = (\[[^\]]*\]);", harness).group(1))
        self.assertEqual(sorted(codes), sorted(set(web.LC_ERRORS) | {"limited"}))
        limits = json.loads(re.search(r"const LIMITS = (\[[^\]]*\]);", harness).group(1))
        self.assertEqual(sorted(limits), sorted(web.LC_LIMITED))
        # No failure is a 503: net.js would send the request again by itself.
        self.assertNotIn(503, [status for status, _ in web.LC_ERRORS.values()])
        # The page carries the code through (net.js) and branches on it, never on the sentence.
        self.assertIn('if (data && typeof data.code === "string") {', read("net.js"))
        self.assertNotRegex(block(self.js, "function lcFailure(e, own) {", "\n}"), r"\.test\(|includes\(|match\(")

    def test_a_wait_is_not_a_failed_import_and_opens_nothing(self):
        # Which answers are "only a wait" is a rule (lcFailure, run under node). Here: what the page does with one.
        self.assertIn("      if (f.calm) say(`${f.reason} ${f.next}`);\n      else showImportFailure(f, name);", self.run)
        # The line goes where the person is: the card's status line for the form, a toast for the button on
        # Overview. Neither changes the view, opens the paste or the steps, or moves the keyboard.
        calm = block(self.run, "if (f.calm)", "\n")
        self.assertNotRegex(calm, r"go\(|showPaste|findGuide|focus\(|lcFail")
        self.assertIn('<p id="lcMsg" class="msg" role="status"></p>', self.card)
        self.assertIn('<div id="toast" class="toast" role="status" aria-live="polite"></div>', self.page)
        # Counts of the person's own: a report that is not the example data.
        self.assertIn("const ownCounts = () => hasReport() && !view.rep.example_data;", self.js)
        # A name LeetCode does not know is a failed fetch: the reason, the paste and the steps, as before.
        self.assertIn('const field = e.code === "unknown_user" || e.code === "bad_username", limited = e.code === "limited";',
                      block(self.js, "function lcFailure(e, own) {", "\n}"))
        self.assertIn('const calm = limited && (e.limit === "cooldown" || !!own);', self.js)

    def test_the_button_on_overview_is_named_for_what_a_press_does(self):
        paint = block(self.js, "function paintRefresh() {", "\n}")
        self.assertIn('btn.textContent = view && lcKnown() && ownCounts() ? "Refresh from LeetCode" : "Import from LeetCode";', paint)
        self.assertIn("if (!isBusy(btn))", paint)
        self.assertNotRegex(paint, r"importSkills|api\(|click")
        self.assertIn("  paintRefresh();\n", block(self.js, "function renderOverview() {", "\n}"))
        click = block(self.js, '$("ovRefresh").addEventListener("click", async () => {', "\n});")
        self.assertIn('busy(btn, true, ownCounts() ? "Refreshing" : "Importing");', click)
        self.assertLess(click.index("busy(btn, false);"), click.index("paintRefresh();"))
        # The card's own button follows the same two names.
        self.assertIn('$("lcImport").textContent = has && view && !view.rep.example_data ? "Refresh from LeetCode" : "Import from LeetCode";', self.js)

    def test_switched_off_no_sentence_speaks_of_an_import_or_of_the_username_box(self):
        guide = block(self.card, '<details class="more find" id="findGuide">', "</details>")
        self.assertIn('<span id="findStep1Box">If your username is in the box at the top of this card, the button above these steps goes straight to it.</span></li>', guide)
        self.assertIn('<span id="diffWhyImport">An import fills them in by itself; with a paste you type them.</span></p>', self.card)
        self.assertIn('$("findStep1Box").hidden = !on; $("diffWhyImport").hidden = !on;', self.paint)
        over = block(self.js, "function renderOverview() {", "\n}")
        self.assertIn('lcInfo().enabled ? "An import from LeetCode brings them. For a paste, type" : "Type", " your Easy, Medium and Hard counts under', over)
        # What is left reads as whole sentences.
        step = block(guide, '<li id="findStep1"', "</li>")
        self.assertTrue(step.split(' <span id="findStep1Box">')[0].endswith("</span>."))
        why = block(self.card, '<p class="help" id="diffWhy">', "</p>")
        self.assertTrue(why.split(' <span id="diffWhyImport">')[0].endswith("fill the Difficulty block on Overview."))
        # Signing out puts both back, for the next account on this page.
        self.assertIn('$("findStep1Box").hidden = false; $("diffWhyImport").hidden = false;', self.js)
        # The landing page is served before sign-in: the README says it describes the default configuration.
        self.assertIn("describes the default\n  configuration, with the import on", (ROOT / "README.md").read_text(encoding="utf-8"))

    def test_the_arrow_of_the_link_in_the_alert_stays_on_the_line(self):
        css = read("app.css")
        self.assertIn(".lc-fail a .ico { display: inline-block; width: 13px;", css)
        self.assertIn("white-space: nowrap;", block(css, ".lc-fail a {", "}"))

    def test_switched_off_there_is_no_dead_import_button(self):
        self.assertIn('<p class="help" id="lcOff" hidden>Importing by LeetCode username is switched off on this server, so pasting your Skills panel is the way in.', self.card)
        self.assertIn("const on = !!(rep.leetcode_import && rep.leetcode_import.enabled);", self.paint)
        self.assertIn('$("lcForm").hidden = !on; $("lcIntro").hidden = !on; $("lcLimits").hidden = !on; $("lcOff").hidden = on; $("pasteToggle").hidden = !on;', self.paint)
        # The button and the box are inside the form that is hidden, so neither can be reached.
        form = block(self.card, '<form id="lcForm"', "</form>")
        self.assertIn('id="lcImport"', form)
        self.assertIn('id="lcUser"', form)
        self.assertIn("[hidden] { display: none !important; }", read("tokens.css"))
        # The paste is then open from the start, with the guide available and shut.
        self.assertIn('showPaste(!on); $("findGuide").open = false;', self.paint)
        # Overview: the button gives way to a link to the card.
        over = block(self.js, "function renderOverview() {", "\n}")
        self.assertIn('$("ovRefresh").hidden = !lc.enabled; $("ovUpdate").hidden = !!lc.enabled;', over)
        self.assertIn('<a class="btn btn-quiet btn-sm" id="ovUpdate" href="#plan" data-go="plan" data-anchor="plan-progress" hidden>Update your paste</a>', self.page)
        # Switched off while the page was open: the server says so once, and the card stops offering it.
        self.assertIn("if (f.off && view) { view.rep.leetcode_import = {enabled: false, last: lcInfo().last}; paintCard(view.rep);", self.fail)
        # A server that says nothing about the import (an older answer) counts as off, not as on.
        self.assertIn("|| {enabled: false, last: null};", self.js)
        # The first-run line after the goal goes to the half of the card that is on screen.
        self.assertIn('setMsg(lcInfo().enabled ? "lcMsg" : "skillsMsg",', self.js)

    def test_the_import_runs_on_a_press_and_never_by_itself(self):
        # One function sends it, and two handlers call that function: the card's form and the button on Overview.
        self.assertEqual(self.js.count('api("/api/me/leetcode/import"'), 1)
        self.assertIn('api("/api/me/leetcode/import", {username: name},', self.run)
        lines = [line.strip() for line in self.js.splitlines() if "importSkills(" in line and not line.strip().startswith("//")]
        self.assertEqual(len(lines), 3, lines)
        self.assertEqual(lines[0], "async function importSkills(name, say) {")
        self.assertEqual(lines[1], 'return (await importSkills(p.name, text => setMsg("lcMsg", text))).text;')
        self.assertTrue(lines[2].startswith("try { const r = await importSkills(name, text => { if (text) toast(text); });"), lines[2])
        self.assertIn(lines[1], block(self.js, 'onSubmit("lcForm", "lcImport"', "\n});"))
        click = block(self.js, '$("ovRefresh").addEventListener("click", async () => {', "\n});")
        self.assertIn(lines[2], click)
        # Neither handler is started by code: no .click(), no requestSubmit, no dispatched event on them.
        self.assertNotRegex(self.js, r'\$\("(ovRefresh|lcImport|lcForm)"\)\.(click|requestSubmit|submit|dispatchEvent)\(')
        # The three clicks the page makes itself: reload a failed report, hand a person's own click to the
        # control under a theme wipe, and start a download. None is aimed at the import.
        clicks = sorted(line.strip()[:40] for line in self.js.splitlines() if ".click()" in line)
        self.assertEqual(len(clicks), 3, clicks)
        self.assertEqual(self.js.count('$("retry").click()') + self.js.count("if (control) control.click();") + self.js.count("a.click(); a.remove();"), 3)
        # The places that run without a press never mention it: loading the report, starting the page,
        # coming back online, coming back to the tab, and every timer.
        for start, end in (("async function loadReport(", "\n}"), ("function showApp(user) {", "\n}"), ("async function boot(again) {", "\n}"),
                           ("(function init() {", "\n})();"), ('addEventListener("online", () => {', "\n});"), ("function paintCard(rep) {", "\n}")):
            part = block(self.js, start, end)
            self.assertNotRegex(part, r"importSkills|leetcode/import|ovRefresh\"\)\.click", start)
        for line in self.js.splitlines():
            if re.search(r"setTimeout|setInterval|visibilitychange|requestAnimationFrame|IntersectionObserver", line):
                self.assertNotRegex(line, r"importSkills|leetcode/import", line.strip()[:80])
        # On Overview: one press with the name that is known; without one it leads to the card.
        self.assertIn('<button class="btn btn-quiet btn-sm" id="ovRefresh" type="button">Refresh from LeetCode</button>', self.page)
        self.assertIn("const btn = $(\"ovRefresh\"), name = lcKnown();", click)
        self.assertIn('go("plan", {anchor: "lcUser", focus: true, push: true});', click)
        self.assertLess(click.index("if (!name) {"), click.index("importSkills("))
        # The date and the source of what is on screen are said next to it.
        over = block(self.js, "function renderOverview() {", "\n}")
        self.assertIn("`Imported for ${lc.last.username}${when}: ${plural(read, \"topic\", \"topics\")} read`", over)
        self.assertIn("`From your last paste${when}: ${plural(read, \"topic\", \"topics\")} read`", over)
        note = block(self.js, "function skillsNote(rep) {", "\n}")
        self.assertIn("`Imported from LeetCode for ${lc.last.username}${when}. `", note)
        self.assertIn("`Your Skills panel was pasted${when}. `", note)
        self.assertLess(self.card.index('id="skillsSaved"'), self.card.index('id="lcForm"'))

    def test_a_long_wait_is_explained_and_the_result_says_what_was_read(self):
        self.assertIn('{slow: () => { if (asked === epoch) say(LC_SLOW); }}', self.run)
        self.assertIn('const LC_SLOW = "Still waiting for the import. LeetCode may be slow to answer, or prepgap\\u2019s server may be waking up, which can take up to a minute.";', self.js)
        self.assertIn('working: "Importing"', self.js)
        self.assertIn("`${plural(r.parsed, \"topic\", \"topics\")} read from LeetCode for ${r.username}.`", self.run)
        # The same follow-on as a saved paste: the report is read again, and a first run goes to Overview.
        self.assertIn("await loadReport({fillForm: false});", self.run)
        self.assertIn('if (firstRun) { go("overview", {focus: true}); toastImport(done, marks); return {text: "", marks}; }', self.run)
        # Both callers get the sentence and what the import marked (tests/test_practice_lists.py holds the marks).
        self.assertIn("return {text: done, marks};", self.run)
        # The difficulty boxes of the paste by hand show the totals the import stored.
        self.assertIn("for (const [id, key] of DIFF) if (r.difficulty) { $(id).value = r.difficulty[key];", self.run)
        # A reply for a session that has ended is never drawn.
        self.assertIn("if (asked !== epoch) {", self.run)


class WordingIsTrueAgainTest(unittest.TestCase):
    """Until the import existed the product said, in many places, that it never asks LeetCode anything.
    None of those sentences may come back, and what is true now is said where a person decides."""

    FILES = ("prepgap/static/index.html", "prepgap/static/app.js", "prepgap/static/landing.js", "README.md", "CONTRIBUTING.md", "SUPPORT.md",
             "SECURITY.md", ".github/PULL_REQUEST_TEMPLATE.md", ".github/ISSUE_TEMPLATE/feature_request.yml", "prepgap/importer.py", "prepgap/web.py")
    GONE = ("never requests anything from LeetCode", "No requests to LeetCode", "requests nothing from LeetCode", "sends nothing to LeetCode",
            "never asks LeetCode anything", "Paste, don\u2019t connect", "Paste, don't connect", "nothing is scraped", "You paste it yourself.",
            "That is all prepgap reads", "one paste.</span>", "All of it from one paste", "the only thing prepgap needs",
            "no requests to leetcode.com from code", "log in to, scrape or request leetcode.com", "Never request leetcode.com",
            "Deliberately paste-based", "Why LeetCode is paste-and-link only", "The paste step shows where to find the panel",
            "are all prepgap reads", "and only when you ask", "for the public solved counts of the username you typed",
            "asks LeetCode once for the public solved counts of that username", "the page does not call the two list routes yet")

    def test_no_file_still_says_that_leetcode_is_never_asked(self):
        for name in self.FILES:
            text = (ROOT / name).read_text(encoding="utf-8")
            for phrase in self.GONE:
                with self.subTest(file=name, phrase=phrase):
                    self.assertNotIn(phrase, text)
            # A flat "never/no request(s) to LeetCode" in any wording.
            self.assertNotRegex(text, r"(?i)\b(never|not|no|nothing)\b[^.\n]{0,40}\brequest(s|ed)?\b[^.\n]{0,25}\bfrom LeetCode\b(?! page)", name)

    def test_the_card_says_what_the_import_does_and_does_not_do(self):
        page = read("index.html")
        card = block(page, '<section class="card lc-card" id="skillsCard"', "</section>")
        intro = block(card, '<p class="help" id="lcIntro">', "</p>")
        # The visible line is short and names both things that are read; the detail is one press away, in the same card.
        for words in ("reads its public solved counts and recent accepted submissions", "never asks for your LeetCode password"):
            self.assertIn(words, intro)
        self.assertLess(len(intro), 220)
        limits = block(card, '<details class="more lc-limits" id="lcLimits">', "</details>")
        self.assertIn("<summary>What prepgap asks LeetCode</summary>", limits)
        for words in ("asks LeetCode once for two public things about that username: its solved counts, by topic and by difficulty, "
                      "and its most recent accepted submissions (20 at most)", "never signs in as you", "reads nothing private",
                      "One request each time you press the button, and nothing about your username at any other time.",
                      "keeps one shared copy of LeetCode&rsquo;s public topic names, daily problem and problem titles per topic",
                      "asks for each about once a day, for everyone together. While LeetCode does not answer, it waits longer after each try: at most 8 tries on the first day and 2 a day after that, for all of these lists together.", "It never asks for a problem statement or a solution.",
                      "LeetCode does not document or guarantee",
                      "it can stop working", "you can paste your Skills panel by hand instead", "prepgap is not affiliated with LeetCode"):
            self.assertIn(words, limits)
        # The card no longer says that nothing happens in the background without saying what the server keeps.
        self.assertNotIn("nothing in the background", card)
        # A paste really does ask nothing of LeetCode, and the card says so only about the paste.
        self.assertIn("A paste asks nothing of LeetCode: prepgap reads only the text you put in the box.", card)
        # No claim of a tie to LeetCode, and none that the import is LeetCode's own or sure to work.
        text = re.sub(r"<[^>]+>", " ", card).replace("prepgap is not affiliated with LeetCode", "")
        self.assertNotRegex(text, r"(?i)official|partner|affiliat|guaranteed to|always up to date|real[- ]time|automatic")

    def test_the_landing_page_shows_a_username_first_and_the_paste_as_the_fallback(self):
        page = read("index.html")
        land = page[page.index('<div class="land" id="landing">'):page.index('<div class="pg app" id="appView" hidden>')]
        sentence = "Type your LeetCode username and set a goal. prepgap reads your public solved counts and shows"
        self.assertEqual(page.count('content="' + sentence), 2)             # description and og:description
        # The share picture is the new hero with the example labelled as one, and its text alternative says so.
        self.assertIn('<meta property="og:image:alt" content="prepgap: Find the gap. Beside it, an example goal drawn as a gap map: 209 target problems covered, 139 missing.">', page)
        self.assertNotIn("Find the gap in your prep", page)
        # The hero says it in B's shorter words: a username and a goal, then what the report shows.
        hero = block(land, '<section class="hero" id="top"', "</section>")
        self.assertIn('<h1 id="hero-h" class="statement hero-h">Find the gap.</h1>', hero)
        self.assertIn('<p class="lede">Type your LeetCode username and a goal. prepgap shows which topics are short of target, and what to solve today.</p>', hero)
        self.assertNotIn("Paste your LeetCode Skills panel and set a goal", page)
        self.assertNotIn("Skills panel, pasted", land)
        # The closing fold asks for the username after the sign-in, and the buttons under it do not pretend otherwise.
        self.assertIn('<h2 id="start-h" class="title-xl">Sign in, then type your LeetCode username.</h2>', land)
        # Privacy: what is read, when, what is kept, and that the paste remains.
        priv = block(land, '<section class="fold fold-priv" id="privacy"', "</section>")
        self.assertIn('<h2 id="priv-h" class="statement">Never your LeetCode password.</h2>', priv)
        facts = dict(re.findall(r"<div><dt>([^<]*)</dt><dd>(.*?)</dd></div>", priv))
        self.assertEqual(list(facts), ["Read from LeetCode", "Kept for your account", "Kept for everyone", "Codeforces", "If the import stops"])
        read_ = facts["Read from LeetCode"]
        for said in ("The public solved counts and recent accepted submissions of the username you type",
                     "one request each time you press Import or Refresh from LeetCode, and nothing about your username at any other time",
                     "never signs in as you", "reads nothing private"):
            self.assertIn(said, read_)
        # Dropped on purpose, as the app's own card did: the server does renew the shared lists by itself (below).
        self.assertNotIn("does nothing in the background", land)
        # What the server asks without a click is said next to what it asks on a click.
        for said in ("keeps one shared copy of LeetCode&rsquo;s public topic names, daily problem and problem titles per topic",
                     "renewed about once a day for everyone together, and less often while LeetCode does not answer.", "Never a problem statement or a solution."):
            self.assertIn(said, facts["Kept for everyone"])
        for said in ("LeetCode does not document or guarantee the import or the lists, so they can stop working", "a paste does not depend on the import",
                     "Paste your Skills panel by hand instead"):
            self.assertIn(said, facts["If the import stops"])
        # Everything the account keeps is named (store.USER_TABLES: the Codeforces handle and sync, the picture address too).
        for said in ("every import as a dated snapshot", "your Codeforces handle and its last sync",
                     "your prepgap username and a password hash, or the Google or GitHub account id, name and picture address",
                     "The account menu downloads all of it or deletes the account."):
            self.assertIn(said, facts["Kept for your account"])
        self.assertIn("through its official API, each time you press Sync.", facts["Codeforces"])
        # Still true, and still said.
        self.assertIn("The app never asks for your LeetCode or Codeforces password.", land)
        self.assertIn("Not affiliated with LeetCode or Codeforces.", land)
        # The closing note says what a provider passes as the sign-in dialog does (Google is asked for the email, which is not
        # kept), and is hidden with the providers (landing.css). Targets are called estimates on the landing too.
        self.assertIn('<p class="l-note">Free to use.<span class="l-note-prov"> With Google or GitHub you sign in on their site; prepgap keeps your account id, name and picture address, never a password, and does not store your email.</span></p>', land)
        self.assertIn(".land.no-prov .l-note-prov", read("landing.css"))
        self.assertNotIn("Google and GitHub pass prepgap", land)
        self.assertIn("Targets are estimates you can edit in Your plan.", land)
        self.assertIn("In the report, that colour means nothing else.", land)
        self.assertNotIn("The app uses that one colour for nothing else", land)
        self.assertIn("No statement or editorial is copied.", land)
        # The landing page is static: it asks nobody anything, LeetCode least of all.
        self.assertNotRegex(read("landing.js"), r"\bfetch\(|XMLHttpRequest|leetcode")

    def test_the_documents_state_the_narrow_rule(self):
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        for words in ("## How prepgap uses LeetCode", "### What prepgap asks LeetCode", "#### The import", "#### The shared copies",
                      "### The skills card", "Metadata only: titles, slugs, difficulty, the paid-only flag, tag names,\n  dates.",
                      "**No background work.** There is no timer, job or scheduled fetch.", "an empty list never means \"nothing solved\"",
                      "`PREPGAP_LEETCODE_IMPORT=off` switches all four off",
                      "It never asks for your LeetCode\npassword, never signs in as you, reads nothing private and does nothing in\nthe background.",
                      "LeetCode does not document or guarantee this, so it can stop\nworking; you can paste your Skills panel by hand instead, and a paste does\nnot depend on the import.",
                      "prepgap is not affiliated\nwith LeetCode.", "**The steps appear when an import fails.**", "Only on a button press. No schedule, no background sync, no retry."):
            self.assertIn(words, readme)
        self.assertNotIn("Finding the Skills panel", readme)
        rule = (ROOT / "CONTRIBUTING.md").read_text(encoding="utf-8")
        for words in ("Every request to leetcode.com is in `prepgap/leetcode.py`, and there are\n     four", "sent only when a signed-in user presses the Import\n     or Refresh button",
                      "do\n     not widen one: metadata only, never a problem statement, a hint, a\n     solution, a code snippet or a company tag",
                      "do not ask once per user or per page view\n     for what is the same for everybody",
                      "do not let the browser contact\n     leetcode.com", "never\n     ask for, send or store a LeetCode login, cookie or token",
                      "nothing may try to get round it", "Never copy\n     problem statements or official hints."):
            self.assertIn(words, rule)
        self.assertIn("no request to leetcode.com other than the four in `prepgap/leetcode.py`", (ROOT / ".github" / "PULL_REQUEST_TEMPLATE.md").read_text(encoding="utf-8"))
        self.assertIn("anything beyond the public data it already reads", (ROOT / ".github" / "ISSUE_TEMPLATE" / "feature_request.yml").read_text(encoding="utf-8"))
        self.assertIn("pasting\nyour Skills panel by hand still works", (ROOT / "SUPPORT.md").read_text(encoding="utf-8"))

    def test_deleting_the_account_names_what_the_import_left(self):
        page = read("index.html")
        text = block(page, '<p id="deleteText">', "</p>")
        self.assertIn("every saved import and paste of your LeetCode counts, the LeetCode username of your last import", text)


class NoRequestToLeetCodeTest(unittest.TestCase):
    """prepgap links to leetcode.com and asks it four fixed things, from one module.

    Until the import by username existed this class held "never requests it".
    The rule is now narrower, not gone: prepgap/leetcode.py is the only code
    that names an address to fetch, it names exactly one, and nothing else in
    the project (Python or page script) requests leetcode.com at all.
    tests/test_leetcode.py and tests/test_leetcode_lists.py hold what the
    requests may contain; tests/test_lccache.py holds how seldom the shared
    lists are asked for."""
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

    def test_only_web_py_uses_the_module_and_each_request_has_one_place(self):
        users = [p.name for p in sorted((ROOT / "prepgap").glob("*.py"))
                 if p.name != self.THE_MODULE and re.search(r"\bleetcode\b", re.sub(r"leetcode_\w+|\w+_leetcode", "", "\n".join(
                     line for line in p.read_text(encoding="utf-8").splitlines() if re.match(r"\s*(from|import)\s", line))))]
        self.assertEqual(users, ["web.py"])
        web = (ROOT / "prepgap" / "web.py").read_text(encoding="utf-8")
        # Each of the four requests is made from exactly one line of web.py.
        for fetch in ("fetch_skills", "fetch_daily", "fetch_problems", "fetch_tags"):
            self.assertEqual(len(re.findall(r"leetcode\." + fetch + r"\(", web)), 1, fetch)
        self.assertEqual(sorted(set(re.findall(r"leetcode\.(fetch_\w+)", web))),
                         ["fetch_daily", "fetch_problems", "fetch_skills", "fetch_tags"])
        self.assertNotRegex(web, r"leetcode\._|leetcode\.build_request|leetcode\.URL|leetcode\.QUERY|leetcode\.parse_")
        route = block(web, '@app.post("/api/me/leetcode/import")', "def mark_recent(")
        self.assertIn("leetcode.fetch_skills(", route)
        # The three shared lists are fetched only by the functions handed to the cache, and the cache
        # (which decides WHEN) knows neither the module nor an address.
        for name, fetch in (("tags_item", "fetch_tags"), ("daily_item", "fetch_daily"), ("topic_item", "fetch_problems")):
            self.assertIn("leetcode." + fetch + "(", block(web, f"    def {name}(", "\n\n"), name)
        cache = (ROOT / "prepgap" / "lccache.py").read_text(encoding="utf-8")
        self.assertNotRegex(cache, r"(?m)^\s*(from|import)\s.*(leetcode|urllib|http|socket|requests)")
        self.assertNotIn("leetcode.com", cache)
        # Only the two list routes and the import can reach a fetch: the cache's get() is called from
        # the list routes (and tag_list, which only they call with renew=True).
        self.assertEqual(len(re.findall(r"cache\.get\(", web)), 3)
        self.assertEqual(re.findall(r"tag_list\(renew=True\)", web), ["tag_list(renew=True)"])
        self.assertIn("tag_list(renew=True)", block(web, '@app.get("/api/me/leetcode/problems")', "\n    @app."))
        report = block(web, '@app.get("/api/me/report")', "\n    @app.")
        self.assertNotRegex(report, r"cache\.get\(|renew=True|leetcode\.fetch")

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
                    self.assertRegex(line, r'^const LC_HOME = "https://leetcode\.com/";$|"https://leetcode\.com/tag/" \+ encodeURIComponent\(|^const LC_PROBLEMS = "https://leetcode\.com/problems/";$')
        # The second fixed address is used by one function, which refuses anything but a slug.
        self.assertEqual(js.count("LC_PROBLEMS"), 2)
        self.assertIn('function problemUrl(slug) { return typeof slug === "string" && LC_SLUG.test(slug) ? LC_PROBLEMS + slug + "/" : ""; }', js)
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
        self.assertGreaterEqual(len(results), 29)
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
