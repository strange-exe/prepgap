"""The page's palette, type and base styles ("Instrument").

The page takes its colours from two blocks in tokens.css that apply under html.in-app, a class index.html carries from
the first byte: the landing page, the loader and the app share one identity. These tests keep three promises: the
landing page gets that identity through the tokens only (no colour or typeface of its own), no colour of the old
palette can leak into the page through a token that was not set again, and the pairs of colours it relies on reach
the contrast WCAG AA asks for.
"""
import pathlib
import re
import unittest

from test_levels import LEVELS, block, colour, contrast, themes

STATIC = pathlib.Path(__file__).parent.parent / "prepgap" / "static"
MARK = "/* ================= Instrument: the signed-in identity ================= */"
DARK = 'html.in-app, html.in-app[data-theme="light"] .plate {'
LIGHT = 'html.in-app[data-theme="light"], html.in-app:not([data-theme="light"]) .plate {'
# Old-palette tokens the app may keep: difficulty marks and the danger colours are the same in both designs.
KEPT = re.compile(r"^--(diff-[a-z-]+|danger|danger-fill|on-danger)$")


def read(name):
    return (STATIC / name).read_text(encoding="utf-8")


def scoped():
    """{"dark": {token: value}, "light": {...}} from the two html.in-app blocks of tokens.css."""
    css = read("tokens.css")
    return {name: dict(re.findall(r"(--[a-z0-9-]+):\s*([^;]+);", block(css, start, "\n}")))
            for name, start in (("dark", DARK), ("light", LIGHT))}


def instrument():
    css = read("app.css")
    return css[css.index(MARK):]


def rules(css):
    """(selector, body) for every rule, with @media wrappers opened up and comments dropped."""
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    css = re.sub(r"@media[^{]*\{", "", css)
    return [(sel.strip(), body) for sel, body in re.findall(r"([^{}]+)\{([^{}]*)\}", css)]


class ScopeTest(unittest.TestCase):
    def test_the_palette_applies_under_html_in_app_which_the_page_carries_from_the_first_byte(self):
        css = read("tokens.css")
        self.assertEqual(css.count(DARK), 1)
        self.assertEqual(css.count(LIGHT), 1)
        self.assertLess(css.index(DARK), css.index(LIGHT))                 # the light block must win where both match
        self.assertLess(css.index(':root[data-theme="light"], .t-light'), css.index(DARK))
        # Every rule added to tokens.css for the app is under html.in-app; nothing new is said about :root.
        tail = css[css.index("/* ---- The signed-in app"):css.index("*, *::before, *::after { box-sizing")]
        for sel, _ in rules(tail):
            for part in sel.split(","):
                with self.subTest(selector=part.strip()):
                    self.assertRegex(part.strip(), r"^(html\.in-app|:where\(html\.in-app\))")

    def test_the_page_carries_the_identity_from_the_first_byte(self):
        page = read("index.html")
        self.assertIn('<html lang="en" class="in-app">', page)             # static: no flash of another palette, also without JS
        self.assertEqual(page.count("in-app"), 1)
        js = read("app.js")
        self.assertNotIn("in-app", js)                                      # nothing toggles it any more
        show = block(js, "function showView(name) {", "\n}")
        self.assertIn("paintTheme();", show)                                # the browser bar follows the palette
        for name in ("theme.js", "landing.js", "net.js"):
            self.assertNotIn("in-app", read(name), name)

    def test_the_landing_uses_the_identity_through_tokens_only(self):
        ui = read("ui.css")
        for word in ("in-app", "Archivo", "--signal", "--font-app", "--plate-shadow", ".plate "):
            with self.subTest(sheet="ui.css", word=word):
                self.assertNotIn(word, ui)
        land = read("landing.css")
        for word in ("in-app", "Archivo", "--font-app", "color: var(--signal)"):
            with self.subTest(sheet="landing.css", word=word):
                self.assertNotIn(word, land)
        # No colour of its own: shades are mixed from tokens (black and transparent are the only keywords it mixes in).
        self.assertNotRegex(re.sub(r"/\*.*?\*/", "", land, flags=re.S), r"#[0-9a-fA-F]{3,8}\b|rgba?\(|hsla?\(")
        keywords = re.findall(r"color-mix\(in srgb, ([a-z]+) ", land) + re.findall(r", ([a-z]+)\)", " ".join(re.findall(r"color-mix\([^;]*", land)))
        self.assertGreater(len(keywords), 3)
        for name in keywords:
            self.assertIn(name, ("black", "transparent"))
        page = read("index.html")
        self.assertEqual(page.count("Archivo"), 1)                          # named once: the preload of the one typeface
        self.assertIn('<link rel="preload" href="/fonts/ArchivoVariable.woff2" as="font" type="font/woff2" crossorigin>', page)
        landing = page[page.index('<div class="land" id="landing">'):page.index('<div class="pg app" id="appView"')]
        self.assertEqual(len(re.findall(r'class="(?:[^"]* )?plate[ "]', landing)), 1)   # the Today plate: one plate per screen

    def test_the_app_typeface_is_named_only_under_in_app(self):
        css = read("tokens.css")
        self.assertIn('url("/fonts/ArchivoVariable.woff2") format("woff2")', css)
        self.assertIn("font-stretch: 62% 125%;", css)                       # the width axis: titles and figures use the wide cut
        # Named twice: the app's --font-app, and the base --font, which no longer falls back to Inter (removed).
        self.assertEqual(css.count('"Archivo",'), 2)
        self.assertNotIn("Inter", css)
        self.assertIn('--font-app: "Archivo", "Archivo fallback", "Helvetica Neue", Helvetica, Arial, sans-serif;',
                      block(css, "html.in-app {\n  --font-app", "\n}"))
        for name in ("app.css", "ui.css", "landing.css"):
            self.assertNotIn("Archivo", read(name), name)


