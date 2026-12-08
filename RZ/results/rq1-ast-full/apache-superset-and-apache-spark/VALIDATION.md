# RQ1 AST & Filename Pairing Validation Notes

## Scope and Pin Summary

- **Apache Superset** (`4669e2767ebc2674d7beefd4418c0979521f863a`): 1,065 scoped unit tests (`tests/unit_tests/` excluding `migrations/`, `conftest.py`, and fixtures) against 1,085 core production modules (`superset/` excluding `migrations/` and `__init__.py`).
- **Apache Spark** (`4d0c91cb9a53b374432cba3889fda7978c703876`): 835 scoped unit tests (`python/pyspark/**/tests/test_*.py` excluding `python/pyspark/testing/tests/`) against 324 core production modules (`python/pyspark/` excluding `*/tests/`, `python/pyspark/testing/`, and `__init__.py`).

## Spot-Check of All `Before` Cases (6 in Superset, 4 in Spark)

Every pair classified as `Before` in the full run (`6/788 = 0.8%` in Superset; `4/296 = 1.4%` in Spark) was manually inspected via commit history (`git log -1 --format=%h %cs %s`):

| Repository | Test | Matched module | Rule | Test addition | Module addition | Observation |
| --- | --- | --- | --- | --- | --- | --- |
| Superset | `tests/unit_tests/db_engine_specs/test_duckdb.py` | `superset/db_engine_specs/duckdb.py` | `same_name` | `cdea1324f1` (2021-01-21) | `202e34a259` (2022-03-24) | Initial test added `test_convert_dttm`; `duckdb.py` DataSource added later. |
| Superset | `tests/unit_tests/distributed_lock/distributed_lock_tests.py` | `superset/commands/distributed_lock/release.py` | `ast_dominant` | `9022f5c519` (2024-04-02) | `59dd2fa385` (2026-02-09) | Pre-existing test file later imported a newly added command module. |
| Superset | `tests/unit_tests/models/owner_association_tables_test.py` | `superset/subjects/models.py` | `ast_unique` | `973366d30b` (2026-07-07) | `33f0fc93ed` (2026-07-08) | Test added 1 day earlier for association tables; later imported `subjects/models.py`. |
| Superset | `tests/unit_tests/semantic_layers/metadata_contract_test.py` | `superset/semantic_layers/transport.py` | `ast_unique` | `d526ee4bd1` (2026-10-07) | `2a8be963a9` (2026-11-03) | Contract test predated `transport.py` and later imported it at HEAD. |
| Superset | `tests/unit_tests/semantic_layers/query_errors_test.py` | `superset/canvas/query_errors.py` | `same_name` | `1fced034d3` (2026-10-14) | `54a350cf6a` (2026-11-30) | False `same_name` match across unrelated subpackages (`semantic_layers` vs `canvas`). |
| Superset | `tests/unit_tests/utils/screenshot_test.py` | `superset/dashboards/excel_export/screenshot.py` | `same_name` | `7db0589340` (2025-01-31) | `00cb3037e7` (2026-07-21) | False `same_name` match across unrelated subpackages (`utils` vs `dashboards/excel_export`). |
| Spark | `python/pyspark/ml/tests/connect/test_connect_pipeline.py` | `python/pyspark/ml/connect/pipeline.py` | `name_as_path` | `2a82b42bcb` (2023-06-06) | `6c0c226d90` (2023-06-19) | Test originally added for Connect ML logistic regression before `pipeline.py`. |
| Spark | `python/pyspark/pandas/tests/indexes/test_reset_index.py` | `python/pyspark/pandas/testing.py` | `ast_dominant` | `cb5bd57aac` (2023-05-28) | `b10fea96b5` (2023-10-18) | `pandas/testing.py` is a test-assertion utility added later and subsequently imported. |
| Spark | `python/pyspark/sql/tests/test_functions.py` | `python/pyspark/sql/avro/functions.py` | `ast_disambiguated` | `a7a331df6e` (2018-11-14) | `3729efb4d0` (2019-03-11) | `sql/functions.py` was later split into `sql/functions/`; filename rule narrowed to `avro/functions.py`. |
| Spark | `python/pyspark/tests/test_readwrite.py` | `python/pyspark/ml/connect/readwrite.py` | `same_name` | `03306a6df3` (2018-11-15) | `fafe43c87d` (2025-01-14) | False `same_name` match: 2018 core test matched 2025 ML Connect module by unique basename. |

