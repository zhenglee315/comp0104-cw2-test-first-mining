"""Language-cohort selection and independent repository composition regressions."""

import csv
import json
import subprocess
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import matplotlib
matplotlib.use("Agg")
from matplotlib import pyplot as plt
from matplotlib.container import BarContainer

from Wilson.scripts import repository_analysis as main
from Wilson.scripts.repository_analysis import RepositoryAnalysis, _rq1_paths


def git(repo, *args):
    return subprocess.run(
        ["git", "-C", str(repo), "-c", "user.name=Research tests", "-c", "user.email=test@example.invalid",
         "-c", "commit.gpgsign=false", "-c", "core.hooksPath=/dev/null", *args],
        check=True, capture_output=True, text=True,
    ).stdout.strip()


def commit(repo, files):
    for name, source in files.items():
        path = repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(source, encoding="utf-8")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "Add sources")
    return git(repo, "rev-parse", "HEAD")


PYTHON_TEST = "def test_ready():\n    assert True\n"
JAVA_TEST = "class ApiTest { @Test void verifies() { assert true; } }\n"
WEB_TEST = 'test("ready", () => { expect(1).toBe(1); });\n'
TSX_TEST = 'test("view", () => { expect(<div/>).toBeDefined(); });\n'
SOURCES = {
    "src/service.py": "def ready(): return True\n",
    "tests/test_ready.py": PYTHON_TEST,
    "tests/test_upper.PY": PYTHON_TEST,
    "tests/test_pattern.py": "def test_reload():\n    reload_package()\n",
    "tests/ApiTest.java": JAVA_TEST,
    "tests/ready.test.js": WEB_TEST,
    "tests/ready.test.ts": WEB_TEST,
    "tests/view.test.tsx": TSX_TEST,
    "tests/test_ruby.rb": 'RSpec.describe("ready") {}\n',
    "tests/integration/test_store.py": PYTHON_TEST,
    "tests/integration/StoreTest.java": JAVA_TEST,
    "README.md": "Repository documentation\n",
}
PATTERNS = ["test_*.py", "test_*.rb", "*Test.java", "*.test.*"]


