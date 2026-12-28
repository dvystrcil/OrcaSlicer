"""What the Windows CI build of QFS must not do (.github/workflows/windows-x64.yml).

Everybody with a GitHub account can download what a run in a public repository uploads, so only the
release workflow (qfs-release.yml) gets the portable zip out of it; any other run uploads test results
only. The inherited installer would uninstall stock OrcaSlicer (dvystrcil/OrcaSlicer#39).
"""
import re
import unittest
from pathlib import Path

WORKFLOWS = Path(__file__).resolve().parents[2] / ".github/workflows"
WORKFLOW = WORKFLOWS / "windows-x64.yml"
RELEASE = WORKFLOWS / "qfs-release.yml"
RELEASE_ZIP = "zip/QualityFirstSlicer_Windows_x64_portable.zip"
TEST_REPORTS = {"ctest_results.xml", "build/tests/**/*.log"}


class WindowsWorkflow(unittest.TestCase):
    def setUp(self):
        lines = WORKFLOW.read_text(encoding="utf-8").splitlines()
        self.lines = [line for line in lines if not line.lstrip().startswith("#")]
        self.code = "\n".join(self.lines)

    def test_gets_no_secrets_and_a_read_only_token(self):
        self.assertNotRegex(self.code, r"\bsecrets\b")
        self.assertNotRegex(self.code, r":\s*(write|write-all)\s*$|id-token")
        self.assertRegex(self.code, r"(?m)^permissions:\n  contents: read$")

    def test_calls_no_inherited_workflow(self):
        # build_orca.yml builds the installer and uploads the program.
        self.assertNotRegex(self.code, r"uses:\s*\./\.github/workflows/")

    def test_makes_no_installer(self):
        self.assertNotRegex(self.code, r"(?i)cpack|nsis|--installer|msix")

    def test_uploads_the_program_for_a_release_only(self):
        uploads = self.code.count("actions/upload-artifact@")
        self.assertGreater(uploads, 0)
        steps = [s for s in re.split(r"(?m)^      - ", self.code) if "actions/upload-artifact@" in s]
        self.assertEqual(len(steps), uploads)
        for step in steps:
            path = re.search(r"(?m)^          path:(.*)$((?:\n            .*)*)", step)
            self.assertIsNotNone(path, step)
            listed = {p.strip() for p in (path[1] + path[2]).replace("|", "").splitlines() if p.strip()}
            if listed == {RELEASE_ZIP}:
                self.assertRegex(step, r"(?m)^        if: inputs\.upload-zip$")
            else:
                self.assertTrue(listed and listed <= TEST_REPORTS, listed)

    def test_only_a_caller_can_ask_for_the_program(self):
        triggers = self.code[self.code.index("\non:"):self.code.index("\nconcurrency:")]
        call = re.search(r"(?m)^  workflow_call:\n((?:    .*\n)+)", triggers)
        self.assertIsNotNone(call)
        self.assertRegex(call[1], r"      upload-zip:\n(?:        .*\n)*        default: false\n")
        self.assertEqual(triggers.count("upload-zip:"), 1)
        callers = [p.name for p in WORKFLOWS.glob("*.yml") if "/windows-x64.yml" in
                   "\n".join(l for l in p.read_text(encoding="utf-8").splitlines() if "uses:" in l)]
        self.assertEqual(callers, [RELEASE.name])

    def test_a_release_is_a_draft_that_waits_for_windows(self):
        code = RELEASE.read_text(encoding="utf-8")
        job = code[code.index("\n  draft-release:"):]
        self.assertRegex(job, r"needs: \[.*\bwindows-x64\b.*\]")
        self.assertRegex(job, r"gh release create .* --draft ")
        self.assertRegex(job, r"--prerelease")

    def test_only_the_base_branch_saves_the_compiler_cache(self):
        # Other branches can load what the base branch saved, but not each other's. At 800 MB each
        # their own copies push the useful caches out of the 10 GB a repository gets.
        steps = [s for s in re.split(r"(?m)^      - ", self.code)
                 if "actions/cache/save@" in s and "ccache-windows" in s]
        self.assertEqual(len(steps), 1)
        self.assertRegex(steps[0], r"(?m)^        if: \$\{\{ !cancelled\(\) && github\.ref == 'refs/heads/qfs' \}\}$")

    def test_a_merge_that_changes_the_build_refreshes_the_caches(self):
        # Only the base branch's copies reach other branches, so a stale one slows down every build:
        # after four merges a build took 70 minutes to compile instead of 4.
        triggers = self.code[self.code.index("\non:"):self.code.index("\nconcurrency:")]
        push = re.search(r"(?m)^  push:\n((?:    .*\n)+)", triggers)
        self.assertIsNotNone(push)
        self.assertIn("    branches:\n      - qfs\n", push[1])
        for path in ("src/**", "deps/**", "deps_src/**", "tests/**", "cmake/**", "CMakeLists.txt",
                     "version.inc", "build_win.bat", ".github/workflows/windows-x64.yml"):
            self.assertIn(f"      - {path}\n", push[1])
        self.assertNotIn("tags", push[1])

    def test_an_orcaslicer_update_is_built_for_windows_before_the_merge(self):
        # Every update changes version.inc, and it merges by itself when this check passed.
        triggers = self.code[self.code.index("\non:"):self.code.index("\nconcurrency:")]
        pull_request = re.search(r"(?m)^  pull_request:\n((?:    .*\n?)+)", triggers)
        self.assertIsNotNone(pull_request)
        self.assertIn("      - version.inc", pull_request[1])

    def test_a_merge_does_not_stop_the_build_of_the_merge_before_it(self):
        # A stopped build saves nothing, and new dependencies take more than an hour.
        self.assertRegex(self.code, r"(?m)^  cancel-in-progress: \$\{\{ github\.ref != 'refs/heads/qfs' \}\}$")

    def test_the_built_program_is_started_next_to_the_registry_entries_of_stock(self):
        for check in ("check_windows_start.ps1", "check_windows_associations.ps1"):
            self.assertIn(f"run: scripts\\{check} -Exe build\\OrcaSlicer\\orca-slicer.exe", self.code)

    def test_actions_are_pinned_to_a_commit(self):
        uses = re.findall(r"uses:\s*(\S+)", self.code)
        self.assertTrue(uses)
        for action in uses:
            self.assertRegex(action, r"@[0-9a-f]{40}$")


if __name__ == "__main__":
    unittest.main()
