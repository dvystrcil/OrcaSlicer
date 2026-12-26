#!/usr/bin/env python3
"""List the compiler caches (ccache-*) of this repository that no build needs any more.

Reads one JSON object with id, key and ref per line, and prints one id per line. Keys look like
ccache-<platform>-<run id>-<run attempt>. The newest copy of each platform on the base branch
stays: every branch and tag can load it. Every other copy goes, because older ones are never
loaded, and those of another branch or tag are out of reach for the rest.
"""
import argparse
import json
import re
import sys

KEY = re.compile(r"(ccache-.+)-(\d+)-(\d+)")


def stale(caches, base):
    found = []
    for cache in caches:
        match = KEY.fullmatch(cache["key"])
        if match:
            found.append((match[1], (int(match[2]), int(match[3])), cache))
    newest = {}
    for platform, run, cache in found:
        if cache["ref"] == base:
            newest[platform] = max(run, newest.get(platform, run))
    return [cache["id"] for platform, run, cache in found
            if cache["ref"] != base or run != newest[platform]]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", required=True, help="full ref, e.g. refs/heads/baseline-2.5.4")
    base = parser.parse_args().base
    for cache_id in stale([json.loads(line) for line in sys.stdin if line.strip()], base):
        print(cache_id)
