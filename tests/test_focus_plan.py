"""Focus and Your plan in the signed-in design: one filled button on Focus, the long reasons behind labelled
folds, and nothing that guards honesty dropped on the way. The page is not executed here; these checks read
the markup, the script and the stylesheet, as the other page tests do."""
import pathlib
import re
import unittest

STATIC = pathlib.Path(__file__).resolve().parent.parent / "prepgap" / "static"


def read(name):
    return (STATIC / name).read_text(encoding="utf-8")


def block(text, start, end):
    i = text.index(start)
    return text[i:text.index(end, i + len(start))]


class FocusTest(unittest.TestCase):
    def setUp(self):
        self.page, self.js, self.css = read("index.html"), read("app.js"), read("app.css")
        self.focus = block(self.page, '<section class="view" id="focus"', '<section class="view" id="practice"')
        self.render = block(self.js, "function renderFocus() {", "\n}")

    def test_the_first_row_holds_the_one_filled_button(self):
        self.assertEqual(self.render.count("btn-primary"), 1)
        self.assertIn('class: "btn btn-sm " + (i ? "btn-quiet" : "btn-primary")', self.render)
        # In a report with skills the page has no other filled button (the empty state has its own, shown instead).
        full = self.focus[self.focus.index("<div data-full>"):]
        self.assertNotIn("btn-primary", full)

    def test_the_short_reason_is_in_view_and_the_long_one_is_behind_a_named_fold(self):
        self.assertIn('el("p", {class: "focus-why"}, fixWhy(f))', self.render)
        self.assertIn('el("summary", null, "Why it ranks here", el("span", {class: "vh"}, ": " + f.topic))', self.render)
        fold = block(self.render, 'el("details", {class: "fold focus-more"}', "why.open =")
        self.assertIn("fixLong(f, missing)", fold)
        self.assertIn("`${r.solved} / ${r.target}`", fold)          # each linked topic keeps its own count
        # A redraw (a status change elsewhere, a refresh) does not close what the person opened.
        self.assertIn("why.open = openWhy.has(f.topic);", self.render)
        self.assertIn("openWhy.clear();", self.js)

    def test_a_topic_that_was_not_listed_says_so_without_opening_anything(self):
        why = block(self.js, "function fixWhy(f) {", "\n}")
        self.assertIn("absent: f.group.filter(r => !r.inPaste && !r.solved).length, where: notIn()", why)

    def test_the_share_says_what_it_is_a_share_of(self):
        self.assertIn('el("span", {class: "vh"}, " of what is missing")', self.render)
        self.assertIn('width(el("i", {class: "tb-f"}), f.share)', self.render)

    def test_what_is_an_estimate_and_how_the_order_is_made_sit_under_both_tabs(self):
        foot = self.focus[self.focus.index('<footer class="fc-foot">'):]
        for panel in ('id="panel-fix"', 'id="panel-all"'):
            self.assertLess(self.focus.index(panel), self.focus.index('<footer class="fc-foot">'))
        self.assertIn("<span data-est-note>Targets are estimates.</span>", foot)
        fold = block(foot, '<details class="fold" id="rankFold">', "</details>")
        self.assertIn("<summary>How this is ranked</summary>", fold)
        for kept in ("its weight (1 to 5) multiplied by the share of its target you have not solved yet",
                     "They are not measured from real interviews at any company or for any role.",
                     "so a gap means under-practised, not failed.",
                     "The counts show problems LeetCode accepted, not which topics you find hard."):
            self.assertIn(kept, fold)

    def test_the_tabs_are_still_tabs(self):
        tabs = block(self.focus, '<div class="seg" role="tablist"', "</div>")
        self.assertEqual(tabs.count('role="tab"'), 2)
        self.assertIn('id="tab-all" aria-controls="panel-all" aria-selected="false" tabindex="-1"', tabs)
        # The chosen tab is told apart by its rule and its weight, not by colour alone.
        chosen = block(self.css, '.app #focus .seg button[aria-selected="true"] {', "}")
        self.assertIn("border-bottom-color: var(--ink);", chosen)
        self.assertIn("font-weight: 600;", chosen)


class PlanTest(unittest.TestCase):
    def setUp(self):
        self.page, self.js, self.css = read("index.html"), read("app.js"), read("app.css")
        self.plan = block(self.page, '<section class="view" id="plan"', "</main>")

    def test_the_figure_beside_the_forms_says_what_it_counts(self):
        now = block(self.plan, '<section class="card plan-now">', "</section>")
        self.assertIn('<p class="pn-fig"><b class="num" id="planCov"></b><span>covered of <span class="num" id="planTot"></span> target problems</span></p>', now)
        self.assertIn('<b class="num" id="planMiss"></b> missing', now)
        self.assertIn("to refresh these figures.", now)            # they follow what is saved, not what is typed
        self.assertIn('fact("At or past target", k.met.length)', self.js)   # the same words as Overview's map

    def test_a_delete_button_is_marked_by_more_than_its_place(self):
        self.assertIn('id="deleteOpen2" class="btn btn-quiet btn-sm danger"', self.plan)
        self.assertIn(".app .btn-quiet.danger { box-shadow: inset 0 0 0 1px var(--danger); }", self.css)

    def test_the_setup_step_being_done_is_marked_by_a_filled_square_and_by_weight(self):
        self.assertIn('.app .setup-steps [aria-current="step"]::before { background: var(--ink); border-color: var(--ink); }', self.css)
        self.assertIn('.app .setup-steps [aria-current="step"] { color: var(--ink); font-weight: 600; }', self.css)
        self.assertIn('$("setupStep1").setAttribute("aria-current", "step")', self.js)

    def test_the_difficulty_boxes_name_the_block_they_fill(self):
        why = block(self.plan, '<p class="help" id="diffWhy">', "</p>")
        self.assertIn("fill the Difficulty block on Overview.", why)
        self.assertIn('<h3 id="h-emh">Difficulty</h3>', self.page)
        self.assertNotIn("three figures", self.page)


class ScopeTest(unittest.TestCase):
    def test_every_rule_of_the_two_screens_is_scoped_to_the_app(self):
        css = read("app.css")
        part = css[css.index("/* ---- Focus: two underlined tabs"):css.index("/* what sits outside the app's own box")]
        for line in part.splitlines():
            line = line.strip()
            if not line or line.startswith(("/*", "@media", "}")):
                continue
            with self.subTest(rule=line[:60]):
                self.assertTrue(line.startswith((".app ", "html.motion .app ")), line[:80])
        self.assertNotIn("--diff-", part)
        self.assertNotRegex(part, r"transition|animation")        # nothing new moves, so reduced motion has nothing to stop

    def test_no_inline_style_was_added(self):
        self.assertNotIn("style=", read("index.html")[read("index.html").index('id="appView"'):])
        self.assertNotRegex(read("app.js"), r"\bstyle:\s")


if __name__ == "__main__":
    unittest.main()
