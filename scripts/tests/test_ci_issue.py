"""Tests for scripts/ci_issue.py, with a stand-in for gh."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "ci_issue.py"
FAKE_GH = """#!/usr/bin/env python3
import json, os, sys
open(os.environ["LOG"], "a").write(json.dumps(sys.argv[1:]) + "\\n")
if sys.argv[1:3] == ["issue", "list"]:
    print(os.environ["ISSUES"])
"""


class CiIssue(unittest.TestCase):
    def run_script(self, result, issues=()):
        with tempfile.TemporaryDirectory() as tmp:
            gh, log = Path(tmp, "gh"), Path(tmp, "log")
            gh.write_text(FAKE_GH)
            gh.chmod(0o755)
            log.touch()
            env = dict(os.environ, PATH=f"{tmp}:{os.environ['PATH']}", LOG=str(log), ISSUES=json.dumps(list(issues)),
                       GITHUB_REPOSITORY="o/r", GITHUB_REPOSITORY_OWNER="o")
            subprocess.run([sys.executable, str(SCRIPT), "--title", "It failed", "--result", result,
                            "--body", "see run 1"], env=env, check=True, capture_output=True)
            return [json.loads(l) for l in log.read_text().splitlines()]

    def verbs(self, calls):
        return [c[1] for c in calls]

    def test_the_first_failure_opens_an_issue_for_the_owner(self):
        calls = self.run_script("failure", [{"number": 4, "title": "It failed on Windows"}])
        self.assertEqual(self.verbs(calls), ["list", "create"])
        self.assertIn("see run 1", calls[1])
        self.assertEqual(calls[1][calls[1].index("--assignee") + 1], "o")

    def test_the_next_failure_is_a_comment(self):
        calls = self.run_script("failure", [{"number": 7, "title": "It failed"}])
        self.assertEqual(self.verbs(calls), ["list", "comment"])
        self.assertIn("7", calls[1])

    def test_success_closes_it(self):
        calls = self.run_script("success", [{"number": 7, "title": "It failed"}])
        self.assertEqual(self.verbs(calls), ["list", "close"])

    def test_success_without_an_issue_does_nothing(self):
        self.assertEqual(self.verbs(self.run_script("success")), ["list"])

    def test_a_cancelled_or_skipped_run_says_nothing(self):
        for result in ("cancelled", "skipped"):
            self.assertEqual(self.run_script(result), [])


if __name__ == "__main__":
    unittest.main()
