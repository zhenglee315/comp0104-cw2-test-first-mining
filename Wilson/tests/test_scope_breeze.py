"""Airflow Breeze integration exclusion evidence and pinned-tree regression tests."""

import subprocess
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from COMMON.scope_breeze import BREEZE_RUN_TESTS
from COMMON.scope_python import inspect_python_scope
from COMMON.tools_repo import RepoControl


# Minimal static source using the exact guard and glob-comprehension idioms from
# the pinned Breeze runner. The raise ensures the configuration is not executed.
BREEZE = '''\
raise RuntimeError("Never execute upstream source")
ALL_PROVIDER_INTEGRATION_TEST_FOLDERS: list[str] = sorted(
    [path.relative_to(AIRFLOW_ROOT_PATH).as_posix()
     for path in AIRFLOW_ROOT_PATH.glob("providers/*/tests/integration/")]
    + [path.relative_to(AIRFLOW_ROOT_PATH).as_posix()
       for path in AIRFLOW_ROOT_PATH.glob("providers/*/*/tests/integration/")]
)
TEST_GROUP_TO_TEST_FOLDERS = {
    GroupOfTests.CORE: ["airflow-core/tests/unit/"],
    GroupOfTests.PROVIDERS: ALL_PROVIDER_TEST_FOLDERS,
    GroupOfTests.INTEGRATION_CORE: ["airflow-core/tests/integration"],
    GroupOfTests.INTEGRATION_PROVIDERS: ALL_PROVIDER_INTEGRATION_TEST_FOLDERS,
}

def generate_args_for_pytest(*, test_group, test_type):
    args = convert_test_type_to_pytest_args(test_group, test_type)
    if test_group != GroupOfTests.INTEGRATION_CORE:
        for group_folder in TEST_GROUP_TO_TEST_FOLDERS[GroupOfTests.INTEGRATION_CORE]:
            args.append(f"--ignore-glob={group_folder}/*")
    if test_group != GroupOfTests.INTEGRATION_PROVIDERS:
        for group_folder in TEST_GROUP_TO_TEST_FOLDERS[GroupOfTests.INTEGRATION_PROVIDERS]:
            args.append(f"--ignore-glob={group_folder}/*")
    return args
'''

EXCLUDED = {
    "airflow-core/tests/integration/test_core_db.py",
    "providers/example/tests/integration/test_db.py",
    "providers/apache/example/tests/integration/nested/test_db.py",
}
RETAINED = {
    "airflow-core/tests/unit/test_core_db.py",
    "providers/example/tests/unit/test_db.py",
    "providers/example/src/integration/test_src.py",
    "providers/apache/example/tests/integration_fixture/test_fixture.py",
    "providers/apache/example/extra/tests/integration/test_unmapped.py",
    "another/tests/integration/test_unmapped.py",
    BREEZE_RUN_TESTS,
}


