#!/usr/bin/env python3
"""Check the OpenSSL and the FFmpeg licence in a finished build: an AppDir, .AppImage, Windows folder or .zip.

Fails when
  - a binary file contains OpenSSL 1.1.1, or an OpenSSL other than the one deps/OpenSSL/OpenSSL.cmake pins;
  - a program that needs OpenSSL does not contain the pinned one, so a search that finds nothing cannot pass;
  - an FFmpeg library is not under the licence we chose for the platform.

--https also makes an HTTPS request with the bundled Python, with certificate checks. That needs the network.

The Python of the Windows build is not ours: it has the OpenSSL that CPython ships (deps/python3/python3.cmake).
"""
import argparse
import os
import re
import subprocess
import sys
from pathlib import Path

from appimage_licences import is_windows_tree, unpacked

# "OpenSSL 3.5.10 1 Dec 2026". The date tells it from a help text that names a version.
BANNER = re.compile(rb"OpenSSL (\d+\.\d+\.\d+[a-z]*)(?:-[\w.-]+)? +\d{1,2} [A-Z][a-z]{2} \d{4}")
OLD = re.compile(rb"OpenSSL 1\.1\.1[a-z]*")
LICENCE = re.compile(rb"lib(?:av|sw|post)\w+ license: ([^\0]+)")

# LGPL 3 on Linux, because FFmpeg contains OpenSSL there, which is under Apache-2.0.
LINUX = {
    "openssl": ("bin/orca-slicer", "lib/orca-runtime/libavformat.so*", "lib/python/lib/python3*/lib-dynload/_ssl.*.so"),
    "ffmpeg": ("lib/orca-runtime/libav*.so*", "lib/orca-runtime/libsw*.so*"),
    "licence": "LGPL version 3 or later",
    "python": "lib/python/bin/python3",
    "foreign": (),
}
WINDOWS = {
    "openssl": ("OrcaSlicer.dll",),
    "ffmpeg": ("av*.dll", "sw*.dll"),
    "licence": "LGPL version 2.1 or later",
    "python": "python/python.exe",
    "foreign": ("python/DLLs/libcrypto-3.dll", "python/DLLs/libssl-3.dll"),
}
CA_FILES = ("/etc/ssl/certs/ca-certificates.crt", "/etc/pki/tls/certs/ca-bundle.crt", "/etc/ssl/ca-bundle.pem")
HTTPS = """
import ssl, time, urllib.request
print("bundled Python:", ssl.OPENSSL_VERSION)
for wait in (5, 20, 0):
    try:
        with urllib.request.urlopen("https://github.com/robots.txt", timeout=30) as reply:
            print("HTTPS request:", reply.status, len(reply.read()), "bytes")
        break
    except OSError as error:
        print("HTTPS request failed:", error)
        if not wait:
            raise
        time.sleep(wait)
"""


def pinned_version(repo):
    text = re.sub(r"(?m)^\s*#.*$", "", (repo / "deps/OpenSSL/OpenSSL.cmake").read_text(encoding="utf-8"))
    found = re.findall(r"/openssl-([\d.]+)\.tar\.gz", text)
    if len(found) != 1:
        sys.exit("error: found no single OpenSSL version in deps/OpenSSL/OpenSSL.cmake")
    return found[0]


def check_tree(tree, version):
    """What is wrong with the tree, one line each."""
    expected = WINDOWS if is_windows_tree(tree) else LINUX
    errors, contents = [], {}
    for path in sorted(p for p in tree.rglob("*") if p.is_file() and not p.is_symlink()):
        name, data = path.relative_to(tree).as_posix(), path.read_bytes()
        if b"\0" not in data:
            continue  # Text, such as ssl.py, may talk about old versions.
        found = {v.decode() for v in BANNER.findall(data)}
        contents[name] = found, {v.decode() for v in LICENCE.findall(data)}
        if found:
            print(f"{name}: OpenSSL {', '.join(sorted(found))}")
        if old := OLD.search(data):
            errors.append(f"{name}: {old[0].decode()}, which gets no security fixes")
        elif found - {version} and name not in expected["foreign"]:
            errors.append(f"{name}: OpenSSL {', '.join(sorted(found))}, expected {version}")

    def matching(patterns):
        for pattern in patterns:
            names = [n for n in contents if (tree / n) in set(tree.glob(pattern))]
            if not names:
                errors.append(f"no file matches {pattern}")
            yield from names

    for name in matching(expected["openssl"]):
        if not contents[name][0]:
            errors.append(f"{name}: no OpenSSL version found, expected {version}")
    for name in matching(expected["ffmpeg"]):
        print(f"{name}: {', '.join(contents[name][1])}")
        if contents[name][1] != {expected["licence"]}:
            errors.append(f"{name}: licence {', '.join(contents[name][1]) or 'not found'}, expected {expected['licence']}")
    return errors


def https_request(tree):
    env = {k: v for k, v in os.environ.items() if not k.startswith("SSL_")}
    if not is_windows_tree(tree):
        # The program does the same at its start (CurlGlobalInit in Http.cpp).
        env["SSL_CERT_FILE"] = next(f for f in CA_FILES if os.path.exists(f))
    sys.stdout.flush()
    python = tree / (WINDOWS if is_windows_tree(tree) else LINUX)["python"]
    return subprocess.run([str(python), "-I", "-c", HTTPS], env=env).returncode == 0


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--https", action="store_true", help="also make a request with the bundled Python")
    parser.add_argument("target", type=Path)
    args = parser.parse_args()
    version = pinned_version(Path(__file__).resolve().parents[1])
    with unpacked(args.target.resolve()) as tree:
        errors = check_tree(tree, version)
        if args.https and not https_request(tree):
            errors.append("the bundled Python cannot make an HTTPS request")
    for error in errors:
        print(f"error: {error}")
    print("OPENSSL-CHECK-FAILED" if errors else f"OPENSSL-CHECK-PASSED {version}")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
