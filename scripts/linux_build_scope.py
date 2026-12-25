#!/usr/bin/env python3
"""Say what linux-arc-baseline.yml has to do for a pull request: build, docs or outdated.

  build     run the native build and its unit tests
  docs      only documentation changed, so there is nothing to build
  outdated  the pull request is closed, or has a newer commit whose own run is queued

--pull is the pull request and --files its changed files, one JSON object per line, as the GitHub API gives
them. Anything unclear, such as an incomplete file list, is a build.
"""
import argparse
import json
import re
from pathlib import Path

# No part of the native build or its unit tests reads these. Markdown elsewhere can be shipped (resources) or be
# a licence notice (deps, deps_src), so it is not listed.
DOCUMENTATION = re.compile(r"docs/.+|(tests/|\.github/)?[^/]+\.md|\.claude/.+\.md")


def build_scope(pull, files, sha):
    if pull["state"] != "open" or pull["head"]["sha"] != sha:
        return "outdated"
    if not files or len(files) != pull["changed_files"]:
        return "build"
    names = [name for f in files for name in (f["filename"], f.get("previous_filename")) if name]
    return "docs" if all(DOCUMENTATION.fullmatch(name) for name in names) else "build"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--pull", type=Path, required=True)
    parser.add_argument("--files", type=Path, required=True)
    parser.add_argument("--sha", required=True, help="the head commit this run was started for")
    args = parser.parse_args()
    lines = args.files.read_text(encoding="utf-8").splitlines()
    print(build_scope(json.loads(args.pull.read_text(encoding="utf-8")), [json.loads(l) for l in lines if l], args.sha))

# Throwaway line for the build queue check (b), never merged.
