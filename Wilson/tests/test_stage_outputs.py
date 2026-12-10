"""Audit CSVs preserve the same-run evidence without rerunning the mining methods."""
import csv
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from Wilson.scripts.repository_analysis import RepositoryAnalysis, _rq1_paths
from Wilson.scripts.stage_outputs import (STAGE_FIELDS, STAGE_FILES, write_discovery_csv,
    write_pairing_csv, write_timing_csv, write_method_summary_csv, write_pr_timing_csv)
from Wilson.tests.test_language_scope import commit, git


class StageCSVTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.repo = self.root / "fixture"
        self.repo.mkdir()
        git(self.repo, "init", "-q")
        commit(self.repo, {
            "src/pkg/__init__.py": "",
            "src/pkg/a.py": "def check_a(): return True\n",
            "src/pkg/b.py": "def check_b(): return True\n",
        })
        self.pin = commit(self.repo, {
            "tests/test_a.py": "from pkg.a import check_a\nfrom pkg.b import check_b\ndef test_both():\n    assert check_a()\n    assert check_b()\n",
            "tests/test_missing.py": "def test_truth():\n    assert True\n",
            "tests/integration/test_external.py": "def test_external():\n    assert True\n",
            "tests/test_helper.py": "def test_truth():\n    assert True\n",
        })
        analysis = RepositoryAnalysis(
            repo={"fixture": self.repo}, revision={"fixture": self.pin}, allow_fetch=False,
            batch=True, max_workers=1, languages=["python"], methods=["assertion", "baseline"],
            pr_mode="local", target_basis="origin", patterns=["test_*.py"], test_folders=["tests"],
            name_baseline_source_folders=["src/pkg"], name_baseline_test_folders=["tests"],
            research_exclusions={"fixture": [{"path": "tests/test_helper.py", "kind": "file", "reason": "fixture_only"}]})
        self.active = analysis._collect_results()
        self.comparison = analysis.compare_exclusions(manual_exclude_folders={"fixture": ["tests/integration"]})
        self.rq1, self.pairs = analysis._compare_rq1(self.active, self.comparison, include_pairs=True)
        self.methods = ("assertion", "baseline")

    def read(self, stage, path):
        self.assertTrue(path.read_bytes().startswith(b"\xef\xbb\xbf"))
        with path.open(encoding="utf-8-sig", newline="") as stream:
            reader = csv.DictReader(stream)
            self.assertEqual(tuple(reader.fieldnames), STAGE_FIELDS[stage])
            return list(reader)

    def write(self, stage, **kwargs):
        path = self.root / STAGE_FILES[stage]
        if stage == "discovery":
            write_discovery_csv(self.active, self.comparison, path, select_paths=_rq1_paths)
        elif stage in ("pairing", "timing", "pr_timing"):
            writer = {"pairing": write_pairing_csv, "timing": write_timing_csv, "pr_timing": write_pr_timing_csv}[stage]
            writer(kwargs.get("pairs", self.pairs), self.rq1, path, methods=kwargs.get("methods", self.methods))
        elif stage == "summary":
            write_method_summary_csv(self.active, self.comparison, self.rq1, path, methods=self.methods)
        return self.read(stage, path)

    def test_discovery_lists_all_included_candidates_and_exact_exclusion(self):
        rows = self.write("discovery")
        manual = {r["test_path"]: r for r in rows if r["mode"] == "manual"}
        self.assertEqual(len(manual), 4)
        self.assertTrue(all(row["run_id"] == "" and row["snapshot_sha"] == self.pin for row in rows))
        self.assertTrue(all(row["method"] == "N/A" and row["target_basis"] == "N/A" for row in rows))
        ordinary = manual["tests/test_a.py"]
        self.assertEqual((ordinary["candidate_in_mode"], ordinary["rq1_selected"], ordinary["selection_status"]),
                         ("true", "true", "selected"))
        self.assertEqual(json.loads(ordinary["detected_test_functions"]), ["test_both"])
        external = manual["tests/integration/test_external.py"]
        self.assertEqual((external["rq1_selected"], external["candidate_in_mode"], external["selection_exclusion_reason"]),
                         ("false", "false", "scan_scope"))
        self.assertEqual(external["scan_exclusion_path"], "tests/integration")
        self.assertEqual(json.loads(external["scan_exclusion_rules"])[0]["path"], "tests/integration")
        fixture = manual["tests/test_helper.py"]
        self.assertEqual(fixture["selection_exclusion_reason"], "research_scope")
        self.assertEqual(fixture["research_exclusion_reason"], "fixture_only")

    def test_pairing_has_per_edge_and_no_link_rows_without_executing_analysis(self):
        with patch.object(RepositoryAnalysis, "_compare_rq1", side_effect=AssertionError("mining again")):
            rows = self.write("pairing")
        manual = [row for row in rows if row["mode"] == "manual"]
        self.assertEqual({(row["method"], row["target_basis"]) for row in manual},
                         {("Assertion", "origin"), ("Assertion", "snapshot"), ("Vic Baseline", "snapshot")})
        origin = [row for row in manual if row["test_path"] == "tests/test_a.py"
                  and row["method"] == "Assertion" and row["target_basis"] == "origin"]
        self.assertEqual({row["module_path"] for row in origin}, {"src/pkg/a.py", "src/pkg/b.py"})
        self.assertEqual({row["pair_index"] for row in origin}, {"1", "2"})
        self.assertTrue(all(row["pair_count"] == "2" and row["pair_kind"] == "verified_pair" for row in origin))
        base = next(row for row in manual if row["test_path"] == "tests/test_a.py" and row["method"] == "Vic Baseline")
        self.assertEqual((base["pair_kind"], base["module_path"], base["baseline_schema_version"]),
                         ("heuristic_link", "src/pkg/a.py", "2"))
        self.assertEqual(base["baseline_imports_module"], "true")
        missing = [row for row in manual if row["test_path"] == "tests/test_missing.py"]
        self.assertEqual(len(missing), 3)
        for row in missing:
            self.assertEqual((row["pair_kind"], row["pair_count"], row["pair_index"], row["module_path"]),
                             ("no_link", "0", "N/A", "N/A"))
        # The saved Snapshot's comparator does not claim it has unsaved primary details.
        comparator = next(row for row in manual if row["test_path"] == "tests/test_a.py" and
                          row["method"] == "Assertion" and row["target_basis"] == "snapshot")
        self.assertEqual((comparator["assertion_evidence"], comparator["origin_test_commit"],
                          comparator["target_evidence_complete"]), ("N/A", "N/A", "N/A"))

    def test_timing_parallel_edges_and_method_counts(self):
        rows = self.write("timing")
        manual = [row for row in rows if row["mode"] == "manual"]
        self.assertEqual(len(manual), 6)  # 2 selected * 3 measured method/basis variants
        origin = next(row for row in manual if row["test_path"] == "tests/test_a.py" and
                      row["method"] == "Assertion" and row["target_basis"] == "origin")
        edges = json.loads(origin["module_results"])
        self.assertEqual(len(edges), 2)
        self.assertEqual(origin["module_paths"].splitlines(), [e["module_path"] for e in edges])
        self.assertEqual(origin["pair_timings"].splitlines(), ["After", "After"])
        self.assertEqual(origin["test_add_commits"].splitlines(), [self.pin, self.pin])
        self.assertEqual(origin["order_witnesses"], "[null,null]")
        missing = next(row for row in manual if row["test_path"] == "tests/test_missing.py" and row["method"] == "Vic Baseline")
        self.assertEqual((missing["file_timing"], missing["pair_count"], missing["module_results"]), ("Unresolved", "0", "[]"))
        baseline_only = self.write("timing", methods=("baseline",))
        self.assertEqual({row["method"] for row in baseline_only}, {"Vic Baseline"})

    def test_pr_timing_ledger_lists_actual_pairs_for_both_methods_and_basis(self):
        rows = self.write("pr_timing")
        manual = [row for row in rows if row["mode"] == "manual"]
        self.assertEqual(len(manual), 5)  # two assertion edges per basis, one heuristic link
        self.assertTrue(all(row["test_path"] == "tests/test_a.py" and row["pair_timing"] == "After"
                            and row["pr_adjusted_timing"] == "After" and row["pr_timing"] == "N/A" for row in manual))
        self.assertTrue(all(row["pr_adjusted_file_timing"] == "After" for row in manual))
        self.assertEqual({row["method"] for row in self.write("pr_timing", methods=("baseline",))}, {"Vic Baseline"})

    def test_summary_reconciles_counts_and_full_run_aggregate(self):
        rows = self.write("summary")
        manual = [row for row in rows if row["mode"] == "manual"]
        self.assertEqual(len(manual), 6)  # method/basis x aggregate/per-repo
        base = next(row for row in manual if row["repo"] == "fixture" and row["method"] == "Vic Baseline")
        self.assertEqual((base["test_candidates"], base["rq1_selected"], base["pairs_or_links"]), ("3", "2", "1"))
        self.assertEqual((base["matching_linked_count"], base["matching_linked_percent"], base["matching_review_count"]),
                         ("1", "50.0", "N/A"))
        self.assertEqual((base["timing_mixed_count"], base["timing_unresolved_count"]), ("0", "1"))
        origin = next(row for row in manual if row["repo"] == "fixture" and row["method"] == "Assertion"
                      and row["target_basis"] == "origin")
        self.assertEqual((origin["matching_linked_count"], origin["matching_multiple_count"], origin["pairs_or_links"]),
                         ("N/A", "1", "2"))
        aggregate = next(row for row in manual if row["repo"] == "All selected repositories" and row["method"] == "Vic Baseline")
        self.assertEqual(aggregate["snapshot_sha"], f"fixture: {self.pin}")
        self.assertEqual(aggregate["rq1_selected"], base["rq1_selected"])

    def test_formula_safe_and_atomic_independent_writers(self):
        modified = [dict(row) for row in self.pairs]
        modified[0]["match_reason"] = " =1+1"
        rows = self.write("pairing", pairs=modified)
        self.assertIn("' =1+1", {row["match_reason"] for row in rows})
        path = self.root / STAGE_FILES["pairing"]
        before = path.read_bytes()
        with self.assertRaisesRegex(ValueError, "duplicate"):
            self.write("pairing", pairs=[*modified, modified[0]])
        self.assertEqual(path.read_bytes(), before)
        self.assertFalse((self.root / STAGE_FILES["timing"]).exists())
        self.assertFalse((self.root / STAGE_FILES["summary"]).exists())


class SummaryCompatibilityTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "summary.csv"
        self.a = SimpleNamespace(revision="a"*40, statistics={"files": {"test_candidates": 0}})
        self.b = SimpleNamespace(revision="b"*40, statistics={"files": {"test_candidates": 0}})
        self.active = {"alpha": self.a, "beta": self.b}
        self.comparison = {"alpha": {"included": self.a}, "beta": {"included": self.b}}

    @staticmethod
    def measured(version):
        return {"rq1_selected": 0, "rq1_target_basis": "snapshot",
                "rq1_name_baseline": {"schemaVersion": version, "selected": 0,
                                     **dict.fromkeys(("linked", "ambiguous", "unmatched", "unsupported",
                                                      "before", "same", "after", "unclear", "history_unresolved"), 0)}}

    def rows(self, versions):
        rq1 = {repo: {"included": self.measured(version)} for repo, version in versions.items()}
        write_method_summary_csv(self.active, self.comparison, rq1, self.path, methods=("assertion", "baseline"))
        with self.path.open(encoding="utf-8-sig", newline="") as stream:
            return list(csv.DictReader(stream))

    def test_zero_denominator_and_missing_or_mixed_versions(self):
        rows = self.rows({"alpha": 1, "beta": 1})
        self.assertEqual(len(rows), 3)
        self.assertEqual({row["baseline_policy"] for row in rows}, {"vic-naming-adapted"})
        self.assertEqual({row["matching_linked_count"] for row in rows}, {"0"})
        self.assertEqual({row["matching_linked_percent"] for row in rows}, {"N/A"})
        self.assertEqual({row["matching_single_count"] for row in rows}, {"N/A"})
        self.assertEqual(len(self.rows({"alpha": 1, "beta": 2})), 2)  # no mixed-policy aggregate
        self.assertEqual(len(self.rows({"beta": 2})), 1)  # no incomplete repository aggregate
        self.assertEqual(self.rows({}), [])  # no synthesized methods


if __name__ == "__main__":
    unittest.main()
