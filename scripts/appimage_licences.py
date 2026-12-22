#!/usr/bin/env python3
"""Ship the licence texts of QFS and every bundled component in the Linux AppImage.

collect  Fill <appdir>/share/licenses/ at build time:
           QualityFirstSlicer/LICENSE.txt   the repo's LICENSE.txt
           <Dep>/                           the licence texts each deps/ ExternalProject installed
                                            into the deps install tree (deps/licence_texts.cmake);
                                            files under its sources/ give <file>.notice.txt
           deps_src/<name>/                 licence files at the root of each deps_src/ component
           <debian-package>/copyright       for each system library bundled_dependency_closure copied
         plus the extra sources in scripts/appimage_licences/sources.txt, and
         BUNDLED-LIBRARIES.txt, which names the component of every bundled ELF file.

check    Fail when a component has no licence file under share/licenses/, unless it is on
         scripts/appimage_licences/allowlist.txt with a reason. Takes the AppDir or the
         final .AppImage (which it extracts), so it also sees what a repack changed.

The expected components come from the repo and the deps build tree, not from what was
collected, so a component the collector skipped shows up as missing.
"""

import argparse
import fnmatch
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

QFS = "QualityFirstSlicer"
LICENSES = Path("share") / "licenses"
MANIFEST = "BUNDLED-LIBRARIES.txt"
CONFIG_DIR = Path("scripts") / "appimage_licences"
# Names of licence files and directories at the root of a source tree.
PATTERNS = ("licen[cs]e*", "copying*", "copyright*", "notice*", "unlicense*", "*_lgpl_*",
            "*lgpl_exception*")
UNRESOLVED = "?"

README = """\
Licences of Quality-First Slicer (QFS) and the components bundled in this AppImage.

QualityFirstSlicer/  QFS itself (GNU AGPL-3.0).
deps_src/<name>/     components vendored in the QFS source tree.
<name>/              libraries built from source by deps/ or, for system libraries copied
                     into lib/, the Debian package they came from (its copyright file).
BUNDLED-LIBRARIES.txt names the component of every shared library in lib/.

This software makes use of facilities provided by the Open CASCADE Technology software
(OCCT, https://dev.opencascade.org), used under the GNU LGPL 2.1 with the Open CASCADE
exception; see OCCT/.

The corresponding source of this build is the release tag of
https://github.com/dvystrcil/OrcaSlicer that the AppImage was built from.
"""


def fail(msg: str, code: int = 2):
    print(f"appimage_licences: error: {msg}", file=sys.stderr)
    sys.exit(code)


def is_licence_name(name: str) -> bool:
    low = name.lower()
    return any(fnmatch.fnmatchcase(low, p) for p in PATTERNS)


DEPS_BUILT = "DEPS-BUILT.txt"
# The deps install tree, as deps/CMakeLists.txt names it (destdir is the old name).
DEPS_PREFIXES = (Path("OrcaSlicer_dep") / "usr" / "local", Path("destdir") / "usr" / "local")


def deps_licence_root(deps_build: Path) -> Path:
    """share/licenses of the deps install tree, which the deps cache keeps."""
    for prefix in DEPS_PREFIXES:
        root = deps_build / prefix / LICENSES
        if (root / DEPS_BUILT).is_file():
            return root
    fail(f"no {DEPS_BUILT} under {deps_build}/{{{','.join(str(p) for p in DEPS_PREFIXES)}}}"
         f"/{LICENSES}: the deps tree was built without licence texts or is not a deps tree")


def required_deps(repo: Path):
    """Deps that deps/CMakeLists.txt includes unconditionally (at column 0)."""
    cmake = repo / "deps" / "CMakeLists.txt"
    names = re.findall(r"^include\((\w+)/\1\.cmake\)", cmake.read_text(), re.MULTILINE)
    if not names:
        fail(f"{cmake} names no dependency; cannot tell which deps the build makes")
    return names


def checked_dep_names(repo: Path, deps_build: Path):
    """The deps built in deps_build; fails if one deps/CMakeLists.txt always builds is absent,
    so a wrong or empty deps tree cannot pass as a build with nothing to license."""
    if not deps_build.is_dir():
        fail(f"deps build tree not found: {deps_build}")
    built = (deps_licence_root(deps_build) / DEPS_BUILT).read_text().split()
    absent = [n for n in required_deps(repo) if n not in built]
    if absent:
        fail(f"{DEPS_BUILT} in {deps_build} lacks deps the build always makes: {' '.join(absent)}")
    return built


def copy_installed_licences(src: Path, dst: Path):
    """Copy a dep's installed licence directory; files under sources/ become notices."""
    if not src.is_dir():
        return
    for entry in sorted(src.iterdir()):
        if entry.name == "sources" and entry.is_dir():
            for f in sorted(entry.iterdir()):
                if f.is_file():
                    dst.mkdir(parents=True, exist_ok=True)
                    (dst / f"{f.name}.notice.txt").write_text(
                        leading_comment(f.read_text(errors="replace")))
        elif entry.is_dir():
            shutil.copytree(entry, dst / entry.name, dirs_exist_ok=True)
        elif entry.is_file():
            dst.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(entry, dst / entry.name)


