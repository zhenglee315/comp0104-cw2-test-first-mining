# Wilson's RQ1 test-to-module analysis

`rq1_pilot.py` contains the `RQ1Analysis` class for repository selection, Python test matching, Git history and report generation. The numbered steps in `main()` show how to run those parts in order.

## Run the analysis

Run from the team repository root with Git and uv installed. The lockfile records the environment, including PyDriller 2.12 and Seaborn 0.13.2.

```bash
uv sync --locked
uv run --locked python -m COMMON.wilson.rq1_pilot
```

Choose a folder under `data/`. The picker identifies folders that still need a Git clone. Use a non-shallow clone in `data/<project>/upstream.git`, a working copy at the project folder itself, or a single working copy inside it.

Run the full Airflow and Beam analysis without the picker.

```bash
uv run --locked python -m COMMON.wilson.rq1_pilot --repo apache-airflow --repo apache-beam
```

Airflow and Beam use the commit pins in the main README. Other repositories use `HEAD` and record its resolved SHA. For one repository, `--revision` accepts another Git ref. Optional `--top N` keeps the N test paths with the most non-merge commits touching their current pathname, breaking ties by path. The default processes every eligible test at the snapshot.

## Link tests to modules

Airflow includes Python tests under `airflow-core/tests/unit/` and production modules under `airflow-core/src/airflow/`. Beam uses the Python SDK under `sdks/python/apache_beam/`, including co-located `*_test.py` files. The discovery rules exclude example, fixture and integration directories, and Beam integration-test filename suffixes. Other repositories use the `test_*.py` and `*_test.py` naming conventions.

The matcher records `name_key`, the filename stem after removing its test marker. Rules are attempted in this order.

| Rule | Candidate selection | Example |
| --- | --- | --- |
| `same_name` | Find the same module stem. Prefer the same directory or a unique mirrored package path before considering a unique scoped basename. | `test_dag.py` → `models/dag.py` |
| `name_as_path` | Interpret the name key as real package and module components joined by underscores. Require a unique path candidate. | `test_secrets_environment_variables.py` → `secrets/environment_variables.py` |
| `drop_last_word` | Remove one trailing underscore-separated word from the name key. Require a same-directory or mirrored-path match for the shorter name. | `test_health_routes.py` → `routes/health.py` |

Each test gets one row in `links.csv`, including `Unmatched` and `Ambiguous` tests. The script stops on unresolved ties at the strongest applicable rule and retains the candidate paths for review. A selected link is a hypothesis about the target behaviour. Spot-check imports, assertions or routes when validating links, especially those from the fallback rule.

## Trace file additions

After building the candidate links for a repository, the script traces the histories of selected pairs. Git locates addition candidates and PyDriller checks the file changes. For renames, the analysis follows exact-content matches and uses Git's 50% similarity threshold for plausible edited moves. It records ambiguous, merge-only or missing origins as `History unresolved`.

| Category | Evidence in the Git commit graph |
| --- | --- |
| Before | The test addition is an ancestor of the module addition. |
| Same | The test and module have the same addition commit SHA. |
| After | The module addition is an ancestor of the test addition. |
| Unclear | Both additions are known and neither is an ancestor of the other. |

The addition refers to the earliest identifiable addition in the traced file lineage. File introductions capture observable Git history. A test can change what it covers, and an import, split or migration can add both files together.

## Reports

Full runs write to `results/rq1-full/<selected repositories>/`. Optional ranked runs write to `results/rq1-top-N/`. The original Top 20 pilot has its own reports under `results/rq1-pilot/`.

| File | Contents |
| --- | --- |
| `links.csv` | One row per test with its name key, pairing status, rule and candidate or selected module paths. |
| `pairing.png` | Seaborn counts by pairing rule and unresolved pairing status. |
| `pairs.csv` | The links plus current-path commit count, addition SHAs, renames and timing. |
| `SUMMARY.md` | Snapshot SHAs, pairing coverage, rule counts and relative timing. |
| `timing.png` | Seaborn timing percentages, labelled with the count and denominator. |

Pairing coverage divides by all eligible test files in the run. Timing divides by matched pairs with both addition commits identified. The summary reports matched cases with unresolved history separately.
