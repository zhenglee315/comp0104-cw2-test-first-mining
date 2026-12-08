"""Unit tests for RepoScope and ASTLinker edge cases."""

from __future__ import annotations

import unittest

from COMMON.ast_linker import ASTLinker
from COMMON.repo_scope import RepoScope, get_repo_scope


class RepoScopeTests(unittest.TestCase):
    """Verify Superset and Spark scoping boundaries and test-stem stripping."""

    def test_superset_scope_excludes_migrations_and_prod_test_commands(self) -> None:
        scope = get_repo_scope("apache-superset")
        self.assertEqual(scope.test_stem("tests/unit_tests/dashboards/dao_tests.py"), "dao")
        self.assertEqual(scope.test_stem("tests/unit_tests/canvas/api_test.py"), "api")
        self.assertEqual(scope.test_stem("tests/unit_tests/models/test_core.py"), "core")
        self.assertIsNone(scope.test_stem("tests/unit_tests/conftest.py"))
        self.assertIsNone(scope.test_stem("tests/unit_tests/migrations/test_single_migration_head.py"))
        self.assertIsNone(scope.test_stem("tests/integration_tests/dashboard_tests.py"))
        self.assertIsNone(scope.test_stem("superset/cli/test_db.py"))
        self.assertTrue(scope.is_production_module("superset/cli/test_db.py"))
        self.assertFalse(scope.is_production_module("superset/migrations/versions/abc_init.py"))
        self.assertFalse(scope.is_production_module("superset-core/src/superset_core/models.py"))

    def test_spark_scope_excludes_testing_helpers_and_dev_tests(self) -> None:
        scope = get_repo_scope("apache-spark")
        self.assertEqual(scope.test_stem("python/pyspark/sql/tests/connect/test_connect_column.py"), "connect_column")
        self.assertIsNone(scope.test_stem("python/pyspark/testing/tests/test_fail.py"))
        self.assertIsNone(scope.test_stem("dev/prmerge/tests/test_main.py"))
        self.assertFalse(scope.is_production_module("python/pyspark/testing/sqlutils.py"))
        self.assertTrue(scope.is_production_module("python/pyspark/sql/column.py"))
        self.assertEqual(scope.dotted_module("python/pyspark/sql/column.py"), "pyspark.sql.column")


