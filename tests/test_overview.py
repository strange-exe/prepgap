"""Overview: the figure, the 0-to-target scale, the gap map, the "Since" split and what is folded away.

The numbers behind the pictures are pure functions in app.js and run under node (tests/map_harness.js). The rest of
this file reads the page and the script as text: the page is not executed here. What it guards is honesty (a mark is
drawn only from data that is about the numbers on screen; what was folded is still there to open), the text
alternative of every picture, and the order a keyboard meets things in.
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
    i = text.index(start)
    return text[i:text.index(end, i + len(start))]


class MapNumbersTest(unittest.TestCase):
    """mapUnit, mapCells, mapGroups, scaleRuns, sinceSplit in app.js, run under node."""

    def test_node_is_present_where_it_must_be(self):
        if os.environ.get("CI"):
            self.assertIsNotNone(NODE, "node is not installed, so the gap map's numbers were not tested")

    @unittest.skipUnless(NODE, "node is not installed")
    def test_the_map_the_scale_and_the_split_keep_their_rules(self):
        done = subprocess.run([NODE, str(pathlib.Path(__file__).parent / "map_harness.js")], capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        results = json.loads(done.stdout)
        self.assertGreaterEqual(len(results), 16)
        for case in results:
            with self.subTest(case["name"]):
                self.assertTrue(case["ok"], case.get("error"))

    def test_the_page_draws_what_the_tested_functions_return(self):
        paint = block(read("app.js"), "function paintHistory() {", "\n}")
        for call in ("scaleRuns(covered, total, fits ? hist : null)", "mapUnit(Math.max(0, ...rows.map(r => r.target)))", "mapGroups(rows, imported)",
                     "histFits(hist, covered, total)", "mapCells(r.target, r.solved, unit,", "scaleStep(Math.max(1, total))"):
            with self.subTest(call=call):
                self.assertIn(call, paint)
        self.assertIn("const split = sinceSplit(c)", block(read("app.js"), "function renderTrend(", "\n}"))


class OverviewPageTest(unittest.TestCase):
    def setUp(self):
        self.page, self.js, self.css = read("index.html"), read("app.js"), read("app.css")
        self.ov = block(self.page, '<div class="ov" data-full>', "<!-- ---- Focus ---- -->")
        self.paint = block(self.js, "function paintHistory() {", "\n}")
        self.render = block(self.js, "function renderOverview() {", "\n}")

    def test_the_figure_and_its_scale_say_their_numbers_in_words(self):
        self.assertIn('<h3 class="cov-h" id="h-cov"><span class="cov-pct" id="covPct"></span><span class="cov-l">of target covered</span></h3>', self.ov)
        self.assertIn('<p class="sc-top" id="covScaleTop"><b class="num" id="covN"></b> of <span class="num" id="totN"></span> target problems</p>', self.ov)
        # The scale is a picture: its name is the count above it and the line under it, which hold every number it draws.
        self.assertIn('<div class="sc" id="covScale" role="img" aria-labelledby="covScaleTop covScaleCap"></div>', self.ov)
        self.assertIn("` since ${since}, from ${first.covered}`", self.paint)
        self.assertIn("share(covered, total)", self.render)                 # never 100% while something is missing, never a division by 0
        # The end of the scale is a target, and targets are estimates: all of them, some of them, or none once every
        # topic carries the person's own number. The line agrees with "Targets are estimates, except the N you set".
        self.assertIn("own >= N ? String(total) : own > 0 ? `${total}, part estimate` : `${total}, an estimate`", self.render)

    def test_one_saved_day_is_a_first_reading_and_not_a_change(self):
        # One reading is kept per UTC day, so a second import on the same day shows no change: the line says "a later day".
        self.assertIn('`First reading, ${dayLabel(last.day)}. A change shows once you ${lcInfo().enabled ? "import" : "paste"} on a later day.`', self.paint)
        self.assertNotIn("after your next", self.paint)
        trend = block(self.js, "function renderTrend(", "\n}")
        self.assertIn("card.hidden = one;", trend)                          # no "Since" block is drawn from one day
        self.assertIn('$("ovBand").classList.toggle("is-one", one);', trend)
        self.assertIn(".app .ov-band.is-one {", self.css)

    def test_marks_from_the_history_are_drawn_only_when_it_is_about_the_report_on_screen(self):
        # The history arrives after the report. An older reply is kept while the next one is awaited, but its
        # marks are used only if it speaks of the same target and the same covered count.
        self.assertIn("fits = ready && histFits(hist, covered, total)", self.paint)
        self.assertIn("c = fits ? hist.change : null", self.paint)
        self.assertIn("m && m.last === r.solved && m.target === r.target ? m.closed : 0", self.paint)
        load = block(self.js, "async function loadHistory() {", "\n}")
        self.assertEqual(self.js.count('api("/api/me/history")'), 1)
        self.assertEqual(load.count("paintHistory();"), 2)                  # once with what is in hand, once with the reply
        self.assertNotIn("scrollTo", self.paint)
        self.assertIn("back.focus({preventScroll: true})", self.paint)      # a redraw gives the keyboard back where it was

    def test_the_gap_map_is_a_table_that_reads_without_its_squares(self):
        self.assertIn('<section class="ov-map" aria-labelledby="finding">', self.ov)
        self.assertIn('<table class="mx" id="covGrid"></table>', self.ov)
        self.assertIn('el("caption", {class: "vh", id: "covCap"}, covCaption({covered, total,', self.paint)
        self.assertIn('el("th", {colspan: "3", scope: "rowgroup"}', self.paint)
        self.assertIn('el("th", {scope: "row"}, el("span", {title: r.topic}, r.topic))', self.paint)
        self.assertIn('"aria-hidden": "true"}, ...squares)', self.paint)    # the squares are the picture; the count beside them is the text
        self.assertIn('r.solved ? el("b", null, String(r.solved)) : "0", ` / ${r.target}`', self.paint)
        self.assertIn("`, ${cells.added} of the covered ones since ${since}`", self.paint)   # what the signal colour says, for a screen reader
        # A topic that was not in the counts is not shown as measured at 0: its own group, and dashed squares.
        self.assertIn('"cells" + (r.inPaste ? "" : " is-absent")', self.paint)
        self.assertIn(".app .cells.is-absent i { border-style: dashed; }", self.css)

    def test_large_targets_are_scaled_and_the_page_says_so(self):
        self.assertIn("`One square = ${unit} target problems, filled when all ${unit} are covered. The exact counts are in the right-hand column.`", self.paint)
        self.assertIn('unit === 1 ? "target problem" : `${unit} target problems`', self.paint)
        self.assertIn('changed; their new squares are not marked.`', self.paint)   # the history names at most 30 topics that moved

    def test_the_signal_colour_only_marks_what_was_added_and_always_has_words_beside_it(self):
        self.assertIn('marked ? key(" k-n", `added since ${since}`) : null', self.paint)
        # Five rules use it: a new square of the map (and its key), the scale's run, the split's first part, the logo
        # mark, and the mark beside the rail's "+N since" (shown only when Overview draws its own run, nav_harness.js).
        self.assertEqual(sum("var(--signal)" in line for line in self.css.splitlines()), 5)
        for rule in (".app .side-nav .nv-sig { flex: none; width: 8px; height: 8px; border-radius: var(--r-mark); background: var(--signal); }",
                     ".app .cells i.n, .app .k.k-n { background: var(--signal); border-color: var(--signal); }", ".app .sc-b { min-width: 3px; background: var(--signal); }",
                     ".app .sp-a { background: var(--signal); }"):
            self.assertIn(rule, self.css)
        trend = block(self.js, "function renderTrend(", "\n}")
        self.assertIn('" filled a gap"', trend)
        self.assertIn('" past target"', trend)
        self.assertIn('" outside this goal"', trend)
        # The picture's name holds all three parts, and the sentence above it names the unit and the same total.
        self.assertIn('role: "img", "aria-label": `${plural(split.gap, "topic count", "topic counts")} filled a gap, ${split.past} went to topics already past target and ${split.off} to topics outside this goal.`', trend)
        self.assertIn('`Of ${plural(split.all, "topic count", "topic counts")} added, `, el("b", {class: "num"}, pct(split[split.lead], split.all) + "%"), tail)', trend)
        self.assertIn('split.off ? width(el("i", {class: "sp-c"}), split.c) : null', trend)
        self.assertIn(".app .sp-c { border: 1px solid var(--edge); }", self.css)   # outside the goal is an outline, not a new colour
        self.assertIn('"One problem can count for several topics."', trend)  # said with or without the difficulty totals
        self.assertIn(".app .sp { display: flex; gap: 2px;", self.css)      # the parts are also apart, not told by colour alone
        # Where the line under the scale is already the whole sentence, the block does not repeat it.
        self.assertIn("renderTrend(fits, c, words, !!c && !runs.signal);", self.paint)
        self.assertIn('...(said ? [words.rest] : [el("b", null, words.say), " " + words.rest])', trend)

    def test_fix_first_says_what_each_bar_is_a_share_of(self):
        self.assertIn("$(\"fixNote\").textContent = fix.length ? `Bars: share of all ${missing} missing.` : \"\";", self.render)
        self.assertIn('el("span", {class: "ff-p"}, el("span", {class: "num"}, pct(f.miss, missing) + "%"), el("span", {class: "vh"}, " of what is missing"))', self.render)
        self.assertIn('el("span", {class: "ff-bar", "aria-hidden": "true"}, width(el("i"), f.share))', self.render)
        self.assertIn("var(--edge)", block(self.css, ".app .ff-bar {", "}"))   # the empty part of a bar has an edge that can be seen

    def test_todays_problem_is_one_plate_that_leads_to_practice(self):
        self.assertEqual(self.ov.count('class="plate'), 1)
        self.assertIn('<section class="plate t-flip ov-today" aria-labelledby="h-todayOv">', self.ov)
        self.assertIn('ext(lead.p.url, {class: "btn btn-primary"}, "Open on LeetCode", ico("ext"))', self.render)
        self.assertIn('el("a", {class: "btn btn-quiet", href: "#practice", "data-go": "practice", "data-anchor": "h-today"}, "Hints and status")', self.render)
        self.assertIn('open.tagName === "A" ? open : null', self.render)    # an address that is not https is never made a button
        self.assertNotIn("ladder(", self.render)                            # hints are opened on Practice, in one place
        self.assertNotRegex(self.js, r'ladder\([^)]*"ov"\)')
        for sentence in ("prepgap has no problem listed for your first topic yet.", "Every target in this goal is met, so no problem is picked."):
            self.assertIn(sentence, self.render)

    def test_what_must_be_read_first_stays_on_the_page(self):
        # "What stands out" moved into a fold. An item marked Important, and the warning that there is little data
        # to go on, are not folded: they stand under the map. The note on the difficulty split stands with the split.
        # They carry the name "What stands out" in sight: Practice and Focus point at it by that name.
        self.assertIn('<h4 class="so-top-h" id="h-soTop" hidden>What stands out</h4>\n        <ul class="so-list so-top" id="insightsTop" aria-labelledby="h-soTop" hidden></ul>', self.ov)
        self.assertIn('$("h-soTop").hidden = !first.length;', self.render)
        self.assertLess(self.ov.index('id="insightsTop"'), self.ov.index('<details class="fold" id="scoreFold">'))
        self.assertIn('const first = rep.insights.filter(i => i.severity === "high" || i.kind === "thin-data")', self.render)
        self.assertIn('$("insightsTop").replaceChildren(...first.map(item)); $("insightsTop").hidden = !first.length;', self.render)
        self.assertIn('const mix = all ? rep.insights.find(i => i.kind === "difficulty-mix") : null;', self.render)
        self.assertIn('el("summary", null, "Why this is flagged"), el("div", null, el("p", null, mix.text))', self.render)
        self.assertIn('others = rep.insights.filter(i => !first.includes(i) && i !== mix)', self.render)
        self.assertIn('"Nothing stands out in your numbers right now."', self.render)
        self.assertIn('i.kind === "thin-data" ? "Read first" : (SEVERITY[i.severity] || i.severity)', self.render)

    def test_what_was_folded_is_still_there_to_open(self):
        fold = block(self.ov, '<details class="fold" id="scoreFold">', "</details>")
        # The fold is named after what it holds; without the list of "What stands out" its name drops those words.
        self.assertIn('<summary id="scoreSum">What stands out, saved days and how this is scored</summary>', fold)
        self.assertIn('$("scoreSum").textContent = $("h-so").hidden ? "Saved days and how this is scored" : "What stands out, saved days and how this is scored";', self.render)
        self.assertIn("changing the goal re-scores every saved day and the change between them", fold)   # a goal edit moves the change too
        self.assertIn('runs.notches.length ? " The notches on the scale are the saved days in between." : ""', self.paint)
        # Each goal topic that changed, with its count on both days: the squares stop at the target, the table does not.
        self.assertIn('"aria-label": "Goal topics that changed, as a table"', self.paint)
        self.assertIn("cellN(String(m.first)), cellN(String(m.last)), cellN(String(m.target))", self.paint)
        for needed in ('id="insights"', 'id="outBody"', 'id="daysBody"', 'id="movedBody"', 'id="mapUnitNote"', "Every day is scored against your goal as it is today",
                       "<span data-est-note>Targets are estimates.</span>", "one problem can count for several topics", "Days are UTC days.",
                       'data-anchor="plan-targets">Your plan</a>'):
            with self.subTest(needed=needed):
                self.assertIn(needed, fold)
        foot = block(self.ov, '<footer class="ov-foot">', "</footer>")
        self.assertLess(foot.index("<p>prepgap is not affiliated with LeetCode.</p>"), foot.index("<details"))   # said on the page, not in the fold
        for needed in ("<summary>Sources and limits</summary>", "It never asks for your LeetCode password.", "LeetCode does not document or guarantee any of this",
                       "<span data-est-note>Targets are estimates.</span>", "None is measured from real interviews at any company or for any role.",
                       "a gap means under-practised, not failed"):
            with self.subTest(needed=needed):
                self.assertIn(needed, foot)
        self.assertIn('$("ovSrcLc").hidden = !lc.enabled;', self.render)    # nothing is said about an import where there is none
        self.assertIn("At most ${hist.max_points} days are shown and your newest ${hist.max_snapshots} saves are kept.", self.paint)
        # The saved days: every reading the pictures are drawn from, as a table a keyboard can scroll.
        for needed in ('id: "daysScroll", tabindex: "0", role: "region", "aria-label": "Saved days, as a table"', 'el("th", {scope: "row"}, dayLabel(q.day, true))',
                       "notInThisPaste(p.missing_goal_topics)", "Only the newest ${hist.max_points} days with saved counts are shown."):
            with self.subTest(needed=needed):
                self.assertIn(needed, self.paint)

    def test_a_null_is_never_handed_to_the_page_as_a_child(self):
        # replaceChildren(a, null) writes the word "null". Lists with a part that may be absent are filtered first.
        self.assertGreaterEqual(self.paint.count("].filter(Boolean));"), 3)
        self.assertGreaterEqual(self.render.count("].filter(Boolean));"), 2)

    def test_the_new_rules_keep_reading_order_and_small_screens(self):
        new = self.css[self.css.index("/* ---- Overview: the reading"):self.css.index("/* what sits outside the app's own box")]
        self.assertNotRegex(new, r"(?<![a-z-])order:|grid-auto-flow")
        self.assertNotRegex(new, r"transition|animation")                   # nothing on Overview moves, so reduced motion has nothing to switch off
        self.assertNotRegex(new, r"#[0-9a-fA-F]{3,8}\b|rgba?\(")
        self.assertIn(".app .ov-main, .app .ov-band { grid-template-columns: minmax(0, 1fr); }", block(new, "@media (max-width: 960px) {", "\n}"))
        phone = block(new, "@media (max-width: 734px) {", "\n}")
        self.assertIn(".app .ov details.fold > summary, .app .ov a.card-a { min-height: 44px; }", phone)
        self.assertIn(".app .today-act .btn { min-height: 48px; }", phone)
        for rule in (".app .finding {", ".app .today-t {", ".app .ff-n {", ".app .so-list li {"):
            with self.subTest(rule=rule):
                self.assertIn("overflow-wrap: anywhere;", block(new, rule, "}"))
        self.assertIn(".app .mx th[scope=\"row\"] span { white-space: normal; overflow-wrap: anywhere; }", block(new, "@media (max-width: 1180px) {", "\n}"))
        # The old chart, its figures and its layout rules are gone with the markup they styled.
        old = self.css[:self.css.index("/* ================= Instrument:")]
        # The landing page's old example figures went with it, and so did their unscoped phone rules.
        self.assertNotRegex(old, r"(?m)^\s*\.(tr-[a-z]+|ov-rail|ov-low|ov-head|ov-cov|fig|fig-n|fig-l|fig-s|find-h)\b")
        for gone in ("drawTrend", "trendPlot", "trendRead", "findingSub", 'id="figs"', "covMeter\"", "addCounts"):
            with self.subTest(gone=gone):
                self.assertNotIn(gone, self.js + self.page)


if __name__ == "__main__":
    unittest.main()
