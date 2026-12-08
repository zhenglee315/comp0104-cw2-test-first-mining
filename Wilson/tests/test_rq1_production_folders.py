"""Check production-directory exceptions against a pinned local Git history."""

import csv
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from textwrap import dedent

from COMMON.tools_repo import RepoTestAnalysis
from Wilson.scripts.repository_analysis import RepositoryAnalysis


class ProductionFoldersTest(unittest.TestCase):
    hatch_project = dedent('''\
        [build-system]
        requires = ["hatchling"]
        build-backend = "hatchling.build"

        [tool.hatch.build.targets.wheel]
        packages = ["src/engine"]
    ''')

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.repo = Path(directory.name)
        self.git("init", "-q")
        self.git("config", "user.name", "Test Author")
        self.git("config", "user.email", "test@example.invalid")
        self.git("config", "commit.gpgsign", "false")

    def git(self, *args):
        return subprocess.check_output(["git", "-C", self.repo, *args], text=True).strip()

    def commit(self, message, files):
        for name, content in files.items():
            path = self.repo / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8")
        self.git("add", ".")
        self.git("commit", "-qm", message)
        return self.git("rev-parse", "HEAD")

    def test_opt_in_adds_only_eligible_modules_and_preserves_the_selected_cohort(self):
        direct = "docs/engine/reader.py"
        nested = "docs/engine/io/writer.py"
        early_test = "docs/engine/acceptance.py"
        late_test = "tests/test_read.py"
        regular = "src/main.py"
        ineligible = (
            "docs/engineers/sibling.py", "other/docs/engine/wrong_root.py",
            "docs/engine/tests/helpers/utility.py", "docs/engine/fixtures/sample.py",
            "docs/engine/test_adapter.py", "docs/engine/adapter_test.py",
            "docs/engine/conftest.py", "docs/engine/setup.py",
        )
        read_commit = self.commit("Add reader and adjacent files", {
            **dict.fromkeys((*ineligible, regular), "def value(): return True\n"),
            direct: "def read(): return True\n",
        })
        test_commit = self.commit("Add the two retained tests", {
            late_test: "from docs.engine.reader import read\ndef test_read():\n    assert read()\n",
            early_test: "from docs.engine.io.writer import write\ndef test_write():\n    assert write()\n",
        })
        pin = self.commit("Add writer", {nested: "def write(): return True\n"})
        modes = {"included": {early_test: (), late_test: ()}}

        def compare(**options):
            return RepoTestAnalysis.compare_modes("example", self.repo, pin, modes,
                                                  include_pairs=True, **options)

        default = compare()
        self.assertEqual(default, compare(production_include_folders=()))
        summary, rows = default
        self.assertEqual(summary["included"]["rq1_selected"], 2)
        self.assertEqual({row["test_path"] for row in rows}, {early_test, late_test})
        self.assertTrue(all(json.loads(row["module_paths"]) == [] for row in rows))

        include = ("docs/engine",)
        index = RepoTestAnalysis("example", self.repo, pin, test_paths=modes["included"],
                                 production_include_folders=include)
        self.assertEqual(set(index._module_blobs), {direct, nested, regular})
        self.assertEqual(set(index.tests), {early_test, late_test})

        summary, rows = compare(production_include_folders=include)
        self.assertEqual(summary["included"]["rq1_selected"], 2)
        self.assertEqual(summary["included"]["rq1_matched"], 2)
        outcomes = {row["test_path"]: (json.loads(row["module_paths"]), row["match_status"],
                                       row["test_add_commit"], row["module_add_commit"], row["file_timing"])
                    for row in rows}
        self.assertEqual(outcomes, {
            early_test: ([nested], "Matched", test_commit, pin, "Before"),
            late_test: ([direct], "Matched", test_commit, read_commit, "After"),
        })

    def test_auto_recovers_a_used_module_and_compares_its_git_origin(self):
        target = "src/engine/spec/format.py"
        bootstrap = "src/engine/bootstrap.py"
        test = "tests/test_format.py"
        introduced = self.commit("Publish plugin and register it", {
            "pyproject.toml": self.hatch_project,
            "src/engine/__init__.py": "",
            "src/engine/spec/__init__.py": "",
            target: "def valid(): return True\n",
            bootstrap: dedent("""\
                from engine.spec import format as rules

                def start(manager):
                    manager.register(rules)
            """),
        })
        pin = self.commit("Check the registered plugin", {
            test: "from engine.spec.format import valid\ndef test_format():\n    assert valid()\n",
        })
        # The working tree differs from both revisions. Evidence must come from Git.
        (self.repo / bootstrap).write_text("", encoding="utf-8")
        (self.repo / "pyproject.toml").write_text("", encoding="utf-8")
        modes = {"included": [test], "manual": [test]}

        def evaluate(**options):
            return RepoTestAnalysis.compare_modes("sample", self.repo, pin, modes,
                                                  include_pairs=True, **options)

        baseline = evaluate()
        self.assertEqual(evaluate(auto_detect_production_modules=False), baseline)
        counts, rows = baseline
        self.assertTrue(all(r["rq1_selected"] == 1 for r in counts.values()))
        self.assertTrue(all(json.loads(row["module_paths"]) == [] for row in rows))
        counts, rows = evaluate(auto_detect_production_modules=True)
        self.assertEqual(set(counts), set(modes))
        for mode in modes:
            self.assertEqual((counts[mode]["rq1_selected"], counts[mode]["rq1_matched"]), (1, 1))
            recovered = counts[mode]["rq1_recovered_modules"]
            self.assertEqual(set(recovered), {target})
            evidence = recovered[target]
            self.assertEqual((evidence["config_path"], evidence["caller_path"], evidence["import_line"],
                              evidence["use_line"], evidence["snapshot_sha"]),
                             ("pyproject.toml", bootstrap, 1, 4, pin))
        self.assertEqual(len(rows), 2)
        for row in rows:
            self.assertEqual(json.loads(row["module_paths"]), [target])
            self.assertEqual((row["test_path"], row["test_add_commit"], row["module_add_commit"],
                              row["file_timing"]), (test, pin, introduced, "After"))
        with tempfile.TemporaryDirectory() as output:
            analysis = RepositoryAnalysis(repo={"sample": self.repo}, revision=pin,
                                          auto_detect_production_modules=True, max_workers=1)
            analysis.run(csv_summary=True, csv_RQ1=True, output_dir=output)
            with (Path(output) / "summary.csv").open() as stream:
                exports = list(csv.DictReader(stream))
        self.assertEqual({row["mode"] for row in exports}, {"included", "automatic", "manual"})
        for row in exports:
            self.assertEqual(json.loads(row["rq1_recovered_modules"]), counts["included"]["rq1_recovered_modules"])
            self.assertEqual((row["rq1_selected"], row["rq1_matched"], row["rq1_file_after"]), ("1", "1", "1"))

    def test_auto_requires_independent_runtime_use_and_wheel_membership_per_file(self):
        excluded = "src/engine/spec/"

        def module(name):
            return excluded + name + ".py"

        modules = ("used", "relative", "unused", "dead", "cross_wheel", "type_only", "shadow", "skipped",
                   "cycle_a", "cycle_b", "from_test", "duplicate", "duplicate/__init__", "reexport",
                   "test_named", "conftest")
        sources = {module(name): "def execute(): return 1\n" for name in modules}
        sources.update({
            "pyproject.toml": self.hatch_project + '\nexclude = ["src/engine/spec/skipped.py"]\n',
            "src/engine/__init__.py": "",
            "src/engine/spec/__init__.py": "from engine.alternate import reexport\n",
            "src/engine/alternate.py": "reexport = object()\n",
            "src/engine/consumer.py": dedent("""\
                from typing import TYPE_CHECKING
                from engine.spec import used, shadow, dead, unused, skipped, duplicate, reexport, test_named, conftest
                from engine.fixtures import obstacle
                from .spec import relative as local_module
                if TYPE_CHECKING:
                    from engine.spec import type_only
                    type_only.execute()

                def run(shadow):
                    shadow.execute()
                    used.execute()
                    local_module.execute()
                    skipped.execute()
                    duplicate.execute()
                    reexport.execute()
                    test_named.execute()
                    conftest.execute()
                    obstacle.execute()
                    return None
                    dead.execute()
            """),
            "src/engine/fixtures.py": "def unrelated(): pass\n",
            "src/engine/fixtures/obstacle.py": "def execute(): return 1\n",
            "companion/pyproject.toml": self.hatch_project.replace("src/engine", "src/companion"),
            "companion/src/companion/consumer.py": "from engine.spec import cross_wheel\ncross_wheel.execute()\n",
            module("cycle_a"): "from engine.spec import cycle_b\ncycle_b.execute()\n",
            module("cycle_b"): "from engine.spec import cycle_a\ncycle_a.execute()\n",
            "tests/test_entry.py": "from engine.spec import from_test\ndef test_entry():\n    assert from_test.execute()\n",
        })
        pin = self.commit("Add runtime, unit tests, and a wheel exclusion", sources)
        engine = RepoTestAnalysis("sample", self.repo, pin, test_paths=["tests/test_entry.py"],
                                  auto_detect_production_modules=True)
        self.assertEqual({p for p in engine._module_blobs if p.startswith(excluded)},
                         {module("used"), module("relative")})
        self.assertNotIn("src/engine/fixtures/obstacle.py", engine._module_blobs)
        self.assertEqual(set(engine.tests), {"tests/test_entry.py"})

    def test_wheel_import_name_matches_assertions_outside_conventional_source_roots(self):
        package = "components/vendors/engine"
        target = f"{package}/spec/format.py"
        test = "tests/test_result.py"
        pin = self.commit("Ship engine from a custom package root", {
            "pyproject.toml": self.hatch_project.replace("src/engine", package),
            f"{package}/__init__.py": "",
            f"{package}/spec/__init__.py": "",
            f"{package}/service.py": "from engine.spec import format\nformat.value()\n",
            target: "def value(): return 42\n",
            test: "from engine.spec.format import value\ndef test_result():\n    assert value() == 42\n",
        })
        summary, rows = RepoTestAnalysis.compare_modes(
            "sample", self.repo, pin, {"included": [test]}, include_pairs=True, auto_detect_production_modules=True,
        )
        evidence = summary["included"]["rq1_recovered_modules"][target]
        self.assertEqual(evidence["module_name"], "engine.spec.format")
        self.assertEqual((rows[0]["match_status"], json.loads(rows[0]["module_paths"]), rows[0]["file_timing"]),
                         ("Matched", [target], "Same"))

    def test_unsupported_wheel_layout_still_allows_an_explicit_manual_exception(self):
        target = "src/engine/spec/reader.py"
        pin = self.commit("Configure a different backend", {
            "pyproject.toml": self.hatch_project.replace("hatchling.build", "custom_backend"),
            "src/engine/__init__.py": "",
            "src/engine/spec/__init__.py": "",
            "src/engine/reader_runtime.py": "from engine.spec import reader\nreader.run()\n",
            target: "def run(): return 42\n",
        })

        def index(**options):
            return RepoTestAnalysis("sample", self.repo, pin, test_paths=[],
                                    auto_detect_production_modules=True, **options)

        self.assertNotIn(target, index()._module_blobs)
        self.assertIn(target, index(production_include_folders=["src/engine/spec"])._module_blobs)

    def test_wheel_respects_vcs_exclusions_and_defers_to_nested_ownership(self):
        tracked = "src/engine/spec/private.py"
        nested = "src/engine/spec/nested/member.py"
        self.commit("Track modules before narrowing the wheel", {
            "pyproject.toml": self.hatch_project,
            "src/engine/__init__.py": "",
            "src/engine/spec/__init__.py": "",
            tracked: "def value(): return 41\n",
            nested: "def value(): return 42\n",
            "src/engine/main.py": dedent("""\
                from engine.spec import private
                from engine.spec.nested import member
                private.value()
                member.value()
            """),
        })
        ignored = self.commit("Give the nested project its own packaging and ignore a tracked file", {
            ".gitignore": "/src/engine/spec/private.py\n",
            "src/engine/spec/nested/pyproject.toml": '[build-system]\nbuild-backend = "other.backend"\n',
        })
        restored = self.commit("Opt the wheel out of VCS ignores", {
            "pyproject.toml": self.hatch_project + "\nignore-vcs = true\n",
        })
        (self.repo / "hatch.toml").symlink_to("config/hatch-policy.toml")
        linked = self.commit("Load alternate wheel policy through a symlink", {
            "config/hatch-policy.toml": '[build.targets.wheel]\nexclude = ["src/engine/spec/private.py"]\n',
        })
        for pin, recovered in [(ignored, set()), (restored, {tracked}), (linked, set())]:
            with self.subTest(pin=pin):
                engine = RepoTestAnalysis("sample", self.repo, pin, test_paths=[], auto_detect_production_modules=True)
                self.assertEqual(set(engine.recovered_production_modules), recovered)
