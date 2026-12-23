"""The QFS version stamped into a build (src/slic3r/GitCommitHash.cmake).

A build of a qfs-<orca version>-<n> tag is that release. Every other build says it is a development build.
"""
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[2] / "src/slic3r/GitCommitHash.cmake"
DEVELOPMENT = "2.5.0 (development build)"


@unittest.skipUnless(shutil.which("cmake") and shutil.which("git"), "needs cmake and git")
class QfsVersionStamp(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = Path(tmp.name) / "repo"
        self.header = Path(tmp.name) / "stamp.h"
        self.repo.mkdir()
        (self.repo / "file").write_text("one\n")
        self.git("init", "-q")
        self.git("add", "file")
        self.git("commit", "-qm", "first")

    def env(self, **extra):
        env = {k: v for k, v in os.environ.items() if not k.startswith(("GITHUB_", "GIT_")) and k != "git_commit_hash"}
        env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_SYSTEM=os.devnull,
                   GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid",
                   GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.invalid")
        env.update(extra)
        return env

    def git(self, *args):
        subprocess.run(["git", "-C", str(self.repo), *args], check=True, env=self.env(), stdout=subprocess.DEVNULL)

    def stamp(self, **env):
        subprocess.run(["cmake", f"-DSOURCE_DIR={self.repo}", f"-DOUT_FILE={self.header}", "-DORCA_VERSION=2.5.0",
                        "-P", str(SCRIPT)], check=True, env=self.env(**env), capture_output=True)
        found = re.search(r'#define QFS_VERSION "(.*)"', self.header.read_text())
        return found and found.group(1)

    def test_untagged_build(self):
        self.assertEqual(self.stamp(), DEVELOPMENT)

    def test_local_build_of_a_release_tag(self):
        self.git("tag", "qfs-2.5.0-3")
        self.assertEqual(self.stamp(), "2.5.0-3")

    def test_changed_files_are_not_the_release(self):
        self.git("tag", "qfs-2.5.0-3")
        (self.repo / "file").write_text("two\n")
        self.assertEqual(self.stamp(), DEVELOPMENT)

    def test_commit_after_the_tag_is_not_the_release(self):
        self.git("tag", "qfs-2.5.0-3")
        self.git("commit", "-q", "--allow-empty", "-m", "second")
        self.assertEqual(self.stamp(), DEVELOPMENT)

    def test_other_tags_are_ignored(self):
        self.git("tag", "v2.5.0")
        self.git("tag", "qfs-test")
        self.assertEqual(self.stamp(), DEVELOPMENT)

    def test_release_workflow_names_the_tag(self):
        self.assertEqual(self.stamp(GITHUB_REF="refs/tags/qfs-2.5.0-3"), "2.5.0-3")

    def test_the_workflow_tag_wins_when_a_commit_has_two(self):
        self.git("tag", "qfs-2.5.0-2")
        self.git("tag", "qfs-2.5.0-3")
        self.assertEqual(self.stamp(GITHUB_REF="refs/tags/qfs-2.5.0-2"), "2.5.0-2")
        self.assertEqual(self.stamp(), "2.5.0-3")

    def test_pull_request_and_branch_builds(self):
        for ref in ("refs/pull/35/merge", "refs/heads/baseline-2.5.0", "refs/heads/qfs-2.5.0-3"):
            with self.subTest(ref):
                self.assertEqual(self.stamp(GITHUB_REF=ref), DEVELOPMENT)


if __name__ == "__main__":
    unittest.main()
