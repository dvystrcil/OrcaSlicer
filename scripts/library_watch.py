#!/usr/bin/env python3
"""Look up the libraries QFS builds in the public vulnerability database OSV (osv.dev).

Keeps ONE issue for all libraries, written by the workflow's own account:
  - a new vulnerability opens the issue, or is added to it with a comment;
  - a library leaves the issue when an update fixed everything listed for it, and the issue closes when none is left;
  - tick "Dismiss <library>" in the issue to dismiss what it lists for that library, or close the issue as
    "not planned" to dismiss everything. Only a vulnerability that was not listed comes back.

A finding says that the version is affected, not that QFS can be attacked through it: that needs a look at how
QFS uses the library.

Not covered: NOT_WATCHED below, the vendored code in deps_src/, and the Ubuntu and Microsoft files a release
bundles. --dry-run prints what it would do. Needs gh and GITHUB_REPOSITORY.
"""
import argparse
import json
import os
import re
import subprocess
import sys
import time
import urllib.request
from collections import namedtuple
from pathlib import Path

OSV = "https://api.osv.dev/v1/query"

# library: (file, pattern of the version in it, version as OSV names it, repository as OSV names it, a version
# with known vulnerabilities). OSV finds nothing for a repository name it does not know, such as the ones our
# build downloads libpng and FFmpeg from. So each run first asks for the last version, which must have findings.
WATCHED = {
    "Assimp": ("deps/Assimp/Assimp.cmake", r'else\(\)\s*set\(_assimp_url "[^"]*/tags/(v[\d.]+)\.tar', "{}",
               "github.com/assimp/assimp", "v5.4.3"),
    "CURL": ("deps/CURL/CURL.cmake", r"/tags/(curl-[\d_]+)\.", "{}", "github.com/curl/curl", "curl-7_75_0"),
    "EXPAT": ("deps/EXPAT/EXPAT.cmake", r"/download/(R_[\d_]+)/", "{}", "github.com/libexpat/libexpat", "R_2_10_0"),
    "Draco": ("deps/Draco/Draco.cmake", r"/tags/([\d.]+)\.zip", "{}", "github.com/google/draco", "1.5.7"),
    "FFMPEG": ("deps/FFMPEG/FFMPEG.cmake", r"FFmpeg/archive/refs/tags/(n[\d.]+)\.tar", "{}",
               "git.ffmpeg.org/ffmpeg.git", "n7.0.3"),
    "JPEG": ("deps/JPEG/JPEG.cmake", r"/tags/([\d.]+)\.zip", "{}", "github.com/libjpeg-turbo/libjpeg-turbo", "2.0.0"),
    "OpenCV": ("deps/OpenCV/OpenCV.cmake", r"/tags/([\d.]+)\.tar", "{}", "github.com/opencv/opencv", "4.5.0"),
    "OpenEXR": ("deps/OpenEXR/OpenEXR.cmake", r"/tags/(v[\d.]+)\.zip", "{}",
                "github.com/AcademySoftwareFoundation/openexr", "v2.5.4"),
    "OpenSSL": ("deps/OpenSSL/OpenSSL.cmake", r"/releases/download/(openssl-[\d.]+)/", "{}",
                "github.com/openssl/openssl", "OpenSSL_1_1_1w"),
    "PNG": ("deps/PNG/PNG.cmake", r"/tags/(v[\d.]+)\.zip", "{}", "github.com/pnggroup/libpng", "v1.6.37"),
    "ZLIB": ("deps/ZLIB/ZLIB.cmake", r"/tags/(v[\d.]+)\.zip", "{}", "github.com/madler/zlib", "v1.2.11"),
    "python3": ("deps/python3/python3.cmake", r'set\(_python_version "([\d.]+)"\)', "v{}",
                "github.com/python/cpython", "v3.12.0"),
    "uv": ("CMakeLists.txt", r'set\(ORCA_UV_VERSION "([\d.]+)"\)', "{}", "github.com/astral-sh/uv", "0.5.0"),
}
_NO_DATA = "OSV had no entries for it on 2026-12-27, not even for old versions"
NOT_WATCHED = {
    **dict.fromkeys(("Blosc", "Boost", "CGAL", "Cereal", "DataChannel", "Eigen", "GLFW", "NLopt", "OCCT", "OpenVDB",
                     "Qhull", "TBB", "wxWidgets"), _NO_DATA),
    **dict.fromkeys(("GMP", "MPFR"), "released on ftp.gnu.org, without a repository that OSV knows"),
    **dict.fromkeys(("NanoSVG", "libnoise", "wxInspector"), "a fork or a commit without a version of its own"),
    "WebView2": "a loader from Microsoft, which finds the runtime that Windows updates",
}


