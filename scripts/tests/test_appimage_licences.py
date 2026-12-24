#!/usr/bin/env python3
"""Tests for scripts/appimage_licences.py (stdlib unittest, no external deps).

Run from the repo root:  python3 -m unittest discover -s scripts/tests -v
"""

import fnmatch
import hashlib
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parent.parent.parent
TOOL = REPO / "scripts" / "appimage_licences.py"
# The step every deps/ ExternalProject runs after it installs (deps/CMakeLists.txt).
INSTALL_LICENCES = REPO / "deps" / "licence_texts.cmake"
sys.path.insert(0, str(TOOL.parent))
import appimage_licences  # noqa: E402


def write(path: Path, text: str = "text\n") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


class Fixture:
    """A fake repo, deps build tree and AppDir in one temporary directory."""

    def __init__(self, root: Path):
        self.repo = root / "repo"
        self.deps = root / "deps-build"
        self.appdir = root / "AppDir"
        write(self.repo / "LICENSE.txt", "AGPL text\n")
        write(self.repo / "scripts" / "appimage_licences" / "allowlist.txt", "# component reason\n")
        write(self.repo / "scripts" / "appimage_licences" / "sources.txt", "# component kind path\n")
        # Every fixture builds one dep, as deps/CMakeLists.txt requires at least one.
        write(self.repo / "deps" / "CMakeLists.txt",
              "include(ExternalProject)\ninclude(Stub/Stub.cmake)\n")
        (self.repo / "deps_src").mkdir(parents=True)
        self.sources = root / "sources"
        # The deps cache keeps only the install tree, so that is all the fixture has.
        self.licences = self.deps / "OrcaSlicer_dep" / "usr" / "local" / "share" / "licenses"
        self.licences.mkdir(parents=True)
        self.deps_built = self.licences / "DEPS-BUILT.txt"
        self.deps_built.write_text("")
        (self.appdir / "bin").mkdir(parents=True)
        self.bundled = root / "bundled-libs.txt"
        self.bundled.write_text("")
        self.dep("Stub", "LICENSE")
        self.build = root / "build"
        self.link()

    def link(self, *libs: str):
        """The app's generated Ninja file, linking these libraries."""
        write(self.build / "CMakeFiles" / "impl-Release.ninja",
              "build Release/orca-slicer: LINK main.o | lib/libown.a\n"
              f"  LINK_LIBRARIES = lib/libown.a {self.deps}/OrcaSlicer_dep/usr/local/lib/libdep.a "
              f"{' '.join(libs)} -ldl\n")

    def dep(self, name: str, *files: str, notices=()) -> Path:
        """Build a dep: its source tree goes through deps/licence_texts.cmake."""
        src = self.sources / name
        src.mkdir(parents=True)
        for f in files:
            write(src / f, f"{name} {f}\n")
        for rel, text in notices:
            write(src / rel, text)
        subprocess.run(["cmake", f"-DSRC={src}", f"-DDST={self.licences / name}",
                        f"-DNOTICES={'|'.join(rel for rel, _ in notices)}",
                        "-P", str(INSTALL_LICENCES)], check=True, capture_output=True)
        self.deps_built.write_text(self.deps_built.read_text() + name + "\n")
        return src

    def unbuild(self, name: str):
        shutil.rmtree(self.licences / name)
        names = [n for n in self.deps_built.read_text().split() if n != name]
        self.deps_built.write_text("".join(n + "\n" for n in names))

    def vendored(self, name: str, *files: str) -> Path:
        d = self.repo / "deps_src" / name
        d.mkdir(parents=True)
        write(d / "code.c", "int x;\n")
        for f in files:
            write(d / f, f"{name} {f}\n")
        return d

    def allow(self, line: str):
        p = self.repo / "scripts" / "appimage_licences" / "allowlist.txt"
        p.write_text(p.read_text() + line + "\n")

    def source(self, line: str):
        p = self.repo / "scripts" / "appimage_licences" / "sources.txt"
        p.write_text(p.read_text() + line + "\n")

    def run(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, str(TOOL), *args],
                              capture_output=True, text=True)

    def collect(self) -> subprocess.CompletedProcess:
        return self.run("collect", "--repo", str(self.repo), "--deps-build", str(self.deps),
                        "--build-dir", str(self.build), "--bundled-libs", str(self.bundled),
                        str(self.appdir))

    def check(self) -> subprocess.CompletedProcess:
        return self.run("check", "--repo", str(self.repo), "--deps-build", str(self.deps),
                        "--build-dir", str(self.build), str(self.appdir))


class AppImageLicencesTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.fx = Fixture(Path(self._tmp.name))

    def tearDown(self):
        self._tmp.cleanup()

    def assert_green(self, result):
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_check_passes_when_every_component_has_a_licence(self):
        self.fx.dep("Boost", "LICENSE_1_0.txt")
        self.fx.vendored("miniz", "LICENSE")
        self.assert_green(self.fx.collect())
        result = self.fx.check()
        self.assert_green(result)
        self.assertIn("licences: 4 components, 0 missing", result.stdout)

    def test_check_fails_when_a_dep_has_no_licence(self):
        self.fx.dep("Boost", "LICENSE_1_0.txt")
        self.fx.dep("libnoise", "README.md")
        self.assert_green(self.fx.collect())
        result = self.fx.check()
        self.assertEqual(result.returncode, 1)
        self.assertIn("licences: 4 components, 1 missing", result.stdout)
        self.assertIn("libnoise", result.stdout)

    def test_check_fails_when_a_collected_file_is_removed_afterwards(self):
        self.fx.dep("Boost", "LICENSE_1_0.txt")
        self.assert_green(self.fx.collect())
        (self.fx.appdir / "share" / "licenses" / "Boost" / "LICENSE_1_0.txt").unlink()
        result = self.fx.check()
        self.assertEqual(result.returncode, 1)
        self.assertIn("Boost", result.stdout)

    def test_qfs_licence_is_byte_identical_to_the_repo_licence(self):
        self.assert_green(self.fx.collect())
        shipped = self.fx.appdir / "share" / "licenses" / "QualityFirstSlicer" / "LICENSE.txt"
        self.assertEqual(shipped.read_bytes(), (self.fx.repo / "LICENSE.txt").read_bytes())
        shipped.write_text("something else\n")
        result = self.fx.check()
        self.assertEqual(result.returncode, 1)
        self.assertIn("QualityFirstSlicer", result.stdout)

    def test_licence_files_and_directories_are_copied_from_the_dep_source_root(self):
        self.fx.dep("CGAL", "LICENSE", "LICENSE.LGPL", "README.md", "LICENSES/BSL-1.0.txt")
        self.fx.dep("OCCT", "LICENSE_LGPL_21.txt", "OCCT_LGPL_EXCEPTION.txt")
        self.assert_green(self.fx.collect())
        lic = self.fx.appdir / "share" / "licenses"
        self.assertTrue((lic / "CGAL" / "LICENSE").is_file())
        self.assertTrue((lic / "CGAL" / "LICENSE.LGPL").is_file())
        self.assertTrue((lic / "CGAL" / "LICENSES" / "BSL-1.0.txt").is_file())
        self.assertFalse((lic / "CGAL" / "README.md").exists())
        # Already shipped from the root, so not repeated under nested/.
        self.assertFalse((lic / "CGAL" / "nested").exists())
        self.assertTrue((lic / "OCCT" / "LICENSE_LGPL_21.txt").is_file())
        self.assertTrue((lic / "OCCT" / "OCCT_LGPL_EXCEPTION.txt").is_file())

    def test_licences_of_code_nested_in_a_dep_are_shipped(self):
        """libdatachannel compiles in usrsctp (BSD), whose notice must go with the binary."""
        self.fx.dep("DataChannel", "LICENSE", "deps/usrsctp/LICENSE.md", "deps/libjuice/LICENSE",
                    "3rdparty/libwebp/PATENTS", "contrib/clipper/License.txt")
        self.assert_green(self.fx.collect())
        nested = self.fx.appdir / "share" / "licenses" / "DataChannel" / "nested"
        self.assertEqual(sorted(str(p.relative_to(nested)) for p in nested.rglob("*") if p.is_file()),
                         ["3rdparty/libwebp/PATENTS", "contrib/clipper/License.txt",
                          "deps/libjuice/LICENSE", "deps/usrsctp/LICENSE.md"])

    def test_nested_test_data_and_non_text_files_are_not_shipped(self):
        self.fx.dep("Assimp", "LICENSE", "test/models/Ogre/LICENSE", "samples/data/COPYING",
                    "samples/licenseplate_motion.jpg", "scripts/copyright.pl",
                    "tools/license_check.hpp", "doc/copyright.adoc")
        self.assert_green(self.fx.collect())
        self.assertFalse((self.fx.appdir / "share" / "licenses" / "Assimp" / "nested").exists())

    def test_nested_licence_does_not_stand_in_for_the_deps_own(self):
        self.fx.dep("libnoise", "README.md", "contrib/other/LICENSE")
        self.assert_green(self.fx.collect())
        result = self.fx.check()
        self.assertEqual(result.returncode, 1)
        self.assertIn("libnoise", result.stdout)

    def test_licences_nested_in_a_vendored_component_are_shipped(self):
        self.fx.vendored("mcut", "LICENSE.txt", "include/mcut/internal/cdt/LICENSE.txt",
                         "tests/data/LICENSE")
        self.assert_green(self.fx.collect())
        mcut = self.fx.appdir / "share" / "licenses" / "deps_src" / "mcut"
        self.assertTrue((mcut / "nested/include/mcut/internal/cdt/LICENSE.txt").is_file())
        self.assertFalse((mcut / "nested" / "tests").exists())

    def test_texts_a_root_licence_refers_to_are_shipped(self):
        self.fx.dep("JPEG", "LICENSE.md", "README.ijg")
        self.fx.dep("TBB", "LICENSE.txt", "third-party-programs.txt")
        self.assert_green(self.fx.collect())
        lic = self.fx.appdir / "share" / "licenses"
        self.assertTrue((lic / "JPEG" / "README.ijg").is_file())
        self.assertTrue((lic / "TBB" / "third-party-programs.txt").is_file())

    def test_static_system_library_without_a_licence_fails_the_check(self):
        """libspnav.a is linked into the binary, so no file in the AppDir shows it."""
        lib = write(self.fx.sources / "sys" / "libspnav.a")
        self.fx.link(str(lib))
        self.assert_green(self.fx.collect())
        result = self.fx.check()
        self.assertEqual(result.returncode, 1)
        self.assertIn("libspnav.a", result.stdout)

    def test_static_library_the_collector_did_not_see_fails_the_check(self):
        self.assert_green(self.fx.collect())
        self.fx.link("/usr/lib/libspnav.a")
        result = self.fx.check()
        self.assertEqual(result.returncode, 1)
        self.assertIn("/usr/lib/libspnav.a", result.stdout)

    def test_static_system_library_takes_the_debian_copyright_file(self):
        lib = next((p for p in sorted(Path("/usr/lib").glob("*-linux-gnu/lib*.a"))
                    if p.name == "librt.a"), None)
        if lib is None or not Path("/usr/share/doc/libc6-dev/copyright").is_file():
            self.skipTest("needs a Debian/Ubuntu host with libc6-dev")
        self.fx.link(str(lib))
        self.assert_green(self.fx.collect())
        self.assertTrue((self.fx.appdir / "share/licenses/libc6-dev/copyright").is_file())
        self.assert_green(self.fx.check())

    def test_missing_ninja_file_is_an_error(self):
        self.assert_green(self.fx.collect())
        shutil.rmtree(self.fx.build)
        for result in (self.fx.collect(), self.fx.check()):
            self.assertEqual(result.returncode, 2)
            self.assertIn("ninja", result.stderr)

    def test_vendored_components_go_under_deps_src(self):
        self.fx.dep("Qhull", "COPYING.txt")
        self.fx.vendored("qhull", "COPYING.txt")
        self.assert_green(self.fx.collect())
        lic = self.fx.appdir / "share" / "licenses"
        self.assertTrue((lic / "Qhull" / "COPYING.txt").is_file())
        self.assertTrue((lic / "deps_src" / "qhull" / "COPYING.txt").is_file())

    def test_allowlisted_component_does_not_fail_the_check(self):
        self.fx.vendored("hints")
        self.fx.allow("deps_src/hints  build-time tool, not shipped")
        self.assert_green(self.fx.collect())
        result = self.fx.check()
        self.assert_green(result)
        self.assertIn("0 missing", result.stdout)
        self.assertIn("1 allowlisted", result.stdout)

    def test_allowlist_entry_without_a_reason_is_an_error(self):
        self.fx.vendored("hints")
        self.fx.allow("deps_src/hints")
        self.assert_green(self.fx.collect())
        result = self.fx.check()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("reason", result.stderr)

    def test_installed_notice_becomes_the_leading_comment_of_the_file(self):
        self.fx.dep("OCCT", "LICENSE_LGPL_21.txt", notices=[(
            "src/BRepMesh/delabella.cpp",
            "/*\nMIT License\nCopyright (C) 2018 GUMIX\n*/\n\n#include <x>\nint code;\n")])
        self.assert_green(self.fx.collect())
        self.assertFalse((self.fx.appdir / "share" / "licenses" / "OCCT" / "sources").exists())
        notice = self.fx.appdir / "share" / "licenses" / "OCCT" / "delabella.cpp.notice.txt"
        text = notice.read_text()
        self.assertIn("Copyright (C) 2018 GUMIX", text)
        self.assertNotIn("int code", text)

    def test_deps_build_ships_every_notice_occt_compiles_in(self):
        """OCCT 7.6.1 sources under their own notice that end up in the app binary."""
        cmake = (REPO / "deps" / "CMakeLists.txt").read_text()
        listed = re.search(r"set\(DEP_LICENCE_NOTICES_OCCT\s+([^)]*)\)", cmake).group(1).split()
        self.assertEqual(sorted(listed), [
            "src/BRepMesh/delabella.cpp",      # MIT
            "src/Standard/Standard_Strtod.cxx",  # Gay/Lucent
            "src/StepFile/FlexLexer.h",        # BSD-style, UC Regents
        ])

    def test_notice_handles_line_comments_followed_by_a_block(self):
        d = self.fx.vendored("stb_dxt")
        write(d / "stb_dxt.h", "// stb_dxt.h\n//\n/*\n   BSD 2-Clause\n*/\n#ifndef X\n")
        self.fx.source("deps_src/stb_dxt notice @repo/deps_src/stb_dxt/stb_dxt.h")
        self.assert_green(self.fx.collect())
        text = (self.fx.appdir / "share" / "licenses" / "deps_src" / "stb_dxt"
                / "stb_dxt.h.notice.txt").read_text()
        self.assertIn("BSD 2-Clause", text)
        self.assertNotIn("#ifndef", text)

    def test_file_source_copies_a_named_file(self):
        self.fx.dep("FFMPEG", "COPYING.LGPLv2.1")
        self.fx.dep("libnoise", "README.md")
        self.fx.source("libnoise file @licences/FFMPEG/COPYING.LGPLv2.1")
        self.assert_green(self.fx.collect())
        self.assertTrue((self.fx.appdir / "share" / "licenses" / "libnoise"
                         / "COPYING.LGPLv2.1").is_file())
        self.assert_green(self.fx.check())

    def test_missing_source_file_fails_collect(self):
        self.fx.source("libnoise file @licences/nowhere/COPYING")
        result = self.fx.collect()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("nowhere", result.stderr)

    def _bundle(self, rel: str, source: Path):
        dst = self.fx.appdir / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(b"\x7fELF" + b"\0" * 12)
        with self.fx.bundled.open("a") as f:
            f.write(f"{rel}\t{source}\n")

    def test_deps_built_shared_library_maps_to_its_dep(self):
        self.fx.dep("FFMPEG", "LICENSE.md")
        lib = write(self.fx.deps / "destdir" / "usr" / "local" / "lib" / "libavutil.so.59.8.100")
        self.fx.source("FFMPEG so libav*")
        self._bundle("lib/orca-runtime/libavutil.so.59.8.100", lib)
        self.assert_green(self.fx.collect())
        manifest = (self.fx.appdir / "share" / "licenses" / "BUNDLED-LIBRARIES.txt").read_text()
        self.assertIn("lib/orca-runtime/libavutil.so.59.8.100\tFFMPEG", manifest)
        self.assert_green(self.fx.check())

    def test_unmapped_deps_built_shared_library_fails_the_check(self):
        lib = write(self.fx.deps / "destdir" / "usr" / "local" / "lib" / "libmystery.so.1")
        self._bundle("lib/orca-runtime/libmystery.so.1", lib)
        self.assert_green(self.fx.collect())
        result = self.fx.check()
        self.assertEqual(result.returncode, 1)
        self.assertIn("libmystery.so.1", result.stdout)

    def test_elf_file_missing_from_the_manifest_fails_the_check(self):
        self.assert_green(self.fx.collect())
        stray = self.fx.appdir / "lib" / "orca-runtime" / "libstray.so.2"
        stray.parent.mkdir(parents=True, exist_ok=True)
        stray.write_bytes(b"\x7fELF" + b"\0" * 12)
        result = self.fx.check()
        self.assertEqual(result.returncode, 1)
        self.assertIn("libstray.so.2", result.stdout)

    def test_system_shared_library_takes_the_debian_copyright_file(self):
        if not Path("/usr/share/doc/zlib1g/copyright").is_file():
            self.skipTest("needs a Debian/Ubuntu host with zlib1g")
        libz = next((p for p in (Path("/usr/lib/x86_64-linux-gnu/libz.so.1"),
                                 Path("/usr/lib/aarch64-linux-gnu/libz.so.1")) if p.exists()), None)
        if libz is None:
            self.skipTest("libz.so.1 not found")
        real = libz.resolve()
        self._bundle(f"lib/orca-runtime/{real.name}", real)
        self.assert_green(self.fx.collect())
        lic = self.fx.appdir / "share" / "licenses"
        self.assertEqual((lic / "zlib1g" / "copyright").read_bytes(),
                         Path("/usr/share/doc/zlib1g/copyright").read_bytes())
        self.assertIn(f"lib/orca-runtime/{real.name}\tzlib1g",
                      (lic / "BUNDLED-LIBRARIES.txt").read_text())
        # Its source is not in the QFS tag, so the exact package version is recorded.
        packages = (lic / "SYSTEM-PACKAGES.txt").read_text()
        self.assertRegex(packages, r"(?m)^zlib1g\tzlib\t1:\S+")
        self.assert_green(self.fx.check())

    def test_python_runtime_and_bin_are_not_counted_as_bundled_libraries(self):
        self.fx.dep("python3", "LICENSE")
        for rel in ("bin/orca-slicer", "lib/python/lib/python3.12/lib-dynload/_bz2.so"):
            p = self.fx.appdir / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(b"\x7fELF" + b"\0" * 12)
        self.assert_green(self.fx.collect())
        self.assert_green(self.fx.check())

    def test_path_rule_maps_a_bundled_executable_to_its_component(self):
        uv = self.fx.appdir / "resources" / "tools" / "uv" / "uv"
        uv.parent.mkdir(parents=True)
        uv.write_bytes(b"\x7fELF" + b"\0" * 12)
        write(self.fx.repo / "scripts" / "appimage_licences" / "texts" / "uv" / "LICENSE-MIT")
        self.fx.source("uv file @repo/scripts/appimage_licences/texts/uv/LICENSE-MIT")
        self.fx.source("uv path resources/tools/uv/*")
        self.assert_green(self.fx.collect())
        manifest = (self.fx.appdir / "share" / "licenses" / "BUNDLED-LIBRARIES.txt").read_text()
        self.assertIn("resources/tools/uv/uv\tuv", manifest)
        self.assert_green(self.fx.check())

    def require_deps(self, *names: str):
        text = "".join(f"include({n}/{n}.cmake)\n" for n in names)
        text += "if (NOT JPEG_FOUND)\n    include(JPEG/JPEG.cmake)\nendif()\n"
        write(self.fx.repo / "deps" / "CMakeLists.txt", text)
        self.fx.unbuild("Stub")

    def test_empty_deps_tree_fails_check(self):
        self.require_deps("Boost", "OCCT")
        self.fx.dep("Boost", "LICENSE_1_0.txt")
        self.fx.dep("OCCT", "LICENSE_LGPL_21.txt")
        self.assert_green(self.fx.collect())
        for d in self.fx.deps.iterdir():
            shutil.rmtree(d)
        result = self.fx.check()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("DEPS-BUILT.txt", result.stderr)

    def test_empty_deps_tree_fails_collect(self):
        self.require_deps("Boost", "OCCT")
        shutil.rmtree(self.fx.deps)
        self.fx.deps.mkdir()
        result = self.fx.collect()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("DEPS-BUILT.txt", result.stderr)

    def test_deps_built_without_occt_fails_collect(self):
        self.require_deps("Boost", "OCCT")
        self.fx.dep("Boost", "LICENSE_1_0.txt")
        result = self.fx.collect()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("OCCT", result.stderr)

    def test_dep_source_trees_are_not_read(self):
        # On a deps cache hit only the install tree exists; a licence left in a
        # dep_<name>-prefix source tree must not count.
        self.fx.dep("libnoise", "README.md")
        write(self.fx.deps / "dep_libnoise-prefix" / "src" / "dep_libnoise" / "COPYING.txt")
        self.assert_green(self.fx.collect())
        result = self.fx.check()
        self.assertEqual(result.returncode, 1)
        self.assertIn("libnoise", result.stdout)

    def test_deps_tree_missing_one_required_dep_fails_check(self):
        self.require_deps("Boost", "OCCT")
        self.fx.dep("Boost", "LICENSE_1_0.txt")
        self.fx.dep("OCCT", "LICENSE_LGPL_21.txt")
        self.assert_green(self.fx.collect())
        self.assert_green(self.fx.check())
        self.fx.unbuild("OCCT")
        result = self.fx.check()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("OCCT", result.stderr)

    def test_conditional_deps_are_not_required(self):
        self.require_deps("Boost")
        self.fx.dep("Boost", "LICENSE_1_0.txt")
        self.assert_green(self.fx.collect())
        self.assert_green(self.fx.check())

    def test_repo_naming_no_deps_is_an_error(self):
        write(self.fx.repo / "deps" / "CMakeLists.txt", "include(ExternalProject)\n")
        result = self.fx.collect()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("deps/CMakeLists.txt", result.stderr)

    def test_library_copied_from_the_appdir_python_runtime_maps_to_python3(self):
        # bundle_dependency_closure finds libpython in the staged CPython runtime,
        # lib/python/lib/, inside the AppDir itself.
        self.fx.dep("python3", "LICENSE")
        staged = write(self.fx.appdir / "lib" / "python" / "lib" / "libpython3.12.so.1.0")
        self.fx.source("python3 path lib/python/*")
        self._bundle("lib/orca-runtime/libpython3.12.so.1.0", staged)
        self.assert_green(self.fx.collect())
        manifest = (self.fx.appdir / "share" / "licenses" / "BUNDLED-LIBRARIES.txt").read_text()
        self.assertIn("lib/orca-runtime/libpython3.12.so.1.0\tpython3", manifest)
        self.assert_green(self.fx.check())

    def test_check_without_deps_build_tree_is_an_error(self):
        self.assert_green(self.fx.collect())
        result = self.fx.run("check", "--repo", str(self.fx.repo), "--deps-build",
                             str(self.fx.deps / "absent"), "--build-dir", str(self.fx.build),
                             str(self.fx.appdir))
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("absent", result.stderr)

    def test_readme_names_open_cascade(self):
        self.assert_green(self.fx.collect())
        readme = (self.fx.appdir / "share" / "licenses" / "README.txt").read_text()
        self.assertIn("Open CASCADE Technology", readme)

    def asset(self, rel: str) -> Path:
        return write(self.fx.appdir / rel, "data\n")

    def test_font_without_a_licence_source_fails_the_check(self):
        self.asset("resources/fonts/Mystery-Regular.ttf")
        self.assert_green(self.fx.collect())
        result = self.fx.check()
        self.assertEqual(result.returncode, 1)
        self.assertIn("resources/fonts/Mystery-Regular.ttf", result.stdout)

    def test_web_library_without_a_licence_source_fails_the_check(self):
        self.asset("resources/web/include/mystery/mystery.min.js")
        self.assert_green(self.fx.collect())
        result = self.fx.check()
        self.assertEqual(result.returncode, 1)
        self.assertIn("resources/web/include/mystery/mystery.min.js", result.stdout)

    def test_asset_added_after_collect_fails_the_check(self):
        self.assert_green(self.fx.collect())
        self.asset("resources/fonts/Late.otf")
        self.assertEqual(self.fx.check().returncode, 1)

    def test_path_rule_maps_a_font_to_a_component_that_needs_a_licence(self):
        self.asset("resources/fonts/Some-Bold.ttf")
        self.asset("resources/fonts/Some_OFL.txt")  # a licence text is not an asset
        self.fx.source("fonts/Some path resources/fonts/Some-*")
        self.assert_green(self.fx.collect())
        result = self.fx.check()
        self.assertEqual(result.returncode, 1)
        self.assertIn("fonts/Some (", result.stdout)
        write(self.fx.repo / "resources/fonts/Some_OFL.txt")
        self.fx.source("fonts/Some file @repo/resources/fonts/Some_OFL.txt")
        self.assert_green(self.fx.collect())
        self.assert_green(self.fx.check())

    def test_every_font_and_web_library_in_the_repo_has_a_licence_source(self):
        """The real sources.txt and allowlist cover the real resources/."""
        for d in ("resources/fonts", "resources/web/include"):
            shutil.copytree(REPO / d, self.fx.appdir / d)
        config = Path("scripts") / "appimage_licences"
        rules = [line for line in (REPO / config / "sources.txt").read_text().splitlines()
                 if re.match(r"(fonts|web)/|QualityFirstSlicer ", line)]
        self.assertTrue(rules)
        for line in rules:
            self.fx.source(line)
            _, kind, arg = line.split(None, 2)
            if kind in ("file", "notice"):
                rel = arg.removeprefix("@repo/")
                (self.fx.repo / rel).parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(REPO / rel, self.fx.repo / rel)
        for line in (REPO / config / "allowlist.txt").read_text().splitlines():
            if line.startswith(("fonts/", "web/")):
                self.fx.allow(line)
        self.assert_green(self.fx.collect())
        self.assert_green(self.fx.check())

    def test_file_that_differs_from_its_pinned_sum_fails_the_check(self):
        font = self.asset("resources/fonts/Some-Bold.ttf")
        write(self.fx.repo / "OFL.txt")
        self.fx.source("fonts/Some path resources/fonts/Some-*")
        self.fx.source("fonts/Some file @repo/OFL.txt")
        digest = hashlib.sha256(font.read_bytes()).hexdigest()
        self.fx.source(f"fonts/Some sha256 {digest} resources/fonts/Some-Bold.ttf")
        self.assert_green(self.fx.collect())
        self.assert_green(self.fx.check())
        font.write_text("modified\n")
        result = self.fx.check()
        self.assertEqual(result.returncode, 1)
        self.assertIn("resources/fonts/Some-Bold.ttf", result.stdout)
        font.unlink()
        self.assertEqual(self.fx.check().returncode, 1)

    def test_harmonyos_sans_files_are_the_unmodified_originals(self):
        """The font licence allows only unmodified copies; upstream OrcaSlicer edits them."""
        originals = {  # openharmony/resources, commit a52632e5d3901cc860b87fe923142077de194b42
            "Regular": "2deabf97eaf17958dc24746b922779d9913008526daf1c853903547505a8f9ca",
            "Bold": "9aa37f5edd6bf15af8b8b1655b8455753cd61abaf5d53454d4966261923b6c61",
        }
        sources = (REPO / "scripts" / "appimage_licences" / "sources.txt").read_text()
        for style, digest in originals.items():
            # CI does not run these tests, so the check of the AppImage pins the files too.
            self.assertIn(f"sha256 {digest} resources/fonts/HarmonyOS_Sans_SC_{style}.ttf", sources)
            font = REPO / "resources" / "fonts" / f"HarmonyOS_Sans_SC_{style}.ttf"
            self.assertEqual(hashlib.sha256(font.read_bytes()).hexdigest(), digest, font.name)

    def test_use_of_harmonyos_sans_is_stated(self):
        self.assert_green(self.fx.collect())
        for path in (self.fx.appdir / "share" / "licenses" / "README.txt",
                     REPO / ".github" / "qfs-release-notes.md",
                     REPO / "src" / "slic3r" / "GUI" / "AboutDialog.cpp"):
            self.assertIn("HarmonyOS Sans Fonts", path.read_text(), path.name)

    def test_uv_crate_licences_are_for_the_bundled_uv(self):
        version = re.search(r'set\(ORCA_UV_VERSION "([^"]+)"\)',
                            (REPO / "CMakeLists.txt").read_text()).group(1)
        with (REPO / "scripts/appimage_licences/texts/uv/RUST-CRATES.txt").open() as f:
            self.assertIn(f"Rust crates in uv {version},", f.readline())


