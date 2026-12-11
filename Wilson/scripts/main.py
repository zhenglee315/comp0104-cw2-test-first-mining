"""Run repository analysis with the selected charts and CSV reports."""

from pathlib import Path
import sys

# Support direct execution as well as python -m Wilson.scripts.main.
if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from Wilson.scripts.repository_analysis import RepositoryAnalysis
from Wilson.scripts.git_pack_index import prepare_repositories
from Wilson.web.update_data import refresh_report
from Wilson.web.update_flow_data import refresh_flow_data

if __name__ == "__main__":
    from matplotlib import pyplot as plt
    from datetime import datetime
    s = datetime.now()
    prepare_git_indexes = True  # Local lookup metadata only; no fetch/gc/repack.
    show_figures = False  # PNGs and website are still generated; no blocking plot window by default.
    analysis = RepositoryAnalysis(
        repo=[
            "apache-airflow",
            "apache-libcloud",  # Replaces Beam in the Python study cohort.
            "apache-iceberg-python",
            "apache-burr",  # Replaces Spark in the Python study cohort.
            "apache-superset",
        ],  # Explicit Python study cohort; exclude the separate Java Iceberg repository.
        revision="HEAD",
        # Restrict discovery/matching to Python. Figure 0 still counts the full
        # pinned inventory; its hatched Python subtotal enters the research flow.
        languages=["python"],  # None, [] or blank entries select all supported languages.
        remote=None,  # Use each repository's Git configuration.
        allow_fetch=False,  # Keep normal pinned history/blob analysis local.
        pr_mode="fetch",  # Explicitly acquire only PR refs needed by Same pairs; both methods share evidence.
        rq1_cache=True,  # Reuse complete identical-input RQ1 computations when evidence permits.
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
            # Libcloud pyproject.toml declares testpaths=libcloud/test; default pytest names.
            "apache-libcloud": ["test_*.py", "*_test.py"],
            "apache-iceberg-python": ["test_*.py", "*_test.py"],  # Vic's PyIceberg rules.
            # Burr tests/pytest.ini sets asyncio_mode; ordinary pytest naming.
            # Its separate example CI explicitly runs validate_examples.py.
            "apache-burr": ["test_*.py", "*_test.py", "validate_examples.py"],
            # Maven Surefire's Java includes, ScalaTest suites, and PySpark tests.
            "apache-spark": ["Test*.java", "*Test.java", "*TestCase.java", "*Suite.java", "*Suite.scala", "test_*.py"],
            # Superset's pytest.ini basename rules and the frontend Jest naming convention.
            "apache-superset": [
                "test_*.py",
                "*_test.py",
                "*_tests.py",
                "*.test.[jt]s",
                "*.test.[jt]sx",
                "*_spec.[jt]s",
                "*_spec.[jt]sx",
            ],
        },
        # Paths are relative to each pinned repository. "." covers every module.
        test_folders={
            "apache-airflow": [
                "airflow-core/tests",
                "providers",
                "task-sdk/tests",
                "airflow-ctl/tests",
                "chart/tests",
                "dev/breeze/tests",
                "devel-common/tests",
                "shared",
                "scripts",
                "clients/python",
                # Registry CI runs pytest tests/; mypy pyproject.toml declares tests.
                "dev/registry/tests",
                "dev/mypy/tests",
            ],
            # Python and Go keep tests next to the implementation. Restrict Java globs
            # to test trees so production load-test programs don't become candidates.
            "apache-beam": ["sdks/python", "sdks/go", "sdks/java/core/src/test", "runners/core-java/src/test"],
            # tox.ini also runs integration/storage separately; retain raw discovery
            # for that suite, then exclude it from the common product RQ1 cohort.
            "apache-libcloud": ["libcloud/test", "integration/storage"],
            "apache-iceberg-python": ["tests"],
            # python-package.yml runs tests/ and has a separate validate-examples job.
            # Keep raw example discovery auditable, then exclude it from product RQ1.
            "apache-burr": ["tests", "examples"],
            "apache-spark": ["."],
            "apache-superset": [
                "tests",
                "superset-core/tests",
                "superset-extensions-cli/tests",
                "superset-frontend/src",
                "superset-frontend/spec",
                "superset-frontend/plugins",
                "superset-frontend/packages",
                "superset-frontend/tools",
                "superset-frontend/playwright",
                "superset-embedded-sdk/src",
                "superset-websocket/spec",
            ],
        },
        # Explicit product-Python RQ1 scope, applied equally before both methods in ALL modes.
        # Does not alter raw discovery, repository suite exclusions or production-source indexing.
        # Reasons are stable keys used by the multilingual research website.
        research_exclusions={
            "apache-airflow": [
                {"path": "dev/breeze/tests", "kind": "folder", "reason": "developer_tooling"},
                {"path": "dev/registry/tests", "kind": "folder", "reason": "developer_tooling"},
                {"path": "dev/mypy/tests", "kind": "folder", "reason": "developer_tooling"},
                {"path": "devel-common/tests", "kind": "folder", "reason": "developer_tooling"},
                {"path": "scripts/tests", "kind": "folder", "reason": "ci_infrastructure"},
                {"path": "performance/tests", "kind": "folder", "reason": "performance_harness"},
                {"path": "airflow-core/tests/unit/dags", "kind": "folder", "reason": "fixture_only"},
                {"path": "airflow-core/tests/unit/dags_corrupted", "kind": "folder", "reason": "fixture_only"},
                {"path": "airflow-core/tests/unit/dags_with_system_exit", "kind": "folder", "reason": "fixture_only"},
                {
                    "path": "providers/openlineage/tests/unit/openlineage/dags",
                    "kind": "folder",
                    "reason": "fixture_only",
                },
                {"path": "airflow-e2e-tests/tests", "kind": "folder", "reason": "integration_e2e"},
                {"path": "task-sdk-integration-tests/tests", "kind": "folder", "reason": "integration_e2e"},
                {"path": "airflow-ctl-tests/tests", "kind": "folder", "reason": "integration_e2e"},
                {"path": "docker-tests/tests", "kind": "folder", "reason": "integration_e2e"},
                {"path": "kubernetes-tests/tests", "kind": "folder", "reason": "integration_e2e"},
                {"path": "clients/python/test_python_client.py", "kind": "file", "reason": "integration_e2e"},
                {"path": "chart/tests", "kind": "folder", "reason": "non_python_target"},
                {
                    "path": "airflow-core/tests/unit/always/test_project_structure.py",
                    "kind": "file",
                    "reason": "repository_policy",
                },
                {
                    "path": "airflow-core/tests/unit/always/test_provider_yaml_schema.py",
                    "kind": "file",
                    "reason": "non_python_target",
                },
                {
                    "path": "task-sdk/tests/task_sdk/docs/test_docs_inventory.py",
                    "kind": "file",
                    "reason": "documentation",
                },
                {
                    "path": "airflow-core/tests/unit/core/test_example_dags_system.py",
                    "kind": "file",
                    "reason": "integration_e2e",
                },
                {
                    "path": "providers/amazon/tests/unit/amazon/aws/system/utils/test_helpers.py",
                    "kind": "file",
                    "reason": "developer_tooling",
                },
            ],
            "apache-beam": [
                {"path": ".test-infra", "kind": "folder", "reason": "ci_infrastructure"},
                {"path": "infra/enforcement", "kind": "folder", "reason": "ci_infrastructure"},
                {"path": "infra/iam/roles", "kind": "folder", "reason": "ci_infrastructure"},
                {"path": "learning/katas/python", "kind": "folder", "reason": "educational_example"},
                {"path": "playground/infrastructure", "kind": "folder", "reason": "ci_infrastructure"},
                {
                    "path": "sdks/python/apache_beam/tools/microbenchmarks_test.py",
                    "kind": "file",
                    "reason": "performance_harness",
                },
                {
                    "path": "sdks/python/apache_beam/testing/load_tests/microbenchmarks_test.py",
                    "kind": "file",
                    "reason": "performance_harness",
                },
            ],
            "apache-iceberg-python": [],
            "apache-libcloud": [
                # tox.ini ordinary pytest ignores benchmarks and has separate integration jobs.
                {"path": "integration", "kind": "folder", "reason": "integration_e2e"},
                {"path": "libcloud/test/benchmarks", "kind": "folder", "reason": "performance_harness"},
                {"path": "contrib/utils_test.py", "kind": "file", "reason": "developer_tooling"},
                # Shared mock HTTP implementations and reusable TestCaseMixin bases,
                # not independently collected product tests at the documented pin.
                {"path": "libcloud/test/common/test_gandi.py", "kind": "file", "reason": "fixture_only"},
                {"path": "libcloud/test/common/test_gandi_live.py", "kind": "file", "reason": "fixture_only"},
                {"path": "libcloud/test/common/test_ovh.py", "kind": "file", "reason": "fixture_only"},
                {"path": "libcloud/test/backup/__init__.py", "kind": "file", "reason": "fixture_only"},
                {"path": "libcloud/test/compute/__init__.py", "kind": "file", "reason": "fixture_only"},
                {"path": "libcloud/test/container/__init__.py", "kind": "file", "reason": "fixture_only"},
            ],
            "apache-burr": [
                {"path": "examples", "kind": "folder", "reason": "educational_example"},
                {"path": "tests/core/test_streaming_early_stop_example.py", "kind": "file", "reason": "educational_example"},
                {"path": "tests/test_apache_release.py", "kind": "file", "reason": "developer_tooling"},
                {"path": "tests/test_apache_release_email.py", "kind": "file", "reason": "developer_tooling"},
                {"path": "tests/test_verify_apache_artifacts.py", "kind": "file", "reason": "developer_tooling"},
                {"path": "tests/test_check_asf_headers.py", "kind": "file", "reason": "repository_policy"},
                {"path": "tests/test_release_config.py", "kind": "file", "reason": "repository_policy"},
                {"path": "tests/test_ci_smoke_server.py", "kind": "file", "reason": "ci_infrastructure"},
                {"path": "tests/test_milestone_management_preview.py", "kind": "file", "reason": "ci_infrastructure"},
                {"path": "tests/test_end_to_end.py", "kind": "file", "reason": "integration_e2e"},
                {"path": "tests/integration_tests", "kind": "folder", "reason": "integration_e2e"},
                # These persister tests exercise real external DB services in dedicated CI.
                # Retain the mocked pymongo-driver-info and in-memory aiosqlite product tests.
                {"path": "tests/integrations/persisters/test_b_aerospike.py", "kind": "file", "reason": "integration_e2e"},
                {"path": "tests/integrations/persisters/test_b_mongodb.py", "kind": "file", "reason": "integration_e2e"},
                {"path": "tests/integrations/persisters/test_b_redis.py", "kind": "file", "reason": "integration_e2e"},
                {"path": "tests/integrations/persisters/test_postgresql.py", "kind": "file", "reason": "integration_e2e"},
            ],
            "apache-spark": [
                {"path": "dev/prmerge/tests", "kind": "folder", "reason": "developer_tooling"},
                {"path": "dev/sparktestsupport/tests", "kind": "folder", "reason": "developer_tooling"},
            ],
            "apache-superset": [
                {"path": "tests/unit_tests/scripts", "kind": "folder", "reason": "ci_infrastructure"},
                {"path": "tests/example_data/data_generator/tests", "kind": "folder", "reason": "educational_example"},
                {
                    "path": "tests/unit_tests/docker_ci_entrypoint_test.py",
                    "kind": "file",
                    "reason": "ci_infrastructure",
                },
                {
                    "path": "tests/unit_tests/frontend_bundle_size_workflow_test.py",
                    "kind": "file",
                    "reason": "ci_infrastructure",
                },
            ],
        },
        production_include_folders={},  # Optional per-repository exceptions for RQ1 module matching.
        auto_detect_production_modules=False,  # Check wheel membership and production callers for skipped Python files.
        target_basis="origin",  # Match the first committed test source and retain snapshot matches for comparison.
        methods=["assertion", "vic_original", "hybrid"],  # Method 1 Wilson; 2 original Vic; 3 discovery/pair union; Vic priority + Wilson Before.
        vic_history_fetch=True,  # Vic -M50% history may need absent historical blobs; explicit Vic-timing-only acquisition.
        # Layout hints for resolving duplicate names and package initializers.
        # These do NOT restrict the shared eligible Python production population.
        name_baseline_source_folders={
            "apache-airflow": [
                "airflow-core/src/airflow",
                "task-sdk/src/airflow",
                "airflow-ctl/src/airflowctl",
                "providers",
                "shared",
                "dev/breeze/src/airflow_breeze",
                "devel-common/src",
                "clients/python",
                "dev/registry",
                "dev/registry/registry_tools",
                "dev/mypy/src/airflow_mypy",
            ],
            "apache-beam": ["sdks/python/apache_beam"],
            "apache-libcloud": ["libcloud"],
            "apache-iceberg-python": ["pyiceberg"],
            "apache-burr": ["burr"],
            "apache-spark": ["python/pyspark"],
            "apache-superset": [
                "superset",
                "superset-core/src/superset_core",
                "superset-extensions-cli/src/superset_extensions_cli",
            ],
        },
        name_baseline_test_folders={
            "apache-airflow": [
                "airflow-core/tests",
                "task-sdk/tests",
                "airflow-ctl/tests",
                "chart/tests",
                "providers",
                "shared",
                "dev/breeze/tests",
                "devel-common/tests",
                "scripts",
                "clients/python",
                "airflow-core/tests/unit",
                "dev/registry/tests",
                "dev/mypy/tests",
            ],
            "apache-beam": ["sdks/python/apache_beam", "sdks/python"],
            "apache-libcloud": ["libcloud/test"],
            "apache-iceberg-python": ["tests"],
            "apache-burr": ["tests"],
            "apache-spark": ["python/pyspark"],
            "apache-superset": [
                "tests",
                "tests/unit_tests",
                "tests/integration_tests",
                "superset-core/tests",
                "superset-extensions-cli/tests",
            ],
        },
    )
    output_dir = Path(__file__).resolve().parents[1] / "results" / analysis.output_basis
    if prepare_git_indexes:
        prepare_repositories(analysis.repo_names, Path(__file__).resolve().parents[2] / "data")
    if analysis.languages:
        # Keep language-specific results separate from the unrestricted baseline.
        output_dir /= "-".join(sorted(analysis.languages))
    analysis.run(
        csv_summary=True,
        csv_RQ1=True,
        csv_pairs=True,
        csv_discovery=True,  # Stage 1: selected and excluded test-file paths.
        csv_pairing=True,  # Stage 2: module links and explicit no-link observations.
        csv_timing=True,  # Stage 3: file-level timing and per-pair evidence.
        csv_pr_timing=True,  # One row per test-module pair: Git and PR-adjusted timing with evidence.
        json_flow_metrics=True,  # Same-run per-repository stage counters for the website data-flow diagram.
        json_performance_metrics=True,  # Fresh local/worker timings; separate from scientific metrics.
        csv_method_summary=True,  # Stage 4: per-repository/mode/method metrics.
        draw_languages=True,  # Figure 0: full pinned repository; hatch the selected languages.
        draw_files=True,
        draw_exclusions=True,
        draw_test_exclusions=True,
        draw_rq1_matching=True,
        draw_rq1_timing=True,
        draw_pair_git_timing=True,  # Report-style pair timing (Figure 8).
        draw_pair_pr_adjusted_timing=True,  # Same cohort after verified PR refinement (Figure 9).
        manual_exclude_folders={
            "apache-airflow": [
                "airflow-core/tests/system",
                "dev/breeze/tests/integration_tests",
                # Separate Breeze E2E and SDK integration runners in the CI workflows.
                "airflow-e2e-tests/tests",
                "task-sdk-integration-tests/tests",
            ],
            "apache-beam": ["learning/tour-of-beam/backend/integration_tests"],
            "apache-libcloud": ["integration", "libcloud/test/benchmarks"],
            "apache-iceberg-python": ["tests/integration", "tests/benchmark", "tests/notebooks"],
            # Separate example/whole-app suites and the persister folder ignored by
            # Burr's ordinary Python CI; Manual deliberately retains the CI folder boundary.
            "apache-burr": ["examples", "tests/integration_tests", "tests/integrations/persisters"],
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
    print(f"\n\nTotal execution time: {datetime.now() - s}")
    if show_figures:
        plt.show()
    else:
        plt.close("all")