class BreezeScopeTest(unittest.TestCase):
    def rules(self, text, **configs):
        return inspect_python_scope({BREEZE_RUN_TESTS: text, **configs}, EXCLUDED | RETAINED)

    def test_verified_runner_resolves_only_core_and_declared_provider_depths(self):
        rules, notes = self.rules(BREEZE)
        roots = {
            "airflow-core/tests/integration",
            "providers/example/tests/integration",
            "providers/apache/example/tests/integration",
        }
        self.assertEqual(set(rules), roots)
        self.assertEqual(notes, [])
        for rule in rules.values():
            self.assertIn("Breeze", rule["reason"])
            self.assertIn("--ignore-glob", rule["reason"])
            self.assertEqual(rule["kind"], "folder")
            filename, lines = rule["source"].rsplit(":", 1)
            self.assertEqual(filename, BREEZE_RUN_TESTS)
            start, end = map(int, lines.split("-"))
            self.assertIn("--ignore-glob", "\n".join(BREEZE.splitlines()[start - 1:end]))

    def test_unsupported_guard_or_dynamic_provider_expression_retains_uncertain_group(self):
        for text in (
            BREEZE.replace("if test_group != GroupOfTests.INTEGRATION_PROVIDERS:",
                           "if test_group == GroupOfTests.INTEGRATION_PROVIDERS:"),
            BREEZE.replace('AIRFLOW_ROOT_PATH.glob("providers/*/tests/integration/")',
                           'AIRFLOW_ROOT_PATH.glob(dynamic_pattern)'),
            BREEZE.replace('AIRFLOW_ROOT_PATH.glob("providers/*/tests/integration/")',
                           'AIRFLOW_ROOT_PATH.glob("providers/**/tests/integration/")'),
            BREEZE.replace('AIRFLOW_ROOT_PATH.glob("providers/*/tests/integration/")',
                           'OTHER_ROOT.glob("providers/*/tests/integration/")'),
            BREEZE.replace("GroupOfTests.INTEGRATION_PROVIDERS: ALL_PROVIDER_INTEGRATION_TEST_FOLDERS,",
                           "GroupOfTests.INTEGRATION_PROVIDERS: get_providers(),"),
        ):
            with self.subTest(text=text):
                rules, notes = self.rules(text)
                self.assertEqual(set(rules), {"airflow-core/tests/integration"})
                self.assertTrue(any("unsupported Breeze INTEGRATION_PROVIDERS" in n for n in notes))

    def test_disabled_ambiguous_or_unrelated_runner_is_not_evidence(self):
        for text in (
            "invalid python !",
            BREEZE.replace("def generate_args_for_pytest(", "def some_other_function("),
            BREEZE + "\nTEST_GROUP_TO_TEST_FOLDERS = get_other_groups()\n",
            BREEZE.replace("return args", "return []"),
        ):
            with self.subTest(text=text):
                rules, notes = self.rules(text)
                self.assertEqual(rules, {})
                self.assertTrue(any("unsupported Breeze" in n for n in notes))
        rules, _ = inspect_python_scope({"docs/run_tests.py": BREEZE}, EXCLUDED | RETAINED)
        self.assertEqual(rules, {})

    def test_direct_mapping_mutation_and_runner_contradictions_are_unsupported(self):
        for text in (
            BREEZE + "\nTEST_GROUP_TO_TEST_FOLDERS[GroupOfTests.INTEGRATION_CORE] = []\n",
            BREEZE + "\nTEST_GROUP_TO_TEST_FOLDERS.clear()\n",
            BREEZE + "\nGroupOfTests.INTEGRATION_CORE = GroupOfTests.CORE\n",
            BREEZE.replace("    args = convert_test_type", "    if dynamic: return []\n    args = convert_test_type"),
            BREEZE.replace("    return args", "    args = []\n    return args"),
            BREEZE.replace("    return args", "    args.clear()\n    return args"),
            BREEZE.replace("    return args", "    args[:] = []\n    return args"),
            BREEZE.replace("    return args", "    del args[0]\n    return args"),
            BREEZE.replace("    return args", '    args.remove("--ignore-glob=airflow-core/tests/integration/*")\n    return args'),
            BREEZE.replace("    return args", '    suspended_test_folder = "any"\n    args.remove(suspended_test_folder)\n    return args'),
            BREEZE.replace("    args = convert_test_type",
                           "    test_group = GroupOfTests.INTEGRATION_CORE\n    args = convert_test_type"),
        ):
            with self.subTest(text=text):
                rules, notes = self.rules(text)
                self.assertEqual(rules, {})
                self.assertTrue(any("unsupported Breeze" in note for note in notes))

    def test_direct_provider_list_mutations_retain_provider_paths(self):
        for mutation in ("ALL_PROVIDER_INTEGRATION_TEST_FOLDERS.clear()",
                         "ALL_PROVIDER_INTEGRATION_TEST_FOLDERS[0] = 'another/tests/integration'",
                         "ALL_PROVIDER_INTEGRATION_TEST_FOLDERS += additional_folders",
                         "AIRFLOW_ROOT_PATH = OTHER_ROOT"):
            with self.subTest(mutation=mutation):
                rules, notes = self.rules(BREEZE + "\n" + mutation)
                self.assertEqual(set(rules), {"airflow-core/tests/integration"})
                self.assertTrue(any("unsupported Breeze INTEGRATION_PROVIDERS" in n for n in notes))

    def test_unsafe_literal_root_cannot_prune_production(self):
        rules, notes = self.rules(BREEZE.replace(
            '["airflow-core/tests/integration"]',
            '["airflow-core/tests/integration", "providers/example/src/integration"]',
        ))
        self.assertEqual(set(rules), {"providers/example/tests/integration",
                                     "providers/apache/example/tests/integration"})
        self.assertTrue(any("unsupported Breeze INTEGRATION_CORE" in n for n in notes))

    def test_direct_unit_ci_override_remains_protected(self):
        rules, notes = self.rules(BREEZE, **{".github/workflows/test.yml": """
jobs:
  unit:
    steps:
      - run: pytest providers/example/tests/integration/test_db.py
"""})
        self.assertNotIn("providers/example/tests/integration", rules)
        self.assertTrue(any("explicit unit target overlaps" in n for n in notes))

    def test_repo_controller_automatic_only_at_pinned_revision(self):
        with TemporaryDirectory() as directory:
            repo = Path(directory)

            def git(*args):
                return subprocess.check_output(["git", "-C", str(repo), *args], text=True).strip()

            git("init", "-q")
            git("config", "user.name", "Test Author")
            git("config", "user.email", "test@example.invalid")
            git("config", "commit.gpgsign", "false")
            for filename in EXCLUDED | RETAINED:
                path = repo / filename
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(BREEZE if filename == BREEZE_RUN_TESTS else "def test_x(): pass\n")
            git("add", ".")
            git("commit", "-qm", "Pin supported Breeze configuration")
            pin = git("rev-parse", "HEAD")
            # Later source is unsupported; historical runs must still see the pin.
            (repo / BREEZE_RUN_TESTS).write_text("def unsupported(): pass\n")
            git("add", ".")
            git("commit", "-qm", "Change runner")
            for folders, expected in ((None, RETAINED), ([], RETAINED | EXCLUDED),
                                      (["providers/example/tests/unit"], (RETAINED | EXCLUDED)
                                       - {"providers/example/tests/unit/test_db.py"})):
                with self.subTest(folders=folders):
                    control = RepoControl(repo_path=repo, revision=pin, batch=True,
                                          extensions={".py"}, exclude_folders=folders)
                    self.assertEqual(set(dict(control.files_iter_contents())), expected)
                    if folders is None:
                        self.assertEqual(control.exclusion_report["skipped_files"], 3)
                        self.assertEqual(control.exclusion_report["mode"], "automatic")
                        self.assertTrue(all("Breeze" in rule["reason"] for rule in control.exclusion_report["folders"]))
            control = RepoControl(repo_path=repo, revision="HEAD", batch=True, extensions={".py"})
            self.assertEqual(set(dict(control.files_iter_contents())), RETAINED | EXCLUDED)


if __name__ == "__main__":
    unittest.main()
