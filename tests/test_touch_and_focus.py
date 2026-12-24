"""Keyboard focus and press targets of the signed-in app that a review found wanting.

The page is not run here: these guard the lines of app.js and app.css that the browser checks were made against
(the skip link, where focus goes after an Undo, 44 px targets on a phone, and what each screen draws once).
"""
import pathlib
import unittest

STATIC = pathlib.Path(__file__).resolve().parent.parent / "prepgap" / "static"


def read(name: str) -> str:
    return (STATIC / name).read_text(encoding="utf-8")


def block(text: str, start: str, end: str) -> str:
    """The part of `text` from `start` up to the next `end`."""
    i = text.index(start)
    return text[i:text.index(end, i + len(start))]


class SkipLinkTest(unittest.TestCase):
    def setUp(self):
        self.js = read("app.js")

    def test_the_skip_link_keeps_the_view_it_was_pressed_on(self):
        # Its address is "#main". Followed as a link it replaced "#practice", and the hashchange handler then read
        # "no view" and showed Overview. In the app it moves focus and leaves the address and the history alone.
        press = block(self.js, '$("skip").addEventListener("click", ev => {', "\n});")
        self.assertIn("if (!me) return;", press)                             # the landing page's skip link is the browser's
        self.assertLess(press.index("if (!me) return;"), press.index("ev.preventDefault();"))
        self.assertIn('$("main").focus({preventScroll: true});', press)
        for never in ("location", "history", "go("):
            self.assertNotIn(never, press)
        self.assertIn('$("skip").href = name === "app" ? "#main" : "#landMain";', self.js)


class FocusAfterUndoTest(unittest.TestCase):
    def test_an_undone_problem_that_leaves_the_page_keeps_focus_where_the_person_was(self):
        js, page = read("app.js"), read("index.html")
        follow = block(js, "function followProblem(slug, status) {", "\n}")
        # Not the heading of the first block, off screen on a phone and without a scroll.
        self.assertIn('(status !== "solved" && $("h-solved").offsetParent !== null ? $("h-solved") : null)', follow)
        self.assertIn('<h3 class="card-t" id="h-solved" tabindex="-1">Solved here</h3>', page)
        # The last resort is brought into view before it takes focus: a focused element is never left off screen.
        last = follow[follow.index("if (to) { to.focus(); return; }"):]
        self.assertLess(last.index('$("h-today").scrollIntoView('), last.index('$("h-today").focus({preventScroll: true})'))


class PhoneTargetsTest(unittest.TestCase):
    def setUp(self):
        self.css = read("app.css")

    def test_account_menu_plan_link_and_status_radios_are_44_px_on_a_phone(self):
        phone = self.css[self.css.index("@media (max-width: 734px) {\n  .app .shell > .side {"):]
        phone = phone[:phone.index("\n}\n")]
        self.assertIn(".app .menu-item { min-height: 48px; }", phone)   # the account sheet
        self.assertIn(".app .plan a.card-a { min-height: 44px; }", phone)
        practice = self.css[self.css.index("@media (max-width: 734px) {\n  .app .pr {"):]
        practice = practice[:practice.index("\n}\n")]
        # The label is 40 px inside a 44 px frame; the radio that takes the press reaches over the frame's 2 px.
        self.assertIn(".app .pr .seg-r input { inset: -2px 0; }", practice)

    def test_the_delete_dialog_gets_44_px_controls_without_touching_the_sign_in_forms(self):
        self.assertIn("@media (max-width: 734px) { html.in-app .dialog .input, html.in-app .dialog .pw-toggle { min-height: 44px; } }", self.css)
        # The unscoped rule is the landing page's too and stays as it was.
        self.assertIn(".pw-toggle { position: absolute; right: 6px; top: 50%; transform: translateY(-50%); min-height: 28px;", self.css)

    def test_a_queue_heading_has_one_shape_on_a_narrow_screen(self):
        narrow = block(self.css, "@media (max-width: 560px) {\n  .app .pq-g,", "\n}")
        self.assertIn("display: grid; grid-template-columns: minmax(0, 1fr) auto;", narrow)


class OneOfEachTest(unittest.TestCase):
    def setUp(self):
        self.js, self.css = read("app.js"), read("app.css")

    def test_your_plan_has_one_filled_button_after_setup(self):
        plan = block(self.js, "function renderPlan() {", "\n}")
        self.assertIn('$("saveProfile").classList.toggle("btn-primary", !has); $("saveProfile").classList.toggle("btn-quiet", has);', plan)

    def test_your_plan_draws_the_bar_of_the_overview_scale_without_the_split_by_topic(self):
        self.assertIn(".app .plan-now .meter .m-miss { display: none; }", self.css)

    def test_the_targets_end_on_the_rule_while_no_reset_is_shown(self):
        self.assertIn('.app .tgts:not(:has(.btn:not([hidden]))) li { grid-template-columns: minmax(0, 1fr) 72px; grid-template-areas: "n i" "d i" "f f"; }', self.css)

    def test_the_squares_of_the_map_stand_in_fives(self):
        paint = block(self.js, "function paintHistory() {", "\n}")
        self.assertIn('if (i % 5 === 0) squares.push(el("span", {class: "c5"}));', paint)
        self.assertIn(".app .cells .c5 { display: inline-flex; flex: none; gap: var(--cell-gap); }", self.css)

    def test_focus_runs_to_the_same_edge_as_the_other_screens(self):
        self.assertNotIn(".app #focus > * { max-width:", self.css)
        self.assertNotRegex(block(self.css, "@media (max-width: 960px) {\n  .app .focus-item", "\n}"), r"focus-side \{[^}]*max-width")
        self.assertIn(".app .focus-ct .focus-sh, .app .focus-ct .focus-sh span { font-size: var(--t-label); }", self.css)


if __name__ == "__main__":
    unittest.main()
