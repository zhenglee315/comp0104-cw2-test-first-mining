"""Regression tests for the standard-library offline report exporter (no Git scans)."""

import csv
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from Wilson.web import update_data


class WebDataTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.wilson = Path(temporary.name) / "Wilson"
        self.results = self.wilson / "results"
        (self.wilson / "scripts").mkdir(parents=True)

    def configure(self, languages=None, basis="origin"):
        (self.wilson / "scripts/main.py").write_text(
            f"analysis = RepositoryAnalysis(repo=['sample'], languages={languages!r}, target_basis={basis!r})\n"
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


if __name__ == "__main__":
    unittest.main()
