#!/usr/bin/env python3
"""Ship the licence texts of QFS and every bundled component in the Linux AppImage and the
Windows portable zip.

collect  Fill <appdir>/share/licenses/ at build time:
           QualityFirstSlicer/LICENSE.txt   the repo's LICENSE.txt
           <Dep>/                           the licence texts each deps/ ExternalProject installed
                                            into the deps install tree (deps/licence_texts.cmake);
                                            files under its sources/ give <file>.notice.txt
           <component>/nested/<path>        licences of other projects inside a component's source
           deps_src/<name>/                 licence files at the root of each deps_src/ component
           <debian-package>/copyright       for each system library bundled_dependency_closure copied,
                                            and each static system library the app build links
         plus the extra sources in scripts/appimage_licences/sources.txt, and
         BUNDLED-LIBRARIES.txt, which names the component of every bundled ELF file, font and
         file in resources/web/include/, and
         SYSTEM-PACKAGES.txt, which names the source package of every system library.

check    Fail when a component has no licence file under share/licenses/, unless it is on
         scripts/appimage_licences/allowlist.txt with a reason. Also fail when a file differs
         from the SHA-256 that sources.txt pins. Takes the AppDir or the
         final .AppImage (which it extracts), so it also sees what a repack changed.

fetch-source  Download the source package a bundled system library was built from, in the exact
         version SYSTEM-PACKAGES.txt names. The release attaches it for LGPL libraries.

The expected components come from the repo and the deps build tree, not from what was
collected, so a component the collector skipped shows up as missing. The check needs one
licence file per component. It cannot tell that a notice nested inside a component is missing.
Static system libraries come from the Ninja files of the app build, as absolute .a paths; one
linked as -l<name> is not seen.

A tree that holds orca-slicer.exe is the Windows one. Its texts go to licenses/, sources-windows.txt
is read before sources.txt, every PE file needs a component, and check also takes the .zip. The
static libraries that Microsoft's toolchain links are not looked for.
"""

import argparse
import fnmatch
import hashlib
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

QFS = "QualityFirstSlicer"
LICENSES = Path("share") / "licenses"
MANIFEST = "BUNDLED-LIBRARIES.txt"
SYSTEM_PACKAGES = "SYSTEM-PACKAGES.txt"
NESTED = "nested"
STATIC = "static:"
CONFIG_DIR = Path("scripts") / "appimage_licences"
# Names of licence files and directories at the root of a source tree.
PATTERNS = ("licen[cs]e*", "copying*", "copyright*", "notice*", "unlicense*", "patents*",
            "third-party*", "readme.ijg", "*_lgpl_*", "*lgpl_exception*")
# Below the root: directories of test data, and files that are not licence texts. Keep in step
# with deps/licence_texts.cmake.
SKIP_DIRS = re.compile(r"(tests?|testing|testdata|samples?|examples?|demos?|bench)", re.IGNORECASE)
NOT_TEXT = {f".{e}" for e in ("py pl pm sh js css h hh hpp hxx c cc cpp cxx cs java in cmake xml "
                              "xsl html adoc qbk rtf png jpg jpeg svg gif ico").split()}
UNRESOLVED = "?"
# Folders of third-party fonts and JavaScript, where every file needs a component.
ASSET_DIRS = (Path("resources") / "fonts", Path("resources") / "web" / "include")
LAUNCHPAD_FILES = "https://launchpad.net/ubuntu/+archive/primary/+sourcefiles"

