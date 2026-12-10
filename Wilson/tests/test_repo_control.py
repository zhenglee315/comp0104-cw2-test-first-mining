"""Exercise the reusable Git repository controller with small local repositories."""

import io
import subprocess
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from COMMON.tools_repo import RepoControl


class RepoControlTest(unittest.TestCase):
    def setUp(self):
        workspace = TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.workspace = Path(workspace.name)
        self.repo = self.workspace / "repo"
        self.init_repo(self.repo)

    def git(self, *args, cwd=None):
        return subprocess.run(
            ["git", "-C", str(cwd or self.repo), *args], capture_output=True,
            text=True, encoding="utf-8", check=True,
        ).stdout.strip()

    def init_repo(self, repo):
        repo.mkdir()
        self.git("init", "--quiet", cwd=repo)
        self.git("config", "user.name", "Test Author", cwd=repo)
        self.git("config", "user.email", "test@example.invalid", cwd=repo)
        self.git("config", "commit.gpgsign", "false", cwd=repo)
        self.git("config", "core.autocrlf", "false", cwd=repo)

    def write(self, path, content, repo=None):
        target = (repo or self.repo) / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content.encode("utf-8"))

    def commit(self, message, repo=None):
        self.git("add", "-A", cwd=repo)
        self.git("commit", "--quiet", "-m", message, cwd=repo)
        return self.git("rev-parse", "HEAD", cwd=repo)

    def test_constructor_respects_custom_path_and_default_project_path(self):
        project = Path(__file__).resolve().parents[2]
        controller = RepoControl(repo="example")
        self.assertEqual(Path(controller.repo_path).resolve(), project / "data/example/upstream.git")
        self.assertEqual(controller.repo_name, "example")
        self.assertEqual(controller.revision, "HEAD")
        self.assertIsNone(controller.snapshot_sha)

        custom = RepoControl(repo="unused", repo_path=self.repo, revision="main")
        self.assertEqual(Path(custom.repo_path).resolve(), self.repo.resolve())
        self.assertEqual(custom.repo_name, self.repo.name)
        self.assertEqual(custom.revision, "main")
        self.assertIsNone(custom.snapshot_sha)
        with self.assertRaises(ValueError):
            RepoControl()

    def test_reads_pin_once_until_cache_is_cleared(self):
        self.write("src/module.py", "VALUE = 1\n")
        origin = self.commit("Initial source")
        controller = RepoControl(repo_path=self.repo, extensions={".py"})

        with patch.object(controller, "_git", wraps=controller._git) as git:
            self.assertIsNone(controller.snapshot_sha)
            self.assertEqual(controller.pin_revision(), origin)
            self.assertEqual(controller.pin_revision(), origin)
            self.assertEqual(controller.snapshot_sha, origin)
            self.assertEqual(controller.get_files(), ["src/module.py"])

            self.write("src/module.py", "VALUE = 2\n")
            self.write("src/new.py", "NEW = True\n")
            updated = self.commit("Update sources")

            self.assertEqual(dict(controller.files_iter_contents()), {"src/module.py": "VALUE = 1\n"})
            self.assertEqual(controller.snapshot_sha, origin)
            resolves = [call for call in git.call_args_list if call.args[:1] == ("rev-parse",)]
            self.assertEqual(len(resolves), 1)

            controller.clear_cache()
            self.assertIsNone(controller.snapshot_sha)
            self.assertEqual(controller.pin_revision(), updated)
            self.assertEqual(dict(controller.files_iter_contents()), {
                "src/module.py": "VALUE = 2\n", "src/new.py": "NEW = True\n",
            })
            resolves = [call for call in git.call_args_list if call.args[:1] == ("rev-parse",)]
            self.assertEqual(len(resolves), 2)

    def test_revision_and_repository_changes_invalidate_pinned_snapshot(self):
        self.write("old.py", "first\n")
        first = self.commit("First revision")
        self.write("new.py", "second\n")
        second = self.commit("Second revision")
        controller = RepoControl(repo_path=self.repo)
        self.assertEqual(controller.pin_revision(), second)

        controller.revision = first
        self.assertIsNone(controller.snapshot_sha)
        self.assertEqual(controller.get_files(), ["old.py"])
        self.assertEqual(controller.snapshot_sha, first)

        other = self.workspace / "another-repo"
        self.init_repo(other)
        self.write("different.txt", "new repository\n", repo=other)
        other_sha = self.commit("Other repository", repo=other)
        controller.repo_path = str(other)
        controller.revision = "HEAD"
        self.assertIsNone(controller.snapshot_sha)
        self.assertEqual(controller.repo_name, "another-repo")
        self.assertEqual(controller.get_files(), ["different.txt"])
        self.assertEqual(controller.snapshot_sha, other_sha)

    def test_batch_and_individual_reads_agree_on_filtering_and_exact_text(self):
        all_sources = {
            "README.md": "# Example\n",
            "LICENSE": "license text\n",
            "src/空 格.PY": "VALUE = 1\r\n# 中文\r\n",
            "src/line\nbreak.py": "VALUE = 2\n",
            "src/with\ttab.java": "class Example {}\n",
            "src/skip.py": "excluded\n",
            "src/script.ts": "export const value = 3;\n",
        }
        for path, content in all_sources.items():
            self.write(path, content)
        self.commit("Add mixed files and unusual paths")

        selected = {
            path: content for path, content in all_sources.items()
            if Path(path).suffix.lower() in {".py", ".java"} and path != "src/skip.py"
        }
        for batch in (False, True):
            with self.subTest(batch=batch):
                controller = RepoControl(
                    repo_path=self.repo, batch=batch, extensions={".py", ".java"},
                    path_filter=lambda path: path != "src/skip.py",
                )
                self.assertEqual(set(controller.get_files()), set(all_sources))
                groups = controller.files_group_path()
                self.assertEqual(set(groups), {".py", ".java"})
                self.assertEqual({path for paths in groups.values() for path in paths}, set(selected))
                all_groups = controller.files_group_path(code_only=False)
                self.assertEqual({path for paths in all_groups.values() for path in paths}, set(all_sources))
                self.assertEqual(dict(controller.files_iter_contents()), selected)
                self.assertEqual(dict(controller.files_iter_contents(extensions={".java", ".md"})), {
                    "src/with\ttab.java": "class Example {}\n",
                })
                self.assertEqual(dict(controller.files_iter_contents(extensions=set())), {})
                self.assertEqual(dict(controller.files_iter_contents_batch()), selected)

        # Without language restrictions, RepoControl handles extensionless and non-code files.
        for batch in (False, True):
            unrestricted = RepoControl(repo_path=self.repo, batch=batch)
            self.assertEqual(dict(unrestricted.files_iter_contents()), all_sources)

    def test_manual_folder_exclusions_apply_before_blob_reads_and_preserve_raw_inventory(self):
        sources = {
            "src/app.py": "APP = 1\n",
            "tests/unit/test_app.py": "UNIT = 2\n",
            "tests/integration/test_db.py": "DB = 3\n",
            "tests/integration/nested/test_api.py": "API = 4\n",
            "tests/integration_helpers/test_utils.py": "HELPER = 5\n",
            "tests/integration/README.md": "excluded non-source file\n",
        }
        for path, content in sources.items():
            self.write(path, content)
        self.commit("Add source and nested test folders")
        kept = {path: sources[path] for path in (
            "src/app.py", "tests/unit/test_app.py", "tests/integration_helpers/test_utils.py",
        )}
        excluded_paths = ("tests/integration/test_db.py", "tests/integration/nested/test_api.py")
        excluded_oids = {self.git("rev-parse", f"HEAD:{path}") for path in excluded_paths}
        for batch in (False, True):
            with self.subTest(batch=batch):
                controller = RepoControl(
                    repo_path=self.repo, batch=batch, extensions={".py"},
                    exclude_folders=["./tests/integration/", "tests/integration/nested"],
                )
                self.assertEqual(set(controller.get_files()), set(sources))
                self.assertEqual({p for group in controller.files_group_path(code_only=False).values()
                                  for p in group}, set(sources))
                with patch.object(controller, "_git", wraps=controller._git) as git, \
                     patch.object(controller, "_prefetch_missing", wraps=controller._prefetch_missing) as prefetch:
                    self.assertEqual(dict(controller.files_iter_contents()), kept)
                    # Excluded source blobs are never read/fetched as part of selection.
                    self.assertFalse(any(call.args[0] == "show" and
                                         any(call.args[1].endswith(":" + path) for path in excluded_paths)
                                         for call in git.call_args_list))
                    fetched = {oid for call in prefetch.call_args_list for oid in call.args[0]}
                    self.assertFalse(fetched.intersection(excluded_oids))
                self.assertEqual({p for group in controller.files_group_path().values() for p in group}, set(kept))
                report = controller.exclusion_report
                self.assertEqual(report["mode"], "manual")
                self.assertEqual(report["skipped_files"], 2)
                self.assertEqual({row["folder"]: row["skipped_files"] for row in report["folders"]},
                                 {"tests/integration": 2, "tests/integration/nested": 1})

    def test_manual_exclusion_folders_must_be_relative_non_root_paths(self):
        for folder in ("", ".", "..", "../outside", "tests/../src", "/absolute/path"):
            with self.subTest(folder=folder), self.assertRaises(ValueError):
                RepoControl(repo_path=self.repo, exclude_folders=[folder])

    def test_unresolved_automatic_selector_has_distinct_status(self):
        self.write("tests/integration/test_live.py", "def test_live(): pass\n")
        self.write("Makefile", "test:\n\tpytest tests/ --ignore=$(DYNAMIC)\n")
        self.commit("Add dynamic suite selector")
        control = RepoControl(repo_path=self.repo, extensions={".py"})
        self.assertEqual(control.files_group_path()[".py"], ["tests/integration/test_live.py"])
        self.assertEqual(control.exclusion_report["status"], "unresolved_rule")
        self.assertIn("Makefile", " ".join(control.exclusion_report["notes"]))

    def test_makefile_automatic_exclusion_is_pinned_and_manual_modes_override_it(self):
        for path in ("src/app.py", "tests/unit/test_app.py", "tests/integration/test_db.py",
                     "tests/benchmark/test_speed.py", "tests/dynamic/test_dynamic.py"):
            self.write(path, f"# {path}\n")
        original_makefile = (
            "test: ## Run unit tests\n"
            "\t$(TEST_RUNNER) pytest tests/ -m unit --ignore=tests/integration "
            "--ignore=$(DYNAMIC) --ignore=tests/unit/test_app.py $(PYTEST_ARGS)\n"
            "test-integration: # Do not take unit exclusions from this target\n"
            "\tpytest tests/integration/ --ignore=tests/unit\n"
        )
        self.write("Makefile", original_makefile)
        origin = self.commit("Add explicit and dynamic Makefile test options")
        expected = {"src/app.py", "tests/unit/test_app.py", "tests/benchmark/test_speed.py",
                    "tests/dynamic/test_dynamic.py"}
        for batch in (False, True):
            with self.subTest(batch=batch):
                controller = RepoControl(repo_path=self.repo, batch=batch, extensions={".py"})
                capture = io.StringIO()
                with redirect_stdout(capture):
                    self.assertEqual(set(dict(controller.files_iter_contents())), expected)
                self.assertEqual(controller.snapshot_sha, origin)
                report = controller.exclusion_report
                self.assertEqual(report["mode"], "automatic")
                self.assertEqual(report["skipped_files"], 1)
                self.assertEqual(len(report["folders"]), 1)
                row = report["folders"][0]
                self.assertEqual(row["folder"], "tests/integration")
                self.assertEqual(row["skipped_files"], 1)
                self.assertIn("Makefile", row["source"])
                self.assertIn("--ignore", row["reason"])
                self.assertIn("tests/integration", capture.getvalue())
                self.assertIn("Makefile", capture.getvalue())

        disabled = RepoControl(repo_path=self.repo, extensions={".py"}, exclude_folders=[])
        self.assertEqual(set(dict(disabled.files_iter_contents())), expected | {"tests/integration/test_db.py"})
        self.assertEqual(disabled.exclusion_report["mode"], "disabled")
        self.assertEqual(disabled.exclusion_report["skipped_files"], 0)
        manual = RepoControl(repo_path=self.repo, extensions={".py"}, exclude_folders=["tests/benchmark"])
        self.assertEqual(set(dict(manual.files_iter_contents())),
                         expected - {"tests/benchmark/test_speed.py"} | {"tests/integration/test_db.py"})
        self.assertEqual(manual.exclusion_report["mode"], "manual")

        pinned = RepoControl(repo_path=self.repo, extensions={".py"}, batch=True)
        self.assertEqual(set(dict(pinned.files_iter_contents())), expected)
        self.write("Makefile", "test:\n\tpytest tests/ -m unit --ignore=tests/benchmark\n")
        updated = self.commit("Change verified exclusion in a later snapshot")
        self.assertEqual(set(dict(pinned.files_iter_contents())), expected)
        self.assertEqual(pinned.snapshot_sha, origin)
        pinned.clear_cache()
        self.assertEqual(set(dict(pinned.files_iter_contents())),
                         expected - {"tests/benchmark/test_speed.py"} | {"tests/integration/test_db.py"})
        self.assertEqual(pinned.snapshot_sha, updated)
        pinned.exclude_folders = ["tests/unit"]
        self.assertEqual(set(dict(pinned.files_iter_contents())),
                         expected - {"tests/unit/test_app.py"} | {"tests/integration/test_db.py"})
        self.assertEqual(pinned.exclusion_report["mode"], "manual")
        self.assertEqual(pinned.snapshot_sha, updated)
        pinned.exclude_folders = None
        self.assertEqual(set(dict(pinned.files_iter_contents())),
                         expected - {"tests/benchmark/test_speed.py"} | {"tests/integration/test_db.py"})
        self.assertEqual(pinned.exclusion_report["mode"], "automatic")

    def test_makefile_keeps_production_and_folders_selected_by_a_second_unit_target(self):
        sources = ("src/module.py", "tests/integration/test_api.py", "tests/unit/test_api.py")
        for path in sources:
            self.write(path, f"# {path}\n")
        self.write("Makefile", "test:\n\tpytest tests/ -m unit --ignore=tests/integration --ignore=src\n"
                   "unit-test:\n\tpytest tests/integration/ -m unit\n")
        self.commit("Add two unit targets with different test selection")
        controller = RepoControl(repo_path=self.repo, extensions={".py"})
        self.assertEqual(set(dict(controller.files_iter_contents())), set(sources))
        self.assertEqual(controller.exclusion_report["skipped_files"], 0)

        self.write("Makefile", "test:\n\tpytest tests/ -m unit --ignore=tests/integration --ignore=src\n")
        self.commit("Remove conflicting suite")
        controller.clear_cache()
        self.assertEqual(set(dict(controller.files_iter_contents())),
                         set(sources) - {"tests/integration/test_api.py"})
        self.assertEqual([row["folder"] for row in controller.exclusion_report["folders"]],
                         ["tests/integration"])

    def test_tox_literal_ordinary_suite_excludes_only_pinned_test_paths(self):
        from Wilson.scripts.analysis_outputs import _scope_summary
        from Wilson.scripts.discovery_outputs import _scan_exclusion_rules
        from Wilson.scripts.repository_analysis import _scan_repository
        import json

        sources = (
            "libcloud/test/test_product.py", "libcloud/test/benchmarks/test_speed.py",
            "libcloud/test/benchmarks/test_list_objects_filtering_performance.py",
            "libcloud/test/benchmark_helpers/test_keep.py", "src/test_list_objects_filtering_performance.py",
        )
        for path in sources:
            self.write(path, "def test_example(): assert True\n")
        self.write("pyproject.toml", '[tool.pytest.ini_options]\ntestpaths = ["libcloud/test"]\n')
        self.write("tox.ini", '[tox]\nenvlist = py312\n[testenv]\ncommands =\n'
                   '    pytest --ignore libcloud/test/benchmarks/ --ignore-glob "*test_list_objects_filtering_performance*" -m "not serial"\n'
                   '    pytest --ignore libcloud/test/benchmarks/ --ignore-glob "*test_list_objects_filtering_performance*" -m serial\n'
                   '[testenv:integration]\ncommands = pytest libcloud/test/benchmarks\n')
        revision = self.commit("Configure runner scope without executing upstream commands")
        self.write("tox.ini", "[testenv]\ncommands = pytest libcloud/test\n")
        self.commit("Later runner changes do not affect the pinned revision")

        options = dict(repo=None, repo_path=self.repo, revision=revision, batch=True,
                       allow_fetch=False, patterns=["test_*.py"], test_folders=["libcloud/test"],
                       languages=("python",))
        automatic = _scan_repository(**options)
        self.assertEqual({record["path"] for record in automatic.records}, set(sources) - set(sources[1:3]))
        self.assertEqual(automatic.exclusion_report["status"], "applied")
        self.assertEqual(automatic.exclusion_report["skipped_files"], 2)
        summary = _scope_summary(automatic, "automatic", True, True)
        rules = json.loads(summary["scope_rules"])
        self.assertTrue(any(group["kind"] == "folder" and "tox.ini" in group["source"] and
                            {"path": "libcloud/test/benchmarks", "eligible": 2} in group["targets"]
                            for group in rules))
        self.assertTrue(any(group["kind"] == "file" and "tox.ini" in group["source"] and
                            {"path": sources[2], "eligible": 1} in group["targets"]
                            for group in rules))
        # An overlapping folder + file rule retains both sources; the scan
        # skips their union (2) rather than incorrectly summing hits (3).
        evidence = _scan_exclusion_rules(sources[2], automatic)
        self.assertEqual({rule["kind"] for rule in evidence}, {"folder", "file"})
        self.assertTrue(all("tox.ini" in rule["source"] for rule in evidence))
        included = _scan_repository(**options, exclude_folders=[])
        self.assertEqual({record["path"] for record in included.records}, set(sources))
        manual = _scan_repository(**options, exclude_folders=["libcloud/test/benchmark_helpers"])
        self.assertEqual({record["path"] for record in manual.records}, set(sources) - {sources[3]})

    def test_ci_runner_file_and_folder_exclusions_keep_exact_archive_provenance(self):
        from Wilson.scripts.analysis_outputs import _scope_summary
        from Wilson.scripts.discovery_outputs import _scan_exclusion_rules
        from Wilson.scripts.repository_analysis import _scan_repository
        import json

        sources = ("tests/test_product.py", "tests/integrations/persisters/test_service.py",
                   "tests/integrations/test_bedrock.py", "tests/integrations/test_bedrock_helper.py",
                   "src/production.py")
        for path in sources:
            self.write(path, "def test_example(): assert True\n")
        self.write(".github/workflows/python-package.yml", """name: Build package
jobs:
  test:
    steps:
      - name: Run tests
        run: python -m pytest tests --ignore=tests/integrations/persisters --ignore=tests/integrations/test_bedrock.py
  integration:
    steps:
      - name: Run integration tests
        run: python -m pytest tests/integrations/test_bedrock.py
""")
        revision = self.commit("Add ordinary and separate integration commands")
        result = _scan_repository(None, self.repo, revision, True, patterns=["test_*.py"],
                                  test_folders=["tests"], allow_fetch=False, languages=("python",))
        self.assertEqual({record["path"] for record in result.records}, set(sources) - set(sources[1:3]))
        self.assertEqual(result.exclusion_report["skipped_files"], 2)
        self.assertEqual(result.exclusion_report["status"], "applied")
        self.assertEqual({row["folder"]: row["kind"] for row in result.exclusion_report["folders"]},
                         {"tests/integrations/persisters": "folder", sources[2]: "file"})
        rules = json.loads(_scope_summary(result, "automatic", True, True)["scope_rules"])
        self.assertTrue(any(group["kind"] == "file" and "python-package.yml" in group["source"] and
                            {"path": sources[2], "eligible": 1} in group["targets"] for group in rules))
        evidence = _scan_exclusion_rules(sources[2], result)
        self.assertEqual(len(evidence), 1)
        self.assertEqual(evidence[0]["kind"], "file")
        self.assertIn("python-package.yml", evidence[0]["source"])
        self.assertEqual(_scan_exclusion_rules(sources[3], result), [])

    def test_unresolved_or_conflicting_ci_ignore_does_not_exclude_paths(self):
        sources = ("tests/test_product.py", "tests/integration/test_live.py")
        for path in sources:
            self.write(path, "def test_example(): assert True\n")
        workflow = ".github/workflows/tests.yml"
        self.write(workflow, """jobs:
  test:
    steps:
      - run: pytest tests --ignore=${{ matrix.scope }}
""")
        self.commit("Ordinary CI contains unresolved scope expression")
        controller = RepoControl(repo_path=self.repo, extensions={".py"}, allow_fetch=False)
        self.assertEqual(set(controller.files_group_path()[".py"]), set(sources))
        self.assertEqual(controller.exclusion_report["status"], "unresolved_rule")
        self.assertEqual(controller.exclusion_report["skipped_files"], 0)

        self.write(workflow, """jobs:
  test:
    steps:
      - run: pytest tests --ignore=tests/integration
      - run: pytest tests
""")
        self.commit("Ordinary test commands disagree on ignored scope")
        controller.clear_cache()
        self.assertEqual(set(controller.files_group_path()[".py"]), set(sources))
        self.assertEqual(controller.exclusion_report["status"], "unresolved_rule")
        self.assertEqual(controller.exclusion_report["skipped_files"], 0)

    def test_pytest_configuration_excludes_only_literals_within_explicit_test_roots(self):
        sources = (
            "tests/unit/test_app.py", "tests/integration/test_db.py", "tests/benchmark/test_speed.py",
            "tests/cache.tmp/test_cache.py", "src/integration/test_util.py",
        )
        for path in sources:
            self.write(path, f"# {path}\n")
        self.write("pyproject.toml", '[tool.pytest.ini_options]\n'
                   'testpaths = ["tests"]\n'
                   'norecursedirs = ["integration", "tests/benchmark", "*.tmp"]\n')
        self.commit("Add pytest roots and norecursedirs")
        controller = RepoControl(repo_path=self.repo, extensions={".py"})
        self.assertEqual(set(dict(controller.files_iter_contents())),
                         set(sources) - {"tests/integration/test_db.py", "tests/benchmark/test_speed.py"})
        report = controller.exclusion_report
        self.assertEqual(report["skipped_files"], 2)
        self.assertEqual({row["folder"] for row in report["folders"]},
                         {"tests/integration", "tests/benchmark"})
        self.assertTrue(all("pyproject.toml" in row["source"] for row in report["folders"]))

    def test_native_norecursedirs_without_testpaths_requires_exact_test_descendants(self):
        sources = ("airflow-core/tests/unit/dags/test_input.py",
                   "airflow-core/tests/unit/dags_corrupted/test_data.py",
                   "airflow-core/tests/unit/test_actual.py",
                   "airflow-core/tests/unit/fixtures/test_keep.py",
                   "src/fixtures/test_util.py",
                   "src/airflow/test_other.py")
        for path in sources:
            self.write(path, f"# {path}\n")
        self.write("pyproject.toml", '[tool.pytest]\n'
                   'norecursedirs = ["airflow-core/tests/unit/dags", '
                   '"airflow-core/tests/unit/dags_corrupted", '
                   '"fixtures", "src/airflow", "airflow-core/tests", "*/dags"]\n')
        self.commit("Add native pytest fixture paths")
        controller = RepoControl(repo_path=self.repo, extensions={".py"})
        self.assertEqual(set(dict(controller.files_iter_contents())),
                         set(sources) - set(sources[:2]))
        report = controller.exclusion_report
        self.assertEqual({row["folder"] for row in report["folders"]},
                         {"airflow-core/tests/unit/dags", "airflow-core/tests/unit/dags_corrupted"})
        # Airflow's root config declares a root that does not exist in the pin.
        self.write("pyproject.toml", '[tool.pytest]\n'
                   'testpaths = ["tests"]\n'
                   'norecursedirs = ["airflow-core/tests/unit/dags", "airflow-core/tests/unit/dags_corrupted"]\n')
        self.commit("Missing literal root does not negate concrete fixture exclusions")
        controller.clear_cache()
        self.assertEqual(set(dict(controller.files_iter_contents())), set(sources) - set(sources[:2]))
        self.write(".github/workflows/test.yml", "jobs:\n  unit:\n    steps:\n"
                   "      - run: pytest airflow-core/tests/unit/dags/test_input.py\n")
        self.commit("Explicit unit target overrides recursion ignore")
        controller.clear_cache()
        self.assertIn(sources[0], dict(controller.files_iter_contents()))
        self.assertNotIn(sources[1], dict(controller.files_iter_contents()))

    def test_pytest_ini_explicit_ignore_does_not_require_source_execution(self):
        sources = ("tests/unit/test_app.py", "tests/integration/test_db.py", "src/integration/module.py")
        for path in sources:
            self.write(path, f"# {path}\n")
        self.write("pytest.ini", "[pytest]\ntestpaths = tests\nnorecursedirs = integration\n")
        # Reading repository content must not import conftest or collect tests.
        self.write("tests/conftest.py", 'raise RuntimeError("must not execute upstream config")\n')
        self.commit("Add pytest configuration and non-executable test fixture")
        controller = RepoControl(repo_path=self.repo, extensions={".py"}, batch=True)
        self.assertEqual(set(dict(controller.files_iter_contents())),
                         {"tests/unit/test_app.py", "src/integration/module.py", "tests/conftest.py"})
        report = controller.exclusion_report
        self.assertEqual(report["skipped_files"], 1)
        self.assertEqual([row["folder"] for row in report["folders"]], ["tests/integration"])
        self.assertIn("pytest.ini", report["folders"][0]["source"])

    def test_pytest_ini_takes_priority_over_pyproject_for_the_same_directory(self):
        sources = ("tests/unit/test_app.py", "tests/integration/test_db.py", "tests/fixtures/test_sample.py")
        for path in sources:
            self.write(path, f"# {path}\n")
        self.write("pytest.ini", "[pytest]\ntestpaths = tests\nnorecursedirs = fixtures\n")
        self.write("pyproject.toml", '[tool.pytest.ini_options]\ntestpaths = ["tests"]\n'
                   'norecursedirs = ["integration"]\n')
        self.commit("Add competing pytest configuration files")
        controller = RepoControl(repo_path=self.repo, extensions={".py"})
        self.assertEqual(set(dict(controller.files_iter_contents())),
                         set(sources) - {"tests/fixtures/test_sample.py"})
        self.assertEqual([row["folder"] for row in controller.exclusion_report["folders"]], ["tests/fixtures"])

    def test_maven_surefire_excludes_concrete_folders_not_individual_file_patterns(self):
        sources = ("src/main/java/Integration.java", "src/test/java/integration/DbIT.java",
                   "src/test/java/integration_helpers/HelperTest.java", "src/test/java/other/OtherIT.java")
        for path in sources:
            self.write(path, "class Example {}\n")
        self.write("pom.xml", """<project xmlns="http://maven.apache.org/POM/4.0.0">
          <build><testSourceDirectory>src/test/java</testSourceDirectory><plugins><plugin>
            <artifactId>maven-surefire-plugin</artifactId><configuration><excludes>
              <exclude>integration/**</exclude><exclude>**/*IT.java</exclude>
            </excludes></configuration>
          </plugin></plugins></build>
        </project>""")
        self.commit("Configure literal Surefire subtree and file glob")
        controller = RepoControl(repo_path=self.repo, extensions={".java"}, batch=True)
        self.assertEqual(set(dict(controller.files_iter_contents())),
                         set(sources) - {"src/test/java/integration/DbIT.java"})
        report = controller.exclusion_report
        self.assertEqual(report["skipped_files"], 1)
        self.assertEqual([row["folder"] for row in report["folders"]], ["src/test/java/integration"])
        self.assertIn("pom.xml", report["folders"][0]["source"])

    def test_gradle_excludes_only_explicit_non_unit_sources_separate_from_main_and_test(self):
        sources = ("src/main/java/Example.java", "src/main/java/benchmark/Example.java",
                   "src/test/java/ExampleTest.java", "src/integrationTest/java/ExampleIT.java")
        for path in sources:
            self.write(path, "class Example {}\n")
        self.write("build.gradle", """plugins { id 'java' }
sourceSets {
    integrationTest { java.srcDir 'src/integrationTest/java' }
    benchmark { java.srcDir 'src/main/java/benchmark' }
}
""")
        self.commit("Configure independent and overlapping Gradle source sets")
        controller = RepoControl(repo_path=self.repo, extensions={".java"}, batch=True)
        self.assertEqual(set(dict(controller.files_iter_contents())),
                         set(sources) - {"src/integrationTest/java/ExampleIT.java"})
        report = controller.exclusion_report
        self.assertEqual(report["skipped_files"], 1)
        self.assertEqual([row["folder"] for row in report["folders"]], ["src/integrationTest/java"])
        self.assertIn("build.gradle", report["folders"][0]["source"])

    def test_history_reader_is_cached_for_the_pinned_revision(self):
        self.write("tests/example.py", "def test_example():\n    assert True\n")
        origin = self.commit("Add test")
        controller = RepoControl(repo_path=self.repo)
        first = controller.trace_files(["tests/example.py"])
        history = controller.file_history
        self.assertIsNotNone(history)
        self.assertEqual(first["tests/example.py"]["sha"], origin)
        self.assertEqual(controller.snapshot_sha, origin)

        self.write("tests/example.py", "def test_example():\n    assert 1 == 1\n")
        self.write("tests/new.py", "def test_new():\n    assert True\n")
        later = self.commit("Modify and add tests")
        self.assertEqual(controller.trace_files(["tests/example.py"]), first)
        self.assertIs(controller.file_history, history)
        self.assertEqual(controller.snapshot_sha, origin)

        controller.clear_cache()
        updated = controller.trace_files(["tests/example.py", "tests/new.py"])
        self.assertIsNot(controller.file_history, history)
        self.assertEqual(controller.snapshot_sha, later)
        self.assertEqual(updated["tests/example.py"]["sha"], origin)
        self.assertEqual(updated["tests/new.py"]["sha"], later)

    def test_gitlinks_are_not_read_as_source_blobs(self):
        self.write("module.py", "VALUE = 1\n")
        origin = self.commit("Add source")
        # A Git submodule entry names a commit, not a file's blob.
        self.git("update-index", "--add", "--cacheinfo", f"160000,{origin},nested.py")
        self.git("commit", "--quiet", "-m", "Add gitlink")

        for batch in (False, True):
            controller = RepoControl(repo_path=self.repo, batch=batch, extensions={".py"})
            self.assertEqual(controller.get_files(), ["module.py"])
            self.assertEqual(dict(controller.files_iter_contents()), {"module.py": "VALUE = 1\n"})

    def test_bare_repository_uses_the_same_reader_and_repository_name(self):
        self.write("tests/example.py", "def test_example():\n    assert True\n")
        origin = self.commit("Add test")
        parent = self.workspace / "example-bare"
        parent.mkdir()
        bare = parent / "upstream.git"
        self.git("clone", "--bare", "--quiet", str(self.repo), str(bare))
        controller = RepoControl(repo_path=bare, batch=True, extensions={".py"})

        self.assertEqual(controller.repo_name, "example-bare")
        self.assertEqual(controller.get_files(), ["tests/example.py"])
        self.assertEqual(controller.snapshot_sha, origin)
        self.assertEqual(dict(controller.files_iter_contents()), {
            "tests/example.py": "def test_example():\n    assert True\n",
        })
        self.assertEqual(controller.trace_files(["tests/example.py"])["tests/example.py"]["sha"], origin)

    def test_shared_controller_does_not_import_the_parser(self):
        subprocess.run(
            [sys.executable, "-c", "import sys; from COMMON.tools_repo import RepoControl; "
             "assert 'COMMON.tools_match' not in sys.modules; "
             "assert 'tree_sitter' not in sys.modules"],
            cwd=Path(__file__).resolve().parents[2], capture_output=True, check=True,
        )

    def test_controller_module_can_run_directly_outside_the_project_root(self):
        module = Path(__file__).resolve().parents[2] / "COMMON" / "tools_repo.py"
        subprocess.run([sys.executable, str(module)], cwd=self.workspace, capture_output=True, check=True)


if __name__ == "__main__":
    unittest.main()
