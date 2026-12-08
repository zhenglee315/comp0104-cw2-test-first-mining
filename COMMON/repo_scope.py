"""Declarative repository scoping and Python path classification for RQ1 mining."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import PurePosixPath


DEFAULT_EXCLUDED_DIRS: frozenset[str] = frozenset(
    {
        "docs",
        "example",
        "example_dags",
        "examples",
        "fixture",
        "fixtures",
        "integration",
        "integration_tests",
        "mypy_fixtures",
        "test_data",
        "testdata",
        "testcontainers",
        "example_data",
        "e2e_extensions",
    }
)


@dataclass(frozen=True)
class RepoScope:
    """Scoping rules for discovering unit tests, production modules, and import roots."""

    repo_name: str
    pinned_revision: str | None = None
    test_roots: tuple[str, ...] = ()
    module_roots: tuple[str, ...] = ()
    package_roots: tuple[str, ...] = ("",)
    excluded_dirs: frozenset[str] = DEFAULT_EXCLUDED_DIRS
    excluded_prefixes: tuple[str, ...] = ()
    test_prefixes: tuple[str, ...] = ("test_",)
    test_suffixes: tuple[str, ...] = ("_test",)
    suffix_first: bool = False
    require_test_dir_marker: bool = False
    test_dir_markers: frozenset[str] = frozenset({"test", "tests", "unit_tests"})
    mirror_pairs: tuple[tuple[str, str], ...] = ()
    archive_roots: tuple[str, ...] = ()

    @staticmethod
    def _matches_any_prefix(path: str, prefixes: tuple[str, ...]) -> bool:
        return any(path == prefix.rstrip("/") or path.startswith(prefix) for prefix in prefixes)

    def is_excluded(self, path: str) -> bool:
        """Return True if a path hits an excluded directory segment or prefix."""
        if self._matches_any_prefix(path, self.excluded_prefixes):
            return True
        parts = PurePosixPath(path).parts[:-1]
        return bool(self.excluded_dirs.intersection(parts))

    def strip_test_marker(self, stem: str) -> str | None:
        """Strip one test naming prefix/suffix to recover the normalized name_key."""
        prefix_key = None
        for prefix in self.test_prefixes:
            if stem.startswith(prefix):
                candidate = stem.removeprefix(prefix)
                if candidate:
                    prefix_key = candidate
                    break

        suffix_key = None
        for suffix in self.test_suffixes:
            if stem.endswith(suffix):
                candidate = stem.removesuffix(suffix)
                if candidate:
                    suffix_key = candidate
                    break

        return (suffix_key or prefix_key) if self.suffix_first else (prefix_key or suffix_key)

    def test_stem(self, path: str) -> str | None:
        """Return normalized name_key if path is an eligible unit test, else None."""
        pp = PurePosixPath(path)
        if pp.suffix != ".py" or self.is_excluded(path):
            return None
        if pp.stem in {"__init__", "conftest"}:
            return None
        if self.test_roots and not self._matches_any_prefix(path, self.test_roots):
            return None
        if self.require_test_dir_marker and not self.test_dir_markers.intersection(pp.parts[:-1]):
            return None
        return self.strip_test_marker(pp.stem)

    def is_production_module(self, path: str, *, include_init: bool = False) -> bool:
        """Return True if path is an eligible production module (not a test/helper)."""
        pp = PurePosixPath(path)
        if pp.suffix != ".py" or self.is_excluded(path):
            return False
        if not include_init and pp.stem == "__init__":
            return False
        if self.test_dir_markers.intersection(pp.parts[:-1]):
            return False
        if self.module_roots and not self._matches_any_prefix(path, self.module_roots):
            return False
        if self.test_stem(path) is not None:
            return False
        return True

    def is_test_or_support(self, path: str) -> bool:
        """Return True if path belongs to test/fixture/support trees (for AST import filtering)."""
        if self.is_excluded(path):
            return True
        pp = PurePosixPath(path)
        if self.test_dir_markers.intersection(pp.parts[:-1]):
            return True
        if self.test_stem(path) is not None:
            return True
        if (
            self.test_roots
            and self._matches_any_prefix(path, self.test_roots)
            and not self._matches_any_prefix(path, self.module_roots)
        ):
            return True
        return False

    def dotted_module(self, path: str) -> str | None:
        """Convert a repo-relative .py path to its Python dotted import name via package_roots."""
        pp = PurePosixPath(path)
        if pp.suffix != ".py":
            return None
        for root in self.package_roots:
            root_clean = root.strip("/")
            if not root_clean:
                rel = pp
            else:
                root_path = PurePosixPath(root_clean)
                if not pp.is_relative_to(root_path):
                    continue
                rel = pp.relative_to(root_path)
            parts = list(rel.with_suffix("").parts)
            if parts and parts[-1] == "__init__":
                parts = parts[:-1]
            if parts:
                return ".".join(parts)
        return None

    def mirrored_paths(self, test_path: str, module_filename: str) -> set[str]:
        """Map a test file path to candidate mirrored production file paths."""
        test = PurePosixPath(test_path)
        candidates: set[str] = set()

        for test_prefix, mod_prefix in self.mirror_pairs:
            tp = PurePosixPath(test_prefix.rstrip("/"))
            mp = PurePosixPath(mod_prefix.rstrip("/"))
            if test.is_relative_to(tp):
                rel = test.relative_to(tp).with_name(module_filename)
                candidates.add(str(mp / rel))

        directories = test.parts[:-1]
        if self.test_dir_markers.intersection(directories):
            stripped = PurePosixPath(*(part for part in directories if part not in self.test_dir_markers))
            rel = stripped / module_filename
            candidates.add(str(rel))
            candidates.add(str(PurePosixPath("src") / rel))
            # Handle Spark-style <subpkg>/tests/connect/ -> <subpkg>/connect/ AND <subpkg>/
            if "connect" in stripped.parts:
                without_connect = PurePosixPath(*(part for part in stripped.parts if part != "connect"))
                candidates.add(str(without_connect / module_filename))
        return candidates

    def path_keys(self, module_path: str) -> list[str]:
        """Generate underscore-joined path aliases from a production module's relative components."""
        pp = PurePosixPath(module_path)
        rel = pp
        for root in (*self.module_roots, *self.package_roots):
            root_clean = root.strip("/")
            if root_clean:
                rp = PurePosixPath(root_clean)
                if pp.is_relative_to(rp):
                    rel = pp.relative_to(rp)
                    break
        parts = rel.with_suffix("").parts
        return ["_".join(parts[start:]) for start in range(len(parts) - 1)]