def vendored_names(repo: Path):
    for p in sorted((repo / "deps_src").iterdir()):
        if p.is_dir():
            yield p.name


def read_table(path: Path):
    """Yield the whitespace-separated fields of each non-comment line, with its number."""
    for n, line in enumerate(path.read_text().splitlines(), 1):
        line = line.strip()
        if line and not line.startswith("#"):
            yield n, line.split(None, 2)


def leading_comment(text: str) -> str:
    """The comment block a source file starts with: // lines and /* */ blocks."""
    out, in_block = [], False
    for line in text.splitlines():
        s = line.strip()
        if in_block:
            out.append(line)
            if "*/" in s:
                in_block = False
        elif s.startswith("//") or not s:
            out.append(line)
        elif s.startswith("/*"):
            out.append(line)
            in_block = "*/" not in s[2:]
        else:
            break
    return "\n".join(out).strip("\n") + "\n"


def copy_licences_from_root(src: Path, dst: Path):
    if not src.is_dir():
        return
    for entry in sorted(src.iterdir()):
        if not is_licence_name(entry.name):
            continue
        dst.mkdir(parents=True, exist_ok=True)
        if entry.is_dir():
            shutil.copytree(entry, dst / entry.name, dirs_exist_ok=True)
        elif entry.is_file():
            shutil.copyfile(entry, dst / entry.name)


def resolve(path: str, repo: Path, deps_build: Path, licence_root: Path) -> Path:
    if path.startswith("@licences/"):
        return licence_root / path[len("@licences/"):]
    if path.startswith("@deps/"):
        return deps_build / path[len("@deps/"):]
    if path.startswith("@repo/"):
        return repo / path[len("@repo/"):]
    fail(f"source path must start with @licences/, @deps/ or @repo/: {path}")


def dpkg_package(path: Path):
    """The Debian package that owns a library path, trying the /usr-merged twin too."""
    s = str(path)
    candidates = [s]
    if s.startswith("/usr/"):
        candidates.append(s[len("/usr"):])
    else:
        candidates.append("/usr" + s)
    for c in candidates:
        try:
            out = subprocess.run(["dpkg", "-S", c], capture_output=True, text=True)
        except FileNotFoundError:
            return None
        if out.returncode == 0 and out.stdout:
            pkg = out.stdout.splitlines()[0].split(":", 1)[0].split(",")[0].strip()
            return pkg or None
    return None


def collect(args):
    repo, deps_build, appdir = args.repo.resolve(), args.deps_build.resolve(), args.appdir
    out = appdir / LICENSES
    out.mkdir(parents=True, exist_ok=True)
    (out / "README.txt").write_text(README)

    (out / QFS).mkdir(exist_ok=True)
    shutil.copyfile(repo / "LICENSE.txt", out / QFS / "LICENSE.txt")

    dep_list = checked_dep_names(repo, deps_build)
    licence_root = deps_licence_root(deps_build)
    for name in dep_list:
        copy_installed_licences(licence_root / name, out / name)
    for name in vendored_names(repo):
        copy_licences_from_root(repo / "deps_src" / name, out / "deps_src" / name)

    so_rules, path_rules = [], []
    for n, fields in read_table(repo / CONFIG_DIR / "sources.txt"):
        if len(fields) < 2:
            fail(f"sources.txt:{n}: expected '<component> <file|notice|so> <path-or-glob>'")
        component, kind = fields[0], fields[1]
        arg = fields[2] if len(fields) > 2 else ""
        if kind == "so":
            so_rules.append((arg, component))
            continue
        if kind == "path":
            path_rules.append((arg, component))
            continue
        src = resolve(arg, repo, deps_build, licence_root)
        if not src.is_file():
            fail(f"sources.txt:{n}: {src} does not exist")
        dst = out / component
        dst.mkdir(parents=True, exist_ok=True)
        if kind == "file":
            shutil.copyfile(src, dst / src.name)
        elif kind == "notice":
            text = leading_comment(src.read_text(errors="replace"))
            (dst / f"{src.name}.notice.txt").write_text(text)
        else:
            fail(f"sources.txt:{n}: unknown kind '{kind}'")

    lines = []
    if args.bundled_libs and args.bundled_libs.is_file():
        for line in args.bundled_libs.read_text().splitlines():
            if not line.strip():
                continue
            rel, _, source = line.partition("\t")
            source = Path(source)
            component = UNRESOLVED
            real = source.resolve()
            appdir_real = appdir.resolve()
            if real.is_relative_to(appdir_real):
                # Copied from a file already in the AppDir (libpython from the staged
                # CPython runtime in lib/python/): the path rules name its component.
                inside = str(real.relative_to(appdir_real))
                component = next((c for g, c in path_rules if fnmatch.fnmatchcase(inside, g)),
                                 UNRESOLVED)
            elif real.is_relative_to(deps_build):
                component = next((c for g, c in so_rules
                                  if fnmatch.fnmatchcase(Path(rel).name, g)), UNRESOLVED)
            else:
                pkg = dpkg_package(source)
                copyright_file = Path("/usr/share/doc") / (pkg or "") / "copyright"
                if pkg and copyright_file.is_file():
                    (out / pkg).mkdir(exist_ok=True)
                    shutil.copyfile(copyright_file, out / pkg / "copyright")
                    component = pkg
            if component == UNRESOLVED:
                print(f"appimage_licences: warning: no licence source for {rel} ({source})",
                      file=sys.stderr)
            lines.append(f"{rel}\t{component}")
    listed = {line.partition("\t")[0] for line in lines}
    for rel in bundled_elf_files(appdir):
        component = next((c for g, c in path_rules if fnmatch.fnmatchcase(rel, g)), None)
        if rel not in listed and component:
            lines.append(f"{rel}\t{component}")
    (out / MANIFEST).write_text("".join(f"{line}\n" for line in sorted(set(lines))))
    print(f"appimage_licences: collected into {out}")


