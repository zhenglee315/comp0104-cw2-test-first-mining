"""Count selected test files and verified module links independently."""

import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from COMMON.tools_repo import RepoTestAnalysis


class FileTimingTest(unittest.TestCase):
    def test_git_evidence_and_incomplete_counts_use_retained_methods_once_per_file(self):
        path = "test_reader.py"
        modes = {"included": {path: ()}, "automatic": {path: ("test_missing", "test_partial")},
                 "manual": {path: ("test_observed", "test_missing")},
                 "missing_only": {path: ("test_observed", "test_partial")}}

        def annotate(assertions, *args, **kwargs):
            methods = assertions[path]
            for row in methods["test_observed"]:
                row.update(git_reference_commit=birth, git_diffs_inspected=1)
            for row in methods["test_missing"]:
                row["git_detail_status"] = "Git history unavailable"
            for row in methods["test_partial"]:
                row["git_diffs_unavailable"] = 2

        with tempfile.TemporaryDirectory() as folder:
            repo = Path(folder)
            (repo / "reader.py").write_text("def read(): return True\n")
            (repo / path).write_text("from reader import read\n" + "".join(
                f"def {method}():\n    assert read()\n    assert read()\n"
                for method in ("test_observed", "test_missing", "test_partial")))
            git = ["git", "-C", folder, "-c", "user.name=Research test", "-c", "user.email=test@example.invalid",
                   "-c", "commit.gpgsign=false"]
            for args in (["init", "-q"], ["add", "."], ["commit", "-qm", "Add test and module"]):
                subprocess.run([*git, *args], check=True, capture_output=True)
            birth = subprocess.check_output([*git, "rev-parse", "HEAD"], text=True).strip()
            with patch("COMMON.rq1_git_detail.GitDetailEvidence.enrich", side_effect=annotate):
                summary, details = RepoTestAnalysis.compare_modes("example", repo, "HEAD", modes, include_pairs=True)

        counts = {mode: (row["rq1_git_evidence_files"], row["rq1_git_incomplete_files"])
                  for mode, row in summary.items()}
        self.assertEqual(counts, {"included": (1, 1), "automatic": (1, 0),
                                  "manual": (0, 1), "missing_only": (0, 1)})
        for row in details:
            with self.subTest(mode=row["mode"]):
                edge, = json.loads(row["module_results"])
                retained = row["mode"] in {"included", "automatic"}
                self.assertEqual(edge["reference_commits"], [birth] if retained else [])
                self.assertEqual(edge["first_verified_reference_commit"], birth if retained else "")
                self.assertEqual(edge["timing"], "Same")

    def test_multiple_targets_partial_evidence_and_mode_filters(self):
        with tempfile.TemporaryDirectory() as folder:
            repo = Path(folder)

            def git(*args):
                subprocess.run(["git", "-C", folder, *args], check=True, capture_output=True)

            def commit(message):
                git("add", ".")
                git("commit", "-qm", message)

            git("init", "-q")
            git("config", "user.name", "Research test")
            git("config", "user.email", "test@example.invalid")
            git("config", "commit.gpgsign", "false")
            for name in ("early", "other"):
                (repo / f"{name}.py").write_text("def read(): return True\n")
            commit("Introduce the two older modules")
            mixed = "test_combined.py"
            after = "test_older_modules.py"
            (repo / mixed).write_text(
                "import early, late\n"
                "def test_old():\n    assert early.read()\n    assert early.read()\n"
                "def test_new():\n    assert late.read()\n"
                "def test_unknown(resource):\n    assert resource.is_ready()\n")
            (repo / after).write_text(
                "import early, other\ndef test_both():\n    assert early.read()\n    assert other.read()\n")
            commit("Introduce tests")
            (repo / "late.py").write_text("def read(): return True\n")
            commit("Introduce the later module")
            modes = {"included": {mixed: (), after: ()},
                     "automatic": {mixed: ("test_old",)},
                     "manual": {mixed: ("test_unknown", "test_new")}, "empty": {}}
            summary, details = RepoTestAnalysis.compare_modes("example", repo, "HEAD", modes,
                                                             include_pairs=True, include_timing=False)
            with patch("COMMON.tools_repo.RepoControl.trace_files", side_effect=AssertionError("Timing was disabled")):
                matching_only, no_details = RepoTestAnalysis.compare_modes("example", repo, "HEAD", modes,
                                                                          include_timing=False)

        self.assertEqual(no_details, [])
        self.assertEqual(matching_only["included"]["rq1_status"], "matched_only")
        self.assertEqual(matching_only["included"]["rq1_multiple_modules"], 2)
        self.assertTrue(all(matching_only["included"][key] is None for key in RepoTestAnalysis.TIMING_FIELDS))
        self.assertEqual(len(details), 4)
        rows = {(row["mode"], row["test_path"]): row for row in details}
        mixed_row = rows["included", mixed]
        self.assertEqual(mixed_row["file_timing"], "Mixed")
        self.assertFalse(mixed_row["target_evidence_complete"])
        self.assertEqual(mixed_row["timing"], "")  # legacy single-module field
        modules = json.loads(mixed_row["module_results"])
        self.assertEqual([(m["module_path"], m["timing"]) for m in modules],
                         [("early.py", "After"), ("late.py", "Before")])
        self.assertTrue(all(len(m["module_add_commit"]) == 40 for m in modules))
        self.assertEqual(rows["included", after]["file_timing"], "After")
        self.assertEqual(rows["automatic", mixed]["file_timing"], "Unresolved")
        self.assertEqual(rows["automatic", mixed]["match_status"], "Review required")
        self.assertEqual(rows["manual", mixed]["file_timing"], "After")
        self.assertTrue(rows["manual", mixed]["target_evidence_complete"])
        self.assertEqual(summary["included"]["rq1_file_mixed"], 1)
        self.assertEqual(summary["included"]["rq1_file_after"], 1)
        self.assertEqual(summary["included"]["rq1_multiple_modules"], 2)
        self.assertEqual(summary["included"]["rq1_pair_after"], 3)
        self.assertEqual(summary["included"]["rq1_pair_before"], 1)
        self.assertEqual(summary["automatic"]["rq1_file_unresolved"], 1)
        self.assertEqual(summary["automatic"]["rq1_pair_before"], 1)
        self.assertEqual(summary["manual"]["rq1_known_origins"], 1)
        self.assertEqual(summary["included"]["rq1_timing_by_match"]["Multiple"]["Mixed"], 1)
        self.assertEqual(summary["included"]["rq1_timing_by_match"]["Multiple"]["After"], 1)
        self.assertEqual(summary["automatic"]["rq1_timing_by_match"]["Review required"]["Unresolved"], 1)
        self.assertEqual(summary["manual"]["rq1_timing_by_match"]["Single"]["After"], 1)
        for stats in summary.values():
            matrix = stats["rq1_timing_by_match"]
            self.assertEqual(list(matrix), ["Single", "Multiple", "Ambiguous", "Unmatched", "Review required"])
            for status, label in RepoTestAnalysis.MATCH_LABELS.items():
                self.assertEqual(sum(matrix[label].values()), stats["rq1_" + status.lower().replace(" ", "_")])
                self.assertEqual(tuple(matrix[label]), RepoTestAnalysis.FILE_TIMINGS)
            for timing in RepoTestAnalysis.FILE_TIMINGS:
                self.assertEqual(sum(group[timing] for group in matrix.values()), stats["rq1_file_" + timing.lower()])
            self.assertEqual(sum(n for key, n in stats.items() if key.startswith("rq1_file_")),
                             stats["rq1_selected"])

    def test_incomparable_commits_and_missing_origins_are_separate(self):
        match = SimpleNamespace(complete=True, targets=["a.py", "b.py"], reason="")
        for outcomes, expected in [
            (["After", "Unclear"], "Unclear"), (["After", "History unresolved"], "Unresolved"),
            (["Unclear", "History unresolved"], "Unresolved"), (["Unclear", "Unclear"], "Unclear"),
            (["Same", "Before", "History unresolved"], "Mixed"),
        ]:
            with self.subTest(outcomes=outcomes):
                self.assertEqual(RepoTestAnalysis._file_timing(
                    match, [{"timing": value} for value in outcomes])[0], expected)
