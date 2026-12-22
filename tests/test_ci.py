"""Static guards on the GitHub Actions workflow.

The workflow runs on pull requests from strangers, so the properties that keep
that safe are pinned here: a read-only token, no secrets, no privileged
trigger, and actions pinned to a commit. The file is read as text (the project
has no YAML parser among its requirements), so these are pattern checks, not a
full parse.
"""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WORKFLOWS = ROOT / ".github" / "workflows"
CI = WORKFLOWS / "ci.yml"


def code(text: str) -> str:
    """The workflow without its comments (no '#' occurs inside a value here)."""
    return "\n".join(line.split("#", 1)[0].rstrip() for line in text.splitlines())


class WorkflowTest(unittest.TestCase):
    def setUp(self):
        self.raw = CI.read_text(encoding="utf-8")
        self.text = code(self.raw)

    def test_runs_on_pull_requests_and_on_pushes_to_main(self):
        self.assertRegex(self.text, r"(?m)^on:\n  pull_request:\n  push:\n    branches: \[main\]$")

    def test_the_token_can_only_read(self):
        self.assertRegex(self.text, r"(?m)^permissions:\n  contents: read\n\n")
        self.assertEqual(self.text.count("permissions:"), 1, "a job must not widen the token")
        self.assertNotIn("write", self.text)

    def test_no_workflow_uses_a_secret_or_a_privileged_trigger(self):
        for path in sorted(WORKFLOWS.glob("*.y*ml")):
            text = code(path.read_text(encoding="utf-8"))
            with self.subTest(path.name):
                self.assertNotIn("secrets.", text)
                self.assertNotIn("pull_request_target", text)
                self.assertNotIn("workflow_run", text)
                # Text a stranger controls (a title, a branch name) must never
                # be pasted into a shell command.
                self.assertNotRegex(text, r"\$\{\{\s*github\.(event|head_ref)")

    def test_every_action_is_pinned_to_a_commit_and_names_its_release(self):
        for path in sorted(WORKFLOWS.glob("*.y*ml")):
            lines = [l for l in path.read_text(encoding="utf-8").splitlines() if "uses:" in l]
            with self.subTest(path.name):
                self.assertTrue(lines)
                for line in lines:
                    self.assertRegex(line, r"uses: [\w.-]+/[\w./-]+@[0-9a-f]{40} # v\d+\.\d+\.\d+$")

    def test_superseded_runs_are_cancelled_and_a_run_cannot_hang(self):
        self.assertRegex(self.text, r"(?m)^concurrency:\n  group: \S.*\n  cancel-in-progress: true$")
        self.assertRegex(self.text, r"(?m)^    timeout-minutes: \d+$")

    def test_the_checks_a_contributor_is_asked_for_are_run(self):
        for command in ("python -m pip install -r requirements.txt",
                        "python -m compileall -q prepgap tests",
                        "python -m unittest discover -s tests",
                        "node --check"):
            self.assertIn(command, self.text)
        self.assertRegex(self.text, r'python-version: "3\.13"')
        # A step that may fail without failing the run would hide a red test.
        self.assertNotIn("continue-on-error", self.text)
        self.assertNotIn("|| true", self.text)

    def test_the_file_is_plain_text_with_unix_line_endings(self):
        self.assertNotIn("\r", self.raw)
        self.assertNotIn("\t", self.raw)
        self.assertTrue(self.raw.isascii())
        self.assertTrue(self.raw.endswith("\n"))


class DocsTest(unittest.TestCase):
    def test_contributing_and_the_readme_point_at_the_workflow(self):
        self.assertIn(".github/workflows/ci.yml", (ROOT / "CONTRIBUTING.md").read_text(encoding="utf-8"))
        self.assertIn("actions/workflows/ci.yml/badge.svg", (ROOT / "README.md").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