class CoverageTest(unittest.TestCase):
    def test_both_blocks_set_the_same_tokens(self):
        s = scoped()
        self.assertEqual(sorted(s["dark"]), sorted(s["light"]))
        self.assertGreater(len(s["dark"]), 30)

    def test_no_old_palette_colour_reaches_the_app(self):
        # A colour token the app's sheets read must be set again for the app (or be one of the few kept on purpose).
        # The landing page is under the same identity, so what landing.css reads is checked too.
        old = set(themes()["dark"]) | set(themes()["light"])
        tokens = read("tokens.css")
        base = tokens[tokens.index("*, *::before, *::after { box-sizing"):]
        used = set(re.findall(r"var\((--[a-z0-9-]+)", read("ui.css") + read("app.css") + read("landing.css") + base))
        s = scoped()
        for name in sorted(old & used):
            if KEPT.match(name):
                continue
            for theme in ("dark", "light"):
                with self.subTest(token=name, theme=theme):
                    self.assertIn(name, s[theme])

    def test_difficulty_colours_are_not_set_again(self):
        s = scoped()
        for theme in s:
            self.assertFalse([n for n in s[theme] if n.startswith("--diff-")])

    def test_every_token_the_app_rules_read_exists(self):
        tokens = read("tokens.css")
        for name in sorted(set(re.findall(r"var\((--[a-z0-9-]+)", instrument()))):
            with self.subTest(token=name):
                self.assertIn(name + ":", tokens)

    def test_the_scale_has_no_text_under_13_px(self):
        scale = block(read("tokens.css"), "html.in-app {\n  --font-app", "\n}")
        sizes = [int(n) for n in re.findall(r"--t-[a-z]+: (\d+)px", scale)]
        self.assertEqual(sizes, [13, 15, 17, 20, 28, 56, 128])
        # The phone tab labels were the last text under 13 px (11 px); they are 13 px now (test_ux).
        small = [(sel, m) for sel, body in rules(instrument()) for m in re.findall(r"font-size: (\d+(?:\.\d+)?)px", body) if float(m) < 13]
        self.assertEqual(small, [])


