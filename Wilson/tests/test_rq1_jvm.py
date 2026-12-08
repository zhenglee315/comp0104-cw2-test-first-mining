"""Regression tests for assertion-based Java and Scala RQ1 matching."""

import unittest

from COMMON.rq1_jvm import collect_jvm_assertions


class JvmAssertionEvidenceTest(unittest.TestCase):
    production = {
        "src/main/java/sample/Tool.java": """
            package sample;
            public class Tool {
                public int compute() { return 7; }
                public static int parse(String x) { return 3; }
            }
        """,
        "src/main/java/sample/Other.java": """
            package sample;
            public class Other {
                public static int run() { return 7; }
            }
        """,
        "src/main/scala/sample/Utils.scala": """
            package sample
            object Utils {
                def parse(text: String): Int = 3
            }
            class Calculator {
                def compute(): Int = 7
            }
        """,
    }

    def read(self, path, source, names=None, production=None):
        requested = {path: names} if names is not None else None
        return collect_jvm_assertions({path: source}, production or self.production, requested)[path]

    @staticmethod
    def modules(evidence):
        return {row["module"] for row in evidence}

    def test_java_declared_constructor_and_checked_local_result(self):
        source = """
            package tests;
            import sample.Tool;
            import org.junit.jupiter.api.Test;
            import static org.junit.jupiter.api.Assertions.assertEquals;
            class ToolTest {
                @Test void computes() {
                    Tool tool = new Tool();
                    int value = tool.compute();
                    assertEquals(7, value);
                }
                @Test void skips() {
                    assertEquals(1, 1);
                }
            }
        """
        result = self.read("tests/ToolTest.java", source, ["computes"])
        self.assertEqual(list(result), ["ToolTest.computes"])
        rows = result["ToolTest.computes"]
        self.assertEqual(self.modules(rows), {"src/main/java/sample/Tool.java"})
        self.assertEqual(rows[0]["symbol"], "sample.Tool.compute")

    def test_java_same_package_static_import_and_expected_exception(self):
        source = """
            package sample;
            import org.testng.annotations.Test;
            import static sample.Tool.parse;
            class ToolTests {
                @Test void all() {
                    assertEquals(3, parse("x"));
                    assertEquals(7, new Tool().compute());
                    assertThrows(RuntimeException.class, () -> Tool.parse("bad"));
                }
            }
        """
        result = self.read("tests/ToolTests.java", source)
        self.assertEqual(self.modules(result["ToolTests.all"]), {"src/main/java/sample/Tool.java"})
        self.assertEqual(len(result["ToolTests.all"]), 3)

    def test_java_assertions_on_two_modules_and_unverified_call(self):
        source = """
            package sample;
            import org.junit.Test;
            class MixedTest {
                @Test public void mixed() {
                    assertTrue(Tool.parse("a") > 0 && Other.run() > 0);
                }
                @Test public void fluent() {
                    assertThat(Tool.parse("a")).isEqualTo(Other.run());
                }
                @Test public void unknown() {
                    var tool = new Tool();
                    assertTrue(tool.notDeclared());
                }
                @Test public void noUse() {
                    Tool tool = new Tool();
                    assertTrue(true);
                }
            }
        """
        result = self.read("tests/MixedTest.java", source)
        self.assertEqual(self.modules(result["MixedTest.mixed"]),
                         {"src/main/java/sample/Tool.java", "src/main/java/sample/Other.java"})
        fluent = result["MixedTest.fluent"]
        self.assertEqual(self.modules(fluent), {"src/main/java/sample/Tool.java"})
        self.assertEqual(fluent[0]["expected_symbols"],
                         [{"path": "src/main/java/sample/Other.java", "symbol": "sample.Other.run"}])
        self.assertEqual(self.modules(result["MixedTest.unknown"]), {""})
        self.assertEqual(self.modules(result["MixedTest.noUse"]), {""})

    def test_scala_aliases_same_package_and_curried_assertions(self):
        source = """
            package tests
            import sample.{Utils => Parser}
            import sample.Calculator
            import org.scalatest.funsuite.AnyFunSuite
            class UtilitySuite extends AnyFunSuite {
                test("parse") { assert(Parser.parse("a") == 3) }
                test("calculate.value") {
                    val calculator = new Calculator()
                    val value = calculator.compute()
                    assert(value == 7)
                    assertResult(7) { calculator.compute() }
                }
            }
        """
        result = self.read("tests/UtilitySuite.scala", source, ["parse", "calculate.value"])
        self.assertEqual(set(result), {"UtilitySuite.parse", "UtilitySuite.calculate.value"})
        for rows in result.values():
            self.assertEqual(self.modules(rows), {"src/main/scala/sample/Utils.scala"})

    def test_truth_checks_the_static_imports_actual_with_duplicate_class_names(self):
        source = """
            package tests;
            import org.junit.Test;
            import static com.google.common.truth.Truth.assertThat;
            import static sample.Tool.parse;
            import sample.Other;
            class TruthTest {
                @Test public void checked() {
                    assertThat(
                        parse("yes"))
                        .isEqualTo(Other.run());
                }
                @Test public void builderOnly() { assertThat(parse("unused")); }
            }
        """
        production = dict(self.production)
        production["other/src/Tool.java"] = "package other; class Tool { static int parse(String s) {return 1;} }"
        result = self.read("tests/TruthTest.java", source, production=production)
        row, = result["TruthTest.checked"]
        self.assertEqual((row["module"], row["symbol"], row["evidence_kind"]),
                         ("src/main/java/sample/Tool.java", "sample.Tool.parse", "google_truth"))
        self.assertEqual(row["expected_symbols"], [{"path": "src/main/java/sample/Other.java",
                                                    "symbol": "sample.Other.run"}])
        self.assertEqual(result["TruthTest.builderOnly"], [])
        unrelated = source.replace("com.google.common.truth.Truth", "external.Truth")
        self.assertEqual(self.read("tests/TruthTest.java", unrelated)["TruthTest.checked"], [])
        mocked = source.replace("assertThat(\n", "Mockito.mockStatic(sample.Tool.class); assertThat(\n")
        row, = self.read("tests/TruthTest.java", mocked)["TruthTest.checked"]
        self.assertEqual((row["module"], row["candidate_module"]), ("", "src/main/java/sample/Tool.java"))

    def test_duplicate_declarations_and_import_only_are_unresolved(self):
        source = """
            package tests;
            import sample.Tool;
            import org.junit.Test;
            class ToolTest {
                @Test public void ambiguous() { assertEquals(3, Tool.parse("x")); }
                @Test public void justImport() { assertTrue(true); }
            }
        """
        production = dict(self.production)
        production["alternate/Tool.java"] = production["src/main/java/sample/Tool.java"]
        result = self.read("tests/ToolTest.java", source, production=production)
        self.assertEqual(self.modules(result["ToolTest.ambiguous"]), {""})
        self.assertEqual(self.modules(result["ToolTest.justImport"]), {""})

    def test_expected_only_and_unknown_compound_require_review(self):
        source = """
            package sample;
            import org.junit.Test;
            import static org.junit.Assert.assertEquals;
            class ToolTest {
                @Test public void expectedOnly() { assertEquals(Tool.parse("x"), other()); }
                @Test public void separateActual() { assertEquals(Tool.parse("x"), Other.run()); }
                @Test public void compound() { assert Tool.parse("x") > 0 && unknown(); }
                @Test public void expectedMessage() { assertEquals("result", 3, Tool.parse("x")); }
            }
        """
        result = self.read("tests/ToolTest.java", source)
        modules = {"", "src/main/java/sample/Tool.java"}
        expected = [{"path": "src/main/java/sample/Tool.java", "symbol": "sample.Tool.parse"}]
        self.assertEqual(self.modules(result["ToolTest.expectedOnly"]), {""})
        self.assertEqual(result["ToolTest.expectedOnly"][0]["expected_symbols"], expected)
        self.assertEqual(self.modules(result["ToolTest.separateActual"]), {"src/main/java/sample/Other.java"})
        self.assertEqual(result["ToolTest.separateActual"][0]["expected_symbols"], expected)
        self.assertEqual(self.modules(result["ToolTest.compound"]), modules)
        self.assertEqual(self.modules(result["ToolTest.expectedMessage"]), {"src/main/java/sample/Tool.java"})

    def test_external_assertion_owners_and_shadowed_names(self):
        source = """
            package sample;
            import org.junit.Test;
            import static external.Assertions.assertEquals;
            class ToolTest {
                @Test public void wrongOwner() { assertEquals(3, Tool.parse("x")); }
                @Test public void fieldShadow() {
                    Object Tool = new Object();
                    assert Tool.toString() != null;
                }
                @Test public void helperName() { Other.assertTrue(Tool.parse("x") == 3); }
            }
        """
        result = self.read("tests/ToolTest.java", source)
        self.assertEqual(result["ToolTest.wrongOwner"], [])
        self.assertEqual(self.modules(result["ToolTest.fieldShadow"]), {""})
        self.assertEqual(result["ToolTest.helperName"], [])

    def test_testng_actual_first_and_java_block_scope(self):
        source = """
            package sample;
            import org.testng.annotations.Test;
            import static org.testng.Assert.assertEquals;
            class ToolTest {
                @Test public void actualFirst() { assertEquals(Tool.parse("x"), 3); }
                @Test public void blockScope() {
                    { Object Tool = new Object(); }
                    assertEquals(Tool.parse("x"), 3);
                }
            }
        """
        result = self.read("tests/ToolTest.java", source)
        for rows in result.values():
            self.assertEqual(self.modules(rows), {"src/main/java/sample/Tool.java"})

    def test_java_helper_assertions_keep_a_second_subject_open(self):
        source = """
            package sample;
            import org.junit.Test;
            class ToolTest {
                void check(int result) { assert result > 0; }
                void check() { prepare(); }
                @Test public void mixed() {
                    assert Tool.parse("x") > 0;
                    this.check(Other.run());
                }
                @Test public void directOnly() {
                    check();
                    external.check(Other.run());
                    assert Tool.parse("x") > 0;
                }
                class Nested {
                    @Test public void nested() {
                        check(7);
                        assert Tool.parse("x") > 0;
                    }
                }
            }
        """
        rows = self.read("tests/ToolTest.java", source)
        target = "src/main/java/sample/Tool.java"
        self.assertEqual(self.modules(rows["ToolTest.mixed"]), {target, ""})
        self.assertEqual(self.modules(rows["ToolTest.directOnly"]), {target})
        self.assertEqual(self.modules(rows["ToolTest.Nested.nested"]), {target})

    def test_scala_private_helper_and_shadowed_local(self):
        source = """
            package tests
            import sample.Calculator
            class CompSuite extends AnyFunSuite {
                private def checkPod(value: Int): Unit = { assert(value > 0) }
                private def prepare(value: Int): Unit = { println(value) }
                test("two") {
                    val calc = new Calculator()
                    assert(calc.compute() == 7)
                    checkPod(other())
                }
                test("one") {
                    val checkPod = (n: Int) => println(n)
                    checkPod(7)
                    prepare(5)
                    assert(new Calculator().compute() == 7)
                }
            }
        """
        rows = self.read("tests/CompSuite.scala", source)
        target = "src/main/scala/sample/Utils.scala"
        self.assertEqual(self.modules(rows["CompSuite.two"]), {target, ""})
        self.assertEqual(self.modules(rows["CompSuite.one"]), {target})

    def test_private_helper_uses_only_the_argument_checked_as_actual(self):
        source = """
            package sample;
            import org.junit.Test;
            import static org.junit.Assert.assertEquals;
            class ToolTest {
                private void check(int expected, int actual) { assertEquals(expected, actual); }
                @Test public void sampleCase() { check(Tool.parse("expected"), Other.run()); }
            }
        """
        rows = self.read("tests/ToolTest.java", source)["ToolTest.sampleCase"]
        self.assertEqual(self.modules(rows), {"src/main/java/sample/Other.java"})
        row, = rows
        self.assertEqual(row["helper"], "check")
        self.assertEqual(row["helper_line"], 6)
        self.assertEqual(row["line"], 7)
        self.assertEqual(row["expected_symbols"][0]["path"], "src/main/java/sample/Tool.java")

        normalize = source.replace("assertEquals(expected, actual);",
                                   'assertEquals(Tool.parse("a"), Tool.parse("b"));')
        normalize = normalize.replace('check(Tool.parse("expected"), Other.run())', 'check(1, Other.run())')
        assertion, = self.read("tests/ToolTest.java", normalize)["ToolTest.sampleCase"]
        self.assertEqual(assertion["module"], "")


if __name__ == "__main__":
    unittest.main()
