"""Python syntax facts stay content/path exact and do not share mutable outputs."""
import ast
import unittest
from unittest.mock import patch

from COMMON import rq1_python as python
from COMMON.performance_metrics import record_metrics


class PythonFactsCacheTests(unittest.TestCase):
    def setUp(self):
        python.clear_python_facts_cache()
        self.addCleanup(python.clear_python_facts_cache)

    def test_exact_source_and_path_with_fresh_production_containers(self):
        source = "from .api import Helper\nclass Service:\n    def process(self): pass\n"
        with patch("COMMON.rq1_python.ast.parse", wraps=ast.parse) as parse, record_metrics() as metrics:
            first = python.production_bindings(source, "one/module.py")
            self.assertEqual(first, ({"Service"}, {"Service": {"process"}}, {"Helper": "@one/api:Helper"}))
            # Callers can freely modify result containers; cached facts remain immutable.
            first[0].clear()
            first[1]["Service"].clear()
            first[2]["Helper"] = "wrong"
            self.assertEqual(
                python.production_bindings(source, "one/module.py"),
                ({"Service"}, {"Service": {"process"}}, {"Helper": "@one/api:Helper"}),
            )
            self.assertEqual(
                python.production_bindings(source, "two/module.py")[2],
                {"Helper": "@two/api:Helper"},
            )
            self.assertEqual(
                python.production_bindings(source + "\ndef extra(): pass\n", "one/module.py")[0],
                {"Service", "extra"},
            )
            self.assertEqual(parse.call_count, 3)
        counters = metrics.snapshot()["counters"]
        self.assertEqual(counters["python_ast_fact_cache_hits"], 1)
        self.assertEqual(counters["python_ast_fact_cache_misses"], 3)

    def test_fixture_scope_reuse_does_not_move_path_or_line(self):
        source = "import pytest\nfrom .module import Source\n@pytest.fixture\ndef fixture():\n    return Source()\n"
        path = "alpha/conftest.py"
        with patch("COMMON.rq1_python.ast.parse", wraps=ast.parse) as parse:
            first = python.pinned_fixture_scopes({path: source})
            self.assertEqual(first[path]["fixture"], ("@alpha/module:Source", path, 4))
            first[path]["fixture"] = None
            first[path]["*"] = None
            second = python.pinned_fixture_scopes({path: source})
            self.assertEqual(second[path]["fixture"], ("@alpha/module:Source", path, 4))
            self.assertNotIn("*", second[path])
            different = python.pinned_fixture_scopes({"other/conftest.py": source})
            self.assertEqual(different["other/conftest.py"]["fixture"], ("@other/module:Source", "other/conftest.py", 4))
            self.assertEqual(parse.call_count, 2)

    def test_parse_errors_are_not_memoized(self):
        bad = "def broken(:"
        with patch("COMMON.rq1_python.ast.parse", wraps=ast.parse) as parse:
            for _ in range(2):
                self.assertEqual(python.production_bindings(bad, "module.py"), (set(), {}, {}))
                self.assertEqual(python.pinned_fixture_scopes({"conftest.py": bad}), {"conftest.py": {"*": None}})
                self.assertFalse(python.uses_configured_setuptools(bad, ""))
            self.assertEqual(parse.call_count, 6)
            self.assertEqual(len(python._FACT_CACHE), 0)

    def test_setup_metadata_bool_cache_is_exact(self):
        with patch("COMMON.rq1_python.ast.parse", wraps=ast.parse) as parse:
            source = "from setuptools import setup\nsetup()"
            self.assertTrue(python.uses_configured_setuptools(source, ""))
            self.assertTrue(python.uses_configured_setuptools(source, ""))
            self.assertEqual(parse.call_count, 1)
            self.assertFalse(python.uses_configured_setuptools(source, '[build-system]\nbuild-backend="different"'))
            self.assertFalse(python.uses_configured_setuptools(source.replace("setup()", 'setup(name="x")'), ""))
            self.assertEqual(parse.call_count, 2)

    def test_cache_entry_and_byte_bounds_and_large_inputs(self):
        with patch.object(python, "_FACT_CACHE_MAX_ENTRIES", 1), \
                patch("COMMON.rq1_python.ast.parse", wraps=ast.parse) as parse:
            python.production_bindings("def one(): pass", "one.py")
            python.production_bindings("def two(): pass", "two.py")
            self.assertEqual(len(python._FACT_CACHE), 1)
            python.production_bindings("def one(): pass", "one.py")
            self.assertEqual(parse.call_count, 3)
        python.clear_python_facts_cache()
        with patch.object(python, "_FACT_CACHE_MAX_BYTES", 10), \
                patch("COMMON.rq1_python.ast.parse", wraps=ast.parse) as parse:
            for _ in range(2):
                self.assertEqual(python.production_bindings("def one(): pass", "one.py")[0], {"one"})
            self.assertEqual(parse.call_count, 2)
            self.assertEqual(len(python._FACT_CACHE), 0)
        with patch.object(python, "_FACT_CACHE_MAX_SOURCE_BYTES", 30), \
                patch("COMMON.rq1_python.ast.parse", wraps=ast.parse) as parse:
            for _ in range(2):
                self.assertEqual(python.production_bindings("def one(): pass", "one.py")[0], {"one"})
            self.assertEqual(parse.call_count, 2)
            self.assertEqual(len(python._FACT_CACHE), 0)


if __name__ == "__main__":
    unittest.main()
