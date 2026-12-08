# 1208 Group Meeting · RZ Progress

> This file is in `RZ/`. Paths starting with `RZ/`, `COMMON/`, `Vic/` or `data/` are relative to the repository root; other paths are relative to `RZ/`. Commands are run from the repository root.

## 30-second version

> We own the RQ1 analysis for Superset and Spark: for each Python test file and the module it tests, which one first appeared in Git history? Before the Antigravity quota ran out, the code and the full run were already done. After taking over, I confirmed the full run succeeded (1,900 test files, all matched pairs traced), all 8 unit tests passed, and organised the result tables, reproducibility notes and AI-use record under `RZ/`. The code is now on the `RZ-mined` branch and committed; `main` is kept for the future PR.

---

## 1. What exactly are we studying?

In one sentence: **For a test file and the module it tests, which one was created first in Git?**

Three main outcomes:

- **Before**: the test file appears first, the module later
- **Same**: the same commit adds both
- **After**: the module appears first, the test later

There are also:

- **Unclear**: the two commits are on parallel branches; neither is an ancestor of the other
- **History unresolved**: Git history has no reliable "first appearance", for example due to renames, merges, or delete-and-recreate

**Important**: this only reflects when a file first appeared in Git. It does not mean "the developer wrote the test before the code", and it does not mean the test was ever executed. The report must state this limitation clearly.

---

## 2. What agy did before stopping

Four parts:

1. **Scope**
   - Superset: 1,065 unit tests, 1,085 production modules
   - Spark: 835 tests, 324 modules
   - Excluded migrations, examples, integration tests, Spark testing helpers, etc.

2. **Pairing code**
   - Filename rules: `same_name`, `name_as_path`, `drop_last_word`
   - **AST rule**: read the `import` statements in the test code to determine which module it actually imports, instead of guessing from the filename
   - Handle a test that imports multiple modules (match when unique; otherwise mark `Ambiguous` rather than guessing)
   - **Filename vs AST cross-validation**: record both methods side by side and compare them

3. **Top-20 pilot, then the full run**
   - During the pilot, manual review found a cross-package false match: `test_connect_basic.py` was linked by the filename rule to the unrelated `errors/exceptions/connect.py`
   - Tightened the rule to require mirrored-directory alignment and added a regression test
   - Then the full run: **1,900 records** (1,065 + 835), all matched pairs traced

4. **First documentation draft**
   - `SUMMARY.md`, `VALIDATION.md`, `README.md`
   - Then the Antigravity quota ran out, leaving an uncommitted state

---

## 3. What I confirmed after taking over

- Full run: **exit 0, 6m22s**, Superset `834/834`, Spark `347/347` all traced
- Unit tests: **all 8 passed** (re-run during the handover)
- Each of the three CSVs has **1,900 rows**; recomputed by repository/status/rule/timing and matches `SUMMARY.md`
- PII scan: no contributor names, emails or handles
- Added deliverables:
  - `REPORT_MATERIAL.md`: facts and tables only, for the group report
  - `AI_USAGE.md`: RZ's own AI-use disclosure, including the quota exhaustion and migration to an open-source model
  - `RUN_LOG.md`: raw output of the full run and unit tests
  - Updated `README.md` and `VALIDATION.md` with reproducibility commands, versions and verification results
- Committed on `RZ-mined` (core commit `5b0f2ce`); `main` is kept for the future PR.

---

## 4. How to read the results (key numbers)

| Repository | Matched | Before | Same | After | Unclear | History unresolved |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Superset | 834/1,065 (78.3%) | 6 (0.8%) | 311 (39.5%) | 471 (59.8%) | 0 | 46 |
| Spark | 347/835 (41.6%) | 4 (1.4%) | 45 (15.2%) | 247 (83.4%) | 0 | 51 |

How to present it:

