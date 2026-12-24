"""What the page does with LeetCode's public lists and with the recent
submissions of an import: the daily card, "More problems on this topic", and
the one Undo after an import.

Two kinds of test. The rules (which link is built, what an import says, what
its Undo sets back, what the daily card says about a goal) are pure functions
in app.js and run under node through tests/lists_harness.js. Markup guards
read the page's own files, as tests/test_guide.py does, and hold what cannot
be run here: a list is asked for on a press and at no other time, text from
LeetCode goes on the page as text, and the browser never contacts
leetcode.com. Nothing here uses the network.
"""
import json
import os
import pathlib
import re
import shutil
import subprocess
import unittest

from prepgap import lccache, leetcode, web

ROOT = pathlib.Path(__file__).parent.parent
STATIC = ROOT / "prepgap" / "static"
NODE = shutil.which("node")


def read(name):
    return (STATIC / name).read_text(encoding="utf-8")


def block(text, start, end):
    """The part of `text` from `start` up to the next `end`."""
    i = text.index(start)
    return text[i:text.index(end, i + len(start))]


def code(text):
    """`text` without its // comment lines."""
    return "\n".join(line for line in text.splitlines() if not line.strip().startswith("//"))


class ListRulesTest(unittest.TestCase):
    """The pure rules, run under node (tests/lists_harness.js)."""

    def test_node_is_present_where_it_must_be(self):
        if os.environ.get("CI"):
            self.assertIsNotNone(NODE, "node is not installed, so the rules for LeetCode's lists were not tested")

    @unittest.skipUnless(NODE, "node is not installed")
    def test_the_rules_hold(self):
        done = subprocess.run([NODE, str(pathlib.Path(__file__).parent / "lists_harness.js")], capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        results = json.loads(done.stdout)
        self.assertGreaterEqual(len(results), 29)
        for case in results:
            with self.subTest(case["name"]):
                self.assertTrue(case["ok"], case.get("error"))

    def test_the_page_and_the_server_hold_the_same_slug_form(self):
        js = read("app.js")
        self.assertEqual(leetcode.SLUG_PATTERN, r"^[a-z0-9-]{1,120}$")
        self.assertIn("const LC_SLUG = /" + leetcode.SLUG_PATTERN + "/;", js)

    def test_the_page_uses_the_tested_rules(self):
        js = read("app.js")
        for call in ("marks = recentWords(r.recent, emptySaid())", "plan = undoPlan(lastMarks.slugs, view.rep.solved_here, lastMarks.before)",
                     "text = undoWords(n, plan.length, why)", "why = dailyWords(p.tags, view.rows)", "listWords(m.info)", "fail = listFailure(e)",
                     ".map(cleanProblem).filter(Boolean).slice(0, 20)", "cleanProblem(data.problem)",
                     "emptyRead(localStorage, me && me.username)", "emptyWrite(localStorage, me && me.username)"):
            self.assertIn(call, js)


class ListsLoadOnAPressTest(unittest.TestCase):
    def setUp(self):
        self.js, self.page = read("app.js"), read("index.html")
        self.load = block(self.js, "async function loadMore(topic) {", "\n}")

    def test_one_function_asks_for_a_list_and_only_presses_reach_it(self):
        self.assertEqual(self.js.count('api("/api/me/leetcode/problems'), 1)
        self.assertEqual(self.js.count("/api/me/leetcode/problems"), 2)       # the request, and one comment
        self.assertIn('data = await api("/api/me/leetcode/problems?topic=" + encodeURIComponent(topic) + (m.level ? "&difficulty=" + encodeURIComponent(m.level) : ""));', self.load)
        # A GET: no body is sent, so net.js sends no POST and nothing is changed by looking.
        calls = [line.strip() for line in code(self.js).splitlines() if "loadMore(" in line]
        self.assertEqual(len(calls), 4, calls)
        self.assertEqual(calls[3], "async function loadMore(topic) {")
        # The three callers are handlers of a press or a choice: the difficulty select, "Try again", and the
        # button (through toggleMore, which asks only when the list is being opened and is not loaded).
        self.assertIn("onchange: ev => { m.level = LEVELS.includes(ev.target.value) ? ev.target.value : \"\"; loadMore(t.topic); }", calls[0])
        self.assertIn('id: id + "-r", onclick: () => loadMore(t.topic)}, "Try again"', calls[1])
        self.assertEqual(calls[2], 'if (m.open && m.state !== "ready" && !m.busy) { loadMore(topic); return; }')
        toggles = [line.strip() for line in code(self.js).splitlines() if "toggleMore(" in line]
        self.assertEqual(len(toggles), 2, toggles)
        self.assertIn('"aria-controls": id, onclick: () => toggleMore(t.topic)}', toggles[0])
        self.assertEqual(toggles[1], "function toggleMore(topic) {")

    def test_nothing_that_runs_without_a_press_asks_for_a_list(self):
        for start, end in (("function renderPractice() {", "\n}"), ("async function loadReport(", "\n}"), ("function showApp(user) {", "\n}"),
                           ("async function boot(again) {", "\n}"), ("(function init() {", "\n})();"), ('addEventListener("online", () => {', "\n});"),
                           ("function moreBlock(t, i) {", "\n  // A disclosure"), ("function paintDaily() {", "\n}"), ("async function loadDaily(today) {", "\n}"),
                           ("function redraw(", "\n}"), ("function listsOff(text, topic) {", "\n}")):
            part = block(self.js, start, end)
            if start.startswith("function moreBlock"):
                part = "\n".join(line for line in part.splitlines() if "onchange:" not in line and "onclick:" not in line)
            with self.subTest(start):
                self.assertNotRegex(part, r"loadMore\(|toggleMore\(|leetcode/problems")
        for line in self.js.splitlines():
            if re.search(r"setTimeout|setInterval|visibilitychange|requestAnimationFrame|IntersectionObserver", line):
                self.assertNotRegex(line, r"loadMore|toggleMore|loadDaily|wantDaily|leetcode/", line.strip()[:80])
        # No code presses the buttons either.
        self.assertNotRegex(self.js, r"more-\$\{[^}]*\}-[bfr]`\)\.click\(|\.more-b[^\n]*\.click\(")

    def test_a_loaded_list_is_not_asked_for_again_by_opening_or_redrawing(self):
        toggle = block(self.js, "function toggleMore(topic) {", "\n}")
        self.assertIn("m.open = !m.open;", toggle)
        self.assertIn('if (m.open && m.state !== "ready" && !m.busy) { loadMore(topic); return; }', toggle)
        # What a list holds lives outside the DOM, so a status change or a new report redraws it without a request.
        self.assertIn("const moreLists = new Map();", self.js)
        # An answer that arrives late (an older request, a previous session) is not drawn.
        self.assertIn("if (asked !== epoch || seq !== m.seq) return;", self.load)
        # At most 20 rows, whatever the answer holds.
        self.assertIn(".map(cleanProblem).filter(Boolean).slice(0, 20);", self.load)

    def test_the_control_is_a_disclosure_that_says_its_state_and_is_announced(self):
        more = block(self.js, "function moreBlock(t, i) {", "\n}")
        self.assertIn('el("button", {class: "btn btn-quiet btn-sm more-b", type: "button", id: id + "-b", "aria-expanded": String(open), "aria-controls": id,', more)
        # In sight it reads "More"; its name is whole: "More problems on this topic: <topic>".
        self.assertIn('"More", el("span", {class: "vh"}, ` problems on this topic: ${t.topic}`)', more)
        self.assertIn('el("div", {class: "more-l", id, role: "region", "aria-labelledby": id + "-h", hidden: !open, "aria-busy": open && m.busy ? "true" : null})', more)
        self.assertIn('el("h4", {class: "more-h", id: id + "-h", tabindex: "-1"}, `More problems on ${t.topic}, from LeetCode`)', more)
        self.assertIn('el("label", {for: id + "-f"}, "Difficulty")', more)
        self.assertIn('el("option", {value: ""}, "All"), ...LEVELS.map(v => el("option", {value: v}, v))', more)
        self.assertIn('el("ol", {class: "more-list", "aria-labelledby": id + "-h"}', more)
        self.assertIn('el("p", {class: "note"}, LIST_NOTE)', more)
        # The result is said in the page's status region, and the keyboard is moved into the list (its heading),
        # or to "Try again" when there is none; only if it is still where the press was made.
        self.assertIn('<p id="reportMsg" class="vh" role="status"', self.page)
        self.assertIn('$("reportMsg").textContent = text;', self.load)
        self.assertIn("const to = mine && $(m.state === \"ready\" ? `more-${i}-h` : m.again ? `more-${i}-r` : `more-${i}-b`);", self.load)
        self.assertIn("if (to) to.focus();", self.load)
        # A typed (custom) topic has no LeetCode tag, so it gets no button; switched off, nobody does.
        self.assertIn("if (listsOn() && !g.custom) box.append(moreBlock(t, i));", block(self.js, "function renderPractice() {", "\n}"))
        css = read("app.css")
        self.assertIn(".more-l[hidden] { display: none; }", css)
        self.assertIn(".more-h:focus-visible { outline: 2px solid var(--ink);", css)

    def test_a_long_list_can_be_closed_at_its_end_and_starts_short_on_a_phone(self):
        more = block(self.js, "function moreBlock(t, i) {", "\n}")
        self.assertIn("const rows = m.problems.length, shown = m.all ? rows : firstRows(rows, narrowScreen());", more)
        self.assertIn('const narrowScreen = () => matchMedia("(max-width: 560px)").matches;', self.js)
        self.assertIn("...m.problems.slice(0, shown).map(p => listRow(p, \"m\" + i))", more)
        # Both buttons come after the rows, are named for the topic, and ask the server nothing.
        self.assertLess(more.index('class: "more-list"'), more.index('id: id + "-a"'))
        self.assertLess(more.index('id: id + "-a"'), more.index('id: id + "-c"'))
        self.assertIn('`Show the other ${rows - shown}`, el("span", {class: "vh"}, ` problems on ${t.topic}`)', more)
        self.assertIn('"Close this list", el("span", {class: "vh"}, `: more problems on ${t.topic}`)', more)
        show, close = block(self.js, "function showAllMore(topic, from) {", "\n}"), block(self.js, "function closeMore(topic) {", "\n}")
        for fn in (show, close):
            self.assertNotRegex(fn, r"api\(|loadMore\(|fetch\(")
        self.assertIn("m.all = true; redraw();", show)
        self.assertIn("if (to) to.focus();", show)                       # the keyboard goes to the first row that appeared
        self.assertIn("m.open = false; redraw(id);", close)
        self.assertIn("$(id).focus({preventScroll: true});", close)      # ... and back to the button that opens the list
        self.assertIn('m.state = "ready"; m.all = false;', self.load)    # a newly loaded list starts short again
        # An empty list has no rows to describe and, without a filter, no choice to take back.
        self.assertIn('if (rows) parts.push(el("p", {class: "note"}, LIST_NOTE));', more)
        self.assertIn("if (rows || m.level || m.busy) parts.push(el(\"div\", {class: \"more-f\"}", more)
        self.assertIn(".more-end { display: flex; flex-wrap: wrap; gap: 8px;", read("app.css"))

    def test_a_row_is_a_link_built_by_code_with_the_usual_status_control(self):
        row = block(self.js, "function listRow(p, ctx) {", "\n}")
        self.assertIn("titleLink(problemUrl(p.slug), p.title)", row)
        self.assertIn("levelMark(p.difficulty)", row)
        self.assertIn("here ? hintsButton(p) : statusSeg(p, ctx)", row)
        self.assertNotIn("p.url", row)                                  # never the address an answer carried
        # A problem that is already in the queue is not drawn a second time: the row points at its hints.
        self.assertIn('"Go to its hints", el("span", {class: "vh"}, ` for ${p.title}`)', self.js)
        self.assertIn('"Already in your queue above, with prepgap\\u2019s hints."', row)
        go = block(self.js, "function goToHints(slug) {", "\n}")
        self.assertIn('const row = $("row-" + slug);', go)
        self.assertIn("row.focus({preventScroll: true});", go)
        # Every link out goes through ext(): https only, a new tab, and no opener or referrer.
        self.assertIn('return el("a", Object.assign({href: url, target: "_blank", rel: "noopener noreferrer"}, attrs)', self.js)
        self.assertIn("return ext(url, null,", block(self.js, "function titleLink(url, title) {", "\n}"))
        # Every other anchor the script makes stays on this page ("#...") or is the download of the person's own data.
        for line in code(self.js).splitlines():
            if 'el("a",' in line:
                with self.subTest(line=line.strip()[:70]):
                    self.assertRegex(line, r'el\("a", (Object\.assign\(\{href: url, target: "_blank", rel: "noopener noreferrer"\}|\{(class: "[a-z -]+", )?href: "#|\{href: url, download: name, hidden: true\})')
        # A solved problem from a list is linked the same way under "Solved here".
        self.assertIn("ext(p.in_catalogue === false ? problemUrl(p.slug) : p.url,", self.js)


class DailyCardTest(unittest.TestCase):
    def setUp(self):
        self.js, self.page = read("app.js"), read("index.html")
        self.practice = block(self.page, '<section class="view" id="practice"', '<section class="view" id="plan"')

    def test_the_card_is_second_hidden_from_the_start_and_named_apart_from_todays_problem(self):
        self.assertIn('<section class="card pr-daily" aria-labelledby="h-daily" id="dailyCard" hidden>', self.practice)
        self.assertIn('<h3 class="card-t" id="h-daily" tabindex="-1">LeetCode\u2019s daily problem</h3><span class="card-a" id="dailyMeta"></span>', self.practice)
        self.assertIn('<div id="dailyBody"></div>', self.practice)
        # Today's problem stays first, then the daily card, then the queue.
        order = [self.practice.index(mark) for mark in ('id="h-today"', 'id="dailyCard"', 'id="thenCard"')]
        self.assertEqual(order, sorted(order))
        # Each card says whose pick it is.
        self.assertIn('<p class="note cov-foot" id="todayWhy">Picked by prepgap from its own list, for the first topic in Fix first that it has a problem for.</p>', self.practice)
        self.assertIn('<p class="note cov-foot" id="dailyNote">LeetCode picks one problem a day, the same for everyone. It is not chosen for your goal, '
                      'and prepgap has no hints for it unless it says so above.</p>', self.practice)
        self.assertIn('$("todayWhy").hidden = !lead;', self.js)
        self.assertEqual(self.page.count("daily problem</h3>"), 1)
        self.assertEqual(len(re.findall(r">Today(\u2019|&rsquo;)s problem</h3>", self.practice)), 1)
        self.assertEqual(len(re.findall(r">Today(\u2019|&rsquo;)s problem</h3>", self.page)), 2)      # and its short form on Overview

    def test_the_card_is_hidden_whenever_there_is_no_problem_to_show(self):
        paint = block(self.js, "function paintDaily() {", "\n}")
        self.assertIn("const on = !!daily && listsOn() && hasReport();", paint)
        self.assertIn('$("dailyCard").hidden = !on;', paint)
        self.assertIn('if (!on) { $("dailyBody").replaceChildren(); $("dailyMeta").textContent = ""; return; }', paint)
        load = block(self.js, "async function loadDaily(today) {", "\n}")
        # No copy, an answer the page cannot use, or a failure of any kind: `daily` is null, so the card is hidden.
        self.assertIn("const p = data && data.available === true ? cleanProblem(data.problem) : null;", load)
        self.assertIn(r"daily = p && typeof data.date === \"string\" && /^\d{4}-\d{2}-\d{2}$/.test(data.date) ? {p, date: data.date, stale: data.stale === true} : null;".replace('\\"', '"'), load)
        self.assertNotRegex(load, r"toast\(|setMsg\(|setErr\(")                # an absent card says nothing
        self.assertIn('if (e.code === "not_available") { listsOff(""); return; }', load)
        # Signing out, or another account, starts from a hidden card.
        reset = block(self.js, "function resetApp() {", "\n}")
        self.assertIn('$("dailyCard").hidden = true;', reset)
        self.assertRegex(reset, r"moreLists\.clear\(\);[^\n]*daily = null;")

    def test_the_daily_problem_is_asked_for_once_a_day_and_only_with_the_switch_on(self):
        self.assertEqual(self.js.count('api("/api/me/leetcode/daily"'), 1)
        want = block(self.js, "function wantDaily() {", "\n}")
        self.assertIn("if (!listsOn() || !hasReport()) return;", want)
        self.assertIn("if (dailyAsked !== today || (daily && daily.stale && Date.now() - dailyAt > 3600e3)) loadDaily(today);", want)
        calls = [line.strip() for line in code(self.js).splitlines() if re.search(r"\b(wantDaily|loadDaily)\(", line)]
        self.assertEqual(len(calls), 4, calls)                                   # two definitions, one call each
        self.assertIn("paintDaily(); wantDaily();", block(self.js, "function renderPractice() {", "\n}"))
        self.assertIn("const listsOn = () => !!lcInfo().enabled;", self.js)

    def test_the_card_draws_data_as_text_and_builds_its_own_link(self):
        paint = block(self.js, "function paintDaily() {", "\n}")
        self.assertIn("titleLink(problemUrl(p.slug), p.title)", paint)
        self.assertIn("levelMark(p.difficulty, true)", paint)
        self.assertIn('...shown.map(t => el("span", {class: "tag"}, t))', paint)
        self.assertIn('el("p", {class: "daily-why" + (why.gap ? " is-gap" : "")}, why.text)', paint)
        self.assertIn('$("dailyMeta").textContent = `${day} (UTC)`;', paint)
        self.assertIn("here ? hintsButton(p) : statusSeg(p, \"dy\")", paint)
        self.assertNotIn("p.url", paint)
        self.assertNotIn("data.problem.url", self.js)


class ImportMarksTest(unittest.TestCase):
    def setUp(self):
        self.js, self.page = read("app.js"), read("index.html")
        self.card = block(self.page, '<section class="card lc-card" id="skillsCard"', "</section>")
        self.run = block(self.js, "async function importSkills(name, say) {", "\n}")
        self.undo = block(self.js, "async function undoMarks(viaToast) {", "\n}")

    def test_the_card_has_one_place_for_what_an_import_marked_and_one_undo(self):
        slot = block(self.card, '<div class="lc-recent" id="lcRecent" hidden>', "</div>")
        self.assertIn('<p id="lcRecentText" role="status"></p>', slot)
        self.assertIn('<button class="btn btn-quiet btn-sm" id="lcRecentUndo" type="button" hidden>Undo</button>', slot)
        self.assertEqual(self.page.count('id="lcRecentUndo"'), 1)
        self.assertEqual(slot.count("<button"), 1)
        self.assertIn('<p class="note" id="lcRecentNote" hidden>prepgap sees only the recent accepted submissions your LeetCode profile shows, 20 at most, '
                      "and marks only problems it has in its own lists. Problems you solved earlier are not marked, and nothing is ever unmarked by an import.</p>", slot)
        # It sits where the import's result is shown: after the form and its status line, before the failure box.
        order = [self.card.index(mark) for mark in ('id="lcForm"', 'id="lcMsg"', 'id="lcRecent"', 'id="lcFail"')]
        self.assertEqual(order, sorted(order))
        paint = block(self.js, "function paintRecent(text, undo) {", "\n}")
        self.assertIn('$("lcRecentText").textContent = text || "";', paint)
        self.assertIn('$("lcRecentUndo").hidden = !undo; $("lcRecentNote").hidden = !undo;', paint)
        self.assertIn('$("lcRecent").hidden = !text;', paint)

    def test_practice_and_solved_here_follow_at_once(self):
        # The marks are carried to every copy of a problem the page holds before the report is read again.
        self.assertIn('for (const slug of marks ? marks.slugs : []) noteStatus(slug, "solved");', self.run)
        self.assertLess(self.run.index("noteStatus(slug, \"solved\")"), self.run.index("await loadReport({fillForm: false});"))
        self.assertLess(self.run.index("await loadReport({fillForm: false});"), self.run.index("showRecent(marks, r.recent);"))
        # The statuses from before the import come from the import's own answer ("was"), not from what the page
        # happens to hold: a problem set to Attempting in a list that is not open now goes back to Attempting too.
        self.assertNotIn("statusNow", self.js)
        self.assertIn('if (m.was === "todo" || m.was === "attempting") was.set(m.slug, m.was);', block(self.js, "function recentWords(recent, saidEmpty) {", "\n}"))
        self.assertIn('p.marked_by_import ? " \\u00B7 marked by an import" : ""', self.js)
        self.assertIn("An import marks only what it finds among the recent accepted submissions your LeetCode profile shows, 20 at most, so this is not everything you have solved.", self.page)

    def test_the_undo_changes_exactly_the_planned_problems_and_nothing_else(self):
        self.assertIn("plan = undoPlan(lastMarks.slugs, view.rep.solved_here, lastMarks.before);", self.undo)
        self.assertIn('for (const step of plan) {\n    try { await api("/api/me/progress", step); n++; noteStatus(step.slug, step.status); }', self.undo)
        # The only request the Undo makes is the ordinary status change; it sends no import and asks for no list.
        self.assertEqual(re.findall(r'api\("([^"]+)"', self.undo), ["/api/me/progress"])
        self.assertNotRegex(self.undo, r"importSkills|leetcode/")
        self.assertIn("if (!lastMarks || undoing || !view) return;", self.undo)        # one at a time, and only after an import that marked
        self.assertIn("if (all) lastMarks = null;", self.undo)                         # undone once: the button goes
        self.assertIn("paintRecent(text, !all);", self.undo)
        # What it covers is fixed when the import answers: the slugs that import marked.
        show = block(self.js, "function showRecent(marks, recent) {", "\n}")
        self.assertIn("lastMarks = marks && marks.slugs.length ? {slugs: marks.slugs, before: marks.was} : null;", show)
        self.assertEqual(self.js.count("lastMarks = "), 4)                              # declared, set by an import, cleared by the Undo and by a reset
        # Two ways to press it, one function: the card's button and the toast on Overview.
        self.assertIn('$("lcRecentUndo").addEventListener("click", () => undoMarks(false));', self.js)
        self.assertIn("run: () => undoMarks(true)}}", block(self.js, "function toastImport(done, marks) {", "\n}"))
        self.assertEqual(self.js.count("undoMarks("), 3)
        self.assertNotRegex(self.js, r'\$\("lcRecentUndo"\)\.(click|dispatchEvent)\(')

    def test_the_undo_in_the_toast_does_not_leave_the_keyboard_nowhere(self):
        # The pressed button is removed with the toast (close(true) keeps the usual return to #main out of the
        # way of an action); the Undo then says where the keyboard goes, before anything is awaited.
        self.assertIn("onclick: () => { close(true); opt.action.run(); }", block(self.js, "function toast(text, opt = {}) {", "\n}"))
        self.assertTrue(self.undo.startswith("async function undoMarks(viaToast) {\n  if (viaToast) focusAfterToast();\n"))
        focus = block(self.js, "function focusAfterToast() {", "\n}")
        self.assertIn("if (!me || (document.activeElement && document.activeElement !== document.body)) return;", focus)
        self.assertIn('(refresh.offsetParent !== null ? refresh : $("main")).focus({preventScroll: true});', focus)

    def test_a_new_import_or_a_reset_forgets_the_old_undo(self):
        self.assertIn('paintRecent("", false);', self.run)
        self.assertLess(self.run.index('paintRecent("", false);'), self.run.index('api("/api/me/leetcode/import"'))
        reset = block(self.js, "function resetApp() {", "\n}")
        self.assertRegex(reset, r"lastMarks = null;")
        self.assertIn('paintRecent("", false);', reset)

    def test_the_quiet_line_is_said_once_and_forgotten_with_the_session(self):
        show = block(self.js, "function showRecent(marks, recent) {", "\n}")
        self.assertIn('if (marks && recent.status === "empty") emptyNote();', show)
        self.assertIn("marks = recentWords(r.recent, emptySaid())", self.run)
        self.assertIn("emptyForget();\n  lcStore(\"\");   // a sign-out leaves nothing behind", block(self.js, "async function signOut(opener) {", "\n}"))
        self.assertIn('emptyForget();\n  lcStore("");\n  showSignedOut(`The account ${name} and its data were deleted.`);', self.js)
        # The key holds an account name of prepgap's, never a LeetCode username or a list.
        self.assertEqual(sorted(set(re.findall(r'"(prepgap-[a-z-]+)"', self.js)) & {"prepgap-lc-empty-said", "prepgap-lc-user"}), ["prepgap-lc-empty-said", "prepgap-lc-user"])

    def test_nothing_says_the_import_knows_everything_that_was_solved(self):
        for name in ("index.html", "app.js"):
            text = re.sub(r"<[^>]+>", " ", read(name))
            with self.subTest(name):
                self.assertNotRegex(text, r"(?i)(all|every|each) (of )?(the )?problems? you(\u2019|'|&rsquo;)?(ve| have)? solved (is|are|was|were) (marked|imported)")
                self.assertNotRegex(text, r"(?i)syncs? (your|all) (solved|submissions)|your full (solve|submission) history")
        self.assertIn("so this is not everything you have solved", read("index.html"))


class NothingFromLeetCodeIsMarkupTest(unittest.TestCase):
    def test_the_page_never_parses_text_as_html(self):
        for name in ("app.js", "net.js"):
            self.assertNotRegex(read(name), r"innerHTML|outerHTML|insertAdjacentHTML|document\.write|DOMParser|createContextualFragment|srcdoc", name)

    def test_what_the_lists_send_reaches_the_page_through_el_only(self):
        js = read("app.js")
        part = block(js, "// ---- Practice: LeetCode's public lists", "// ---- Your plan")
        # Text goes in as child text of el() or through textContent; attributes are fixed names and built ids.
        self.assertNotRegex(part, r"setAttribute\(|\.href\s*=|\.src\s*=|style\s*=|\beval\(|new Function")
        for line in part.splitlines():
            if re.search(r"\bhref\b", line):
                self.fail("a list writes an href itself: " + line.strip()[:90])
        # Every address in that part comes from problemUrl (a validated slug on the fixed form).
        self.assertEqual(sorted(set(re.findall(r"titleLink\(([^,]+),", part))), ["problemUrl(p.slug)"])
        self.assertNotIn("leetcode.com", code(part))

    def test_no_browser_request_names_leetcode_and_the_policy_allows_none(self):
        for name in ("app.js", "landing.js", "net.js", "theme.js"):
            text = read(name)
            self.assertIsNone(re.search(r"\bfetch\(\s*[\"'`]https?:", text), name)
            for line in text.splitlines():
                if "leetcode.com" in line.lower():
                    self.assertNotRegex(line, r"fetch\(|XMLHttpRequest|sendBeacon|WebSocket|EventSource|\bapi\(|\.src\s*=", line.strip()[:80])
        for path in re.findall(r"""\bapi\(\s*(["'`][^"'`]*)""", read("app.js")):
            self.assertTrue(path[1:].startswith("/api/"), path)
        self.assertIn("connect-src 'self';", web.CSP)
        self.assertIn("default-src 'self';", web.CSP)
        self.assertNotIn("leetcode", web.CSP)
        self.assertNotIn("unsafe-inline", web.CSP)

    def test_the_new_rules_take_their_colours_from_the_tokens(self):
        css = read("app.css")
        part = css[css.index("/* ---- Practice: what comes from the public lists"):]
        self.assertNotRegex(part, r"#[0-9a-fA-F]{3,8}\b|\brgba?\(|\bhsla?\(")
        self.assertNotIn("lvl-", part)                # the difficulty mark keeps its one home (levelMark)
        self.assertNotIn("--diff-", part)


class SwitchedOffTest(unittest.TestCase):
    def test_switched_off_nothing_is_offered_and_nothing_is_asked(self):
        js = read("app.js")
        practice = block(js, "function renderPractice() {", "\n}")
        self.assertIn("if (listsOn() && !g.custom) box.append(moreBlock(t, i));", practice)
        self.assertIn('$("solvedHowImport").hidden = !listsOn(); $("listsAbout").hidden = !listsOn();', practice)
        self.assertIn("if (!listsOn() || !hasReport()) return;", block(js, "function wantDaily() {", "\n}"))
        # Switched off while the page was open: the first answer that says so removes the controls and the card.
        off = block(js, "function listsOff(text, topic) {", "\n}")
        self.assertIn("view.rep.leetcode_import = {enabled: false, last: lcInfo().last}; paintCard(view.rep);", off)
        self.assertIn("moreLists.clear(); daily = null;", off)
        self.assertIn("if (fail && fail.off) { listsOff(fail.text, topic); return; }", js)
        page = read("index.html")
        self.assertIn('<span id="solvedHowImport">', page)
        self.assertIn('<p id="listsAbout">', page)


class TopicTagsTest(unittest.TestCase):
    def test_the_goal_form_says_that_leetcodes_tag_names_are_recognised(self):
        page, js = read("index.html"), read("app.js")
        self.assertIn("Once prepgap&rsquo;s server holds LeetCode&rsquo;s own list of topic tags, those names are recognised too and listed above, "
                      "and a topic is saved in LeetCode&rsquo;s spelling.", page)
        # "Listed above" is kept: the report names them, and the page puts them under prepgap's own names as text.
        self.assertIn('<p id="knownTopics"></p>', page)
        self.assertIn('<p id="lcTopics" hidden></p>', page)
        self.assertLess(page.index('id="knownTopics"'), page.index('id="lcTopics"'))
        self.assertIn('const lcNames = lcTopicsWords(rep.lc_topic_names);\n  $("lcTopics").textContent = lcNames; $("lcTopics").hidden = !lcNames;', js)
        self.assertIn('$("lcTopics").textContent = ""; $("lcTopics").hidden = true;', block(js, "function resetApp() {", "\n}"))
        # After a save the box shows the spelling that was saved; the inputs themselves stay where they are.
        save = block(js, 'onSubmit("goalForm", "saveProfile"', "\n});")
        self.assertIn('const spelled = asSaved(typed, savedAs[name]).join(", ");\n    if (spelled !== typed.join(", ")) topicsIn.value = spelled;', save)
        self.assertNotIn("fillProfile(", save)
        self.assertIn('" is not a topic name prepgap recognises, nor one of LeetCode\\u2019s topic tags it holds. "', js)
        # The page holds no list of tags of its own: the server decides what is a known name.
        self.assertNotIn("<datalist", page)
        self.assertNotRegex(js, r"leetcode/tags|questionTopicTags")

    def test_all_on_leetcode_uses_the_address_the_server_resolved(self):
        js = read("app.js")
        link = block(js, "function topicUrl(rep, topic) {", "\n}")
        self.assertIn("if (p && p.topic_url) return p.topic_url;", link)
        self.assertIn('if (g && typeof g.topic_url === "string") return g.topic_url;', link)
        self.assertLess(link.index("g.topic_url"), link.index('"https://leetcode.com/tag/" + encodeURIComponent('))
        self.assertIn("g.custom ? null : ext(t.topic_url", js)


class WordingTest(unittest.TestCase):
    """What prepgap asks LeetCode, said where a person decides, and nothing more than is true."""

    def test_the_page_says_what_is_asked_and_what_never_is(self):
        page = read("index.html")
        about = block(page, '<p id="listsAbout">', "</p>")
        for words in ("are not picks", "titles, numbers, links, difficulty, topic names, the daily problem&rsquo;s date and whether a problem needs a paid subscription; never a problem statement or a solution",
                      "keeps one copy for everyone and asks LeetCode for a new one about once a day, less often while LeetCode does not answer",
                      "prepgap has hints only for the problems of its own list; a row says so when it is one of them."):
            self.assertIn(words, about)
        text = block(page, '<p id="deleteText">', "</p>")
        self.assertIn("which ones an import marked as solved", text)
        # No sentence of the app claims a tie to LeetCode or that the lists are sure to be there.
        for part in (about, block(page, '<section class="card pr-daily"', "</section>")):
            self.assertNotRegex(re.sub(r"<[^>]+>", " ", part), r"(?i)official|partner|guaranteed|always up to date|real[- ]time|live\b")

    def test_the_documents_describe_the_page(self):
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        for words in ("### Practice: the daily problem and more problems", "The\nbrowser never contacts leetcode.com",
                      "**\"Today's problem\" and \"LeetCode's daily problem\" are different things**", "Nothing is requested until it is pressed",
                      "- **What an import marked, and one Undo.**", "`prepgap-lc-empty-said`", "- **Gap rows carry `topic_url`**",
                      "so \"Solved here\" is never the full list of what you solved"):
            self.assertIn(words, readme)
        self.assertNotIn("the page does not call the two list routes yet", readme)
        self.assertNotIn("self-reported clicks", readme)

    def test_what_the_pages_say_about_how_often_and_about_hints_is_what_happens(self):
        page, js = read("index.html"), read("app.js")
        text = re.sub(r"<[^>]+>", " ", page + js)
        # "At most about once a day" was not true while LeetCode refused; the waits are in lccache.py and its tests.
        self.assertNotIn("at most about once a day", text)
        self.assertNotIn("At most once per UTC day", (ROOT / "README.md").read_text(encoding="utf-8"))
        self.assertEqual((lccache.PAUSE_REFUSED, lccache.PAUSE_FAILED, lccache.PAUSE_MAX), (7200, 600, 43200))    # "8 tries on the first day and 2 a day after that"
        # A list is not headed "no hints for these" above rows that say prepgap has hints for them.
        self.assertNotIn("prepgap has no hints for these", text)
        self.assertNotIn("prepgap has no hints for those problems", text)
        self.assertIn("Go to its hints", js)
        # Today's problem is the first Fix first topic's, which is ranked by priority and not by the number missing.
        self.assertNotIn("is missing the most", page)
        # What Refresh reads is said where a returning person reads it.
        self.assertIn('"Refresh from LeetCode reads the counts and your recent accepted submissions again."', js)


if __name__ == "__main__":
    unittest.main()
