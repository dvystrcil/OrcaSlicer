"""Tests for scripts/check_openssl.py.

Run from the repo root:  python3 -m unittest discover -s scripts/tests -t scripts
"""
import contextlib
import io
import re
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import check_openssl as check  # noqa: E402

ELF, PE = b"\x7fELF\0", b"MZ\0"
OLD = b"\0OpenSSL 1.1.1w  11 Sep 2023\0"
NEW = b"\0OpenSSL 3.5.10 1 Dec 2026\0"
LGPL3 = b"\0libavformat license: LGPL version 3 or later\0"
LGPL2 = b"\0libavformat license: LGPL version 2.1 or later\0"
LINUX = {
    "bin/orca-slicer": ELF + NEW,
    "lib/orca-runtime/libavformat.so.61.1.100": ELF + NEW + LGPL3,
    "lib/orca-runtime/libavutil.so.59.8.100": ELF + LGPL3,
    "lib/orca-runtime/libswscale.so.8.1.100": ELF + LGPL3,
    "lib/python/lib/python3.12/lib-dynload/_ssl.cpython-312-x86_64-linux-gnu.so": ELF + NEW,
    # Its help text names a version without being one.
    "lib/python/lib/python3.12/lib-dynload/_hashlib.cpython-312-x86_64-linux-gnu.so":
        ELF + b"For OpenSSL 3.0.0 and newer it returns the state\0",
    "lib/python/lib/python3.12/ssl.py": b"# OpenSSL 1.1.1 has no such option\n",
}
WINDOWS = {
    "orca-slicer.exe": PE,
    "OrcaSlicer.dll": PE + NEW,
    "avformat-61.dll": PE + LGPL2,
    "avutil-59.dll": PE + LGPL2,
    "swscale-8.dll": PE + LGPL2,
    "python/DLLs/libcrypto-3.dll": PE + b"\0OpenSSL 3.0.16 11 Feb 2025\0",
    "python/Lib/hashlib.py": b"# needs OpenSSL 1.1.1\n",
}


class CheckTree(unittest.TestCase):
    def errors(self, tree, files={}):
        with tempfile.TemporaryDirectory() as tmp:
            for name, data in {**tree, **files}.items():
                if data is not None:
                    path = Path(tmp, name)
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_bytes(data)
            with contextlib.redirect_stdout(io.StringIO()):
                return "\n".join(check.check_tree(Path(tmp), "3.5.10"))

    def test_the_new_version_everywhere_passes(self):
        self.assertEqual(self.errors(LINUX), "")
        self.assertEqual(self.errors(WINDOWS), "")

    def test_the_old_version_in_any_binary_fails(self):
        for tree, name in ((LINUX, "bin/orca-slicer"), (LINUX, "lib/other.so"), (WINDOWS, "OrcaSlicer.dll"),
                            (WINDOWS, "python/DLLs/other.pyd"), (LINUX, "resources/data.bin")):
            with self.subTest(name):
                self.assertIn(f"{name}: OpenSSL 1.1.1", self.errors(tree, files={name: ELF + OLD}))

    def test_a_build_without_the_expected_openssl_fails(self):
        # An empty search must not pass.
        for tree, name in ((LINUX, "bin/orca-slicer"), (LINUX, "lib/orca-runtime/libavformat.so.61.1.100"),
                            (WINDOWS, "OrcaSlicer.dll")):
            with self.subTest(name):
                self.assertIn(f"{name}: no OpenSSL", self.errors(tree, files={name: ELF + LGPL3 + LGPL2}))
        self.assertIn("no file matches", self.errors(LINUX, files={"bin/orca-slicer": None}))

    def test_another_patch_release_fails(self):
        # A dependency cache that was not rebuilt.
        stale = {"bin/orca-slicer": ELF + b"\0OpenSSL 3.5.9 29 Sep 2026\0"}
        self.assertIn("bin/orca-slicer: OpenSSL 3.5.9, expected 3.5.10", self.errors(LINUX, files=stale))

    def test_only_the_python_of_windows_may_have_its_own_openssl(self):
        other = {"other.dll": PE + b"\0OpenSSL 3.0.16 11 Feb 2025\0"}
        self.assertIn("other.dll: OpenSSL 3.0.16", self.errors(WINDOWS, files=other))

    def test_ffmpeg_has_the_licence_of_its_platform(self):
        name = "lib/orca-runtime/libavutil.so.59.8.100"
        self.assertIn(f"{name}: licence", self.errors(LINUX, files={name: ELF + LGPL2}))
        self.assertIn("avutil-59.dll: licence", self.errors(WINDOWS, files={"avutil-59.dll": PE + LGPL3}))
        self.assertIn(f"{name}: licence", self.errors(LINUX, files={name: ELF + LGPL3.replace(b"LGPL", b"GPL")}))
        self.assertIn(f"{name}: licence", self.errors(LINUX, files={name: ELF}))


class Recipes(unittest.TestCase):
    def text(self, name):
        return re.sub(r"(?m)(^|\s)#.*$", "", (ROOT / name).read_text(encoding="utf-8"))

    def test_the_pin_is_the_supported_series(self):
        self.assertRegex(check.pinned_version(ROOT), r"^3\.5\.\d+$")

    def test_flatpak_builds_the_same_openssl_and_curl(self):
        manifest = (ROOT / "scripts/flatpak/com.orcaslicer.OrcaSlicer.yml").read_text(encoding="utf-8")
        for recipe in ("deps/OpenSSL/OpenSSL.cmake", "deps/CURL/CURL.cmake"):
            text = self.text(recipe)
            url = re.search(r'\bURL\s+"?(https://[^\s"]+)', text)[1]
            digest = re.search(r"\bURL_HASH\s+SHA256=(\w+)", text)[1].lower()
            self.assertTrue(f"url: {url}\n        sha256: {digest}\n" in manifest, f"the manifest does not pin {url}")
        # A system copy would replace the pinned one.
        self.assertEqual(re.findall(r"find_package\((?:OpenSSL|CURL).*", self.text("deps/CMakeLists.txt")), [])

    def test_openssl_keeps_what_the_other_libraries_rely_on(self):
        text = self.text("deps/OpenSSL/OpenSSL.cmake")
        for option in ("--libdir=lib", "-fvisibility=hidden", "-DOPENSSL_TLS_SECURITY_LEVEL=1", "no-shared"):
            self.assertTrue(option in text, option)


class Workflows(unittest.TestCase):
    def test_both_builds_check_the_file_that_ships(self):
        for name, target in (("build_orca.yml", '"$appimage"'),
                             ("windows-x64.yml", "zip/QualityFirstSlicer_Windows_x64_portable.zip")):
            text = (ROOT / ".github/workflows" / name).read_text(encoding="utf-8")
            with self.subTest(name):
                self.assertTrue(re.search(r"(?m)^ +python3? scripts/check_openssl\.py --https " + re.escape(target) + "$", text),
                                f"{name} does not run check_openssl.py")


if __name__ == "__main__":
    unittest.main()
