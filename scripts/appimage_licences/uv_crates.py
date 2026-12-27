#!/usr/bin/env python3
"""Write the licence texts of the Rust crates in the prebuilt uv program.

Usage: uv_crates.py <uv version> <output file>

Run it by hand when ORCA_UV_VERSION in CMakeLists.txt changes, and commit the output.
uv's release archive has no licence texts, and its Cargo.lock names every crate that any
platform or test build can use. So the list holds more crates than one Linux build links.
Downloads each crate from crates.io and checks its SHA-256 against Cargo.lock.
"""

import fnmatch
import hashlib
import io
import sys
import tarfile
import time
import tomllib
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import PurePosixPath

PATTERNS = ("licen[cs]e*", "copying*", "copyright*", "notice*", "unlicense*", "patents*")
NOT_TEXT = {".rs", ".toml", ".py", ".sh", ".html", ".hbs", ".json", ".yml", ".yaml"}


def get(url: str) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": "licence-collector"})
    for attempt in range(5):
        try:
            with urllib.request.urlopen(request, timeout=60) as reply:
                return reply.read()
        except OSError:
            if attempt == 4:
                raise
            time.sleep(2 ** attempt)


def crate(package):
    name, version = package["name"], package["version"]
    data = get(f"https://static.crates.io/crates/{name}/{name}-{version}.crate")
    if hashlib.sha256(data).hexdigest() != package["checksum"]:
        sys.exit(f"checksum mismatch: {name} {version}")
    texts, manifest = [], {}
    with tarfile.open(fileobj=io.BytesIO(data)) as tar:
        for member in sorted(tar.getmembers(), key=lambda m: m.name):
            path = PurePosixPath(*PurePosixPath(member.name).parts[1:])
            if not member.isfile():
                continue
            if str(path) == "Cargo.toml":
                manifest = tomllib.loads(tar.extractfile(member).read().decode())["package"]
            low = path.name.lower()
            in_dir = any(p.lower() in ("licenses", "license") for p in path.parts[:-1])
            if path.suffix.lower() in NOT_TEXT:
                continue
            if in_dir or any(fnmatch.fnmatchcase(low, p) for p in PATTERNS):
                text = tar.extractfile(member).read().decode("utf-8", "replace")
                text = "\n".join(line.rstrip() for line in text.splitlines()).strip("\n")
                if text:
                    texts.append((str(path), text))
    return name, version, manifest, texts


def main():
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    version, out = sys.argv[1:]
    lock = tomllib.loads(get(
        f"https://raw.githubusercontent.com/astral-sh/uv/{version}/Cargo.lock").decode())
    registry = "registry+https://github.com/rust-lang/crates.io-index"
    other = [p["name"] for p in lock["package"] if p.get("source", registry) != registry]
    if other:
        sys.exit(f"crates from another source are not handled: {' '.join(other)}")
    packages = [p for p in lock["package"] if "source" in p]
    with ThreadPoolExecutor(8) as pool:
        crates = list(pool.map(crate, packages))

    numbers, listing = {}, []
    for name, ver, manifest, texts in crates:
        refs = []
        for path, text in texts:
            # One copy of texts that differ only in line breaks and indentation.
            number, _ = numbers.setdefault(" ".join(text.split()), (len(numbers) + 1, text))
            refs.append(f"{path} [{number}]")
        licence = manifest.get("license") or f"see {manifest.get('license-file', '?')}"
        if not refs:
            authors = ", ".join(manifest.get("authors", [])) or "not stated"
            refs = [f"no text in the crate; authors: {authors}; {manifest.get('repository', '')}"]
        listing.append(f"{name} {ver}: {licence}\n    " + "\n    ".join(refs))
    with open(out, "w", encoding="utf-8") as f:
        f.write(f"Rust crates in uv {version}, from its Cargo.lock ({len(crates)} crates).\n"
                "Some of them are only used on other platforms or in uv's tests.\n"
                "The number in brackets is the number of the licence text below.\n\n")
        f.write("\n".join(listing) + "\n")
        for number, text in numbers.values():
            f.write(f"\n{'=' * 30} [{number}] {'=' * 30}\n\n{text}\n")
    bare = [c[0] for c in crates if not c[3]]
    print(f"{len(crates)} crates, {len(numbers)} texts, {len(bare)} crates without a text")


if __name__ == "__main__":
    main()
