"""Offline audit reconciliation and private adapter tests: no repository scans."""
import csv
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from Wilson.tests import test_web_data
from Wilson.web import export_audit_data as audit, package_pages, update_data


PIN = "a" * 40
RUN = "2026_12_09_v001"
MODES = ("included", "automatic", "manual")


def write_csv(path, rows):
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=rows[0].keys())
        writer.writeheader()
        writer.writerows({
            key: json.dumps(value) if isinstance(value, (dict, list)) else value
            for key, value in row.items()
        } for row in rows)


def discovery_row(mode):
    return {
        "source_run_id": "", "repo": "sample", "snapshot_sha": PIN,
        "mode": mode, "test_path": "tests/test_service.py", "language": "python",
        "scan_status": "test_candidates", "candidate_in_mode": True, "rq1_selected": True,
        "evidence_mode": mode, "discovery_source": "both", "filename_pattern_match": True,
        "detected_test_function_count": 1, "detected_test_functions": ["test_works"],
        "pytest_item_scope": {"test_works": "unit"}, "excluded_pytest_methods": [],
        "research_exclusion_path": "", "research_exclusion_reason": "",
    }


def pair_row(mode):
    module = {"module_path": "service.py", "test_add_commit": PIN,
              "module_add_commit": PIN, "timing": "Same", "history_note": ""}
    return {
        "repo": "sample", "snapshot_sha": PIN, "mode": mode,
        "test_path": "tests/test_service.py",
        "match_status": "Matched", "module_paths": ["service.py"],
        "module_results": [module], "file_timing": "Same", "target_evidence_complete": True,
        "snapshot_match_status": "Matched", "snapshot_module_paths": ["service.py"],
        "snapshot_module_results": [module], "snapshot_file_timing": "Same",
    }


class AuditDataTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.wilson = Path(temporary.name).resolve() / "Wilson"
        (self.wilson / "scripts").mkdir(parents=True)
        (self.wilson / "scripts/main.py").write_text(
            'analysis = RepositoryAnalysis(repo=["sample"], target_basis="origin")\n'
            'raise AssertionError("No analysis may be executed")\n', encoding="utf-8")
        source = self.wilson / "results/origin/summary.csv"
        source.parent.mkdir(parents=True)
        write_csv(source, [test_web_data.WebDataTests.row(mode) for mode in MODES])
        self.archive = test_web_data.archive_fixture(self.wilson, RUN, summary=source, pairs=True,
                                       requested_methods=["assertion"], completed_methods=["assertion"])
        write_csv(self.archive / "pairs.csv", [pair_row(mode) for mode in MODES])
        (self.archive / "pairs.json").write_text(
            json.dumps([pair_row(mode) for mode in MODES]), encoding="utf-8")
        write_csv(self.archive / "test_files.csv", [discovery_row(mode) for mode in MODES])
        run_path = self.archive / "run.json"
        run = json.loads(run_path.read_text())
        run["testFilesSource"] = "test_files.csv"
        run_path.write_text(json.dumps(run), encoding="utf-8")
        self.reseal()
        self.adapter = self.wilson / "results/derived" / RUN / "audit_data.js"

    def reseal(self):
        path = self.archive / "manifest.json"
        manifest = json.loads(path.read_text())
        manifest["artifacts"] = [
            {"path": artifact.relative_to(self.archive).as_posix(),
             "size": artifact.stat().st_size, "sha256": hashlib.sha256(artifact.read_bytes()).hexdigest()}
            for artifact in sorted(self.archive.rglob("*")) if artifact.is_file() and artifact != path
        ]
        path.write_text(json.dumps(manifest), encoding="utf-8")

    def refresh(self):
        data = update_data.refresh_report(wilson_dir=self.wilson)
        return data, data["datasets"][0]

    def test_original_archive_audits_are_lazy_private_and_cacheable(self):
        before = {path: path.read_bytes() for path in self.archive.rglob("*") if path.is_file()}
        data, dataset = self.refresh()
        self.assertEqual(dataset["auditAvailability"], {"discovery": True, "pairs": True, "timing": True})
        self.assertEqual(dataset["auditProvenance"], {"discovery": "run-exported", "pairs": "run-exported"})
        self.assertEqual(dataset["auditSource"], self.adapter.relative_to(self.wilson).as_posix())
        payload = self.adapter.read_text().splitlines()[1].split(" = ", 1)[1][:-1]
        parsed = json.loads(payload)
        self.assertEqual(parsed["pairs"], [pair_row(mode) for mode in MODES])
        self.assertEqual(parsed["discovery"], [dict(discovery_row(mode), source_run_id=RUN) for mode in MODES])
        self.assertNotIn("tests/test_service.py", (self.wilson / "web/data.js").read_text())
        self.assertEqual(set(before), {path for path in self.archive.rglob("*") if path.is_file()})
        self.assertTrue(all(path.read_bytes() == content for path, content in before.items()))
        with patch.object(audit, "_pairs_csv", side_effect=AssertionError("cache must be used")), \
             patch.object(audit, "_discovery_csv", side_effect=AssertionError("cache must be used")):
            self.assertEqual(self.refresh()[1]["auditAvailability"], dataset["auditAvailability"])
        public = package_pages._public_data_projection(data)
        self.assertNotIn("audit_data.js", public)
        self.assertNotIn("tests/test_service.py", public)
        self.assertNotIn("testFilesSource", public)
        self.assertNotIn("pairsSource", public)
        self.assertTrue(data["datasets"][0]["auditLocalOnly"])
        self.assertEqual(data["datasets"][0]["auditAvailability"],
                         {"discovery": False, "pairs": False, "timing": False})

    def test_integrity_alone_does_not_prove_selected_file_reconciliation(self):
        self.refresh()
        # Modify both manifest-bound representations; still internally
        # mismatched against the original aggregate, so disable pairs.
        invalid = [pair_row(mode) for mode in MODES[1:]]
        write_csv(self.archive / "pairs.csv", invalid)
        (self.archive / "pairs.json").write_text(json.dumps(invalid))
        self.reseal()
        _, dataset = self.refresh()
        self.assertEqual(dataset["auditAvailability"], {"discovery": True, "pairs": False, "timing": False})
        self.assertIn('"pairs":[]', self.adapter.read_text())

    def test_discovery_selection_paths_must_equal_original_pair_paths(self):
        rows = [dict(discovery_row(mode), test_path="tests/test_wrong.py") for mode in MODES]
        write_csv(self.archive / "test_files.csv", rows)
        self.reseal()
        _, dataset = self.refresh()
        self.assertEqual(dataset["auditAvailability"], {"discovery": False, "pairs": True, "timing": True})
        self.assertIn('"discovery":[]', self.adapter.read_text())

    def test_zero_count_research_rules_do_not_require_excluded_rows(self):
        _, dataset = self.refresh()
        for row in dataset["rows"]:
            row["research_scope_rules"] = [{"path": "tests/absent", "excluded_files": 0}]
        rows = [discovery_row(mode) for mode in MODES]
        self.assertEqual(audit._validate_discovery(rows, dataset),
                         {("sample", mode, "tests/test_service.py") for mode in MODES})
        dataset["rows"][0]["research_scope_rules"][0]["excluded_files"] = 1
        with self.assertRaisesRegex(ValueError, "Research rule counts"):
            audit._validate_discovery(rows, dataset)

    def test_pair_summary_reconciliation_includes_snapshot_method(self):
        _, dataset = self.refresh()
        rows = [pair_row(mode) for mode in MODES]
        rows[0]["snapshot_module_results"] = []
        with self.assertRaisesRegex(ValueError, "Inconsistent assertion module paths"):
            audit._validate_pairs(rows, dataset)

    def test_baseline_pair_summary_validates_rule_and_pr_counts(self):
        _, dataset = self.refresh()
        dataset["completedMethods"] = ["assertion", "baseline"]
        for summary in dataset["rows"]:
            summary["rq1_name_baseline"] = test_web_data.WebDataTests.naming_baseline()
        rows = [dict(pair_row(mode), name_baseline={
            "module_path": "service.py", "link_status": "linked",
            "link_rule": "same_name", "timing": "Same", "pr": {"timing": "unavailable"},
        }) for mode in MODES]
        self.assertEqual(audit._validate_pairs(rows, dataset),
                         {("sample", mode, "tests/test_service.py") for mode in MODES})
        rows[0]["name_baseline"]["link_rule"] = "name_as_path"
        with self.assertRaisesRegex(ValueError, "Baseline rule_counts"):
            audit._validate_pairs(rows, dataset)
        rows[0]["name_baseline"].update(link_rule="same_name", pr={"timing": "after"})
        with self.assertRaisesRegex(ValueError, "Baseline pr"):
            audit._validate_pairs(rows, dataset)

    def test_schema2_baseline_code_evidence_is_validated_and_retained(self):
        _, dataset = self.refresh()
        dataset["completedMethods"] = ["assertion", "baseline"]
        for summary in dataset["rows"]:
            summary["rq1_name_baseline"] = test_web_data.WebDataTests.naming_baseline(2)
            summary["rq1_name_baseline"]["rule_counts"].update(same_name=0, similar_name=1)
        link = {
            "module_path": "service.py", "link_status": "linked",
            "link_rule": "similar_name", "timing": "Same", "pr": {"timing": "unavailable"},
            "imports_module": True, "parse_has_error": False,
            "former_name_status": "unmatched", "former_name_rule": None,
            "former_name_reason": "No name fit.", "former_name_candidates": [],
            "excluded_helper_paths": ["helpers.py"],
            "candidates": [{"module_path": "service.py", "calls": 3, "name_similarity": 0.75}],
        }
        rows = [dict(pair_row(mode), name_baseline=dict(link)) for mode in MODES]
        self.assertEqual(audit._validate_pairs(rows, dataset),
                         {("sample", mode, "tests/test_service.py") for mode in MODES})
        write_csv(self.archive / "pairs.csv", rows)
        self.assertEqual(audit._pairs_csv(self.archive / "pairs.csv"), rows)
        rows[0]["name_baseline"].pop("imports_module")
        with self.assertRaisesRegex(ValueError, "Missing schema-2"):
            audit._validate_pairs(rows, dataset)
        rows[0]["name_baseline"].update(imports_module=True, candidates=[])
        with self.assertRaisesRegex(ValueError, "fallback differs"):
            audit._validate_pairs(rows, dataset)

    def test_public_audit_pointer_cannot_reference_arbitrary_path(self):
        _, dataset = self.refresh()
        canonical = package_pages._without_audit(dataset)
        self.assertNotIn("auditSource", canonical)
        dataset["auditSource"] = "results/derived/secret.js"
        with self.assertRaisesRegex(ValueError, "Invalid private audit adapter metadata"):
            package_pages._without_audit(dataset)


if __name__ == "__main__":
    unittest.main()