class LanguageScopeTest(unittest.TestCase):
    def custom(self, languages=None, patterns=PATTERNS):
        return RepositoryAnalysis(
            repo="example", contents=list(SOURCES.items()), patterns=patterns,
            test_folders=["tests"], exclude_folders=[], languages=languages,
        )

    @staticmethod
    def records(result):
        return {record["path"]: record for record in result.records}

    def test_empty_language_options_preserve_unrestricted_scan_and_pattern_only_files(self):
        baseline = self.custom()
        expected = baseline.run()
        paths = self.records(baseline.repository_results["example"])
        self.assertIn("tests/test_ruby.rb", paths)
        self.assertTrue(paths["tests/test_ruby.rb"]["pattern_match"])
        self.assertEqual(paths["tests/test_ruby.rb"]["test_functions"], [])
        for languages in (None, [], [""], ["", ""], ["  ", "\t"]):
            with self.subTest(languages=languages):
                analysis = self.custom(languages)
                self.assertEqual(analysis.run(), expected)
                result = analysis.repository_results["example"]
                self.assertIsNone(result.languages)
                self.assertEqual(self.records(result), paths)

    def test_normalisation_and_shared_filter_for_both_detection_methods(self):
        analysis = self.custom([" Python ", "", "JAVA", "python"])
        analysis.run()
        result = analysis.repository_results["example"]
        self.assertEqual(result.languages, ("python", "java"))
        paths = self.records(result)
        expected = {path for path in SOURCES if Path(path).suffix.lower() in {".py", ".java"}}
        self.assertEqual(set(paths), expected)
        self.assertIn("tests/test_pattern.py", _rq1_paths(result))  # admitted by filename only
        self.assertIn("tests/test_upper.PY", _rq1_paths(result))  # case-insensitive suffix + syntax
        self.assertIn("tests/ApiTest.java", _rq1_paths(result))
        self.assertNotIn("src/service.py", _rq1_paths(result))
        # The filter is also used when the pattern detector is disabled.
        syntax_only = self.custom(["Python", "JAVA"], patterns=[])
        syntax_only.run()
        syntax_result = syntax_only.repository_results["example"]
        self.assertEqual(set(self.records(syntax_result)), expected)
        self.assertNotIn("tests/test_pattern.py", _rq1_paths(syntax_result))
        for unknown in (["pythno"], ["python", "unknown-language"]):
            with self.subTest(unknown=unknown), self.assertRaises(ValueError):
                self.custom(unknown)

    def test_typescript_language_includes_ts_and_tsx_but_not_javascript(self):
        analysis = self.custom(["TypeScript"])
        analysis.run()
        result = analysis.repository_results["example"]
        self.assertEqual(result.languages, ("typescript",))
        self.assertEqual(set(self.records(result)), {"tests/ready.test.ts", "tests/view.test.tsx"})
        self.assertEqual(set(_rq1_paths(result)), {"tests/ready.test.ts", "tests/view.test.tsx"})

    def test_custom_exclusion_modes_count_only_language_eligible_paths(self):
        analysis = self.custom(["Python"])
        modes = analysis.compare_exclusions(manual_exclude_folders=["tests/integration"])["example"]
        expected = {path for path in SOURCES if Path(path).suffix.lower() == ".py"}
        for mode in ("included", "automatic", "manual"):
            with self.subTest(mode=mode):
                result = modes[mode]
                paths = self.records(result)
                self.assertEqual(result.languages, ("python",))
                self.assertEqual(set(paths), expected - ({"tests/integration/test_store.py"} if mode == "manual" else set()))
                self.assertEqual(result.exclusion_report["skipped_files"], 1 if mode == "manual" else 0)

    def test_parallel_workers_and_all_exclusion_modes_keep_same_scope(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            repos = {name: root / name for name in ("alpha", "beta")}
            revisions = {}
            for name, repo in repos.items():
                repo.mkdir()
                git(repo, "init", "-q")
                revisions[name] = commit(repo, {
                    "Makefile": "test:\n\tpytest tests/ --ignore=tests/integration\n",
                    "tests/test_ready.py": PYTHON_TEST,
                    "tests/ApiTest.java": JAVA_TEST,
                    "tests/integration/test_store.py": PYTHON_TEST,
                    "tests/integration/StoreTest.java": JAVA_TEST,
                })
                commit(repo, {"tests/test_future.py": PYTHON_TEST})
            outputs = []
            for workers in (1, 2):
                analysis = RepositoryAnalysis(
                    repo=repos, revision=revisions, languages=["python"], max_workers=workers,
                    batch=True, patterns=PATTERNS, test_folders=["tests"],
                )
                modes = analysis.compare_exclusions(manual_exclude_folders=["tests/integration"])
                for name, repo_modes in modes.items():
                    for mode, result in repo_modes.items():
                        self.assertEqual((result.revision, result.languages), (revisions[name], ("python",)))
                        retained = {"tests/test_ready.py"}
                        if mode == "included":
                            retained.add("tests/integration/test_store.py")
                        self.assertEqual(set(self.records(result)), retained)
                        self.assertEqual(result.exclusion_report["skipped_files"], 0 if mode == "included" else 1)
                outputs.append({name: {mode: result.statistics for mode, result in repo_modes.items()}
                                for name, repo_modes in modes.items()})
            self.assertEqual(outputs[0], outputs[1])

    def test_rq1_python_cohort_retains_config_fixture_and_origin_history(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            repo = root / "repo"
            repo.mkdir()
            git(repo, "init", "-q")
            module = "src/pkg/service.py"
            earlier = commit(repo, {
                module: "class Service:\n    def ready(self): return True\n",
                "Makefile": "test:\n\tpytest tests/ -m unit --ignore=tests/integration\n",
            })
            test_path = "tests/test_service.py"
            pin = commit(repo, {
                "tests/conftest.py": (
                    "import pytest\nfrom pkg.service import Service\n"
                    "EXTERNAL = {'integration'}\n"
                    "def pytest_collection_modifyitems(items):\n"
                    "    for item in items:\n"
                    "        if not any(mark.name in EXTERNAL for mark in item.iter_markers()):\n"
                    "            item.add_marker('unit')\n"
                    "@pytest.fixture\ndef actor():\n    return Service()\n"
                ),
                test_path: "def test_behavior(actor):\n    assert actor.ready()\n",
                "tests/test_external.py": "import pytest\n@pytest.mark.integration\ndef test_external():\n    assert True\n",
                "tests/integration/test_io.py": PYTHON_TEST,
                "tests/ApiTest.java": JAVA_TEST,
            })
            output = root / "reports"
            analysis = RepositoryAnalysis(
                repo_path=repo, revision=pin, languages=[" PYTHON "], target_basis="origin",
                patterns=PATTERNS, test_folders=["tests"], batch=True,
            )
            analysis.run(csv_summary=True, csv_RQ1=True, csv_pairs=True, output_dir=output,
                         manual_exclude_folders=["tests/integration"])
            with (output / "summary.csv").open(encoding="utf-8-sig", newline="") as stream:
                summary = {row["mode"]: row for row in csv.DictReader(stream)}
            self.assertEqual(json.loads(summary["automatic"]["languages"]), ["python"])
            self.assertEqual(int(summary["automatic"]["rq1_selected"]), 1)
            self.assertEqual(int(summary["automatic"]["rq1_scope_excluded_files"]), 1)
            self.assertEqual(int(summary["automatic"]["excluded_files"]), 1)
            with (output / "pairs.csv").open(encoding="utf-8-sig", newline="") as stream:
                rows = list(csv.DictReader(stream))
            self.assertTrue(all(row["test_path"].endswith(".py") for row in rows))
            automatic, = [row for row in rows if row["mode"] == "automatic"]
            self.assertEqual(automatic["test_path"], test_path)
            self.assertEqual((automatic["match_status"], automatic["file_timing"]), ("Matched", "After"))
            self.assertEqual(json.loads(automatic["module_paths"]), [module])
            edge, = json.loads(automatic["module_results"])
            self.assertEqual((edge["test_add_commit"], edge["module_add_commit"]), (pin, earlier))

    def test_java_test_can_still_resolve_scala_production_evidence(self):
        # The selected language limits the test/source cohort, not the module index.
        with TemporaryDirectory() as temp:
            root = Path(temp)
            repo = root / "repo"
            repo.mkdir()
            git(repo, "init", "-q")
            module = "src/main/scala/sample/Calculator.scala"
            earlier = commit(repo, {module: "package sample\nclass Calculator { def compute(): Int = 7 }\n"})
            test_path = "tests/CalculatorTest.java"
            pin = commit(repo, {test_path: (
                "package tests;\nimport sample.Calculator;\n"
                "import org.junit.jupiter.api.Test;\n"
                "import static org.junit.jupiter.api.Assertions.assertEquals;\n"
                "class CalculatorTest { @Test void computes() { Calculator calc = new Calculator(); "
                "int value = calc.compute(); assertEquals(7, value); } }\n"
            )})
            output = root / "reports"
            analysis = RepositoryAnalysis(repo_path=repo, revision=pin, target_basis="origin",
                                          languages=["java"], exclude_folders=[], max_workers=1)
            analysis.run(csv_summary=True, csv_RQ1=True, csv_pairs=True, output_dir=output)
            self.assertEqual(set(self.records(analysis.repository_results[repo.name])), {test_path})
            with (output / "pairs.csv").open(encoding="utf-8-sig", newline="") as stream:
                rows = list(csv.DictReader(stream))
            self.assertTrue(rows)
            for row in rows:
                with self.subTest(mode=row["mode"]):
                    self.assertEqual((row["test_path"], row["match_status"], row["file_timing"]),
                                     (test_path, "Matched", "After"))
                    self.assertEqual(json.loads(row["module_paths"]), [module])
                    edge, = json.loads(row["module_results"])
                    self.assertEqual((edge["test_add_commit"], edge["module_add_commit"]), (pin, earlier))


class LanguageCompositionTest(unittest.TestCase):
    def test_global_counts_ignore_language_filter_exclusions_and_later_commits(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            repo = root / "repo"
            repo.mkdir()
            git(repo, "init", "-q")
            (repo / "alias.py").symlink_to("test.py")
            pin = commit(repo, {
                "test.py": PYTHON_TEST,
                "tests/integration/test_store.py": PYTHON_TEST,
                "ApiTest.java": JAVA_TEST,
                "view.ts": WEB_TEST,
                "view.tsx": TSX_TEST,
                "main.js": WEB_TEST,
                "README.md": "Documentation\n",
                "Makefile": "test:\n\tpytest tests/ --ignore=tests/integration\n",
            })
            commit(repo, {"future.java": JAVA_TEST})
            (repo / "untracked.go").write_text("package test\n")
            expected = {"python": 2, "java": 1, "typescript": 2, "javascript": 1, "other": 2}
            analysis = RepositoryAnalysis(repo_path=repo, revision=pin, languages=["python"],
                                          exclude_folders=["tests/integration"])
            output = root / "reports"
            with patch.object(main, "plot_language_composition", wraps=main.plot_language_composition) as plot:
                analysis.run(draw_languages=True, output_dir=output)
                plot.assert_called_once()
                self.assertEqual(dict(plot.call_args.args[0][repo.name]), expected)
                self.assertEqual(plot.call_args.kwargs["languages"], ("python",))
            self.assertTrue((output / "repository_language_composition.png").is_file())
            self.assertEqual(dict(analysis.language_composition()[repo.name]), expected)
            figures = analysis.graph_results(draw_languages=True, draw_files=True, draw_exclusions=False,
                                             draw_test_exclusions=False)
            try:
                self.assertEqual(list(figures), ["languages", "files"])
            finally:
                for figure in figures.values():
                    plt.close(figure)
                plt.close("all")

    def test_custom_sources_composition_is_unfiltered(self):
        analysis = RepositoryAnalysis(repo="example", contents=list(SOURCES.items()),
                                      languages=["java"], exclude_folders=["tests/integration"])
        analysis.run()
        self.assertEqual(dict(analysis.language_composition()["example"]), {
            "python": 5, "java": 2, "javascript": 1, "typescript": 2, "other": 2,
        })

    def test_composition_hatches_only_selected_language_segments(self):
        # Unique widths identify the series independently of display-name choices.
        counts = {"repo": {"python": 2, "java": 3, "typescript": 5, "other": 7}}
        for scope, selected in ((None, set()), (("python", "java"), {2, 3})):
            with self.subTest(scope=scope):
                figure = main.plot_language_composition(counts, languages=scope)
                try:
                    patches = [patch for container in figure.axes[0].containers
                               if isinstance(container, BarContainer) for patch in container
                               if patch.get_width() > 0]
                    self.assertEqual(sorted(patch.get_width() for patch in patches), [2, 3, 5, 7])
                    self.assertEqual({patch.get_width() for patch in patches if patch.get_hatch()}, selected)
                    self.assertTrue(all("/" in patch.get_hatch() or "\\" in patch.get_hatch()
                                        for patch in patches if patch.get_hatch()))
                finally:
                    plt.close(figure)


if __name__ == "__main__":
    unittest.main()
