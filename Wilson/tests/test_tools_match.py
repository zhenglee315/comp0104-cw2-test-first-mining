"""Test the shared Tree-sitter scanner, CSV serialization and plots."""

import csv
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.colors import to_hex
from tree_sitter_language_pack import get_parser

from COMMON.tools_match import MatchTreeSitter


class MatchTreeSitterTest(unittest.TestCase):
    """Check the public matcher independently of Git."""

    @staticmethod
    def scan(sources):
        return {record["path"]: record for record in MatchTreeSitter(contents=sources.items()).scan_files()}

    def test_single_scan_for_multiple_languages(self):
        samples = {
            "tests/test_dag.py": (
                "from app.dag import DAG as Workflow\ndef test_dag():\n    assert Workflow()\n",
                "test_dag",
            ),
            "src/DAGTest.java": (
                "import org.junit.Test; class DAGTest { @Test void create(){ assertTrue(true); } }",
                "create",
            ),
            "tests/DAGSuite.scala": (
                'import org.scalatest.funsuite.AnyFunSuite\nclass DAGSuite extends AnyFunSuite { test("create") { assert(true) } }',
                "create",
            ),
            "src/dag_test.go": (
                'package main\nimport "testing"\nfunc TestDAG(t *testing.T) { t.Fatal("bad") }',
                "TestDAG",
            ),
            "src/dag.test.js": (
                "import {DAG} from './dag'; it('create', () => {expect(DAG).toBeDefined()});",
                "create",
            ),
            "src/dag.test.jsx": (
                "import {DAG} from './dag'; it('create jsx', () => {expect(<DAG/>).toBeDefined()});",
                "create jsx",
            ),
            "src/dag.test.ts": (
                "import {DAG as Workflow} from './dag'; test('create', () => {expect(Workflow).toBeDefined()});",
                "create",
            ),
            "src/dag.test.tsx": (
                "import {DAG} from './dag'; test('create tsx', () => {expect(<DAG/>).toBeDefined()});",
                "create tsx",
            ),
            "test/dag_test.dart": (
                "import 'package:test/test.dart'; void main() { test('create', () { expect(1, 1); }); }\n",
                "create",
            ),
            "tests/dag_test.cpp": (
                '#include "dag.h"\nTEST(DAGTest, Create){ EXPECT_EQ(1,1); }',
                "DAGTest.Create",
            ),
            "tests/test_dag.c": (
                '#include "dag.h"\nvoid test_create(){assert(1);}',
                "test_create",
            ),
            "src/dag.rs": (
                "use crate::dag::DAG; #[test] fn create() { assert_eq!(1,1); }",
                "create",
            ),
            "tests/DAGTest.kt": (
                "import org.junit.Test\nclass DAGTest {\n  @Test fun create() { assertEquals(1,1) }\n}\n",
                "create",
            ),
            "tests/test-dag.R": (
                'library(testthat)\ntest_that("create", {expect_equal(1,1)})',
                "create",
            ),
        }
        sources = {path: text for path, (text, _) in samples.items()}
        sources["README.md"] = "not code"
        parsers = {}

        def parser(language):
            parsers[language] = Mock(wraps=get_parser(language))
            return parsers[language]

        with patch("COMMON.tools_match.get_parser", side_effect=parser) as parser_mock:
            records = self.scan(sources)

        self.assertEqual(set(records), set(samples))
        for path, (_, name) in samples.items():
            with self.subTest(path=path):
                self.assertIsNone(records[path]["parse_error"])
                self.assertTrue(records[path]["imports"])
                self.assertIn(name, records[path]["test_functions"])
        self.assertEqual(parser_mock.call_count, len(set(MatchTreeSitter.LANGUAGES.values())))
        self.assertEqual(sum(p.parse.call_count for p in parsers.values()), len(samples))

    def test_python_import_records(self):
        source = (
            "# Unicode comment 中文\n"
            "from app.dag import DAG as Workflow, Task\n"
            "from . import helper\n"
            "from ..other import *\n"
            "import os.path, json as js\n"
            "from __future__ import annotations\n"
        )
        rows = self.scan({"tests/test_dag.py": source})
        imports = rows["tests/test_dag.py"]["imports"]
        self.assertEqual(imports[0], {
            "module": "app.dag", "symbol": "DAG", "alias": "Workflow",
            "local_name": "Workflow", "level": 0, "line": 2,
        })
        self.assertEqual(imports[2]["level"], 1)
        self.assertEqual(imports[2]["module"], "")
        self.assertEqual(imports[3]["level"], 2)
        self.assertIsNone(imports[3]["local_name"])
        self.assertEqual(imports[4]["local_name"], "os")
        self.assertEqual(imports[6]["module"], "__future__")

    def test_production_imports_and_parse_errors_are_not_tests(self):
        rows = self.scan({
            "src/connection.py": (
                "from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n    from app import Client\n"
                "def test_connection():\n    assert True\n"
            ),
            "tests/test_bad.py": "def broken(",
            "tests/test_encoding.py": "# Invalid UTF-8: \udcff",
            "tests/test_ok.py": "def test_ok():\n    assert True\n",
            "src/dag.ts": "import {DAG} from './dag_lib'; test('not a test');",
        })
        self.assertEqual(rows["src/connection.py"]["test_functions"], [])
        self.assertTrue(rows["src/connection.py"]["imports"])
        self.assertEqual(rows["src/dag.ts"]["test_functions"], [])
        self.assertEqual(rows["tests/test_bad.py"]["test_functions"], [])
        self.assertIsNotNone(rows["tests/test_bad.py"]["parse_error"])
        self.assertEqual(rows["tests/test_encoding.py"]["parse_error"], "Source file is not valid UTF-8.")
        self.assertEqual(rows["tests/test_ok.py"]["test_functions"], ["test_ok"])

    def test_grouped_imports(self):
        rows = self.scan({
            "src/module.scala": "import foo.bar.{Baz => B, Qux}\n",
            "src/module.rs": "use crate::other::{X as XX, Y};",
            "src/module.js": "const dag = require('./dag'); import {Task as T} from './tasks';",
            "src/module.go": 'package app\nimport ("testing"; d "app/dag")',
        })
        expected = {
            "src/module.scala": [("foo.bar", "Baz", "B"), ("foo.bar", "Qux", "Qux")],
            "src/module.rs": [("crate::other", "X", "XX"), ("crate::other", "Y", "Y")],
            "src/module.js": [("./dag", None, "dag"), ("./tasks", "Task", "T")],
            "src/module.go": [("testing", None, "testing"), ("app/dag", None, "d")],
        }
        for path, bindings in expected.items():
            with self.subTest(path=path):
                self.assertIsNone(rows[path]["parse_error"])
                self.assertEqual([(item["module"], item["symbol"], item["local_name"])
                                  for item in rows[path]["imports"]], bindings)

    def test_scan_file_reads_local_path(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "test_dag.py"
            path.write_bytes(b"from app.dag import DAG\ndef test_create():\n    assert DAG()\n")
            matcher = MatchTreeSitter(path=path)
            record = matcher.scan_file()
            self.assertEqual(list(matcher.scan_files()), [record])

        self.assertIsInstance(record, dict)
        self.assertEqual(set(record), {"path", "language", "imports", "test_functions", "parse_error"})
        self.assertEqual(record["path"], str(path))
        self.assertEqual(record["language"], "python")
        self.assertIsNone(record["parse_error"])
        self.assertEqual(record["test_functions"], ["test_create"])
        self.assertEqual(record["imports"], [{
            "module": "app.dag", "symbol": "DAG", "alias": None,
            "local_name": "DAG", "level": 0, "line": 1,
        }])

    def test_scan_file_accepts_in_memory_content(self):
        # The path need not exist if the source text or bytes are supplied.
        path = "tests/virtual/not_on_disk.py"
        source = "import app\ndef test_virtual():\n    assert app\n"
        matcher = MatchTreeSitter(path=path, content=source)
        text_record = matcher.scan_file()
        bytes_record = MatchTreeSitter(path=path, content=source.encode("utf-8")).scan_file()
        self.assertEqual(text_record, bytes_record)
        self.assertEqual(list(matcher.scan_files()), [text_record])
        self.assertEqual(text_record["path"], path)
        self.assertEqual(text_record["test_functions"], ["test_virtual"])

    def test_import_evidence_can_be_skipped_without_changing_test_detection(self):
        sources = {
            "tests/test_dag.py": "import app\ndef test_create():\n    assert app\n",
            "tests/dag.test.js": "const dag = require('./dag'); it('create', () => {expect(dag).toBeDefined()});",
            "tests/DAGTest.java": "import org.junit.Test; class DAGTest { @Test void create() {} }",
            "tests/dag_test.go": 'package main\nimport "testing"\nfunc TestDAG(t *testing.T) {}',
            "tests/test_bad.py": "import app\ndef broken(",
            "tests/test_encoding.py": "# Invalid UTF-8: \udcff",
        }
        matcher = MatchTreeSitter(contents=sources.items())
        full = list(matcher.scan_files())
        self.assertTrue(any(record["imports"] for record in full))
        with patch.object(matcher, "_scan_imports", side_effect=AssertionError("import scanning")), \
             patch.object(matcher, "_import_record", side_effect=AssertionError("dependency scanning")):
            tests_only = list(matcher.scan_files(include_imports=False))
        self.assertEqual(tests_only, [dict(record, imports=[]) for record in full])
        self.assertEqual(MatchTreeSitter.summarize_records(tests_only), MatchTreeSitter.summarize_records(full))

    def test_import_switch_propagates_to_single_file_and_directory_scans(self):
        source = "import app\ndef test_create():\n    assert app\n"
        matcher = MatchTreeSitter(path="tests/test_dag.py", content=source)
        full = matcher.scan_file()
        with patch.object(matcher, "_scan_imports", side_effect=AssertionError("import scanning")):
            self.assertEqual(matcher.scan_file(include_imports=False), dict(full, imports=[]))
            self.assertEqual(list(matcher.scan_files(include_imports=False)), [dict(full, imports=[])])
        with TemporaryDirectory() as directory:
            path = Path(directory) / "test_dag.py"
            path.write_text(source, encoding="utf-8")
            matcher = MatchTreeSitter(path=directory)
            full_directory = list(matcher.scan_directory())
            with patch.object(matcher, "_scan_imports", side_effect=AssertionError("import scanning")):
                for scan in (matcher.scan_directory, matcher.scan_files):
                    self.assertEqual(list(scan(include_imports=False)),
                                     [dict(record, imports=[]) for record in full_directory])

    def test_scan_files_reuses_parsers(self):
        parsers = {}

        def parser(language):
            parsers[language] = Mock(wraps=get_parser(language))
            return parsers[language]

        matcher = MatchTreeSitter(contents=iter([
            ("src/first.py", "import os\n"),
            (Path("src/second.py"), "import sys\n"),
            ("src/example.js", b"import foo from 'bar';"),
        ]))
        with patch("COMMON.tools_match.get_parser", side_effect=parser) as parser_mock:
            records = list(matcher.scan_files())

        self.assertEqual([record["path"] for record in records], [
            "src/first.py", "src/second.py", "src/example.js",
        ])
        self.assertTrue(all(isinstance(record, dict) for record in records))
        self.assertEqual(parser_mock.call_count, 2)
        self.assertEqual(parsers["python"].parse.call_count, 2)
        self.assertEqual(parsers["javascript"].parse.call_count, 1)

    def test_scan_directory_recurses_over_supported_files(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "tests" / "nested").mkdir(parents=True)
            (root / "src").mkdir()
            (root / "tests" / "nested" / "test_workflow.py").write_text(
                "def test_workflow():\n    assert True\n", encoding="utf-8"
            )
            (root / "src" / "module.js").write_text("import helpers from './helpers';", encoding="utf-8")
            (root / "README.md").write_text("not source code", encoding="utf-8")

            matcher = MatchTreeSitter(path=root)
            records = {record["path"]: record for record in matcher.scan_directory()}
            self.assertEqual({record["path"]: record for record in matcher.scan_files()}, records)

        self.assertEqual(set(records), {"tests/nested/test_workflow.py", "src/module.js"})
        self.assertEqual(records["tests/nested/test_workflow.py"]["test_functions"], ["test_workflow"])
        self.assertEqual(records["src/module.js"]["test_functions"], [])
        self.assertEqual(records["src/module.js"]["imports"][0]["module"], "./helpers")

    def test_scan_file_reports_invalid_utf8(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "test_bad.py"
            path.write_bytes(b"# invalid UTF-8: \xff")
            record = MatchTreeSitter(path=path).scan_file()

        self.assertEqual(record["language"], "python")
        self.assertEqual(record["imports"], [])
        self.assertEqual(record["test_functions"], [])
        self.assertEqual(record["parse_error"], "Source file is not valid UTF-8.")
        self.assertEqual(
            MatchTreeSitter(path="test_bad.py", content="# invalid UTF-8: \udcff").scan_file()["parse_error"],
            "Source file is not valid UTF-8.",
        )

    def test_scan_file_rejects_unsupported_extension(self):
        with self.assertRaises(ValueError):
            MatchTreeSitter(path="README.md", content="not source code").scan_file()

    def test_scan_files_accepts_repeatable_content_factory(self):
        contents = Mock(side_effect=lambda: iter([
            ("src/module.py", "import app\n"),
            ("README.md", "not source code"),
        ]))
        matcher = MatchTreeSitter(contents=contents)
        contents.assert_not_called()

        with patch("COMMON.tools_match.get_parser", wraps=get_parser) as parser_mock:
            first_scan = list(matcher.scan_files())
            second_scan = list(matcher.scan_files())

        self.assertEqual(first_scan, second_scan)
        self.assertEqual([record["path"] for record in first_scan], ["src/module.py"])
        self.assertEqual(contents.call_count, 2)
        parser_mock.assert_called_once_with("python")

    def test_constructor_requires_one_source(self):
        invalid = [
            {},
            {"path": "a.py", "contents": [("b.py", "pass\n")]},
            {"content": "pass\n"},
            {"contents": [], "content": "pass\n"},
        ]
        for kwargs in invalid:
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                MatchTreeSitter(**kwargs)

    def test_empty_sources_are_valid(self):
        self.assertEqual(list(MatchTreeSitter(contents=[]).scan_files()), [])
        record = MatchTreeSitter(path="src/empty.py", content="").scan_file()
        self.assertIsNone(record["parse_error"])
        self.assertEqual(record["imports"], [])

    def test_new_grammar_fallback_recovers_scala_and_kotlin(self):
        """Regress syntax constructs observed in Airflow at the analyzed revision."""
        sources = {
            "src/ScalaSparkExample.scala": (
                'import org.apache.spark.sql.functions._\n'
                'object Example { def sumRevenue = sum($"amount") }\n'
            ),
            "src/AirflowProcessor.kt": (
                'import org.junit.Test\n'
                'fun message(): String {\n'
                '  return $$"bundle.register($S, $S, $L.class)"\n'
                '}\n'
            ),
            "tests/ContextTest.kt": (
                'import org.junit.Test\n'
                'private class CreatorConf\n'
                '  @JsonCreator\n'
                '  constructor(\n'
                '    @JsonProperty("targetTable") targetTable: String?,\n'
                '    @JsonProperty("rowLimit") rowLimit: Int,\n'
                '  ) {\n'
                '    val stored = targetTable\n'
                '    val storedLimit = rowLimit\n'
                '  }\n'
                'class ContextTest {\n'
                '  @Test fun create() { assertEquals(1, 1) }\n'
                '}\n'
            ),
        }
        records = {row["path"]: row for row in MatchTreeSitter(contents=sources.items()).scan_files()}

        for path in sources:
            with self.subTest(path=path):
                record = records[path]
                self.assertIsNone(record["parse_error"])
                self.assertTrue(record["imports"])
                self.assertIsInstance(record["recovered_with"], str)
                self.assertTrue(record["recovered_with"])
        self.assertEqual(records["tests/ContextTest.kt"]["test_functions"], ["create"])

    def test_new_grammar_fallback_recovers_typescript_and_tsx(self):
        sources = {
            "src/index.ts": 'export type * from "./types";\n',
            "src/DagStatusChip.test.tsx": (
                'import { expect, test } from "vitest";\n'
                'const actual = await importOriginal<typeof import("openapi/queries")>();\n'
                'test("works", () => { expect(actual).toBeDefined(); });\n'
            ),
        }
        records = {row["path"]: row for row in MatchTreeSitter(contents=sources.items()).scan_files()}

        for path in sources:
            with self.subTest(path=path):
                self.assertIsNone(records[path]["parse_error"])
                self.assertIsInstance(records[path]["recovered_with"], str)
                self.assertTrue(records[path]["recovered_with"])
        tsx = records["src/DagStatusChip.test.tsx"]
        self.assertTrue(any(item["module"] == "vitest" for item in tsx["imports"]))
        self.assertEqual(tsx["test_functions"], ["works"])

    def test_dockerfile_java_is_not_java_source(self):
        dockerfile = "FROM eclipse-temurin:17\nRUN echo hello\n"
        source = "import java.util.List; class Example {}"
        with self.assertRaises(ValueError):
            MatchTreeSitter(path="Dockerfile.java", content=dockerfile).scan_file()

        records = list(MatchTreeSitter(contents=[
            ("docker/Dockerfile.java", dockerfile),
            ("src/Example.java", source),
        ]).scan_files())
        self.assertEqual([row["path"] for row in records], ["src/Example.java"])
        self.assertIsNone(records[0]["parse_error"])

        with TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "Dockerfile.java").write_text(dockerfile, encoding="utf-8")
            (root / "Example.java").write_text(source, encoding="utf-8")
            records = list(MatchTreeSitter(path=root).scan_directory())
        self.assertEqual([row["path"] for row in records], ["Example.java"])

    def test_recover_go_grouped_var_before_closing_parenthesis(self):
        record = MatchTreeSitter(
            path="src/main.go", content='package p\nvar(a = "x")\n',
        ).scan_file()

        self.assertIsNone(record["parse_error"])
        self.assertEqual(record["recovered_with"], "tree-sitter-golang")

    def test_recover_raw_nul_only_in_quoted_string(self):
        source = b"const sep='\x00';\n"
        record = MatchTreeSitter(path="src/module.ts", content=source).scan_file()

        self.assertIsNone(record["parse_error"])
        self.assertEqual(record["recovered_with"], "escaped-nul-string")
        self.assertEqual(source, b"const sep='\x00';\n")
        outside_literal = MatchTreeSitter(
            path="src/invalid.ts", content=b"const sep = \x00;\n",
        ).scan_file()
        self.assertIsNotNone(outside_literal["parse_error"])
        self.assertNotIn("recovered_with", outside_literal)

        # The extracted title is the original source text, not the escaped parser input.
        sources = [
            ("tests/Nul.test.ts", 'test("\x00", () => { expect(true).toBe(true); });'),
            ("tests/Normal.test.ts", 'test("normal", () => { expect(true).toBe(true); });'),
        ]
        first, second = MatchTreeSitter(contents=sources).scan_files()
        self.assertEqual(first["test_functions"], ["\x00"])
        self.assertEqual(first["recovered_with"], "escaped-nul-string")
        self.assertEqual(second["test_functions"], ["normal"])

    def test_recover_scala_typed_lambda_without_parentheses(self):
        record = MatchTreeSitter(
            path="src/TypedLambda.scala", content="val f = {\n v: Long => v\n}\n",
        ).scan_file()

        self.assertIsNone(record["parse_error"])
        self.assertEqual(record["recovered_with"], "tree-sitter-scala")

    def test_recover_scala_soft_keywords_without_renaming_identifiers(self):
        samples = {
            "src/Annotation.scala": '@JsonSerialize(using = classOf[Serializer])\nclass Foo\nimport pkg.Item\n',
            "tests/FooSuite.scala": (
                'import pkg.Item\nclass FooSuite {\n test("literal inline name") {\n'
                '  select(inline(array()))\n }\n}\n'
            ),
            "src/Extension.scala": (
                'object C {\n def f(x: Any): Any = x match {\n  case extension: String =>\n'
                '    extension.length\n    extension\n  case other => other\n }\n}\n'
            ),
        }
        records = {row["path"]: row for row in MatchTreeSitter(contents=samples.items()).scan_files()}
        for row in records.values():
            self.assertIsNone(row["parse_error"])
            self.assertEqual(row["recovered_with"], "tree-sitter-scala:escaped-identifiers")
        self.assertEqual(records["src/Annotation.scala"]["imports"][0]["line"], 3)
        self.assertEqual(records["src/Annotation.scala"]["imports"][0]["symbol"], "Item")
        self.assertEqual(records["tests/FooSuite.scala"]["test_functions"], ["literal inline name"])

        # A backquoted interpolator would not be legal Scala 2 syntax.
        interpolator = MatchTreeSitter(
            path="src/Interpolator.scala", content='object C { val x = inline"hello" }\n'
        ).scan_file()
        self.assertIsNotNone(interpolator["parse_error"])
        self.assertNotIn("recovered_with", interpolator)

    def test_incomplete_artifacts_require_positive_context_evidence(self):
        ide_fixture = "import java.util.List; class T { void run() { apply(Fi<caret>); } }"
        template = "package ${package}; import java.util.List; public class StarterPipeline {}"
        editor_fixture = (
            'package main;\nimport a;\nvoid Unfolded() {\n'
            '  System.out.println("editable")// [START unfold1]\n'
            '  System.out.println("readonly")// [START readonly1] [END unfold1] [END readonly1]\n'
            '}\n'
        )
        fixtures = {
            "plugins/completion/src/test/testData/TestCompletions.java": ide_fixture,
            "src/resources/archetype-resources/src/main/java/StarterPipeline.java": template,
            "playground/examples/java/content/example.java": editor_fixture,
        }
        controls = {
            # The same malformed syntax or directory name alone is not enough.
            "src/Unfinished.java": ide_fixture,
            "src/StarterPipeline.java": template,
            "src/examples/Unfolded.java": editor_fixture,
            "src/test/testData/Broken.java": "class Broken { void bad( }",
            "src/examples/java/content/Broken.java": "class Broken { void bad( }",
            # A valid source containing a fixture marker remains normal source.
            "src/test/testData/Valid.java": 'class Valid { String marker = "<caret>"; }',
            "src/test/testData/UnrelatedError.java": 'class Broken { String marker = "<caret>"; void bad( }',
            "src/resources/archetype-resources/Valid.java": "package sample; class Valid {}",
        }
        records = {
            row["path"]: row
            for row in MatchTreeSitter(contents=(fixtures | controls).items()).scan_files()
        }

        for path in fixtures:
            with self.subTest(path=path):
                record = records[path]
                self.assertIsNotNone(record["parse_error"])
                self.assertIsInstance(record["non_runnable_reason"], str)
                self.assertTrue(record["non_runnable_reason"])
                self.assertEqual(record["imports"], [])
                self.assertEqual(record["test_functions"], [])

        for path in controls:
            with self.subTest(path=path):
                self.assertNotIn("non_runnable_reason", records[path])
        self.assertIsNone(records["src/test/testData/Valid.java"]["parse_error"])
        self.assertIsNotNone(records["src/test/testData/Broken.java"]["parse_error"])

    def test_unresolved_parse_error_keeps_intact_import_evidence(self):
        record = MatchTreeSitter(
            path="tests/test_broken.py",
            content="import os\nfrom app import DAG\n\ndef broken(\n",
        ).scan_file()

        self.assertIsNotNone(record["parse_error"])
        self.assertRegex(record["parse_error"], r"(?i)(line\s+4\b|4:\d+)")
        self.assertEqual([item["module"] for item in record["imports"]], ["os", "app"])
        self.assertEqual(record["test_functions"], [])
        self.assertNotIn("recovered_with", record)

    def test_shared_summary_separates_files_from_functions(self):
        # One test file may contain multiple candidate test functions; partial
        # parse evidence and incomplete fixtures must not inflate either count.
        records = [
            {"path": "tests/test_ok.py", "language": "python", "imports": [],
             "test_functions": ["test_first", "test_second"], "parse_error": None},
            {"path": "src/module.py", "language": "python", "imports": [],
             "test_functions": [], "parse_error": None},
            {"path": "tests/test_broken.py", "language": "python", "imports": [],
             "test_functions": ["test_partial"], "parse_error": "syntax error"},
            {"path": "testData/IDECompletion.java", "language": "java", "imports": [],
             "test_functions": ["test_fixture"], "parse_error": "syntax error",
             "non_runnable_reason": "incomplete fixture"},
        ]
        self.assertEqual(MatchTreeSitter.summarize_records(iter(records)), {
            "files": {"test_candidates": 1, "other_parsed": 1, "parse_errors": 1,
                      "incomplete_artifacts": 1},
            "test_functions": 2,
        })

    def test_csv_serializes_file_evidence_without_losing_unicode_or_quotes(self):
        import_info = {
            "module": "app.資料", "symbol": 'Label,"quoted"', "alias": None,
            "local_name": "Label", "level": 1, "line": 7,
        }
        records = [
            {"path": 'tests/測試,"sample".py', "language": "python", "imports": [import_info],
             "test_functions": ['保留,"引號"', "line\nbreak"], "parse_error": None,
             "recovered_with": "fallback-grammar"},
            {"path": "src/main.py", "language": "python", "imports": [],
             "test_functions": [], "parse_error": None},
            {"path": "tests/test_partial.py", "language": "python", "imports": [import_info],
             "test_functions": ["test_partial"], "parse_error": 'syntax, "unexpected"'},
            {"path": "src/test/testData/Incomplete.java", "language": "java", "imports": [],
             "test_functions": [], "parse_error": "syntax error", "non_runnable_reason": "incomplete fixture"},
        ]
        matcher = MatchTreeSitter(contents=[])
        with TemporaryDirectory() as temp:
            output = Path(temp) / "subfolder" / "evidence.csv"
            exported = matcher.export_csv(iter(records), repo="example", revision="pinned-commit", output_path=output)
            self.assertEqual(exported, output.resolve())
            with output.open(encoding="utf-8-sig", newline="") as stream:
                reader = csv.DictReader(stream)
                self.assertEqual(reader.fieldnames, [
                    "repo", "revision", "file_path", "test_path", "language", "file_status", "test_function_count",
                    "import_count", "recovered_with", "parse_error", "non_runnable_reason",
                    "test_sha", "test_author_date", "test_commit_files", "test_history_note", "test_functions", "imports",
                ])
                rows = list(reader)
        self.assertEqual(len(rows), len(records))
        self.assertEqual([row["file_status"] for row in rows], [
            "test_candidates", "other_parsed", "parse_errors", "incomplete_artifacts",
        ])
        for row, record in zip(rows, records):
            self.assertEqual(row["repo"], "example")
            self.assertEqual(row["revision"], "pinned-commit")
            self.assertEqual(row["file_path"], record["path"])
            self.assertEqual(row["test_path"], record["path"] if row["file_status"] == "test_candidates" else "")
            self.assertEqual(row["language"], record["language"])
            self.assertEqual(int(row["test_function_count"]), len(record["test_functions"]))
            self.assertEqual(json.loads(row["test_functions"]), record["test_functions"])
            self.assertEqual(int(row["import_count"]), len(record["imports"]))
            self.assertEqual(json.loads(row["imports"]), record["imports"])
            for field in ("recovered_with", "parse_error", "non_runnable_reason"):
                self.assertEqual(row[field], record.get(field) or "")
            for field in ("test_sha", "test_author_date", "test_commit_files", "test_history_note"):
                self.assertEqual(row[field], "")

    def test_csv_supplied_test_history_only_populates_candidate_rows(self):
        records = [
            {"path": "tests/test_ok.py", "language": "python", "imports": [],
             "test_functions": ["test_ok"], "parse_error": None},
            {"path": "tests/test_unknown.py", "language": "python", "imports": [],
             "test_functions": ["test_unknown"], "parse_error": None},
            {"path": "src/main.py", "language": "python", "imports": [],
             "test_functions": [], "parse_error": None},
            {"path": "tests/test_bad.py", "language": "python", "imports": [],
             "test_functions": ["test_bad"], "parse_error": "syntax error"},
            {"path": "tests/test_frag.py", "language": "python", "imports": [],
             "test_functions": ["test_frag"], "parse_error": "syntax error",
             "non_runnable_reason": "incomplete fixture"},
        ]
        history = {
            path: {"sha": "a" * 40, "author_date": "2026-01-01", "commit_files": 2, "note": "exact"}
            for path in (record["path"] for record in records if record["path"] != "tests/test_unknown.py")
        }
        history["tests/test_unknown.py"] = {"sha": None, "author_date": None, "commit_files": None,
                                            "note": "not_found"}
        matcher = MatchTreeSitter(contents=[])
        with TemporaryDirectory() as temp, patch.object(matcher, "scan_files") as scan:
            output = matcher.export_csv(records, output_path=Path(temp) / "history.csv", test_history=history)
            with output.open(encoding="utf-8-sig", newline="") as stream:
                rows = {row["file_path"]: row for row in csv.DictReader(stream)}
            scan.assert_not_called()
        row = rows["tests/test_ok.py"]
        self.assertEqual((row["test_path"], row["test_sha"], row["test_author_date"], row["test_commit_files"],
                          row["test_history_note"]), ("tests/test_ok.py", "a" * 40, "2026-01-01", "2", "exact"))
        row = rows["tests/test_unknown.py"]
        self.assertEqual(row["test_path"], "tests/test_unknown.py")
        self.assertEqual(row["test_history_note"], "not_found")
        for field in ("test_sha", "test_author_date", "test_commit_files"):
            self.assertEqual(row[field], "")
        for path in ("src/main.py", "tests/test_bad.py", "tests/test_frag.py"):
            for field in ("test_path", "test_sha", "test_author_date", "test_commit_files", "test_history_note"):
                self.assertEqual(rows[path][field], "")

    def test_csv_omits_import_columns_without_changing_other_evidence(self):
        matcher = MatchTreeSitter(contents=[("tests/test_ok.py", "import app\ndef test_ok():\n    assert app\n")])
        records = list(matcher.scan_files())
        self.assertTrue(records[0]["imports"])
        history = {"tests/test_ok.py": {"sha": "a" * 40, "author_date": "2026-01-01",
                                       "commit_files": 2, "note": "exact"}}
        with TemporaryDirectory() as directory:
            def read(path):
                with path.open(encoding="utf-8-sig", newline="") as stream:
                    reader = csv.DictReader(stream)
                    return reader.fieldnames, list(reader)

            full = matcher.export_csv(records, output_path=Path(directory) / "full.csv", test_history=history)
            fields, rows = read(full)
            expected_fields = [field for field in fields if field not in {"imports", "import_count"}]
            expected_rows = [{key: value for key, value in row.items() if key in expected_fields} for row in rows]
            with patch.object(matcher, "scan_files", side_effect=AssertionError("rescan")):
                cached = matcher.export_csv(records, output_path=Path(directory) / "cached.csv",
                                            test_history=history, include_imports=False)
            self.assertEqual(read(cached), (expected_fields, expected_rows))

            with patch.object(matcher, "_scan_imports", side_effect=AssertionError("import scanning")):
                fresh = matcher.export_csv(output_path=Path(directory) / "fresh.csv",
                                           test_history=history, include_imports=False)
            self.assertEqual(read(fresh), (expected_fields, expected_rows))
        # Opting out for CSV export must not mutate the cached evidence.
        self.assertTrue(records[0]["imports"])

    def test_csv_default_path_follows_shared_tool_caller(self):
        matcher = MatchTreeSitter(contents=[("src/main.py", "import os\n")])
        with TemporaryDirectory() as temp:
            caller = Path(temp) / "script directory" / "main.py"
            caller.parent.mkdir()
            namespace = {"__file__": str(caller), "matcher": matcher}
            exec(compile("exported = matcher.export_csv()", str(caller), "exec"), namespace)
            exported = namespace["exported"]
            self.assertEqual(exported, (caller.parent / "scan_results.csv").resolve())
            with exported.open(encoding="utf-8-sig", newline="") as stream:
                rows = list(csv.DictReader(stream))
            self.assertEqual([row["file_path"] for row in rows], ["src/main.py"])
            explicit_caller = Path(temp) / "other location" / "report.py"
            explicit_caller.parent.mkdir()
            explicit = matcher.export_csv(repo="another-repo", caller_file=explicit_caller)
            self.assertEqual(explicit, (explicit_caller.parent / "another-repo_scan.csv").resolve())
            self.assertTrue(explicit.is_file())

    def test_shared_file_graph_selects_indicators_and_vertical_ticks(self):
        statistics = {
            "first": {"test_candidates": 2, "other_parsed": 20, "parse_errors": 3,
                      "incomplete_artifacts": 40},
            "second": {"test_candidates": 5, "other_parsed": 50, "parse_errors": 7,
                       "incomplete_artifacts": 70},
        }
        figure = MatchTreeSitter.graph_test_files(
            statistics,
            draw_test_candidates=True, draw_other_parsed=False,
            draw_parse_errors=True, draw_incomplete_artifacts=False,
        )
        try:
            ax = figure.axes[0]
            self.assertEqual(sorted(b.get_height() for b in ax.patches), [2, 3, 5, 7])
            self.assertEqual([t.get_text() for t in ax.get_xticklabels()], ["first", "second"])
            self.assertEqual([t.get_rotation() for t in ax.get_xticklabels()], [90, 90])
            self.assertEqual(ax.get_title(), "Test files")
            self.assertEqual([text.get_text() for text in ax.get_legend().get_texts()], ["Test files", "Parse errors"])
        finally:
            plt.close(figure)

    def test_shared_file_graph_independent_boolean_switches(self):
        statistics = {
            "repo": {"test_candidates": 2, "other_parsed": 20, "parse_errors": 3,
                     "incomplete_artifacts": 40},
        }
        for candidates, other, errors, artifacts, expected in (
            (True, False, False, False, 2),
            (False, True, False, False, 20),
            (False, False, True, False, 3),
            (False, False, False, True, 40),
        ):
            with self.subTest(expected=expected):
                figure = MatchTreeSitter.graph_test_files(
                    statistics,
                    draw_test_candidates=candidates, draw_other_parsed=other,
                    draw_parse_errors=errors, draw_incomplete_artifacts=artifacts,
                )
                try:
                    ax = figure.axes[0]
                    self.assertEqual([bar.get_height() for bar in ax.patches], [expected])
                    self.assertEqual(len(ax.get_legend().get_texts()), 1)
                    if candidates or errors or artifacts:
                        label_color = "#2e7d32" if candidates else "#c62828"
                        for text in ax.texts:
                            if text.get_text():
                                self.assertEqual(to_hex(text.get_color()), label_color)
                                self.assertEqual(text.get_fontweight(), "bold")
                finally:
                    plt.close(figure)

        # Disabling all indicators means no figure and no file are created.
        with TemporaryDirectory() as output:
            file = Path(output) / "test_file_counts.png"
            existing_figures = set(plt.get_fignums())
            self.assertIsNone(MatchTreeSitter.graph_test_files(
                statistics, output_path=file,
                draw_test_candidates=False, draw_other_parsed=False,
                draw_parse_errors=False, draw_incomplete_artifacts=False,
            ))
            self.assertFalse(file.exists())
            self.assertEqual(set(plt.get_fignums()), existing_figures)

    def test_detector_breakdown_respects_graph_switches_and_validates_the_total(self):
        statistics = {
            "repo": {"test_candidates": 9, "other_parsed": 20, "parse_errors": 3,
                     "incomplete_artifacts": 1},
        }
        discovery_counts = {
            "repo": {"both_detectors": 6, "tree_sitter_only": 2, "pattern_only": 1},
        }
        for enabled, heights, legends in (
            (True, [6, 2, 1], ["Both detectors", "Tree-sitter only (TS)", "Path pattern only (PP)"]),
            (False, [20], ["Others"]),
        ):
            with self.subTest(draw_test_candidates=enabled):
                figure = MatchTreeSitter.graph_test_files(
                    statistics, discovery_counts=discovery_counts,
                    draw_test_candidates=enabled, draw_other_parsed=not enabled,
                    draw_parse_errors=False, draw_incomplete_artifacts=False,
                )
                try:
                    ax = figure.axes[0]
                    self.assertEqual([bar.get_height() for bar in ax.patches], heights)
                    self.assertEqual([item.get_text() for item in ax.get_legend().get_texts()], legends)
                finally:
                    plt.close(figure)

        discovery_counts["repo"]["pattern_only"] = 2
        with self.assertRaises(ValueError):
            MatchTreeSitter.graph_test_files(statistics, discovery_counts=discovery_counts)

    def test_shared_file_graph_highlights_warning_counts_and_short_details(self):
        statistics = {
            "first": {"other_parsed": 100, "test_candidates": 1, "parse_errors": 10,
                      "incomplete_artifacts": 2},
            "second": {"other_parsed": 3, "test_candidates": 101, "parse_errors": 1,
                       "incomplete_artifacts": 12},
        }
        figure = MatchTreeSitter.graph_test_files(statistics)
        try:
            texts = figure.axes[0].texts
            for value in ("10", "12", "1 parse errors", "2 incomplete files"):
                with self.subTest(warning=value):
                    matching = [text for text in texts if value in text.get_text().splitlines()]
                    self.assertTrue(matching)
                    for text in matching:
                        self.assertEqual(to_hex(text.get_color()), "#c62828")
                        self.assertEqual(text.get_fontweight(), "bold")
            for value in ("101", "1 test files"):
                with self.subTest(candidate=value):
                    matching = [text for text in texts if value in text.get_text().splitlines()]
                    self.assertTrue(matching)
                    for text in matching:
                        self.assertEqual(to_hex(text.get_color()), "#2e7d32")
                        self.assertEqual(text.get_fontweight(), "bold")
            for value in ("100", "3 others", "113", "117"):
                with self.subTest(normal=value):
                    matching = [text for text in texts if value in text.get_text().splitlines()]
                    self.assertTrue(matching)
                    for text in matching:
                        self.assertNotEqual(to_hex(text.get_color()), "#c62828")
                        self.assertNotEqual(to_hex(text.get_color()), "#2e7d32")
        finally:
            plt.close(figure)

    def test_graphs_use_seaborn_and_preserve_exact_stacked_counts(self):
        import seaborn as sns

        summary = {
            "z-repo": {"files": {"other_parsed": 20, "test_candidates": 2, "parse_errors": 0,
                                 "incomplete_artifacts": 1}, "test_functions": 6},
            "a-repo": {"files": {"other_parsed": 0, "test_candidates": 5, "parse_errors": 7,
                                 "incomplete_artifacts": 0}, "test_functions": 10},
        }
        with patch.object(sns, "histplot", wraps=sns.histplot) as histplot, \
                patch.object(sns, "barplot", wraps=sns.barplot) as barplot:
            figures = MatchTreeSitter.graph_results(summary, draw_files=True, draw_functions=True)
        try:
            histplot.assert_called_once()
            barplot.assert_called_once()
            files = figures["files"].axes[0]
            self.assertEqual([[bar.get_height() for bar in layer] for layer in files.containers],
                             [[20, 0], [2, 5], [0, 7], [1, 0]])
            self.assertEqual([[bar.get_y() for bar in layer] for layer in files.containers],
                             [[0, 0], [20, 0], [22, 5], [22, 12]])
            functions = figures["functions"].axes[0]
            self.assertEqual([bar.get_height() for bar in functions.patches], [6, 10])
            for ax in (files, functions):
                self.assertEqual([tick.get_text() for tick in ax.get_xticklabels()], ["z-repo", "a-repo"])
        finally:
            for figure in figures.values():
                plt.close(figure)

    def test_shared_graph_toggles_only_create_requested_outputs(self):
        summary = {
            "first": {"files": {"test_candidates": 2, "other_parsed": 10, "parse_errors": 0,
                                "incomplete_artifacts": 1}, "test_functions": 6},
            "second": {"files": {"test_candidates": 3, "other_parsed": 20, "parse_errors": 0,
                                 "incomplete_artifacts": 2}, "test_functions": 10},
        }
        with TemporaryDirectory() as output:
            self.assertEqual(MatchTreeSitter.graph_results(
                summary, draw_files=False, draw_functions=False, output_dir=output,
            ), {})
            self.assertEqual(list(Path(output).iterdir()), [])

            self.assertEqual(MatchTreeSitter.graph_results(
                summary, draw_files=True, draw_functions=False,
                draw_test_candidates=False, draw_other_parsed=False,
                draw_parse_errors=False, draw_incomplete_artifacts=False,
                output_dir=output,
            ), {})
            self.assertEqual(list(Path(output).iterdir()), [])

            figures = MatchTreeSitter.graph_results(
                summary, draw_files=False, draw_functions=True, output_dir=output,
            )
            try:
                self.assertEqual(set(figures), {"functions"})
                self.assertFalse((Path(output) / "test_file_counts.png").exists())
                self.assertTrue((Path(output) / "test_function_counts.png").is_file())
                ax = figures["functions"].axes[0]
                self.assertEqual([bar.get_height() for bar in ax.patches], [6, 10])
                self.assertEqual([t.get_rotation() for t in ax.get_xticklabels()], [90, 90])
            finally:
                for figure in figures.values():
                    plt.close(figure)

            figures = MatchTreeSitter.graph_results(
                summary, draw_files=True, draw_functions=True,
                draw_test_candidates=False, draw_other_parsed=False,
                draw_parse_errors=False, draw_incomplete_artifacts=False,
            )
            try:
                self.assertEqual(set(figures), {"functions"})
            finally:
                for figure in figures.values():
                    plt.close(figure)

            figures = MatchTreeSitter.graph_results(summary, draw_files=True, draw_functions=True)
            try:
                self.assertEqual(set(figures), {"files", "functions"})
            finally:
                for figure in figures.values():
                    plt.close(figure)


if __name__ == "__main__":
    unittest.main()