- **Among decidable pairs, After is the majority**: the module existed first, and the test was added later.
- **Before is rare**: Superset 0.8%, Spark 1.4%.
- **Same is common but needs careful interpretation**: both repositories use squash merges, so multiple commits in one PR are squashed into one; whether the test or the code came first inside the PR looks like Same in `master` history.
- **Unclear is 0 in both**: this data contains no case where two parallel branches are incomparable.

### Three caveats to flag to the group

1. **Before cannot be taken directly as evidence of test-first development**
   I manually inspected all 10 Before cases:
   - some are filename false matches (for example, the same filename in different subpackages)
   - some are "an old test file later imported a new module", not "the test was written before the module"
   So the meaning of Before must be checked case by case.

2. **Filename matching is unreliable; AST helps**
   - Filename-only coverage: Superset 55.1%, Spark 14.5%
   - With AST: Superset 78.3%, Spark 41.6%
   - Among filename-matched cases, the AST conflict rate is Superset 11.1%, Spark 32.2%
   - So "filename only" produces false matches; AST rescues some and flags suspicious ones

3. **The current hybrid is "filename first, AST fills the gaps"**
   So AST's Conflict cases are not automatically corrected; they are recorded in `cross_validation.csv` for manual review. This is a method choice to discuss tomorrow.

Also, Spark's low match rate is largely because many Connect tests inherit from `*TestsMixin` base test classes rather than directly importing production modules; static AST cannot see that indirect relationship.

---

## 5. Where the deliverables are

- Report material: `REPORT_MATERIAL.md`
- Results directory: `results/rq1-ast-full/apache-superset-and-apache-spark/`
  - `SUMMARY.md`, `VALIDATION.md`, `RUN_LOG.md`
  - `links.csv`, `pairs.csv`, `cross_validation.csv`
  - `pairing.png`, `timing.png`
