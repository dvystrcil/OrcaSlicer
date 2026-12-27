#!/usr/bin/env python3
"""Keep one open issue while an unattended workflow fails, because nobody watches a scheduled run.

A failure opens the issue, the next one adds a comment, and a success closes it. A cancelled or skipped run
says nothing. Needs gh and GITHUB_REPOSITORY.
"""
import argparse
import json
import os
import subprocess

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--title", required=True)
parser.add_argument("--result", required=True, choices=("success", "failure", "cancelled", "skipped"))
parser.add_argument("--body", required=True)
args = parser.parse_args()


def gh(*command):
    return subprocess.run(["gh", "issue", *command, "--repo", os.environ["GITHUB_REPOSITORY"]], check=True,
                          stdout=subprocess.PIPE, text=True).stdout


if args.result in ("success", "failure"):
    issues = json.loads(gh("list", "--state", "open", "--limit", "500", "--json", "number,title"))
    number = next((str(i["number"]) for i in issues if i["title"] == args.title), None)
    if args.result == "failure" and number:
        gh("comment", number, "--body", args.body)
    elif args.result == "failure":
        gh("create", "--title", args.title, "--body", args.body, "--assignee", os.environ["GITHUB_REPOSITORY_OWNER"])
    elif number:
        gh("close", number, "--reason", "completed", "--comment", "It works again. " + args.body)
