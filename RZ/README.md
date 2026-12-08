# RZ · Apache Superset & Apache Spark RQ1 + AST Mining

This folder contains the scoping configuration tests, AST-augmented RQ1 runner, and mining reports for **Apache Superset** and **Apache Spark**, building on the shared modules in [`COMMON/`](../COMMON/README.md).

Supporting deliverables:

- [`REPORT_MATERIAL.md`](REPORT_MATERIAL.md) — facts, tables and output mappings for the group report (no conclusions).
- [`AI_USAGE.md`](AI_USAGE.md) — RZ's own AI-use disclosure for this contribution; input for the group's separate final appendix.
- [`1208meeting.md`](1208meeting.md) — meeting notes and Wilson/Vic cross-check summary (Chinese).
- [`1208meeting.en.md`](1208meeting.en.md) — English version of the meeting notes.
- [`RUN_LOG.md`](results/rq1-ast-full/apache-superset-and-apache-spark/RUN_LOG.md) — raw recorded output of the full run and unit tests.

```text
RZ/
├── README.md
├── REPORT_MATERIAL.md                  facts-only inputs for the group report
├── AI_USAGE.md                         RZ's own AI-use disclosure
├── 1208meeting.md                      meeting notes and cross-check summary
├── 1208meeting.en.md                   English meeting notes
├── scripts/
│   └── rq1_ast.py                      CLI runner extending COMMON.wilson.rq1_pilot.RQ1Analysis
├── tests/
│   └── test_ast_linker.py              Unit tests for RepoScope and ASTLinker
└── results/
    ├── rq1-ast-top-20/
    │   └── apache-superset-and-apache-spark/
    └── rq1-ast-full/
        └── apache-superset-and-apache-spark/
            ├── SUMMARY.md
            ├── VALIDATION.md
            ├── RUN_LOG.md
            ├── links.csv
            ├── pairs.csv
            ├── cross_validation.csv
            ├── pairing.png
            └── timing.png
```

## Pinned Snapshots & Scope

| Repository | Upstream URL | Pinned `HEAD` SHA | Scoped Unit Tests | Scoped Production Modules | History Doc |
| --- | --- | --- | ---: | ---: | --- |
| `apache-superset` | <https://github.com/apache/superset.git> | `4669e2767ebc2674d7beefd4418c0979521f863a` | 1,065 (`tests/unit_tests/`, excl. `migrations/`, `fixtures/`, `conftest.py`) | 1,085 (`superset/`, excl. `migrations/`, `examples/`, `__init__.py`) | [ANALYSIS.md](../data/apache-superset/ANALYSIS.md) |
| `apache-spark` | <https://github.com/apache/spark.git> | `4d0c91cb9a53b374432cba3889fda7978c703876` | 835 (`python/pyspark/**/tests/test_*.py`, excl. `testing/tests/`) | 324 (`python/pyspark/`, excl. `*/tests/`, `testing/`, `__init__.py`) | [ANALYSIS.md](../data/apache-spark/ANALYSIS.md) |

Superset tests span `test_*.py`, `*_test.py`, and `*_tests.py`; Spark unit tests strictly use `test_*.py` under `*/tests/` directories. Peripheral sub-packages (`superset-core/`, `superset-extensions-cli/`, `dev/`), Alembic migrations (`superset/migrations/`), integration tests, and shared test-utility modules (`python/pyspark/testing/`) are excluded to focus on unit-level test-first behavior and align with [`COMMON/wilson/rq1_pilot.py`](../COMMON/wilson/rq1_pilot.py).

**Superset count reconciliation.** [`data/apache-superset/ANALYSIS.md`](../data/apache-superset/ANALYSIS.md) reports 1,068 candidate tests and 1,093 candidate modules before the shared `DEFAULT_EXCLUDED_DIRS` filter is applied. The RZ run additionally excludes `tests/unit_tests/examples/` (3 tests) and `superset/examples/` (8 modules), which yields the 1,065 tests and 1,085 modules used here. Spark counts are identical before and after the filter.

## Pairing & Cross-Validation Design

The shared static AST resolver ([`COMMON/ast_linker.py`](../COMMON/ast_linker.py)) and scoping rules ([`COMMON/repo_scope.py`](../COMMON/repo_scope.py)):

1. Batch-load scoped `.py` sources from bare blobless clones using a single `git archive --format=tar <rev> -- <roots>` call (no per-file `git show` loops).
2. Index production modules by Python dotted name via repo-specific `package_roots` (`""` for Superset, `"python"` for Spark) and parse package `__init__.py` ASTs to resolve explicit re-exports, `*` re-exports, and package-alias attribute accesses (e.g., `from pyspark import pandas as ps; ps.DataFrame(...)`).
3. Filter out Python stdlib, third-party dependencies, and test/support imports (such as `pyspark.testing.*` and `tests.*`).
4. Handle 1-to-many imports transparently via `ast_unique` (single internal module), `ast_name_aligned` (filename/mirrored-path aligned subset), `ast_dominant` (clear usage-weight majority: `usage_count >= 2` and `score >= max(4, 2 * runner_up)`), or `Ambiguous` (`ast_multi`).
5. Cross-validate pure filename matching (`same_name`, `name_as_path`, `drop_last_word`) against pure AST matching in `cross_validation.csv`.

## Reproducibility

### Acquire the upstream histories