## Reliability Findings from Filename vs. AST Cross-Validation

1. **AST rescues non-matching filenames and resolves multi-candidate ties**:
   - In Superset, `hybrid` raises pairing coverage from **55.1% (587/1,065)** filename-only to **78.3% (834/1,065)** (`ast_disambiguated`: 27, `ast_unique`: 67, `ast_dominant`: 153).
   - In Spark, `hybrid` nearly triples pairing coverage from **14.5% (121/835)** filename-only to **41.6% (347/835)** (`ast_disambiguated`: 5, `ast_unique`: 101, `ast_dominant`: 120).
2. **AST flags false-positive filename matches (`Conflict`)**:
   - Pure `same_name` / `drop_last_word` heuristics experience **65/587 (11.1%)** AST conflicts in Superset (for example `tests/unit_tests/dashboards/schema_tests.py` matching `superset/utils/schema.py` by filename while importing `superset/dashboards/schemas.py`) and **39/121 (32.2%)** AST conflicts in Spark.
3. **Methodological limits surfaced by AST**:
   - **Test-mixin delegation in Spark**: Over 350 AST-unmatched Spark tests are Connect parity wrappers (e.g., `test_parity_*.py`) that import `*TestsMixin` classes from base test files rather than importing production modules directly.
   - **Squash-and-merge `Same` commits**: Both repositories predominantly squash-merge PRs onto `master` (0 merge commits on `master` in Superset from 2022+ and in Spark from 2015+), so edits made sequentially inside a PR appear as `Same` in `master` history.
   - **Package refactoring & snapshot bias**: At-HEAD static AST links reflect current imports (`2026`), which can attribute an older test file to a newer imported helper or split module.

## Run Verification and Provenance

Recorded for the reported full run and independently re-checked during the 2026-12-08 handover.

| Item | Evidence |
| --- | --- |
| Full run command | `uv run --locked python -m RZ.scripts.rq1_ast --repo apache-superset --repo apache-spark` |
| Recorded run window | 2026-12-07 23:27:20–23:35:08 UTC |
| Exit status and duration | exit `0`, 6m22s |
| Output directory | `RZ/results/rq1-ast-full/apache-superset-and-apache-spark/` |
| Scoped inputs | Superset 1,065 tests / 1,085 modules; Spark 835 tests / 324 modules; 0 AST syntax errors |
| Pairing result | Superset 834 matched, 42 unmatched, 189 ambiguous; Spark 347 matched, 350 unmatched, 138 ambiguous |
| History completion | Superset traced `834/834` matched pairs; Spark traced `347/347` matched pairs |
| Rows written | 1,900 test-file records; `links.csv`, `pairs.csv` and `cross_validation.csv` each contain 1,900 data rows |
| Unit tests | `uv run --locked python -m unittest discover -s RZ/tests -v` → `Ran 8 tests` → `OK` (recorded before the full run; re-run on 2026-12-08) |
| Summary consistency | Per-repository status, rule and timing counts recomputed from `pairs.csv` match `SUMMARY.md` |
| Privacy check | No contributor names, emails or GitHub handles found in `RZ/` Markdown or CSV files; matches for `email` are production/test filenames only |
| Re-run policy | The full analysis was not re-run for this delivery; the evidence is the recorded exit-0 run plus the independent unit-test re-run |

The timing table contains no `Unclear` pairs in either repository (`0/788` Superset, `0/296` Spark). Matched pairs whose origins could not be resolved are reported separately as `History unresolved` (`46/834` Superset, `51/347` Spark).
