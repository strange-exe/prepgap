"""Easy, Medium and Hard in colour: the difficulty mark on problems and the bar
that shows the split.

Three kinds of test. Token tests read tokens.css and work out the contrast of
every pairing the page uses, in both themes. Markup guards read the page's own
files (as tests/test_ux.py does) and hold the rules: the colours live in
tokens.css only, the word is always next to the colour, and the colours are
used for difficulty and nothing else. The mark itself (levelMark in app.js)
runs under node through tests/level_harness.js. Nothing here uses the network.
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
LEVELS = ("easy", "medium", "hard")
WORDS = {"easy": "Easy", "medium": "Medium", "hard": "Hard"}
# Every solid ground a difficulty mark can sit on, in the app and on the landing page.
GROUNDS = ("--card", "--card-hi", "--surface", "--surface-2", "--lit", "--o-card", "--app-bg", "--bg")
# The bar and its key sit on a card or a tile, never on the bare page ground.
BAR_GROUNDS = ("--card", "--card-hi", "--surface", "--surface-2", "--lit", "--o-card")


def read(name):
    return (STATIC / name).read_text(encoding="utf-8")


def block(text, start, end):
    """The part of `text` from `start` up to the next `end`."""
    i = text.index(start)
    return text[i:text.index(end, i + len(start))]


def themes():
    """{"dark": {token: value}, "light": {...}} from the two theme blocks of tokens.css."""
    css = read("tokens.css")
    dark = block(css, ":root, .t-dark", "\n}")
    light = block(css, ':root[data-theme="light"], .t-light', "\n}")
    return {name: dict(re.findall(r"(--[a-z0-9-]+):\s*([^;]+);", part)) for name, part in (("dark", dark), ("light", light))}


def colour(value):
    """(r, g, b, alpha) from "#rrggbb" or "rgba(r, g, b, a)"."""
    value = value.strip()
    if re.fullmatch(r"#[0-9a-fA-F]{6}", value):
        return tuple(int(value[i:i + 2], 16) for i in (1, 3, 5)) + (1.0,)
    parts = [float(x) for x in re.fullmatch(r"rgba?\(([^)]+)\)", value).group(1).split(",")]
    return (parts[0], parts[1], parts[2], parts[3] if len(parts) > 3 else 1.0)


def over(top, base):
    return tuple(top[i] * top[3] + base[i] * (1 - top[3]) for i in range(3)) + (1.0,)


def luminance(rgb):
    def lin(c):
        c /= 255
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
    return 0.2126 * lin(rgb[0]) + 0.7152 * lin(rgb[1]) + 0.0722 * lin(rgb[2])


def contrast(a, b):
    """The WCAG 2 contrast ratio of two solid colours."""
    la, lb = luminance(a), luminance(b)
    return (max(la, lb) + 0.05) / (min(la, lb) + 0.05)


class ContrastMathTest(unittest.TestCase):
    def test_the_ratio_is_the_wcag_one(self):
        self.assertAlmostEqual(contrast(colour("#000000"), colour("#ffffff")), 21.0, places=2)
        self.assertAlmostEqual(contrast(colour("#767676"), colour("#ffffff")), 4.54, places=2)
        self.assertEqual(over(colour("rgba(0, 0, 0, 0.5)"), colour("#ffffff"))[:3], (127.5, 127.5, 127.5))


class LevelTokensTest(unittest.TestCase):
    def setUp(self):
        self.themes = themes()

    def test_six_tokens_in_each_theme_and_the_greys_are_gone(self):
        css = read("tokens.css")
        for theme, t in self.themes.items():
            for level in LEVELS:
                for name in (f"--diff-{level}", f"--diff-{level}-ink"):
                    with self.subTest(theme=theme, token=name):
                        self.assertRegex(t.get(name, ""), r"^#[0-9a-f]{6}$")
                        self.assertEqual(css.count(name + ":"), 2)
        # The three steps of grey they replace are not left behind for a later edit to pick up.
        for name in ("--fill-easy", "--fill-mid", "--fill-hard"):
            for sheet in ("tokens.css", "ui.css", "app.css", "landing.css"):
                self.assertNotIn(name, read(sheet), sheet)

    def test_the_word_reaches_4_5_to_1_on_everything_it_sits_on(self):
        for theme, t in self.themes.items():
            for level in LEVELS:
                ink = colour(t[f"--diff-{level}-ink"])
                for ground in GROUNDS:
                    g = colour(t[ground])
                    with self.subTest(theme=theme, level=level, ground=ground):
                        self.assertGreaterEqual(contrast(ink, g), 4.5)                           # in a list row
                        self.assertGreaterEqual(contrast(ink, over(colour(t["--well"]), g)), 4.5)  # in a tag
                with self.subTest(theme=theme, level=level, ground="--surface-3"):
                    self.assertGreaterEqual(contrast(ink, colour(t["--surface-3"])), 4.5)           # the landing page's larger tag

    def test_the_dot_and_the_bar_reach_3_to_1_on_everything_they_sit_on(self):
        for theme, t in self.themes.items():
            for level in LEVELS:
                fill = colour(t[f"--diff-{level}"])
                for ground in GROUNDS:
                    g = colour(t[ground])
                    with self.subTest(theme=theme, level=level, ground=ground):
                        self.assertGreaterEqual(contrast(fill, g), 3.0)
                        self.assertGreaterEqual(contrast(fill, over(colour(t["--well"]), g)), 3.0)
                with self.subTest(theme=theme, level=level, ground="--surface-3"):
                    self.assertGreaterEqual(contrast(fill, colour(t["--surface-3"])), 3.0)
                # A segment also ends against the bar's own track, which shows in the gap between segments.
                for ground in BAR_GROUNDS:
                    with self.subTest(theme=theme, level=level, track_over=ground):
                        self.assertGreaterEqual(contrast(fill, over(colour(t["--track"]), colour(t[ground]))), 3.0)

    def test_the_three_are_not_told_apart_by_lightness_so_the_bar_keeps_a_gap(self):
        # Teal, amber and pink of similar strength cannot reach 3:1 against each other. That is why
        # the segments are separated by a gap and named in a key; this test records it, so nobody
        # later removes the gap thinking the colours carry the difference alone.
        for theme, t in self.themes.items():
            fills = [colour(t[f"--diff-{level}"]) for level in LEVELS]
            self.assertLess(min(contrast(fills[0], fills[1]), contrast(fills[1], fills[2])), 3.0, theme)
        js = read("app.js")
        bar = block(js, "// Easy, Medium, Hard: one bar", "} else $(\"emhBody\")")
        # In the app each difficulty has a bar of its own, one under the other, so no two of the colours
        # touch: the row and the word beside it tell them apart. The widths come from levelBars (run
        # under node in tests/level_harness.js): the largest count fills the row and a count above 0
        # never falls under the minimum, so a few Hard among hundreds solved are still drawn.
        self.assertIn("const bars = levelBars(parts.map(p => p[1]))", bar)
        self.assertIn('const bar = (cls, w) => s("svg", {class: "emh-bar", viewBox: `0 0 ${BAR_W} 10`, preserveAspectRatio: "none", "aria-hidden": "true", focusable: "false"}, w ? s("rect", {class: cls, width: w.toFixed(2), height: 10}) : null);', bar)
        self.assertIn('el("div", {class: "mix-row"}, el("div", {class: "emh-k " + cls}, el("b", null, String(n)), el("span", null, el("i"), name)), bar(cls, bars[i]))', bar)
        self.assertEqual(bar.count('s("rect"'), 1)                          # one bar per row, never two colours in one picture
        self.assertNotRegex(bar, r"Math\.max\(0\.1|all / \d+|\bgap\b = ")
        # The landing page's fixed example is still one bar in three segments, laid out by barSegments.
        self.assertIn("const BAR_W = 400, BAR_GAP = 3, BAR_MIN = 6;", block(js, "// bar:begin", "// bar:end"))
        # The landing page's fixed example: 222, 98 and 8 of 328, each segment ending 3 units before the next.
        svg = block(read("index.html"), '<svg class="emh-bar"', "</svg>")
        self.assertIn('<rect class="e" width="219" height="14"/><rect class="m" x="222" width="95" height="14"/><rect class="h" x="320" width="8" height="14"/>', svg)


class LevelColourUseTest(unittest.TestCase):
    """Where the colours may appear, and that a word always comes with them."""

    def setUp(self):
        self.ui, self.app, self.landing, self.page, self.js = read("ui.css"), read("app.css"), read("landing.css"), read("index.html"), read("app.js")

    def test_no_raw_colour_outside_the_tokens(self):
        rules = block(self.ui, "/* Difficulty:", ".hint-meta {") + block(self.ui, "/* Easy, Medium, Hard */", "/* what stands out */")
        self.assertNotRegex(rules, r"#[0-9a-fA-F]{3,8}\b|rgba?\(|hsla?\(")
        tokens = read("tokens.css")
        for name in set(re.findall(r"var\((--[a-z0-9-]+)\)", rules)):
            self.assertGreaterEqual(tokens.count(name + ":"), 2, f"{name} must be set in both themes")
        # Nothing in the page or the scripts names a colour for a difficulty; classes do it.
        self.assertNotIn("--diff-", self.page)
        self.assertNotIn("--diff-", self.js)
        self.assertNotIn("style=", block(self.js, "// level:begin", "// level:end"))

    def test_the_colours_are_used_for_difficulty_marks_and_nothing_else(self):
        allowed = re.compile(r"^\.(lvl-(easy|medium|hard)(::before)?|emh-bar \.[emh]|emh-k(\.[mh])? i) \{[^}]*\b(color|background|fill): var\(--diff-[a-z-]+\);[^}]*\}$")
        seen = 0
        for sheet in (self.ui, self.app, self.landing):
            for line in sheet.splitlines():
                if "--diff-" in line:
                    seen += 1
                    with self.subTest(line=line.strip()[:90]):
                        self.assertRegex(line, allowed)
        self.assertEqual(seen, 12)   # word and dot for each of three marks, a segment and a key swatch for each of three
        # Each class takes the token of its own name: Easy is never drawn in the Hard colour.
        for level in LEVELS:
            self.assertIn(f".lvl-{level} {{ color: var(--diff-{level}-ink); }}", self.ui)
            self.assertIn(f".lvl-{level}::before {{ background: var(--diff-{level}); }}", self.ui)
            self.assertIn(f".emh-bar .{level[0]} {{ fill: var(--diff-{level}); }}", self.ui)
        self.assertIn(".emh-k i { width: 10px; height: 10px; border-radius: 3px; background: var(--diff-easy); flex: none; }", self.ui)
        self.assertIn(".emh-k.m i { background: var(--diff-medium); }", self.ui)
        self.assertIn(".emh-k.h i { background: var(--diff-hard); }", self.ui)

    def test_the_mark_is_a_dot_and_the_word_not_a_filled_pill(self):
        # Solved, errors and the accent are words, icons and filled shapes elsewhere on the page. A
        # difficulty is only ever a small round dot with its word, so a red Hard is not read as an error.
        mark = block(self.ui, "/* Difficulty:", ".hint-meta {")
        self.assertIn('.lvl-easy::before, .lvl-medium::before, .lvl-hard::before { content: ""; flex: none;', mark)
        self.assertIn("border-radius: 50%;", mark)
        # In a line of text the mark is inline, so its word shares the baseline of the words after it (as an
        # inline flex box the word sat 1 px low). The dot is an inline block with its own margin; a tag centres it.
        self.assertIn(".lvl-easy, .lvl-medium, .lvl-hard { white-space: nowrap; }", mark)
        self.assertNotRegex(mark, r"\.lvl-[a-z]+(, \.lvl-[a-z]+)* \{[^}]*display:")
        dot = re.search(r"\.lvl-easy::before, \.lvl-medium::before, \.lvl-hard::before \{([^}]*)\}", mark).group(1)
        for rule in ("display: inline-block;", "margin-right: 0.45em;", "vertical-align: 0.08em;"):
            self.assertIn(rule, dot)
        self.assertRegex(self.ui, r"\.tag \{ display: inline-flex; align-items: center;")
        self.assertNotRegex(mark, r"background: var\(--diff-[a-z]+-ink\)")
        self.assertNotRegex(mark, r"\.lvl-[a-z]+ \{[^}]*background")
        for sheet in (self.ui, self.app, self.landing):
            self.assertNotRegex(sheet, r"(--danger|--ok|--acc)[a-z-]*\)[^}]*--diff-|--diff-[^}]*(--danger|--ok|--acc)")

    def test_every_coloured_mark_in_the_page_has_its_word(self):
        marks = re.findall(r'<span class="([^"]*\blvl-(easy|medium|hard)\b[^"]*)">([^<]*)</span>', self.page)
        self.assertEqual(len(marks), 14)
        for classes, level, word in marks:
            with self.subTest(classes=classes):
                self.assertEqual(word, WORDS[level])
                self.assertIn(classes, (f"tag lvl lvl-{level}", f"lvl lvl-{level}"))
        self.assertEqual(sum(c.startswith("tag ") for c, _, _ in marks), 9)       # today's problem and the hint cards
        self.assertEqual(self.page.count("lvl-"), len(marks))                     # no coloured mark without text inside it
        # The landing page's example queue rows are built as the app builds a Practice row (queueRow in
        # app.js): the mark inside the <small>, then the topic. None is left as a plain grey word.
        rows = re.findall(r'<li class="prow"><span class="prow-t"><b>[^<]+</b><small>(.*?)</small>', self.page)
        self.assertEqual(len(rows), 5)
        for row in rows:
            with self.subTest(row=row):
                self.assertRegex(row, r'^<span class="lvl lvl-(easy|medium|hard)">(Easy|Medium|Hard)</span> \u00B7 [A-Z][A-Za-z -]+$')
        self.assertNotRegex(self.page, r"<small>\s*(Easy|Medium|Hard)\b")
        # No difficulty tag is left in the old plain form.
        self.assertNotRegex(self.page, r'<span class="tag">(Easy|Medium|Hard)</span>')
        # The landing page's larger tag keeps the difficulty colour instead of forcing the ink colour over it.
        self.assertIn(".demo-panel .tag:not(.lvl) { color: var(--ink); }", self.landing)
        self.assertNotRegex(self.landing, r"\.demo-panel \.tag \{[^}]*color:")

    def test_the_bar_keeps_its_words_for_eyes_and_for_a_screen_reader(self):
        bar = block(self.js, "// Easy, Medium, Hard: one bar", "// Solved outside your goal")
        self.assertIn('el("figcaption", {class: "vh"}, `Easy ${d.Easy}, Medium ${d.Medium}, Hard ${d.Hard}. Medium and Hard together are', bar)
        self.assertIn('parts = [["e", d.Easy, "Easy"], ["m", d.Medium, "Medium"], ["h", d.Hard, "Hard"]]', bar)
        self.assertIn('el("div", {class: "emh-k " + cls}, el("b", null, String(n)), el("span", null, el("i"), name))', bar)
        self.assertIn('"aria-hidden": "true"', bar)                               # the picture is hidden; the caption says it
        self.assertIn("No difficulty counts saved.", bar)
        # The landing page's example: a swatch never stands without its word, and the tile's caption says the split.
        tile = block(self.page, '<li class="tile t-emh"', "</li>")
        self.assertEqual(re.findall(r"<span><i></i>([^<]+)</span>", tile), ["Easy", "Medium", "Hard"])
        self.assertIn("How your solved problems split. Here, two in three are Easy.", tile)
        # The counts on the landing page are ink, not difficulty-coloured numerals.
        self.assertNotRegex(self.landing, r"\.v-emh \.emh-k[^{]* b \{[^}]*color")

    def test_every_difficulty_the_app_draws_goes_through_the_one_helper(self):
        self.assertEqual(self.js.count("function levelMark("), 1)
        self.assertIn('levelMark(p.difficulty, true), topic ? el("span", {class: "tag"}, topic) : null', self.js)   # today's problem and hint cards
        self.assertIn('levelMark(p.difficulty, true), ...shown.map(t => el("span", {class: "tag"}, t))', self.js)   # LeetCode's daily problem
        self.assertEqual(self.js.count("levelMark(p.difficulty)"), 3)                                              # a queue row, a solved row and a row of a LeetCode list
        self.assertEqual(self.js.count("levelMark("), 6)
        # p.difficulty is not written into the page any other way.
        for line in self.js.splitlines():
            if re.search(r"\bp\.difficulty", line):
                with self.subTest(line=line.strip()[:90]):
                    self.assertIn("levelMark(p.difficulty", line)
        self.assertNotIn("lvl-", self.js.replace(block(self.js, "// level:begin", "// level:end"), ""))


class LevelMarkTest(unittest.TestCase):
    """levelMark in app.js, run under node (tests/level_harness.js)."""

    def test_node_is_present_where_it_must_be(self):
        if os.environ.get("CI"):
            self.assertIsNotNone(NODE, "node is not installed, so the difficulty mark was not tested")

    @unittest.skipUnless(NODE, "node is not installed")
    def test_the_mark_holds(self):
        done = subprocess.run([NODE, str(pathlib.Path(__file__).parent / "level_harness.js")], capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        results = json.loads(done.stdout)
        self.assertGreaterEqual(len(results), 6)
        for case in results:
            with self.subTest(case["name"]):
                self.assertTrue(case["ok"], case.get("error"))


if __name__ == "__main__":
    unittest.main()
