"""Literal pinned pytest runner exclusions, with ambiguity and overlap guards."""
import unittest

from COMMON.scope_python import inspect_python_scope


PATHS = {
    "tests/test_unit.py",
    "tests/integration/test_db.py",
    "tests/integration/test_perf.py",
    "tests/test_cloud.py",
    "tests/test_cloud_extra.py",
    "package/test_perf.py",  # same basename, not the explicit test root
    "other/tests/test_perf.py",
}
CONFIG = {"pyproject.toml": '[tool.pytest.ini_options]\ntestpaths = "tests"\n'}
TOX = '''\
[tox]
envlist = py{311,312},coverage,integration
[testenv]
commands = cp example.conf fixture.conf
           pytest -n auto --ignore tests/integration --ignore-glob "*test_perf*" -m "not serial"
           pytest --ignore=tests/integration --ignore-glob "*test_perf*" -m serial
[testenv:coverage]
commands = coverage run -m pytest tests
[testenv:integration]
commands = pytest tests/integration
[testenv:py311-dist]
commands = pytest tests/integration
'''
CI = '''\
name: Build package
jobs:
  test:
    steps:
      - name: Run tests
        run: python -m pytest tests --ignore=tests/integration --ignore tests/test_cloud.py
  test-services:
    services:
      db: {}
    steps:
      - name: Run tests
        run: pytest tests/integration
  test-cloud:
    steps:
      - name: Run cloud integration tests
        run: pytest tests/test_cloud.py
'''


