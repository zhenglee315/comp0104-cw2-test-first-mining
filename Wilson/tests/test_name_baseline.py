"""Verify the independent Vic-derived Baseline against real Git fixtures."""
import json
from pathlib import Path
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from COMMON.rq1_baseline import NameBaseline
from COMMON.rq1_python import index_python_modules
from COMMON.tools_repo import RepoTestAnalysis, normalize_rq1_methods


class NameRulesTest(unittest.TestCase):
    def test_method_selection_normalization_and_legacy_flag(self):
        self.assertEqual(normalize_rq1_methods(), ("assertion",))
        self.assertEqual(normalize_rq1_methods(name_baseline=False), ("assertion",))
        self.assertEqual(normalize_rq1_methods(name_baseline=True), ("assertion", "baseline"))
        self.assertEqual(normalize_rq1_methods(["baseline"]), ("baseline",))
        self.assertEqual(normalize_rq1_methods(["baseline", "assertion", "baseline"]),
                         ("assertion", "baseline"))
        for invalid in ([], "baseline", ["unknown"], [1], {"baseline": True}):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                normalize_rq1_methods(invalid)
        with self.assertRaises(ValueError):
            normalize_rq1_methods(["assertion"], name_baseline=True)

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

    def test_similarity_resolves_prior_ambiguity_and_accepts_zero_call_import(self):
        paths = ["x/rest_auth.py", "y/rest_auth.py", "z/rest/auth.py", "pkg/reader.py"]
        baseline = NameBaseline(paths, import_modules={"x.rest_auth": (paths[0],), "pkg.reader": (paths[-1],)})
        link = baseline.match("tests/test_rest_auth.py", "from x import rest_auth\n")
        self.assertEqual((link["link_status"], link["link_rule"], link["module_path"]),
                         ("linked", "similar_name", paths[0]))
        self.assertEqual((link["former_name_status"], link["former_name_rule"]), ("ambiguous", "same_name"))
        self.assertEqual(link["former_name_candidates"], paths[:2])
        self.assertTrue(link["imports_module"])
        self.assertEqual(link["candidates"], [{"module_path": paths[0], "calls": 0, "name_similarity": 1.0}])

        # A syntactically valid import can participate in fallback even when a
        # different part of the file fails to parse. Calls are not required.
        link = baseline.match("tests/test_reads.py", "import pkg.reader\nbroken(")
        self.assertTrue(link["parse_has_error"])
        self.assertEqual((link["link_rule"], link["module_path"]), ("similar_name", paths[-1]))
        self.assertEqual(link["candidates"][0]["calls"], 0)
        # Git's surrogateescaped blob decoding must not prevent import evidence
        # from an otherwise readable file with a non-UTF-8 comment.
        source = b"import pkg.reader\n# legacy encoding: \xff\n".decode("utf-8", errors="surrogateescape")
        link = baseline.match("tests/test_reads.py", source)
        self.assertEqual((link["link_rule"], link["module_path"]), ("similar_name", paths[-1]))

    def test_truncation_chooses_name_before_import_guard(self):
        paths = ["pkg/glue_profile.py", "pkg/glue.py", "x/service.py", "y/service.py"]
        index = {path.removesuffix(".py").replace("/", "."): (path,) for path in paths}
        baseline = NameBaseline(paths, import_modules=index)
        result = baseline.match("tests/test_glue_profile_extra.py", "import pkg.glue\n")
        self.assertEqual((result["link_status"], result["former_name_rule"], result["former_name_status"]),
                         ("unmatched", "drop_last_word", "unmatched"))
        self.assertEqual(result["former_name_candidates"], [paths[0]])
        # An imported member of a duplicate truncation does not disambiguate
        # the *name* stage; the separate code stage may choose it instead.
        result = baseline.match("tests/test_service_extra.py", "import x.service\n")
        self.assertEqual((result["link_rule"], result["former_name_status"], result["former_name_rule"]),
                         ("similar_name", "ambiguous", "drop_last_word"))

    def test_similarity_uses_rounded_score_then_calls_then_lexical_path(self):
        paths = ["pkg/readera.py", "pkg/readerb.py"]
        baseline = NameBaseline(reversed(paths), import_modules={"pkg.readera": (paths[0],), "pkg.readerb": (paths[1],)})
        source = "import pkg.readera as a\nfrom pkg.readerb import run as b\n"
        tied = baseline.match("tests/test_reader.py", source)
        self.assertEqual(tied["module_path"], paths[0])
        with_calls = baseline.match("tests/test_reader.py", source + "a.run()\nb()\nb()\n")
        self.assertEqual(with_calls["module_path"], paths[1])
        self.assertEqual(with_calls["candidates"], [
            {"module_path": paths[0], "calls": 1, "name_similarity": .92},
            {"module_path": paths[1], "calls": 2, "name_similarity": .92},
        ])
        self.assertEqual(baseline.match("tests/test_completely_unrelated.py", source + "b()\n")["link_status"], "unmatched")

    def test_fallback_requires_unique_explicit_import(self):
        paths = ["x/pkg/reader.py", "y/pkg/reader.py"]
        baseline = NameBaseline(paths, import_modules={"pkg.reader": tuple(paths)})
        for source in ("import pkg.reader", "from pkg.reader import run", "from pkg.reader import *"):
            with self.subTest(source=source):
                result = baseline.match("tests/test_reads.py", source)
                self.assertEqual(result["link_status"], "unmatched")
                self.assertEqual(result["candidates"], [])

    def test_no_cross_package_name_or_code_link_in_explicit_src_tests_project(self):
        paths = ["a/src/pkg_a/unrelated.py", "b/src/pkg_b/reader.py", "b/src/pkg_b/reads.py"]
        baseline = NameBaseline(paths, import_modules={"pkg_b.reader": (paths[1],), "pkg_b.reads": (paths[2],)})
        for test, source in (("a/tests/test_reader.py", None),
                             ("a/tests/test_reads.py", "import pkg_b.reads"),
                             ("a/tests/test_reading.py", "import pkg_b.reader")):
            with self.subTest(test=test):
                result = baseline.match(test, source)
                self.assertEqual(result["link_status"], "unmatched")
                self.assertEqual(result["candidate_paths"], [])
                self.assertEqual(result["candidates"], [])

    def test_helper_threshold_uses_union_and_all_python_name_links(self):
        paths = ["pkg/reader.py", "pkg/filler.py"]
        baseline = NameBaseline(paths, import_modules={"pkg.reader": (paths[0],)})
        test = "tests/test_reads.py"
        fillers = [f"tests/{i}/test_filler.py" for i in range(9)]
        # Name-linked tests still supply helper evidence; all sources are read
        # once from a sorted, deduplicated union across modes.
        source = {test: b"import pkg.reader\n", **{p: b"" for p in fillers}}
        selections = {"included": dict.fromkeys([test, *fillers]), "automatic": {test: ()}}
        reader = Mock(side_effect=lambda selected, blobs: ((p, source[p]) for p in selected))
        analysis = SimpleNamespace(_read_sources=reader, _test_blobs={},
                                   _control=SimpleNamespace(trace_files=lambda paths: dict.fromkeys(paths, {})),
                                   _module_timing=lambda *args: {"timing": "Before"})
        summaries, links = baseline.collect(analysis, selections)
        self.assertEqual(reader.call_args.args[0], sorted(source))
        self.assertEqual(reader.call_count, 1)
        self.assertEqual(summaries["automatic"]["rule_counts"]["similar_name"], 1)
        self.assertEqual(summaries["included"]["rule_counts"]["similar_name"], 1)
        self.assertEqual(summaries["automatic"]["schemaVersion"], 2)
        self.assertEqual(links[test]["excluded_helper_paths"], [])

        # Once a second name-linked file imports reader, it is above 10%,
        # excluded identically in both modes. Name rule itself still wins.
        source[fillers[0]] = b"import pkg.reader\n"
        summaries, links = baseline.collect(analysis, selections)
        self.assertEqual(summaries["automatic"]["linked"], 0)
        self.assertEqual(summaries["included"]["linked"], len(fillers))
        self.assertEqual(links[test]["excluded_helper_paths"], [paths[0]])
        self.assertEqual(links[fillers[0]]["link_rule"], "same_name")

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

    def test_explicit_methods_bypass_unselected_analysis(self):
        self.commit("Test first", {"tests/test_reader.py": "def test_read(): assert True\n"})
        self.commit("Namesake implementation", {"src/pkg/reader.py": "def read(): return True\n"})
        modes = {"included": {"tests/test_reader.py": ()}, "automatic": {}, "manual": {}}

        # A Baseline-only run must never replay historical assertion bodies.
        with (patch.object(RepoTestAnalysis, "_read_assertions", side_effect=AssertionError("assertions")),
              patch("COMMON.rq1_git_detail.GitDetailEvidence.enrich", side_effect=AssertionError("Git evidence")),
              patch("COMMON.rq1_origin.collect_origin_results", side_effect=AssertionError("origin replay"))):
            baseline, rows = self.compare(modes, methods=["baseline"], target_basis="origin",
                                          include_pairs=True)
        self.assertEqual(baseline["included"]["rq1_status"], "baseline_compared")
        self.assertEqual(baseline["included"]["rq1_target_basis"], "snapshot")
        self.assertEqual(baseline["included"]["rq1_name_baseline"]["before"], 1)
        self.assertEqual(baseline["automatic"]["rq1_status"], "baseline_compared")
        self.assertEqual(baseline["automatic"]["rq1_selected"], 0)
        self.assertNotIn("rq1_matched", baseline["included"])
        self.assertNotIn("rq1_snapshot_baseline", baseline["included"])
        self.assertNotIn("match_status", rows[0])
        self.assertEqual(rows[0]["target_basis"], "snapshot")
        self.assertEqual(json.loads(rows[0]["name_baseline"])["link_status"], "linked")
        with patch.object(NameBaseline, "collect", side_effect=AssertionError("Baseline collection")):
            assertion, _ = self.compare(modes, methods=["assertion"], target_basis="snapshot")
        self.assertIn("rq1_matched", assertion["included"])
        self.assertNotIn("rq1_name_baseline", assertion["included"])
        both, _ = self.compare(modes, methods=["assertion", "baseline"], target_basis="snapshot")
        self.assertEqual(both["included"]["rq1_name_baseline"], baseline["included"]["rq1_name_baseline"])
        self.assertEqual({k: v for k, v in both["included"].items() if k != "rq1_name_baseline"},
                         assertion["included"])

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
                                                   "name_as_path": 0, "drop_last_word": 0, "similar_name": 0})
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
