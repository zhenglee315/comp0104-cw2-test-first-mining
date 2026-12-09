"""Regression tests for the standard-library offline report exporter (no Git scans)."""

import csv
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
                    basis="origin", languages=None, pairs=False):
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
    (directory / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    index_path = data / "index.json"
    index = json.loads(index_path.read_text()) if index_path.exists() else {"schemaVersion": 1, "runs": []}
    new = {key: run[key] for key in ("runId", "createdAt", "completedAt", "targetBasis", "languages", "rq1Complete")}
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
    def naming_baseline():
        return {
            "schemaVersion": 1, "selected": 1, "linked": 1, "ambiguous": 0, "unmatched": 0,
            "unsupported": 0, "before": 0, "same": 1, "after": 0, "unclear": 0, "history_unresolved": 0,
            "rule_counts": {"same_name": 1, "test_init": 0, "name_as_path": 0, "drop_last_word": 0},
            "pr": {"before": 0, "same": 0, "after": 0, "unclear": 0, "unavailable": 1},
        }

    def test_naming_comparator_must_exist_for_configured_two_method_run(self):
        self.configure(["python"], name_baseline=True)
        self.summary("origin/python", languages=["python"])
        old = self.refresh()
        self.assertFalse(old["configured"]["ready"])
        self.assertTrue(old["configured"]["nameBaseline"])
        self.assertEqual(old["configured"]["repositories"], ["sample"])
        self.assertEqual(len(old["datasets"]), 1)
        def add(rows):
            for row in rows:
                row["rq1_name_baseline"] = json.dumps(self.naming_baseline())
        report = self.summary("origin/python", languages=["python"], modify=add)
        archive_fixture(self.wilson, "2026_12_09_v001", summary=report, languages=["python"])
        data = self.refresh()
        self.assertTrue(data["configured"]["ready"])
        selected = next(dataset for dataset in data["datasets"] if dataset["id"] == data["selectedId"])
        self.assertEqual(selected["rows"][0]["rq1_name_baseline"], self.naming_baseline())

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
                row["rq1_name_baseline"] = json.dumps(self.naming_baseline())
        report = self.summary("origin/python", languages=["python"], modify=add)
        folder = archive_fixture(self.wilson, "2026_12_09_v001", summary=report, languages=["python"])
        path = folder / "manifest.json"
        manifest = json.loads(path.read_text())
        manifest["metadata"]["nameBaseline"] = {"schemaVersion": 1, "enabled": True, "sourceFolders": ["src"]}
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
