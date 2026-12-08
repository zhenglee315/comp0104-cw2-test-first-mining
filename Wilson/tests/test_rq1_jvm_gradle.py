"""Build ownership may disambiguate a checked JVM declaration at the snapshot."""

from collections import defaultdict
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from COMMON.rq1_git_detail import GitDetailEvidence, _native_checks
from COMMON.rq1_jvm import collect_jvm_assertions


class GradleAssertionTests(unittest.TestCase):
    test = "versions/one/src/test/java/pkg/PoolTest.java"
    module = "versions/one/src/main/java/pkg/Pool.java"
    other = "versions/two/src/main/java/pkg/Pool.java"
    declaration = "package pkg; class Pool { static int poll() { return 1; } }"
    test_source = """
        package pkg;
        import static com.google.common.truth.Truth.assertThat;
        class PoolTest {
            @org.junit.Test public void testPoll() {
                assertThat(Pool.poll()).isEqualTo(1);
            }
        }
    """
    settings = """
        include ':p1', ':p2', ':bridge'
        project(':p1').projectDir = file('versions/one')
        project(':p2').projectDir = file('versions/two')
    """
    build = "subprojects { apply plugin: 'java-library' }"

    def check(self, build=None, settings=None, source=None, extra=None, path=None, production=None):
        path = path or self.test
        gradle = {"settings.gradle": self.settings if settings is None else settings,
                  "build.gradle": self.build if build is None else build, **(extra or {})}
        result = collect_jvm_assertions(
            {path: source or self.test_source}, production or {self.module: self.declaration, self.other: self.declaration},
            gradle_sources=gradle,
        )
        return [row for rows in result[path].values() for row in rows]

    def test_checked_member_of_same_literal_subproject(self):
        rows = self.check()
        self.assertEqual([(r["module"], r["symbol"], r["gradle_settings"], r["gradle_project_dir"]) for r in rows],
                         [(self.module, "pkg.Pool.poll", "settings.gradle", "versions/one")])
        other = self.check(path=self.test.replace("/one/", "/two/"))
        self.assertEqual(other[0]["module"], self.other)
        source = self.test_source.replace("Pool.poll()", "Pool.missing()")
        self.assertEqual(self.check(source=source)[0]["module"], "")

    def test_layout_or_orphan_scripts_alone_cannot_bind_a_target(self):
        for change in ({"settings": ""}, {"build": ""}, {"path": self.test.replace("/test/", "/integration/")},
                       {"build": "", "extra": {"examples/build.gradle": self.build}},
                       {"extra": {"versions/one/settings.gradle": ""}},
                       {"build": "if (false) {\nproject(':p1') { apply plugin: 'java-library' }\n}"},
                       {"extra": {"versions/one/build.gradle": "sourceSets { main { java.exclude '**/Pool.java' } }"}},
                       {"extra": {"versions/one/build.gradle": "tasks.named('compileJava') { exclude 'pkg/Pool.java' }"}},
                       {"extra": {"versions/one/build.gradle": "dependencies.add('testImplementation', project(':p2'))"}},
                       {"build": "", "extra": {"versions/one/build.gradle": "plugins { id 'java' apply false }"}},
                       {"settings": self.settings + "\nproject(':p1').projectDir = file(selectDirectory())"},
                       {"production": {self.module: self.declaration, self.other: self.declaration,
                                       "vendor/Pool.java": self.declaration}},
                       {"production": {self.module: self.declaration, self.other: self.declaration,
                                       self.module.replace("pkg/", "other/"): self.declaration}}):
            with self.subTest(change=change):
                self.assertEqual(self.check(**change)[0]["module"], "")

    def test_direct_transitive_and_dynamic_classpaths_decline(self):
        for dependency in ("testImplementation project(':p2')", "testImplementation project(selectProject())",
                           "testImplementation projects.p2", "implementation project(':unknown')"):
            with self.subTest(dependency=dependency):
                self.assertEqual(self.check(extra={"versions/one/build.gradle": f"dependencies {{ {dependency} }}"}
                                            )[0]["module"], "")
        extra = {"versions/one/build.gradle": "dependencies { implementation project(':bridge') }",
                 "bridge/build.gradle": "dependencies { api project(':p2') }"}
        self.assertEqual(self.check(extra=extra)[0]["module"], "")

    def test_applied_scripts_and_custom_source_roots(self):
        extras = {"config.gradle": "subprojects { sourceSets.test.java.srcDir 'foreign' }"}
        for directive in ("apply from: 'config.gradle'", "apply from: computeFile()", "apply from: 'missing.gradle'"):
            with self.subTest(directive=directive):
                self.assertEqual(self.check(build=self.build + "\n" + directive, extra=extras)[0]["module"], "")
        # A script in a directory that settings does not include has no effect until applied.
        extra = {"variants/build.gradle": "project(':p1') { dependencies { implementation project(':p2') } }"}
        self.assertEqual(self.check(extra=extra)[0]["module"], self.module)
        self.assertEqual(self.check(build=self.build + "\napply from: 'variants/build.gradle'",
                                    extra=extra)[0]["module"], "")
        extra = {"versions/one/override.gradle": "sourceSets.test.java.srcDir 'foreign'", "override.gradle": ""}
        build = self.build + "\nproject(':p1') { apply from: 'override.gradle' }"
        self.assertEqual(self.check(build=build, extra=extra)[0]["module"], "")

    def test_scala_plugin_and_conventional_scala_roots(self):
        test = self.test.replace("/java/", "/scala/").replace(".java", ".scala")
        module = self.module.replace("/java/", "/scala/").replace(".java", ".scala")
        declaration = "package pkg\nobject Pool { def poll(): Int = 1 }"
        source = 'package pkg\nclass PoolTest { def testPoll(): Unit = { assert(Pool.poll() == 1) } }'
        args = dict(path=test, production={module: declaration, module.replace("/one/", "/two/"): declaration},
                    source=source)
        self.assertFalse(any(r["module"] for r in self.check(**args)))
        result = collect_jvm_assertions({test: source}, args["production"], {test: ["PoolTest.testPoll"]},
                                        gradle_sources={"settings.gradle": self.settings,
                                                        "build.gradle": "subprojects { apply plugin: 'scala' }"})
        self.assertEqual([r["module"] for r in result[test]["PoolTest.testPoll"]], [module])

    def test_scoped_current_assertion_cannot_claim_a_historical_reference(self):
        row, = self.check()
        methods = {"PoolTest.testPoll": [row], "unresolved": []}
        probes = defaultdict(list)
        _native_checks(self.test, methods, lambda _: self.test_source.encode(), "test", probes)
        self.assertFalse(probes)
        with tempfile.TemporaryDirectory() as tmp:
            def git(*args):
                return subprocess.check_output(["git", "-C", tmp, *args], text=True).strip()
            git("init", "-q")
            for name, text in ((self.test, self.test_source), (self.module, self.declaration)):
                path = Path(tmp, name)
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(text, encoding="utf-8")
            git("add", ".")
            git("-c", "user.name=Test", "-c", "user.email=test@localhost", "-c", "commit.gpgsign=false",
                "commit", "-qm", "Introduce checked assertion")
            with patch("COMMON.rq1_git_references.enrich_references") as replay:
                GitDetailEvidence(tmp, git("rev-parse", "HEAD")).enrich(
                    {self.test: methods}, {self.test: git("rev-parse", f"HEAD:{self.test}")},
                    {self.module: git("rev-parse", f"HEAD:{self.module}")}, python_modules={})
                replay.assert_not_called()
