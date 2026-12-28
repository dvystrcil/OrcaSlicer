"""Renovate updates the pinned actions of QFS's own workflows, and nothing else (.github/renovate.json).

The other workflows come from OrcaSlicer: a change there would conflict with its next update. The libraries
in deps/ need a licence review first (scripts/library_watch.py reports the vulnerable ones).
"""
import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS = ROOT / ".github/workflows"


class RenovateConfig(unittest.TestCase):
    def setUp(self):
        self.config = json.loads((ROOT / ".github/renovate.json").read_text(encoding="utf-8"))

    def test_updates_github_actions_only_and_merges_nothing(self):
        self.assertEqual(self.config["enabledManagers"], ["github-actions"])
        self.assertIs(self.config["automerge"], False)

    def test_runs_in_a_fork(self):
        self.assertEqual(self.config["forkProcessing"], "enabled")

    def test_lists_files_that_exist(self):
        self.assertTrue(self.config["includePaths"])
        for path in self.config["includePaths"]:
            self.assertTrue((ROOT / path).is_file(), path)

    def test_lists_every_workflow_that_is_written_for_qfs(self):
        ours = {p.relative_to(ROOT).as_posix() for p in WORKFLOWS.glob("*.yml")
                if re.search(r"dvystrcil/OrcaSlicer|\bqfs\b", p.read_text(encoding="utf-8"))}
        self.assertTrue(ours)
        self.assertEqual(ours, set(self.config["includePaths"]))


if __name__ == "__main__":
    unittest.main()
