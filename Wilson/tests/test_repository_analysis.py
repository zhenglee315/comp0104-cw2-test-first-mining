"""Test repository analysis orchestration and cached results."""

import csv
import json
import subprocess
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.colors import to_hex
import seaborn as sns

from COMMON.tools_history import GitFileHistory
from Wilson.scripts import analysis_outputs, repository_analysis as main
from Wilson.scripts.main import RepositoryAnalysis


class RepositoryAnalysisTest(unittest.TestCase):
    def test_origin_exports_one_file_with_its_snapshot_comparison(self):
        with TemporaryDirectory() as directory:
            repo = Path(directory) / "repo"
            output = Path(directory) / "output"
            repo.mkdir()

            def git(*args):
                return subprocess.check_output(
                    ["git", "-C", repo, "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                     "-c", "commit.gpgsign=false", *args], text=True,
                ).strip()

            git("init", "-q")
            (repo / "alpha.py").write_text("def read(): return 1\n")
            test = repo / "test_number.py"
            test.write_text("from alpha import read\ndef test_number(): assert read() == 1\n")
            git("add", ".")
            git("commit", "-qm", "Add original check")
            origin = git("rev-parse", "HEAD")
            (repo / "beta.py").write_text("def extra(): return 2\n")
            test.write_text(test.read_text() + "from beta import extra\ndef test_extra(): assert extra() == 2\n")
            git("add", ".")
            git("commit", "-qm", "Add a second target")

            analysis = RepositoryAnalysis(repo_path=repo, target_basis="origin")
            analysis.run(csv_summary=True, csv_RQ1=True, csv_pairs=True, output_dir=output)
            with (output / "summary.csv").open() as stream:
                summaries = list(csv.DictReader(stream))
            with (output / "pairs.csv").open() as stream:
                rows = list(csv.DictReader(stream))
            self.assertEqual(len(summaries), 3)
            self.assertEqual(len(rows), 3)
            for summary in summaries:
                self.assertEqual((summary["rq1_target_basis"], summary["rq1_file_same"]), ("origin", "1"))
                baseline = json.loads(summary["rq1_snapshot_baseline"])
                self.assertEqual((baseline["rq1_target_basis"], baseline["rq1_file_mixed"]), ("snapshot", 1))
            for row in rows:
                self.assertEqual((row["origin_test_commit"], row["test_path"]), (origin, test.name))
                self.assertEqual((row["match_status"], row["snapshot_match_status"]), ("Matched", "Multiple modules"))
                self.assertEqual(json.loads(row["module_paths"]), ["alpha.py"])
                self.assertEqual(set(json.loads(row["snapshot_module_paths"])), {"alpha.py", "beta.py"})

    def test_manual_scope_provenance_survives_reusing_baseline(self):
        analysis = RepositoryAnalysis(repo="sample", contents=[("src/a.py", "x=1")])
        with TemporaryDirectory() as directory:
            for settings, expected in [({}, "not_configured"), ({"sample": []}, "configured_empty"),
                                       ({"sample": ["tests/typo"]}, "no_eligible_match")]:
                with self.subTest(settings=settings):
                    analysis.run(csv_summary=True, manual_exclude_folders=settings, output_dir=directory)
                    with (Path(directory) / "summary.csv").open() as stream:
                        rows = {r["mode"]: r for r in csv.DictReader(stream)}
                    self.assertEqual(rows["manual"]["scope_status"], expected)
                    self.assertEqual(rows["manual"]["total"], rows["included"]["total"])
                    self.assertEqual(rows["manual"]["excluded_in_both"], "" if not settings else "0")
                    self.assertEqual(rows["included"]["scope_status"], "baseline")

    def test_rq1_path_selection_keeps_test_candidates_in_any_language(self):
        def record(path, items, functions, language="python", error=None):
            return {"path": path, "language": language, "pytest_items": items,
                    "test_functions": functions, "parse_error": error}
        result = main.RepositoryResult("example", ".", "sha", [
            record("mixed.py", {"A.test_a": "unit", "B.test_b": "non_unit"}, ["test_a", "test_b"]),
            record("unclassified.py", {}, ["test_unknown"]),
            record("partial.py", {"test_a": "non_unit"}, ["test_a", "test_extra"]),
            record("nonunit.py", {"A.test_a": "non_unit"}, ["test_a"]),
            record("production.py", {}, []),
            record("Validation.java", {}, ["verify"], "java"),
            record("broken.py", {}, ["test_broken"], error="Parse error"),
        ], {})
        self.assertEqual(main._rq1_paths(result), {
            "mixed.py": {"B.test_b"}, "unclassified.py": set(), "partial.py": {"test_a"},
            "Validation.java": set(),
        })

    def test_rq1_uses_selected_paths_for_an_arbitrary_repository(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            repo = root / "custom-project"
            repo.mkdir()
            sources = {
                "src/pkg/logic.py": "def calculate(): return 42\n",
                "tests/verification.py": "from pkg.logic import calculate\ndef test_result(): assert calculate() == 42\n",
                "tests/extra.py": "def test_extra(): assert True\n",
            }
            for name, source in sources.items():
                path = repo / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(source)
            def git(*args):
                return subprocess.run(["git", "-C", str(repo), "-c", "user.name=test",
                                       "-c", "user.email=test@example.invalid", "-c", "commit.gpgsign=false",
                                       *args], check=True, text=True, capture_output=True).stdout.strip()
            git("init", "--quiet")
            git("add", ".")
            git("commit", "-qm", "Add source and tests")
            analysis = RepositoryAnalysis(repo_path=repo)
            report = root / "reports"
            analysis.run(csv_summary=True, csv_RQ1=True, csv_pairs=True,
                         manual_exclude_folders=["tests"], output_dir=report)
            with (report / "summary.csv").open() as stream:
                rows = {row["mode"]: row for row in csv.DictReader(stream)}
            for mode in ("included", "automatic"):
                self.assertEqual(rows[mode]["rq1_cohort"], "retained_test_paths")
                self.assertEqual(rows[mode]["rq1_selected"], "2")
                self.assertEqual(rows[mode]["rq1_matched"], "1")
                self.assertEqual(rows[mode]["rq1_same"], "1")
            self.assertEqual(rows["manual"]["rq1_selected"], "0")
            self.assertEqual(rows["manual"]["rq1_status"], "no_tests_retained")
            with (report / "pairs.csv").open() as stream:
                matched = [row for row in csv.DictReader(stream) if row["match_status"] == "Matched"]
            self.assertEqual({row["test_path"] for row in matched}, {"tests/verification.py"})
            self.assertEqual({tuple(json.loads(row["module_paths"])) for row in matched}, {("src/pkg/logic.py",)})

    def test_summary_and_optional_pairs_use_the_same_per_mode_evidence(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            repo = root / "apache-airflow"
            repo.mkdir()
            test_path = "airflow-core/tests/unit/test_behavior.py"
            primary_path = "airflow-core/src/airflow/primary.py"
            secondary_path = "airflow-core/src/airflow/secondary.py"
            sources = {
                primary_path: "def primary(): return 1\n",
                secondary_path: "def secondary(): return 2\n",
                "Makefile": "test:\n\tpytest airflow-core/tests/unit -m unit\n",
                "airflow-core/tests/unit/conftest.py": (
                    'EXTERNAL = {"integration"}\n'
                    'def pytest_collection_modifyitems(items):\n'
                    '    for item in items:\n'
                    '        if not any(mark.name in EXTERNAL for mark in item.iter_markers()):\n'
                    '            item.add_marker("unit")\n'
                ),
                test_path: (
                    "import pytest\nfrom airflow.primary import primary\nfrom airflow.secondary import secondary\n"
                    "class TestBehavior:\n"
                    "    def test_value(self):\n        assert primary() == 1\n"
                    "    @pytest.mark.integration\n"
                    "    def test_external(self):\n        assert secondary() == 2\n"
                ),
            }
            for name, source in sources.items():
                path = repo / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(source)
            def git(*args):
                return subprocess.run(["git", "-C", str(repo), "-c", "user.name=test",
                                       "-c", "user.email=test@example.invalid", "-c", "commit.gpgsign=false",
                                       *args], check=True, text=True, capture_output=True).stdout.strip()
            git("init", "--quiet")
            git("add", ".")
            git("commit", "-qm", "Introduce targets and mixed test")
            revision = git("rev-parse", "HEAD")
            analysis = RepositoryAnalysis(repo_path=repo, revision=revision)
            existing_figures = set(plt.get_fignums())
            try:
                with patch.object(analysis, "_compare_rq1", wraps=analysis._compare_rq1) as compare:
                    analysis.run(csv_summary=True, csv_RQ1=True, draw_files=True,
                                 draw_exclusions=True, draw_test_exclusions=True,
                                 draw_rq1_matching=True, draw_rq1_timing=True, output_dir=root)
                    compare.assert_called_once()
                opened = [plt.figure(n) for n in plt.get_fignums() if n not in existing_figures]
                self.assertEqual(len(opened), 5)
                self.assertEqual(opened[3].axes[0].get_title(),
                                 "Assertion · Test-to-module matching by exclusion mode (Snapshot targets)")
                charts = {"test_file_counts.png", "folder_exclusion_counts.png",
                          "test_file_exclusion_counts.png", "rq1_timing_by_exclusion_mode.png",
                          "rq1_matching_by_exclusion_mode.png"}
                self.assertEqual({p.name for p in root.iterdir() if p.is_file()}, charts | {"summary.csv"})
                timing_only = root / "timing-only"
                with patch.object(analysis, "_compare_rq1", wraps=analysis._compare_rq1) as compare:
                    analysis.run(draw_rq1_timing=True, output_dir=timing_only)
                    compare.assert_called_once()
                self.assertEqual({p.name for p in timing_only.iterdir()}, {"rq1_timing_by_exclusion_mode.png"})
                matching_only = root / "matching-only"
                with patch.object(analysis, "_compare_rq1", wraps=analysis._compare_rq1) as compare:
                    analysis.run(draw_rq1_matching=True, output_dir=matching_only)
                    compare.assert_called_once()
                self.assertEqual({p.name for p in matching_only.iterdir()}, {"rq1_matching_by_exclusion_mode.png"})
                discovery_with_matching = root / "discovery-with-matching"
                with patch.object(analysis, "_compare_rq1", wraps=analysis._compare_rq1) as compare:
                    analysis.run(draw_rq1_matching=True, csv_discovery=True, output_dir=discovery_with_matching)
                    compare.assert_called_once()
                    self.assertFalse(compare.call_args.kwargs["include_timing"])
                self.assertEqual({p.name for p in discovery_with_matching.iterdir()},
                                 {"discovery.csv", "rq1_matching_by_exclusion_mode.png"})
                timing_with_csv = root / "timing-with-csv"
                with patch.object(analysis, "_compare_rq1", wraps=analysis._compare_rq1) as compare:
                    analysis.run(draw_rq1_timing=True, csv_summary=True, output_dir=timing_with_csv)
                    compare.assert_called_once()
                self.assertEqual({p.name for p in timing_with_csv.iterdir()},
                                 {"rq1_timing_by_exclusion_mode.png", "summary.csv"})
                self.assertEqual((timing_with_csv / "summary.csv").read_bytes(),
                                 (root / "summary.csv").read_bytes())
            finally:
                for number in set(plt.get_fignums()) - existing_figures:
                    plt.close(number)
            summary_only = (root / "summary.csv").read_bytes()
            csv_only = root / "csv-only"
            analysis.run(csv_summary=True, csv_pairs=True, output_dir=csv_only)
            self.assertEqual({p.name for p in csv_only.iterdir()}, {"summary.csv", "pairs.csv", "test_files.csv"})
            self.assertEqual((csv_only / "summary.csv").read_bytes(), summary_only)
            with (csv_only / "summary.csv").open() as stream:
                totals = {row["mode"]: row for row in csv.DictReader(stream)}
            with (csv_only / "pairs.csv").open() as stream:
                details = list(csv.DictReader(stream))
            self.assertEqual(len(details), 3)
            for row in details:
                automatic = row["mode"] == "automatic"
                self.assertEqual(row["test_path"], test_path)
                self.assertEqual(row["snapshot_sha"], revision)
                self.assertEqual(set(json.loads(row["module_paths"])),
                                 {primary_path} if automatic else {primary_path, secondary_path})
                self.assertEqual(row["match_status"], "Matched" if automatic else "Multiple modules")
                self.assertEqual(row["timing"], "Same" if automatic else "")
                if automatic:
                    self.assertEqual(row["test_add_commit"], revision)
                    self.assertEqual(row["module_add_commit"], revision)
                total = totals[row["mode"]]
                self.assertEqual(total["rq1_selected"], "1")
                self.assertEqual(total["rq1_multiple_modules"], "0" if automatic else "1")
                self.assertEqual(total["rq1_same"], "1" if automatic else "0")

    @staticmethod
    def summary(tests=0, other=0, errors=0, artifacts=0, functions=0):
        return {"files": {"test_candidates": tests, "other_parsed": other,
                          "parse_errors": errors, "incomplete_artifacts": artifacts},
                "test_functions": functions}

    def test_run_uses_batch_controller_and_pins_snapshot(self):
        analysis = RepositoryAnalysis(repo_path="/example/repository.git", revision="example-sha", batch=True)
        source = [("src/example.py", "import app\n")]
        snapshot = "a" * 40
        with patch.object(analysis.repo_control, "_git", return_value=snapshot + "\n") as git, patch.object(
            analysis.repo_control, "files_iter_contents_batch", return_value=iter(source)
        ) as batch:
            self.assertEqual(analysis.run(), {"repository": self.summary(other=1)})

        git.assert_called_once_with("rev-parse", "--verify", "example-sha^{commit}")
        batch.assert_called_once_with(extensions=None)
        result = analysis.repository_results["repository"]
        self.assertEqual(result.revision, snapshot)
        self.assertEqual([record["path"] for record in result.records], ["src/example.py"])
        with self.assertRaises(ValueError):
            RepositoryAnalysis(repo="example", batch=True, contents=[])

    def test_run_and_graph_reuse_complete_source_cache(self):
        analysis = RepositoryAnalysis(repo="example", contents=iter([
            ("tests/test_ok.py", "def test_ok():\n    assert True\ndef test_second():\n    assert True\n"),
            ("src/other.py", "import os\n"),
            ("tests/test_bad.py", "def broken("),
            ("src/test/testData/TestCompletion.java", "class T { void run() { apply(Fi<caret>); } }"),
        ]))
        expected = self.summary(tests=1, other=1, errors=1, artifacts=1, functions=2)
        self.assertIsNone(analysis.repository_results)
        with TemporaryDirectory() as output, patch.object(
            analysis.matcher, "scan_files", wraps=analysis.matcher.scan_files
        ) as scan, patch.object(analysis.repo_control, "_git") as git:
            summary = analysis.run()
            result = analysis.repository_results["example"]
            self.assertEqual(summary, {"example": expected})
            self.assertEqual(result.statistics, expected)
            self.assertEqual(len(result.records), 4)
            summary["example"]["files"]["test_candidates"] = 99
            self.assertEqual(analysis.run(), {"example": expected})
            self.assertIs(analysis.repository_results["example"], result)
            figures = analysis.graph_results(
                draw_files=True, draw_exclusions=False, draw_test_exclusions=False, output_dir=output,
            )
            try:
                self.assertEqual(set(figures), {"files"})
                self.assertEqual([bar.get_height() for bar in figures["files"].axes[0].patches], [1, 1, 1, 1])
                self.assertTrue((Path(output) / "test_file_counts.png").exists())
            finally:
                for figure in figures.values():
                    plt.close(figure)
            scan.assert_called_once()
            git.assert_not_called()

    def test_empty_scan_is_cached(self):
        analysis = RepositoryAnalysis(repo="example", contents=[])
        with patch.object(analysis.matcher, "scan_files", wraps=analysis.matcher.scan_files) as scan:
            self.assertEqual(analysis.run(), {"example": self.summary()})
            self.assertEqual(analysis.repository_results["example"].records, [])
            self.assertEqual(analysis.run(), {"example": self.summary()})
            scan.assert_called_once()

    def test_exclusion_chart_compares_three_modes_at_the_same_pinned_snapshot(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            repo_path = root / "repo"
            repo_path.mkdir()

            def git(*args):
                return subprocess.run([
                    "git", "-C", str(repo_path), "-c", "user.name=Exclusion Test",
                    "-c", "user.email=tests@example.invalid", "-c", "commit.gpgSign=false",
                    "-c", "core.hooksPath=/dev/null", *args,
                ], check=True, capture_output=True, text=True).stdout.strip()

            def write(path, content):
                file = repo_path / path
                file.parent.mkdir(parents=True, exist_ok=True)
                file.write_text(content, encoding="utf-8")

            git("init", "-q")
            write("src/main.py", "import os\n")
            write("tests/unit/test_example.py", "def test_unit():\n    assert True\n")
            for folder, count in (("integration", 2), ("e2e", 3)):
                for index in range(count):
                    if folder == "integration" and index == 1:
                        write("tests/integration/helper.py", "import json\n")
                    else:
                        write(f"tests/{folder}/test_{index}.py", f"def test_{index}():\n    assert True\n")
            write("Makefile", "test:\n\tpytest tests/ -m unit --ignore=tests/integration\n")
            git("add", "-f", ".")
            git("commit", "-qm", "Initial test scope")
            original_sha = git("rev-parse", "HEAD")

            analysis = RepositoryAnalysis(repo_path=repo_path, batch=True, max_workers=1)
            analysis.run()
            active_result = analysis.repository_results["repo"]
            self.assertEqual(len(active_result.records), 5)

            # Advancing HEAD must not change the snapshot used by comparison scans.
            write("src/new.py", "import sys\n")
            write("Makefile", "test:\n\tpytest tests/ -m unit --ignore=tests/e2e\n")
            git("add", "-f", ".")
            git("commit", "-qm", "New test scope and file")
            self.assertNotEqual(git("rev-parse", "HEAD"), original_sha)

            def assert_chart(figure, heights):
                ax = figure.axes[0]
                self.assertEqual(ax.get_title(), "Scan exclusion results by repository")
                self.assertEqual([tick.get_text() for tick in ax.get_xticklabels()], ["repo"])
                self.assertEqual([item.get_text() for item in ax.get_legend().get_texts()],
                                 ["No exclusions", "Automatic exclusions", "Manual exclusions"])
                self.assertEqual([[bar.get_height() for bar in group] for group in ax.containers],
                                 [[height] for height in heights])

            def assert_stacked_chart(figure):
                ax = figure.axes[0]
                self.assertEqual(ax.get_title(), "Test files by exclusion mode")
                self.assertEqual([tick.get_text() for tick in ax.get_xticklabels()],
                                 ["No excl.", "Auto", "Manual"])
                self.assertEqual([tick.get_text() for tick in ax.child_axes[0].get_xticklabels()],
                                 ["repo"])
                self.assertEqual([item.get_text() for item in ax.get_legend().get_texts()],
                                 ["Others", "Test files", "Parse errors", "Incomplete files"])
                self.assertEqual([[bar.get_height() for bar in group] for group in ax.containers],
                                 [[2, 1, 2], [5, 4, 2], [0, 0, 0], [0, 0, 0]])
                self.assertEqual([[bar.get_y() for bar in group] for group in ax.containers],
                                 [[0, 0, 0], [2, 1, 2], [7, 5, 4], [7, 5, 4]])

            output = root / "output"
            with patch.object(main, "_scan_repository", wraps=main._scan_repository) as scan, \
                    patch.object(sns, "barplot", wraps=sns.barplot) as plot, \
                    patch.object(sns, "histplot", wraps=sns.histplot) as stack:
                figures = analysis.graph_results(
                    draw_files=False, draw_exclusions=True,
                    draw_test_exclusions=True,
                    manual_exclude_folders=["tests/e2e"], output_dir=output,
                )
                try:
                    self.assertEqual(set(figures), {"exclusions", "test_exclusions"})
                    assert_chart(figures["exclusions"], [7, 5, 4])
                    assert_stacked_chart(figures["test_exclusions"])
                    plot.assert_called_once()
                    stack.assert_called_once()
                    self.assertTrue((output / "folder_exclusion_counts.png").is_file())
                    self.assertTrue((output / "test_file_exclusion_counts.png").is_file())
                    modes = analysis.exclusion_comparison_results["repo"]
                    self.assertEqual(set(modes), {"included", "automatic", "manual"})
                    self.assertIs(modes["automatic"], active_result)
                    self.assertIs(analysis.repository_results["repo"], active_result)
                    self.assertEqual({mode: len(result.records) for mode, result in modes.items()},
                                     {"included": 7, "automatic": 5, "manual": 4})
                    self.assertEqual({mode: result.statistics["files"]["test_candidates"]
                                      for mode, result in modes.items()},
                                     {"included": 5, "automatic": 4, "manual": 2})
                    self.assertTrue(all(result.revision == original_sha for result in modes.values()))
                    self.assertEqual(scan.call_count, 2)
                finally:
                    for figure in figures.values():
                        plt.close(figure)

                direct_path = output / "extra" / "exclusions.png"
                figure = analysis_outputs.plot_exclusion_comparison(
                    analysis.compare_exclusions(manual_exclude_folders=["tests/e2e"]), direct_path,
                )
                try:
                    assert_chart(figure, [7, 5, 4])
                    self.assertTrue(direct_path.is_file())
                    self.assertEqual(plot.call_count, 2)
                    self.assertEqual(scan.call_count, 2)
                finally:
                    plt.close(figure)

                test_only = root / "test-only"
                figures = analysis.graph_results(
                    draw_files=False, draw_exclusions=False,
                    draw_test_exclusions=True, manual_exclude_folders=["tests/e2e"], output_dir=test_only,
                )
                try:
                    self.assertEqual(set(figures), {"test_exclusions"})
                    assert_stacked_chart(figures["test_exclusions"])
                    self.assertEqual({path.name for path in test_only.iterdir()},
                                     {"test_file_exclusion_counts.png"})
                    self.assertEqual(scan.call_count, 2)
                finally:
                    for figure in figures.values():
                        plt.close(figure)

                test_direct_path = output / "extra" / "test-exclusions.png"
                figure = analysis_outputs.plot_stacked_exclusion_comparison(
                    analysis.compare_exclusions(manual_exclude_folders=["tests/e2e"]), test_direct_path,
                )
                try:
                    assert_stacked_chart(figure)
                    self.assertTrue(test_direct_path.is_file())
                    self.assertEqual(stack.call_count, 3)
                    self.assertEqual(plot.call_count, 2)
                    self.assertEqual(scan.call_count, 2)
                finally:
                    plt.close(figure)

                figure = analysis_outputs.plot_exclusion_comparison(analysis.compare_exclusions())
                try:
                    # Without a manual list, that comparison includes every eligible file.
                    assert_chart(figure, [7, 5, 7])
                    self.assertEqual(analysis.exclusion_comparison_results["repo"]["manual"].revision,
                                     original_sha)
                    self.assertEqual(scan.call_count, 2)
                finally:
                    plt.close(figure)

    def test_stacked_exclusion_chart_highlights_warning_counts_and_short_details(self):
        summaries = {
            "included": self.summary(tests=101, other=100, errors=20, artifacts=18),
            "automatic": self.summary(tests=3, other=100, errors=1, artifacts=18),
            "manual": self.summary(tests=90, other=1, errors=20, artifacts=2),
        }
        comparison = {"example": {
            mode: main.RepositoryResult(
                repo="example", repo_path="/example", revision="pinned", records=[], statistics=summary,
            )
            for mode, summary in summaries.items()
        }}
        figure = analysis_outputs.plot_stacked_exclusion_comparison(comparison)
        try:
            texts = figure.axes[0].texts
            for value in ("20", "18", "1 errors", "2 incomp."):
                with self.subTest(warning=value):
                    matching = [text for text in texts if value in text.get_text().splitlines()]
                    self.assertTrue(matching)
                    for text in matching:
                        self.assertEqual(to_hex(text.get_color()), "#c62828")
                        self.assertEqual(text.get_fontweight(), "bold")
            for value in ("101", "90", "3 tests"):
                with self.subTest(candidate=value):
                    matching = [text for text in texts if value in text.get_text().splitlines()]
                    self.assertTrue(matching)
                    for text in matching:
                        self.assertEqual(to_hex(text.get_color()), "#2e7d32")
                        self.assertEqual(text.get_fontweight(), "bold")
            for value in ("100", "1 others", "239", "122", "113"):
                with self.subTest(normal=value):
                    matching = [text for text in texts if value in text.get_text().splitlines()]
                    self.assertTrue(matching)
                    for text in matching:
                        self.assertNotEqual(to_hex(text.get_color()), "#c62828")
                        self.assertNotEqual(to_hex(text.get_color()), "#2e7d32")
        finally:
            plt.close(figure)

    def test_matching_stacks_five_file_statuses_and_identifies_out_of_scope(self):
        modes = ("included", "automatic", "manual")
        names = ("repo-a", "repo-b")
        results = {name: {mode: main.RepositoryResult(name, ".", "pinned", [], self.summary(tests=99))
                          for mode in modes} for name in names}
        keys = ("rq1_matched", "rq1_multiple_modules", "rq1_ambiguous", "rq1_unmatched", "rq1_review_required")
        rows = {name: {} for name in names}
        for name in names:
            for mode in modes:
                counts = (4, 21, 0, 9, 58 if mode == "automatic" else 65)
                rows[name][mode] = dict(zip(keys, counts), rq1_selected=sum(counts), rq1_status="compared")
        fig = analysis_outputs.plot_rq1_matching_comparison(results, rows, manual_configured={"repo-a": False})
        self.addCleanup(plt.close, fig)
        ax, counts_ax = fig.axes
        self.assertEqual([t.get_text() for t in ax.legend_.get_texts()],
                         ["Single", "Multiple", "Ambiguous", "Unmatched", "Review required"])
        self.assertEqual(len(ax.containers), 5)
        self.assertTrue(all(len(layer) == 6 for layer in ax.containers))
        self.assertEqual([sum(layer[i].get_height() for layer in ax.containers) for i in range(6)],
                         [99, 92, 99, 99, 92, 99])
        self.assertEqual([t.get_text() for t in counts_ax.get_xticklabels()][2], "Manual\n(unset)")
        self.assertIn("92 of 99 candidates selected, 7 outside RQ1 scope", fig._supxlabel.get_text())

    def test_timing_chart_stacks_git_outcomes_across_modes(self):
        modes = ("included", "automatic", "manual")
        names = ("apache-airflow", "apache-spark")
        files = [self.summary(tests=120, other=300, errors=2, artifacts=1),
                 self.summary(tests=115, other=287, errors=1, artifacts=1),
                 self.summary(tests=85, other=260, errors=0, artifacts=1)]
        results = {repo: {mode: main.RepositoryResult(repo, ".", "pinned", [], stats)
                          for mode, stats in zip(modes, files)} for repo in names}
        keys = ("rq1_after", "rq1_same", "rq1_before", "rq1_unclear")
        values = [(40, 30, 2, 28), (1, 0, 15, 2), (0, 0, 0, 0)]
        rq1 = {names[0]: {mode: {"rq1_status": "compared", **dict(zip(keys, counts)),
                                 "rq1_history_unresolved": 7}
                          for mode, counts in zip(modes, values)},
               names[1]: {mode: {"rq1_status": "outside_study_scope"} for mode in modes}}
        figure = analysis_outputs.plot_rq1_timing_comparison(results, rq1)
        self.addCleanup(plt.close, figure)
        self.assertEqual(len(figure.axes), 1)
        timing_axis = figure.axes[0]
        self.assertEqual(len(timing_axis.containers), len(keys))
        self.assertEqual([text.get_text() for text in timing_axis.get_legend().get_texts()],
                         ["After", "Same", "Before", "Unclear"])
        self.assertEqual([text.get_text() for text in timing_axis.get_xticklabels()],
                         ["No excl.", "Auto", "Manual"] * len(names))
        colors = ("#f2b5a5", "#b5d98a", "#a8cfe8", "#d9cbe9")
        for layer_index, layer in enumerate(timing_axis.containers):
            self.assertEqual([b.get_height() for b in layer], [v[layer_index] for v in values])
            self.assertEqual([b.get_y() for b in layer], [sum(v[:layer_index]) for v in values])
            for bar, center in zip(layer, timing_axis.get_xticks()):
                self.assertAlmostEqual(bar.get_x() + bar.get_width() / 2, center)
                self.assertEqual(to_hex(bar.get_facecolor()), colors[layer_index])
        timing_labels = [t.get_text() for t in timing_axis.texts]
        self.assertEqual(timing_labels.count("N/A"), 3)
        self.assertIn("0", timing_labels)
        before_labels = [t for t in timing_axis.texts if t.get_text() in {"2\nBefore", "15"}]
        before_labels.append(timing_axis.get_legend().get_texts()[2])
        self.assertEqual(len(before_labels), 3)
        for label in before_labels:
            self.assertEqual(to_hex(label.get_color()), "#1565c0")
            self.assertEqual(label.get_fontweight(), "bold")
            self.assertEqual(label.get_fontsize(), 12)

    def test_timing_before_labels_do_not_overlap_at_desktop_width(self):
        from itertools import combinations

        modes = ("included", "automatic", "manual")
        results = {f"repo-{index}": dict.fromkeys(modes) for index in range(6)}
        rq1 = {
            name: {
                mode: {"rq1_status": "compared", "rq1_after": 38, "rq1_same": 80,
                       "rq1_before": 3, "rq1_unclear": 0}
                for mode in modes
            }
            for name in results
        }
        figure = analysis_outputs.plot_rq1_timing_comparison(results, rq1)
        self.addCleanup(plt.close, figure)
        figure.set_size_inches(14, 7.2)
        figure.canvas.draw()
        labels = [t for t in figure.axes[0].texts if t.get_text() in {"3\nBefore", "121"}]
        self.assertEqual(len(labels), 36)
        bounds = [label.get_window_extent(figure.canvas.get_renderer()) for label in labels]
        self.assertFalse(any(first.overlaps(second) for first, second in combinations(bounds, 2)))

    def test_current_timing_chart_uses_one_outcome_per_file(self):
        modes = ("included", "automatic", "manual")
        row = {"rq1_status": "compared", "rq1_file_after": 2, "rq1_file_same": 1,
               "rq1_file_before": 3, "rq1_file_unclear": 1, "rq1_file_mixed": 4,
               "rq1_file_unresolved": 8, "rq1_selected": 19, "rq1_pair_before": 10, "rq1_before": 1}
        fig = analysis_outputs.plot_rq1_timing_comparison(
            {"demo": dict.fromkeys(modes)}, {"demo": dict.fromkeys(modes, row)})
        self.addCleanup(plt.close, fig)
        axis = fig.axes[0]
        self.assertEqual([layer[0].get_height() for layer in axis.containers], [2, 1, 3, 1, 4])
        self.assertEqual(axis.get_ylabel(), "Test files with a Git timing outcome")
        self.assertEqual([text.get_text() for text in axis.legend_.get_texts()][-1], "Mixed")
        self.assertEqual([text.get_text() for text in axis.texts].count("of 19"), 3)

    def test_exclusion_comparison_reuses_one_shot_external_contents_without_git(self):
        analysis = RepositoryAnalysis(
            repo="example", revision="custom-revision",
            contents=iter([
                ("src/main.py", "import os\n"),
                ("tests/unit/test_example.py", "def test_unit():\n    assert True\n"),
                ("tests/integration/test_example.py", "def test_integration():\n    assert True\n"),
            ]),
            exclude_folders=["tests/integration"],
        )
        with patch.object(main.RepoControl, "_git", side_effect=AssertionError("Git read")):
            analysis.run()
            active = analysis.repository_results["example"]
            modes = analysis.compare_exclusions()["example"]
            self.assertIs(modes["manual"], active)
            self.assertEqual({mode: len(result.records) for mode, result in modes.items()},
                             {"included": 3, "automatic": 3, "manual": 2})
            self.assertIn("tests/integration/test_example.py",
                          {record["path"] for record in modes["included"].records})
            self.assertTrue(all(result.revision == "custom-revision" for result in modes.values()))
            self.assertEqual(analysis.compare_exclusions()["example"], modes)

    def test_cache_invalidated_by_revision_path_and_clear(self):
        provider = Mock(side_effect=[
            [("src/first.py", "import os\n")],
            [("tests/test_second.py", "def test_second():\n    assert True\n")],
            [("tests/test_third.py", "def broken(")],
            [],
        ])
        analysis = RepositoryAnalysis(repo="example", contents=provider)
        self.assertEqual(analysis.run(), {"example": self.summary(other=1)})
        analysis.revision = "updated-sha"
        self.assertEqual(analysis.run(), {"example": self.summary(tests=1, functions=1)})
        self.assertEqual(analysis.repository_results["example"].revision, "updated-sha")

        analysis.repo_control.repo_path = "another-example.git"
        self.assertEqual(analysis.run(), {"another-example": self.summary(errors=1)})
        self.assertEqual([row["path"] for row in analysis.repository_results["another-example"].records],
                         ["tests/test_third.py"])
        analysis.clear_cache()
        self.assertIsNone(analysis.repository_results)
        self.assertEqual(analysis.run(), {"another-example": self.summary()})
        self.assertEqual(provider.call_count, 4)

    def test_run_writes_one_summary_and_three_charts_from_cached_modes_without_history(self):
        analysis = RepositoryAnalysis(
            repo="example", revision="reviewed-sha", contents=[
                ("src/main.py", "import os\n"),
                ("tests/test_ok.py", "def test_ok():\n    assert True\n"),
                ("tests/active-only/test_a.py", "def test_a():\n    assert True\n"),
                ("tests/e2e/test_b.py", "def test_b():\n    assert True\n"),
                ("tests/test_bad.py", "def broken("),
            ],
            exclude_folders=["tests/active-only"],
        )
        plot_files = {"test_file_counts.png", "folder_exclusion_counts.png", "test_file_exclusion_counts.png"}
        fields = ["repo", "sha", "mode", "active", "total", "test_candidates", "other_parsed",
                  "parse_errors", "incomplete_artifacts", "test_functions", "excluded_files",
                  *analysis_outputs.SCOPE_FIELDS]

        def read_rows(output):
            with (output / "summary.csv").open(encoding="utf-8", newline="") as stream:
                reader = csv.DictReader(stream)
                self.assertEqual(reader.fieldnames, fields)
                return {row["mode"]: row for row in reader}

        with TemporaryDirectory() as temp, patch.object(
            main, "_scan", wraps=main._scan
        ) as scan, patch.object(main.RepoControl, "_git") as git, \
                patch.object(GitFileHistory, "trace_files") as trace:
            output = Path(temp) / "另一個 output"
            existing_figures = set(plt.get_fignums())
            try:
                summary = analysis.run(
                    csv_summary=True, draw_files=True, draw_exclusions=True,
                    draw_test_exclusions=True, output_dir=output,
                    manual_exclude_folders=["tests/e2e"],
                )
                self.assertEqual(summary, {"example": self.summary(tests=2, other=1, errors=1, functions=2)})
                self.assertEqual({file.name for file in output.iterdir()}, plot_files | {"summary.csv"})
                rows = read_rows(output)
                self.assertEqual(list(rows), ["included", "automatic", "manual", "active"])
                self.assertEqual(rows["automatic"]["scope_status"], "incomplete_evidence")
                self.assertEqual(rows["manual"]["scope_status"], "applied")
                self.assertEqual(rows["manual"]["excluded_only_in_mode"], "1")
                for mode, row in rows.items():
                    self.assertEqual(row["repo"], "example")
                    self.assertEqual(row["sha"], "reviewed-sha")
                    self.assertEqual(row["active"], str(mode == "active"))
                    self.assertEqual(row["other_parsed"], "1")
                    self.assertEqual(row["parse_errors"], "1")
                    self.assertEqual(row["incomplete_artifacts"], "0")
                    full = mode in ("included", "automatic")
                    self.assertEqual(row["total"], "5" if full else "4")
                    self.assertEqual(row["test_candidates"], "3" if full else "2")
                    self.assertEqual(row["test_functions"], row["test_candidates"])
                    self.assertEqual(row["excluded_files"], "0" if full else "1")
                self.assertEqual(scan.call_count, 4)

                explicit = Path(temp) / "summary-only"
                analysis.run(csv_summary=True, manual_exclude_folders=["tests/e2e"], output_dir=explicit)
                self.assertEqual({file.name for file in explicit.iterdir()}, {"summary.csv"})
                self.assertEqual(read_rows(explicit), rows)
                self.assertEqual(scan.call_count, 4)
                git.assert_not_called()
                trace.assert_not_called()
            finally:
                for number in set(plt.get_fignums()) - existing_figures:
                    plt.close(number)

    def test_run_draws_only_selected_charts_and_skips_unused_rq1(self):
        analysis = RepositoryAnalysis(repo="example", contents=[
            ("tests/test_ok.py", "def test_ok():\n    assert True\n"),
            ("src/main.py", "def main():\n    return True\n"),
        ])
        charts = {"draw_files": "test_file_counts.png",
                  "draw_exclusions": "folder_exclusion_counts.png",
                  "draw_test_exclusions": "test_file_exclusion_counts.png"}
        with TemporaryDirectory() as directory, patch.object(
            analysis, "compare_exclusions", wraps=analysis.compare_exclusions
        ) as compare, patch.object(analysis, "_compare_rq1") as rq1:
            root = Path(directory)
            existing_figures = set(plt.get_fignums())
            try:
                analysis.run(csv_RQ1=True, output_dir=root / "none")
                self.assertEqual(list(root.iterdir()), [])
                self.assertEqual(set(plt.get_fignums()), existing_figures)
                compare.assert_not_called()
                for flag, filename in charts.items():
                    with self.subTest(flag=flag):
                        output = root / flag
                        analysis.run(csv_RQ1=True, output_dir=output, **{flag: True})
                        self.assertEqual({p.name for p in output.iterdir()}, {filename})
                        if flag == "draw_files":
                            compare.assert_not_called()
                rq1.assert_not_called()
            finally:
                for number in set(plt.get_fignums()) - existing_figures:
                    plt.close(number)

    def test_stage_discovery_only_uses_cached_scans_without_rq1(self):
        analysis = RepositoryAnalysis(repo="example", contents=[
            ("tests/test_ok.py", "def test_ok(): assert True\n"),
            ("src/main.py", "def main(): return True\n"),
        ], patterns=["test_*.py"], test_folders=["tests"])
        with TemporaryDirectory() as directory, patch.object(analysis, "_compare_rq1") as compare:
            root = Path(directory)
            analysis.run(csv_discovery=True, output_dir=root)
            self.assertEqual({path.name for path in root.iterdir()}, {"discovery.csv"})
            compare.assert_not_called()
            with (root / "discovery.csv").open(encoding="utf-8-sig", newline="") as stream:
                rows = list(csv.DictReader(stream))
            self.assertEqual(len(rows), 3)
            self.assertEqual({row["test_path"] for row in rows}, {"tests/test_ok.py"})
            for flag in ("csv_pairing", "csv_timing", "csv_method_summary"):
                with self.subTest(flag=flag), self.assertRaisesRegex(ValueError, "pinned Git"):
                    analysis.run(**{flag: True}, output_dir=root)
            compare.assert_not_called()

    def test_import_extraction_is_opt_in_for_active_and_comparison_scans(self):
        sources = [
            ("src/main.py", "import os\n"),
            ("tests/integration/test_example.py", "import math\ndef test_example():\n    assert True\n"),
        ]
        for options, enabled in (({}, False), ({"include_imports": True}, True)):
            with self.subTest(include_imports=enabled):
                analysis = RepositoryAnalysis(repo="example", contents=sources, **options)
                self.assertEqual(analysis.run(), {"example": self.summary(tests=1, other=1, functions=1)})
                comparison = analysis.compare_exclusions(manual_exclude_folders=["tests/integration"])
                for result in comparison["example"].values():
                    self.assertTrue(result.records)
                    self.assertTrue(all(bool(record["imports"]) == enabled for record in result.records))

    def test_summary_csv_uses_pinned_git_snapshot_until_cache_is_cleared(self):
        with TemporaryDirectory() as temp:
            repo_path = Path(temp) / "repo"
            repo_path.mkdir()

            def git(*args):
                return subprocess.run([
                    "git", "-C", str(repo_path), "-c", "user.name=History Test",
                    "-c", "user.email=history@example.invalid", "-c", "commit.gpgSign=false",
                    "-c", "core.hooksPath=/dev/null", *args,
                ], check=True, capture_output=True, text=True).stdout.strip()

            git("init", "-q")
            (repo_path / "tests").mkdir()
            (repo_path / "src").mkdir()
            (repo_path / "tests/test_ok.py").write_text("def test_ok():\n    assert True\n", encoding="utf-8")
            (repo_path / "src/main.py").write_text("import os\n", encoding="utf-8")
            git("add", "-f", "--", "tests/test_ok.py", "src/main.py")
            git("commit", "-qm", "Initial test and module", "--date=2024-02-14T11:00:00+0000")
            initial_sha = git("rev-parse", "HEAD")
            analysis = RepositoryAnalysis(repo_path=str(repo_path))
            externally_pinned = RepositoryAnalysis(repo_path=str(repo_path))
            self.assertEqual(externally_pinned.repo_control.pin_revision(), initial_sha)

            def export_rows(folder):
                output = Path(temp) / folder
                analysis.run(csv_summary=True, output_dir=output)
                with (output / "summary.csv").open(encoding="utf-8", newline="") as stream:
                    return {row["mode"]: row for row in csv.DictReader(stream)}

            with patch.object(analysis.matcher, "scan_files", wraps=analysis.matcher.scan_files) as scan, \
                    patch.object(GitFileHistory, "trace_files") as trace:
                self.assertEqual(analysis.run()[analysis.repo_control.repo_name]["files"]["test_candidates"], 1)

                # Advance HEAD after the parse; summary rows must retain the parsed snapshot.
                git("rm", "--", "tests/test_ok.py")
                (repo_path / "tests").mkdir(exist_ok=True)
                (repo_path / "tests/test_new.py").write_text("def test_new():\n    assert 1 == 1\n", encoding="utf-8")
                (repo_path / "tests/test_extra.py").write_text("def test_extra():\n    assert True\n", encoding="utf-8")
                git("add", "-f", "--", "tests/test_new.py", "tests/test_extra.py")
                git("commit", "-qm", "Replace test", "--date=2024-03-01T12:00:00+0000")
                new_sha = git("rev-parse", "HEAD")

                # A controller pinned before the first scan must keep that snapshot as well.
                externally_pinned.run()
                pinned = externally_pinned.repository_results["repo"]
                self.assertEqual({record["path"] for record in pinned.records},
                                 {"tests/test_ok.py", "src/main.py"})
                self.assertEqual(pinned.revision, initial_sha)
                externally_pinned.repo_control.clear_cache()
                externally_pinned.run()
                refreshed = externally_pinned.repository_results["repo"]
                self.assertEqual({record["path"] for record in refreshed.records},
                                 {"tests/test_new.py", "tests/test_extra.py", "src/main.py"})
                self.assertEqual(refreshed.revision, new_sha)

                first = export_rows("first")
                second = export_rows("second")
                self.assertEqual(first, second)
                self.assertEqual(set(first), {"included", "automatic", "manual"})
                self.assertEqual(first["automatic"]["active"], "True")
                self.assertTrue(all(row["sha"] == initial_sha and row["total"] == "2"
                                    and row["test_candidates"] == "1" for row in first.values()))
                self.assertTrue(all(result.revision == initial_sha and
                                    {record["path"] for record in result.records} ==
                                    {"tests/test_ok.py", "src/main.py"}
                                    for result in analysis.exclusion_comparison_results["repo"].values()))
                scan.assert_called_once()
                trace.assert_not_called()

                analysis.clear_cache()
                refreshed_rows = export_rows("refreshed")
                self.assertTrue(all(row["sha"] == new_sha and row["total"] == "3"
                                    and row["test_candidates"] == "2" for row in refreshed_rows.values()))
                self.assertEqual(scan.call_count, 2)
                trace.assert_not_called()

    def test_disabled_graphs_do_not_scan_sources(self):
        analysis = RepositoryAnalysis(repo="example", contents=[
            ("tests/test_ok.py", "def test_ok():\n    assert True\n"),
        ])
        with TemporaryDirectory() as output, patch.object(
            analysis.matcher, "scan_files", wraps=analysis.matcher.scan_files
        ) as scan:
            self.assertEqual(analysis.graph_results(draw_files=False, draw_exclusions=False,
                                                    draw_test_exclusions=False, output_dir=output), {})
            self.assertEqual(list(Path(output).iterdir()), [])
            self.assertIsNone(analysis.repository_results)
            scan.assert_not_called()

            figures = analysis.graph_results(draw_exclusions=False, draw_test_exclusions=False, output_dir=output)
            try:
                self.assertEqual(set(figures), {"files"})
                self.assertEqual({path.name for path in Path(output).iterdir()}, {"test_file_counts.png"})
                scan.assert_called_once()
            finally:
                for figure in figures.values():
                    plt.close(figure)


if __name__ == "__main__":
    unittest.main()
