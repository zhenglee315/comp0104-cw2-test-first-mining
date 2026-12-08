"""Regression tests for Python assertion evidence in repository test-file matching."""

import unittest
from textwrap import dedent

from COMMON.tools_repo import RepoTestAnalysis


class RepoAssertionTest(unittest.TestCase):
    modules = {f"pkg.{name}": (f"src/pkg/{name}.py",) for name in ("reader", "writer", "logging")}

    def analyze(self, source, path="tests/test_unrelated_name.py"):
        return RepoTestAnalysis.assertion_targets(dedent(source).strip(), path, self.modules)

    def test_tracks_checked_value_past_unrelated_setup_and_logging(self):
        evidence = self.analyze("""
            from pkg.reader import read as load
            from pkg import logging
            from pkg.writer import write
            def test_indirect():
                write("fixture")
                answer = load("file")
                logging.info("finished")
                assert answer.value == 42
        """)
        self.assertEqual(evidence["test_indirect"], [{
            "module": "src/pkg/reader.py", "function": "test_indirect", "line": 8, "symbol": "pkg.reader.read",
        }])

    def test_two_test_methods_and_relative_import_with_expected_exception(self):
        evidence = self.analyze("""
            import pytest as pt
            from .reader import read
            from . import writer
            class TestAccess:
                def test_read(self):
                    assert read("ok")
                def test_write(self):
                    with pt.raises(ValueError):
                        writer.write(None)
        """, "src/pkg/access_test.py")
        self.assertEqual([r["module"] for r in evidence["TestAccess.test_read"]], ["src/pkg/reader.py"])
        self.assertEqual(evidence["TestAccess.test_write"][0]["symbol"], "pkg.writer.write")

    def test_fixture_patch_and_unrelated_imports_have_no_verified_subject(self):
        evidence = self.analyze("""
            import unittest.mock as mock
            from pkg.reader import read
            from pkg.writer import write
            def test_fixture(read):
                assert read()
            @mock.patch("pkg.reader.read")
            def test_mock(mock_read):
                assert read()
            def test_just_import():
                assert True
            def test_compare_oracle():
                assert read() == write()
            def test_rebind():
                read = lambda: True
                assert read()
        """)
        for method, items in evidence.items():
            with self.subTest(method=method):
                self.assertEqual([r["module"] for r in items], [""])

    def test_unittest_assertions_and_incomplete_control_flow(self):
        evidence = self.analyze("""
            from pkg.reader import read
            from unittest import TestCase
            class TestIO(TestCase):
                def test_values(self):
                    self.assertEqual(3, read("yes"))
                    with self.assertRaises(ValueError):
                        read("invalid")
                    if self.unknown:
                        chosen = read("maybe")
                    self.assertTrue(chosen)
        """)
        self.assertEqual([r["module"] for r in evidence["TestIO.test_values"]],
                         ["src/pkg/reader.py", "src/pkg/reader.py", ""])

    def test_competing_absolute_import_paths_retained_for_review(self):
        idx = {"pkg.reader": ("src/pkg/reader.py", "other/pkg/reader.py")}
        test = b"from pkg.reader import read\ndef test_read():\n assert read()"
        results = RepoTestAnalysis.assertion_targets(test, "tests/test_read.py", idx)
        self.assertEqual(results["test_read"][0]["module"], "")

    def test_unresolved_boolean_operand_preserved_alongside_supported_call(self):
        evidence = self.analyze("""
            from pkg.reader import read
            def test_condition(fixture):
                assert read() and fixture.other()
        """)["test_condition"]
        self.assertEqual({row["module"] for row in evidence}, {"", "src/pkg/reader.py"})
        self.assertIn("Unresolved assertion operand", [row.get("reason") for row in evidence])

    def test_pytest_functional_raises_and_expected_only_helper(self):
        evidence = self.analyze("""
            import pytest
            from pkg.reader import read
            @pytest.fixture
            def test_fixture():
                assert read("setup")
            class Example:
                def test_helper(self):
                    assert read("example")
            def test_invalid():
                pytest.raises(ValueError, read, None)
            def test_external(actual):
                assert actual == read("expected")
        """)
        self.assertEqual(set(evidence), {"test_invalid", "test_external"})
        self.assertEqual(evidence["test_invalid"][0]["module"], "src/pkg/reader.py")
        self.assertEqual(evidence["test_external"][0]["module"], "")