class ASTLinkerTests(unittest.TestCase):
    """Verify static AST import resolution, filtering, __init__ re-exports, and 1-to-many rules."""

    def _build_spark_linker(self, extra_sources: dict[str, str], prod_paths: list[str]) -> ASTLinker:
        scope = RepoScope(
            repo_name="synthetic-spark",
            test_roots=("python/pyspark/",),
            module_roots=("python/pyspark/",),
            package_roots=("python",),
            excluded_prefixes=("python/pyspark/testing/",),
            require_test_dir_marker=True,
            test_dir_markers=frozenset({"tests"}),
        )
        return ASTLinker(scope, extra_sources, prod_paths)

    def test_filters_stdlib_third_party_and_test_helpers(self) -> None:
        prod = ["python/pyspark/sql/column.py"]
        sources = {
            "python/pyspark/sql/column.py": "class Column:\n    pass\n",
            "python/pyspark/testing/sqlutils.py": "class ReusedSQLTestCase:\n    pass\n",
            "python/pyspark/sql/tests/classA_ceshi.py": (
                "import os\n"
                "import json\n"
                "import pytest\n"
                "from pyspark.testing.sqlutils import ReusedSQLTestCase\n"
                "from pyspark.sql.column import Column\n"
                "c = Column()\n"
            ),
            "python/pyspark/sql/tests/test_custom.py": (
                "import os\n"
                "import pytest\n"
                "from pyspark.testing.sqlutils import ReusedSQLTestCase\n"
                "from pyspark.sql.column import Column\n"
                "c = Column()\n"
            ),
        }
        linker = self._build_spark_linker(sources, prod)
        dec = linker.match_ast("python/pyspark/sql/tests/test_custom.py")
        self.assertEqual(dec.status, "Matched")
        self.assertEqual(dec.rule, "ast_unique")
        self.assertEqual(dec.module_path, "python/pyspark/sql/column.py")

    def test_resolves_init_reexports_and_star_exports(self) -> None:
        prod = [
            "python/pyspark/sql/dataframe.py",
            "python/pyspark/sql/types.py",
        ]
        sources = {
            "python/pyspark/sql/__init__.py": (
                "from pyspark.sql.dataframe import DataFrame\n"
                "from .types import *\n"
            ),
            "python/pyspark/sql/dataframe.py": "class DataFrame:\n    pass\n",
            "python/pyspark/sql/types.py": "class StructType:\n    pass\n",
            "python/pyspark/sql/tests/test_df_schema.py": (
                "from pyspark.sql import DataFrame, StructType\n"
                "df = DataFrame()\n"
                "st = StructType()\n"
            ),
        }
        linker = self._build_spark_linker(sources, prod)
        imports = linker.extract_imports("python/pyspark/sql/tests/test_df_schema.py")
        paths = {ev.module_path for ev in imports}
        self.assertEqual(
            paths,
            {"python/pyspark/sql/dataframe.py", "python/pyspark/sql/types.py"},
        )

    def test_resolves_package_alias_attribute_access(self) -> None:
        prod = ["python/pyspark/pandas/frame.py"]
        sources = {
            "python/pyspark/__init__.py": "",
            "python/pyspark/pandas/__init__.py": "from pyspark.pandas.frame import DataFrame\n",
            "python/pyspark/pandas/frame.py": "class DataFrame:\n    pass\n",
            "python/pyspark/pandas/tests/computation/test_any_all.py": (
                "from pyspark import pandas as ps\n"
                "df = ps.DataFrame()\n"
                "df2 = ps.DataFrame()\n"
            ),
        }
        linker = self._build_spark_linker(sources, prod)
        dec = linker.match_ast("python/pyspark/pandas/tests/computation/test_any_all.py")
        self.assertEqual((dec.status, dec.rule, dec.module_path), ("Matched", "ast_unique", "python/pyspark/pandas/frame.py"))

    def test_relative_import_and_1_to_many_disambiguation_and_ambiguity(self) -> None:
        prod = [
            "python/pyspark/sql/column.py",
            "python/pyspark/sql/functions.py",
            "python/pyspark/sql/session.py",
        ]
        sources = {
            "python/pyspark/sql/__init__.py": "",
            "python/pyspark/sql/column.py": "class Column:\n    pass\n",
            "python/pyspark/sql/functions.py": "def col(x):\n    return x\n",
            "python/pyspark/sql/session.py": "class SparkSession:\n    pass\n",
            # Name-aligned within 1-to-many AST imports -> ast_name_aligned
            "python/pyspark/sql/tests/test_column.py": (
                "from pyspark.sql.column import Column\n"
                "from pyspark.sql.session import SparkSession\n"
                "x = Column(); s = SparkSession()\n"
            ),
            # Dominant usage (>=2x and >=2 usages) -> ast_dominant
            "python/pyspark/sql/tests/test_dsl_ops.py": (
                "from pyspark.sql.functions import col\n"
                "from pyspark.sql.session import SparkSession\n"
                "a = col(1); b = col(2); c = col(3); d = col(4); s = SparkSession()\n"
            ),
            # Balanced 1-to-many -> Ambiguous (ast_multi)
            "python/pyspark/sql/tests/test_integration_flow.py": (
                "from pyspark.sql.column import Column\n"
                "from pyspark.sql.session import SparkSession\n"
                "c = Column(); s = SparkSession()\n"
            ),
        }
        linker = self._build_spark_linker(sources, prod)
        d1 = linker.match_ast("python/pyspark/sql/tests/test_column.py")
        self.assertEqual((d1.status, d1.rule, d1.module_path), ("Matched", "ast_name_aligned", "python/pyspark/sql/column.py"))

        d2 = linker.match_ast("python/pyspark/sql/tests/test_dsl_ops.py")
        self.assertEqual((d2.status, d2.rule, d2.module_path), ("Matched", "ast_dominant", "python/pyspark/sql/functions.py"))

        d3 = linker.match_ast("python/pyspark/sql/tests/test_integration_flow.py")
        self.assertEqual((d3.status, d3.rule, d3.module_path), ("Ambiguous", "ast_multi", None))
        self.assertEqual(set(d3.candidates), {"python/pyspark/sql/column.py", "python/pyspark/sql/session.py"})

    def test_drop_last_word_in_ast_requires_mirrored_directory(self) -> None:
        prod = [
            "python/pyspark/errors/exceptions/connect.py",
            "python/pyspark/sql/connect/column.py",
            "python/pyspark/sql/connect/dataframe.py",
        ]
        sources = {
            "python/pyspark/errors/exceptions/connect.py": "class ConnectException(Exception): pass\n",
            "python/pyspark/sql/connect/column.py": "class Column: pass\n",
            "python/pyspark/sql/connect/dataframe.py": "class DataFrame: pass\n",
            "python/pyspark/sql/tests/connect/test_connect_basic.py": (
                "from pyspark.errors.exceptions.connect import ConnectException\n"
                "from pyspark.sql.connect.column import Column\n"
                "from pyspark.sql.connect.dataframe import DataFrame\n"
                "c = Column(); d = DataFrame(); e = ConnectException()\n"
            ),
        }
        linker = self._build_spark_linker(sources, prod)
        dec = linker.match_ast("python/pyspark/sql/tests/connect/test_connect_basic.py")
        self.assertNotEqual(dec.module_path, "python/pyspark/errors/exceptions/connect.py")
        self.assertEqual(dec.status, "Ambiguous")

    def test_cross_validation_detects_conflict_and_rescue(self) -> None:
        scope = RepoScope(
            repo_name="synthetic-superset",
            test_roots=("tests/unit_tests/",),
            module_roots=("superset/",),
            package_roots=("",),
            test_prefixes=("test_",),
            test_suffixes=("_test", "_tests"),
            mirror_pairs=(("tests/unit_tests/", "superset/"),),
        )
        prod = [
            "superset/annotation_layers/schemas.py",
            "superset/jobs/scheduler.py",
            "superset/jobs/scheduler_runner.py",
        ]
        sources = {
            "superset/__init__.py": "",
            "superset/annotation_layers/__init__.py": "",
            "superset/annotation_layers/schemas.py": "class Schema:\n    pass\n",
            "superset/jobs/scheduler.py": "def legacy(): pass\n",
            "superset/jobs/scheduler_runner.py": "def run(): pass\n",
            # Filename fails (schema vs schemas), AST rescues
            "tests/unit_tests/annotation_layers/schema_tests.py": (
                "from superset.annotation_layers.schemas import Schema\n"
                "s = Schema()\n"
            ),
            # Filename matches scheduler.py, AST uniquely imports scheduler_runner.py -> Conflict
            "tests/unit_tests/jobs/test_scheduler.py": (
                "from superset.jobs.scheduler_runner import run\n"
                "run()\n"
            ),
        }
        linker = ASTLinker(scope, sources, prod)
        dec1, xv1 = linker.match_hybrid("tests/unit_tests/annotation_layers/schema_tests.py")
        self.assertEqual((dec1.status, dec1.rule, dec1.module_path), ("Matched", "ast_unique", "superset/annotation_layers/schemas.py"))
        self.assertEqual(xv1.agreement, "AST_rescues_filename")

        dec2, xv2 = linker.match_hybrid("tests/unit_tests/jobs/test_scheduler.py")
        self.assertEqual((dec2.status, dec2.rule, dec2.module_path), ("Matched", "same_name", "superset/jobs/scheduler.py"))
        self.assertEqual(xv2.agreement, "Conflict")
        self.assertEqual(xv2.ast_module_path, "superset/jobs/scheduler_runner.py")


if __name__ == "__main__":
    unittest.main()
