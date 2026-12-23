"""What the Windows CI build of QFS must not do (.github/workflows/windows-x64.yml).

Everybody with a GitHub account can download what a run in a public repository uploads. The Windows
build is not cleared for distribution, and its installer would uninstall stock OrcaSlicer
(dvystrcil/OrcaSlicer#39), so the workflow uploads test results only.
"""
import re
import unittest
from pathlib import Path

WORKFLOW = Path(__file__).resolve().parents[2] / ".github/workflows/windows-x64.yml"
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

    def test_uploads_test_reports_only(self):
        uploads = self.code.count("actions/upload-artifact@")
        self.assertGreater(uploads, 0)
        steps = [s for s in re.split(r"(?m)^      - ", self.code) if "actions/upload-artifact@" in s]
        self.assertEqual(len(steps), uploads)
        for step in steps:
            path = re.search(r"(?m)^          path:(.*)$((?:\n            .*)*)", step)
            self.assertIsNotNone(path, step)
            listed = {p.strip() for p in (path[1] + path[2]).replace("|", "").splitlines() if p.strip()}
            self.assertTrue(listed and listed <= TEST_REPORTS, listed)

    def test_actions_are_pinned_to_a_commit(self):
        uses = re.findall(r"uses:\s*(\S+)", self.code)
        self.assertTrue(uses)
        for action in uses:
            self.assertRegex(action, r"@[0-9a-f]{40}$")


if __name__ == "__main__":
    unittest.main()
