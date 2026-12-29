#!/usr/bin/env python3
"""Decide whether QFS needs a new release tonight, and say what changed in one.

  plan      print tag=, create= and reason= for GITHUB_OUTPUT. An empty tag means there is nothing to release.
            create=false means the tag is already on this commit, because its release failed: try it again.
  changes   print the "what changed" part of the release notes of --tag, as Markdown

Run it in a clone with the full history and the qfs-* tags. --releases holds one JSON object with tag_name and
draft per line, as the GitHub API gives them. A release counts once it is public; a draft does not.
"""
import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from linux_build_scope import DOCUMENTATION  # noqa: E402

TAG = re.compile(r"qfs-(\d+)\.(\d+)\.(\d+)-([1-9]\d*)")
# Files that change nothing a user downloads. Anything that is not listed counts as a change.
NOT_SHIPPED = re.compile(r"\.github/.+|tests/.+|scripts/tests/.+|"
                         r"scripts/(linux_build_scope|stale_compiler_caches|qfs_nightly|ci_issue|library_watch|check_openssl)\.py")
UPSTREAM = "https://github.com/OrcaSlicer/OrcaSlicer/releases/tag/v"


def git(*args):
    return subprocess.run(["git", *args], check=True, stdout=subprocess.PIPE, text=True).stdout


def number(tag):
    """(2, 5, 4, 10) for qfs-2.5.4-10, or None."""
    match = TAG.fullmatch(tag)
    return match and tuple(map(int, match.groups()))


def orca_version(commit):
    text = git("show", f"{commit}:version.inc")
    return tuple(map(int, re.search(r'set\(SoftFever_VERSION "(\d+)\.(\d+)\.(\d+)"\)', text).groups()))


def shipped(old, new):
    """Whether anything a user downloads differs. No renames: both names of a moved file count."""
    names = git("diff", "--name-only", "--no-renames", "-z", old, new).split("\0")
    return any(n and not DOCUMENTATION.fullmatch(n) and not NOT_SHIPPED.fullmatch(n) for n in names)


def last_public(releases, before=None):
    public = [r["tag_name"] for r in releases if not r["draft"] and number(r["tag_name"])
              and (before is None or number(r["tag_name"]) < number(before))]
    if not public:
        sys.exit("error: the list has no public QFS release to compare with")
    return max(public, key=number)


def plan(releases):
    last = last_public(releases)
    version = orca_version("HEAD")
    if version < number(last)[:3]:
        sys.exit(f"error: version.inc says {'.'.join(map(str, version))}, but {last} is already public")
    if not shipped(last, "HEAD"):
        return "", False, f"nothing that users download changed since {last}"
    here = [t for t in git("tag", "--points-at", "HEAD").split() if number(t)]
    for release in releases:
        if release["draft"] and release["tag_name"] in here:
            sys.exit(f"error: {release['tag_name']} is a draft of this commit. Publish it, or delete the draft "
                     "so that the next run builds it again")
    retry = [t for t in here if number(t)[:3] == version and number(t) > number(last)]
    if retry:
        tag = max(retry, key=number)
        return tag, False, f"{tag} is on this commit but was never published: try again"
    used = [number(t) for t in [*git("tag", "--list", "qfs-*").split(), *(r["tag_name"] for r in releases)]]
    count = max((u[3] for u in used if u and u[:3] == version), default=0)
    return f"qfs-{'.'.join(map(str, version))}-{count + 1}", True, f"changed since {last}"


def changes(releases, tag):
    last = last_public(releases, before=tag)
    lines = [f"Changes since QFS {last.removeprefix('qfs-')}:", ""]
    old, new = (".".join(map(str, orca_version(c))) for c in (last, tag))
    if old != new:
        lines += [f"**Now based on OrcaSlicer {new}** (before: {old}). [What changed in OrcaSlicer]({UPSTREAM}{new})", ""]
    # First parents only: a merged OrcaSlicer release is one line, not hundreds.
    for entry in git("log", "--first-parent", "--format=%H %s", f"{last}..{tag}").splitlines():
        commit, subject = entry.split(" ", 1)
        if shipped(f"{commit}^1", commit):
            lines.append(f"- {subject}")
    return "\n".join(lines)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=("plan", "changes"))
    parser.add_argument("--releases", type=Path, required=True)
    parser.add_argument("--tag", help="the release to describe (changes)")
    args = parser.parse_args()
    listed = [json.loads(line) for line in args.releases.read_text(encoding="utf-8").splitlines() if line]
    if args.command == "plan":
        name, create, reason = plan(listed)
        print(f"tag={name}\ncreate={str(create).lower()}\nreason={reason}")
    else:
        if not args.tag or not number(args.tag):
            parser.error("changes needs --tag qfs-<orca version>-<n>")
        print(changes(listed, args.tag))
