"""Exercise filename discovery at a pinned revision and its union with Tree-sitter."""

import csv
import json
import subprocess
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.colors import to_hex

from COMMON.tools_pattern import MatchPattern
from Wilson.scripts.repository_analysis import RepositoryAnalysis, _rq1_paths


def git(repo, *args):
    return subprocess.run(
        ["git", "-C", str(repo), "-c", "user.name=Tests", "-c", "user.email=tests@example.invalid",
         "-c", "commit.gpgsign=false", "-c", "core.hooksPath=/dev/null", *args],
        check=True, capture_output=True, text=True,
    ).stdout.strip()


def commit_files(repo, files):
    for path, source in files.items():
        target = repo / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(source, encoding="utf-8")
    git(repo, "add", "-f", ".")
    git(repo, "commit", "-qm", "Add sources")
    return git(repo, "rev-parse", "HEAD")


class MatchPatternTest(unittest.TestCase):
    def test_discovery_charts_preserve_file_totals_and_report_detector_overlap(self):
        with TemporaryDirectory() as temp:
            repo = Path(temp) / "repo"
            repo.mkdir()
            git(repo, "init", "-q")
            pin = commit_files(repo, {
                "Makefile": "test:\n\tpytest tests/ --ignore=tests/integration\n",
                "src/service.py": "def service(): return True\n",
                "tests/test_both.py": "def test_ready():\n    assert True\n",
                "src/test_outside.py": "def test_algorithm():\n    assert solve() == 1\n",
                "tests/test_pattern.py": "def test_ready():\n    reload_package()\n",
                "tests/test_broken.py": "def test_ready(",
                "src/test/testData/TestCompletion.java": "class T { void run() { apply(Fi<caret>); } }",
                "tests/integration/test_store.py": "def test_store():\n    assert True\n",
                "tests/e2e/test_smoke.py": "def test_smoke():\n    reload_package()\n",
            })
            output = Path(temp) / "output"
            analysis = RepositoryAnalysis(
                repo_path=repo, revision=pin, batch=True, max_workers=1,
                patterns=["test_*.py"], test_folders=["tests"], exclude_folders=None,
            )
            manual = ["tests/e2e"]
            analysis.run(csv_summary=True, manual_exclude_folders=manual, output_dir=output)
            with (output / "summary.csv").open(encoding="utf-8-sig", newline="") as stream:
                rows = {row["mode"]: row for row in csv.DictReader(stream)}
            keys = ("other_parsed", "both_detectors", "tree_sitter_only", "pattern_only",
                    "parse_errors", "incomplete_artifacts")
            self.assertEqual(
                {mode: [int(row[key]) for key in keys] for mode, row in rows.items()},
                {"included": [1, 2, 1, 2, 1, 1],
                 "automatic": [1, 1, 1, 2, 1, 1],
                 "manual": [1, 2, 1, 1, 1, 1]},
            )
            figures = analysis.graph_results(
                draw_files=True, draw_exclusions=False, draw_test_exclusions=True,
                manual_exclude_folders=manual, output_dir=output,
            )
            try:
                self.assertEqual(set(figures), {"files", "test_exclusions"})
                for name, modes in (("files", ("automatic",)),
                                    ("test_exclusions", ("included", "automatic", "manual"))):
                    ax = figures[name].axes[0]
                    self.assertEqual([item.get_text() for item in ax.get_legend().get_texts()],
                                     ["Others", "Both detectors", "Tree-sitter only (TS)",
                                      "Path pattern only (PP)", "Parse errors", "Incomplete files"])
                    counts = [[int(rows[mode][key]) for mode in modes] for key in keys]
                    self.assertEqual([[bar.get_height() for bar in group] for group in ax.containers],
                                     counts)
                    self.assertEqual([[bar.get_y() for bar in group] for group in ax.containers],
                                     [[sum(counts[i][j] for i in range(layer)) for j in range(len(modes))]
                                      for layer in range(len(keys))])
                    self.assertEqual([sum(series) for series in zip(*counts)],
                                     [int(rows[mode]["total"]) for mode in modes])
                    self.assertEqual([to_hex(group[0].get_facecolor()) for group in ax.containers[1:4]],
                                     ["#b5d98a", "#77bfbb", "#f3ce77"])
                    self.assertEqual([sum(counts[i][j] for i in (1, 2, 3)) for j in range(len(modes))],
                                     [int(rows[mode]["test_candidates"]) for mode in modes])
                self.assertTrue((output / "test_file_counts.png").is_file())
                self.assertTrue((output / "test_file_exclusion_counts.png").is_file())
            finally:
                for figure in figures.values():
                    plt.close(figure)

    def test_bare_clone_uses_pinned_paths_basename_globs_and_directory_boundaries(self):
        with TemporaryDirectory() as temp:
            repo = Path(temp) / "project"
            repo.mkdir()
            git(repo, "init", "-q")
            files = [
                "qa/test_api.py", "qa/nested/api_test.py", "qa/nested/test_api_test.py",
                "qa/test_api.py.d/helper.py", "qa/test_api.py.txt", "qa_extra/test_api.py",
                "qa/integration/test_store.py", "qa/integration_extra/test_store.py",
            ]
            pin = commit_files(repo, {path: "# example\n" for path in files})
            commit_files(repo, {"qa/test_later.py": "# new at HEAD\n"})
            bare = Path(temp) / "example" / "upstream.git"
            bare.parent.mkdir()
            git(repo, "clone", "--bare", "--quiet", str(repo), str(bare))
            matcher = MatchPattern(
                repo_path=bare, revision=pin, batch=True, patterns=["test_*.py", "*_test.py"],
                test_folders=["qa"], exclude_folders=["qa/integration"],
            )
            self.assertEqual(matcher.get_test_files(), [
                "qa/integration_extra/test_store.py", "qa/nested/api_test.py",
                "qa/nested/test_api_test.py", "qa/test_api.py",
            ])

    def test_pattern_only_unit_and_tree_sitter_only_files_enter_rq1_once(self):
        with TemporaryDirectory() as temp:
            repo = Path(temp)
            git(repo, "init", "-q")
            commit_files(repo, {
                # The unit command explicitly collects a file outside pytest's default globs.
                "Makefile": "test:\n\tpytest tests/ tests/case_external.py -m unit --ignore=tests/integration\n",
                "tests/conftest.py": (
                    "EXTERNAL = {'integration'}\n"
                    "def pytest_collection_modifyitems(items):\n"
                    "    for item in items:\n"
                    "        if not any(mark.name in EXTERNAL for mark in item.iter_markers()):\n"
                    "            item.add_marker('unit')\n"
                ),
                "tests/test_reload.py": "def test_reload():\n    reload_package()\n",
                "tests/case_external.py": (
                    "import pytest\n@pytest.mark.integration\ndef test_service():\n    request_resource()\n"
                ),
                "tests/test_both.py": "def test_result():\n    assert result() == 1\n",
                "tests/greeting_spec.rb": 'RSpec.describe("greeting") { it { expect(message).to eq("hi") } }\n',
                "src/test_outside.py": "def test_algorithm():\n    assert solve() == 1\n",
                "tests/integration/test_store.py": "def test_store():\n    connect()\n",
            })
            patterns = ["test_*.py", "case_*.py", "*_spec.rb"]
            analysis = RepositoryAnalysis(
                repo_path=repo, patterns=patterns, test_folders=["tests"], exclude_folders=None,
                target_basis="origin",
            )
            modes = analysis.compare_exclusions(manual_exclude_folders=["tests/integration"])
            automatic = modes[repo.name]["automatic"]
            records = {record["path"]: record for record in automatic.records}
            finder = MatchPattern(repo_path=repo, patterns=patterns, test_folders=["tests"], exclude_folders=None)
            self.assertCountEqual(finder.get_test_files(), [
                path for path, record in records.items() if record.get("pattern_match")
            ])
            self.assertTrue(records["tests/test_both.py"]["pattern_match"])
            self.assertEqual(records["tests/test_both.py"]["test_functions"], ["test_result"])
            self.assertTrue(records["tests/test_reload.py"]["pattern_match"])
            self.assertEqual(records["tests/test_reload.py"]["test_functions"], [])
            self.assertTrue(records["tests/greeting_spec.rb"]["pattern_match"])
            self.assertEqual(records["tests/greeting_spec.rb"]["test_functions"], [])
            self.assertEqual(records["tests/case_external.py"]["pytest_items"], {"test_service": "non_unit"})
            self.assertFalse(records["src/test_outside.py"].get("pattern_match", False))
            self.assertNotIn("tests/integration/test_store.py", records)
            self.assertEqual(automatic.statistics["files"]["test_candidates"], 5)
            self.assertEqual(automatic.statistics["test_functions"], 2)
            self.assertEqual(set(_rq1_paths(automatic)), {
                "tests/test_reload.py", "tests/test_both.py", "src/test_outside.py", "tests/greeting_spec.rb",
            })
            self.assertIn("tests/integration/test_store.py", _rq1_paths(modes[repo.name]["included"]))

            analysis.run(csv_pairs=True, manual_exclude_folders=["tests/integration"], output_dir=repo / "output")
            with (repo / "output/pairs.csv").open(encoding="utf-8-sig", newline="") as stream:
                rows = [row for row in csv.DictReader(stream) if row["mode"] == "automatic"]
            self.assertCountEqual([row["test_path"] for row in rows], _rq1_paths(automatic))
            ruby = next(row for row in rows if row["test_path"] == "tests/greeting_spec.rb")
            self.assertEqual(ruby["file_timing"], "Unresolved")

    def test_origin_distinguishes_test_dependencies_from_older_production_files(self):
        with TemporaryDirectory() as temp:
            repo = Path(temp)
            git(repo, "init", "-q")
            commit_files(repo, {
                "case_helper.py": "def answer(): return 1\ndef test_helper(): run_checks()\n",
                "case_reused.py": "def original(): return 2\n",
                "role.py": "def service(): return 3\n",
            })
            git(repo, "mv", "case_helper.py", "temporary.py")
            commit_files(repo, {
                "test_temporary.py": "from temporary import answer\ndef test_it(): assert answer() == 1\n",
                "test_reused.py": "from case_reused import original\ndef test_it(): assert original() == 2\n",
                "test_role.py": "from role import service\ndef test_it(): assert service() == 3\n",
            })
            git(repo, "mv", "temporary.py", "case_util.py")
            git(repo, "mv", "role.py", "case_role.py")
            git(repo, "rm", "case_reused.py")
            git(repo, "commit", "-qm", "Rename two files and retire the old production path")
            commit_files(repo, {
                "case_role.py": "def service(): return 3\ndef test_service(): exercise_service()\n",
                "case_reused.py": "def test_replacement(): perform_action()\n",
            })
            analysis = RepositoryAnalysis(repo_path=repo, patterns=["case_*.py"], target_basis="origin", max_workers=1)
            analysis.run(csv_pairs=True, csv_summary=True, csv_RQ1=True, output_dir=repo / "out")
            with (repo / "out/pairs.csv").open(encoding="utf-8-sig", newline="") as stream:
                rows = {row["test_path"]: row for row in csv.DictReader(stream) if row["mode"] == "included"}
            self.assertEqual(rows["case_util.py"]["discovery_source"], "pattern")
            client = rows["test_temporary.py"]
            self.assertEqual(client["discovery_source"], "tree_sitter")
            self.assertEqual((client["file_timing"], json.loads(client["module_paths"])), ("Unresolved", []))
            self.assertEqual(json.loads(client["candidate_paths"]), [])
            self.assertTrue(any(row.get("test_dependency") == "temporary.py" for row in json.loads(client["evidence"])))
            for test, module in [("test_reused.py", "case_reused.py"), ("test_role.py", "role.py")]:
                self.assertEqual((rows[test]["file_timing"], json.loads(rows[test]["module_paths"])), ("After", [module]))
            with (repo / "out/summary.csv").open(encoding="utf-8-sig", newline="") as stream:
                baseline = next(row for row in csv.DictReader(stream) if row["mode"] == "included")
            self.assertEqual((baseline["pattern_only"], baseline["tree_sitter_only"], baseline["both_detectors"]),
                             ("3", "3", "0"))

    def test_serial_and_parallel_workers_keep_per_repo_rules_and_revisions(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            clones = {"library": root / "first", "plugin": root / "second"}
            pins = {}
            for name, repo in clones.items():
                repo.mkdir()
                git(repo, "init", "-q")
                pins[name] = commit_files(repo, {
                    "qa/check_api.py": "def test_request():\n    send_request()\n",
                    "qa/api_case.py": "def test_request():\n    send_request()\n",
                    "suite/check_api.py": "def test_request():\n    send_request()\n",
                    "suite/api_case.py": "def test_request():\n    send_request()\n",
                    "src/test_math.py": "def test_sum():\n    assert total() == 4\n",
                })
                commit_files(repo, {"qa/check_later.py": "# later\n", "suite/later_case.py": "# later\n"})

            expected = {
                "library": {"qa/check_api.py", "src/test_math.py"},
                "plugin": {"suite/api_case.py", "src/test_math.py"},
            }
            for workers in (1, 2):
                with self.subTest(workers=workers):
                    analysis = RepositoryAnalysis(
                        repo=clones, revision=pins, batch=True, max_workers=workers,
                        patterns={"library": ["check_*.py"], "plugin": ["*_case.py"]},
                        test_folders={"library": ["qa"], "plugin": ["suite"]},
                    )
                    summaries = analysis.run()
                    for name, result in analysis.repository_results.items():
                        self.assertEqual(result.revision, pins[name])
                        self.assertEqual(set(_rq1_paths(result)), expected[name])
                        self.assertEqual(summaries[name]["files"]["test_candidates"], 2)
                        self.assertEqual(summaries[name]["test_functions"], 1)
                    self.assertEqual(set(analysis.repository_results), set(expected))


if __name__ == "__main__":
    unittest.main()
