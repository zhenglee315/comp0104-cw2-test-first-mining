"""Test Python import paths inferred from repository layout."""

import unittest

from COMMON.rq1_python import (add_setuptools_packages, index_python_modules, module_symbol_head,
                               setuptools_find_root, uses_configured_setuptools)


class PythonImportIndexTest(unittest.TestCase):
    def test_declared_find_root_inside_a_regular_package(self):
        # Historical Breeze had __init__.py in dev, breeze, *and* src.
        files = {"dev/__init__.py", "dev/breeze/__init__.py", "dev/breeze/src/__init__.py",
                 "dev/breeze/src/pkg/__init__.py", "dev/breeze/src/pkg/utils.py",
                 "dev/breeze/src/other/missing_init.py"}
        config = "[options]\npackage_dir=\n    =src\npackages=find:\n[options.packages.find]\nwhere=src"
        root = setuptools_find_root("dev/breeze/setup.cfg", config)
        modules = index_python_modules(files)
        self.assertNotIn("pkg.utils", modules)
        add_setuptools_packages(modules, files, [root])
        self.assertEqual(modules["pkg.utils"], ("dev/breeze/src/pkg/utils.py",))
        self.assertNotIn("other.missing_init", modules)
        self.assertIsNone(setuptools_find_root("dev/breeze/setup.cfg", config + "\nexclude=pkg"))
        self.assertFalse(uses_configured_setuptools("setup(package_dir={'': 'other'})", ""))
        self.assertFalse(uses_configured_setuptools("", '[build-system]\nbuild-backend="custom"'))

    def test_multiple_source_and_project_layouts(self):
        paths = [
            "airflow-core/src/airflow/models/dag.py",
            "providers/vendor/src/airflow/providers/vendor/ops.py",
            "sdks/python/apache_beam/transforms/core.py",
            "python/pyspark/sql/types.py",
            "pyiceberg/catalog/rest.py",
            "superset/commands/export.py",
            "extensions/plugin/pyproject.toml",
            "extensions/plugin/package/runner.py",
            "src/namespace/sub/mod.py",
            "top_level.py",
        ]
        modules = index_python_modules(iter(paths))
        expected = {
            "airflow.models.dag": paths[0],
            "airflow.providers.vendor.ops": paths[1],
            "apache_beam.transforms.core": paths[2],
            "pyspark.sql.types": paths[3],
            "pyiceberg.catalog.rest": paths[4],
            "superset.commands.export": paths[5],
            "package.runner": paths[7],
            "namespace.sub.mod": paths[8],
            "top_level": paths[9],
        }
        for name, path in expected.items():
            self.assertEqual(modules[name], (path,))
        self.assertNotIn("core", modules)
        self.assertNotIn("types", modules)
        self.assertNotIn("runner", modules)

    def test_import_collisions_remain_explicit_and_full_path_is_available(self):
        paths = ["project_a/src/pkg/math.py", "project_b/src/pkg/math.py",
                 "project_a/src/pkg/math.py"]
        modules = index_python_modules(paths)
        self.assertEqual(modules["pkg.math"], tuple(sorted(set(paths))))
        self.assertEqual(modules["project_a.src.pkg.math"], (paths[0],))
        self.assertEqual(modules["project_b.src.pkg.math"], (paths[1],))
        self.assertNotIn("math", modules)

    def test_package_initializer_and_subpackage_named_src(self):
        paths = ["pkg/__init__.py", "pkg/src/__init__.py", "pkg/src/mod.py",
                 "src/other_pkg/__init__.py", "src/other_pkg/util.py",
                 "src/other_pkg/setup.py", "src/other_pkg/conftest.py"]
        modules = index_python_modules(paths)
        self.assertEqual(modules["pkg"], (paths[0],))
        self.assertEqual(modules["pkg.src"], (paths[1],))
        self.assertEqual(modules["pkg.src.mod"], (paths[2],))
        self.assertEqual(modules["other_pkg"], (paths[3],))
        self.assertEqual(modules["other_pkg.util"], (paths[4],))
        self.assertNotIn("mod", modules)
        self.assertNotIn("other_pkg.setup", modules)
        self.assertNotIn("other_pkg.conftest", modules)

    def test_symbols_are_verified_against_the_chosen_alias_and_path(self):
        path = "components/source/src/pkg/mod.py"
        modules = index_python_modules([path, "src/alternate/mod.py"])
        self.assertEqual(module_symbol_head(path, "pkg.mod.Class.method", modules), "Class")
        self.assertEqual(module_symbol_head(path, "components.source.src.pkg.mod.run", modules), "run")
        self.assertEqual(module_symbol_head(path, "alternate.mod.run", modules), "")
        self.assertEqual(module_symbol_head(path, "pkg.mod", modules), "")

    def test_non_identifier_project_directory_can_contain_a_regular_package(self):
        paths = ["hyphenated-project/pkg/__init__.py", "hyphenated-project/pkg/mod.py"]
        modules = index_python_modules(paths)
        self.assertEqual(modules["pkg"], (paths[0],))
        self.assertEqual(modules["pkg.mod"], (paths[1],))


if __name__ == "__main__":
    unittest.main()
