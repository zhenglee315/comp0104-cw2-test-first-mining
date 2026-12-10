"""Shared, test-only research scope survives all suite policies and archives."""
import csv
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from COMMON.research_scope import normalize_research_exclusions, research_rule_counts
from Wilson.scripts.repository_analysis import RepositoryAnalysis, _rq1_paths
from Wilson.tests.test_language_scope import commit, git


def rule(path, kind="folder", reason="developer_tooling"):
    return {"path": path, "kind": kind, "reason": reason}


class ResearchScopeTests(unittest.TestCase):
    def test_validation_and_exact_nonoverlapping_rule_counts(self):
        settings = {"repo": [rule("tools/tests"), rule("cases/test_example.py", "file"),
                             rule("absent/tests")]}
        normalized = normalize_research_exclusions(settings)
        counts = research_rule_counts(
            ["tools/tests/test_a.py", "tools/tests/test_a.py", "tools/tests-other/test_b.py",
             "cases/test_example.py", "cases/test_other.py"], normalized["repo"])
        self.assertEqual([r["excluded_files"] for r in counts], [1, 1, 0])
        self.assertEqual(normalized, settings)
        for values in (
            [rule("../foo")], [rule("/foo")], [rule(".")], [rule("a/*")],
            [rule("a"), rule("a/b.py", "file")], [rule("a"), rule("a")],
            [rule("a", "invalid")], [rule("a", reason="unknown")],
        ):
            with self.subTest(rules=values):
                with self.assertRaises(ValueError):
                    normalize_research_exclusions({"repo": values})

    def test_excluded_nonstandard_candidate_does_not_become_a_production_target(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            repo = root / "repo"
            repo.mkdir()
            git(repo, "init", "-q")
            pin = commit(repo, {
                "src/checks.py": "def ready(): return True\n",
                "tests/test_checks.py": "from src.checks import ready\ndef test_ready(): assert ready()\n",
            })
            analysis = RepositoryAnalysis(
                repo={"fixture": repo}, revision=pin, languages=["python"], allow_fetch=False,
                methods=["assertion", "baseline"], patterns=["test_*.py", "checks.py"],
                research_exclusions={"fixture": [rule("src/checks.py", "file")]},
            )
            analysis.run(csv_summary=True, csv_RQ1=True, csv_pairs=True, output_dir=root / "results")
            with (root / "results/summary.csv").open(encoding="utf-8", newline="") as stream:
                rows = list(csv.DictReader(stream))
            self.assertEqual(len(rows), 3)
            for row in rows:
                self.assertEqual(row["test_candidates"], "2")
                self.assertEqual(row["research_scope_excluded_files"], "1")
                self.assertEqual(row["rq1_selected"], "1")
                self.assertEqual(row["rq1_matched"], "0")
                self.assertEqual(json.loads(row["rq1_name_baseline"])["linked"], 0)

    def test_all_methods_and_modes_share_research_scope_but_raw_discovery_stays_separate(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            repo = root / "repo"
            repo.mkdir()
            git(repo, "init", "-q")
            pin = commit(repo, {
                "src/reader.py": "def read(): return True\n",
                "tests/test_reader.py": "from src.reader import read\ndef test_read(): assert read()\n",
                "tests/test_policy.py": "def test_policy(): assert True\n",
                "tests/fixtures/test_fixture.py": "def test_fixture(): assert True\n",
                "tools/tests/test_tool.py": "def test_tool(): assert True\n",
                "pyproject.toml": '[tool.pytest]\nnorecursedirs = ["tests/fixtures", "src"]\n',
            })
            policy = {"fixture": [
                rule("tests/fixtures", reason="fixture_only"),
                rule("tools/tests"),
                rule("tests/test_policy.py", "file", "repository_policy"),
                rule("absent/tests"),
            ], "inactive": [rule("elsewhere")]}
            analysis = RepositoryAnalysis(
                repo={"fixture": repo}, revision={"fixture": pin}, allow_fetch=False,
                languages=["python"], patterns=["test_*.py"], test_folders=["."],
                methods=["assertion", "baseline"], target_basis="snapshot",
                research_exclusions=policy,
            )
            analysis.run(csv_summary=True, csv_RQ1=True, csv_pairs=True,
                         manual_exclude_folders={"fixture": ["tools/tests"]},
                         output_dir=root / "results", json_output_dir=root / "history")
            # Discovery and language inventory are not filtered by research selection.
            self.assertEqual(analysis.language_composition()["fixture"]["python"], 5)
            scans = analysis.exclusion_comparison_results["fixture"]
            self.assertEqual([scans[m].statistics["files"]["test_candidates"]
                              for m in ("included", "automatic", "manual")], [4, 3, 3])
            for result in scans.values():
                self.assertEqual(set(_rq1_paths(result)), {"tests/test_reader.py"})
            archive = analysis.last_run_archive
            summary = json.loads((archive / "summary.json").read_text())
            counts = {r["mode"]: r for r in summary}
            for mode, expected, by_rule in (
                ("included", 3, [1, 1, 1, 0]), ("automatic", 2, [0, 1, 1, 0]),
                ("manual", 2, [1, 0, 1, 0]),
            ):
                row = counts[mode]
                self.assertEqual(row["rq1_selected"], 1)
                self.assertEqual(row["rq1_name_baseline"]["selected"], 1)
                self.assertEqual(row["research_scope_excluded_files"], expected)
                self.assertEqual(row["rq1_scope_excluded_files"], expected)
                self.assertEqual([r["excluded_files"] for r in row["research_scope_rules"]], by_rule)
            with (archive / "pairs.csv").open(encoding="utf-8", newline="") as stream:
                pairs = list(csv.DictReader(stream))
            self.assertEqual(len(pairs), 3)
            self.assertEqual({r["test_path"] for r in pairs}, {"tests/test_reader.py"})
            self.assertTrue(all(r["name_baseline"] for r in pairs))
            payload = json.loads((archive / "run.json").read_text())
            manifest = json.loads((archive / "manifest.json").read_text())
            index = json.loads((archive.parent / "index.json").read_text())
            self.assertEqual(payload["researchExclusions"], policy)
            self.assertEqual(manifest["metadata"]["researchExclusions"], policy)
            self.assertEqual(index["runs"][0]["researchExclusions"], policy)


if __name__ == "__main__":
    unittest.main()
