"""Regression tests for the standard-library offline report exporter (no Git scans)."""

import csv
import base64
import hashlib
import json
import os
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from Wilson.web import update_data


def archive_fixture(wilson, run_id, *, summary=None, complete=True, chart=True,
                    basis="origin", languages=None, pairs=False,
                    requested_methods=None, completed_methods=None, policy=None,
                    research_exclusions=None, discovery_settings=None):
    """Minimal independent on-disk archive fixture (no backend analysis)."""
    data = wilson / "web/data"
    directory = data / run_id
    directory.mkdir(parents=True)
    version = int(run_id.split("_v")[1])
    timestamp = f"2026-12-09T12:00:{version:02d}+00:00"
    rows = update_data._read_summary_rows(summary) if summary is not None else []
    repos = [{"repo": "sample", "sha": "a" * 40}]
    if summary is not None:
        shutil.copyfile(summary, directory / "summary.csv")
        (directory / "summary.json").write_text(json.dumps(rows), encoding="utf-8")
    figures = []
    if chart:
        chart_data = {"schemaVersion": 1, "id": "languages", "kind": "stacked", "unit": "files",
                      "categories": ["python", "other"], "selectedLanguages": languages,
                      "rows": [{"repo": "sample", "values": {"python": 3, "other": 2},
                                "total": 5, "available": True}]}
        (directory / "figures").mkdir()
        (directory / "figures/figure_0.json").write_text(json.dumps(chart_data), encoding="utf-8")
        (directory / "figures/figure_0.png").write_bytes(b"frozen historical figure")
        figures.append({"id": "languages", "src": "figures/figure_0.png",
                        "dataSource": "figures/figure_0.json", "data": chart_data})
    run = {"schemaVersion": 1, "runId": run_id, "createdAt": timestamp, "completedAt": timestamp,
           "targetBasis": basis, "languages": languages, "rq1Complete": complete, "repositories": repos,
           "source": "summary.csv" if summary else None, "rows": rows, "figures": figures}
    if requested_methods is not None:
        run.update(requestedMethods=requested_methods, completedMethods=completed_methods or [])
    if policy is not None:
        run["automaticScopePolicy"] = policy
    if research_exclusions is not None:
        run["researchExclusions"] = research_exclusions
    if pairs:
        (directory / "pairs.csv").write_text("test,module\nsecret_test,secret_module\n", encoding="utf-8")
        (directory / "pairs.json").write_text('[{"test":"secret_test","module":"secret_module"}]', encoding="utf-8")
        run["pairsSource"] = "pairs.csv"
    (directory / "run.json").write_text(json.dumps(run), encoding="utf-8")
    manifest = {"schemaVersion": 1, "runId": run_id, "createdAt": timestamp, "completedAt": timestamp,
                "run": "run.json", "metadata": {}, "artifacts": [
                    {"path": path.relative_to(directory).as_posix(), "size": path.stat().st_size,
                     "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
                    for path in sorted(directory.rglob("*")) if path.is_file()]}
    if requested_methods is not None:
        manifest["catalog"] = {key: run[key] for key in
                               ("targetBasis", "languages", "rq1Complete", "requestedMethods", "completedMethods")}
        if "baseline" in requested_methods:
            schema = next((row["rq1_name_baseline"]["schemaVersion"] for row in rows
                           if row.get("rq1_name_baseline")), 1)
            manifest["metadata"]["nameBaseline"] = {"schemaVersion": schema, "enabled": True,
                                                      "method": update_data.NAME_BASELINE_POLICIES[schema]}
    for key in ("automaticScopePolicy", "researchExclusions"):
        if key in run:
            manifest.setdefault("catalog", {name: run[name] for name in
                                            ("targetBasis", "languages", "rq1Complete")})[key] = run[key]
            manifest["metadata"][key] = run[key]
    if discovery_settings:
        manifest["metadata"].update(discovery_settings)
    (directory / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    index_path = data / "index.json"
    index = json.loads(index_path.read_text()) if index_path.exists() else {"schemaVersion": 1, "runs": []}
    new = {key: run[key] for key in ("runId", "createdAt", "completedAt", "targetBasis", "languages", "rq1Complete")}
    if requested_methods is not None:
        new.update(requestedMethods=run["requestedMethods"], completedMethods=run["completedMethods"])
    for key in ("automaticScopePolicy", "researchExclusions"):
        if key in run:
            new[key] = run[key]
    new.update(manifest=f"{run_id}/manifest.json", source=f"{run_id}/run.json")
    index["runs"].insert(0, new)
    index["latestId"] = run_id
    index_path.write_text(json.dumps(index), encoding="utf-8")
    return directory


class WebDataTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.wilson = Path(temporary.name) / "Wilson"
        self.results = self.wilson / "results"
        (self.wilson / "scripts").mkdir(parents=True)

    def configure(self, languages=None, basis="origin", name_baseline=False):
        (self.wilson / "scripts/main.py").write_text(
            f"analysis = RepositoryAnalysis(repo=['sample'], languages={languages!r}, target_basis={basis!r}, "
            f"name_baseline={name_baseline!r})\n"
            "raise AssertionError('Do not execute this analysis')\n", encoding="utf-8")

    def test_original_csv_download_is_byte_exact_for_archived_and_legacy_sources(self):
        self.configure()
        report = self.summary("origin")
        expected = report.read_bytes()
        legacy = self.refresh()["datasets"][0]["summaryCsv"]
        self.assertEqual(base64.b64decode(legacy["content"]), expected)
        self.assertEqual(legacy["sha256"], hashlib.sha256(expected).hexdigest())
        self.assertEqual(legacy["size"], len(expected))
        archived = archive_fixture(self.wilson, "2026_12_09_v001", summary=report)
        version = self.refresh()["datasets"][0]["summaryCsv"]
        self.assertEqual(base64.b64decode(version["content"]), (archived/"summary.csv").read_bytes())
        self.assertEqual(version, legacy)

    @staticmethod
    def row(mode, *, basis="origin", languages=None):
        single_timing = dict.fromkeys(update_data._SINGLE_TIMING, 0)
        file_timing = dict.fromkeys(update_data._FILE_TIMING, 0)
        pair_timing = dict.fromkeys(update_data._PAIR_TIMING, 0)
        single_timing["rq1_same"] = file_timing["rq1_file_same"] = pair_timing["rq1_pair_same"] = 1
        breakdown = {label: dict.fromkeys(("Before", "Same", "After", "Unclear", "Mixed", "Unresolved"), 0)
                     for label in ("Single", "Multiple", "Ambiguous", "Unmatched", "Review required")}
        breakdown["Single"]["Same"] = 1
        rq1 = {"rq1_status": "compared", "rq1_selected": 1, **dict.fromkeys(update_data._MATCH_FIELDS, 0),
               **single_timing, **file_timing, **pair_timing, "rq1_timing_by_match": json.dumps(breakdown)}
        rq1["rq1_matched"] = 1
        row = {"repo": "sample", "sha": "a" * 40, "mode": mode, "active": mode == "automatic",
               "total": 3, "test_candidates": 1, "other_parsed": 2, "parse_errors": 0,
               "incomplete_artifacts": 0, "test_functions": 1, "excluded_files": 0,
               "scope_rules": '[]', "scope_notes": '["notes"]', "pytest_unit_items": "",
               **rq1}
        if basis == "origin":
            row["rq1_target_basis"] = basis
            baseline = dict(rq1)
            baseline["rq1_timing_by_match"] = breakdown
            row["rq1_snapshot_baseline"] = json.dumps(baseline)
        # Legacy snapshot CSV omitted both basis and language fields.
        if languages is not None:
            row["languages"] = json.dumps(languages)
        return row

    def summary(self, folder, *, basis="origin", languages=None, modes=("included", "automatic", "manual"),
                modify=None, mtime=None):
        path = self.results / folder / "summary.csv"
        path.parent.mkdir(parents=True, exist_ok=True)
        rows = [self.row(mode, basis=basis, languages=languages) for mode in modes]
        if modify:
            modify(rows)
        with path.open("w", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=rows[0].keys())
            writer.writeheader()
            writer.writerows(rows)
        if mtime is not None:
            os.utime(path, (mtime, mtime))
        return path

    def refresh(self, *args, **kwargs):
        data = update_data.refresh_report(*args, wilson_dir=self.wilson, **kwargs)
        generated = self.wilson / "web/data.js"
        text = generated.read_text(encoding="utf-8")
        self.assertTrue(text.startswith("window.RQ1_DATA = ") and text.endswith(";\n"))
        self.assertEqual(json.loads(text[len("window.RQ1_DATA = "):-2]), data)
        return data

    def test_configured_cohort_is_preferred_and_nested_values_are_typed(self):
        self.configure()
        self.summary("origin", mtime=10)
        self.summary("", basis="snapshot", mtime=20)
        data = self.refresh()
        self.assertTrue(data["configured"]["ready"])
        self.assertEqual(data["selectedId"], "origin")
        self.assertEqual([d["id"] for d in data["datasets"]], ["legacy-root", "origin"])
        selected = data["datasets"][1]
        row = selected["rows"][0]
        self.assertEqual(row["total"], 3)
        self.assertIs(row["active"], False)
        self.assertIsNone(row["pytest_unit_items"])
        self.assertEqual(row["rq1_timing_by_match"]["Single"]["Same"], 1)
        self.assertEqual(row["rq1_snapshot_baseline"]["rq1_file_same"], 1)
        self.assertEqual(data["datasets"][0]["targetBasis"], "snapshot")
        self.assertIsNone(data["datasets"][0]["languages"])

    def test_pending_configured_language_figure_is_not_a_complete_dataset(self):
        self.configure(["python"])
        self.summary("origin", mtime=10)
        self.summary("", basis="snapshot", mtime=20)
        incomplete = self.summary("origin/python", languages=["python"], modes=("included",))
        (incomplete.parent / "repository_language_composition.png").write_bytes(b"figure zero")
        (incomplete.parent / "rq1_timing_by_exclusion_mode.png").write_bytes(b"stale timing figure")
        data = self.refresh()
        config = data["configured"]
        self.assertEqual(config["expectedSummary"], "results/origin/python/summary.csv")
        self.assertEqual(config["languages"], ["python"])
        self.assertFalse(config["ready"])
        self.assertEqual(data["selectedId"], "legacy-root")
        self.assertNotIn("origin/python", {d["id"] for d in data["datasets"]})
        self.assertEqual([f["id"] for f in config["figures"] if f["available"]], ["languages"])
        self.assertTrue(data["ignoredReports"])

    def test_configured_partial_census_uses_archived_json_not_legacy_png(self):
        self.configure(["python"])
        self.summary("origin", mtime=10)
        pending = self.results / "origin/python"
        pending.mkdir()
        (pending / "repository_language_composition.png").write_bytes(b"unversioned legacy PNG")
        archive_fixture(self.wilson, "2026_12_09_v001", complete=False, languages=["python"])

        data = self.refresh()
        config = data["configured"]
        self.assertFalse(config["ready"])
        self.assertEqual(config["partialRunId"], "2026_12_09_v001")
        self.assertEqual(data["selectedId"], "origin")
        self.assertFalse(data["partialRuns"][0]["rq1Complete"])
        self.assertEqual(config["figures"], data["partialRuns"][0]["figures"])
        language, *unmeasured = config["figures"]
        self.assertEqual(language["dataSource"], "web/data/2026_12_09_v001/figures/figure_0.json")
        self.assertEqual(language["sourceKind"], "run-exported")
        self.assertEqual(language["data"]["selectedLanguages"], ["python"])
        self.assertTrue(all("data" not in f for f in unmeasured))

    @staticmethod
    def naming_baseline(schema=1):
        return {
            "schemaVersion": schema, "selected": 1, "linked": 1, "ambiguous": 0, "unmatched": 0,
            "unsupported": 0, "before": 0, "same": 1, "after": 0, "unclear": 0, "history_unresolved": 0,
            "rule_counts": {"same_name": 1, "test_init": 0, "name_as_path": 0, "drop_last_word": 0,
                            **({"similar_name": 0} if schema == 2 else {})},
            "pr": {"before": 0, "same": 0, "after": 0, "unclear": 0, "unavailable": 1},
        }

    @classmethod
    def baseline_only_rows(cls, rows, schema=1):
        for row in rows:
            for field in (*update_data._MATCH_FIELDS, *update_data._SINGLE_TIMING,
                          *update_data._FILE_TIMING, *update_data._PAIR_TIMING,
                          "rq1_timing_by_match", "rq1_snapshot_baseline"):
                if field in row:
                    row[field] = ""
            row.update(rq1_status="baseline_compared", rq1_target_basis="snapshot",
                       rq1_name_baseline=json.dumps(cls.naming_baseline(schema)))

    def test_baseline_only_completed_method_preserves_assertion_fallback(self):
        (self.wilson / "scripts/main.py").write_text(
            "analysis = RepositoryAnalysis(repo=['sample'], languages=['python'], methods=['baseline'], target_basis='origin')\n")
        self.summary("origin")
        report = self.summary("baseline/python", basis="snapshot", languages=["python"],
                              modify=lambda rows: self.baseline_only_rows(rows, schema=2))
        archive_fixture(self.wilson, "2026_12_09_v001", summary=report, complete=False, basis="snapshot",
                        languages=["python"], requested_methods=["baseline"], completed_methods=["baseline"])
        data = self.refresh()
        config = data["configured"]
        self.assertTrue(config["methodReady"])
        self.assertTrue(config["baselineOnly"])
        self.assertFalse(config["ready"])
        self.assertEqual(config["methodRunId"], "2026_12_09_v001")
        self.assertEqual(config["expectedSummary"], "results/baseline/python/summary.csv")
        self.assertEqual(config["targetBasis"], "snapshot")
        self.assertEqual(data["selectedId"], "origin")
        self.assertEqual(data["latestRunCompletedMethods"], ["baseline"])
        run = data["partialRuns"][0]
        self.assertEqual(run["status"], "baseline-complete")
        self.assertEqual(run["completedMethods"], ["baseline"])
        self.assertIsNone(run["rows"][0]["rq1_matched"])
        self.assertEqual(data["duplicatedLegacyReports"], [
            {"source": "results/baseline/python/summary.csv", "runId": run["id"]}])
        figs = {f["id"]: f for f in run["figures"]}
        self.assertNotIn("data", figs["rq1_matching"])
        self.assertEqual(figs["baseline_matching"]["data"]["rows"][0]["values"]["Linked"], 1)
        self.assertEqual(figs["baseline_timing"]["data"]["rows"][0]["values"]["Same"], 1)
        self.assertFalse(figs["baseline_matching"]["available"])  # derived, no invented original PNG

    def test_baseline_only_cannot_claim_unmeasured_assertion_counts(self):
        def bad(rows):
            self.baseline_only_rows(rows)
            rows[0]["rq1_matched"] = 0
        self.configure(["python"], basis="snapshot")
        invalid = self.summary("baseline/python", basis="snapshot", languages=["python"], modify=bad)
        with self.assertRaisesRegex(ValueError, "Inconsistent|inconsistent"):
            update_data._read_summary(invalid)

    def test_explicit_assertion_only_has_separate_output_directory(self):
        (self.wilson / "scripts/main.py").write_text(
            "analysis = RepositoryAnalysis(repo=['sample'], languages=['python'], methods=['assertion'], target_basis='origin')\n")
        self.summary("assertion/origin/python", languages=["python"])
        data = self.refresh()
        self.assertEqual(data["configured"]["expectedSummary"], "results/assertion/origin/python/summary.csv")
        self.assertTrue(data["configured"]["ready"])
        self.assertEqual(data["configured"]["requestedMethods"], ["assertion"])

    def test_naming_comparator_must_exist_for_configured_two_method_run(self):
        self.configure(["python"], name_baseline=True)
        self.summary("origin/python", languages=["python"])
        old = self.refresh()
        self.assertFalse(old["configured"]["ready"])
        self.assertTrue(old["configured"]["nameBaseline"])
        self.assertEqual(old["configured"]["repositories"], ["sample"])
        self.assertEqual(len(old["datasets"]), 1)
        def add(rows, schema):
            for row in rows:
                row["rq1_name_baseline"] = json.dumps(self.naming_baseline(schema))
        report = self.summary("origin/python", languages=["python"], modify=lambda rows: add(rows, 1))
        archive_fixture(self.wilson, "2026_12_09_v001", summary=report, languages=["python"])
        historical = self.refresh()
        self.assertFalse(historical["configured"]["ready"])
        archived = next(d for d in historical["datasets"] if d.get("archive"))
        self.assertEqual(archived["nameBaselineSchemaVersion"], 1)
        self.assertEqual(archived["nameBaselinePolicy"], "vic-naming-adapted")
        self.assertNotIn("similar_name", archived["rows"][0]["rq1_name_baseline"]["rule_counts"])
        report = self.summary("origin/python", languages=["python"], modify=lambda rows: add(rows, 2))
        archive_fixture(self.wilson, "2026_12_09_v002", summary=report, languages=["python"],
                        requested_methods=["assertion", "baseline"], completed_methods=["assertion", "baseline"])
        data = self.refresh()
        self.assertTrue(data["configured"]["ready"])
        self.assertEqual(data["configured"]["nameBaselineSchemaVersion"], 2)
        selected = next(dataset for dataset in data["datasets"] if dataset["id"] == data["selectedId"])
        self.assertEqual(selected["nameBaselineSchemaVersion"], 2)
        self.assertEqual(selected["nameBaselinePolicy"], "vic-name-code-v2")
        self.assertEqual(selected["rows"][0]["rq1_name_baseline"], self.naming_baseline(2))

    def test_measured_baseline_schema_cannot_be_relabelled(self):
        def add(rows):
            for row in rows:
                row["rq1_name_baseline"] = json.dumps(self.naming_baseline(2))
        report = self.summary("origin", modify=add)
        folder = archive_fixture(self.wilson, "2026_12_09_v001", summary=report,
                                 requested_methods=["assertion", "baseline"], completed_methods=["assertion", "baseline"])
        entry = json.loads((folder.parent / "index.json").read_text())["runs"][0]
        path = folder / "manifest.json"
        manifest = json.loads(path.read_text())
        manifest["metadata"]["nameBaseline"].update(schemaVersion=1, method="vic-naming-adapted")
        path.write_text(json.dumps(manifest))
        with self.assertRaisesRegex(ValueError, "archive schema differs"):
            update_data._archive_run(self.wilson.resolve(), entry)

    def test_summary_cannot_mix_baseline_schemas_or_invent_rule_counts(self):
        def add(rows):
            for row in rows:
                row["rq1_name_baseline"] = json.dumps(self.naming_baseline(2))
            rows[-1]["rq1_name_baseline"] = json.dumps(self.naming_baseline(1))
        report = self.summary("origin", modify=add)
        with self.assertRaisesRegex(ValueError, "Mixed naming Baseline schema"):
            update_data._read_summary(report)
        row = {"rq1_selected": 1, "rq1_name_baseline": self.naming_baseline(2)}
        row["rq1_name_baseline"]["rule_counts"].pop("similar_name")
        self.assertFalse(update_data._validate_name_baseline(row))

    def test_airflow_old_scope_is_historical_not_current(self):
        (self.wilson / "scripts/main.py").write_text(
            "analysis = RepositoryAnalysis(repo=['apache-airflow'], languages=['python'], "
            "methods=['assertion'], target_basis='origin')\n")
        report = self.summary("assertion/origin/python", languages=["python"],
                              modify=lambda rows: [row.update(repo="apache-airflow") for row in rows])
        data = self.refresh()
        self.assertFalse(data["configured"]["ready"])
        self.assertEqual(data["configured"]["automaticScopePolicy"], update_data.AUTOMATIC_SCOPE_POLICY)
        self.assertEqual(len(data["datasets"]), 1)
        self.assertEqual(data["datasets"][0]["rows"][0]["repo"], "apache-airflow")
        self.assertNotIn("automaticScopePolicy", data["datasets"][0])

    def test_current_scope_reconciles_saved_settings_and_historical_policy(self):
        rule = {"path": "dev/tests", "kind": "folder", "reason": "developer_tooling"}
        planned = {"sample": [rule]}
        main = self.wilson / "scripts/main.py"
        main.write_text(
            "analysis = RepositoryAnalysis(repo=['sample'], target_basis='origin', "
            "methods=['assertion'], test_folders={'sample':['tests','dev/tests']}, "
            "patterns={'sample':['test_*.py']}, research_exclusions=" + repr(planned) + ")\n"
            "analysis.run(manual_exclude_folders={'sample':['tests/integration']})\n", encoding="utf-8")
        historical = self.summary("older")
        archive_fixture(self.wilson, "2026_12_09_v001", summary=historical, policy="airflow-breeze-v1")
        data = self.refresh()
        self.assertFalse(data["configured"]["methodReady"])
        self.assertEqual(data["configured"]["researchExclusions"], planned)
        self.assertEqual(data["configured"]["patterns"], {"sample": ["test_*.py"]})
        self.assertEqual(data["configured"]["testFolders"], {"sample": ["tests", "dev/tests"]})
        self.assertEqual(data["configured"]["manualExcludeFolders"], {"sample": ["tests/integration"]})
        old = data["datasets"][0]
        self.assertEqual(old["automaticScopePolicy"], "airflow-breeze-v1")
        self.assertNotIn("researchExclusions", old)
        self.assertNotIn("testFolders", old)

        def measured(rows):
            for row in rows:
                row.update(test_candidates=2, other_parsed=1, rq1_scope_excluded_files=1,
                           research_scope_excluded_files=1,
                           research_scope_rules=json.dumps([{**rule, "excluded_files": 1}]),
                           patterns=json.dumps(["test_*.py"]),
                           test_folders=json.dumps(["tests", "dev/tests"]),
                           both_detectors=2, tree_sitter_only=0, pattern_only=0)
        current = self.summary("current", modify=measured)
        # Even with identical settings, a v2 archive did not evaluate the
        # new tox/CI runner ignores. Preserve it, but do not mark v3 ready.
        discovery_settings = {"repositories": [{"repo": "sample", "sha": "a" * 40,
                                                "patterns": ["test_*.py"],
                                                "testFolders": ["tests", "dev/tests"]}],
                              "manualExcludeFolders": {"sample": ["tests/integration"]},
                              "manualConfigured": {"sample": True}}
        archive_fixture(self.wilson, "2026_12_09_v002", summary=current,
                        policy="airflow-breeze-pytest-v2", research_exclusions=planned,
                        discovery_settings=discovery_settings)
        old_v2 = self.refresh()
        self.assertFalse(old_v2["configured"]["methodReady"])
        self.assertTrue(any(item["id"] == "2026_12_09_v002"
                            and item["automaticScopePolicy"] == "airflow-breeze-pytest-v2"
                            for item in old_v2["datasets"]))
        directory = archive_fixture(
            self.wilson, "2026_12_09_v003", summary=current,
            policy=update_data.AUTOMATIC_SCOPE_POLICY, research_exclusions=planned,
            discovery_settings={"repositories": [{"repo": "sample", "sha": "a" * 40,
                                                     "patterns": ["test_*.py"],
                                                     "testFolders": ["tests", "dev/tests"]}],
                                "manualExcludeFolders": {"sample": ["tests/integration"]},
                                "manualConfigured": {"sample": True}})
        data = self.refresh()
        self.assertTrue(data["configured"]["methodReady"])
        dataset = data["datasets"][0]
        self.assertEqual(dataset["id"], "2026_12_09_v003")
        self.assertEqual(dataset["researchExclusions"], planned)
        self.assertEqual(dataset["rows"][0]["research_scope_rules"], [{**rule, "excluded_files": 1}])
        self.assertEqual(dataset["testFolders"], data["configured"]["testFolders"])
        self.assertEqual(dataset["manualExcludeFolders"], data["configured"]["manualExcludeFolders"])
        main.write_text(main.read_text().replace("dev/tests', 'kind'", "dev/other', 'kind'"))
        self.assertFalse(self.refresh()["configured"]["ready"])
        # Tampering only with un-hashed manifest metadata must not silently
        # revise this run's evidence, even when the underlying artifacts match.
        manifest_path = directory / "manifest.json"
        manifest = json.loads(manifest_path.read_text())
        manifest["metadata"]["researchExclusions"] = {"sample": []}
        manifest_path.write_text(json.dumps(manifest))
        data = self.refresh()
        self.assertNotIn("2026_12_09_v003", [item["id"] for item in data["datasets"]])
        self.assertTrue(any("Research exclusion settings differ" in item["reason"]
                            for item in data["ignoredReports"]))

    def test_research_scope_counts_cannot_exceed_the_selected_partition(self):
        rule = {"path": "tests", "kind": "folder", "reason": "fixture_only", "excluded_files": 2}
        report = self.summary("invalid", modify=lambda rows: [row.update(
            research_scope_excluded_files=2, research_scope_rules=json.dumps([rule]),
            rq1_scope_excluded_files=0) for row in rows])
        with self.assertRaisesRegex(ValueError, "Research scope exclusions"):
            update_data._read_summary(report)

    def test_mutable_legacy_pair_file_does_not_claim_same_run_detail(self):
        self.configure()
        report = self.summary("origin")
        (report.parent / "pairs.csv").write_text("test_path\nprivate_test.py\n")
        self.assertNotIn("pairsSource", self.refresh()["datasets"][0])

    def test_name_baseline_rejects_inconsistent_denominators_and_partial_modes(self):
        self.configure(["python"], name_baseline=True)
        for variant in ("selected", "rule_counts", "timing", "pr", "missing_mode"):
            with self.subTest(variant=variant):
                def add(rows):
                    for row in rows:
                        row["rq1_name_baseline"] = json.dumps(self.naming_baseline())
                    bad = self.naming_baseline()
                    if variant == "selected": bad["selected"] = 2
                    elif variant == "rule_counts": bad["rule_counts"]["same_name"] = 0
                    elif variant == "timing": bad["same"] = 0
                    elif variant == "pr": bad["pr"]["before"] = 1
                    rows[-1]["rq1_name_baseline"] = "" if variant == "missing_mode" else json.dumps(bad)
                self.summary("origin/python", languages=["python"], modify=add)
                data = self.refresh()
                self.assertFalse(data["configured"]["ready"])
                self.assertFalse(data["datasets"])
                self.assertTrue(data["ignoredReports"])

    def test_configured_baseline_layout_requires_matching_archived_metadata(self):
        def config(source_root):
            (self.wilson / "scripts/main.py").write_text(
                "analysis = RepositoryAnalysis(repo=['sample'], languages=['python'], target_basis='origin', "
                f"name_baseline=True, name_baseline_source_folders=[{source_root!r}])\n")
        config("src")
        def add(rows):
            for row in rows:
                row["rq1_name_baseline"] = json.dumps(self.naming_baseline(2))
        report = self.summary("origin/python", languages=["python"], modify=add)
        folder = archive_fixture(self.wilson, "2026_12_09_v001", summary=report, languages=["python"])
        path = folder / "manifest.json"
        manifest = json.loads(path.read_text())
        manifest["metadata"]["nameBaseline"] = {"schemaVersion": 2, "method": "vic-name-code-v2", "enabled": True, "sourceFolders": ["src"]}
        path.write_text(json.dumps(manifest))
        self.assertTrue(self.refresh()["configured"]["ready"])
        config("library")
        data = self.refresh()
        self.assertFalse(data["configured"]["ready"])
        self.assertEqual(data["datasets"][0]["nameBaselineSettings"]["sourceFolders"], ["src"])

    def test_complete_configured_language_cohort_uses_own_figures_and_digest(self):
        self.configure(["python"])
        origin = self.summary("origin", mtime=20)
        python_summary = self.summary("origin/python", languages=["python"], mtime=10)
        (origin.parent / "test_file_counts.png").write_bytes(b"other cohort image")
        chart = python_summary.parent / "repository_language_composition.png"
        chart.write_bytes(b"Python scope chart")
        data = self.refresh()
        selected = next(d for d in data["datasets"] if d["id"] == data["selectedId"])
        self.assertTrue(data["configured"]["ready"])
        self.assertEqual(selected["id"], "origin/python")
        self.assertEqual(selected["languages"], ["python"])
        figures = {f["id"]: f for f in selected["figures"]}
        self.assertFalse(figures["files"]["available"])
        self.assertTrue(figures["languages"]["available"])
        self.assertEqual(figures["languages"]["src"], "results/origin/python/repository_language_composition.png")
        self.assertEqual(self.refresh()["digest"], data["digest"])
        chart.write_bytes(b"updated scope chart")
        self.assertNotEqual(self.refresh()["digest"], data["digest"])

    def test_corrupt_counts_pins_or_scope_are_excluded(self):
        self.configure(["python"])
        self.summary("origin/python", languages=["java"])
        self.summary("archive-a", modify=lambda rows: rows[1].update(sha="b" * 40))
        self.summary("archive-b", modify=lambda rows: rows[1].update(rq1_matched=""))
        self.summary("archive-c", modify=lambda rows: rows[1].update(scope_rules="[NaN]"))
        data = self.refresh()
        self.assertFalse(data["configured"]["ready"])
        self.assertEqual(data["datasets"], [])
        self.assertIsNone(data["selectedId"])
        self.assertEqual(len(data["ignoredReports"]), 4)

    def test_replaced_summary_does_not_reuse_older_figures(self):
        self.configure()
        summary = self.summary("origin", mtime=20)
        chart = summary.parent / "test_file_counts.png"
        chart.write_bytes(b"old run")
        os.utime(chart, (10, 10))
        result = self.refresh()["datasets"][0]
        figures = {f["id"]: f for f in result["figures"]}
        self.assertFalse(figures["files"]["available"])
        self.assertTrue(figures["files"]["stale"])
        os.utime(chart, (30, 30))
        result = self.refresh()["datasets"][0]
        self.assertTrue(next(f for f in result["figures"] if f["id"] == "files")["available"])

    def test_explicit_preference_and_atomic_write(self):
        self.configure()
        self.summary("origin", mtime=20)
        alternative = self.summary("", basis="snapshot", mtime=10)
        data = self.refresh(alternative.parent)
        self.assertEqual(data["selectedId"], "legacy-root")
        previous = (self.wilson / "web/data.js").read_bytes()
        with patch.object(Path, "replace", side_effect=OSError("disk failure")), self.assertRaises(OSError):
            update_data.refresh_report(wilson_dir=self.wilson)
        self.assertEqual((self.wilson / "web/data.js").read_bytes(), previous)
        self.assertFalse(list((self.wilson / "web").glob(".data.*.tmp")))

    def test_archives_are_immutable_version_choices_and_partial_runs_are_not_rq1_results(self):
        self.configure()
        old = self.summary("origin")
        v1 = archive_fixture(self.wilson, "2026_12_09_v001", summary=old)
        self.summary("origin", modify=lambda rows: [row.update(test_functions=2) for row in rows])
        v2 = archive_fixture(self.wilson, "2026_12_09_v002", summary=old)
        archive_fixture(self.wilson, "2026_12_09_v003", complete=False)
        data = self.refresh()
        self.assertEqual(data["selectedId"], "2026_12_09_v002")
        self.assertEqual([dataset["id"] for dataset in data["datasets"]],
                         ["2026_12_09_v002", "2026_12_09_v001"])
        self.assertEqual(data["latestRunId"], "2026_12_09_v003")
        self.assertFalse(data["latestRunComplete"])
        self.assertEqual(data["partialRuns"][0]["rows"], [])
        self.assertFalse(data["partialRuns"][0]["rq1Complete"])
        self.assertEqual(data["datasets"][1]["rows"][0]["test_functions"], 1)
        self.assertEqual(data["datasets"][0]["rows"][0]["test_functions"], 2)
        self.assertEqual(data["datasets"][0]["figures"][0]["data"]["rows"][0]["total"], 5)
        self.assertEqual(data["datasets"][0]["figures"][0]["sourceKind"], "run-exported")
        self.assertEqual(data["duplicatedLegacyReports"], [{"source": "results/origin/summary.csv",
                                                            "runId": "2026_12_09_v002"}])
        self.assertEqual(data["datasets"][0]["source"], "web/data/2026_12_09_v002/summary.csv")
        os.utime(v1 / "manifest.json", (90, 90))
        os.utime(v2 / "summary.csv", (1, 1))
        self.assertEqual(self.refresh()["digest"], data["digest"])

    def test_bad_archive_hash_does_not_replace_a_good_run(self):
        self.configure()
        source = self.summary("origin")
        archive_fixture(self.wilson, "2026_12_09_v001", summary=source)
        corrupt = archive_fixture(self.wilson, "2026_12_09_v002", summary=source)
        # Same byte length still fails cryptographic verification.
        png = corrupt / "figures/figure_0.png"
        png.write_bytes(b"x" * png.stat().st_size)
        data = self.refresh()
        self.assertEqual(data["selectedId"], "2026_12_09_v001")
        self.assertIn("hash differs", data["ignoredReports"][0]["reason"])
        with self.assertRaisesRegex(ValueError, "hash differs"):
            update_data._archives(self.wilson, strict=True)

    def test_partial_discovery_summary_keeps_typed_counts_and_missing_rq1(self):
        self.configure()
        source = self.summary("origin", modify=lambda rows: [row.clear() or row.update(
            {"repo": "sample", "sha": "a" * 40, "mode": mode, "total": 3}) for row, mode in
            zip(rows, ("included", "automatic", "manual"))])
        archive_fixture(self.wilson, "2026_12_09_v001", summary=source, complete=False)
        data = self.refresh()
        self.assertEqual(data["datasets"], [])
        self.assertIsNone(data["selectedId"])
        self.assertEqual(data["partialRuns"][0]["rows"][0]["total"], 3)
        self.assertNotIn("rq1_selected", data["partialRuns"][0]["rows"][0])

    def test_legacy_charts_derive_only_available_counts_and_validate_census_pins(self):
        self.configure()
        self.summary("origin")
        data = self.refresh()
        figures = {f["id"]: f for f in data["datasets"][0]["figures"]}
        self.assertNotIn("data", figures["languages"])
        self.assertEqual(figures["files"]["data"]["rows"][0]["values"]["test_candidates"], 1)
        self.assertEqual(figures["rq1_timing"]["data"]["kind"], "matrix")
        self.assertEqual(figures["rq1_timing"]["data"]["rows"][0]["values"]["Same"], 1)
        sidecar = self.wilson / "web/data/legacy_census.json"
        sidecar.parent.mkdir(parents=True)
        census = {"schemaVersion": 1, "datasets": {"origin": {
            "repositories": [{"repo": "sample", "sha": "b" * 40}],
            "data": {"kind": "stacked", "categories": ["python", "other"], "selectedLanguages": None,
                     "rows": [{"repo": "sample", "values": {"python": 3, "other": 2}, "total": 5}]}}}}
        sidecar.write_text(json.dumps(census), encoding="utf-8")
        self.assertNotIn("data", self.refresh()["datasets"][0]["figures"][0])
        census["datasets"]["origin"]["repositories"][0]["sha"] = "a" * 40
        sidecar.write_text(json.dumps(census), encoding="utf-8")
        figure = self.refresh()["datasets"][0]["figures"][0]
        self.assertEqual(figure["sourceKind"], "pinned-tree-derived")
        self.assertEqual(figure["data"]["rows"][0]["total"], 5)


if __name__ == "__main__":
    unittest.main()