- AI-use record: `AI_USAGE.md` (RZ's part)
- Reproducibility notes: `README.md`

---

## 6. Points to discuss tomorrow

1. For the final results, use **filename-first** or **AST-first**? Conflicts are currently only recorded, not corrected.
2. Should false matches in Before be cleaned manually, or kept and explained in the report?
3. Same is inflated by squash merges. Should we use GitHub PR refs, like Vic's PyIceberg analysis, to see the real order inside a PR?
4. Should Superset's examples / superset-core be included? They are excluded now; the report must state the scope clearly.
5. How should we present the results together with Airflow, Beam and PyIceberg?
6. When should we push / open a PR for `RZ-mined`? `main` is kept ready.

---

## 7. One-sentence sharing script

> "The full mining run for Superset and Spark is complete and verified: 1,900 test files, 78.3% matched in Superset and 41.6% in Spark. Among decidable pairs, After dominates; Before is rare; Same is inflated by squash merges and must be interpreted carefully. Filename matching has clear false positives, and AST cross-validation improves coverage and flags suspicious cases. Code and results are on the `RZ-mined` branch, with documentation and reproducibility notes completed."

---

## 8. Cross-check rerun (Wilson / Vic)

Using the same locked `uv` environment and the same pinned commits, I re-ran the results already stored in the repository:

| Owner | Repository | Rerun | Difference from the stored results |
| --- | --- | --- | --- |
| Wilson | Apache Airflow + Apache Beam | exit `0`; 820 records; Airflow `302/302`, Beam `308/308` all traced | `links.csv`, `pairs.csv`, `SUMMARY.md` **identical**; only `pairing.png` / `timing.png` pixels differ due to the plotting environment/font rendering; chart titles, labels, palette and underlying data are unchanged |
| Vic | PyIceberg @ `c7f78348` | exit `0`; 76 pairs; 18 PR internal orders | `links.csv`, `history.csv`, `commits.csv`, `pairs.csv` **row-for-row identical**; `repo_info.csv` is also identical when recomputed with git |
| Vic (trial) | Airflow @ `3d1c114` | Link step only | 462 `links.csv` rows **identical** (using the default `test_*.py` pattern). Full history/pairs were not re-run: this trial has no README/SUMMARY and would need a full Airflow clone plus a rename scan over 43k commits; it can be run separately if the group needs it |

Rerun commands:

```bash
# Wilson
uv run --locked python -m COMMON.wilson.rq1_pilot --repo apache-airflow --repo apache-beam

# Vic PyIceberg
uv run --locked python Vic/scripts/mine.py \
  --repo data/apache-iceberg-python/upstream.git \
  --src pyiceberg --tests tests --pattern 'test_*.py' '*_test.py' \
  --exclude tests/integration tests/benchmark tests/notebooks \
  --copied-until b44b00a9 --pr-order
```

Conclusion: **Wilson's and Vic's main results are reproducible in the current environment; there is no difference in the data results.** The Airflow/Beam/Iceberg upstream clones were used only for the rerun, are excluded by `.gitignore`, and will not be committed.

---

## 9. How out-of-scope tests are excluded (Superset / Spark)

This is not a post-run filter. The index is built with path-level rules in `COMMON/repo_scope.py` (`RepoScope`). `RZ/scripts/rq1_ast.py` calls `scope.test_stem()` / `scope.is_production_module()` in `_index_python_files()` to classify each path as a test or a production module; paths that fit neither are never paired.

### 9.1 Three filtering layers

1. **Scan only the configured roots**
   - Superset: `test_roots=("tests/unit_tests/",)`, `module_roots=("superset/",)`
   - Spark: `test_roots=("python/pyspark/",)`, `module_roots=("python/pyspark/",)`, plus `require_test_dir_marker=True` and `test_dir_markers=frozenset({"tests"})`, so a test path must contain a `tests` directory
   - Therefore `tests/integration_tests/`, `tests/testcontainers/`, `dev/prmerge/tests/`, `examples/`, etc. are never inside the roots

2. **Prefix exclusions + directory-name exclusions**
   - `RepoScope.is_excluded()` checks both `excluded_prefixes` and `DEFAULT_EXCLUDED_DIRS`; it looks at directory segments, not filenames
   - Superset excludes `superset/migrations/` and `tests/unit_tests/migrations/`
   - Spark excludes `python/pyspark/testing/` (including `testing/tests/`)
   - `DEFAULT_EXCLUDED_DIRS` includes docs, example(s), fixture(s), integration(_tests), test_data/testdata, testcontainers, example_data, e2e_extensions, mypy_fixtures, etc.

3. **Naming rules + test/production separation**
   - Superset: `test_*.py`, `*_test.py`, `*_tests.py`
   - Spark: only `test_*.py`
   - `test_stem()` returns `None` for `__init__.py`, `conftest.py` and non-test names
   - `is_production_module()` excludes files inside test directories; production files such as `superset/cli/test_db.py` are therefore not mistaken for tests

### 9.2 Why examples are excluded too

- Superset: 3 tests in `tests/unit_tests/examples/` + 8 modules in `superset/examples/` → candidate counts 1,068/1,093 become the final **1,065/1,085**
- Spark: 8 tests in `python/pyspark/testing/tests/` → 843 `test_*.py` files become the final **835**
- This is not a contradiction: `ANALYSIS.md` reports candidate counts, while `RZ/README.md` reports the final scope

### 9.3 The AST stage also loads only in-scope sources

`archive_roots`:

- Superset: `("superset", "tests/unit_tests")`
- Spark: `("python/pyspark",)`

So excluded directories are not even parsed for AST, which avoids test-helper contamination.

In one sentence: **roots first, prefix/directory exclusions as a safety net, naming rules for classification, and a separate production-module pool.** This is a pure path-based rule and does not depend on running tests; the cost is that a test placed outside the agreed directories would be missed. This is recorded as a limitation in `ANALYSIS.md` / `VALIDATION.md`.