README = """\
Licences of Quality-First Slicer (QFS) and the components bundled in this {package}.

QualityFirstSlicer/  QFS itself (GNU AGPL-3.0).
deps_src/<name>/     components vendored in the QFS source tree.
{names}<name>/nested/       other projects whose source is inside that component. Some of these
                     texts are for code that this build does not use. A text identical
                     to another one of the same component is not repeated.
fonts/<name>/        fonts in resources/fonts/.
web/<name>/          JavaScript libraries in resources/web/include/.
{manifests}
This software makes use of facilities provided by the Open CASCADE Technology software
(OCCT, https://dev.opencascade.org), used under the GNU LGPL 2.1 with the Open CASCADE
exception; see OCCT/.

HarmonyOS Sans Fonts are used in this software. Copyright 2021 Huawei Device Co., Ltd.; see
fonts/HarmonyOS_Sans/. The font files are unmodified.

The source of QFS and of the libraries built by deps/ and deps_src/ is the release tag of
https://github.com/dvystrcil/OrcaSlicer that the {package} was built from. {sources}uv is a prebuilt program from
https://github.com/astral-sh/uv, which has its source.
"""
README_LINUX = {
    "package": "AppImage",
    "names": """\
<name>/              libraries built from source by deps/ or, for system libraries copied
                     into lib/, the Debian package they came from (its copyright file).
""",
    "manifests": """\
BUNDLED-LIBRARIES.txt names the component of every shared library in lib/, of every system
                     library linked into the program ("static:"), and of every font and
                     web library.
SYSTEM-PACKAGES.txt  names the package, source package, source version and source page of
                     every library that comes from the build system's Linux distribution.
""",
    "sources": """The source of the
distribution's libraries is at the pages in SYSTEM-PACKAGES.txt. """,
}
README_WINDOWS = {
    "package": "zip",
    "names": """\
<name>/              libraries built from source by deps/, and prebuilt libraries.
""",
    "manifests": """\
BUNDLED-LIBRARIES.txt names the component of every program file, font and web library.
""",
    "sources": """GMP 5.0.1 and
MPFR 3.0.0 are prebuilt libraries that the OrcaSlicer source tree holds; the GNU project has
their source: https://ftp.gnu.org/gnu/gmp/gmp-5.0.1.tar.bz2 and
https://ftp.gnu.org/gnu/mpfr/mpfr-3.0.0.tar.bz2. WebView2Loader.dll and the Visual C++ runtime
come from Microsoft. """,
}


def fail(msg: str, code: int = 2):
    print(f"appimage_licences: error: {msg}", file=sys.stderr)
    sys.exit(code)


def is_windows_tree(tree: Path) -> bool:
    return (tree / "orca-slicer.exe").is_file()


def licence_dir(tree: Path) -> Path:
    return tree / ("licenses" if is_windows_tree(tree) else LICENSES)


def source_rules(repo: Path, windows: bool):
    """(file:line, fields) of sources.txt; the Windows rules come first, so they win."""
    for name in (*(("sources-windows.txt",) if windows else ()), "sources.txt"):
        for n, fields in read_table(repo / CONFIG_DIR / name):
            yield f"{name}:{n}", fields


def is_licence_name(name: str) -> bool:
    low = name.lower()
    return any(fnmatch.fnmatchcase(low, p) for p in PATTERNS)


DEPS_BUILT = "DEPS-BUILT.txt"
# deps/CMakeLists.txt includes these for every platform but does not build them on Windows.
NOT_ON_WINDOWS = {"Qhull"}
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


def checked_dep_names(repo: Path, deps_build: Path, windows: bool):
    """The deps built in deps_build; fails if one deps/CMakeLists.txt always builds is absent,
    so a wrong or empty deps tree cannot pass as a build with nothing to license."""
    if not deps_build.is_dir():
        fail(f"deps build tree not found: {deps_build}")
    built = (deps_licence_root(deps_build) / DEPS_BUILT).read_text().split()
    absent = [n for n in required_deps(repo)
              if n not in built and not (windows and n in NOT_ON_WINDOWS)]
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


def copy_nested_licences(src: Path, dst: Path):
    """Licence texts below the root of a vendored component, unless already copied."""
    seen = {p.read_bytes() for p in dst.rglob("*") if p.is_file()}
    for root, dirs, files in os.walk(src):
        dirs[:] = sorted(d for d in dirs if not SKIP_DIRS.fullmatch(d))
        rel = Path(root).relative_to(src)
        if not rel.parts:
            continue
        for f in sorted(files):
            path = Path(root) / f
            if not is_licence_name(f) or path.suffix.lower() in NOT_TEXT:
                continue
            data = path.read_bytes()
            if data in seen:
                continue
            seen.add(data)
            (dst / NESTED / rel).mkdir(parents=True, exist_ok=True)
            (dst / NESTED / rel / f).write_bytes(data)


