"""Tests for scripts/stale_compiler_caches.py and for the workflow that uses it.

Run from the repo root:  python3 -m unittest discover -s scripts/tests -t scripts
"""
import json
import re
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts/stale_compiler_caches.py"
WORKFLOW = ROOT / ".github/workflows/compiler-cache-cleanup.yml"
BASE = "refs/heads/baseline-2.5.4"
LINUX, WINDOWS = "ccache-Linux-amd64", "ccache-windows-x64-clang"


def stale(*entries):
    """The ids to delete, of (id, key, ref) entries."""
    lines = "".join(json.dumps({"id": i, "key": k, "ref": r}) + "\n" for i, k, r in entries)
    run = subprocess.run([sys.executable, str(SCRIPT), "--base", BASE], input=lines,
                         capture_output=True, text=True, check=True)
    return [int(line) for line in run.stdout.split()]


class StaleCompilerCaches(unittest.TestCase):
    def test_keeps_the_newest_of_each_platform(self):
        self.assertEqual(stale((1, f"{LINUX}-100-1", BASE), (2, f"{LINUX}-300-1", BASE), (3, f"{LINUX}-200-1", BASE),
                               (4, f"{WINDOWS}-50-1", BASE), (5, f"{WINDOWS}-40-1", BASE)), [1, 3, 5])

    def test_compares_run_numbers_as_numbers(self):
        self.assertEqual(stale((1, f"{LINUX}-999-1", BASE), (2, f"{LINUX}-1000-1", BASE)), [1])

    def test_a_second_attempt_is_newer(self):
        self.assertEqual(stale((1, f"{LINUX}-100-2", BASE), (2, f"{LINUX}-100-1", BASE)), [2])

    def test_deletes_copies_no_other_branch_can_load(self):
        self.assertEqual(stale((1, f"{LINUX}-100-1", BASE), (2, f"{LINUX}-900-1", "refs/heads/refs/tags/qfs-2.5.4-3"),
                               (3, f"{WINDOWS}-900-1", "refs/pull/48/merge")), [2, 3])

    def test_without_a_copy_on_the_base_branch_the_others_still_go(self):
        self.assertEqual(stale((1, f"{WINDOWS}-900-1", "refs/pull/48/merge")), [1])

    def test_leaves_every_other_cache_alone(self):
        self.assertEqual(stale((1, "linux-clang-cache-orcaslicer_deps-build-7e10", BASE),
                               (2, "windows-x64-clang-cache-orcaslicer_deps-build-88b6", "refs/pull/48/merge"),
                               (3, "gitleaks-cache-8.24.3-linux-x64", BASE), (4, "ccache-by-hand", BASE)), [])

    def test_no_caches(self):
        self.assertEqual(stale(), [])


class CleanupWorkflow(unittest.TestCase):
    def setUp(self):
        self.code = "\n".join(line for line in WORKFLOW.read_text(encoding="utf-8").splitlines()
                              if not line.lstrip().startswith("#"))

    def test_follows_every_workflow_that_saves_a_compiler_cache(self):
        listed = re.search(r"(?m)^    workflows:\n((?:      - .*\n)+)", self.code)
        self.assertIsNotNone(listed)
        names = {line.strip()[2:] for line in listed[1].splitlines()}
        expected = {re.search(r"(?m)^name: (.*)$", (WORKFLOW.parent / f).read_text(encoding="utf-8"))[1]
                    for f in ("linux-arc-baseline.yml", "windows-x64.yml", "qfs-release.yml")}
        self.assertEqual(names, expected)

    def test_its_write_token_never_meets_other_code(self):
        # A pull request can change what it builds, but not what runs here.
        self.assertRegex(self.code, r"(?m)^permissions: \{\}$")
        self.assertEqual(re.findall(r"\S+: write", self.code), ["actions: write"])
        self.assertNotRegex(self.code, r"\bsecrets\b|head_sha|head_branch|\bref:|download-artifact")
        self.assertRegex(self.code, r"runs-on: ubuntu-latest")
        self.assertRegex(self.code, r"github\.event\.workflow_run\.event != 'pull_request'")
        for action in re.findall(r"uses:\s*(\S+)", self.code):
            self.assertRegex(action, r"@[0-9a-f]{40}$")


if __name__ == "__main__":
    unittest.main()
