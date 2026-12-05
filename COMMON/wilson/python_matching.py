"""Select Python tests and propose production-module matches from a Git tree."""

from collections import defaultdict
from dataclasses import dataclass
from pathlib import PurePosixPath


AIRFLOW_TEST_ROOT = PurePosixPath("airflow-core/tests/unit")
AIRFLOW_MODULE_ROOT = PurePosixPath("airflow-core/src/airflow")
BEAM_ROOT = PurePosixPath("sdks/python/apache_beam")

TEST_DIRECTORIES = {"test", "tests"}
EXCLUDED_DIRECTORIES = {
    "docs",
    "example",
    "example_dags",
    "examples",
    "fixture",
    "fixtures",
    "integration",
    "integration_tests",
    "test_data",
    "testdata",
}


@dataclass(frozen=True)
class Match:
    status: str
    rule: str
    module_path: str | None
    candidates: tuple[str, ...]


def test_module_stem(stem: str, *, suffix_first: bool = False) -> str | None:
    """Strip one test marker, retaining names such as Beam's test_pipeline."""
    prefix = stem.removeprefix("test_") if stem.startswith("test_") else None
    suffix = stem.removesuffix("_test") if stem.endswith("_test") else None
    return (suffix or prefix) if suffix_first else (prefix or suffix)


def is_beam_integration_test(stem: str) -> bool:
    return stem in {"it_test", "integration_test"} or stem.endswith(
        ("_it_test", "_integration_test")
    )


class PythonMatching:
    def __init__(self, repo_name: str, paths: list[str]):
        self.repo_name = repo_name
        self.tests: list[str] = []
        self._test_stems: dict[str, str] = {}
        self._modules: dict[str, list[str]] = defaultdict(list)

        for name in sorted(set(paths)):
            path = PurePosixPath(name)
            if path.suffix != ".py" or EXCLUDED_DIRECTORIES.intersection(path.parts[:-1]):
                continue
            stem = self._test_stem(path)
            if stem:
                self.tests.append(name)
                self._test_stems[name] = stem
            elif self._is_module(path):
                self._modules[path.stem].append(name)

    def _test_stem(self, path: PurePosixPath) -> str | None:
        if self.repo_name == "apache-airflow" and not path.is_relative_to(AIRFLOW_TEST_ROOT):
            return None
        if self.repo_name == "apache-beam":
            if not path.is_relative_to(BEAM_ROOT) or is_beam_integration_test(path.stem):
                return None
            # Beam's co-located unit tests use the suffix. Names such as
            # testing/test_pipeline.py belong to the SDK's testing utilities.
            if not path.stem.endswith("_test") and not TEST_DIRECTORIES.intersection(
                path.parts[:-1]
            ):
                return None
            return test_module_stem(path.stem, suffix_first=True)
        return test_module_stem(path.stem)

    def _is_module(self, path: PurePosixPath) -> bool:
        if TEST_DIRECTORIES.intersection(path.parts[:-1]):
            return False
        if self.repo_name == "apache-airflow":
            return path.is_relative_to(AIRFLOW_MODULE_ROOT)
        if self.repo_name == "apache-beam":
            return path.is_relative_to(BEAM_ROOT) and not path.stem.endswith("_test")
        return True

    def _mirrored_paths(self, test: PurePosixPath, module_name: str) -> set[str]:
        if self.repo_name == "apache-airflow":
            relative = test.relative_to(AIRFLOW_TEST_ROOT).with_name(module_name)
            return {str(AIRFLOW_MODULE_ROOT / relative)}
        directories = test.parts[:-1]
        if not TEST_DIRECTORIES.intersection(directories):
            return set()
        package = PurePosixPath(*(part for part in directories if part not in TEST_DIRECTORIES))
        relative = package / module_name
        return {str(relative), str(PurePosixPath("src") / relative)}

    def match(self, test_path: str) -> Match:
        stem = self._test_stems.get(test_path)
        if stem is None:
            raise ValueError(f"Path is outside the selected test scope: {test_path}")

        test = PurePosixPath(test_path)
        module_name = f"{stem}.py"
        candidates = tuple(self._modules.get(stem, ()))
        colocated = str(test.with_name(module_name))
        if colocated in candidates:
            return Match("Matched", "co-located module", colocated, candidates)

        mirrored_paths = self._mirrored_paths(test, module_name)
        mirrored = tuple(path for path in candidates if path in mirrored_paths)
        if len(mirrored) == 1:
            return Match("Matched", "mirrored package path", mirrored[0], candidates)
        if len(candidates) == 1:
            return Match("Matched", "unique module basename", candidates[0], candidates)
        if candidates:
            return Match("Ambiguous", "multiple module candidates", None, candidates)
        return Match("Unmatched", "no module candidate", None, candidates)