Run from the team repository root. Both clones are bare and blobless; Git fetches file contents on demand. The scripts read the pinned SHAs directly, so no working-tree checkout is required.

```bash
git clone --bare --filter=blob:none https://github.com/apache/superset.git data/apache-superset/upstream.git
git clone --bare --filter=blob:none https://github.com/apache/spark.git data/apache-spark/upstream.git

# Both must print false.
git -C data/apache-superset/upstream.git rev-parse --is-shallow-repository
git -C data/apache-spark/upstream.git rev-parse --is-shallow-repository
```

### Environment and tool versions

Install the locked environment once:

```bash
uv sync --locked
```

Versions recorded for the reported run (the lockfile is authoritative):

| Tool | Version |
| --- | --- |
| Python | 3.12.15 |
| uv | 0.12.23 |
| Git | 2.53.0 |
| PyDriller | 2.12 |
| GitPython | 3.2.1 |
| Seaborn | 0.13.2 |
| Matplotlib | 3.11.2 |
| pandas | 3.1.2 |

### Run commands

```bash
# Unit tests for RepoScope and ASTLinker
uv run --locked python -m unittest discover -s RZ/tests -v

# Top-20 pilot sample
uv run --locked python -m RZ.scripts.rq1_ast --repo apache-superset --repo apache-spark --top 20

# Full Superset + Spark analysis (hybrid mode, tracing Git addition & ancestry)
uv run --locked python -m RZ.scripts.rq1_ast --repo apache-superset --repo apache-spark

# Optional: fast pairing + cross-validation only, or baseline filename/ast modes
uv run --locked python -m RZ.scripts.rq1_ast --repo apache-superset --repo apache-spark --skip-history
uv run --locked python -m RZ.scripts.rq1_ast --repo apache-superset --repo apache-spark --mode filename --skip-history
```

### Outputs to reported results

The full run writes to `RZ/results/rq1-ast-full/apache-superset-and-apache-spark/`.

| Output | Contents | Reported result |
| --- | --- | --- |
| `SUMMARY.md` | Snapshot pins, pairing coverage, rule counts, relative timing, cross-validation table | Pairing and timing tables in the report |
| `links.csv` | One row per selected test: name key, status, rule, selected module, candidates | Pairing coverage and rule counts |
| `pairs.csv` | `links.csv` plus current-path commit count, addition SHAs, renames, timing and history notes | Timing table and `Before`/`After` examples |
| `cross_validation.csv` | Filename and AST candidates side by side for every test, with agreement category | Filename-vs-AST reliability discussion |
| `pairing.png` | Seaborn bar chart of counts by pairing rule/status | Pairing figure |
| `timing.png` | Seaborn bar chart of timing categories and denominators | Timing figure |
| `VALIDATION.md` | Scope, spot checks of every `Before` case, reliability notes, run verification | Validation and limitations text |
| `RUN_LOG.md` | Raw recorded full-run and unit-test output | Reproducibility evidence |

## Verification

Recorded for the reported run; independently re-checked during the 2026-12-08 handover.

| Check | Command / evidence | Result |
| --- | --- | --- |
| Unit tests | `uv run --locked python -m unittest discover -s RZ/tests -v` | `Ran 8 tests` → `OK` |
| Full run exit status | `uv run --locked python -m RZ.scripts.rq1_ast --repo apache-superset --repo apache-spark` | exit `0`, 6m22s |
| Pairing and history completion | Recorded run output in [`RUN_LOG.md`](results/rq1-ast-full/apache-superset-and-apache-spark/RUN_LOG.md) | Superset `834/834`, Spark `347/347` matched pairs traced |
| Output completeness | `links.csv`, `pairs.csv`, `cross_validation.csv` | 1,900 rows each (`1,065` Superset + `835` Spark) |
| Summary consistency | Per-repository status, rule and timing counts recomputed from `pairs.csv` | Match `SUMMARY.md` |
| Privacy | Scan of `RZ/` Markdown and CSV files for names, emails and handles | No contributor identifiers found |

The full analysis was **not re-run** for this delivery. The evidence is the recorded exit-0 run from 2026-12-07 23:27:20–23:35:08 UTC plus the independent unit-test re-run on 2026-12-08.

## Full Run Headline Results

See [`SUMMARY.md`](results/rq1-ast-full/apache-superset-and-apache-spark/SUMMARY.md), [`VALIDATION.md`](results/rq1-ast-full/apache-superset-and-apache-spark/VALIDATION.md), and [`REPORT_MATERIAL.md`](REPORT_MATERIAL.md) for the complete tables and spot checks.

- **Apache Superset**: 834/1,065 (78.3%) paired (`same_name`: 519, `name_as_path`: 22, `drop_last_word`: 46, `ast_disambiguated`: 27, `ast_unique`: 67, `ast_dominant`: 153); 788 confirmed origins (`Before`: 6 = 0.8%, `Same`: 311 = 39.5%, `After`: 471 = 59.8%, `Unclear`: 0 = 0.0%); 46/834 matched pairs have unresolved history.
- **Apache Spark**: 347/835 (41.6%) paired (`same_name`: 98, `name_as_path`: 15, `drop_last_word`: 8, `ast_disambiguated`: 5, `ast_unique`: 101, `ast_dominant`: 120); 296 confirmed origins (`Before`: 4 = 1.4%, `Same`: 45 = 15.2%, `After`: 247 = 83.4%, `Unclear`: 0 = 0.0%); 51/347 matched pairs have unresolved history.
