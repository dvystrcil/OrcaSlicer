"""Tests for scripts/library_watch.py.

Run from the repo root:  python3 -m unittest discover -s scripts/tests -t scripts
"""
import re
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import library_watch as watch  # noqa: E402


def vuln(name, aliases=(), summary="a bug"):
    return {"id": name, "aliases": list(aliases), "summary": summary}


def issue(number, ids, state="open", reason=None):
    return {"number": number, "title": watch.title("curl"), "state": state, "state_reason": reason,
            "body": "text\n" + watch.marker(ids)}


class Coverage(unittest.TestCase):
    def test_every_library_is_watched_or_has_a_reason(self):
        # A library that OrcaSlicer adds has to be put in one of the two lists.
        built = {p.name for p in (ROOT / "deps").iterdir() if p.is_dir() and p.name != "build"} | {"uv"}
        self.assertGreater(len(built), 25)
        self.assertEqual(built, set(watch.WATCHED) | set(watch.NOT_WATCHED))
        self.assertFalse(set(watch.WATCHED) & set(watch.NOT_WATCHED))
        self.assertTrue(all(watch.NOT_WATCHED.values()))

    def test_finds_the_version_of_every_watched_library(self):
        for name in watch.WATCHED:
            with self.subTest(name):
                found = watch.versions(ROOT, name)
                self.assertTrue(found)
                for version in found:
                    self.assertRegex(version, r"\d")

    def test_a_version_in_a_comment_does_not_count(self):
        with tempfile.TemporaryDirectory() as tmp:
            recipe = Path(tmp, watch.WATCHED["OpenSSL"][0])
            recipe.parent.mkdir(parents=True)
            url = "https://github.com/openssl/openssl/releases/download/openssl-{0}/openssl-{0}.tar.gz"
            recipe.write_text(f'  URL "{url.format("3.5.10")}"\n  # URL "{url.format("3.1.2")}"\n')
            self.assertEqual(watch.versions(Path(tmp), "OpenSSL"), ["openssl-3.5.10"])


class Ask(unittest.TestCase):
    def test_reads_every_page(self):
        pages = {None: {"vulns": [vuln("CVE-1")], "next_page_token": "x"}, "x": {"vulns": [vuln("CVE-2")]}}
        found = watch.ask("r", "1", lambda query: pages[query.get("page_token")])
        self.assertEqual([v["id"] for v in found], ["CVE-1", "CVE-2"])

    def test_the_same_vulnerability_under_two_names_is_one(self):
        found = watch.ask("r", "1", lambda query: {"vulns": [vuln("CURL-CVE-1", ["CVE-1"]), vuln("CVE-1")]})
        self.assertEqual(len(found), 1)

    def test_an_empty_answer_for_a_known_bad_version_is_an_error(self):
        # OSV answers "nothing found" for a name it does not know, too.
        with self.assertRaisesRegex(SystemExit, "CURL"):
            watch.check_control("CURL", lambda query: {})


class Decide(unittest.TestCase):
    def decide(self, found, issues):
        return watch.decide("curl", ["7.75"], [vuln(i) for i in found], issues)

    def test_the_first_finding_opens_an_issue(self):
        action, number, body, _ = self.decide(["CVE-1", "CVE-2"], [])
        self.assertEqual((action, number), ("create", None))
        self.assertEqual(watch.marked(body), {"CVE-1", "CVE-2"})

    def test_nothing_new_does_nothing(self):
        self.assertIsNone(self.decide(["CVE-1"], [issue(3, ["CVE-1"])]))

    def test_a_second_name_for_a_listed_vulnerability_is_not_new(self):
        renamed = [vuln("CVE-1", ["PSF-1"])]
        self.assertIsNone(watch.decide("curl", ["7.75"], renamed, [issue(3, ["PSF-1"])]))
        self.assertIsNone(watch.decide("curl", ["7.75"], renamed, [issue(3, ["PSF-1"], "closed", "not_planned")]))

    def test_no_finding_and_no_issue_does_nothing(self):
        self.assertIsNone(self.decide([], []))

    def test_a_new_finding_updates_the_open_issue(self):
        action, number, body, comment = self.decide(["CVE-1", "CVE-2"], [issue(3, ["CVE-1"])])
        self.assertEqual((action, number), ("update", 3))
        self.assertEqual(watch.marked(body), {"CVE-1", "CVE-2"})
        self.assertIn("CVE-2", comment)
        self.assertNotIn("CVE-1", comment)

    def test_an_update_that_fixes_all_closes_it(self):
        action, number, _, _ = self.decide([], [issue(3, ["CVE-1"])])
        self.assertEqual((action, number), ("close", 3))

    def test_what_the_owner_dismissed_stays_dismissed(self):
        dismissed = issue(3, ["CVE-1"], "closed", "not_planned")
        self.assertIsNone(self.decide(["CVE-1"], [dismissed]))
        action, number, body, _ = self.decide(["CVE-1", "CVE-2"], [dismissed])
        self.assertEqual((action, number, watch.marked(body)), ("create", None, {"CVE-2"}))

    def test_a_fixed_vulnerability_that_returns_is_new(self):
        self.assertEqual(self.decide(["CVE-1"], [issue(3, ["CVE-1"], "closed", "completed")])[0], "create")

    def test_an_issue_of_another_library_does_not_count(self):
        other = dict(issue(3, ["CVE-1"]), title=watch.title("Assimp"))
        self.assertEqual(self.decide(["CVE-1"], [other])[0], "create")

    def test_text_from_the_database_cannot_notify_people_or_break_the_table(self):
        body = watch.decide("curl", ["7.75"], [vuln("CVE-1", summary="by @dan\n| <b>x")], [])[2]
        row = next(l for l in body.splitlines() if "CVE-1" in l and l.startswith("|"))
        self.assertNotRegex(row, r"@\w|<b>")
        self.assertEqual(len(re.findall(r"(?<!\\)\|", row)), 4)


if __name__ == "__main__":
    unittest.main()