def static_system_libs(build_dir: Path, *own: Path):
    """Static libraries outside the build, deps and repo trees that the app build links."""
    ninja = sorted(build_dir.glob("CMakeFiles/impl-*.ninja")) or sorted(build_dir.glob("build.ninja"))
    if not ninja:
        fail(f"no ninja file in {build_dir}: cannot tell which static system libraries are linked")
    own = [str(d.resolve()) + os.sep for d in (build_dir, *own)]
    libs = set()
    for path in ninja:
        libs.update(re.findall(r"(?<![^\s=])/[^\s:|$]+\.a(?!\S)", path.read_text(errors="replace")))
    return sorted(lib for lib in libs
                  if not any(str(Path(lib).resolve()).startswith(d) for d in own))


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


def source_package(pkg: str):
    """Source package, version and page of an installed package: its source is not in our tag."""
    out = subprocess.run(["dpkg-query", "-W", "-f", "${source:Package}\\t${source:Version}\\n", pkg],
                         capture_output=True, text=True)
    fields = out.stdout.splitlines()[0].split("\t") if out.stdout else []
    if out.returncode != 0 or len(fields) != 2:
        fail(f"no source package known for {pkg}")
    name, version = fields
    return name, version, f"https://launchpad.net/ubuntu/+source/{name}/{version}"


def collect_system_licence(source: Path, out: Path, packages: set) -> str:
    """Ship the copyright file of the package that owns source; the package is its component."""
    pkg = dpkg_package(source)
    copyright_file = Path("/usr/share/doc") / (pkg or "") / "copyright"
    if not pkg or not copyright_file.is_file():
        return UNRESOLVED
    (out / pkg).mkdir(exist_ok=True)
    shutil.copyfile(copyright_file, out / pkg / "copyright")
    packages.add(pkg)
    return pkg


def collect(args):
    repo, deps_build, appdir = args.repo.resolve(), args.deps_build.resolve(), args.appdir
    windows = is_windows_tree(appdir)
    out = licence_dir(appdir)
    out.mkdir(parents=True, exist_ok=True)
    (out / "README.txt").write_text(
        README.format_map(README_WINDOWS if windows else README_LINUX))

    (out / QFS).mkdir(exist_ok=True)
    shutil.copyfile(repo / "LICENSE.txt", out / QFS / "LICENSE.txt")

    dep_list = checked_dep_names(repo, deps_build, windows)
    licence_root = deps_licence_root(deps_build)
    for name in dep_list:
        copy_installed_licences(licence_root / name, out / name)
    for name in vendored_names(repo):
        copy_licences_from_root(repo / "deps_src" / name, out / "deps_src" / name)
        copy_nested_licences(repo / "deps_src" / name, out / "deps_src" / name)

    so_rules, path_rules = [], []
    for where, fields in source_rules(repo, windows):
        if len(fields) < 2:
            fail(f"{where}: expected '<component> <file|notice|so> <path-or-glob>'")
        component, kind = fields[0], fields[1]
        arg = fields[2] if len(fields) > 2 else ""
        if kind == "so":
            so_rules.append((arg, component))
            continue
        if kind == "path":
            path_rules.append((arg, component))
            continue
        if kind in ("sha256", "contains"):  # for check
            continue
        src = resolve(arg, repo, deps_build, licence_root)
        if not src.is_file():
            fail(f"{where}: {src} does not exist")
        dst = out / component
        dst.mkdir(parents=True, exist_ok=True)
        if kind == "file":
            shutil.copyfile(src, dst / src.name)
        elif kind == "notice":
            text = leading_comment(src.read_text(errors="replace"))
            (dst / f"{src.name}.notice.txt").write_text(text)
        else:
            fail(f"{where}: unknown kind '{kind}'")

    lines, packages = [], set()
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
                component = collect_system_licence(source, out, packages)
            if component == UNRESOLVED:
                print(f"appimage_licences: warning: no licence source for {rel} ({source})",
                      file=sys.stderr)
            lines.append(f"{rel}\t{component}")
    listed = {line.partition("\t")[0] for line in lines}
    for rel in (*bundled_program_files(appdir), *bundled_assets(appdir)):
        component = next((c for g, c in path_rules if fnmatch.fnmatchcase(rel, g)), None)
        if rel not in listed and component:
            lines.append(f"{rel}\t{component}")
    for lib in [] if windows else static_system_libs(args.build_dir, deps_build, repo):
        component = collect_system_licence(Path(lib), out, packages)
        lines.append(f"{STATIC}{lib}\t{component}")
    if not windows:
        (out / SYSTEM_PACKAGES).write_text("".join(
            "\t".join((pkg, *source_package(pkg))) + "\n" for pkg in sorted(packages)))
    (out / MANIFEST).write_text("".join(f"{line}\n" for line in sorted(set(lines))))
    print(f"appimage_licences: collected into {out}")


