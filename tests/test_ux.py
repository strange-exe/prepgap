"""Guards for interface behaviour that has no server side to test.

These read the page's own files and check that a fix is still in them. They
cannot prove the page behaves (a browser does that); they stop a later edit
from quietly undoing something that was found broken in a browser once.
Nothing here uses the network.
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


class NavigationTest(unittest.TestCase):
    def setUp(self):
        self.js, self.page = read("app.js"), read("index.html")

    def test_a_chosen_view_is_a_step_the_back_button_returns_from(self):
        # Every view change used replaceState, so Back left the app.
        go = block(self.js, "function go(id, opt = {}) {", "\nconst fromHash")
        self.assertIn("if (opt.push && changed) history.pushState(", go)
        self.assertIn("push: true});", block(self.js, 'ev.target.closest("a[data-go], a[data-anchor]")', "addEventListener(\"hashchange\""))
        # Back itself, the first load and the redirect after the first paste must not add steps.
        self.assertNotIn("push", block(self.js, 'addEventListener("hashchange"', "\n"))
        self.assertEqual(self.js.count("history.pushState("), 1)

    def test_a_session_that_ended_returns_to_the_same_view(self):
        self.assertEqual(self.js.count('"Your session has ended. Sign in again to continue.", true, true)'), 2)
        self.assertIn("resume.user === me.username ? resume.view", self.js)
        # A sign-out or a deleted account must not be resumed.
        self.assertIn('showSignedOut("You are signed out.");', self.js)

    def test_focus_is_never_dropped_after_a_status_change(self):
        # After Undo nothing had focus: the fallback heading could not take it.
        self.assertRegex(self.page, r'id="h-today" tabindex="-1"')
        follow = block(self.js, "function followProblem(slug, status) {", "\n}")
        for target in ('$("undo-" + slug)', "st-pr-${slug}-${status}", '$("row-" + slug)', '$("h-today")'):
            self.assertIn(target, follow)

    def test_the_account_menu_closes_when_focus_moves_to_the_theme_toggle(self):
        line = block(self.js, '$("account").addEventListener("focusout"', "\n")
        self.assertIn('!$("accountBtn").contains(to) && !$("accountMenu").contains(to)', line)

    def test_tab_panels_with_focusable_content_are_not_tab_stops(self):
        for panel in ("panel-fix", "panel-all"):
            tag = re.search(rf'<div id="{panel}"[^>]*>', self.page).group(0)
            self.assertNotIn("tabindex", tag)

    def test_the_empty_overview_has_one_way_into_setup(self):
        # "Update your LeetCode progress" led to step 1, where that form is hidden.
        self.assertIn('<div class="top-a" id="ovActions" data-full>', self.page)


class UnknownTopicTest(unittest.TestCase):
    def setUp(self):
        self.js, self.page = read("app.js"), read("index.html")

    def test_the_goal_form_asks_before_saving_an_unknown_topic(self):
        self.assertIn("keep_unknown: [...keptTopics]", self.js)
        save = block(self.js, 'onSubmit("goalForm"', "\n});")
        # Nothing saved: no report refresh and no "Goal saved." for that reply.
        self.assertLess(save.index("if (r.saved === false)"), save.index("await loadReport("))
        self.assertIn('<div id="topicCheck" class="topic-check"></div>', self.page)
        # Another account on the same computer starts with nothing confirmed.
        self.assertIn("keptTopics.clear();", block(self.js, "function resetApp() {", "\n}"))

    def test_a_typed_topic_is_marked_and_gets_no_leetcode_link(self):
        self.assertIn("r.custom ? el(\"span\", null, r.topic, \" \", customTag())", self.js)
        self.assertIn("g.custom ? null : ext(t.topic_url", self.js)


class ExportTest(unittest.TestCase):
    def test_download_sits_next_to_delete_in_both_account_places(self):
        page, js = read("index.html"), read("app.js")
        menu = block(page, '<div class="menu" id="accountMenu"', "</div>")
        card = block(page, '<section class="card acct"', "</section>")
        for where in (menu, card):
            self.assertLess(where.index("Download your data"), where.index("Delete account"))
        # Asked for through the page's request layer (an ended session then leads to the sign-in
        # form), and handed over as a file built in memory: no link to an address is left behind.
        self.assertIn('await api("/api/me/export")', js)
        self.assertNotIn('href="/api/me/export"', page)
        self.assertIn("To keep a copy first", block(page, '<dialog id="deleteDialog"', "</dialog>"))


class FeedbackTest(unittest.TestCase):
    def setUp(self):
        self.js, self.page, self.css = read("app.js"), read("index.html"), read("app.css")

    def test_the_toast_takes_no_tap_meant_for_the_page_and_can_be_dismissed(self):
        # It sat over the status buttons of the last row on a phone and swallowed the tap.
        rule = block(self.css, ".toast { position: fixed;", "}")
        self.assertIn("pointer-events: none", rule)
        self.assertIn("pointer-events: auto", block(self.css, ".toast-b, .toast-x {", "}"))
        self.assertIn('<div id="toast" class="toast" role="status" aria-live="polite"></div>', self.page)
        self.assertIn('"aria-label": "Dismiss this message"', self.js)
        self.assertIn(':hover, :focus-within', block(self.js, "function toast(", "\n}"))   # it does not vanish under the pointer

    def test_marking_solved_offers_undo_and_says_once_that_coverage_does_not_move(self):
        body = block(self.js, "async function setStatus(", "\n}")
        self.assertIn('label: "Undo"', body)
        self.assertIn("Coverage changes when you import or paste your LeetCode skills again.", body)
        self.assertIn("saidCoverage = false", block(self.js, "function resetApp(", "\n}"))

    def test_a_second_status_choice_waits_for_the_first(self):
        self.assertIn('"aria-busy"', block(self.js, "function statusSeg(", "\n}"))

    def test_the_overview_marks_example_data_and_an_old_paste(self):
        self.assertIn('id="ovNote" hidden', self.page)
        self.assertIn("rep.example_data", self.js)
        self.assertIn("const STALE_DAYS = 14;", self.js)
        self.assertIn("This is the example data, not your own counts.", self.js)

    def test_a_figure_without_a_number_links_to_the_boxes_that_fill_it(self):
        # Overview had two figures that could be empty, each with an "Add your counts" link. The only figure left
        # that needs the three counts is the Difficulty block, and its empty state says where they are typed.
        empty = self.js[self.js.index('} else $("emhBody").replaceChildren('):self.js.index("// Solved outside your goal")]
        self.assertIn("No difficulty counts saved.", empty)
        self.assertIn('el("a", {href: "#plan", "data-go": "plan", "data-anchor": "easy"}, "Your plan")', empty)
        self.assertNotIn("addCounts", self.js)
        self.assertIn('target.matches("[tabindex], input, textarea, select")', self.js)

    def test_setup_counts_two_steps_and_shows_two(self):
        steps = block(self.page, 'id="setupSteps"', "</ol>")
        self.assertEqual(steps.count("<li"), 2)
        self.assertIn("Step ${setupStep} of 2", self.js)

    def test_practice_names_one_problem_for_today(self):
        self.assertNotIn("Today's problems", block(self.page, '<section class="view" id="practice"', '<section class="view" id="plan"'))
        self.assertNotIn("Each title opens the problem on LeetCode", self.page)


class SmallScreenTest(unittest.TestCase):
    def setUp(self):
        self.css, self.page, self.land = read("app.css"), read("index.html"), read("landing.css")

    def test_sign_in_is_in_the_landing_bar_at_every_width(self):
        self.assertIn('<a class="lnav-open" href="#start" data-auth="login">Sign in</a>', self.page)
        self.assertNotIn(".lnav-open { display: none; }", self.land)   # it was hidden below 430px and from 735 to 1068px

    def test_the_account_button_is_not_hidden_on_a_phone(self):
        self.assertNotIn(".side-acct, .menu { display: none; }", self.css)
        phone = block(self.css, "@media (max-width: 734px) {\n  .app .shell > .side {", "\n}")
        # The Account slot shows the avatar and a visible label; the name and role stay in the button's name, clipped
        # (never display: none, which would leave the button without a name).
        self.assertIn(".app .side-foot .side-acct .avatar { width: 20px; height: 20px;", phone)
        self.assertIn(".app .side-foot .side-acct .side-user { display: block; position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%); white-space: nowrap; }", phone)
        self.assertNotRegex(phone, r"\.side-user[^{]*\{[^}]*display: none")
        self.assertIn('<span class="acct-l" aria-hidden="true">Account</span>', self.page)

    def test_the_plan_lists_its_sections_below_desktop_width_and_names_the_account(self):
        nav = block(self.page, '<nav class="plan-steps"', "</nav>")
        self.assertIn('data-anchor="plan-account"', nav)
        self.assertIn('<span class="anchor" id="plan-account"></span>', self.page)
        self.assertNotIn(".plan-steps { display: none; }\n", self.css.replace(".plan.is-setup .plan-steps { display: none; }\n", ""))

    def test_first_run_does_not_show_the_account_card(self):
        self.assertIn(".plan.is-setup .acct { display: none; }", self.css)

    def test_a_text_field_has_an_edge_that_can_be_seen_in_both_themes(self):
        tokens = read("tokens.css")
        self.assertEqual(tokens.count("--ctl-line:"), 4)   # dark and light, for the landing page and again for the signed-in app
        self.assertIn("border: 1px solid var(--ctl-line);", block(read("ui.css"), ".input, .select, .area {", "}"))

    def test_small_links_are_tall_enough_to_tap(self):
        self.assertIn(".tbl tbody th a, .so-foot a { display: inline-block; padding: 4px 0; }", self.css)

    def test_the_bar_axis_follows_small_targets(self):
        # With a floor of 50, a goal whose largest target is 12 drew every bar a quarter long.
        self.assertIn("const axisFor = rows => Math.max(10, 10 *", read("app.js"))


class TargetRowFeedbackTest(unittest.TestCase):
    """What happens to one target is said in its own row. Found in a browser: the two message slots sit
    under a list of some twenty rows, so an error for the first row was 1300 px below the screen."""

    def setUp(self):
        self.js, self.page, self.css = read("app.js"), read("index.html"), read("app.css")

    def test_each_row_has_its_own_line_tied_to_its_box(self):
        rows = block(self.js, "function renderTargets() {", "\n}")
        self.assertIn('el("span", {class: "tg-fb", id: `tgt-f-${i}`})', rows)
        self.assertIn('"aria-describedby": `tgt-d-${i} tgt-f-${i} targetsHow`', rows)
        note = block(self.js, "function rowNote(box, text, kind) {", "\n}")
        self.assertIn('box.setAttribute("aria-invalid", "true")', note)
        self.assertIn("scrollIntoView", note)                    # the line appears under the box: not behind the tab bar
        # The card's live slots still speak the words (role=status / role=alert), without showing them twice.
        self.assertIn('id="targetsMsg" class="msg" role="status"', self.page)
        self.assertIn('id="targetsErr" class="err" role="alert"', self.page)
        self.assertIn('$("targetsMsg").classList.add("vh")', note)
        self.assertIn('$("targetsErr").classList.add("vh")', note)
        self.assertIn('grid-template-areas: "n i r" "d i r" "f f f";', self.css)
        for rule in (".tgts .tg-fb.is-err { color: var(--danger);", ".tgts .tg-fb.is-ok { color: var(--ok);", ".tgts .tg-fb:empty { display: none; }"):
            self.assertIn(rule, self.css)

    def test_every_outcome_of_a_row_is_written_in_the_row(self):
        send = block(self.js, "function sendTarget(box, target) {", "\n}")
        commit = block(self.js, "function commitTarget(box) {", "\n}")
        self.assertIn('rowNote(box, text, "err")', send)
        self.assertIn('"ok");', send)
        self.assertIn("rowNote(box, WAKING_FORM)", send)
        self.assertIn('"err");', commit)
        for body in (send, commit):
            self.assertNotIn('setErr("targetsErr"', body)
            self.assertNotIn('setMsg("targetsMsg"', body)

    def test_saving_one_row_does_not_wipe_another_rows_unsaved_number(self):
        # sendTarget used to clear aria-invalid on EVERY box; the refresh that follows a save then overwrote
        # the box whose save had failed, right after the page said "Your entries are still here".
        send = block(self.js, "function sendTarget(box, target) {", "\n}")
        self.assertNotIn('querySelectorAll("[aria-invalid]")', send)
        self.assertIn("clearNotes(); rowNote(box, \"\");", send)
        clear = block(self.js, "function clearNotes(all) {", "\n}")
        self.assertIn('all ? ".tg-fb" : ".tg-fb:not(.is-err)"', clear)
        self.assertIn('if (all) for (const b of $("targets").querySelectorAll("[aria-invalid]"))', clear)
        self.assertIn('box.hasAttribute("aria-invalid")', block(self.js, "function renderTargets() {", "\n}"))
        self.assertIn("clearNotes(true);", block(self.js, '$("targetsReset").addEventListener("click"', "\n});"))

    def test_enter_tries_a_failed_save_again_and_sends_it_once(self):
        # The number in a failed box has not changed, so the browser fires no `change` for Enter.
        keys = block(self.js, '$("targets").addEventListener("keydown"', "\n});")
        self.assertIn('ev.key === "Enter" && ev.target.matches("input[aria-invalid]")', keys)
        commit = block(self.js, "function commitTarget(box) {", "\n}")
        self.assertIn("if (box.dataset.sending === raw) return;", commit)
        self.assertIn("delete box.dataset.sending;", block(self.js, "function sendTarget(box, target) {", "\n}"))


class KeyboardOnAPhoneTest(unittest.TestCase):
    def setUp(self):
        self.js, self.page, self.css = read("app.js"), read("index.html"), read("app.css")
        self.phone = block(self.css, "/* phone: the sidebar becomes a bottom tab bar */", "\n}")

    def test_a_focused_control_stops_above_the_tab_bar(self):
        # WCAG 2.4.11: Tab scrolled the next field to the bottom edge, exactly under the fixed bar.
        self.assertIn(".shell > .side { position: fixed;", self.phone)
        self.assertIn("html { scroll-padding-bottom: calc(84px + env(safe-area-inset-bottom)); }", self.phone)

    def test_tab_order_is_the_order_on_screen(self):
        # Fix first and Today's problem were once moved above the coverage card with `order` only, so focus
        # went to the bottom of the coverage card and then jumped back up. The markup is in the order a phone
        # shows it, and the columns of a wide screen keep that order: left column, gap map, then the band below.
        ov = block(self.page, '<div class="ov" data-full>', "<!-- ---- Focus ---- -->")
        order = [ov.index(mark) for mark in ('id="ovNote"', 'class="ov-left"', 'class="ov-fig"', 'class="plate t-flip ov-today"', 'class="ov-fix"', 'class="ov-map',
                                             'id="trendCard"', 'class="ov-mix"', 'class="ov-foot"')]
        self.assertEqual(order, sorted(order))
        # No rule of the Overview moves a box out of that order.
        for sel, body in re.findall(r"([^{}]+)\{([^{}]*)\}", re.sub(r"/\*.*?\*/", "", self.css, flags=re.S)):
            if re.search(r"\.ov\b|\.ov-", sel):
                with self.subTest(rule=sel.strip()[:60]):
                    self.assertNotRegex(body, r"(?<![a-z-])order:|grid-auto-flow: dense")

    def test_a_failed_status_change_keeps_the_keyboard_on_the_problem(self):
        body = block(self.js, "async function setStatus(", "\n}")
        failed = body[body.index("} catch (e) {"):]
        self.assertIn("redraw();", failed)
        self.assertIn("followProblem(p.slug, was);", failed)
        self.assertLess(failed.index("redraw();"), failed.index("followProblem(p.slug, was);"))

    def test_a_message_does_not_cover_the_open_account_menu(self):
        # The toast has pointer-events: none, so a tap on it reached the hidden Sign out or Delete account under it.
        rule = "body:has(#accountMenu:not([hidden])) .toast { top: calc(12px + env(safe-area-inset-top)); bottom: auto; }"
        self.assertIn(rule, block(self.css, "@media (max-width: 1180px) {\n  .skel-grid", "\n}"))

    def test_tab_labels_and_lock_notes_do_not_break_badly_at_320(self):
        bar = block(self.css, "@media (max-width: 734px) {\n  .app .shell > .side {", "\n}")
        self.assertIn("font-size: var(--t-label); white-space: nowrap; }", block(bar, ".app .side-nav a b {", "\n"))
        self.assertIn(".app .side-nav a b, .app .acct-l { font-stretch: 87.5%; }", self.css)   # 13 px still fits five slots at 320
        self.assertIn("`opens after hint\\u00A0${i}`", self.js)

    def test_an_offline_error_is_corrected_when_the_connection_returns(self):
        back = block(self.js, 'addEventListener("online", () => {', "\n});")
        self.assertIn('document.querySelectorAll(".err, .tg-fb")', back)
        self.assertIn("slot.textContent === window.prepgapNet.TEXT.offline", back)
        self.assertIn('const BACK_ONLINE = "You are connected again. Your entries are still here; save again.";', self.js)
        self.assertIn("TEXT, UNSURE}", read("net.js"))


class SideRailTest(unittest.TestCase):
    """The side rail: each page with its question and one figure from the report (tests/nav_harness.js runs the figures)."""

    def setUp(self):
        self.js, self.page, self.css = read("app.js"), read("index.html"), read("app.css")
        self.nav = block(self.page, '<nav class="side" aria-label="Pages">', "</nav>")

    def test_four_pages_each_with_its_question_and_a_place_for_its_figure(self):
        links = re.findall(r'<a href="#(\w+)" data-go="\1"><span class="nv-t"><b>([^<]+)</b><small>([^<]+)</small></span><span class="nv-c" id="navCt-\1" hidden></span></a>', self.nav)
        self.assertEqual(links, [("overview", "Overview", "Where do I stand?"), ("focus", "Focus", "What should I fix first?"),
                                 ("practice", "Practice", "What do I solve today?"), ("plan", "Your plan", "Goal, skills, targets")])
        # The questions are visible on a wide screen: no desktop rule hides them.
        desktop = self.css[self.css.index("/* The side rail is an index of the four pages"):self.css.index("@media (hover: hover) and (pointer: fine) {\n  .app .btn-primary:hover")]
        self.assertIn(".app .side-nav a small { grid-column: 2 / 4; grid-row: 2; display: block;", desktop)
        self.assertNotRegex(desktop, r"side-nav a small[^{]*\{[^}]*display: none")
        # The current page does not repeat its own figure.
        self.assertIn('.app .side-nav a[aria-current="page"] .nv-c { display: none; }', desktop)

    def test_the_account_button_names_its_menu_and_the_sheet_has_the_theme(self):
        self.assertIn('<button class="side-acct" id="accountBtn" type="button" aria-expanded="false" aria-controls="accountMenu">', self.nav)
        menu = block(self.nav, '<div class="menu" id="accountMenu" hidden>', "</div>")
        # One button whose text is its name and aria-pressed its state; the On/Off beside it is not read twice.
        self.assertRegex(menu, r'<button class="menu-item menu-theme" type="button" data-theme-toggle aria-pressed="true">.*Dark theme<span class="menu-state" aria-hidden="true">On</span></button>')
        self.assertNotIn("aria-label", block(menu, "menu-theme", "</button>"))
        self.assertIn('for (const s of document.querySelectorAll(".menu-state")) s.textContent = isDark() ? "On" : "Off";', block(self.js, "function paintTheme() {", "\n}"))
        # The menu follows its button, so Tab goes from the button into the open menu, then to the theme toggle.
        self.assertLess(self.nav.index('id="accountBtn"'), self.nav.index('id="accountMenu"'))
        self.assertLess(self.nav.index('id="accountMenu"'), self.nav.index('class="icon-btn acct-theme"'))

    def test_every_phone_slot_is_60_px_and_labelled_at_13_px(self):
        bar = block(self.css, "@media (max-width: 734px) {\n  .app .shell > .side {", "\n}")
        self.assertIn("grid-template-columns: repeat(5, minmax(0, 1fr)); padding: 0 4px env(safe-area-inset-bottom);", bar)
        for sel in (".app .side-nav a {", ".app .side-foot .side-acct {"):
            self.assertIn("min-height: 60px;", block(bar, sel, "}"))
        self.assertIn(".app .acct-l { display: block; font-size: var(--t-label);", bar)
        self.assertIn(".app .menu { position: fixed; left: 8px; right: 8px; bottom: calc(68px + env(safe-area-inset-bottom));", bar)

    def test_the_figures_are_written_as_text_and_emptied_for_the_next_account(self):
        paint = block(self.js, "function paintNav() {", "\n}")
        self.assertNotRegex(paint, r"innerHTML|insertAdjacentHTML")
        self.assertIn('histState === "ready" ? hist : null', paint)        # a history still loading or failed says nothing
        self.assertIn("box.hidden = true;", paint)
        self.assertIn("paintNav();", block(self.js, "function redraw(keep) {", 'if (state !== "ready") return;'))
        self.assertIn("paintNav();", block(self.js, "function paintHistory() {", "if (!hasReport()) return;"))
        self.assertIn("paintNav();", block(self.js, "function resetApp() {", "\n}"))
        # The signal colour is a mark beside the figure, never the colour of text.
        self.assertIn(".app .side-nav .nv-sig { flex: none; width: 8px; height: 8px; border-radius: var(--r-mark); background: var(--signal); }", self.css)

    def test_node_is_present_where_it_must_be(self):
        if os.environ.get("CI"):
            self.assertIsNotNone(NODE, "node is not installed, so the rail's figures were not tested")

    @unittest.skipUnless(NODE, "node is not installed")
    def test_the_figures_follow_the_report_and_the_history(self):
        done = subprocess.run([NODE, str(pathlib.Path(__file__).parent / "nav_harness.js")], capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        results = json.loads(done.stdout)
        self.assertGreaterEqual(len(results), 11)
        for case in results:
            with self.subTest(case["name"]):
                self.assertTrue(case["ok"], case.get("error"))


if __name__ == "__main__":
    unittest.main()
