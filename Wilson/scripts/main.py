"""Run repository analysis with the selected charts and CSV reports."""
from pathlib import Path
import sys

# Support direct execution as well as python -m Wilson.scripts.main.
if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from Wilson.scripts.repository_analysis import RepositoryAnalysis
from Wilson.web.update_data import refresh_report
from Wilson.web.update_flow_data import refresh_flow_data


if __name__ == "__main__":
    from matplotlib import pyplot as plt

    analysis = RepositoryAnalysis(
        repo=[
            "apache-airflow", "apache-beam", "apache-iceberg-python",
            "apache-spark", "apache-superset",
        ],  # Explicit Python study cohort; exclude the separate Java Iceberg repository.
        revision="HEAD",
        languages=["python"],  # Research cohort. None, [] or blank entries select all languages.
        remote=None,  # Use each repository's Git configuration.
        allow_fetch=False,  # Analyze local Git objects. Set True to fetch missing objects as needed.
        batch=True,
        max_workers=None,
        include_imports=False,
        exclude_folders=None,
        # Basename globs add candidates alongside the repository-wide Tree-sitter scan.
        patterns={
            # Airflow also collects example_*.py in some suites. Providers ship example DAGs
            # in their source trees, so use the test_*.py convention across these roots.
            "apache-airflow": ["test_*.py"],
            # Beam's Python SDK declares its globs in sdks/python/pytest.ini.
            "apache-beam": ["test_*.py", "*_test.py", "*_test_py3*.py", "*_test_it.py", "*_test.go", "*Test.java"],
            "apache-iceberg-python": ["test_*.py", "*_test.py"],  # Vic's PyIceberg rules.
            # Maven Surefire's Java includes, ScalaTest suites, and PySpark tests.
            "apache-spark": ["Test*.java", "*Test.java", "*TestCase.java", "*Suite.java", "*Suite.scala", "test_*.py"],
            # Superset's pytest.ini basename rules and the frontend Jest naming convention.
            "apache-superset": [
                "test_*.py", "*_test.py", "*_tests.py",
                "*.test.[jt]s", "*.test.[jt]sx", "*_spec.[jt]s", "*_spec.[jt]sx",
            ],
        },
        # Paths are relative to each pinned repository. "." covers every module.
        test_folders={
            "apache-airflow": [
                "airflow-core/tests", "providers", "task-sdk/tests", "airflow-ctl/tests", "chart/tests",
                "dev/breeze/tests", "devel-common/tests", "shared", "scripts", "clients/python",
                # Registry CI runs pytest tests/; mypy pyproject.toml declares tests.
                "dev/registry/tests", "dev/mypy/tests",
            ],
            # Python and Go keep tests next to the implementation. Restrict Java globs
            # to test trees so production load-test programs don't become candidates.
            "apache-beam": ["sdks/python", "sdks/go", "sdks/java/core/src/test", "runners/core-java/src/test"],
            "apache-iceberg-python": ["tests"],
            "apache-spark": ["."],
            "apache-superset": [
                "tests", "superset-core/tests", "superset-extensions-cli/tests",
                "superset-frontend/src", "superset-frontend/spec", "superset-frontend/plugins",
                "superset-frontend/packages", "superset-frontend/tools", "superset-frontend/playwright",
                "superset-embedded-sdk/src", "superset-websocket/spec",
            ],
        },
        production_include_folders={},  # Optional per-repository exceptions for RQ1 module matching.
        auto_detect_production_modules=False,  # Check wheel membership and production callers for skipped Python files.
        target_basis="origin",  # Match the first committed test source and retain snapshot matches for comparison.
        name_baseline=True,  # Independent Vic-derived naming comparator; never changes assertion evidence.
        # Layout hints for resolving duplicate names and package initializers.
        # These do NOT restrict the shared eligible Python production population.
        name_baseline_source_folders={
            "apache-airflow": [
                "airflow-core/src/airflow", "task-sdk/src/airflow", "airflow-ctl/src/airflowctl",
                "providers", "shared", "dev/breeze/src/airflow_breeze", "devel-common/src", "clients/python",
                "dev/registry", "dev/registry/registry_tools", "dev/mypy/src/airflow_mypy",
            ],
            "apache-beam": ["sdks/python/apache_beam"],
            "apache-iceberg-python": ["pyiceberg"],
            "apache-spark": ["python/pyspark"],
            "apache-superset": [
                "superset", "superset-core/src/superset_core", "superset-extensions-cli/src/superset_extensions_cli",
            ],
        },
        name_baseline_test_folders={
            "apache-airflow": [
                "airflow-core/tests", "task-sdk/tests", "airflow-ctl/tests", "chart/tests",
                "providers", "shared", "dev/breeze/tests", "devel-common/tests", "scripts", "clients/python",
                "airflow-core/tests/unit", "dev/registry/tests", "dev/mypy/tests",
            ],
            "apache-beam": ["sdks/python/apache_beam", "sdks/python"],
            "apache-iceberg-python": ["tests"],
            "apache-spark": ["python/pyspark"],
            "apache-superset": [
                "tests", "tests/unit_tests", "tests/integration_tests", "superset-core/tests",
                "superset-extensions-cli/tests",
            ],
        },
    )
    output_dir = Path(__file__).resolve().parents[1] / "results" / analysis.target_basis
    if analysis.languages:
        # Keep language-specific results separate from the unrestricted baseline.
        output_dir /= "-".join(sorted(analysis.languages))
    analysis.run(
        csv_summary=True,
        csv_RQ1=True,
        csv_pairs=False,
        draw_languages=True,  # Figure 0: full pinned repository; hatch the selected languages.
        draw_files=True,
        draw_exclusions=True,
        draw_test_exclusions=True,
        draw_rq1_matching=True,
        draw_rq1_timing=True,
        manual_exclude_folders={
            "apache-airflow": [
                "airflow-core/tests/system",
                "dev/breeze/tests/integration_tests",
                # Separate Breeze E2E and SDK integration runners in the CI workflows.
                "airflow-e2e-tests/tests",
                "task-sdk-integration-tests/tests",
            ],
            "apache-beam": ["learning/tour-of-beam/backend/integration_tests"],
            "apache-iceberg-python": ["tests/integration", "tests/benchmark", "tests/notebooks"],
            "apache-spark": [
                "connector/credential-aws-integration-tests/src/test",
                "connector/docker-integration-tests/src/test",
                "resource-managers/kubernetes/integration-tests/src/test",
            ],
            "apache-superset": [
                "tests/integration_tests",
                "tests/testcontainers",
                "superset-frontend/playwright/tests",
            ],
        },
        output_dir=output_dir,
        json_output_dir=Path(__file__).resolve().parents[1] / "web" / "data",
    )
    refresh_report(preferred_output_dir=output_dir, languages=analysis.languages, target_basis=analysis.target_basis)
    refresh_flow_data(analysis=analysis)
    plt.show()
