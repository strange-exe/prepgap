"""Practice: today's problem on the plate with its hints, the daily problem and Solved here beside it, the queue below.

The sizes and counts are pure functions in app.js and run under node (tests/practice_harness.js). The rest of this
file reads the page, the script and the stylesheet as text: the page is not executed here. What it guards is the order
a keyboard meets things in (the grid never reorders the markup), honesty (every sentence that was folded away is still
on the page behind a labelled disclosure; a count that is "not counted" is not shown as a measured 0), and that a
picture never stands without its words.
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


class PracticeNumbersTest(unittest.TestCase):
    """leadSize, leadPlace, queueCount, solvedShown, solvedLine, dailyGaps, groupNote in app.js, run under node."""

    def test_node_is_present_where_it_must_be(self):
        if os.environ.get("CI"):
            self.assertIsNotNone(NODE, "node is not installed, so the sizes and counts of Practice were not tested")

    @unittest.skipUnless(NODE, "node is not installed")
    def test_the_sizes_and_counts_keep_their_rules(self):
        done = subprocess.run([NODE, str(pathlib.Path(__file__).parent / "practice_harness.js")], capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        results = json.loads(done.stdout)
        self.assertGreaterEqual(len(results), 7)
        for case in results:
            with self.subTest(case["name"]):
                self.assertTrue(case["ok"], case.get("error"))

    def test_the_page_draws_from_those_functions(self):
        js = read("app.js")
        draw = block(js, "function renderPractice() {", "\n}")
        for call in ('$("todayMeta").textContent = lead ? leadPlace(count) : "";', 'leadSize(lead.p.title)', '$("thenMeta").textContent = queueCount(rep.practice, lead && lead.p);',
                     "shown = solvedShown(done.length, solvedAll)", "done.slice(0, shown).map(", "groupNote(t.solved_here_count, list(t.also_counts_toward))", "absent = absentNote(!g.inPaste, fromImport())",
                     'absent ? el("span", {class: "pq-x"}, absent) : null'):
            self.assertIn(call, draw)
        self.assertIn("gaps = dailyGaps(p.tags, view.rows)", block(js, "function paintDaily() {", "\n}"))
        # The block the harness runs holds no page and no request.
        pure = block(js, "// practice:begin", "// practice:end")
        self.assertNotRegex(pure, r"\$\(|document\.|\bel\(|\bapi\(|fetch\(|view\b")


class PracticeLayoutTest(unittest.TestCase):
    def setUp(self):
        self.page, self.js, self.css = read("index.html"), read("app.js"), read("app.css")
        self.practice = block(self.page, '<section class="view" id="practice"', '<section class="view" id="plan"')

    def test_the_markup_is_in_reading_order_and_the_grid_does_not_reorder_it(self):
        marks = ('id="h-today"', 'id="todayLead"', 'id="todayFolds"', 'id="dailyCard"', 'id="h-solved"', 'id="solvedList"', 'id="solvedAll"',
                 'id="thenCard"', 'id="thenList"', 'id="listsAbout"', 'id="codeforces"', 'id="cfForm"')
        order = [self.practice.index(m) for m in marks]
        self.assertEqual(order, sorted(order))
        # The two wrappers that used to make a main column and a rail are gone: the sections are the grid's own children.
        self.assertNotRegex(self.practice, r'class="pr-(main|rail)"')
        self.assertNotRegex(self.js, r"pr-(main|rail)")
        rules = [line for line in self.css.splitlines() if re.match(r"\s*\.app \.(pr|pq|pl|solved|daily|rung|cf)\b", line)]
        self.assertGreater(len(rules), 40)
        for line in rules:
            with self.subTest(rule=line.strip()[:60]):
                self.assertNotRegex(line, r"(?<![-a-z])order\s*:|grid-auto-flow\s*:\s*[a-z ]*dense|flex-direction\s*:\s*[a-z]+-reverse")
        self.assertIn(".app .pr { display: grid; grid-template-columns: repeat(12, minmax(0, 1fr));", self.css)

    def test_one_plate_and_it_is_todays_problem(self):
        self.assertEqual(len(re.findall(r'class="[^"]*\bplate\b', self.practice)), 1)
        self.assertIn('<section class="card pr-lead plate t-flip" aria-labelledby="h-today">', self.practice)
        # t-flip hands the plate the other theme's difficulty colours, which is what a mark on that ground needs.
        draw = block(self.js, "function renderPractice() {", "\n}")
        self.assertIn('problemHead(lead.p, lead.t.topic, "h4")[0], ...ladder(lead.p, "pr")', draw)
        self.assertIn('el("div", {class: "pl-act"}, open.tagName === "A" ? open : null, statusSeg(lead.p, "pr"))', draw)
        # The link out is built by ext(): https only, a new tab, no handle on this page.
        self.assertIn('const open = lead && ext(lead.p.url, {class: "btn btn-primary"}, "Open on LeetCode", ico("ext"));', draw)
        # No problem to show: the sentence that says why, and neither disclosure about a pick that is not there.
        self.assertIn('$("todayFolds").hidden = !lead;', draw)
        self.assertIn("Every target in this goal is met, so no problem is picked. ", draw)

    def test_the_hints_keep_their_order_and_say_in_words_what_a_press_does(self):
        ladder = block(self.js, "function ladder(p, ctx) {", "\n}")
        self.assertIn("const revealed = i < p.max_hint, next = i === p.max_hint", ladder)
        self.assertIn('next ? el("span", {class: "rung-go"}, "Show hint") : null', ladder)
        self.assertIn('"rung" + (revealed ? "" : next ? " is-next" : " is-locked")', ladder)
        self.assertIn("`opens after hint\\u00A0${i}`", ladder)
        self.assertIn('sm.setAttribute("aria-disabled", "true");', ladder)
        self.assertIn('api("/api/me/hint", {slug: p.slug, level: i + 1})', ladder)            # the server logs it and refuses a skipped step
        self.assertEqual(self.js.count('api("/api/me/hint"'), 1)
        # The words of a locked hint are on screen in the app, not only its lock.
        self.assertIn(".app .rung summary .rung-lock {", self.css)
        self.assertNotRegex(self.css, r"\.app [^{]*\.rung-lock[^{]*\{[^}]*display: none")
        # The steps of the plate are indents, taken back on a phone.
        self.assertIn(".app .pr-lead .rung:nth-child(2) { margin-left: var(--s5); }", self.css)
        self.assertIn(".app .pr-lead .rung:nth-child(2), .app .pr-lead .rung:nth-child(3) { margin-left: 0; }", self.css)

    def test_what_was_folded_away_is_still_on_the_page_behind_a_label(self):
        folds = re.findall(r'<details class="fold[^"]*"[^>]*>\s*<summary>([^<]+)</summary>(.*?)</details>', self.practice, re.S)
        by = {name: re.sub(r"<[^>]+>", " ", body) for name, body in folds}
        self.assertEqual(list(by), ["Why this one", "What prepgap records", "Not picked for you", "Not everything you solved", "About these picks", "How sync works"])
        self.assertIn("Picked by prepgap from its own list", by["Why this one"])
        self.assertIn("Hints are written for prepgap", by["What prepgap records"])
        self.assertIn("prepgap records which hints you open", by["What prepgap records"])
        self.assertIn("does not change your LeetCode counts", by["What prepgap records"])
        self.assertIn("It is not chosen for your goal", by["Not picked for you"])
        self.assertIn("so this is not everything you have solved", by["Not everything you solved"])
        self.assertIn("Your LeetCode counts change only when you import or paste them again.", by["Not everything you solved"])
        about = by["About these picks"]
        for words in ("Up to three problems for each topic in Fix first.", "That grouping is our own choice, not data.", "are not verified against LeetCode",
                      "Hints are written for prepgap: a nudge, the approach, then the key step.", "never a problem statement or a solution"):
            self.assertIn(words, about)
        self.assertIn("The match is an estimate.", by["How sync works"])
        # Codeforces is one line until it is opened or holds a synced result. Its form, its error line and its caveats
        # are all inside the fold, so nothing is said into a closed one; a link to the form and a result open it.
        cf = block(self.practice, '<section class="card cf" id="codeforces"', "</section>")
        self.assertIn('<details class="fold cf-fold" id="cfFold">\n      <summary><h3 class="cf-sum" id="h-cf">Codeforces picks</h3></summary>', cf)
        inside = cf[cf.index('<div class="cf-in">'):]
        for needed in ("Tag match is an estimate.", '<form id="cfForm"', 'id="cfErr" class="err" role="alert"', 'id="cfMsg"', "Your password is never asked for.", "<summary>How sync works</summary>"):
            self.assertIn(needed, inside)
        self.assertIn('if (target && $("cfFold").contains(target)) $("cfFold").open = true;', block(self.js, "function go(id, opt = {}) {", "\nconst fromHash"))
        self.assertIn('$("cfFold").open = true;', block(self.js, "function renderCf(d, synced) {", "\n}"))
        self.assertIn('$("cfFold").open = false;', block(self.js, "function resetApp() {", "\n}"))   # the next account finds it closed
        self.assertIn('data-anchor="handle" id="cfGo">Sync in Practice</a>', self.page)   # Your plan's link lands in the box

    def test_the_queue_rows_and_groups_say_their_numbers_in_words(self):
        draw = block(self.js, "function renderPractice() {", "\n}")
        self.assertIn('el("span", {class: "pq-c num"}, el("b", null, String(g.solved)), ` / ${g.target}`, el("span", {class: "vh"}, " solved"))', draw)
        self.assertIn('el("div", {class: "pq-g", id: "pq-" + i, tabindex: "-1"}', draw)             # Focus links land here
        self.assertIn('el("ol", {class: "pq-list", "aria-describedby": "thenHint"}', draw)
        self.assertIn('<p class="vh" id="thenHint">Open a row for its hints and its link to LeetCode.</p>', self.practice)
        row = block(self.js, "function queueRow(p) {", "\n}")
        self.assertIn('el("summary", {class: "pq-s", id: "row-" + p.slug}', row)
        # The marks for opened hints are drawn only when one was opened, are hidden from a screen reader, and have their sentence.
        self.assertIn('p.max_hint > 0 ? el("span", {class: "pips"}', row)
        self.assertIn('"aria-hidden": "true"', row)
        self.assertIn('el("span", {class: "vh"}, `${p.max_hint} of 3 hints opened`)', row)
        self.assertIn('p.status === "attempting" ? el("small", null, "Attempting") : null', row)
        self.assertIn('...ladder(p, "pr"), el("div", {class: "pq-e"}, statusSeg(p, "pr")', row)

    def test_the_daily_cards_short_list_never_replaces_words_for_a_screen_reader(self):
        paint = block(self.js, "function paintDaily() {", "\n}")
        self.assertIn('if (why.gap && gaps.length) parts.push(el("div", {class: "daily-gaps", "aria-hidden": "true"}', paint)
        self.assertLess(paint.index('"daily-why"'), paint.index('"daily-gaps"'))
        # The sentence is taken out of sight, not out of the page: clipped, never display: none.
        rule = block(self.css, ".app .daily-why.is-gap {", "}")
        self.assertIn("clip-path: inset(50%)", rule)
        self.assertNotIn("display", rule)
        self.assertIn('$("prGrid").classList.toggle("no-daily", !on);', paint)
        self.assertIn(".app .pr.no-daily > .pr-solved { grid-row: 1 / span 2; }", self.css)
        # No difficulty word is drawn on the recessed box (it would not reach 4.5:1 there in the light theme).
        self.assertNotIn("levelMark", paint[paint.index('"daily-gaps"'):paint.index("daily.stale")])

    def test_solved_here_can_show_all_and_the_keyboard_follows(self):
        self.assertIn('<button class="btn btn-quiet btn-sm" type="button" id="solvedAll" hidden></button>', self.practice)
        draw = block(self.js, "function renderPractice() {", "\n}")
        self.assertIn('$("solvedAll").hidden = shown >= done.length;', draw)
        self.assertIn('$("solvedAll").replaceChildren(`Show all ${done.length}`, el("span", {class: "vh"}, " problems solved here"));', draw)
        self.assertIn('id: "undo-" + p.slug, "aria-label": `Undo: mark ${p.title} as not solved`', draw)
        press = block(self.js, '$("solvedAll").addEventListener("click", () => {', "\n});")
        self.assertIn("solvedAll = true; redraw();", press)
        self.assertIn("if (to) to.focus();", press)
        # A problem that was just marked Solved is shown whatever its place in the list, so focus can go to its Undo.
        follow = block(self.js, "function followProblem(slug, status) {", "\n}")
        self.assertIn('if (status === "solved" && !$("undo-" + slug) && view && view.rep.solved_here.some(p => p.slug === slug)) { solvedAll = true; redraw(); }', follow)
        self.assertIn("solvedAll = false;", block(self.js, "function resetApp() {", "\n}"))

    def test_a_phone_gets_full_size_controls(self):
        phone = self.css[self.css.index("@media (max-width: 734px) {\n  .app .pr {"):]
        phone = phone[:phone.index("\n}\n")]
        self.assertIn(".app .pr details.fold > summary, .app .pq-g a, .app .pq-l { min-height: 44px; }", phone)
        self.assertIn(".app .pl-act .btn { min-height: 48px; }", phone)
        self.assertIn(".app .pr > .pr-daily, .app .pr > .pr-solved { grid-column: 1 / -1; }", phone)
        self.assertIn(".app .pq-s { display: flex; align-items: center; gap: var(--s2) var(--s4); min-height: 52px;", self.css)
        self.assertIn(".app .rung summary { grid-template-columns: 24px minmax(0, 1fr) auto; column-gap: var(--s3); padding: 6px var(--s3); min-height: 44px; }", self.css)


if __name__ == "__main__":
    unittest.main()