class ContrastTest(unittest.TestCase):
    """Computed from the token values. The plate on a dark page has the light block's values, and the reverse."""

    def setUp(self):
        self.s, self.old = scoped(), themes()

    def pair(self, theme, fg, bg):
        get = lambda n: colour(self.s[theme].get(n) or self.old[theme][n])
        return contrast(get(fg), get(bg))

    def test_text_reaches_4_5_to_1(self):
        for theme in ("dark", "light"):
            for fg in ("--ink", "--ink-2", "--ink-3"):
                for bg in ("--bg", "--well"):
                    with self.subTest(theme=theme, fg=fg, bg=bg):
                        self.assertGreaterEqual(self.pair(theme, fg, bg), 4.5)
            for fg, bg in (("--bg", "--ink"), ("--bg", "--ink-2"), ("--danger", "--bg"), ("--danger", "--well"), ("--on-danger", "--danger-fill")):
                with self.subTest(theme=theme, fg=fg, bg=bg):
                    self.assertGreaterEqual(self.pair(theme, fg, bg), 4.5)   # primary button and its hover, errors, the danger button
            for level in LEVELS:
                with self.subTest(theme=theme, level=level):
                    self.assertGreaterEqual(self.pair(theme, f"--diff-{level}-ink", "--bg"), 4.5)

    def test_edges_and_fills_reach_3_to_1(self):
        for theme in ("dark", "light"):
            for fg, bg in (("--edge", "--bg"), ("--edge", "--well"), ("--ctl-line", "--bg"), ("--ctl-line", "--well"), ("--signal", "--bg"),
                           ("--met", "--bg"), ("--fill-met", "--bg"), ("--danger-fill", "--bg")):
                with self.subTest(theme=theme, fg=fg, bg=bg):
                    self.assertGreaterEqual(self.pair(theme, fg, bg), 3.0)
            for level in LEVELS:
                with self.subTest(theme=theme, level=level):
                    self.assertGreaterEqual(self.pair(theme, f"--diff-{level}", "--bg"), 3.0)

    def test_hairlines_are_never_the_only_edge_of_a_control(self):
        # --hair, --hair-2 and --track are under 3:1 by design (decoration). A text field, a button outline, a
        # segmented control and an empty track are drawn with --edge or --ctl-line instead.
        for theme in ("dark", "light"):
            self.assertLess(self.pair(theme, "--hair-2", "--bg"), 3.0)
        css = instrument()
        for sel in (".app .btn-quiet, .app .btn-line {", ".app .seg, .app .seg-r {", ".app .icon-btn {", ".app .fix-sh {", ".app .tb.gs {", ".app .rung {"):
            with self.subTest(rule=sel):
                self.assertIn("var(--edge)", block(css, sel, "}"))
        for sel in (".app .btn-quiet", ".app .input", ".app .seg", ".app .rung", ".app .meter", ".app .tb", ".app .progress"):
            for s, body in rules(css):
                if s.startswith(sel):
                    with self.subTest(rule=s):
                        self.assertNotRegex(body, r"(box-shadow|border|outline|stroke)[^;]*var\(--(hair|hair-2|track)\)")

    def test_difficulty_words_are_kept_off_the_well(self):
        # On the light theme's well the Easy and Medium words fall under 4.5:1, so nothing that holds a difficulty
        # mark is filled with it: a tag is plain text and an opened list of problems stays on the ground.
        measured = [self.pair("light", f"--diff-{level}-ink", "--well") for level in ("easy", "medium")]
        self.assertTrue(all(c < 4.5 for c in measured), measured)           # why the rule exists; if this changes, the rule can go
        css = instrument()
        self.assertIn("background: none;", block(css, ".app .tag {", "}"))
        self.assertIn("background: none;", block(css, ".app .more-l {", "}"))
        self.assertIn("background: none;", block(css, ".app .prow-h, .app .cf-r {", "}"))

    def test_the_signal_colour_is_a_fill_and_never_text(self):
        for name in ("app.css", "tokens.css", "landing.css"):
            for sel, body in rules(read(name)):
                with self.subTest(sheet=name, rule=sel[:60]):
                    self.assertNotRegex(body, r"(?<![a-z-])color: var\(--signal\)")
        self.assertNotIn("--signal", read("app.js"))
        self.assertNotIn("--signal", read("index.html"))


