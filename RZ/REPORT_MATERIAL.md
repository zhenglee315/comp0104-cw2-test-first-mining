# RQ1 report material: Apache Superset and Apache Spark

This file collects the factual inputs for the group report: scope, method settings, result tables, output mappings and limitations. It deliberately contains **no interpretation or conclusions**; the group writes the report prose and draws its own conclusions.

## RQ1 and classification

Agreed RQ1: *"How often is a Python test file created before, in the same commit as, or after the module it tests?"*

| Level | Category | Definition used |
| --- | --- | --- |
| Pairing | Matched | The test is linked to one production module by a named rule. |
| Pairing | `Unmatched` | No candidate module passed the filename or AST rules. |
| Pairing | `Ambiguous` | Candidate modules remained tied after the rule's disambiguation step. |
| Timing | `Before` | Test addition commit is an ancestor of the module addition commit. |
| Timing | `Same` | The same commit added both files. |
| Timing | `After` | Module addition commit is an ancestor of the test addition commit. |
| Timing | `Unclear` | Both additions are known and neither is an ancestor of the other. |
| Timing | `History unresolved` | Ambiguous, merge-only, or missing addition origin. |

## Scope and provenance

| Repository | Upstream URL | Pinned snapshot | Scoped tests | Scoped production modules |
| --- | --- | --- | ---: | ---: |
| Apache Superset | <https://github.com/apache/superset.git> | `4669e2767ebc2674d7beefd4418c0979521f863a` | 1,065 | 1,085 |
| Apache Spark | <https://github.com/apache/spark.git> | `4d0c91cb9a53b374432cba3889fda7978c703876` | 835 | 324 |

The scoped test/production roots and exclusion rationale are in [`data/apache-superset/ANALYSIS.md`](../data/apache-superset/ANALYSIS.md) and [`data/apache-spark/ANALYSIS.md`](../data/apache-spark/ANALYSIS.md). Superset candidate counts before the `examples/` filter are 1,068 tests and 1,093 modules; the RZ run excludes `tests/unit_tests/examples/` (3 tests) and `superset/examples/` (8 modules).

## Method settings

- **Filename rules**: `same_name`, `name_as_path`, and `drop_last_word`, attempted in that order.
- **AST rules**: batch-load scoped `.py` sources with one `git archive` call; parse `ast` imports; resolve package `__init__.py` re-exports and package-alias attribute accesses; filter stdlib, third-party and test-support imports.
- **1-to-many handling**: `ast_unique` (one internal module), `ast_name_aligned` (imported module also aligned with the test filename or mirrored path), `ast_dominant` (`usage_count >= 2` and `score >= max(4, 2 * runner_up)`), otherwise `Ambiguous` (`ast_multi`).
- **Hybrid mode**: a successful filename match is kept with its filename rule; AST matching is used to rescue non-matching tests. `cross_validation.csv` records both decisions independently.
- **Timing**: addition commits are compared with commit-graph ancestry (`git merge-base --is-ancestor` / PyDriller graph), not raw timestamps.
- **Renames**: exact-content matches plus Git's 50% similarity threshold.

## Pairing coverage

Each pairing percentage uses the number of selected tests as its denominator. The unresolved-history column uses the number of matched tests.

| Repository | Selected tests | Matched | Unmatched | Ambiguous | Matched with unresolved history |
| --- | ---: | ---: | ---: | ---: | ---: |
| Apache Superset | 1,065 | 834/1,065 (78.3%) | 42/1,065 (3.9%) | 189/1,065 (17.7%) | 46/834 (5.5%) |
| Apache Spark | 835 | 347/835 (41.6%) | 350/835 (41.9%) | 138/835 (16.5%) | 51/347 (14.7%) |

## Pairing rule counts

Each test contributes one count. A successful pair is counted under its chosen rule.

| Repository | `same_name` | `name_as_path` | `drop_last_word` | `ast_disambiguated` | `ast_unique` | `ast_name_aligned` | `ast_dominant` | `Unmatched` | `Ambiguous` |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Apache Superset | 519 | 22 | 46 | 27 | 67 | 0 | 153 | 42 | 189 |
| Apache Spark | 98 | 15 | 8 | 5 | 101 | 0 | 120 | 350 | 138 |

## Relative timing

Each percentage uses the matched pairs with two confirmed addition commits. `Unclear` means the two commits are on incomparable lines of ancestry.

| Repository | Known origins | `Before` | `Same` | `After` | `Unclear` |
| --- | ---: | ---: | ---: | ---: | ---: |
| Apache Superset | 788 | 6/788 (0.8%) | 311/788 (39.5%) | 471/788 (59.8%) | 0/788 (0.0%) |
| Apache Spark | 296 | 4/296 (1.4%) | 45/296 (15.2%) | 247/296 (83.4%) | 0/296 (0.0%) |

