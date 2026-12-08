"""Exercise language/build scope decisions, including ambiguous and mixed cases."""

import unittest

from COMMON.scope_jvm import inspect_jvm_scope


class JvmScopeTest(unittest.TestCase):
    def test_maven_opt_in_only_excludes_test_tree_of_declared_suite_module(self):
        profiles = """<profiles><profile><id>cloud-e2e</id><modules>
            <module>production</module><module>cluster-it</module><module>shared-it</module>
            </modules></profile></profiles>"""
        configs = {
            "pom.xml": f"<project><modules><module>shared-it</module></modules>{profiles}</project>",
            "cluster-it/pom.xml": "<project><name>Cluster Integration Tests</name></project>",
            "shared-it/pom.xml": "<project><name>Shared Integration Tests</name></project>",
            "production/pom.xml": "<project><name>Cloud driver</name></project>",
        }
        paths = {f"{m}/src/{purpose}/java/Thing.java"
                 for m in ["production", "cluster-it", "shared-it"] for purpose in ["main", "test"]}
        rules, _ = inspect_jvm_scope(configs, paths)
        self.assertEqual(set(rules), {"cluster-it/src/test"})
        self.assertIn("cloud-e2e", rules["cluster-it/src/test"]["reason"])
        configs["pom.xml"] = configs["pom.xml"].replace("<profile>", "<profile><activation><activeByDefault>true</activeByDefault></activation>")
        self.assertEqual(inspect_jvm_scope(configs, paths)[0], {})

    def test_gradle_resolves_project_alias_and_preserves_conditional_and_shared_sources(self):
        suite = """
            sourceSets {
              integration { java.srcDir "$projectDir/src/integration/java" }
            }
            task integrationTest(type: Test) {
              testClassesDirs = sourceSets.integration.output.classesDirs
            }
        """
        configs = {
            "settings.gradle": "include 'aws'\nproject(':aws').name = 'lib-aws'\ninclude 'azure'\ninclude 'delta'",
            "build.gradle": (
                "project(':lib-aws') {" + suite + "}\n"
                "project(':azure') {" + suite + "sourceSets { test { java.srcDir 'src/integration/java' } }}\n"
                "project(':delta') { if (enabled) {" + suite + "}}\n"
                "// project(':unknown') {" + suite.replace("\n", " ") + "}"
            ),
        }
        paths = {f"{module}/src/integration/java/Test.java" for module in ("aws", "azure", "delta", "unknown")}
        rules, _ = inspect_jvm_scope(configs, paths)
        self.assertEqual(set(rules), {"aws/src/integration/java"})
        self.assertIn("sourceSets.integration", rules["aws/src/integration/java"]["reason"])

    def test_gradle_java_checks_scoped_plugin_application_and_both_task_filters(self):
        plugin = """
            class Tasks implements Plugin {
              void apply(project) {
                project.ext.unitTasks = {
                  project.test {
                    include '**/Test*.class'
                    include '**/*Test.class'
                  }
                }
                project.ext.integrationTasks = {
                  project.task('integrationTest', type: Test) {
                    include '**/*IT.class'
                    exclude '**/LegacyIT.class'
                  }
                }
              }
            }
        """
        build = "plugins { id 'example.tests' }\nunitTasks()\nintegrationTasks()"
        configs = {
            "settings.gradle": "include 'lib'\ninclude 'other'",
            "buildSrc/build.gradle.kts": """gradlePlugin { plugins { create("tasks") {
                id = "example.tests"
                implementationClass = "example.Tasks"
            }}}""",
            "buildSrc/src/main/groovy/example/Tasks.groovy": plugin,
            "lib/build.gradle": build,
            "other/build.gradle": "plugins { id 'example.tests' }\nunitTasks()",
            "nested/settings.gradle": "",
            "nested/lib/build.gradle": build,
            "not-included/build.gradle": build,
        }
        paths = {f"{module}/src/test/java/pkg/{name}.java" for module in ["lib", "other", "nested/lib", "not-included"]
                 for name in ["DriverIT", "TestDriverIT", "LegacyIT", "WorkerTest"]}
        paths.add("lib/src/main/java/pkg/DriverIT.java")
        self.assertEqual(set(inspect_jvm_scope(configs, paths, provisional=True)[0]), {"lib/src/test/java/pkg/DriverIT.java"})
        self.assertFalse(inspect_jvm_scope(configs, paths)[0])
        configs["lib/src/test/java/pkg/DriverIT.java"] = "public class DriverIT {}"
        rules, _ = inspect_jvm_scope(configs, paths)
        self.assertEqual(set(rules), {"lib/src/test/java/pkg/DriverIT.java"})
        self.assertEqual(rules["lib/src/test/java/pkg/DriverIT.java"]["kind"], "file")
        configs["build.gradle"] = "subprojects { test { include '**/*IT.class' } }"
        self.assertFalse(inspect_jvm_scope(configs, paths)[0])

    def test_gradle_dynamic_or_conflicting_unit_filters_retain_class(self):
        module = """
            test { include '**/*Test.class' }
            task integrationTest(type: Test) { include '**/*IT.class' }
        """
        paths = {"src/test/java/ProbeIT.java"}
        def checked(build, source="class ProbeIT {}"):
            configs = {"build.gradle": build, "src/test/java/ProbeIT.java": source}
            return inspect_jvm_scope(configs, paths)[0]
        self.assertEqual(set(checked(module)), paths)
        for source in ["class ProbeIT {} class UnitTest {}", "class ProbeIT { static class UnitTest {} }",
                       "class DifferentName {}", "class ProbeIT { invalid(", "class ProbeIT {}\n//\udcff"]:
            with self.subTest(source=source):
                self.assertEqual(checked(module, source), {})
        for override in ["test { include userPattern }", "test { include '**/*IT.class' }",
                         "test { includes = [] }", "test.includes = []", "test { includes.add('**/*IT.class') }",
                         "test { if (flag) { include '**/*IT.class' } }",
                         "if (project.hasProperty('optIn')) { test { include '**/*IT.class' } }",
                         "tasks.withType<Test>().configureEach { include('**/*IT.class') }",
                         "tasks.named<Test>('test') { include('**/*IT.class') }",
                         "tasks.withType(Test).configureEach { include '**/*IT.class' }"]:
            with self.subTest(override=override):
                self.assertEqual(checked(module + override), {})


if __name__ == "__main__":
    unittest.main()