class SourcePackageTest(unittest.TestCase):
    """fetch-source: download the source package that a system library was built from."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.out = self.root / "out"
        write(self.root / "SYSTEM-PACKAGES.txt",
              "libmspack0t64\tlibmspack\t0.11-1.1\thttps://launchpad.net/x\n"
              "zlib1g\tzlib\t1:1.3\thttps://launchpad.net/y\n")
        tar = b"tarball"
        self.files = {
            "libmspack_0.11.orig.tar.xz": tar,
            "libmspack_0.11-1.1.dsc": (
                "Source: libmspack\nChecksums-Sha1:\n aaaa 7 libmspack_0.11.orig.tar.xz\n"
                f"Checksums-Sha256:\n {hashlib.sha256(tar).hexdigest()} 7 "
                "libmspack_0.11.orig.tar.xz\nFiles:\n bbbb 7 libmspack_0.11.orig.tar.xz\n"
            ).encode()}

    def tearDown(self):
        self._tmp.cleanup()

    def fetch(self, name="libmspack"):
        def download(url):
            self.assertIn("/libmspack/0.11-1.1/", url)
            return self.files[url.rsplit("/", 1)[1]]
        with mock.patch.object(appimage_licences, "download", download):
            appimage_licences.fetch_source(self.root / "SYSTEM-PACKAGES.txt", name, self.out)

    def test_all_files_of_the_exact_version_are_downloaded(self):
        self.fetch()
        self.assertEqual({p.name: p.read_bytes() for p in self.out.iterdir()}, self.files)

    def test_wrong_checksum_is_an_error(self):
        self.files["libmspack_0.11.orig.tar.xz"] = b"altered"
        with self.assertRaises(SystemExit):
            self.fetch()

    def test_package_that_is_not_bundled_is_an_error(self):
        with self.assertRaises(SystemExit):
            self.fetch("libother")


class ReleaseNotesTest(unittest.TestCase):
    def test_source_statement_covers_system_libraries_and_uv(self):
        """Not every bundled library is built from the release tag."""
        notes = (REPO / ".github" / "qfs-release-notes.md").read_text()
        self.assertNotIn("source of every bundled library is in the same tag", notes)
        self.assertIn("SYSTEM-PACKAGES.txt", notes)
        self.assertIn("astral-sh/uv", notes)

    def test_release_attaches_the_libmspack_source(self):
        """libmspack is LGPL: its source goes with the release, not only as a link."""
        workflow = (REPO / ".github" / "workflows" / "qfs-release.yml").read_text()
        self.assertRegex(workflow, r"(?s)fetch-source .{0,200}libmspack")
        self.assertIn("libmspack", (REPO / ".github" / "qfs-release-notes.md").read_text())


class WindowsLicencesTest(unittest.TestCase):
    """The same tool on the folder that the Windows portable zip holds."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.fx = Fixture(self.root)
        self.tree = self.root / "OrcaSlicer"
        self.windows_sources = self.fx.repo / "scripts" / "appimage_licences" / "sources-windows.txt"
        write(self.windows_sources, "QualityFirstSlicer path orca-slicer.exe\n"
                                    "Stub path stub-1.dll\n")
        self.binary("orca-slicer.exe")
        self.binary("stub-1.dll")

    def binary(self, rel: str):
        path = self.tree / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"MZ\x90\x00" + rel.encode())

    def run_tool(self, command: str, target=None):
        return self.fx.run(command, "--repo", str(self.fx.repo), "--deps-build", str(self.fx.deps),
                           "--build-dir", str(self.fx.build), str(target or self.tree))

    def assert_exit(self, code, result):
        self.assertEqual(result.returncode, code, result.stdout + result.stderr)

    def test_licences_go_next_to_the_program_and_pass(self):
        self.assert_exit(0, self.run_tool("collect"))
        self.assertTrue((self.tree / "licenses" / "Stub" / "LICENSE").is_file())
        self.assertFalse((self.tree / "share").exists())
        self.assertNotIn("AppImage", (self.tree / "licenses" / "README.txt").read_text())
        result = self.run_tool("check")
        self.assert_exit(0, result)
        self.assertIn("licences: 2 components, 0 missing", result.stdout)

    def test_removed_licence_fails(self):
        self.assert_exit(0, self.run_tool("collect"))
        (self.tree / "licenses" / "Stub" / "LICENSE").unlink()
        result = self.run_tool("check")
        self.assert_exit(1, result)
        self.assertIn("Stub", result.stdout)

    def test_unknown_dll_fails(self):
        self.binary("sub/mystery.dll")
        self.assert_exit(0, self.run_tool("collect"))
        result = self.run_tool("check")
        self.assert_exit(1, result)
        self.assertIn("sub/mystery.dll (bundled file with no licence source)", result.stdout)

    def test_program_file_with_another_extension_is_seen(self):
        self.binary("python/DLLs/_ssl.pyd")
        self.assert_exit(0, self.run_tool("collect"))
        self.assertIn("python/DLLs/_ssl.pyd", self.run_tool("check").stdout)

    def test_required_text_missing_from_a_file_fails(self):
        write(self.tree / "python" / "LICENSE.txt", "PSF licence and bzip2\n")
        self.windows_sources.write_text(self.windows_sources.read_text()
                                        + "Stub contains python/LICENSE.txt bzip2\n")
        self.assert_exit(0, self.run_tool("collect"))
        self.assert_exit(0, self.run_tool("check"))
        self.windows_sources.write_text(self.windows_sources.read_text()
                                        + "Stub contains python/LICENSE.txt Apache License\n")
        result = self.run_tool("check")
        self.assert_exit(1, result)
        self.assertIn("Apache License", result.stdout)

    def test_zip_is_checked(self):
        self.assert_exit(0, self.run_tool("collect"))
        archive = shutil.make_archive(str(self.root / "good"), "zip", self.root, "OrcaSlicer")
        self.assert_exit(0, self.run_tool("check", archive))
        (self.tree / "licenses" / "Stub" / "LICENSE").unlink()
        archive = shutil.make_archive(str(self.root / "bad"), "zip", self.root, "OrcaSlicer")
        self.assert_exit(1, self.run_tool("check", archive))

    def test_qhull_is_required_on_linux_only(self):
        """deps/CMakeLists.txt includes Qhull on Windows too, but builds it elsewhere only."""
        cmake = self.fx.repo / "deps" / "CMakeLists.txt"
        cmake.write_text(cmake.read_text() + "include(Qhull/Qhull.cmake)\n")
        self.assert_exit(0, self.run_tool("collect"))
        result = self.fx.collect()
        self.assertEqual(result.returncode, 2)
        self.assertIn("Qhull", result.stderr)

    def test_linux_tree_ignores_the_windows_sources(self):
        self.windows_sources.write_text("Stub file @repo/not-there.txt\n")
        self.assertEqual(self.fx.collect().returncode, 0)

    def test_every_binary_of_the_real_windows_build_has_a_component(self):
        """Names from the Windows build of 2.5.4; a stale rule shows up here before CI."""
        rules = [(f[2], f[0]) for name in ("sources-windows.txt", "sources.txt")
                 for _, f in appimage_licences.read_table(REPO / "scripts/appimage_licences" / name)
                 if f[1] == "path"]
        for rel, component in {
                "orca-slicer.exe": "QualityFirstSlicer", "OrcaSlicer.dll": "QualityFirstSlicer",
                "TKernel.dll": "OCCT", "TKXDESTEP.dll": "OCCT", "avcodec-61.dll": "FFMPEG",
                "swresample-5.dll": "FFMPEG", "libgmp-10.dll": "GMP", "libmpfr-4.dll": "MPFR",
                "WebView2Loader.dll": "WebView2", "msvcp140_atomic_wait.dll": "MSVC-Runtime",
                "concrt140.dll": "MSVC-Runtime", "python/vcruntime140.dll": "MSVC-Runtime",
                "python/python312.dll": "python3", "python/DLLs/libffi-8.dll": "python3",
                "resources/tools/uv/uv.exe": "uv"}.items():
            found = next((c for g, c in rules if fnmatch.fnmatchcase(rel, g)), None)
            self.assertEqual(found, component, rel)


if __name__ == "__main__":
    unittest.main()
