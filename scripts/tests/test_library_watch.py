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


def old_issue(number, name, ids, state="open", reason=None):
    """One issue per library, as the script wrote them until 2026-12-29."""
    return {"number": number, "title": f"Known vulnerabilities in the bundled {name}", "state": state,
            "state_reason": reason, "body": f"text\n<!-- library-watch: {' '.join(ids)} -->"}


def issue(number, body, state="open", reason=None):
    return {"number": number, "title": watch.TITLE, "state": state, "state_reason": reason, "body": body}


def found(**libraries):
    """found(curl=["CVE-1"]) -> what main() collects."""
    return [(name, ["7.75"], [v if isinstance(v, dict) else vuln(v) for v in ids]) for name, ids in libraries.items()]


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
    def body(self, issues=(), **libraries):
        return watch.decide(found(**libraries), list(issues)).body

    def test_findings_in_several_libraries_open_one_issue(self):
        plan = watch.decide(found(curl=["CVE-1", "CVE-2"], zlib=["CVE-3"], png=[]), [])
        self.assertEqual((plan.action, plan.number), ("create", None))
        self.assertEqual(watch.listed(plan.body), {"curl": {"CVE-1", "CVE-2"}, "zlib": {"CVE-3"}})

    def test_nothing_new_does_nothing(self):
        body = self.body(curl=["CVE-1"], zlib=["CVE-3"])
        for same in (body, body.replace("\n", "\r\n") + "\r\n"):
            self.assertIsNone(watch.decide(found(curl=["CVE-1"], zlib=["CVE-3"]), [issue(3, same)]).action)

    def test_no_finding_and_no_issue_does_nothing(self):
        self.assertIsNone(watch.decide(found(curl=[]), []).action)

    def test_a_finding_in_another_library_is_added_to_the_same_issue(self):
        plan = watch.decide(found(curl=["CVE-1"], zlib=["CVE-3"]), [issue(3, self.body(curl=["CVE-1"]))])
        self.assertEqual((plan.action, plan.number), ("update", 3))
        self.assertEqual(watch.listed(plan.body), {"curl": {"CVE-1"}, "zlib": {"CVE-3"}})
        self.assertIn("CVE-3", plan.comment)
        self.assertNotIn("CVE-1", plan.comment)

    def test_a_second_name_for_a_listed_vulnerability_is_not_new(self):
        plan = watch.decide(found(curl=[vuln("CVE-1", ["PSF-1"])]), [issue(3, self.body(curl=["PSF-1"]))])
        self.assertIsNone(plan.comment)

    def test_a_fixed_library_leaves_the_list_without_a_comment(self):
        opened = issue(3, self.body(curl=["CVE-1"], zlib=["CVE-3"]))
        plan = watch.decide(found(curl=["CVE-1"], zlib=[]), [opened])
        self.assertEqual((plan.action, plan.comment), ("update", None))
        self.assertEqual(watch.listed(plan.body), {"curl": {"CVE-1"}})

    def test_an_update_that_fixes_all_closes_it(self):
        plan = watch.decide(found(curl=[]), [issue(3, self.body(curl=["CVE-1"]))])
        self.assertEqual((plan.action, plan.number), ("close", 3))

    def test_a_ticked_library_is_dismissed_and_the_others_stay(self):
        body = self.body(curl=["CVE-1"], zlib=["CVE-3"])
        self.assertIn("- [ ] Dismiss curl", body)
        ticked = issue(3, body.replace("- [ ] Dismiss curl", "- [x] Dismiss curl"))
        plan = watch.decide(found(curl=["CVE-1"], zlib=["CVE-3"]), [ticked])
        self.assertEqual(watch.listed(plan.body), {"zlib": {"CVE-3"}})
        # Still dismissed on the next run, and after the issue was closed.
        for later in (issue(3, plan.body), issue(3, plan.body, "closed", "completed")):
            again = watch.decide(found(curl=["CVE-1", "CVE-9"], zlib=["CVE-3"]), [later])
            self.assertEqual(watch.listed(again.body), {"curl": {"CVE-9"}, "zlib": {"CVE-3"}})

    def test_dismissing_the_last_library_closes_the_issue_and_is_remembered(self):
        ticked = issue(3, self.body(curl=["CVE-1"]).replace("- [ ]", "- [x]"))
        plan = watch.decide(found(curl=["CVE-1"]), [ticked])
        self.assertEqual(plan.action, "close")
        closed = issue(3, plan.body, "closed", "completed")
        self.assertIsNone(watch.decide(found(curl=["CVE-1"]), [closed]).action)

    def test_closing_as_not_planned_dismisses_everything_listed(self):
        dismissed = issue(3, self.body(curl=["CVE-1"], zlib=["CVE-3"]), "closed", "not_planned")
        self.assertIsNone(watch.decide(found(curl=["CVE-1"], zlib=["CVE-3"]), [dismissed]).action)
        renamed = found(curl=[vuln("CVE-7", ["CVE-1"])], zlib=["CVE-3"])
        self.assertIsNone(watch.decide(renamed, [dismissed]).action)
        plan = watch.decide(found(curl=["CVE-1", "CVE-2"], zlib=["CVE-3"]), [dismissed])
        self.assertEqual((plan.action, watch.listed(plan.body)), ("create", {"curl": {"CVE-2"}}))

    def test_a_fixed_vulnerability_that_returns_is_new(self):
        closed = issue(3, self.body(curl=["CVE-1"]), "closed", "completed")
        self.assertEqual(watch.decide(found(curl=["CVE-1"]), [closed]).action, "create")

    def test_the_old_issues_per_library_are_replaced(self):
        old = [old_issue(1, "curl", ["CVE-1"]), old_issue(2, "zlib", ["CVE-3"]),
               old_issue(5, "png", ["CVE-5"], "closed", "completed")]
        plan = watch.decide(found(curl=["CVE-1"], zlib=["CVE-3"]), old)
        self.assertEqual((plan.action, plan.replaced), ("create", [1, 2]))
        # A run that stopped halfway finishes the job, and does not open another.
        plan = watch.decide(found(curl=["CVE-1"], zlib=["CVE-3"]), [*old[1:], issue(9, plan.body)])
        self.assertEqual((plan.action, plan.replaced), (None, [2]))

    def test_an_old_issue_that_was_dismissed_stays_dismissed(self):
        old = old_issue(1, "curl", ["CVE-1"], "closed", "not_planned")
        plan = watch.decide(found(curl=["CVE-1"], zlib=["CVE-3"]), [old])
        self.assertEqual(watch.listed(plan.body), {"zlib": {"CVE-3"}})

    def test_a_long_list_fits_in_one_issue_and_keeps_every_id(self):
        many = {name: [vuln(f"CVE-{name}-{i}", summary="x" * 140) for i in range(200)] for name in ("a", "b", "c", "d")}
        body = self.body(**many)
        self.assertLess(len(body), watch.BODY_MAX)
        self.assertEqual({k: len(v) for k, v in watch.listed(body).items()}, dict.fromkeys("abcd", 200))
        self.assertRegex(body, r"\d+ more")

    def test_text_from_the_database_cannot_notify_people_or_break_the_table(self):
        body = self.body(curl=[vuln("CVE-1", summary="by @dan\n| <b>x")])
        row = next(l for l in body.splitlines() if "CVE-1" in l and l.startswith("|"))
        self.assertNotRegex(row, r"@\w|<b>")
        self.assertEqual(len(re.findall(r"(?<!\\)\|", row)), 4)


class Apply(unittest.TestCase):
    def test_the_new_issue_exists_before_an_old_one_is_closed(self):
        calls = []

        def gh(*args, data=None):
            calls.append(args)
            return "https://github.com/o/r/issues/90\n"
        watch.apply(watch.decide(found(curl=["CVE-1"]), [old_issue(1, "curl", ["CVE-1"])]), "o/r", gh)
        self.assertEqual([c[:2] for c in calls], [("issue", "create"), ("issue", "close")])
        self.assertIn("completed", calls[1])  # "not planned" would dismiss what it lists
        self.assertTrue(any("#90" in a for a in calls[1]))


if __name__ == "__main__":
    unittest.main()