def starts_with(path: Path, magic: bytes) -> bool:
    try:
        with path.open("rb") as f:
            return f.read(len(magic)) == magic
    except OSError:
        return False


def bundled_program_files(tree: Path):
    """Every PE file of the Windows tree, or the ELF files of the AppDir."""
    if not is_windows_tree(tree):
        yield from bundled_elf_files(tree)
        return
    for p in sorted(tree.rglob("*")):
        if p.is_file() and starts_with(p, b"MZ"):
            yield p.relative_to(tree).as_posix()


def bundled_elf_files(appdir: Path):
    """Every regular ELF file except QFS's own bin/ and the CPython runtime in lib/python."""
    for root, dirs, files in os.walk(appdir):
        rel_root = Path(root).relative_to(appdir)
        if rel_root.parts[:1] == ("bin",) or rel_root.parts[:2] == ("lib", "python"):
            dirs[:] = []
            continue
        for f in files:
            p = Path(root) / f
            if not p.is_symlink() and p.is_file() and starts_with(p, b"\x7fELF"):
                yield (rel_root / f).as_posix()


def bundled_assets(appdir: Path):
    """Every font and web library file; the licence texts beside them are not assets."""
    for folder in ASSET_DIRS:
        for p in sorted((appdir / folder).rglob("*")):
            if p.is_file() and p.suffix.lower() != ".txt" and not is_licence_name(p.name):
                yield p.relative_to(appdir).as_posix()


def has_licence(directory: Path) -> bool:
    """A licence of the component itself: one nested in its source does not count."""
    return directory.is_dir() and any(p.is_file() and p.stat().st_size > 0
                                      and p.relative_to(directory).parts[0] != NESTED
                                      for p in directory.rglob("*"))


def check_appdir(appdir: Path, repo: Path, deps_build: Path, build_dir: Path) -> int:
    allow = {}
    for n, fields in read_table(repo / CONFIG_DIR / "allowlist.txt"):
        if len(fields) < 2:
            fail(f"allowlist.txt:{n}: '{fields[0]}' needs a reason")
        allow[fields[0]] = " ".join(fields[1:])

    windows = is_windows_tree(appdir)
    lic = licence_dir(appdir)
    expected = {QFS: "the QFS licence"}
    for name in checked_dep_names(repo, deps_build, windows):
        expected[name] = "built by deps/"
    for name in vendored_names(repo):
        expected[f"deps_src/{name}"] = "vendored in deps_src/"

    missing = []
    manifest = {}
    if (lic / MANIFEST).is_file():
        for line in (lic / MANIFEST).read_text().splitlines():
            rel, _, component = line.partition("\t")
            manifest[rel] = component
    static = [] if windows else [STATIC + lib
                                 for lib in static_system_libs(build_dir, deps_build, repo)]
    for rel in [*sorted(bundled_program_files(appdir)), *bundled_assets(appdir), *static]:
        component = manifest.get(rel)
        if component is None or component == UNRESOLVED:
            if rel not in allow:
                missing.append(f"{rel} (bundled file with no licence source)")
            continue
        expected.setdefault(component, f"source of {rel}")

    allowlisted = 0
    for component in sorted(expected):
        if component in allow:
            allowlisted += 1
            continue
        if not has_licence(lic / component):
            missing.append(f"{component} ({expected[component]})")

    for where, fields in source_rules(repo, windows):
        if fields[1:2] not in (["sha256"], ["contains"]):
            continue
        pin = fields[2].split(None, 1) if len(fields) > 2 else []
        if len(pin) != 2:
            fail(f"{where}: expected '<component> sha256 <digest> <path>' or "
                 "'<component> contains <path> <text>'")
        if fields[1] == "contains":
            rel, text = pin
            holder = appdir / rel
            if not holder.is_file() or text not in holder.read_text(errors="replace"):
                missing.append(f"{fields[0]} ({rel} does not contain '{text}')")
            continue
        digest, rel = pin
        pinned = appdir / rel
        if not pinned.is_file() or hashlib.sha256(pinned.read_bytes()).hexdigest() != digest:
            missing.append(f"{fields[0]} ({rel} is not the original file its licence requires)")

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
        return check_appdir(target, repo, deps_build, args.build_dir)
    if not target.is_file():
        fail(f"not an AppDir or AppImage: {target}")
    with tempfile.TemporaryDirectory(prefix="appimage-licences-") as tmp:
        if zipfile.is_zipfile(target) and target.suffix.lower() == ".zip":
            with zipfile.ZipFile(target) as archive:
                archive.extractall(tmp)
            trees = [p.parent for p in Path(tmp).glob("*/orca-slicer.exe")]
            if len(trees) != 1:
                fail(f"{target} does not hold one folder with orca-slicer.exe")
            return check_appdir(trees[0], repo, deps_build, args.build_dir)
        subprocess.run([str(target), "--appimage-extract"], cwd=tmp, check=True,
                       stdout=subprocess.DEVNULL)
        return check_appdir(Path(tmp) / "squashfs-root", repo, deps_build, args.build_dir)


