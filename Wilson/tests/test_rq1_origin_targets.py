"""Exercise original test targets and the snapshot comparison in real Git histories."""

import json
import subprocess
import tempfile
import unittest
from pathlib import Path

from COMMON.tools_repo import RepoTestAnalysis


class OriginalTargetTest(unittest.TestCase):
    test_path = "tests/test_behavior.py"
    alpha = "src/pkg/alpha.py"
    beta = "src/pkg/beta.py"
    check_alpha = "from pkg.alpha import validate\n\ndef test_alpha():\n    assert validate()\n"
    check_beta = "from pkg.beta import read\n\ndef test_beta():\n    assert read()\n"

    def setUp(self):
        workspace = tempfile.TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.repo = Path(workspace.name)
        self.git("init", "-q")
        self.git("config", "user.name", "Research test")
        self.git("config", "user.email", "test@example.invalid")
        self.git("config", "commit.gpgsign", "false")

    def git(self, *args):
        return subprocess.check_output(["git", "-C", self.repo, *args], text=True).strip()

    def commit(self, message, files):
        for name, content in files.items():
            path = self.repo / name
            if content is None:
                path.unlink()
            else:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(content, encoding="utf-8")
        self.git("add", "-A")
        self.git("commit", "-qm", message)
        return self.git("rev-parse", "HEAD")

    def compare(self, path=None, revision="HEAD"):
        path = path or self.test_path
        summary, rows = RepoTestAnalysis.compare_modes(
            "example", self.repo, revision, {"included": {path: ()}},
            target_basis="origin", include_pairs=True,
        )
        row, = rows
        stats = summary["included"]
        self.assertEqual(stats["rq1_target_basis"], "origin")
        self.assertEqual(stats["rq1_selected"], 1)
        self.assertEqual(sum(stats["rq1_file_" + label.lower()]
                             for label in RepoTestAnalysis.FILE_TIMINGS), 1)
        self.assertEqual(row["test_path"], path)
        return stats, row

    def test_new_target_in_old_test_file_does_not_change_its_original_target(self):
        # Nov 1: T checks A. Nov 2: B exists. Nov 3: T starts checking B. Nov 4: A exists.
        birth = self.commit("Test A before implementing it", {self.test_path: self.check_alpha})
        self.commit("Add B", {self.beta: "def read(): return 7\n"})
        before_alpha = self.commit("Extend T to check B", {self.test_path: self.check_alpha + "\n" + self.check_beta})
        alpha_birth = self.commit("Implement A", {self.alpha: "def validate(): return True\n"})
        self.commit("Reformat the test after both checks exist", {self.test_path: "# Tests\n" + self.check_alpha
                                                                 + "\n" + self.check_beta})

        stats, row = self.compare()
        self.assertEqual((row["origin_test_path"], row["origin_test_commit"]), (self.test_path, birth))
        self.assertEqual((row["match_status"], row["file_timing"]), ("Matched", "Before"))
        self.assertEqual(json.loads(row["module_paths"]), [self.alpha])
        edge, = json.loads(row["module_results"])
        self.assertEqual((edge["test_add_commit"], edge["module_add_commit"]), (birth, alpha_birth))
        checks = [e for e in json.loads(row["evidence"]) if e["module"] == self.alpha]
        self.assertEqual({(e["assertion_revision"], e["origin_reference"]) for e in checks},
                         {(birth, "forward_reference")})
        self.assertTrue(all(self.git("show", f"{e['declaration_revision']}:{self.alpha}") for e in checks))
        self.assertEqual((stats["rq1_matched"], stats["rq1_pair_before"], stats["rq1_file_before"]), (1, 1, 1))
        self.assertEqual((row["snapshot_match_status"], row["snapshot_file_timing"]), ("Multiple modules", "Before"))
        self.assertEqual(set(json.loads(row["snapshot_module_paths"])), {self.alpha, self.beta})
        self.assertEqual(stats["rq1_snapshot_baseline"]["rq1_pair_before"], 2)
        observation, = json.loads(row["subsequent_target_evidence"])
        self.assertEqual((observation["module_path"], observation["observed_commit"], observation["observed_timing"]),
                         (self.beta, before_alpha, "After"))
        self.assertEqual(observation["source"], "checked_test_edit")
        self.assertTrue(observation["original_target_evidence_complete"])

        # A exists in the checkout but lies beyond this analysis pin.
        _, earlier = self.compare(revision=before_alpha)
        self.assertEqual(json.loads(earlier["module_paths"]), [])
        self.assertEqual(earlier["file_timing"], "Unresolved")

    def test_fixture_at_birth_and_module_lineage_survive_test_rename_and_path_reuse(self):
        fixture = "tests/conftest.py"
        original_fixture = ("import pytest\nfrom pkg.alpha import Legacy\n\n"
                            "@pytest.fixture\ndef actor():\n    return Legacy()\n")
        check = "def test_behavior(actor):\n    assert actor.ready()\n"
        old_alpha = self.commit("Add original implementation", {
            self.alpha: "class Legacy:\n    def ready(self): return True\n",
            self.beta: "class Current:\n    def ready(self): return 9\n",
        })
        birth = self.commit("Check original behavior via a fixture", {fixture: original_fixture, self.test_path: check})
        renamed = "tests/test_actor.py"
        self.commit("Rename test", {self.test_path: None, renamed: check})
        self.commit("Replace the fixture's target and retire its original module", {
            fixture: original_fixture.replace("pkg.alpha", "pkg.beta").replace("Legacy", "Current"),
            self.alpha: None,
        })
        _, removed = self.compare(renamed)
        self.assertEqual(json.loads(removed["module_paths"]), [self.alpha])
        self.assertEqual(removed["file_timing"], "After")

        self.commit("Reuse the old path for unrelated behavior", {self.alpha: "def unrelated(): return None\n"})
        _, row = self.compare(renamed)
        self.assertEqual((row["origin_test_path"], row["origin_test_commit"]), (self.test_path, birth))
        self.assertEqual(json.loads(row["snapshot_module_paths"]), [self.beta])
        edge, = json.loads(row["module_results"])
        self.assertEqual((edge["module_path"], edge["module_add_commit"], edge["timing"]),
                         (self.alpha, old_alpha, "After"))
        checks = [e for e in json.loads(row["evidence"]) if e["module"] == self.alpha]
        self.assertEqual({(e["assertion_revision"], e["declaration_revision"]) for e in checks}, {(birth, birth)})

    def test_multiple_at_birth_keeps_both_targets_and_counts_one_mixed_file(self):
        self.commit("Introduce A", {self.alpha: "def validate(): return True\n"})
        self.commit("Introduce T and B", {
            self.test_path: self.check_alpha + "\n" + self.check_beta,
            self.beta: "def read(): return 7\n",
        })
        self.commit("Remove the check for A", {self.test_path: self.check_beta})
        stats, row = self.compare()
        self.assertEqual(row["snapshot_match_status"], "Matched")
        self.assertEqual(row["snapshot_file_timing"], "Same")
        self.assertEqual((row["match_status"], row["file_timing"]), ("Multiple modules", "Mixed"))
        self.assertEqual({e["module_path"]: e["timing"] for e in json.loads(row["module_results"])},
                         {self.alpha: "After", self.beta: "Same"})
        self.assertEqual((stats["rq1_multiple_modules"], stats["rq1_file_mixed"]), (1, 1))
        self.assertEqual((stats["rq1_pair_after"], stats["rq1_pair_same"]), (1, 1))
        self.assertEqual(json.loads(row["subsequent_target_evidence"]), [])

    def test_filename_import_and_later_assertion_do_not_verify_original_target(self):
        named_like_module = "tests/test_alpha.py"
        self.commit("Add a placeholder with a matching filename and import", {
            named_like_module: "from pkg.alpha import validate\n\ndef test_alpha():\n    assert True\n",
        })
        self.commit("Implement A", {self.alpha: "def validate(): return True\n"})
        self.commit("Start checking A", {named_like_module: self.check_alpha})
        stats, row = self.compare(named_like_module)
        self.assertEqual(json.loads(row["snapshot_module_paths"]), [self.alpha])
        self.assertEqual(json.loads(row["module_paths"]), [])
        self.assertEqual(json.loads(row["module_results"]), [])
        self.assertEqual((stats["rq1_file_unresolved"], row["file_timing"]), (1, "Unresolved"))
        self.assertEqual(stats["rq1_pair_before"], 0)
        observation, = json.loads(row["subsequent_target_evidence"])
        self.assertFalse(observation["original_target_evidence_complete"])

    def test_coedit_that_removes_a_check_supplies_its_parent_as_observation(self):
        placeholder = "def test_alpha():\n    assert True\n"
        test = "from pkg.alpha import Colour\n\ndef test_alpha():\n    assert Colour.BLUE == 'blue'\n"
        self.commit("Initial test and class", {
            self.test_path: placeholder, self.alpha: "class Colour:\n    BLUE = 'blue'\n",
        })
        observed = self.commit("Start checking the class attribute", {self.test_path: test})
        removed = self.commit("Remove the assertion while changing the attribute", {
            self.test_path: placeholder, self.alpha: "class Colour:\n    BLUE = 'dark blue'\n",
        })
        self.commit("Restore the assertion", {self.test_path: test})
        # The bounded test-edit replay now sees only nonsemantic edits. The separate
        # co-edit reader still has the removal as its sole historical source.
        for i in range(8):
            self.commit("Update comments", {self.test_path: test + f"# Note {i}\n"})
        _, row = self.compare()
        observation, = json.loads(row["subsequent_target_evidence"])
        self.assertEqual((observation["source"], observation["observed_commit"], observation["git_commit"]),
                         ("historical_coedit", observed, removed))
        self.assertEqual(observation["check_side"], "parent")
        self.assertFalse(observation["original_target_evidence_complete"])

        self.commit("Delete the old test file", {self.test_path: None})
        self.commit("Create a new test at the reused path", {self.test_path: "# New file\n" + placeholder})
        self.commit("Add a similar check to the new file", {self.test_path: "# New file\n" + test})
        for i in range(8):
            self.commit("Update the new file's comments", {self.test_path: test + f"# New file {i}\n"})
        _, reused = self.compare()
        self.assertEqual(json.loads(reused["snapshot_module_paths"]), [])
        self.assertEqual(json.loads(reused["subsequent_target_evidence"]), [])

    def test_two_later_modules_matching_one_original_import_remain_unresolved(self):
        self.commit("Assert on a future package function", {self.test_path: self.check_alpha})
        self.commit("Introduce two packages with the same import name", {
            self.alpha: "def validate(): return True\n",
            "extensions/src/pkg/alpha.py": "def validate(): return False\n",
        })
        stats, row = self.compare()
        self.assertEqual(json.loads(row["module_paths"]), [])
        self.assertEqual(row["file_timing"], "Unresolved")
        self.assertEqual(stats["rq1_pair_before"], 0)

    def test_rename_of_original_subject_is_not_a_new_target_observation(self):
        moved = "src/pkg/renamed.py"
        implementation = "def validate(): return True\n"
        self.commit("Introduce T with its subject", {self.alpha: implementation, self.test_path: self.check_alpha})
        self.commit("Move the same module and update the import", {
            self.alpha: None, moved: implementation, self.test_path: self.check_alpha.replace("pkg.alpha", "pkg.renamed"),
        })
        _, row = self.compare()
        self.assertEqual(json.loads(row["module_paths"]), [self.alpha])
        self.assertEqual(json.loads(row["snapshot_module_paths"]), [moved])
        self.assertEqual(json.loads(row["subsequent_target_evidence"]), [])

    def test_jvm_and_web_use_the_check_from_the_original_source(self):
        java_test = "src/test/java/pkg/BehaviorTest.java"
        java_old = "src/main/java/pkg/Original.java"
        java_new = "src/main/java/pkg/Replacement.java"
        typescript_test = "src/behavior.test.ts"
        typescript_old = "src/original.ts"
        typescript_new = "src/replacement.ts"
        junit = (
            "package pkg;\nimport org.junit.jupiter.api.Test;\n"
            "import static org.junit.jupiter.api.Assertions.assertEquals;\n"
            "class BehaviorTest { @Test void checksValue() { assertEquals(7, Original.read()); } }\n"
        )
        vitest = (
            "import { read } from './original';\nimport { expect, test } from 'vitest';\n"
            "test('checks value', () => { expect(read()).toBe(7); });\n"
        )
        java_impl = "package pkg; public class Original { public static int read() { return 7; } }\n"
        self.commit("Add both tests and their original subjects", {
            java_test: junit, java_old: java_impl,
            typescript_test: vitest, typescript_old: "export function read() { return 7; }\n",
        })
        self.commit("Retarget the tests to new subjects", {
            java_test: junit.replace("Original", "Replacement"), java_new: java_impl.replace("Original", "Replacement"),
            typescript_test: vitest.replace("./original", "./replacement"),
            typescript_new: "export function read() { return 7; }\n",
        })
        for path, original, replacement in (
            (java_test, java_old, java_new), (typescript_test, typescript_old, typescript_new),
        ):
            with self.subTest(path=path):
                _, row = self.compare(path)
                self.assertEqual(json.loads(row["module_paths"]), [original])
                self.assertEqual(row["file_timing"], "Same")
                self.assertEqual(json.loads(row["snapshot_module_paths"]), [replacement])
                self.assertEqual(row["snapshot_file_timing"], "Before")
                observation, = json.loads(row["subsequent_target_evidence"])
                self.assertEqual(observation["module_path"], replacement)
                self.assertEqual(observation["observed_commit"], self.git("rev-parse", "HEAD"))
                self.assertEqual(observation["source"], "snapshot_match")
