"""The page's request layer (prepgap/static/net.js) and what the page does
while the server is slow, asleep or unreachable.

The free host stops the server after a while without visitors, so the first
request afterwards is slow or is answered by a proxy. net.js is the one place
that decides how long to wait, what may be repeated and what the person is
told. It takes the browser's fetch, timers, clock and online state as
arguments, so NetRulesTest runs it under node (tests/net_harness.js) with
fakes: no network and no real waiting.
"""
import json
import os
import pathlib
import shutil
import subprocess
import unittest

HARNESS = pathlib.Path(__file__).parent / "net_harness.js"
NODE = shutil.which("node")


class NetRulesTest(unittest.TestCase):
    def test_node_is_present_where_it_must_be(self):
        # A machine without node skips the next test. On CI that would hide a
        # broken request layer behind a green run, so there it is a failure.
        if os.environ.get("CI"):
            self.assertIsNotNone(NODE, "node is not installed, so net.js was not tested")

    @unittest.skipUnless(NODE, "node is not installed")
    def test_retry_timeout_offline_and_wording_rules(self):
        done = subprocess.run([NODE, str(HARNESS)], capture_output=True, text=True, timeout=120)
        self.assertEqual(done.returncode, 0, done.stderr)
        results = json.loads(done.stdout)
        self.assertGreaterEqual(len(results), 20)
        for case in results:
            with self.subTest(case["name"]):
                self.assertTrue(case["ok"], case.get("error"))
        # The promises this file's docstring and the README make are each a named case.
        names = " | ".join(case["name"] for case in results)
        for promised in ("a POST is sent exactly once", "retries stop at the budget", "Retry-After is honoured",
                         "aborted at the time limit", "offline: a POST fails at once", "never called slow",
                         "status text and HTML never become the message", "warm asks /healthz once"):
            self.assertIn(promised, names)


if __name__ == "__main__":
    unittest.main()