class InstrumentRulesTest(unittest.TestCase):
    def setUp(self):
        self.css = instrument()

    def test_the_section_is_the_end_of_the_sheet_and_every_rule_is_scoped_to_the_app(self):
        self.assertEqual(read("app.css").count(MARK), 1)
        for sel, _ in rules(self.css):
            for part in sel.split(","):
                part = part.strip()
                with self.subTest(selector=part):
                    self.assertRegex(part, r"^(\.app\b|html\.in-app |html\.motion \.app |\.plate$)")

    def test_colours_come_from_the_tokens(self):
        self.assertNotRegex(re.sub(r"/\*.*?\*/", "", self.css, flags=re.S), r"#[0-9a-fA-F]{3,8}\b|rgba?\(|hsla?\(")
        self.assertNotIn("--diff-", self.css)                               # difficulty colours stay on difficulty marks (test_levels)

    def test_nothing_new_moves_unless_motion_is_allowed(self):
        for sel, body in rules(self.css):
            if "transition" in body or "animation" in body:
                with self.subTest(rule=sel[:60]):
                    self.assertTrue(all(p.strip().startswith("html.motion ") for p in sel.split(",")))
                    self.assertNotRegex(body, r"transition: (?!transform|opacity|background-color)")

    def test_the_shared_primitives_exist(self):
        for sel in (".plate {", ".app .rule-h, .app .card-h", ".app .cells {", ".app details.fold > summary", ".app .seg, .app .seg-r {",
                    ".app .card { background: none; border: 0; border-radius: 0; box-shadow: none; padding: 0; }"):
            with self.subTest(rule=sel):
                self.assertIn(sel, self.css)
        plate = block(self.css, ".plate {", "}")
        for part in ("background: var(--bg);", "color: var(--ink);", "border-radius: var(--r-plate);", "box-shadow: var(--plate-shadow);"):
            self.assertIn(part, plate)
        # A fold is told apart by its sign and its label, and the sign is drawn, not a font glyph.
        self.assertIn(".app details.fold[open] > summary::after", self.css)
        self.assertIn(".app details.fold > summary::-webkit-details-marker { display: none; }", self.css)

    def test_the_chosen_segment_is_ink_and_a_keyboard_user_can_see_where_they_are(self):
        self.assertIn('.app .seg button[aria-selected="true"], .app .seg-r input:checked + span { background: var(--ink); color: var(--bg);', self.css)
        self.assertIn(".seg-r input:focus-visible + span { outline: 2px solid var(--ink); outline-offset: 2px; }", read("app.css"))
        focus = read("tokens.css")
        self.assertIn(":where(html.in-app) :focus-visible { outline: 2px solid var(--ink); outline-offset: 2px; border-radius: 4px; }", focus)
        self.assertNotRegex(self.css, r"outline: (none|0)\b")               # the new rules never take a focus ring away

    def test_phone_controls_are_big_enough_and_fields_do_not_zoom(self):
        tokens = read("tokens.css")
        self.assertIn("html.in-app { --t-figure: 104px; --t-display: 32px; --t-title: 24px; --ctl-h: 44px; --r-plate: 12px; }", tokens)
        phone = self.css[self.css.rindex("@media (max-width: 734px) {"):]
        self.assertIn(".app .input, .app .select, .app .area, html.in-app .dialog .input { font-size: 16px; }", phone)   # 16 px: iOS does not zoom on focus
        self.assertIn('.app .btn-sm:not([aria-busy="true"])::after { content: ""; position: absolute; inset: -6px 0; }', phone)   # 32 px button, 44 px target
        self.assertIn("html.in-app .toast-b, html.in-app .toast-x { min-width: 44px; min-height: 44px; }", phone)
        self.assertIn("min-height: 60px;", block(phone, ".app .side-nav a {", "}"))
        self.assertIn("min-height: 60px;", block(phone, ".app .side-foot .side-acct {", "}"))
        self.assertIn("backdrop-filter: none;", block(phone, ".app .shell > .side {", "}"))


if __name__ == "__main__":
    unittest.main()
