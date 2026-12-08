# Apache Spark Git history

Snapshot acquired on 7 December 2026 from [apache/spark](https://github.com/apache/spark).
The default branch is `master` at `4d0c91cb9a53b374432cba3889fda7978c703876`.

## Snapshot summary

| Measure | Count or date range |
| --- | ---: |
| Fetched branch tips | 33 |
| Fetched tags | 322 |
| Commits reachable from the default tip | 51,536 |
| Unique commits reachable from all branches | 76,108 |
| Unique commits reachable from all branches and tags | 76,166 |
| Extra commits reachable only when tags are included | 58 |
| Default-branch merge commits | 1,625 (3.15%) |
| Commits on the default tip's first-parent chain | 46,477 |
| Root commits reachable from the default tip | 1 |
| Default history committer times (UTC) | 2010-03-29 23:17:55 to 2026-12-07 22:49:58 |

## Commits by year

Years use the recorded committer timestamp converted to UTC. Each column counts a commit once within its own scope. The merge column is a subset of the default column. 2026 covers only the snapshot available on 7 December.

| Year (UTC) | `master` ancestry | Merges in `master` ancestry | All branches | All branches and tags |
| ---: | ---: | ---: | ---: | ---: |
| 2010 | 306 | 20 | 306 | 306 |
| 2011 | 326 | 61 | 326 | 326 |
| 2012 | 1,090 | 273 | 1,129 | 1,160 |
| 2013 | 3,910 | 1,069 | 4,331 | 4,332 |
| 2014 | 3,576 | 202 | 5,583 | 5,583 |
| 2015 | 5,030 | 0 | 8,259 | 8,259 |
| 2016 | 4,345 | 0 | 6,723 | 6,723 |
| 2017 | 2,526 | 0 | 3,560 | 3,560 |
| 2018 | 2,357 | 0 | 3,443 | 3,443 |
| 2019 | 2,623 | 0 | 3,236 | 3,239 |
| 2020 | 2,862 | 0 | 4,594 | 4,595 |
| 2021 | 3,085 | 0 | 4,645 | 4,645 |
| 2022 | 3,222 | 0 | 4,286 | 4,286 |
| 2023 | 4,113 | 0 | 5,634 | 5,635 |
| 2024 | 3,762 | 0 | 4,361 | 4,365 |
| 2025 | 3,411 | 0 | 4,886 | 4,894 |
| 2026 | 4,992 | 0 | 10,806 | 10,815 |
| **Total** | **51,536** | **1,625** | **76,108** | **76,166** |

## Confirmed RQ1 Python scope & exclusion rationale

At the pinned snapshot (`4d0c91cb9a53b374432cba3889fda7978c703876`), the tree contains 27,803 regular files, of which 1,530 (5.5%) are `.py` files (alongside `.scala`, `.java`, `.q`, and test-resource files). Of those, 1,298 (84.8% of `.py`) live under `python/pyspark/`. To focus strictly on **unit-level test-first behavior** and align methodologically with the Airflow/Beam pipeline (`COMMON/wilson/rq1_pilot.py`), the RQ1 analysis uses the following scope:

- **In-scope tests (`python/pyspark/**/tests/`, excluding `python/pyspark/testing/tests/`)**: **835** unit test files, all using the `test_*.py` convention (`0` `*_test.py`, `0` `*_tests.py`, `0` `conftest.py`).
- **In-scope production modules (`python/pyspark/`, excluding `*/tests/` and `python/pyspark/testing/`)**: **324** non-`__init__.py` modules (with `__init__.py` files indexed for static AST import resolution).
- **Explicit exclusions and rationale**:
  1. **`python/pyspark/testing/` (20 `.py`: 11 utility modules + 9 files in `testing/tests/` incl. 8 `test_*.py`)**: The utility modules (`sqlutils.py`, `pandasutils.py`, `mlutils.py`, `connectutils.py`, `unittestutils.py`, etc.) are shared test base classes/helpers imported by hundreds of unit tests. Leaving them in the production module pool would contaminate AST import linking with false test-to-test-helper edges (violating the project's test-helper filtering rule). Furthermore, 7 of 8 tests in `testing/tests/` (`test_fail.py`, `test_pass_all.py`, `test_skip_all.py`, etc.) are synthetic runner fixture tests rather than PySpark API tests (analogous to Beam's `testing/test_pipeline.py` exclusion).
  2. **`dev/prmerge/tests/` (4 `test_*.py`) & `dev/sparktestsupport/tests/` (4 `test_*.py`)**: CI/PR-merge and build-runner tests outside the `python/pyspark/` library, parallel to Beam's scoping to `sdks/python/apache_beam/`.
  3. **`examples/` (154 `.py`), `python/benchmarks/` (6), `python/test_support/` (3), `python/docs/` (2), `sql/hive/src/test/resources/` (10), `resource-managers/kubernetes/integration-tests/` (8)**: Example scripts, benchmarks, docs, and integration/fixture utilities outside the PySpark unit-test/module scope.

## Notes for selecting an analysis range

- The default `master` ancestry has 0 multi-parent merge commits from 2015 through the snapshot (`1,625` merges total in 2010–2014, `3.15%`), reflecting squash-and-merge workflow on `master`.
- Reachable commits on `master` trace back to `1` root commit (`46,477` commits on the first-parent chain).
- Many PySpark tests live under `tests/connect/` (`pandas/tests/connect`: 251, `sql/tests/connect`: 96, `ml/tests/connect`: 29) and `python/pyspark/tests/` (41), where filenames/directories do not mirror target production paths directly; static AST import analysis in `COMMON/` is specifically needed to complement filename matching.

## Reproduce the counts

```bash
repo=data/apache-spark/upstream.git
tip=4d0c91cb9a53b374432cba3889fda7978c703876
git -C "$repo" rev-parse --is-shallow-repository
git -C "$repo" rev-list --count "$tip"
git -C "$repo" rev-list --first-parent --count "$tip"
git -C "$repo" rev-list --count --branches
git -C "$repo" rev-list --count --all
TZ=UTC git -C "$repo" log --format=%cd --date=format-local:%Y "$tip" | sort | uniq -c
```
