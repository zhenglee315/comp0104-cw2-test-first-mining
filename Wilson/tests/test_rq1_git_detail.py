"""Check behavioral Git evidence against actual before/after blobs and file additions."""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from COMMON.rq1_git_detail import GitDetailEvidence
from COMMON.rq1_jvm import collect_jvm_assertions
from COMMON.rq1_web import collect_web_assertions
from COMMON.tools_repo import RepoTestAnalysis


class GitDetailTest(unittest.TestCase):
    test_file = "tests/test_colour.py"
    prod = "src/pkg/colour.py"

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.repo = Path(directory.name)
        self.git("init", "-q")
        self.git("config", "user.email", "test@localhost")
        self.git("config", "user.name", "Tests")
        self.git("config", "commit.gpgsign", "false")

    def git(self, *args):
        return subprocess.check_output(["git", "-C", self.repo, *args], text=True).strip()

    def commit(self, files):
        for name, content in files.items():
            path = self.repo / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8")
        self.git("add", ".")
        self.git("commit", "-qm", "Change subject and tests")
        return self.git("rev-parse", "HEAD")

    def inspect(self, files, pin, test=None, prod=None):
        test, prod = test or self.test_file, prod or self.prod
        modules = {"pkg.colour": (prod,)}
        if test.endswith(".py"):
            assertions = {test: RepoTestAnalysis.assertion_targets(files[test], test, modules)}
        else:
            collect = collect_jvm_assertions if test.endswith((".java", ".scala")) else collect_web_assertions
            assertions = collect({test: files[test]}, {prod: files[prod]})
        blobs = {path: self.git("rev-parse", f"{pin}:{path}") for path in (test, prod)}
        GitDetailEvidence(self.repo, pin).enrich(assertions, {test: blobs[test]}, {prod: blobs[prod]},
                                                python_modules=modules)
        return [r for rows in assertions[test].values() for r in rows]

    def examples(self):
        before = {self.test_file: "from pkg.colour import Colour\ndef test_blue():\n    assert True\n",
                  self.prod: "class Colour:\n    RED = 'red'\n"}
        after = {self.test_file: "from pkg.colour import Colour\ndef test_blue():\n"
                                 "    assert Colour.BLUE == 'blue'\n"
                                 "def test_unrelated(user):\n    assert user.other()\n",
                 self.prod: before[self.prod] + "    BLUE = 'blue'\n"}
        return before, after

    def test_uses_semantic_diff_and_keeps_other_assertions_unresolved(self):
        before, after = self.examples()
        self.commit(before)
        sha = self.commit(after)
        # A future commit must not leak into the pinned evidence.
        self.commit({self.prod: after[self.prod].replace("'blue'", "'green'")})
        rows = self.inspect(after, sha)
        self.assertEqual(rows[0]["module"], self.prod)
        self.assertEqual((rows[0]["git_commit"], rows[0]["git_symbol"]), (sha, "Colour.BLUE"))
        self.assertEqual((rows[1]["function"], rows[1]["module"]), ("test_unrelated", ""))
        self.assertNotIn("git_commit", rows[1])

    def test_birth_bulk_edit_unrelated_member_and_formatting_are_not_joint_diff_evidence(self):
        _, after = self.examples()
        birth = self.commit(after)
        rows = self.inspect(after, birth)
        self.assertFalse(any(r.get("git_commit") for r in rows))
        self.assertEqual(rows[0]["git_reference_commit"], birth)
        for old_value, new_value, edits in [
            ("blue", "cyan", {f"a/{i}.txt": "touch" for i in range(33)}),
            ("cyan", "aqua", {}),  # Only the unrelated RED declaration changes.
        ]:
            after[self.test_file] = after[self.test_file].replace(old_value, new_value)
            after[self.prod] = (after[self.prod].replace(old_value, new_value) if edits
                                else after[self.prod].replace("RED = 'red'", "RED = 'ruby'"))
            sha = self.commit({**after, **edits})
            self.assertFalse(any(r.get("git_commit") for r in self.inspect(after, sha)))
        after[self.prod] = after[self.prod].replace("BLUE = ", "BLUE= ")
        after[self.test_file] = after[self.test_file].replace("aqua", "white")
        sha = self.commit(after)
        self.assertFalse(any(r.get("git_commit") for r in self.inspect(after, sha)))

    def test_removed_check_only_corroborates_a_current_fixture_with_matching_historical_binding(self):
        fixture_path = "tests/conftest.py"
        base = "class Colour:\n    def current(self): return 2\n"
        current = "def test_current(colour):\n    assert colour.current() == 2\n"
        old_test = "def test_old(colour):\n    assert colour.old() == 1\n"
        before = {self.test_file: current + old_test, self.prod: base + "    def old(self): return 1\n",
                  fixture_path: "import pytest\nfrom pkg.colour import Colour\n"
                                "@pytest.fixture\ndef colour():\n    return Colour()\n"}
        self.commit(before)
        pin = self.commit({self.test_file: current, self.prod: base})
        test_blobs = {self.test_file: self.git("rev-parse", f"{pin}:{self.test_file}")}
        module_blobs = {self.prod: self.git("rev-parse", f"{pin}:{self.prod}")}
        row = {"function": "test_current", "line": 2, "symbol": "pkg.colour.Colour.current",
               "module": self.prod, "fixture": "colour", "fixture_path": fixture_path}
        records = {self.test_file: {"test_current": [row]}}
        GitDetailEvidence(self.repo, pin).enrich(records, test_blobs, module_blobs,
                                                python_modules={"pkg.colour": (self.prod,)})
        self.assertEqual((row["git_commit"], row["git_test_method"], row["git_symbol"]),
                         (pin, "test_old", "Colour.old"))
        self.assertEqual(row["symbol"], "pkg.colour.Colour.current")

        # The historical fixture path can point to a blob absent in a partial clone.
        clone = self.partial_clone()
        fixture_oid = self.git("rev-parse", f"{pin}^:{fixture_path}")
        self.assertFalse(self.has_blob(clone, fixture_oid))
        cold_row = {k: v for k, v in row.items() if not k.startswith("git_")}
        GitDetailEvidence(clone, pin).enrich({self.test_file: {"test_current": [cold_row]}},
                                              test_blobs, module_blobs, python_modules={})
        self.assertEqual(cold_row, row)
        self.assertTrue(self.has_blob(clone, fixture_oid))

        failed_row = {k: v for k, v in row.items() if not k.startswith("git_")}
        run = subprocess.run
        def failing_fixture_lookup(args, **kwargs):
            if "ls-tree" in args:
                return subprocess.CompletedProcess(args, 1, stdout=b"", stderr=b"missing tree")
            return run(args, **kwargs)
        with patch("COMMON.rq1_git_detail.subprocess.run", side_effect=failing_fixture_lookup), \
                self.assertLogs("COMMON.rq1_git_detail", level="WARNING"):
            GitDetailEvidence(self.repo, pin).enrich({self.test_file: {"test_current": [failed_row]}},
                                                     test_blobs, module_blobs, python_modules={})
        self.assertEqual((failed_row["module"], failed_row.get("git_diffs_unavailable")), (self.prod, 1))
        self.assertNotIn("git_commit", failed_row)

    def test_metadata_failure_is_distinguished_from_no_eligible_change(self):
        before, after = self.examples()
        self.commit(before)
        sha = self.commit(after)
        popen = subprocess.Popen
        def failing_history(args, *other, **kwargs):
            if "log" in args:
                args = [sys.executable, "-c", "raise SystemExit(17)"]
            return popen(args, *other, **kwargs)
        with patch("COMMON.rq1_git_detail.subprocess.Popen", side_effect=failing_history), \
                self.assertLogs("COMMON.rq1_git_detail", level="WARNING"):
            rows = self.inspect(after, sha)
        self.assertEqual(rows[0]["module"], "")
        self.assertIn("history", rows[0]["git_detail_status"])

    def partial_clone(self):
        self.git("config", "uploadpack.allowFilter", "true")
        self.git("config", "uploadpack.allowAnySHA1InWant", "true")
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        clone = Path(directory.name) / "partial.git"
        subprocess.run(["git", "clone", "-q", "--bare", "--filter=blob:none", self.repo.as_uri(), clone], check=True)
        return clone

    def has_blob(self, clone, oid):
        return subprocess.run(["git", "-C", clone, "cat-file", "-e", oid],
                              env={**os.environ, "GIT_NO_LAZY_FETCH": "1"},
                              capture_output=True).returncode == 0

    def test_cold_blobless_matches_warm_without_fetching_unrelated_objects_or_moving_refs(self):
        before, after = self.examples()
        self.commit({**before, "untouched.txt": "independent"})
        old_test = self.git("rev-parse", f"HEAD:{self.test_file}")
        unused = self.git("rev-parse", "HEAD:untouched.txt")
        sha = self.commit(after)
        warm = self.inspect(after, sha)
        clone = self.partial_clone()
        self.assertFalse(self.has_blob(clone, old_test))
        self.assertFalse(self.has_blob(clone, unused))
        with patch.object(self, "repo", clone):
            refs = self.git("show-ref")
            cold = self.inspect(after, sha)
            self.assertEqual(self.git("show-ref"), refs)
        self.assertEqual(warm, cold)
        self.assertEqual((cold[0]["git_commit"], cold[0]["git_diffs_inspected"]), (sha, 1))
        self.assertTrue(self.has_blob(clone, old_test))
        self.assertFalse(self.has_blob(clone, unused))
        self.assertFalse((clone / "FETCH_HEAD").exists())

    def test_missing_historical_blob_preserves_unresolved_result_with_audit(self):
        before, after = self.examples()
        self.commit(before)
        sha = self.commit(after)
        clone = self.partial_clone()
        with patch.object(self, "repo", clone):
            # Prime just the two snapshot blobs, as a normal static scan does.
            for path in after:
                self.git("show", f"{sha}:{path}")
            self.git("remote", "set-url", "origin", str(clone / "nonexistent"))
            with self.assertLogs("COMMON.rq1_git_detail", level="WARNING"):
                rows = self.inspect(after, sha)
        self.assertEqual(rows[0]["module"], "")
        self.assertNotIn("git_commit", rows[0])
        self.assertEqual(rows[0]["git_diffs_unavailable"], 1)

    def test_test_birth_against_existing_exception_records_observed_subject(self):
        module = "class BadColour(ValueError): pass"
        test = ("import pytest\nfrom pkg.colour import BadColour\n"
                "def test_error():\n    with pytest.raises(ValueError):\n        raise BadColour('blue')\n")
        self.commit({self.prod: module})
        birth = self.commit({self.test_file: test, **{f"docs/{i}": "note" for i in range(35)}})
        row, = self.inspect({self.test_file: test, self.prod: module}, birth)
        self.assertEqual((row["module"], row["symbol"], row["git_reference_commit"]),
                         (self.prod, "pkg.colour.BadColour", birth))
        self.assertEqual(row["git_reference_declaration_revision"], birth)
        self.assertNotIn("git_commit", row)

    def test_assertion_added_in_test_only_edit_and_reference_can_precede_module(self):
        test = ("from pkg.colour import Colour\ndef test_blue():\n"
                "    assert Colour.BLUE == 'blue'\n")
        module = "class Colour:\n    BLUE = 'blue'\n"
        self.commit({self.test_file: "def test_blue():\n    assert True\n"})
        reference = self.commit({self.test_file: test})
        pin = self.commit({self.prod: module})
        files = {self.test_file: test, self.prod: module}
        row, = self.inspect(files, pin)
        self.assertEqual((row["git_reference_commit"], row["git_reference_declaration_revision"]),
                         (reference, pin))
        self.assertEqual(row["module"], self.prod)
        subjects, pairs = RepoTestAnalysis.compare_modes("test", self.repo, pin,
                                                          {"included": {self.test_file: ()}}, True, True)
        self.assertEqual((pairs[0]["file_timing"], subjects["included"]["rq1_matched"]), ("Before", 1))

        # A later implementation can also precede the newly added checked expression.
        different = test.replace("Colour.BLUE == 'blue'", "Colour.RED == 'red'")
        self.commit({self.prod: module + "    RED = 'red'\n"})
        added = self.commit({self.test_file: different})
        row, = self.inspect({self.test_file: different, self.prod: module + "    RED = 'red'\n"}, added)
        self.assertEqual((row["git_reference_commit"], row["git_reference_declaration_revision"]), (added, added))

    def test_expected_exception_rebound_name_and_unparseable_parent_are_not_evidence(self):
        module = "class BadColour(ValueError): pass"
        invalid = "def : "
        self.commit({self.test_file: invalid, self.prod: module})
        body = ("import pytest\nfrom pkg.colour import BadColour\n"
                "def test_explicit():\n    with pytest.raises(ValueError):\n        raise BadColour('x')\n"
                "def test_expected_only():\n    with pytest.raises(BadColour):\n        arbitrary()\n"
                "def test_shadow(BadColour):\n    with pytest.raises(ValueError):\n        raise BadColour('x')\n")
        pin = self.commit({self.test_file: body})
        rows = self.inspect({self.prod: module, self.test_file: body}, pin)
        self.assertTrue(all(not row.get("git_reference_commit") for row in rows))
        self.assertTrue(any(row.get("git_reference_unavailable") for row in rows))

    def test_reused_test_path_cannot_borrow_old_lifetime_observations(self):
        _, files = self.examples()
        self.commit(files)
        self.git("rm", self.test_file)
        self.git("commit", "-qm", "remove old test")
        reused = self.commit({self.test_file: files[self.test_file]})
        row = self.inspect(files, reused)[0]
        self.assertEqual(row["git_reference_commit"], reused)

    def test_individual_truth_assertions_keep_their_own_observation_commits(self):
        test, module = "tests/ColourTest.java", "src/pkg/Colour.java"
        impl = "package pkg; public class Colour { public static int value(){return 1;} }"
        template = ("package pkg; import org.junit.Test; "
                    "import static com.google.common.truth.Truth.assertThat; "
                    "import static pkg.Colour.value; "
                    "class ColourTest { @Test public void checks(){ CHECKS } }")
        first, second = "assertThat(value()).isEqualTo(1);", "assertThat(value()).isNotEqualTo(0);"
        birth = self.commit({module: impl, test: template.replace("CHECKS", first)})
        files = {module: impl, test: template.replace("CHECKS", first + second)}
        added = self.commit({test: files[test]})
        rows = self.inspect(files, added, test, module)
        self.assertEqual([r["git_reference_commit"] for r in rows], [birth, added])
        self.assertNotEqual(rows[0]["assertion_signature"], rows[1]["assertion_signature"])

    def test_screen_reference_requires_an_identifiable_checked_anchor_at_the_revision(self):
        test, module = "ui/Colour.test.tsx", "ui/Colour.tsx"
        impl = "export function Colour() { return <p data-testid='colour'>red</p>; }"
        checked = ("import {render, screen} from '@testing-library/react'; "
                   "import {Colour} from './Colour'; "
                   "it('renders', () => { render(<Colour />); "
                   "expect(screen.getByTestId('colour')).toBeVisible(); });")
        birth = self.commit({module: impl, test: checked})
        row, = self.inspect({module: impl, test: checked}, birth, test, module)
        self.assertEqual((row["evidence_kind"], row["git_reference_commit"]), ("rendered_screen", birth))
        self.commit({test: "import {render from ;"})
        current = checked.replace("toBeVisible()", "toBeInTheDocument()")
        pin = self.commit({test: current})
        row, = self.inspect({module: impl, test: current}, pin, test, module)
        self.assertEqual(row["module"], module)
        self.assertNotIn("git_reference_commit", row)
        self.assertGreater(row["git_reference_unavailable"], 0)

    def test_only_corroborates_native_symbol_when_assertion_and_body_change(self):
        cases = [
            ("test/colour.test.ts", "src/colour.ts", "export function value() { return RESULT; }\n",
             "import {value} from '../src/colour';\n"
             "test('reads', () => {\n  expect(value()).toBe(RESULT);\n});\n"
             "test('unresolved', () => { expect(unknown()).toBe(0); });\n", "reads"),
            ("tests/ColourTest.java", "src/pkg/Colour.java",
             "package pkg; public class Colour { public static int value(){return RESULT;} }",
             "package pkg;\nimport org.junit.Test;\nimport static org.junit.Assert.*;\n"
             "class ColourTest {\n @Test public void reads() {\n assertEquals(RESULT, Colour.value());\n }\n"
             " @Test public void unknown() { assertEquals(0, unknownCall()); }\n}", "ColourTest.reads"),
            ("tests/ColourSuite.scala", "src/pkg/Colour.scala",
             "package pkg\nobject Colour { def value(): Int = RESULT }",
             "package pkg\nimport org.scalatest.funsuite.AnyFunSuite\nclass ColourSuite extends AnyFunSuite {\n"
             " test(\"reads\") {\n assert(Colour.value() == RESULT)\n }\n"
             " test(\"unknown\") { assert(unknownCall()) }\n}", "ColourSuite.reads"),
        ]
        for test, prod, implementation, assertions, name in cases:
            with self.subTest(test=test):
                before = {prod: implementation.replace("RESULT", "1"), test: assertions.replace("RESULT", "1")}
                birth = self.commit(before)
                self.assertFalse(any(r.get("git_commit") for r in self.inspect(before, birth, test, prod)))
                after = {prod: implementation.replace("RESULT", "2"), test: assertions.replace("RESULT", "2")}
                sha = self.commit(after)
                results = self.inspect(after, sha, test, prod)
                row = next(r for r in results if r["function"] == name)
                self.assertEqual((row["module"], row.get("git_commit")), (prod, sha))
                self.assertFalse(any(r.get("git_commit") for r in results if not r["module"]))
                # Edit test expectation again and change only whitespace in production.
                formatted = {prod: after[prod].replace("return", "  return").replace("= 2", "=  2"), test: assertions.replace("RESULT", "3")}
                pin = self.commit(formatted)
                self.assertFalse(any(r.get("git_commit") for r in self.inspect(formatted, pin, test, prod)))