def versions(root, name):
    file, pattern, shape, _, _ = WATCHED[name]
    text = re.sub(r"(?m)#.*$", "", (root / file).read_text(encoding="utf-8"))
    return sorted({shape.format(v) for v in re.findall(pattern, text)})


def fetch(query):
    request = urllib.request.Request(OSV, json.dumps(query).encode(), {"Content-Type": "application/json"})
    for attempt in range(3):
        try:
            with urllib.request.urlopen(request, timeout=30) as reply:
                return json.load(reply)
        except OSError:
            if attempt == 2:
                raise
            time.sleep(5 * (attempt + 1))


def names(entry):
    return {entry["id"], *entry.get("aliases", [])}


def ask(repository, version, send=fetch):
    query = {"version": version, "package": {"name": f"https://{repository}", "ecosystem": "GIT"}}
    found, seen = [], set()
    while True:
        reply = send(query)
        for entry in reply.get("vulns", []):
            if not names(entry) & seen:
                found.append(entry)
            seen |= names(entry)
        if not reply.get("next_page_token"):
            return found
        query = {**query, "page_token": reply["next_page_token"]}


def check_control(name, send=fetch):
    _, _, _, repository, control = WATCHED[name]
    if not ask(repository, control, send):
        sys.exit(f"error: OSV knows nothing about {name} {control}, which has known vulnerabilities. Its name for "
                 f"{repository} probably changed, so an empty answer means nothing")


TITLE = "Known vulnerabilities in the bundled libraries"
OLD_TITLE = "Known vulnerabilities in the bundled "  # + a library: one issue each, until 2026-12-29
BODY_MAX = 60000  # GitHub takes 65,536 characters


def listed(body):
    """{library: ids} that an issue lists."""
    return {name: set(ids.split()) for name, ids in re.findall(r"<!-- library: (\S+) (.*?) -->", body or "")}


def dismissed(issue):
    """The ids that the owner dismissed in this issue."""
    body = issue["body"] or ""
    old = [ids for ids in re.findall(r"<!-- library-watch: (.*?) -->", body)] if issue["title"] != TITLE else []
    everything = set().union(*listed(body).values(), *(ids.split() for ids in old))
    if issue["state_reason"] == "not_planned":
        return everything | kept_dismissed(body)
    ticked = re.findall(r"(?mi)^- \[x\] Dismiss (\S+)", body)
    return kept_dismissed(body).union(*(listed(body).get(name, set()) for name in ticked))


def kept_dismissed(body):
    match = re.search(r"<!-- dismissed: (.*?) -->", body)
    return set(match[1].split()) if match else set()


def plain(text):
    """Text from the database: no mentions, HTML or table separators."""
    text = " ".join((text or "").split())[:140]
    return text.replace("@", "@\u200b").replace("<", "&lt;").replace("\\", "").replace("|", "\\|")


def table(entries, most=None):
    rows = ["| Vulnerability | Severity | What |", "|---|---|---|"]
    for entry in sorted(entries, key=lambda e: e["id"], reverse=True)[:most]:
        severity = entry.get("database_specific", {}).get("severity")
        rows.append(f"| [{entry['id']}](https://osv.dev/vulnerability/{entry['id']}) "
                    f"| {plain(severity) if isinstance(severity, str) else ''} "
                    f"| {plain(entry.get('summary') or entry.get('details'))} |")
    if most is not None and len(entries) > most:
        rows.append(f"\n{len(entries) - most} more: search [OSV](https://osv.dev/list) for this library.")
    return "\n".join(rows)


def write_body(affected, gone, most):
    parts = [f"The vulnerability database [OSV](https://osv.dev) lists known vulnerabilities for {len(affected)} of the "
             "libraries that QFS builds.\n\n"
             "Affected does not mean that QFS can be attacked through it: check how QFS uses the library. An update "
             "that is merged is in the next nightly release.\n\n"
             "- To fix a library, update its version in `deps/`. It leaves this list when nothing applies any more.\n"
             "- To dismiss what is listed for one library, tick its box. The next run removes it, and only a new "
             "vulnerability brings it back.\n"
             "- To dismiss everything, close this issue as \"not planned\"."]
    for name, used, entries in affected:
        parts.append(f"### {name} {', '.join(used)}: {len(entries)}\n\n- [ ] Dismiss {name}\n\n"
                     f"<details><summary>Show the list</summary>\n\n{table(entries, most)}\n\n</details>\n"
                     f"<!-- library: {name} {' '.join(sorted(v['id'] for v in entries))} -->")
    parts.append("<sub>Written by `scripts/library_watch.py`.</sub>"
                 + (f"\n<!-- dismissed: {' '.join(sorted(gone))} -->" if gone else ""))
    return "\n\n".join(parts)