class OrdinaryRunnerScopeTests(unittest.TestCase):
    def rules(self, **configs):
        return inspect_python_scope({**CONFIG, **configs}, PATHS)

    def test_tox_serial_and_parallel_share_concrete_ignores(self):
        rules, notes = self.rules(**{"tox.ini": TOX})
        self.assertEqual(set(rules), {"tests/integration", "tests/integration/test_perf.py"})
        self.assertEqual(rules["tests/integration"]["kind"], "folder")
        self.assertEqual(rules["tests/integration/test_perf.py"]["kind"], "file")
        self.assertEqual(rules["tests/integration"]["source"], "tox.ini:5-6")
        self.assertEqual(notes, [])
        standalone = "[tox]\nenvlist = unit\n[testenv:unit]\ncommands = pytest tests --ignore tests/integration\n"
        self.assertEqual(set(self.rules(**{"tox.ini": standalone})[0]), {"tests/integration"})

    def test_tox_disagreeing_serial_scope_and_ordinary_overrides_retain(self):
        for altered in (
            TOX.replace('pytest --ignore=tests/integration --ignore-glob "*test_perf*" -m serial', 'pytest -m serial'),
            TOX + "\n[testenv:py311]\ncommands = pytest tests\n",
            TOX + "\n[testenv:py311]\ncommands = {env:RUN_TESTS}\n",
            TOX + "\n[testenv:py{311,312}]\ncommands = pytest tests\n",
            TOX + "\n[testenv:py311-feature]\ncommands = pytest tests\n",
            TOX + "\n[testenv:py311]\nsetenv = PYTEST_ADDOPTS=--override-ini x\n",
            TOX.replace('pytest -n auto', 'py311: pytest -n auto'),
            TOX.replace('envlist = py{311,312},coverage,integration', 'envlist = coverage,integration'),
        ):
            with self.subTest(altered=altered):
                rules, _ = self.rules(**{"tox.ini": altered})
                self.assertEqual(rules, {})

    def test_tox_requires_literal_collection_root_and_bounded_glob(self):
        for command in ("pytest --ignore tests/integration {posargs}",
                        "pytest --ignore tests/integration --unknown tests", "pytest --ignore $(dir)",
                        "pytest --ignore tests", "pytest tests --ignore package/test_perf.py",
                        'pytest tests --ignore-glob "*.py"', 'pytest tests --ignore-glob "tests/*"'):
            with self.subTest(command=command):
                rules, _ = self.rules(**{"tox.ini": f"[testenv]\ncommands = {command}\n"})
                self.assertEqual(rules, {})
        self.assertEqual(inspect_python_scope({"tox.ini": "[testenv]\ncommands = pytest --ignore tests/integration\n"}, PATHS)[0], {})

    def test_workflow_ordinary_job_ignores_exact_paths_not_separate_jobs(self):
        rules, _ = self.rules(**{".github/workflows/python-package.yml": CI})
        self.assertEqual(set(rules), {"tests/integration", "tests/test_cloud.py"})
        self.assertEqual(rules["tests/test_cloud.py"]["kind"], "file")
        self.assertEqual(rules["tests/test_cloud.py"]["source"], ".github/workflows/python-package.yml:6")

    def test_other_ordinary_explicit_unit_target_vetoes_overlap(self):
        extra = "\n  unit-tests:\n    steps:\n      - run: pytest tests/integration/test_db.py\n"
        rules, notes = self.rules(**{".github/workflows/test.yml": CI + extra})
        self.assertEqual(set(rules), {"tests/test_cloud.py"})
        self.assertTrue(any("retained" in note for note in notes))
        extra = "\n  unit-tests:\n    steps:\n      - run: pytest tests\n"
        self.assertEqual(self.rules(**{".github/workflows/test.yml": CI + extra})[0], {})
        # An explicitly named unit job remains a competing unit invocation even
        # if it requires a service; generic service jobs are separate.
        extra = "\n  unit-tests:\n    services:\n      db: {}\n    steps:\n      - run: pytest tests\n"
        self.assertEqual(self.rules(**{".github/workflows/test.yml": CI + extra})[0], {})
        # Disjoint test roots do not veto the ordinary ignore.
        extra = "\n  unit-tests:\n    steps:\n      - run: pytest other/tests\n"
        self.assertEqual(set(self.rules(**{".github/workflows/test.yml": CI + extra})[0]),
                         {"tests/integration", "tests/test_cloud.py"})

    def test_workflow_uncertain_shell_cwd_environment_conditions_are_not_evidence(self):
        cmd = "python -m pytest tests --ignore=tests/integration --ignore tests/test_cloud.py"
        for replacement in (
            f"{cmd} && echo done", "echo pytest tests --ignore tests/integration", "pytest $TEST_ROOT --ignore tests/integration",
            "pytest tests --ignore $FOLDER", "PYTEST_ADDOPTS='-o addopts=' " + cmd,
            "|\n          cd something\n          " + cmd,
            "|\n          if true; then\n            " + cmd + "\n          fi",
            cmd + "\n        if: ${{ matrix.enable }}",
            cmd + "\n        working-directory: ${{ matrix.root }}",
            cmd + "\n        shell: python",
            cmd + "\n        env:\n          PYTEST_ADDOPTS: '-m custom'",
        ):
            with self.subTest(replacement=replacement):
                rules, _ = self.rules(**{".github/workflows/test.yml": CI.replace(cmd, replacement)})
                self.assertEqual(rules, {})
        mutated = CI.replace("  test:\n    steps:\n", "  test:\n    steps:\n      - run: echo PYTEST_ADDOPTS=x >> $GITHUB_ENV\n", 1)
        self.assertEqual(self.rules(**{".github/workflows/test.yml": mutated})[0], {})

    def test_quoted_ci_glob_and_working_directory_only_match_exact_files(self):
        workflow = '''\
name: Test
jobs:
  test:
    defaults:
      run:
        working-directory: other
    steps:
      - run: pytest tests --ignore-glob "*test_perf*"
'''
        rules, _ = self.rules(**{".github/workflows/test.yml": workflow})
        self.assertEqual(set(rules), {"other/tests/test_perf.py"})
        self.assertEqual(rules["other/tests/test_perf.py"]["kind"], "file")
        rules, _ = self.rules(**{".github/workflows/test.yml": workflow.replace('"*test_perf*"', '*test_perf*')})
        self.assertEqual(rules, {})


if __name__ == "__main__":
    unittest.main()
