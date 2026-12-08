"""Exercise future-declaration safeguards against actual file histories."""
import json
import unittest

from Wilson.tests import test_rq1_origin_targets as fixtures


class ForwardTargetTest(unittest.TestCase):
    setUp = fixtures.OriginalTargetTest.setUp
    git = fixtures.OriginalTargetTest.git
    commit = fixtures.OriginalTargetTest.commit
    compare = fixtures.OriginalTargetTest.compare
    test_path = fixtures.OriginalTargetTest.test_path
    alpha = fixtures.OriginalTargetTest.alpha
    check_alpha = fixtures.OriginalTargetTest.check_alpha

    def test_forward_path_reuse_keeps_original_reference_open(self):
        self.commit("Check a future function", {self.test_path: self.check_alpha})
        self.commit("First implementation", {self.alpha: "def validate(): return 1\n"})
        self.commit("Retire original path", {self.alpha: None})
        self.commit("An unrelated implementation reuses the path", {self.alpha: "def validate(): return 0\n"})
        _, row = self.compare()
        self.assertEqual((row["file_timing"], json.loads(row["module_paths"])), ("Unresolved", []))

    def test_retired_module_in_another_source_root_competes_with_later_declaration(self):
        self.commit("Check not-yet-built package", {self.test_path: self.check_alpha})
        previous = "legacy/src/pkg/alpha.py"
        self.commit("Supply earlier implementation", {previous: "def validate(): return 1\n"})
        self.commit("Retire earlier implementation", {previous: None})
        self.commit("Introduce unrelated implementation", {self.alpha: "def validate(): return 0\n"})
        _, row = self.compare()
        self.assertEqual((row["file_timing"], json.loads(row["module_paths"])), ("Unresolved", []))

    def test_existing_stdlib_binding_is_not_a_future_repository_target(self):
        self.commit("Check an existing standard-library function", {
            self.test_path: "from statistics import mean\ndef test_mean(): assert mean([1, 2]) == 1.5\n"})
        self.commit("Introduce an unrelated local module", {"src/statistics.py": "def mean(items): return 0\n"})
        _, row = self.compare()
        self.assertEqual(row["file_timing"], "Unresolved")
        self.assertEqual(json.loads(row["module_paths"]), [])

    def test_historical_package_binding_shadows_later_submodule(self):
        self.commit("Original package dynamically exports its own alpha attribute", {
            self.test_path: self.check_alpha,
            "src/pkg/__init__.py": "def __getattr__(name): return load_plugin(name)\n"})
        self.commit("Add a distinct importable submodule", {self.alpha: "def validate(): return False\n"})
        _, row = self.compare()
        self.assertEqual((row["file_timing"], json.loads(row["module_paths"])), ("Unresolved", []))

    def test_forward_java_and_web_imports_need_a_checked_local_declaration(self):
        java = "src/test/java/pkg/FeatureTest.java"
        js = "ui/feature.test.ts"
        java_impl = "src/main/java/pkg/Alpha.java"
        js_impl = "ui/alpha.ts"
        test_sha = self.commit("Check explicit future declarations", {
            java: "package pkg; import org.junit.Test; import pkg.Alpha; import static org.junit.Assert.assertTrue;\n"
                  "class FeatureTest { @Test public void ready() { assertTrue(Alpha.ready()); } }\n",
            js: "import { ready } from './alpha'; import { test, expect } from 'vitest';\n"
                "test('is ready', () => { expect(ready()).toBe(true); });\n",
        })
        added = self.commit("Supply verified declarations", {
            java_impl: "package pkg; public class Alpha { public static boolean ready() { return true; } }\n",
            js_impl: "export function ready() { return true; }\n",
        })
        for path, target in ((java, java_impl), (js, js_impl)):
            with self.subTest(path=path):
                _, row = self.compare(path)
                self.assertEqual((row["file_timing"], json.loads(row["module_paths"])), ("Before", [target]))
                check, = [r for r in json.loads(row["evidence"]) if r["module"]]
                self.assertEqual((check["assertion_revision"], check["declaration_revision"]), (test_sha, added))
