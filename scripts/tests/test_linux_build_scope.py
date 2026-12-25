"""Tests for scripts/linux_build_scope.py and for the jobs of linux-arc-baseline.yml that use it.

Run from the repo root:  python3 -m unittest discover -s scripts/tests -t scripts
"""
import itertools
import json
import os
import re
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts/linux_build_scope.py"
WORKFLOW = ROOT / ".github/workflows/linux-arc-baseline.yml"
REQUIRED_CHECK = "Linux x86_64 / Unit Tests"
RESULTS = ("success", "failure", "cancelled", "skipped")


def scope(names, state="open", head="abc", sha="abc", changed=None):
    """The scope of a pull request; a name can be a (new name, old name) pair."""
    files = [n if isinstance(n, tuple) else (n, None) for n in names]
    with tempfile.TemporaryDirectory() as tmp:
        pull, listed = Path(tmp, "pull.json"), Path(tmp, "files.jsonl")
        pull.write_text(json.dumps({"state": state, "head": {"sha": head},
                                    "changed_files": len(files) if changed is None else changed}))
        listed.write_text("".join(json.dumps({"filename": f, "previous_filename": p}) + "\n" for f, p in files))
        run = subprocess.run([sys.executable, str(SCRIPT), "--pull", str(pull), "--files", str(listed), "--sha", sha],
                             capture_output=True, text=True, check=True)
    return run.stdout.strip()


class Scope(unittest.TestCase):
    def test_documentation_only(self):
        for name in ("AGENTS.md", "README.md", "docs/HLSD/precise-seam.md", "docs/images/a.png", "tests/CATCH2.md",
                     ".github/pull_request_template.md", ".github/qfs-release-notes.md",
                     ".claude/skills/orca-wxwidgets/SKILL.md"):
            self.assertEqual(scope([name]), "docs", name)

    def test_anything_else_builds(self):
        for name in (".github/workflows/linux-arc-baseline.yml", "scripts/linux_build_scope.py", "CMakeLists.txt",
                     "src/libslic3r/Print.cpp", "deps/CMakeLists.txt", "LICENSE.txt", "resources/tooltip/.md",
                     "deps_src/mdns/NOTICE.md", "scripts/appimage_licences/sources.txt", "src/docs/a.cpp",
                     "docs.cpp", "README.md.in", "localization/i18n/list.txt"):
            self.assertEqual(scope([name]), "build", name)

    def test_one_other_file_is_enough_to_build(self):
        self.assertEqual(scope(["README.md", "docs/a.md", "src/a.cpp"]), "build")

    def test_a_source_file_moved_to_docs_builds(self):
        self.assertEqual(scope([("docs/Print.cpp", "src/libslic3r/Print.cpp")]), "build")
        self.assertEqual(scope([("docs/new.md", "docs/old.md")]), "docs")

    def test_an_incomplete_or_empty_file_list_builds(self):
        self.assertEqual(scope(["README.md"], changed=2), "build")
        self.assertEqual(scope([]), "build")

    def test_a_replaced_commit_or_a_closed_pull_request_is_outdated(self):
        self.assertEqual(scope(["src/a.cpp"], head="new", sha="old"), "outdated")
        self.assertEqual(scope(["README.md"], head="new", sha="old"), "outdated")
        self.assertEqual(scope(["src/a.cpp"], state="closed"), "outdated")


class Workflow(unittest.TestCase):
    def setUp(self):
        text = WORKFLOW.read_text(encoding="utf-8")
        self.code = "\n".join(l for l in text.splitlines() if not l.lstrip().startswith("#"))
        jobs = self.code[self.code.index("\njobs:"):]
        parts = re.split(r"(?m)^  ([\w-]+):\n", jobs)[1:]
        self.jobs = dict(zip(parts[::2], parts[1::2]))

    def job_named(self, name):
        found = [body for body in self.jobs.values() if re.search(rf"(?m)^    name: {re.escape(name)}$", body)]
        self.assertEqual(len(found), 1, name)
        return found[0]

    def test_a_waiting_build_is_not_replaced(self):
        block = re.search(r"(?m)^concurrency:\n((?:  .*\n)+)", self.code)[1]
        self.assertRegex(block, r"(?m)^  queue: max$")
        self.assertRegex(block, r"(?m)^  cancel-in-progress: false$")
        self.assertRegex(block, r"(?m)^  group: orcaslicer-linux-baseline$")

    def test_no_path_filter(self):
        # A filtered workflow reports nothing, so its required checks would wait for ever.
        self.assertNotRegex(self.code, r"(?m)^    paths(-ignore)?:")

    def test_the_required_check_always_runs(self):
        # GitHub counts a skipped job as passed, and a skipped job is what a failed build leaves behind.
        self.assertRegex(self.job_named(REQUIRED_CHECK), r"(?m)^    if: always\(\)$")

    def test_the_required_check_waits_for_every_other_job_it_judges(self):
        needs = re.search(r"(?m)^    needs: \[(.*)\]$", self.job_named(REQUIRED_CHECK))[1]
        self.assertEqual({n.strip() for n in needs.split(",")}, {"scope", "linux-x86_64", "unit-tests-linux-x86_64"})

    def verdict(self, **env):
        body = self.job_named(REQUIRED_CHECK)
        script = textwrap.dedent(re.search(r"(?m)^        run: \|\n((?:          .*\n?|\n)+)", body)[1])
        return subprocess.run(["bash", "-c", script], env={"PATH": os.environ["PATH"], **env},
                              capture_output=True, text=True).returncode == 0

    def test_only_a_tested_build_or_documentation_passes(self):
        passed = {combo for combo in itertools.product(RESULTS, ("build", "docs", "outdated", ""), RESULTS, RESULTS)
                  if self.verdict(SCOPE_RESULT=combo[0], SCOPE=combo[1], BUILD=combo[2], TESTS=combo[3])}
        self.assertEqual(passed, {("success", "build", "success", "success"),
                                  ("success", "docs", "skipped", "skipped")})


if __name__ == "__main__":
    unittest.main()