REPO_SCOPES: dict[str, RepoScope] = {
    "apache-superset": RepoScope(
        repo_name="apache-superset",
        pinned_revision="4669e2767ebc2674d7beefd4418c0979521f863a",
        test_roots=("tests/unit_tests/",),
        module_roots=("superset/",),
        package_roots=("",),
        excluded_prefixes=("superset/migrations/", "tests/unit_tests/migrations/"),
        test_prefixes=("test_",),
        test_suffixes=("_test", "_tests"),
        mirror_pairs=(("tests/unit_tests/", "superset/"),),
        archive_roots=("superset", "tests/unit_tests"),
    ),
    "apache-spark": RepoScope(
        repo_name="apache-spark",
        pinned_revision="4d0c91cb9a53b374432cba3889fda7978c703876",
        test_roots=("python/pyspark/",),
        module_roots=("python/pyspark/",),
        package_roots=("python",),
        excluded_prefixes=("python/pyspark/testing/",),
        test_prefixes=("test_",),
        test_suffixes=(),
        require_test_dir_marker=True,
        test_dir_markers=frozenset({"tests"}),
        archive_roots=("python/pyspark",),
    ),
    "apache-airflow": RepoScope(
        repo_name="apache-airflow",
        pinned_revision="3d1c11431dd33273b5971e257d51225fd2dbf4f2",
        test_roots=("airflow-core/tests/unit/",),
        module_roots=("airflow-core/src/airflow/",),
        package_roots=("airflow-core/src",),
        mirror_pairs=(("airflow-core/tests/unit/", "airflow-core/src/airflow/"),),
        archive_roots=("airflow-core/src/airflow", "airflow-core/tests/unit"),
    ),
    "apache-beam": RepoScope(
        repo_name="apache-beam",
        pinned_revision="dfa76d747fa258ed4b343b3630007be32cb768e0",
        test_roots=("sdks/python/apache_beam/",),
        module_roots=("sdks/python/apache_beam/",),
        package_roots=("sdks/python",),
        suffix_first=True,
        archive_roots=("sdks/python/apache_beam",),
    ),
}


def get_repo_scope(repo_name: str) -> RepoScope:
    """Return configured scope for a known repository or a sensible generic fallback."""
    if repo_name in REPO_SCOPES:
        return REPO_SCOPES[repo_name]
    return RepoScope(repo_name=repo_name)