def download(url: str) -> bytes:
    for attempt in range(5):
        try:
            with urllib.request.urlopen(url, timeout=60) as reply:
                return reply.read()
        except OSError as e:
            if attempt == 4:
                fail(f"cannot download {url}: {e}")
            time.sleep(5 * 2 ** attempt)


def fetch_source(packages: Path, name: str, out: Path):
    """Write the .dsc and the files it lists, checked against the SHA-256 sums in it."""
    versions = {f[2] for f in (line.split("\t") for line in packages.read_text().splitlines())
                if f[1] == name}
    if len(versions) != 1:
        fail(f"{packages} names {len(versions)} versions of source package {name}, expected 1")
    version = versions.pop()
    base = f"{LAUNCHPAD_FILES}/{name}/{urllib.parse.quote(version)}"
    # File names leave out the epoch.
    dsc_name = f"{name}_{version.partition(':')[2] or version}.dsc"
    dsc = download(f"{base}/{urllib.parse.quote(dsc_name)}")
    section = re.search(r"^Checksums-Sha256:[^\n]*\n((?: .*\n)+)", dsc.decode(), re.MULTILINE)
    if not section:
        fail(f"{dsc_name} has no SHA-256 sums")
    out.mkdir(parents=True, exist_ok=True)
    (out / dsc_name).write_bytes(dsc)
    for line in section.group(1).splitlines():
        digest, _, file_name = line.split()
        data = download(f"{base}/{urllib.parse.quote(file_name)}")
        if hashlib.sha256(data).hexdigest() != digest:
            fail(f"SHA-256 of {file_name} is not the one in {dsc_name}")
        (out / file_name).write_bytes(data)
    print(f"appimage_licences: source of {name} {version} in {out}")


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("collect")
    c.add_argument("--repo", type=Path, required=True)
    c.add_argument("--deps-build", type=Path, required=True)
    c.add_argument("--build-dir", type=Path, required=True, help="CMake build tree of the app")
    c.add_argument("--bundled-libs", type=Path,
                   help="file of '<path in appdir>\\t<source path>' lines")
    c.add_argument("appdir", type=Path)
    k = sub.add_parser("check")
    k.add_argument("--repo", type=Path, required=True)
    k.add_argument("--deps-build", type=Path, required=True)
    k.add_argument("--build-dir", type=Path, required=True, help="CMake build tree of the app")
    k.add_argument("target", type=Path, help="AppDir, .AppImage, Windows folder or .zip")
    f = sub.add_parser("fetch-source")
    f.add_argument("--packages", type=Path, required=True, help=f"the AppImage's {SYSTEM_PACKAGES}")
    f.add_argument("--out", type=Path, required=True)
    f.add_argument("name", help="source package name")
    args = ap.parse_args()
    if os.name == "nt" and not sys.flags.utf8_mode:
        fail("run this with python -X utf8: the licence texts are UTF-8")
    if args.cmd == "fetch-source":
        fetch_source(args.packages, args.name, args.out)
        return 0
    if args.cmd == "collect":
        collect(args)
        return 0
    return check(args)


if __name__ == "__main__":
    sys.exit(main())
