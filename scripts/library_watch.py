#!/usr/bin/env python3
"""Look up the libraries QFS builds in the public vulnerability database OSV (osv.dev).

Keeps one issue per library, written by the workflow's own account:
  - a new vulnerability opens the issue, or is added to it with a comment;
  - when an update fixed everything in it, the issue is closed;
  - close it as "not planned" to dismiss what it lists. Only a vulnerability that is not listed opens a new one.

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
    "OpenSSL": ("deps/OpenSSL/OpenSSL.cmake", r"openssl/archive/(?:refs/tags/)?((?:OpenSSL_|openssl-)[\w.]+?)\.tar", "{}",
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


def title(name):
    return f"Known vulnerabilities in the bundled {name}"


def marker(ids):
    return f"<!-- library-watch: {' '.join(sorted(ids))} -->"


def marked(body):
    match = re.search(r"<!-- library-watch: (.*?) -->", body or "")
    return set(match[1].split()) if match else set()


def plain(text):
    """Text from the database: no mentions, HTML or table separators."""
    text = " ".join((text or "").split())[:140]
    return text.replace("@", "@\u200b").replace("<", "&lt;").replace("\\", "").replace("|", "\\|")


def table(entries):
    rows = ["| Vulnerability | Severity | What |", "|---|---|---|"]
    for entry in sorted(entries, key=lambda e: e["id"], reverse=True):
        severity = entry.get("database_specific", {}).get("severity")
        rows.append(f"| [{entry['id']}](https://osv.dev/vulnerability/{entry['id']}) "
                    f"| {plain(severity) if isinstance(severity, str) else ''} "
                    f"| {plain(entry.get('summary') or entry.get('details'))} |")
    return "\n".join(rows)


def decide(name, used, found, issues):
    """(action, issue number, body, comment), or None when there is nothing to do."""
    issues = [i for i in issues if i["title"] == title(name)]
    opened = next((i for i in issues if i["state"] == "open"), None)
    listed = marked(opened["body"]) if opened else set()
    dismissed = set().union(*(marked(i["body"]) for i in issues if i["state_reason"] == "not_planned"))
    now = [v for v in found if names(v) & listed or not names(v) & dismissed]
    new = [v for v in now if not names(v) & listed]
    body = (f"QFS builds **{name} {', '.join(used)}**. The vulnerability database [OSV](https://osv.dev) lists "
            f"{len(now)} known vulnerabilities for it.\n\n{table(now)}\n\n"
            "Affected does not mean that QFS can be attacked through it: check how QFS uses the library. An update "
            "that is merged is in the next nightly release.\n\n"
            "- To fix it, update the version in `deps/`. This issue is closed when nothing in the list applies any more.\n"
            "- To dismiss the list, close the issue as \"not planned\". Only a new vulnerability opens another one.\n\n"
            f"<sub>Written by `scripts/library_watch.py`.</sub>\n{marker(v['id'] for v in now)}")
    if not now:
        return ("close", opened["number"], None, f"{name} {', '.join(used)} has none of these any more.") if opened else None
    if not opened:
        return "create", None, body, None
    return ("update", opened["number"], body, f"New for {name} {', '.join(used)}:\n\n{table(new)}") if new else None


def gh(*args, data=None):
    return subprocess.run(["gh", *args], check=True, stdout=subprocess.PIPE, text=True, input=data).stdout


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
    for name, (_, _, _, osv_name, _) in WATCHED.items():
        check_control(name)
        used = versions(root, name)
        if not used:
            sys.exit(f"error: found no version of {name} in {WATCHED[name][0]}")
        found = [v for version in used for v in ask(osv_name, version)]
        todo = decide(name, used, found, issues)
        action, number, body, comment = todo or ("nothing", None, None, None)
        print(f"{name} {', '.join(used)}: {len(found)} known, {action} {number or ''}".rstrip())
        if dry_run or not todo:
            continue
        if action == "create":
            gh("issue", "create", "--repo", repository, "--title", title(name), "--body-file", "-", data=body)
            continue
        if action == "update":
            gh("issue", "edit", str(number), "--repo", repository, "--body-file", "-", data=body)
        gh("issue", "comment", str(number), "--repo", repository, "--body-file", "-", data=comment)
        if action == "close":
            gh("issue", "close", str(number), "--repo", repository, "--reason", "completed")
    print(f"LIBRARY-WATCH-COMPLETE {len(WATCHED)} libraries")


if __name__ == "__main__":
    main()