# action: "create", "update", "close" or None. replaced: the open issues from when each library had its own.
Plan = namedtuple("Plan", "action number body comment replaced")


def decide(results, issues):
    """results: [(library, versions, what OSV found)] for every library. issues: all of the workflow's own."""
    ours = [i for i in issues if i["title"].startswith(OLD_TITLE)]
    opened = next((i for i in ours if i["title"] == TITLE and i["state"] == "open"), None)
    replaced = sorted(i["number"] for i in ours if i["title"] != TITLE and i["state"] == "open")
    gone = set().union(*map(dismissed, ours))
    before = set().union(*listed(opened["body"]).values()) if opened else set()
    affected = [(name, used, [v for v in found if not names(v) & gone]) for name, used, found in results]
    affected = [a for a in affected if a[2]]
    if not affected and not opened:
        return Plan(None, None, None, None, replaced)
    body = next(b for b in (write_body(affected, gone, most) for most in (None, 50, 20, 5, 0))
                if len(b) <= BODY_MAX or b.count("\n| [") == 0)
    if not affected:
        return Plan("close", opened["number"], body, "Nothing in this list applies any more.", replaced)
    if not opened:
        return Plan("create", None, body, None, replaced)
    new = [(name, used, [v for v in entries if not names(v) & before]) for name, used, entries in affected]
    comment = "\n\n".join(f"New for {name} {', '.join(used)}:\n\n{table(entries, 50)}" for name, used, entries in new if entries)
    same = body.split() == (opened["body"] or "").split()
    return Plan(None if same else "update", opened["number"], body, comment or None, replaced)


def gh(*args, data=None):
    return subprocess.run(["gh", *args], check=True, stdout=subprocess.PIPE, text=True, input=data).stdout


def apply(plan, repository, gh=gh):
    number = plan.number
    if plan.action == "create":
        url = gh("issue", "create", "--repo", repository, "--title", TITLE, "--body-file", "-", data=plan.body)
        number = int(url.strip().rsplit("/", 1)[1])
    elif plan.action:
        gh("issue", "edit", str(number), "--repo", repository, "--body-file", "-", data=plan.body)
        if plan.comment:
            gh("issue", "comment", str(number), "--repo", repository, "--body-file", "-", data=plan.comment)
        if plan.action == "close":
            gh("issue", "close", str(number), "--repo", repository, "--reason", "completed")
    for old in plan.replaced:
        # Never "not planned" here: that dismisses what the issue lists.
        text = f"All libraries are in one issue now: #{number}." if number else "Nothing in this list applies any more."
        gh("issue", "close", str(old), "--repo", repository, "--reason", "completed", "--comment", text)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dry-run", action="store_true")
    dry_run = parser.parse_args().dry_run
    repository = os.environ["GITHUB_REPOSITORY"]
    root = Path(__file__).resolve().parents[1]
    # Only the workflow's own issues: anybody can open one here, and a copied marker would hide findings.
    listed = gh("api", "--paginate", f"repos/{repository}/issues?state=all&per_page=100&creator=github-actions[bot]",
                "--jq", ".[] | select(.pull_request | not) | {number, title, state, state_reason, body}")
    issues = [json.loads(line) for line in listed.splitlines()]
    results = []
    for name, (_, _, _, osv_name, _) in WATCHED.items():
        check_control(name)
        used = versions(root, name)
        if not used:
            sys.exit(f"error: found no version of {name} in {WATCHED[name][0]}")
        results.append((name, used, [v for version in used for v in ask(osv_name, version)]))
        print(f"{name} {', '.join(used)}: {len(results[-1][2])} known")
    plan = decide(results, issues)
    print(f"One issue for all: {plan.action or 'nothing to do'} {plan.number or ''}".rstrip())
    if plan.replaced:
        print(f"Issues it replaces: {', '.join(f'#{n}' for n in plan.replaced)}")
    if not dry_run:
        apply(plan, repository)
    print(f"LIBRARY-WATCH-COMPLETE {len(WATCHED)} libraries")


if __name__ == "__main__":
    main()
