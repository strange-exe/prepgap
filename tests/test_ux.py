"""Guards for interface behaviour that has no server side to test.

These read the page's own files and check that a fix is still in them. They
cannot prove the page behaves (a browser does that); they stop a later edit
from quietly undoing something that was found broken in a browser once.
Nothing here uses the network.
"""
import pathlib
import re
import unittest

STATIC = pathlib.Path(__file__).parent.parent / "prepgap" / "static"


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


if __name__ == "__main__":
    unittest.main()