All ten `Before` cases were manually inspected with `git log -1 --format=%h %cs %s`; the per-case table is in [`VALIDATION.md`](results/rq1-ast-full/apache-superset-and-apache-spark/VALIDATION.md). Superset has 6 `Before` cases and Spark has 4.

## Filename vs AST cross-validation

Each selected test is evaluated independently by pure filename rules and by pure static AST import resolution. Category definitions follow `COMMON/ast_linker.py`:

| Category | Meaning |
| --- | --- |
| `Agree` | Filename and AST selected the same module. |
| `AST contains filename` | AST candidates include the module selected by filename. |
| `Conflict` | Filename selected a module that is absent from the AST candidates. |
| `AST rescues filename` | Filename did not match, but AST selected a module. |
| `Filename only` | Filename matched, but AST was unmatched. |
| `Both unresolved` | Neither method produced a match (includes both-ambiguous and AST-multi-only cases). |

| Repository | Total | `Agree` | `AST contains filename` | `Conflict` | `AST rescues filename` | `Filename only` | `Both unresolved` |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Apache Superset | 1,065 | 520/1,065 (48.8%) | 0/1,065 (0.0%) | 65/1,065 (6.1%) | 247/1,065 (23.2%) | 2/1,065 (0.2%) | 231/1,065 (21.7%) |
| Apache Spark | 835 | 76/835 (9.1%) | 0/835 (0.0%) | 39/835 (4.7%) | 226/835 (27.1%) | 6/835 (0.7%) | 488/835 (58.4%) |

Filename-only coverage before hybrid rescue:

| Repository | Filename-matched | Percentage |
| --- | ---: | ---: |
| Apache Superset | 587/1,065 | 55.1% |
| Apache Spark | 121/835 | 14.5% |

## Cross-validation by filename rule

| Repository | Filename rule | Tests | `Agree` | `Conflict` | `Filename only` |
| --- | --- | ---: | ---: | ---: | ---: |
| Apache Superset | `same_name` | 519 | 464 | 54 | 1 |
| Apache Superset | `name_as_path` | 22 | 20 | 2 | 0 |
| Apache Superset | `drop_last_word` | 46 | 36 | 9 | 1 |
| Apache Spark | `same_name` | 98 | 65 | 31 | 2 |
| Apache Spark | `name_as_path` | 15 | 9 | 3 | 3 |
| Apache Spark | `drop_last_word` | 8 | 2 | 5 | 1 |

(These per-rule counts are derived from `cross_validation.csv`; they sum to the `Agree`, `Conflict` and `Filename only` totals above.)

## Outputs corresponding to report results

| Report item | File |
| --- | --- |
| Pairing coverage and rule table | `results/rq1-ast-full/apache-superset-and-apache-spark/SUMMARY.md` |
| Pairing figure | `results/rq1-ast-full/apache-superset-and-apache-spark/pairing.png` |
| Timing table and figure | `SUMMARY.md`, `results/rq1-ast-full/apache-superset-and-apache-spark/timing.png` |
| Per-test pairing evidence | `results/rq1-ast-full/apache-superset-and-apache-spark/links.csv` |
| Addition commits, renames and history notes | `results/rq1-ast-full/apache-superset-and-apache-spark/pairs.csv` |
| Filename-vs-AST reliability evidence | `results/rq1-ast-full/apache-superset-and-apache-spark/cross_validation.csv` |
| Spot checks and limitations | `results/rq1-ast-full/apache-superset-and-apache-spark/VALIDATION.md` |
| Recorded run and unit-test output | `results/rq1-ast-full/apache-superset-and-apache-spark/RUN_LOG.md` |

## Limitations to address in the report

- Both repositories predominantly squash-merge PRs, so edits made sequentially inside one PR appear as `Same` in the default-branch history (0 merge commits on `master` for Superset 2022+ and Spark 2015+ in the snapshot statistics).
- AST links are resolved at the pinned HEAD snapshot, not at each file's addition commit; later imports, splits or migrations can change the apparent target.
- Spark has many Connect parity tests that import `*TestsMixin` classes from base test files rather than importing production modules directly.
- Dynamic imports, fixtures, `conftest.py` and runtime test execution are not captured by static analysis or Git history.
- Rename tracing uses exact-content matches plus the 50% similarity threshold; unresolved or merge-only origins are reported as `History unresolved` rather than guessed.

## Data and ethics facts

- Collected data: repository paths, commit SHAs, commit dates used for spot checks, PR numbers where present, change counts and aggregate statistics.
- No contributor names, emails or GitHub handles are included in `RZ/` Markdown, CSV or log files.
- Upstream bare clones live under `data/*/upstream.git/` and are ignored by the team repository.
- The full implementation and outputs are in this folder and `COMMON/`; repeat commands are in [`README.md`](README.md).
