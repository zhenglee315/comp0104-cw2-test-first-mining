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

    # Evidence-based unit-suite exclusions. Airflow, Iceberg Python and Superset
    # keep automatic mode active; Libcloud and Burr have no supported automatic
    # rules, so their reviewed manual lists also define the active scan.
    final_exclusions = {
        "apache-airflow": [
            "airflow-core/tests/system",
            "dev/breeze/tests/integration_tests",
            # Separate Breeze E2E and SDK integration runners in the CI workflows.
            "airflow-e2e-tests/tests",
            "task-sdk-integration-tests/tests",
        ],
        "apache-burr": [
            # Separate examples runner and non-Python UI/website trees.
            "examples",
            "website",
            "telemetry",
            # Dependencies and Bedrock cases run in dedicated CI jobs.
            "tests/integrations/persisters",
            "tests/integrations/test_bip0042_bedrock.py",
        ],
        "apache-iceberg-python": ["tests/integration", "tests/benchmark", "tests/notebooks"],
        "apache-libcloud": [
            # The tox unit target ignores benchmarks; integration and contributor
            # checks use separate runners rather than the unit-test suite.
            "libcloud/test/benchmarks",
            "integration",
            "contrib",
            "docs",
        ],
        "apache-superset": [
            "tests/integration_tests",
            "tests/testcontainers",
            "superset-frontend/playwright/tests",
        ],
    }

    analysis = RepositoryAnalysis(
        repo=[
            "apache-airflow", "apache-burr", "apache-iceberg-python",
            "apache-libcloud", "apache-superset",
        ],  # Final Python study cohort; exclude the separate Java Iceberg repository.
        # Frozen pins from Wilson/results/frozen/manifest.csv (2026-12-09T21:54:00Z).
        revision={
            "apache-airflow": "a81680fb209240cf1882f96a9e41042b79e4d506",
            "apache-burr": "d55f80c52ed98a176a2ff77f610198687e801e4f",
            "apache-iceberg-python": "b12638480d1c3b32f0c9366047e524e53c568ab2",
            "apache-libcloud": "7969fcb07ea2a0846157e55f6e5a68568de00fab",
            "apache-superset": "99ae807405d82c2e2d5719cd51b57129c8fec7b3",
        },
        languages=["python"],  # Research cohort. None, [] or blank entries select all languages.
        remote=None,  # Use each repository's Git configuration.
        allow_fetch=True,  # Analyze local Git objects; fetch missing blobs from partial clones when needed.
        batch=True,
        max_workers=None,
        include_imports=False,
        exclude_folders={
            repository: final_exclusions[repository]
            for repository in ("apache-burr", "apache-libcloud")
        },
        # Basename globs add candidates alongside the repository-wide Tree-sitter scan.
        patterns={
            # Airflow also collects example_*.py in some suites. Providers ship example DAGs
            # in their source trees, so use the test_*.py convention across these roots.
            "apache-airflow": ["test_*.py"],
            # Burr keeps its pytest suite under tests/.
            "apache-burr": ["test_*.py"],
            "apache-iceberg-python": ["test_*.py", "*_test.py"],  # Vic's PyIceberg rules.
            # Libcloud's pytest suite lives under libcloud/test/.
            "apache-libcloud": ["test_*.py"],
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
            "apache-burr": ["tests"],
            "apache-iceberg-python": ["tests"],
            "apache-libcloud": ["libcloud/test"],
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
            "apache-burr": ["burr"],
            "apache-iceberg-python": ["pyiceberg"],
            "apache-libcloud": ["libcloud"],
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
            "apache-burr": ["tests"],
            "apache-iceberg-python": ["tests"],
            "apache-libcloud": ["libcloud/test"],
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
        manual_exclude_folders=final_exclusions,
        output_dir=output_dir,
        json_output_dir=Path(__file__).resolve().parents[1] / "web" / "data",
    )
    refresh_report(preferred_output_dir=output_dir, languages=analysis.languages, target_basis=analysis.target_basis)
    refresh_flow_data(analysis=analysis)
    plt.show()
