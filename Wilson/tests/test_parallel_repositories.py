"""Test the shared result cache and repository-level process orchestration."""

import csv
import subprocess
import unittest
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import call, patch

from Wilson.scripts import repository_analysis as main


class ParallelRepositoriesTest(unittest.TestCase):
    def test_path_mapping_uses_report_names_for_all_modes_and_rq1_workers(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            first, git_first, first_sha = self.init_repository(root / "a", "clone")
            second, git_second, second_sha = self.init_repository(root / "b", "clone")
            git_first("remote", "add", "mirror", str(second))
            git_second("remote", "add", "mirror", str(first))
            paths = {"library": first, "plugin": second}
            analysis = main.RepositoryAnalysis(repo=paths, remote={"plugin": "mirror"}, max_workers=1,
                                               production_include_folders={"library": ["src/spec"]},
                                               auto_detect_production_modules=True)
            with patch.object(main.RepoTestAnalysis, "compare_modes", wraps=main.RepoTestAnalysis.compare_modes) as rq1:
                analysis.run(csv_summary=True, csv_RQ1=True, output_dir=root,
                             manual_exclude_folders={"library": ["vendor"]})
            self.assertEqual([(c.args[0], c.args[2], c.args[6:]) for c in rq1.call_args_list],
                             [("library", first_sha, (None, ("src/spec",), True)),
                              ("plugin", second_sha, ("mirror", (), True))])
            self.assertEqual(analysis.manual_configured, {"library": True, "plugin": False})
            for name, modes in analysis.exclusion_comparison_results.items():
                for result in modes.values():
                    self.assertEqual((result.repo, result.repo_path), (name, str(paths[name].resolve())))
                    self.assertEqual(result.remote, "mirror" if name == "plugin" else None)
            _, rows = self.rows(root)
            self.assertTrue(all(row["rq1_recovered_modules"] == "{}" for row in rows))
            self.assertEqual({(row["repo"], row["sha"]) for row in rows},
                             {("library", first_sha), ("plugin", second_sha)})

            single = main.RepositoryAnalysis(repo={"library": first}, remote="mirror", batch=True)
            self.assertEqual(list(single.run()), ["library"])
            self.assertEqual(single.repository_results["library"].remote, "mirror")

    def test_per_repo_revision_mapping_and_missing_pin(self):
        revisions = {"alpha": "alpha-pin", "beta": "beta-pin"}
        for mapping in (revisions, {"alpha": "alpha-pin"}):
            analysis = main.RepositoryAnalysis(repo=["alpha", "beta"], revision=mapping, max_workers=1)
            with patch.object(main, "_scan_repository", side_effect=self.scan) as worker:
                if mapping == revisions:
                    analysis.run()
                    self.assertEqual([c.args[2] for c in worker.call_args_list], ["alpha-pin", "beta-pin"])
                else:
                    with self.assertRaisesRegex(ValueError, "Missing revision for beta"):
                        analysis.run()
                    worker.assert_not_called()

    def setUp(self):
        self.results = {}
        for name, test_count in (("alpha", 1), ("beta", 2)):
            records = [
                {"path": "test_example.py", "language": "python", "imports": [],
                 "test_functions": [f"test_{i}" for i in range(test_count)], "parse_error": None},
                {"path": "source.py", "language": "python", "imports": [],
                 "test_functions": [], "parse_error": None},
            ]
            self.results[name] = main.RepositoryResult(
                repo=name, repo_path=f"/example/{name}", revision=f"pinned-{name}", records=records,
                statistics=main.MatchTreeSitter.summarize_records(records),
            )
        self.summaries = {name: result.statistics for name, result in self.results.items()}

    def scan(self, repo, *_args, **_kwargs):
        return self.results[repo]

    @staticmethod
    def rows(directory):
        with (Path(directory) / "summary.csv").open(encoding="utf-8-sig", newline="") as stream:
            reader = csv.DictReader(stream)
            return reader.fieldnames, list(reader)

    def test_worker_fallback_and_repository_order(self):
        # Single-worker mode does not start a pool; automatic mode caps
        # worker count to the actual number of distinct repositories.
        for workers, available_cpus, expected in ((1, 8, 1), (None, None, 1), (None, 1, 1), (None, 8, 2)):
            with self.subTest(workers=workers, available_cpus=available_cpus), \
                    patch.object(main.os, "cpu_count", return_value=available_cpus), \
                    patch.object(main, "ProcessPoolExecutor", side_effect=ThreadPoolExecutor) as pool, \
                    patch.object(main, "_scan_repository", side_effect=self.scan) as scan:
                analysis = main.RepositoryAnalysis(repo=["beta", "alpha", "beta"], max_workers=workers,
                                                   include_imports=True)
                self.assertEqual(list(analysis.run()), ["beta", "alpha"])
                self.assertEqual(analysis.repository_results, self.results)
                self.assertCountEqual([invocation.args[0] for invocation in scan.call_args_list], ["beta", "alpha"])
                self.assertTrue(all(invocation.args[5] is True for invocation in scan.call_args_list))
                if expected == 1:
                    pool.assert_not_called()
                else:
                    pool.assert_called_once_with(max_workers=expected)

    def test_single_repo_string_and_deduplicated_list_use_the_same_path(self):
        for repo in ("alpha", ["alpha", "alpha"]):
            with self.subTest(repo=repo), patch.object(main, "ProcessPoolExecutor") as pool:
                analysis = main.RepositoryAnalysis(
                    repo=repo, max_workers=4,
                    contents=[("test_example.py", "def test_example():\n    assert True\n")],
                )
                self.assertEqual(analysis.run()["alpha"]["test_functions"], 1)
                self.assertEqual(list(analysis.repository_results), ["alpha"])
                pool.assert_not_called()

    def test_cache_reused_for_graphs_and_invalidated_by_revision_or_clear(self):
        analysis = main.RepositoryAnalysis(repo=["alpha", "beta"], max_workers=1)
        with patch.object(main, "_scan_repository", side_effect=self.scan) as scan, \
                patch.object(main.MatchTreeSitter, "graph_test_files", return_value={}) as graph:
            first = analysis.run()
            self.assertEqual(first, self.summaries)
            first["alpha"]["files"]["test_candidates"] += 100  # summaries, not the cache, are mutable copies
            self.assertEqual(analysis.run(), self.summaries)
            analysis.graph_results(draw_exclusions=False, draw_test_exclusions=False)
            self.assertEqual(graph.call_args.args[0], {name: summary["files"] for name, summary in self.summaries.items()})
            self.assertEqual(scan.call_count, 2)

            analysis.revision = "another-revision"
            analysis.run()
            self.assertEqual(scan.call_count, 4)
            analysis.clear_cache()
            analysis.run()
            self.assertEqual(scan.call_count, 6)
            self.assertTrue(all(invocation.args[2] == "another-revision" for invocation in scan.call_args_list[2:]))

    def test_failed_summary_export_retains_active_and_comparison_cache(self):
        analysis = main.RepositoryAnalysis(repo=["alpha", "beta"], max_workers=1)
        with TemporaryDirectory() as directory, \
                patch.object(main, "_scan_repository", side_effect=self.scan) as scan, \
                patch.object(main.MatchTreeSitter, "scan_files", side_effect=AssertionError("rescan")), \
                patch.object(main.RepoControl, "trace_files", side_effect=AssertionError("history")), \
                patch.object(main.MatchTreeSitter, "export_csv", side_effect=AssertionError("per-file CSV")):
            with patch.object(main, "write_summary_csv", side_effect=OSError("disk full")):
                with self.assertRaisesRegex(OSError, "disk full"):
                    analysis.run(csv_summary=True, manual_exclude_folders=[], output_dir=directory)
            self.assertEqual(analysis.repository_results, self.results)
            self.assertIsNotNone(analysis.exclusion_comparison_results)
            scans = scan.call_count
            self.assertEqual(scans, 4)  # active automatic and one unfiltered scan per repo
            self.assertEqual(list(Path(directory).iterdir()), [])

            with patch.object(main, "write_summary_csv", wraps=main.write_summary_csv) as writer:
                analysis.run(csv_summary=True, manual_exclude_folders=[], output_dir=directory)
                analysis.run()
                writer.assert_called_once()
            self.assertEqual(scan.call_count, scans)
            self.assertEqual([path.name for path in Path(directory).iterdir()], ["summary.csv"])
            _, rows = self.rows(directory)
            self.assertEqual({(row["repo"], row["mode"]) for row in rows}, {
                (name, mode) for name in self.results for mode in ("included", "automatic", "manual")
            })
            self.assertEqual(len(rows), 6)

    @staticmethod
    def init_repository(parent, name):
        repo_dir = parent / name / "upstream.git"
        repo_dir.mkdir(parents=True)

        def git(*args):
            return subprocess.run([
                "git", "-C", str(repo_dir), "-c", "user.name=Integration Test",
                "-c", "user.email=tests@example.invalid", "-c", "commit.gpgSign=false",
                "-c", "core.hooksPath=/dev/null", *args,
            ], check=True, capture_output=True, text=True).stdout.strip()

        git("init", "-q")
        (repo_dir / "test_old.py").write_text("def test_old():\n    assert True\n", encoding="utf-8")
        (repo_dir / "source.py").write_text("import os\n", encoding="utf-8")
        git("add", "-f", "--", "test_old.py", "source.py")
        git("commit", "-qm", "Initial files", "--date=2024-02-14T11:00:00+0000")
        return repo_dir, git, git("rev-parse", "HEAD")

    def test_real_parallel_summary_export_reuses_pinned_snapshot_after_head_advances(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            repos = {}
            for name in ("alpha", "beta"):
                repo_dir, git, _ = self.init_repository(root, name)
                for folder in ("unit", "integration"):
                    file = repo_dir / "tests" / folder / "test_example.py"
                    file.parent.mkdir(parents=True)
                    file.write_text("import os\ndef test_example():\n    assert os\n", encoding="utf-8")
                (repo_dir / "Makefile").write_text(
                    "test:\n\tpytest tests/ -m unit --ignore=tests/integration\n", encoding="utf-8"
                )
                git("add", "-f", ".")
                git("commit", "-qm", "Configure test scope")
                repos[name] = (repo_dir, git, git("rev-parse", "HEAD"))

            analysis = main.RepositoryAnalysis(repo=[str(root / name) for name in ("beta", "alpha", "beta")],
                                               batch=True, max_workers=2, include_imports=False)
            directory = root / "output"
            executors, completed = [], []

            class TrackedExecutor(ProcessPoolExecutor):
                def __exit__(self, *args):
                    result = super().__exit__(*args)
                    completed.append(self)
                    return result

            def create_pool(*args, **kwargs):
                self.assertEqual(executors, completed)
                if executors:
                    self.assertEqual(list(analysis.repository_results), ["beta", "alpha"])
                pool = TrackedExecutor(*args, **kwargs)
                executors.append(pool)
                return pool

            with patch.object(main, "ProcessPoolExecutor", side_effect=create_pool) as pool, \
                    patch.object(main.RepoControl, "trace_files", side_effect=AssertionError("history")), \
                    patch.object(main.MatchTreeSitter, "export_csv", side_effect=AssertionError("per-file CSV")):
                first = analysis.run()
                pool.assert_called_once_with(max_workers=2)
                self.assertFalse(directory.exists())
                for name, (repo_dir, git, original_sha) in repos.items():
                    result = analysis.repository_results[name]
                    self.assertEqual(result.revision, original_sha)
                    self.assertEqual(first[name]["test_functions"], 2)
                    self.assertTrue(all(record["imports"] == [] for record in result.records))
                    git("rm", "--", "test_old.py")
                    (repo_dir / "test_new.py").write_text("def test_new():\n    assert True\n", encoding="utf-8")
                    git("add", "-f", "--", "test_new.py")
                    git("commit", "-qm", "Advance HEAD", "--date=2024-03-01T12:00:00+0000")
                    self.assertNotEqual(git("rev-parse", "HEAD"), original_sha)

                manual = ["tests/unit"]
                with patch.object(main, "write_summary_csv", wraps=main.write_summary_csv) as writer:
                    self.assertEqual(analysis.run(csv_summary=True, manual_exclude_folders=manual, output_dir=directory), first)
                    self.assertEqual(analysis.run(), first)
                    writer.assert_called_once()
                comparison = analysis.compare_exclusions(manual_exclude_folders=manual)
                self.assertEqual(pool.call_args_list, [call(max_workers=2), call(max_workers=2)])

            self.assertEqual([path.name for path in directory.iterdir()], ["summary.csv"])
            fields, rows = self.rows(directory)
            self.assertEqual(fields, ["repo", "sha", "mode", "active", "total", "test_candidates", "other_parsed",
                                      "parse_errors", "incomplete_artifacts", "test_functions", "excluded_files",
                                      "scope_status", "scope_rules", "scope_notes", "excluded_in_both",
                                      "excluded_only_in_mode", "pytest_unit_items", "pytest_non_unit_items",
                                      "pytest_unknown_items", "pytest_mixed_files",
                                      "research_scope_excluded_files", "research_scope_rules"])
            self.assertEqual([(row["repo"], row["mode"]) for row in rows], [
                (name, mode) for name in ("beta", "alpha") for mode in ("included", "automatic", "manual")
            ])
            for row in rows:
                name, mode = row["repo"], row["mode"]
                _, _, original_sha = repos[name]
                result = comparison[name][mode]
                self.assertEqual(row["sha"], original_sha)
                self.assertEqual(result.revision, original_sha)
                self.assertEqual(row["active"], str(mode == "automatic"))
                self.assertEqual(int(row["total"]), 4 if mode == "included" else 3)
                self.assertEqual(int(row["test_candidates"]), 3 if mode == "included" else 2)
                self.assertEqual(int(row["test_functions"]), 3 if mode == "included" else 2)
                self.assertEqual(int(row["other_parsed"]), 1)
                self.assertEqual(int(row["excluded_files"]), 0 if mode == "included" else 1)
                paths = {record["path"] for record in result.records}
                self.assertIn("test_old.py", paths)
                self.assertNotIn("test_new.py", paths)
                self.assertTrue(all(record["imports"] == [] for record in result.records))

    def test_empty_repo_selection_discovers_all_local_clones_in_sorted_order(self):
        with TemporaryDirectory() as temp:
            data_dir = Path(temp)
            for name in ("beta", "alpha"):
                (data_dir / name / "upstream.git").mkdir(parents=True)
            (data_dir / "README.md").touch()
            (data_dir / "uncloned").mkdir()
            (data_dir / "not-a-directory").mkdir()
            (data_dir / "not-a-directory" / "upstream.git").touch()
            with patch.object(main.RepoControl, "DATA_DIR", data_dir), \
                    patch.object(main.RepoControl, "_git", side_effect=AssertionError("discovery read Git")):
                self.assertEqual(main.RepoControl.available_repositories(), ("alpha", "beta"))
                for options in ({}, {"repo": None}, {"repo": []}, {"repo": ""}):
                    with self.subTest(options=options), \
                            patch.object(main.os, "cpu_count", return_value=8), \
                            patch.object(main, "ProcessPoolExecutor", side_effect=ThreadPoolExecutor) as pool, \
                            patch.object(main, "_scan_repository", side_effect=self.scan) as scan:
                        analysis = main.RepositoryAnalysis(**options)
                        self.assertEqual(analysis.repo_names, ("alpha", "beta"))
                        self.assertEqual(analysis.run(), self.summaries)
                        self.assertEqual(list(analysis.repository_results), ["alpha", "beta"])
                        self.assertCountEqual([invocation.args[0] for invocation in scan.call_args_list],
                                              ["alpha", "beta"])
                        pool.assert_called_once_with(max_workers=2)

    def test_single_discovered_clone_uses_the_local_data_path(self):
        with TemporaryDirectory() as temp:
            data_dir = Path(temp)
            repo_dir, _, sha = self.init_repository(data_dir, "alpha")
            with patch.object(main.RepoControl, "DATA_DIR", data_dir), \
                    patch.object(main, "ProcessPoolExecutor") as pool:
                analysis = main.RepositoryAnalysis(max_workers=4)
                self.assertEqual(analysis.repo_names, ("alpha",))
                self.assertEqual(analysis.repo_control.repo_path, str(repo_dir))
                self.assertEqual(analysis.run()["alpha"]["test_functions"], 1)
                self.assertEqual(analysis.repository_results["alpha"].revision, sha)
                pool.assert_not_called()

    def test_default_selection_scans_real_local_clones_in_parallel(self):
        with TemporaryDirectory() as temp:
            data_dir = Path(temp)
            repos = {name: self.init_repository(data_dir, name) for name in ("alpha", "beta")}
            with patch.object(main.RepoControl, "DATA_DIR", data_dir):
                analysis = main.RepositoryAnalysis(repo=[], batch=True, max_workers=2)
                self.assertEqual(list(analysis.run()), ["alpha", "beta"])
                for name, (_, _, sha) in repos.items():
                    self.assertEqual(analysis.repository_results[name].revision, sha)
                    self.assertEqual(analysis.repository_results[name].statistics["test_functions"], 1)

    def test_parallel_scope_settings_and_exports_use_the_same_filtered_records(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            data = root / "data"
            for name in ("alpha", "beta", "gamma"):
                repo_dir, git, _ = self.init_repository(data, name)
                for folder in ("unit", "integration"):
                    path = repo_dir / "tests" / folder / "test_example.py"
                    path.parent.mkdir(parents=True)
                    path.write_text("def test_example():\n    assert True\n", encoding="utf-8")
                (repo_dir / "Makefile").write_text(
                    "test:\n\tpytest tests/ -m unit --ignore=tests/integration\n", encoding="utf-8"
                )
                git("add", "-f", ".")
                git("commit", "-qm", "Define test scope")

            with patch.object(main.RepoControl, "DATA_DIR", data):
                settings = {"alpha": ["tests/unit"], "beta": []}
                analysis = main.RepositoryAnalysis(
                    batch=True, max_workers=2,
                    exclude_folders=settings,
                )
                summaries = analysis.run()
                expected = {
                    "alpha": ("manual", "tests/unit", 2),
                    "beta": ("disabled", None, 3),
                    "gamma": ("automatic", "tests/integration", 2),
                }
                for name, (mode, skipped, count) in expected.items():
                    result = analysis.repository_results[name]
                    paths = {row["path"] for row in result.records}
                    self.assertEqual(summaries[name]["files"]["test_candidates"], count)
                    self.assertEqual(result.exclusion_report["mode"], mode)
                    self.assertEqual(result.exclusion_report["skipped_files"], int(skipped is not None))
                    self.assertIn("source.py", paths)
                    if skipped:
                        self.assertNotIn(skipped + "/test_example.py", paths)
                        self.assertEqual(result.exclusion_report["folders"][0]["folder"], skipped)
                self.assertEqual(analysis.run(), summaries)

                active = analysis.repository_results.copy()
                manual = {"alpha": ["tests/unit", "tests/integration"], "gamma": ["tests/unit"]}
                with patch.object(main, "ProcessPoolExecutor", wraps=ProcessPoolExecutor) as pool:
                    comparison = analysis.compare_exclusions(manual_exclude_folders=manual)
                    pool.assert_called_once_with(max_workers=2)
                self.assertEqual(list(comparison), ["alpha", "beta", "gamma"])
                self.assertEqual({
                    name: {mode: len(result.records) for mode, result in modes.items()}
                    for name, modes in comparison.items()
                }, {
                    "alpha": {"included": 4, "automatic": 3, "manual": 2},
                    "beta": {"included": 4, "automatic": 3, "manual": 4},
                    "gamma": {"included": 4, "automatic": 3, "manual": 3},
                })
                self.assertIs(comparison["beta"]["manual"], comparison["beta"]["included"])
                self.assertIs(comparison["gamma"]["automatic"], active["gamma"])
                self.assertNotIn("tests/unit/test_example.py",
                                 {record["path"] for record in comparison["gamma"]["manual"].records})
                self.assertIn("tests/integration/test_example.py",
                              {record["path"] for record in comparison["gamma"]["manual"].records})
                for name, modes in comparison.items():
                    self.assertTrue(all(result.revision == active[name].revision for result in modes.values()))
                    self.assertIs(analysis.repository_results[name], active[name])
                self.assertEqual(settings, {"alpha": ["tests/unit"], "beta": []})

                with patch.object(main, "ProcessPoolExecutor", side_effect=AssertionError("rescan")):
                    self.assertEqual(analysis.compare_exclusions(manual_exclude_folders=manual), comparison)
                    configured = analysis.compare_exclusions()
                    self.assertIs(configured["alpha"]["manual"], active["alpha"])
                    self.assertIs(configured["beta"]["manual"], active["beta"])
                    self.assertIs(configured["gamma"]["manual"], comparison["gamma"]["included"])
                    self.assertEqual(analysis.run(), summaries)
                    with patch.object(main, "write_summary_csv", wraps=main.write_summary_csv) as writer:
                        analysis.run(csv_summary=True, output_dir=root / "output")
                        writer.assert_called_once()
                    _, rows = self.rows(root / "output")
                    self.assertEqual(len(rows), 9)
                    self.assertEqual({(row["repo"], row["mode"]) for row in rows}, {
                        (name, mode) for name in expected for mode in ("included", "automatic", "manual")
                    })
                    for row in rows:
                        result = configured[row["repo"]][row["mode"]]
                        self.assertEqual(row["active"], str(result is active[row["repo"]]))
                        self.assertEqual(row["sha"], result.revision)
                        self.assertEqual(int(row["total"]), len(result.records))
                    self.assertEqual([p.name for p in (root / "output").iterdir()], ["summary.csv"])

    def test_manual_scope_on_external_contents_never_reads_git(self):
        sources = [
            ("tests/integration/test_x.py", "def test_x():\n    assert True\n"),
            ("tests/integration_extra/test_y.py", "def test_y():\n    assert True\n"),
            ("src/module.py", "x = 1\n"),
        ]
        analysis = main.RepositoryAnalysis(
            repo="alpha", contents=lambda: sources, exclude_folders=["tests/integration/"]
        )
        with patch.object(analysis.repo_control, "_git", side_effect=AssertionError("Git read")):
            self.assertEqual(analysis.run()["alpha"]["files"]["test_candidates"], 1)
            self.assertEqual(analysis.repository_results["alpha"].exclusion_report["skipped_files"], 1)
            analysis.repo_control.exclude_folders = []
            self.assertEqual(analysis.run()["alpha"]["files"]["test_candidates"], 2)
            self.assertEqual(analysis.repository_results["alpha"].exclusion_report["mode"], "disabled")

    def test_no_local_repositories_rejected_without_starting_workers(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            for data_dir in (root, root / "missing-data"):
                with self.subTest(data_dir=data_dir), \
                        patch.object(main.RepoControl, "DATA_DIR", data_dir), \
                        patch.object(main, "ProcessPoolExecutor") as pool:
                    self.assertEqual(main.RepoControl.available_repositories(), ())
                    for options in ({}, {"repo": None}, {"repo": []}, {"repo": ""}):
                        with self.subTest(options=options), self.assertRaises(ValueError):
                            main.RepositoryAnalysis(**options)
                    pool.assert_not_called()

    def test_explicit_path_takes_precedence_over_automatic_discovery(self):
        with TemporaryDirectory() as temp, \
                patch.object(main.RepoControl, "available_repositories", side_effect=AssertionError("discovery")), \
                patch.object(main, "ProcessPoolExecutor") as pool:
            repo_path = Path(temp) / "custom-repository"
            for repo in (None, [], "", "alpha"):
                with self.subTest(repo=repo):
                    analysis = main.RepositoryAnalysis(
                        repo=repo, repo_path=repo_path,
                        contents=[("test_example.py", "def test_example():\n    assert True\n")],
                    )
                    self.assertEqual(analysis.repo_control.repo_path, str(repo_path))
                    self.assertEqual(analysis.run()["custom-repository"]["test_functions"], 1)
                    self.assertEqual(list(analysis.repository_results), ["custom-repository"])
            pool.assert_not_called()

    def test_invalid_options_rejected_without_starting_workers(self):
        invalid = [
            {"repo": ["alpha", ""]}, {"repo": ["alpha", None]},
            {"repo": None, "contents": []}, {"repo": [], "contents": []},
            {"repo": ["alpha", "beta"], "repo_path": "custom/repo"},
            {"repo": ["alpha", "beta"], "contents": []},
            {"repo": "alpha", "max_workers": 0}, {"repo": "alpha", "max_workers": -1},
        ]
        with patch.object(main, "ProcessPoolExecutor") as pool:
            for options in invalid:
                with self.subTest(options=options), self.assertRaises(ValueError):
                    main.RepositoryAnalysis(**options)
            pool.assert_not_called()


if __name__ == "__main__":
    unittest.main()