def is_elf(path: Path) -> bool:
    try:
        with path.open("rb") as f:
            return f.read(4) == b"\x7fELF"
    except OSError:
        return False


def bundled_elf_files(appdir: Path):
    """Every regular ELF file except QFS's own bin/ and the CPython runtime in lib/python."""
    for root, dirs, files in os.walk(appdir):
        rel_root = Path(root).relative_to(appdir)
        if rel_root.parts[:1] == ("bin",) or rel_root.parts[:2] == ("lib", "python"):
            dirs[:] = []
            continue
        for f in files:
            p = Path(root) / f
            if not p.is_symlink() and p.is_file() and is_elf(p):
                yield str(rel_root / f)


def has_licence(directory: Path) -> bool:
    return directory.is_dir() and any(p.is_file() and p.stat().st_size > 0
                                      for p in directory.rglob("*"))


def check_appdir(appdir: Path, repo: Path, deps_build: Path) -> int:
    allow = {}
    for n, fields in read_table(repo / CONFIG_DIR / "allowlist.txt"):
        if len(fields) < 2:
            fail(f"allowlist.txt:{n}: '{fields[0]}' needs a reason")
        allow[fields[0]] = " ".join(fields[1:])

    lic = appdir / LICENSES
    expected = {QFS: "the QFS licence"}
    for name in checked_dep_names(repo, deps_build):
        expected[name] = "built by deps/"
    for name in vendored_names(repo):
        expected[f"deps_src/{name}"] = "vendored in deps_src/"

    missing = []
    manifest = {}
    if (lic / MANIFEST).is_file():
        for line in (lic / MANIFEST).read_text().splitlines():
            rel, _, component = line.partition("\t")
            manifest[rel] = component
    for rel in sorted(bundled_elf_files(appdir)):
        component = manifest.get(rel)
        if component is None or component == UNRESOLVED:
            if rel not in allow:
                missing.append(f"{rel} (bundled library with no licence source)")
            continue
        expected.setdefault(component, f"source of {rel}")

    allowlisted = 0
    for component in sorted(expected):
        if component in allow:
            allowlisted += 1
            continue
        if not has_licence(lic / component):
            missing.append(f"{component} ({expected[component]})")

    qfs = lic / QFS / "LICENSE.txt"
    if qfs.is_file() and qfs.read_bytes() != (repo / "LICENSE.txt").read_bytes():
        missing.append(f"{QFS} (LICENSE.txt differs from the repo's LICENSE.txt)")

    for m in missing:
        print(f"missing licence: {m}")
    print(f"licences: {len(expected)} components, {len(missing)} missing, "
          f"{allowlisted} allowlisted")
    return 1 if missing else 0


def check(args):
    repo, deps_build = args.repo.resolve(), args.deps_build.resolve()
    if not deps_build.is_dir():
        fail(f"deps build tree not found: {deps_build}")
    target = args.target.resolve()
    if target.is_dir():
        return check_appdir(target, repo, deps_build)
    if not target.is_file():
        fail(f"not an AppDir or AppImage: {target}")
    with tempfile.TemporaryDirectory(prefix="appimage-licences-") as tmp:
        subprocess.run([str(target), "--appimage-extract"], cwd=tmp, check=True,
                       stdout=subprocess.DEVNULL)
        return check_appdir(Path(tmp) / "squashfs-root", repo, deps_build)


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("collect")
    c.add_argument("--repo", type=Path, required=True)
    c.add_argument("--deps-build", type=Path, required=True)
    c.add_argument("--bundled-libs", type=Path,
                   help="file of '<path in appdir>\\t<source path>' lines")
    c.add_argument("appdir", type=Path)
    k = sub.add_parser("check")
    k.add_argument("--repo", type=Path, required=True)
    k.add_argument("--deps-build", type=Path, required=True)
    k.add_argument("target", type=Path, help="AppDir or .AppImage")
    args = ap.parse_args()
    if args.cmd == "collect":
        collect(args)
        return 0
    return check(args)


if __name__ == "__main__":
    sys.exit(main())
