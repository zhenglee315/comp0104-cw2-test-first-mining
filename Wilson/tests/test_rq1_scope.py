"""Verify the optional per-mode RQ1 comparison against pinned local history."""

import json
import subprocess
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from COMMON.tools_repo import RepoTestAnalysis


class RQ1ScopeTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.repo = Path(temp.name)
        self.git("init", "--quiet")
        self.git("config", "user.email", "scope@example.invalid")
        self.git("config", "user.name", "Scope test")
        self.git("config", "commit.gpgsign", "false")

    def git(self, *args):
        return subprocess.run(["git", "-C", str(self.repo), *args], check=True,
                              capture_output=True, text=True).stdout.strip()

    def write(self, filename, source):
        path = self.repo / filename
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(source, encoding="utf-8")

    def commit(self):
        self.git("add", ".")
        self.git("commit", "-qm", "Test snapshot")
        return self.git("rev-parse", "HEAD")

    def test_uses_one_union_and_full_pinned_index_with_separate_review_bucket(self):
        self.write("tests/test_direct.py", "from direct import operate\ndef test_direct():\n    assert operate()\n")
        self.write("tests/test_alpha.py",
                   "from pkg.alpha import operate as check\ndef test_alpha():\n    assert check()\n")
        self.write("tests/test_core.py", "def test_core():\n    assert True\n")
        self.write("tests/test_unused.py",
                   "from pkg.unused import operate\ndef test_unused():\n    assert True\n")
        self.write("tests/test_tied.py", "def test_tied():\n    assert True\n")
        self.write("tests/test_missing.py", "def test_missing():\n    assert True\n")
        self.commit()
        for name in ("direct", "pkg/alpha", "pkg/core", "pkg/unused", "a/tied", "b/tied"):
            self.write(f"src/{name}.py", "def operate():\n    return True\n")
        pin = self.commit()
        paths = ["tests/test_" + name + ".py" for name in ("direct", "alpha", "core", "unused", "tied", "missing")]
        modes = {"included": paths, "automatic": paths[:3], "manual": [paths[1]], "empty": []}
        self.write("tests/test_core.py",
                   "from pkg.core import operate\ndef test_core():\n    assert operate()\n")
        self.commit()
        with patch.object(RepoTestAnalysis, "assertion_targets", wraps=RepoTestAnalysis.assertion_targets) as matching:
            rows, _ = RepoTestAnalysis.compare_modes("project", self.repo, pin, modes)
        self.assertEqual(matching.call_count, 6)
        full = rows["included"]
        self.assertEqual(full["rq1_cohort"], "retained_test_paths")
        self.assertEqual(full["rq1_selected"], 6)
        self.assertEqual(full["rq1_matched"], 2)
        self.assertEqual(full["rq1_review_required"], 2)
        self.assertEqual(full["rq1_ambiguous"], 1)
        self.assertEqual(full["rq1_unmatched"], 1)
        self.assertEqual(full["rq1_known_origins"], 2)
        self.assertEqual(full["rq1_before"], 2)
        self.assertEqual(rows["automatic"]["rq1_review_required"], 1)
        self.assertEqual(rows["manual"]["rq1_before"], 1)
        self.assertEqual(rows["empty"]["rq1_status"], "no_tests_retained")

    def test_empty_candidate_selection_is_explicit(self):
        self.write("src/Main.java", "class Main {}\n")
        pin = self.commit()
        row = RepoTestAnalysis.compare_modes("java", self.repo, pin, {"included": ["src/Main.java"]})[0]["included"]
        self.assertEqual(row["rq1_status"], "no_tests_retained")
        self.assertEqual(row["rq1_selected"], 0)

    def test_unsupported_test_path_is_retained_for_review(self):
        path = "feature/verification_test.go"
        self.write(path, "package feature\nimport \"testing\"\nfunc TestExample(t *testing.T) {}\n")
        pin = self.commit()
        summary, pairs = RepoTestAnalysis.compare_modes(
            "project", self.repo, pin, {"included": {path: ()}}, include_pairs=True)
        self.assertEqual(summary["included"]["rq1_selected"], 1)
        self.assertEqual(summary["included"]["rq1_review_required"], 1)
        self.assertEqual(summary["included"]["rq1_unsupported_language"], 1)
        self.assertEqual(summary["included"]["rq1_known_origins"], 0)
        self.assertEqual(pairs[0]["timing"], "")
        self.assertIn("No assertion matcher", json.loads(pairs[0]["evidence"])[0]["reason"])

    def test_explicit_reexport_links_to_verified_definition_at_pin(self):
        self.write("src/pkg/impl.py", "def execute(): return 42\nclass Parser: pass\n")
        self.write("src/pkg/facade.py", "from .impl import execute, Parser\n")
        self.write("src/pkg/conditional.py",
                   "from .impl import execute\nif some_flag: execute = dynamic_handler\n")
        self.write("tests/test_dynamic.py",
                   "from pkg.conditional import execute\ndef test_call(): assert execute() == 42\n")
        self.write("tests/test_alias.py",
                   "from pkg.facade import execute, Parser\n"
                   "def test_call(): assert execute() == 42\n"
                   "def test_create(): assert Parser()\n")
        self.write("tests/test_local.py",
                   "from pkg.impl import execute, Parser\n"
                   "def test_call(): assert execute() == 42\n"
                   "def test_create(): assert Parser()\n")
        pin = self.commit()
        self.write("src/pkg/facade.py", "def execute(): return 42\nclass Parser: pass\n")
        self.commit()
        selected = ("tests/test_alias.py", "tests/test_dynamic.py", "tests/test_local.py")
        summary, rows = RepoTestAnalysis.compare_modes("project", self.repo, pin,
                                                      {"included": selected}, include_pairs=True)
        self.assertEqual(summary["included"]["rq1_matched"], 2)
        self.assertEqual(summary["included"]["rq1_review_required"], 1)
        facade, dynamic, local = rows
        self.assertEqual(facade["match_status"], "Matched")
        self.assertEqual(json.loads(facade["module_paths"]), ["src/pkg/impl.py"])
        self.assertEqual({e["reexported_from"] for e in json.loads(facade["evidence"])}, {"src/pkg/facade.py"})
        self.assertEqual(dynamic["match_status"], "Review required")
        self.assertIn("src/pkg/conditional.py", json.loads(dynamic["candidate_paths"]))
        self.assertEqual(json.loads(local["module_paths"]), ["src/pkg/impl.py"])
        self.assertEqual(local["timing"], "Same")

    def test_fixture_member_uses_nearest_visible_definition_at_pin(self):
        self.write("src/pkg/user.py", "class User:\n    def name(self): return 'admin'\n")
        self.write("src/pkg/other.py", "class Other:\n    def name(self): return 'other'\n")
        direct = ("from pytest import fixture\nfrom pkg.user import User\n"
                  "@fixture(name='admin')\ndef my_fixture(): return User()\n")
        self.write("tests/conftest.py", direct)
        self.write("tests/child/conftest.py", direct.replace("pkg.user import User", "pkg.other import Other")
                   .replace("return User()", "return Other()"))
        self.write("tests/child/deep/conftest.py", "import pytest\n"
                   "@pytest.fixture\ndef admin(request): return request.param\n")
        test = "def test_name(admin): assert admin.name() == 'admin'\n"
        paths = ["tests/test_root.py", "tests/child/test_child.py", "tests/child/deep/test_unresolved.py",
                 "tests/child/test_local.py", "tests/test_unknown_member.py", "tests/test_param.py",
                 "tests/test_default.py", "tests/test_rebound.py"]
        for path in paths[:3]:
            self.write(path, test)
        self.write(paths[3], direct + test)
        self.write(paths[4], test.replace("admin.name()", "admin.unknown()"))
        self.write(paths[5], "import pytest\n@pytest.mark.parametrize('admin', [None])\n" + test)
        self.write(paths[6], test.replace("(admin)", "(admin=None)"))
        self.write(paths[7], "def test_name(admin):\n    from external import admin\n    assert admin.name()\n")
        pin = self.commit()
        self.write("tests/conftest.py", direct.replace("return User()", "return mock()"))
        self.commit()
        matcher = RepoTestAnalysis("repo", self.repo, pin, test_paths=paths)
        outcomes = matcher._read_assertions(paths)
        for index, module, fixture_path in [(0, "user", "tests/conftest.py"),
                                            (1, "other", "tests/child/conftest.py"),
                                            (3, "user", paths[3])]:
            row = outcomes[paths[index]]["test_name"][0]
            self.assertEqual(row["module"], "src/pkg/" + module + ".py")
            self.assertEqual((row["fixture"], row["fixture_path"], row["fixture_line"]), ("admin", fixture_path, 4))
        for index in (2, 4, 5, 6, 7):
            self.assertEqual(outcomes[paths[index]]["test_name"][0]["module"], "")

    def test_inherited_runner_suite_requires_a_target_call_even_for_colocated_pair(self):
        self.write("pkg/runner.py", "SETTING = 1\ndef execute(): return 1\n")
        wrapper = ("from . import common_test as suite\n"
                   "from pkg.runner import SETTING, execute\n"
                   "class RunnerTest(suite.BackendTest):\n")
        self.write("pkg/runner_test.py", wrapper +
                   "    def test_setting(self, execute):\n        assert execute() == SETTING\n")
        pin = self.commit()
        modes = {"included": ["pkg/runner_test.py"]}
        row = RepoTestAnalysis.compare_modes("example", self.repo, pin, modes)[0]["included"]
        self.assertEqual(row["rq1_review_required"], 1)
        self.assertEqual(row["rq1_known_origins"], 0)
        self.write("pkg/runner_test.py", wrapper + "    def test_run(self):\n        assert execute() == 1\n")
        confirmed = RepoTestAnalysis.compare_modes("example", self.repo, self.commit(), modes)[0]["included"]
        self.assertEqual(confirmed["rq1_review_required"], 0)
        self.assertEqual(confirmed["rq1_same"], 1)
