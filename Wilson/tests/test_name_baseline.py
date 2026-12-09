"""Verify the independent Vic-derived Baseline against real Git fixtures."""
import json
from pathlib import Path
import subprocess
import tempfile
import unittest

from COMMON.rq1_baseline import NameBaseline
from COMMON.rq1_python import index_python_modules
from COMMON.tools_repo import RepoTestAnalysis


class NameRulesTest(unittest.TestCase):
    def test_four_rules_layout_and_import_guard(self):
        paths = [
            "src/pkg/table/__init__.py", "src/pkg/table/decoder.py",
            "src/pkg/other/decoder.py", "src/pkg/rest/auth.py",
            "src/pkg/glue.py", "src/pkg/__init__.py",
        ]
        baseline = NameBaseline(paths, test_folders=["tests"], source_folders=["src/pkg"],
                                import_modules=index_python_modules(paths))
        examples = [
            ("tests/table/test_decoder.py", None, "same_name", "src/pkg/table/decoder.py"),
            ("tests/table/test_init.py", None, "test_init", "src/pkg/table/__init__.py"),
            ("tests/test_table.py", None, "same_name", "src/pkg/table/__init__.py"),
            ("tests/test_rest_auth.py", None, "name_as_path", "src/pkg/rest/auth.py"),
            ("tests/glue_profile_test.py", "from pkg import glue\n", "drop_last_word", "src/pkg/glue.py"),
            ("tests/test_glue_profile_extra.py", "from pkg.glue import validate\n", "drop_last_word", "src/pkg/glue.py"),
            ("tests/test_glue_profile.py", "import pkg.glue as glue\n", "drop_last_word", "src/pkg/glue.py"),
        ]
        for path, source, rule, module in examples:
            with self.subTest(path=path, rule=rule):
                match = baseline.match(path, source)
                self.assertEqual((match["link_status"], match["link_rule"], match["module_path"]),
                                 ("linked", rule, module))
        for source in (None, "import unrelated.glue", "# import pkg.glue", "import pkg.glue as",
                       "from pkg.glue.nonexistent import action"):
            with self.subTest(source=source):
                self.assertEqual(baseline.match("tests/test_glue_profile.py", source)["link_status"], "unmatched")
        self.assertEqual(baseline.match("tests/test_decoder.py")["link_status"], "ambiguous")
        self.assertEqual(baseline.match("tests/behavior.py")["link_status"], "unmatched")
        self.assertEqual(baseline.match("tests/TestDecoder.java")["link_status"], "unsupported")

    def test_first_ambiguous_rule_stops_later_unique_rule(self):
        baseline = NameBaseline(["x/rest_auth.py", "y/rest_auth.py", "z/rest/auth.py"],
                                test_folders=["tests"], source_folders=["."])
        result = baseline.match("tests/test_rest_auth.py")
        self.assertEqual((result["link_status"], result["link_rule"], result["module_path"]),
                         ("ambiguous", "same_name", None))
        self.assertEqual(result["candidate_paths"], ["x/rest_auth.py", "y/rest_auth.py"])

    def test_default_layout_uses_conventional_package_and_test_folders(self):
        baseline = NameBaseline(["src/pkg/__init__.py", "src/pkg/x/service.py", "src/pkg/y/service.py"])
        result = baseline.match("tests/x/test_service.py")
        self.assertEqual((result["link_status"], result["module_path"]), ("linked", "src/pkg/x/service.py"))

    def test_monorepo_project_identity_and_colocated_layout(self):
        paths = ["providers/google/src/airflow/providers/google/ads/hooks/base.py",
                 "providers/google/src/airflow/providers/google/cloud/hooks/base.py",
                 "providers/other/src/airflow/providers/google/ads/hooks/base.py",
                 "python/pyspark/ml/base.py", "python/pyspark/ml/connect/base.py",
                 "python/pyspark/sql/base.py",
                 "root/utils/__init__.py", "cli/src/cli/utils.py"]
        baseline = NameBaseline(paths, test_folders=["providers", "python/pyspark", "cli/tests"],
                                source_folders=["providers", "python/pyspark", "root", "cli/src/cli"])
        for test, module in [
            ("providers/google/tests/unit/google/ads/hooks/test_base.py", paths[0]),
            ("python/pyspark/ml/tests/test_base.py", paths[3]),
            ("cli/tests/test_utils.py", paths[-1]),
        ]:
            with self.subTest(test=test):
                match = baseline.match(test)
                self.assertEqual((match["link_status"], match["module_path"]), ("linked", module))
        # A project prefix alone or a global suffix match is not enough.
        self.assertEqual(baseline.match("providers/google/tests/unit/test_base.py")["link_status"], "ambiguous")
        self.assertEqual(baseline.match("tests/test_base.py")["link_status"], "ambiguous")


class BaselineGitTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.repo = Path(folder.name)
        self.git("init", "-q")
        self.git("config", "user.name", "Research test")
        self.git("config", "user.email", "test@example.invalid")
        self.git("config", "commit.gpgsign", "false")

    def git(self, *args):
        return subprocess.check_output(["git", "-C", str(self.repo), *args], text=True).strip()

    def commit(self, message, files):
        for name, content in files.items():
            path = self.repo / name
            if content is None:
                path.unlink()
            else:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(content, encoding="utf-8")
        self.git("add", "-A")
        self.git("commit", "-qm", message)
        return self.git("rev-parse", "HEAD")

    def compare(self, modes, **kwargs):
        return RepoTestAnalysis.compare_modes("example", self.repo, "HEAD", modes, allow_fetch=False,
                                              name_baseline_test_folders=["tests"],
                                              name_baseline_source_folders=["src/pkg"],
                                              **kwargs)

    def test_baseline_independent_from_verified_matches_and_mode_totals(self):
        self.commit("Implementation before test", {"src/pkg/logic.py": "def action(): return True\n",
                                                   "src/pkg/__init__.py": ""})
        t = self.commit("Test checks the logic module, despite its filename", {
            "tests/test_alias.py": "from pkg.logic import action\ndef test_action():\n    assert action()\n",
            "tests/test_absent.py": "def test_truth(): assert True\n",
            "tests/TestAlias.java": "class TestAlias {}\n",
        })
        m = self.commit("Add namesake module", {"src/pkg/alias.py": "def unrelated(): return False\n"})
        modes = {"included": {p: () for p in ("tests/test_alias.py", "tests/test_absent.py", "tests/TestAlias.java")},
                 "automatic": {"tests/test_alias.py": ()}, "manual": {}}
        prior_stats, prior_rows = self.compare(modes, include_pairs=True, target_basis="origin")
        stats, rows = self.compare(modes, include_pairs=True, target_basis="origin", name_baseline=True)
        for mode in modes:
            self.assertEqual({k: v for k, v in stats[mode].items() if k != "rq1_name_baseline"}, prior_stats[mode])
        self.assertEqual([{k: v for k, v in row.items() if k != "name_baseline"} for row in rows], prior_rows)
        baseline = stats["included"]["rq1_name_baseline"]
        self.assertEqual((baseline["selected"], baseline["linked"], baseline["unmatched"],
                          baseline["unsupported"], baseline["before"]), (3, 1, 1, 1, 1))
        self.assertEqual(baseline["rule_counts"], {"same_name": 1, "test_init": 0,
                                                   "name_as_path": 0, "drop_last_word": 0})
        self.assertEqual(stats["automatic"]["rq1_after"], 1)
        self.assertEqual(stats["automatic"]["rq1_name_baseline"]["selected"], 1)
        self.assertEqual(stats["manual"]["rq1_name_baseline"]["selected"], 0)
        record = next(row for row in rows if row["mode"] == "automatic")
        detail = json.loads(record["name_baseline"])
        self.assertEqual((detail["timing"], detail["test_add_commit"], detail["module_add_commit"]),
                         ("Before", t, m))
        self.assertEqual(detail["module_path"], "src/pkg/alias.py")
        self.assertEqual(json.loads(record["module_paths"]), ["src/pkg/logic.py"])
        matching_only, _ = self.compare(modes, include_timing=False, name_baseline=True)
        self.assertNotIn("rq1_name_baseline", matching_only["included"])

    def test_pr_supplement_keeps_same_and_verifies_local_ref(self):
        base = self.commit("Initial project", {"README.md": "Example", "src/pkg/__init__.py": ""})
        self.git("checkout", "-qb", "feature")
        t = self.commit("Test ahead of implementation", {
            "tests/test_alpha.py": "from pkg.alpha import run\ndef test_run():\n    assert run()\n",
        })
        m = self.commit("Implement module", {"src/pkg/alpha.py": "def run(): return True\n"})
        self.git("checkout", "--detach", base)
        self.git("merge", "--squash", "feature")
        squash = self.commit("New feature (#101)", {})
        modes = {"included": {"tests/test_alpha.py": ()}}
        stats, rows = self.compare(modes, name_baseline=True, include_pairs=True)
        self.assertEqual(stats["included"]["rq1_name_baseline"]["pr"]["unavailable"], 1)
        self.git("update-ref", "refs/pr/101", m)
        stats, rows = self.compare(modes, name_baseline=True, include_pairs=True)
        baseline = stats["included"]["rq1_name_baseline"]
        self.assertEqual((baseline["before"], baseline["same"], baseline["pr"]["before"]), (0, 1, 1))
        detail = json.loads(rows[0]["name_baseline"])
        self.assertEqual((detail["test_add_commit"], detail["module_add_commit"]), (squash, squash))
        self.assertEqual((detail["pr"]["test_add_commit"], detail["pr"]["module_add_commit"]), (t, m))
        # A PR number and local ref alone do not establish equivalent final trees.
        self.git("update-ref", "refs/pr/101", t)
        stats, _ = self.compare(modes, name_baseline=True)
        self.assertEqual(stats["included"]["rq1_name_baseline"]["pr"]["unavailable"], 1)


if __name__ == "__main__":
    unittest.main()
