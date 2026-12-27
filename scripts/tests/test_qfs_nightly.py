"""Tests for scripts/qfs_nightly.py and for the workflows that use it.

Run from the repo root:  python3 -m unittest discover -s scripts/tests -t scripts
"""
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts/qfs_nightly.py"
WORKFLOWS = ROOT / ".github/workflows"
NIGHTLY = WORKFLOWS / "qfs-nightly.yml"
RELEASE = WORKFLOWS / "qfs-release.yml"


class Repo(unittest.TestCase):
    """A small repository whose last release is qfs-2.5.4-2."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = Path(tmp.name, "repo")
        self.repo.mkdir()
        self.releases = []
        self.git("init", "-q", "-b", "qfs")
        self.commit("start", {"version.inc": 'set(SoftFever_VERSION "2.5.4")\n', "src/a.cpp": "1\n"})
        self.release("qfs-2.5.4-1")
        self.commit("second", {"src/a.cpp": "2\n"})
        self.release("qfs-2.5.4-2")

    def git(self, *args):
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_SYSTEM=os.devnull,
                   GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid",
                   GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.invalid")
        return subprocess.run(["git", "-C", str(self.repo), *args], check=True, env=env,
                              capture_output=True, text=True).stdout.strip()

    def commit(self, subject, files):
        for name, text in files.items():
            path = self.repo / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
        self.git("add", "-A")
        self.git("commit", "-qm", subject)

    def release(self, tag, draft=False, tagged=True):
        if tagged:
            self.git("tag", tag)
        self.releases.append({"tag_name": tag, "draft": draft})

    def run_script(self, *args):
        listed = self.repo.parent / "releases.jsonl"
        listed.write_text("".join(json.dumps(r) + "\n" for r in self.releases))
        return subprocess.run([sys.executable, str(SCRIPT), args[0], "--releases", str(listed), *args[1:]],
                              cwd=self.repo, capture_output=True, text=True)

    def plan(self):
        run = self.run_script("plan")
        self.assertEqual(run.returncode, 0, run.stderr)
        return dict(line.split("=", 1) for line in run.stdout.splitlines())

    def changes(self, tag):
        run = self.run_script("changes", "--tag", tag)
        self.assertEqual(run.returncode, 0, run.stderr)
        return run.stdout


class Plan(Repo):
    def test_no_commit_since_the_release(self):
        self.assertEqual(self.plan()["tag"], "")

    def test_a_change_to_the_program_gets_the_next_number(self):
        self.commit("fix", {"src/a.cpp": "3\n"})
        plan = self.plan()
        self.assertEqual((plan["tag"], plan["create"]), ("qfs-2.5.4-3", "true"))

    def test_what_users_do_not_get_is_no_release(self):
        for name in ("README.md", "docs/a.md", ".github/workflows/x.yml", ".github/qfs-release-notes.md",
                     "tests/libslic3r/test_a.cpp", "scripts/tests/test_a.py", "scripts/qfs_nightly.py"):
            with self.subTest(name):
                self.commit("change " + name, {name: "x\n"})
                self.assertEqual(self.plan()["tag"], "")

    def test_what_users_get_is_a_release(self):
        for name in ("deps/EXPAT/EXPAT.cmake", "resources/profiles/a.json", "deps_src/mdns/NOTICE.md", "LICENSE.txt",
                     "scripts/appimage_licences/sources.txt", "build_linux.sh", "localization/i18n/a.po"):
            with self.subTest(name):
                self.commit("change " + name, {name: "x\n"})
                self.assertEqual(self.plan()["tag"], "qfs-2.5.4-3")
                self.git("reset", "-q", "--hard", "qfs-2.5.4-2")

    def test_a_change_that_was_taken_back_is_no_release(self):
        self.commit("fix", {"src/a.cpp": "3\n"})
        self.commit("undo", {"src/a.cpp": "2\n"})
        self.assertEqual(self.plan()["tag"], "")

    def test_a_program_file_renamed_to_a_document_is_a_release(self):
        self.git("mv", "src/a.cpp", "NOTES.md")
        self.git("commit", "-qm", "move")
        self.assertEqual(self.plan()["tag"], "qfs-2.5.4-3")

    def test_a_new_orca_version_starts_at_one(self):
        self.commit("merge", {"version.inc": 'set(SoftFever_VERSION "2.5.5")\n'})
        self.assertEqual(self.plan()["tag"], "qfs-2.5.5-1")

    def test_an_older_orca_version_is_an_error(self):
        self.commit("oops", {"version.inc": 'set(SoftFever_VERSION "2.5.3")\n'})
        run = self.run_script("plan")
        self.assertNotEqual(run.returncode, 0)
        self.assertIn("2.5.3", run.stderr)

    def test_ten_comes_after_nine(self):
        for n in range(3, 11):
            self.commit(f"fix {n}", {"src/a.cpp": f"{n}\n"})
            self.release(f"qfs-2.5.4-{n}")
        self.commit("fix", {"src/a.cpp": "x\n"})
        self.assertEqual(self.plan()["tag"], "qfs-2.5.4-11")

    def test_a_failed_release_of_this_commit_is_tried_again(self):
        self.commit("fix", {"src/a.cpp": "3\n"})
        self.git("tag", "qfs-2.5.4-3")
        plan = self.plan()
        self.assertEqual((plan["tag"], plan["create"]), ("qfs-2.5.4-3", "false"))

    def test_after_a_failed_release_a_new_commit_gets_a_new_number(self):
        self.commit("broken", {"src/a.cpp": "3\n"})
        self.git("tag", "qfs-2.5.4-3")
        self.commit("repair", {"src/a.cpp": "4\n"})
        plan = self.plan()
        self.assertEqual((plan["tag"], plan["create"]), ("qfs-2.5.4-4", "true"))

    def test_a_draft_does_not_count_as_released(self):
        self.commit("fix", {"src/a.cpp": "3\n"})
        self.release("qfs-2.5.4-3", draft=True)
        self.commit("more", {"src/a.cpp": "4\n"})
        self.assertEqual(self.plan()["tag"], "qfs-2.5.4-4")

    def test_a_draft_of_this_commit_is_an_error(self):
        self.commit("fix", {"src/a.cpp": "3\n"})
        self.release("qfs-2.5.4-3", draft=True)
        run = self.run_script("plan")
        self.assertNotEqual(run.returncode, 0)
        self.assertIn("qfs-2.5.4-3", run.stderr)

    def test_no_release_to_compare_with_is_an_error(self):
        # An empty answer from GitHub must not look like "nothing was ever released".
        self.releases = []
        self.assertNotEqual(self.run_script("plan").returncode, 0)


class Changes(Repo):
    def test_lists_what_users_get_newest_first(self):
        self.commit("Fix the seam (#70)", {"src/a.cpp": "3\n"})
        self.commit("ci: faster (#71)", {".github/workflows/x.yml": "x\n"})
        self.commit("deps: update Expat (#72)", {"deps/EXPAT/EXPAT.cmake": "x\n"})
        self.git("tag", "qfs-2.5.4-3")
        self.assertEqual(self.changes("qfs-2.5.4-3"),
                         "Changes since QFS 2.5.4-2:\n\n- deps: update Expat (#72)\n- Fix the seam (#70)\n")

    def test_a_merged_orca_release_is_one_line(self):
        self.git("checkout", "-qb", "upstream", "qfs-2.5.4-1")
        self.commit("upstream one", {"src/b.cpp": "1\n"})
        self.commit("upstream two", {"version.inc": 'set(SoftFever_VERSION "2.5.5")\n'})
        self.git("checkout", "-q", "qfs")
        self.git("merge", "-q", "--no-ff", "-m", "QFS: merge OrcaSlicer 2.5.5 (#73)", "upstream")
        self.git("tag", "qfs-2.5.5-1")
        text = self.changes("qfs-2.5.5-1")
        self.assertIn("**Now based on OrcaSlicer 2.5.5** (before: 2.5.4). "
                      "[What changed in OrcaSlicer](https://github.com/OrcaSlicer/OrcaSlicer/releases/tag/v2.5.5)", text)
        self.assertIn("- QFS: merge OrcaSlicer 2.5.5 (#73)\n", text)
        self.assertNotIn("upstream one", text)

    def test_the_release_itself_is_not_its_own_predecessor(self):
        self.commit("Fix", {"src/a.cpp": "3\n"})
        self.release("qfs-2.5.4-3")
        self.assertIn("since QFS 2.5.4-2", self.changes("qfs-2.5.4-3"))


def job(path, name):
    text = path.read_text(encoding="utf-8")
    found = re.search(rf"(?ms)^  {re.escape(name)}:\n(.*?)(?=^  [\w-]+:\n|\Z)", text)
    assert found, f"no job {name} in {path.name}"
    return found[1]


class Workflows(unittest.TestCase):
    def test_a_release_is_public_only_when_asked_and_on_the_branch(self):
        publish = job(RELEASE, "publish")
        self.assertRegex(publish, r"(?m)^    if: .*inputs\.publish.*on-baseline == 'true'")
        self.assertRegex(publish, r"needs: \[.*\bdraft-release\b.*\]")
        code = RELEASE.read_text(encoding="utf-8")
        self.assertEqual(code.count("--draft=false"), 1)
        self.assertIn("--draft=false", publish)
        self.assertRegex(code, r"publish:\n(?:        .*\n)*        default: false\n")

    def test_the_nightly_run_starts_the_release_on_the_tag(self):
        # GitHub starts nothing for a tag that a workflow pushed, so it has to be asked.
        self.assertRegex(NIGHTLY.read_text(encoding="utf-8"),
                         r'gh workflow run qfs-release\.yml .*--ref "\$TAG" -f publish=true')
        self.assertRegex(RELEASE.read_text(encoding="utf-8"), r"(?m)^  workflow_dispatch:$")

    def test_a_failure_is_reported(self):
        for path, needs in ((NIGHTLY, "plan"), (RELEASE, "publish")):
            report = job(path, "report")
            self.assertRegex(report, r"if: .*always\(\)")
            self.assertRegex(report, rf"needs: \[.*\b{needs}\b.*\]")
            self.assertIn("scripts/ci_issue.py", report)

    def test_the_old_branch_name_is_gone(self):
        seen = 0
        for path in [*WORKFLOWS.glob("*.yml"), *ROOT.glob("*.md"), *(ROOT / ".github").glob("*.md"),
                     *(ROOT / "scripts").glob("*.py")]:
            seen += 1
            self.assertNotIn("baseline-2.5.4", path.read_text(encoding="utf-8"), path.name)
        self.assertGreater(seen, 20)


if __name__ == "__main__":
    unittest.main()
