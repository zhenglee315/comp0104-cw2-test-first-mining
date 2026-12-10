"""Separate Vic-derived charts share the exact archived selected-file counts."""
import copy
import csv
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest

import matplotlib
matplotlib.use("Agg")
from matplotlib import pyplot as plt

from COMMON.tools_json import JsonRunArchive
from Wilson.scripts.analysis_outputs import (
    FIGURE_OUTPUTS,
    _baseline_chart_counts,
    plot_baseline_matching_comparison,
    plot_baseline_timing_comparison,
    read_pairs_json_rows,
    write_pairs_csv,
    write_summary_csv,
)
from Wilson.web.export_baseline_figures import export_baseline_figures
from Wilson.web.update_data import _read_summary_rows


class BaselineFigureTest(unittest.TestCase):
    modes = ("included", "automatic", "manual")

    def summary(self):
        return {
            "rq1_status": "baseline_compared", "rq1_selected": 10, "rq1_target_basis": "snapshot",
            "rq1_name_baseline": {
                "schemaVersion": 1, "selected": 10,
                "linked": 5, "ambiguous": 2, "unmatched": 2, "unsupported": 1,
                "before": 1, "same": 2, "after": 1, "unclear": 0, "history_unresolved": 1,
                "rule_counts": {"same_name": 2, "test_init": 1, "name_as_path": 1, "drop_last_word": 1},
                "pr": {"before": 0, "same": 0, "after": 0, "unclear": 0, "unavailable": 2},
            },
        }

    def scan(self, candidates=12):
        return SimpleNamespace(
            statistics={"files": {"test_candidates": candidates, "other_parsed": 3,
                                  "parse_errors": 0, "incomplete_artifacts": 0}, "test_functions": candidates},
            patterns=(), languages=("python",), records=[], exclusion_report=None, revision="a" * 40,
        )

    def test_chart_accepts_measured_schema2_without_mixing_legacy_rule_counts(self):
        row = self.summary()
        baseline = row["rq1_name_baseline"]
        baseline["schemaVersion"] = 2
        baseline["rule_counts"].update(same_name=1, similar_name=1)
        self.assertEqual(_baseline_chart_counts(row, "repo", "automatic", timing=False),
                         {"Linked": 5, "Ambiguous": 2, "Unmatched": 2, "Unsupported": 1})
        self.assertEqual(_baseline_chart_counts(row, "repo", "automatic", timing=True),
                         {"Before": 1, "Same": 2, "After": 1, "Unclear": 0, "Unresolved": 6})
        results = {"repo": {mode: self.scan(12) for mode in self.modes}}
        figure = plot_baseline_matching_comparison(results, {"repo": {"automatic": row}}, None)
        self.addCleanup(plt.close, figure)
        self.assertIn("Vic Baseline (v2: name + code)", figure.axes[0].get_title())
        # Similar-name observations are not silently inserted into older runs.
        baseline["schemaVersion"] = 1
        with self.assertRaisesRegex(ValueError, "Inconsistent Name Baseline"):
            _baseline_chart_counts(row, "repo", "automatic", timing=False)

    def test_png_and_json_share_measured_counts_and_missing_rows(self):
        results = {"repo": dict.fromkeys(self.modes, self.scan())}
        included, manual = self.summary(), self.summary()
        manual["rq1_selected"] = 0
        manual["rq1_name_baseline"] = {
            key: 0 if key != "schemaVersion" and isinstance(value, int)
            else dict.fromkeys(value, 0) if isinstance(value, dict) else value
            for key, value in manual["rq1_name_baseline"].items()
        }
        # Saved CSV cells containing nested JSON are accepted as well as typed in-memory rows.
        included["rq1_name_baseline"] = json.dumps(included["rq1_name_baseline"])
        rq1 = {"repo": {"included": included, "manual": manual}}
        examples = [
            ("baseline_matching", plot_baseline_matching_comparison,
             {"Linked": 5, "Ambiguous": 2, "Unmatched": 2, "Unsupported": 1}),
            ("baseline_timing", plot_baseline_timing_comparison,
             {"Before": 1, "Same": 2, "After": 1, "Unclear": 0, "Unresolved": 6}),
        ]
        with TemporaryDirectory() as folder:
            for figure_id, plot, expected in examples:
                with self.subTest(figure_id=figure_id):
                    charts = {}
                    output = Path(folder) / FIGURE_OUTPUTS[figure_id][1]
                    figure = plot(results, rq1, output, {"repo": False}, charts=charts)
                    self.addCleanup(plt.close, figure)
                    self.assertEqual(output.read_bytes()[:8], b"\x89PNG\r\n\x1a\n")
                    payload = charts[figure_id]
                    self.assertEqual(payload["id"], figure_id)
                    self.assertEqual(payload["kind"], "stacked")
                    self.assertEqual(payload["targetBasis"], "snapshot")
                    self.assertEqual(payload["unit"], "files")
                    self.assertEqual(payload["categories"], list(expected))
                    rows = payload["rows"]
                    self.assertEqual([row["mode"] for row in rows], list(self.modes))
                    self.assertEqual([row["available"] for row in rows], [True, False, True])
                    self.assertEqual([row["total"] for row in rows], [10, None, 0])
                    self.assertEqual(rows[0]["values"], expected)
                    self.assertEqual(rows[1]["values"], dict.fromkeys(expected))
                    self.assertEqual(rows[2]["values"], dict.fromkeys(expected, 0))
                    self.assertFalse(rows[2]["manualConfigured"])
                    self.assertEqual(rows[0]["candidates"], 12)
                    ax, table = figure.axes
                    self.assertIn("Name Baseline (Vic)", ax.get_title())
                    self.assertEqual([text.get_text() for text in ax.legend_.get_texts()], list(expected))
                    self.assertEqual([layer[0].get_height() for layer in ax.containers], list(expected.values()))
                    self.assertEqual([layer[1].get_height() for layer in ax.containers], [0] * len(expected))
                    self.assertIn("N/A", [text.get_text() for text in ax.texts])
                    self.assertIn("Manual\n(unset)", [text.get_text() for text in table.get_xticklabels()])
                    self.assertIn("Heuristic links are not assertion-verified", figure._supxlabel.get_text().replace("\n", " "))
                    self.assertIn("Pinned Snapshot", figure._supxlabel.get_text())

    def test_inconsistent_selected_and_timing_counts_are_rejected(self):
        results = {"repo": dict.fromkeys(self.modes, self.scan())}
        for key, value in [("selected", 11), ("linked", 6), ("before", 2), ("unsupported", True),
                           ("history_unresolved", -1)]:
            with self.subTest(key=key):
                row = self.summary()
                row["rq1_name_baseline"][key] = value
                with self.assertRaisesRegex(ValueError, "Inconsistent Name Baseline counts"):
                    plot_baseline_timing_comparison(results, {"repo": {"included": row}})
        results["repo"]["included"] = self.scan(candidates=9)
        with self.assertRaisesRegex(ValueError, "More Name Baseline-selected files"):
            plot_baseline_matching_comparison(results, {"repo": {"included": self.summary()}})

    def test_baseline_only_csv_and_pair_fields_remain_missing_for_assertions(self):
        results = {"repo": dict.fromkeys(self.modes, self.scan())}
        active = {"repo": results["repo"]["included"]}
        rq1 = {"repo": {mode: copy.deepcopy(self.summary()) for mode in self.modes}}
        with TemporaryDirectory() as folder:
            summary = Path(folder) / "summary.csv"
            write_summary_csv(active, results, summary, rq1=rq1)
            with summary.open(newline="", encoding="utf-8") as stream:
                rows = list(csv.DictReader(stream))
            self.assertEqual(len(rows), 3)
            for row in rows:
                self.assertEqual(row["rq1_matched"], "")
                self.assertEqual(row["rq1_timing_by_match"], "")
                self.assertEqual(row["rq1_file_before"], "")
                self.assertEqual(json.loads(row["rq1_name_baseline"]), self.summary()["rq1_name_baseline"])
                self.assertEqual(row["rq1_scope_excluded_files"], "2")
            pairs = Path(folder) / "pairs.csv"
            link = {"link_status": "linked", "module_path": "module.py"}
            write_pairs_csv([{"repo": "repo", "mode": "included", "test_path": "test_module.py",
                              "snapshot_sha": "a" * 40, "target_basis": "snapshot",
                              "name_baseline": json.dumps(link)}], pairs)
            row, = read_pairs_json_rows(pairs)
            self.assertEqual(row["name_baseline"], link)
            self.assertIsNone(row["match_status"])
            self.assertIsNone(row["target_evidence_complete"])

    def test_derived_export_validates_archive_preserves_bytes_and_records_provenance(self):
        results = {"repo": dict.fromkeys(self.modes, self.scan())}
        active = {"repo": results["repo"]["included"]}
        rq1 = {"repo": {mode: copy.deepcopy(self.summary()) for mode in self.modes}}
        with TemporaryDirectory() as folder:
            wilson = Path(folder)
            summary = wilson / "summary.csv"
            write_summary_csv(active, results, summary, rq1=rq1)
            rows = _read_summary_rows(summary)
            catalog = {"targetBasis": "snapshot", "languages": ["python"], "rq1Complete": False,
                       "requestedMethods": ["baseline"], "completedMethods": ["baseline"]}
            archive_root = wilson / "web/data"
            archive = JsonRunArchive(archive_root).publish(
                payload={**catalog, "repositories": [{"repo": "repo", "sha": "a" * 40}],
                         "source": "summary.csv", "rows": rows, "figures": []},
                documents={"summary.json": rows}, files={"summary.csv": summary},
                catalog=catalog, metadata={"nameBaseline": {"enabled": True, "schemaVersion": 1}},
            )
            before = {path: path.read_bytes() for path in archive_root.rglob("*") if path.is_file()}
            output = export_baseline_figures(archive.name, wilson_dir=wilson)
            self.assertEqual(output, wilson.resolve() / "results/derived" / archive.name)
            self.assertEqual({path: path.read_bytes() for path in archive_root.rglob("*") if path.is_file()}, before)
            provenance = json.loads((output / "provenance.json").read_text())
            self.assertEqual(provenance["kind"], "derived-baseline-figures")
            self.assertEqual(provenance["sourceRunId"], archive.name)
            self.assertEqual(provenance["sourceSummarySha256"], sha256((archive / "summary.json").read_bytes()).hexdigest())
            self.assertEqual(len(provenance["artifacts"]), 4)
            for artifact in provenance["artifacts"]:
                path = output / artifact["path"]
                self.assertEqual(sha256(path.read_bytes()).hexdigest(), artifact["sha256"])
                if path.suffix == ".json":
                    chart = json.loads(path.read_text())
                    self.assertEqual(chart["sourceKind"], "summary-derived")
                    self.assertEqual(chart["sourceRunId"], archive.name)
            with self.assertRaises(FileExistsError):
                export_baseline_figures(archive.name, wilson_dir=wilson)
            # Changing an immutable source artifact must reject a new rendition,
            # not re-derive chart values from a modified file.
            (archive / "summary.json").write_text("[]")
            with self.assertRaisesRegex(ValueError, "Archive artifact.*differs from manifest"):
                export_baseline_figures(archive.name, wilson_dir=wilson)
