import unittest

from COMMON.scope_python import classify_pytest_items, inspect_python_scope, pytest_item_policy, workflow_script_paths


class PythonScopeTests(unittest.TestCase):
    def test_native_and_legacy_pytest_addopts_expand_only_test_directory_globs(self):
        paths = {"nested/tests/system/test_db.py", "tests/system/helper.py",
                 "pkg/src/system/main.py", "tests/unit/system.py", "pyproject.toml"}
        for table in ("tool.pytest", "tool.pytest.ini_options"):
            with self.subTest(table=table):
                config = f'[{table}]\naddopts = ["--ignore-glob=**/tests/system/*", "--ignore-glob=tests/system/*", "--ignore-glob=**/src/system/*"]'
                rules, _ = inspect_python_scope({"pyproject.toml": config}, paths)
                self.assertEqual(set(rules), {"nested/tests/system", "tests/system"})
                self.assertTrue(all(rule["source"] == "pyproject.toml:2" for rule in rules.values()))

    def test_file_glob_does_not_exclude_parent_folder(self):
        config = "[pytest]\naddopts = --ignore-glob=tests/test_db*.py"
        rules, notes = inspect_python_scope({"pytest.ini": config}, {"tests/test_db.py", "tests/test_math.py"})
        self.assertEqual(rules, {})
        self.assertTrue(any("unsupported" in note for note in notes))

    def test_unit_ci_positive_roots_and_integration_script_with_working_directory(self):
        configs = {".github/workflows/test.yaml": """
on:
  push:
    paths: [ui/tests/fake/**]
defaults:
  run:
    working-directory: ui
jobs:
  unit:
    steps:
      - run: python -m pytest ./tests/common ./tests/unit
  integration:
    steps:
      - run: ./scripts/it.sh
""", "ui/scripts/it.sh": 'pytest --durations-min=1 ./tests/integration "$@"'}
        paths = {"ui/tests/common/support.py", "ui/tests/unit/test_a.py", "ui/tests/integration/test_b.py",
                 "ui/tests/fake/test_f.py", "ui/src/helper.py", *configs}
        self.assertEqual(workflow_script_paths(configs, paths), {"ui/scripts/it.sh"})
        rules, notes = inspect_python_scope(configs, paths)
        self.assertEqual(set(rules), {"ui/tests/integration"})
        self.assertIn("ui/scripts/it.sh", rules["ui/tests/integration"]["source"])
        self.assertTrue(any("ui/tests/common" in note for note in notes))

    def test_ci_integration_subtree_needs_disjoint_unit_selection(self):
        def workflow(unit_cmd, integration_cmd):
            return f"""jobs:
  unit:
    steps:
      - run: {unit_cmd}
  integration:
    steps:
      - run: {integration_cmd}
"""
        paths = {"tests/unit/test_u.py", "tests/integration/test_shared.py", "tests/e2e/a.py"}
        for unit, integration in [("pytest tests", "pytest tests/integration"),
                                  ("pytest tests/unit", "pytest tests/integration -m integration"),
                                  ("pytest tests/unit", "pytest tests/e2e/a.py")]:
            with self.subTest(unit=unit, integration=integration):
                rules, _ = inspect_python_scope({".github/workflows/test.yml": workflow(unit, integration)}, paths)
                self.assertEqual(rules, {})

    def test_verified_pytest_hook_preserves_mixed_and_unresolved_items(self):
        configs = {
            "Makefile": "test:\n\t$(RUNNER) pytest tests/ -m unit --ignore=tests/integration $(OPTIONS)\n",
            "tests/conftest.py": """
EXTERNAL = {"integration", "notebook"}
def pytest_collection_modifyitems(items):
    for test in items:
        if not any(mark.name in EXTERNAL for mark in test.iter_markers()):
            test.add_marker("unit")
""",
        }
        policy = pytest_item_policy(configs)
        self.assertEqual(policy, {"tests": frozenset({"integration", "notebook"})})
        source = """
import pytest
def test_default(): pass
@pytest.mark.integration
def test_db(): pass
@pytest.mark.unit
@pytest.mark.integration
def test_both(): pass
class TestBook:
    pytestmark = pytest.mark.notebook
    def test_cell(self): pass
@pytest.mark.parametrize("case", [pytest.param("db", marks=pytest.mark.integration), "memory"])
def test_parameterized(case): pass
"""
        self.assertEqual(classify_pytest_items("tests/test_case.py", source, policy), {
            "test_default": "unit", "test_db": "non_unit", "test_both": "unit", "TestBook.test_cell": "non_unit",
            "test_parameterized": "unknown"})
        self.assertEqual(classify_pytest_items("docs/test_case.py", source, policy), {})
        configs["tests/sub/conftest.py"] = "def pytest_collection_modifyitems(items):\n custom_hook(items)"
        self.assertEqual(classify_pytest_items("tests/sub/test_case.py", source, pytest_item_policy(configs)), {})

    def test_altered_or_unselected_hook_does_not_infer_unit(self):
        configs = {"Makefile": "test:\n\tpytest tests/ -m unit", "tests/conftest.py": """
FLAGS = {"benchmark"}
def pytest_collection_modifyitems(items):
    for item in items:
        if any(m.name in FLAGS for m in item.iter_markers()):
            item.add_marker("unit")
"""}
        self.assertEqual(classify_pytest_items("tests/test_db.py", "def test_x(): pass",
                                             pytest_item_policy(configs)), {})
        configs["Makefile"] = "test:\n\tpytest tests/"
        self.assertEqual(pytest_item_policy(configs), {})

    def test_unit_target_conflicting_with_default_ignore_is_retained(self):
        configs = {"pytest.ini": "[pytest]\naddopts = --ignore=tests/preview",
                   ".github/workflows/tests.yml": "jobs:\n  unit:\n    steps:\n      - run: pytest tests/preview/test_ok.py"}
        rules, notes = inspect_python_scope(configs, {"tests/preview/test_ok.py"})
        self.assertEqual(rules, {})
        self.assertTrue(any("overlaps" in note for note in notes))

    def test_filtered_unit_job_protects_tests_inside_the_integration_suite(self):
        configs = {".github/workflows/tests.yml": """
jobs:
  unit:
    steps:
      - run: pytest tests/unit
      - run: pytest -m unit tests/integration
  integration:
    steps:
      - run: pytest tests/integration
"""}
        self.assertEqual(inspect_python_scope(configs, {"tests/unit/u.py", "tests/integration/i.py"})[0], {})

    def test_dynamic_unit_cwd_prevents_disjoint_suite_inference(self):
        workflow = """
jobs:
  unit:
    steps:
      - run: pytest tests/unit
      - run: pytest .
        working-directory: ${{ matrix.component }}
  integration:
    steps:
      - run: pytest tests/integration
"""
        rules, notes = inspect_python_scope({".github/workflows/tests.yml": workflow},
                                            {"tests/unit/u.py", "tests/integration/i.py"})
        self.assertEqual(rules, {})
        self.assertTrue(any("dynamic working-directory" in note for note in notes))

    def test_unit_command_overriding_addopts_retains_scope_from_legacy_make_rule(self):
        configs = {".github/workflows/tests.yml": """
jobs:
  unit:
    steps:
      - run: pytest -o addopts='' tests
"""}
        prior = {"tests/integration": {"source": "Makefile:3", "reason": "pytest --ignore", "kind": "folder"}}
        rules, notes = inspect_python_scope(configs, {"tests/integration/test_db.py"}, existing_rules=prior)
        self.assertEqual(rules, {})
        self.assertTrue(any("overlaps" in note for note in notes))
        self.assertIn("tests/integration", prior)
