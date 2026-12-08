# RQ1 full-run and unit-test log

Recorded evidence for the reported Superset and Spark run. Paths are repository-relative.

## Full mining run

- Command: `uv run --locked python -m RZ.scripts.rq1_ast --repo apache-superset --repo apache-spark`
- Recorded window: 2026-12-07 23:27:20–23:35:08 UTC
- Exit status: `0`
- Duration: 6m22s
- Output directory: `RZ/results/rq1-ast-full/apache-superset-and-apache-spark/`

Raw output:

```text
apache-spark: scoped 835 tests and 324 production modules (AST loaded 1,298 .py blobs, 0 syntax errors).
apache-superset: scoped 1,065 tests and 1,085 production modules (AST loaded 3,020 .py blobs, 0 syntax errors).
apache-superset: paired 834 of 1,065 tests at 4669e2767ebc (42 unmatched, 189 ambiguous).
apache-spark: paired 347 of 835 tests at 4d0c91cb9a53 (350 unmatched, 138 ambiguous).
apache-superset: traced 1/834 matched pairs.
apache-spark: traced 1/347 matched pairs.
apache-spark: traced 25/347 matched pairs.
apache-superset: traced 25/834 matched pairs.
apache-spark: traced 50/347 matched pairs.
apache-superset: traced 50/834 matched pairs.
apache-spark: traced 75/347 matched pairs.
apache-spark: traced 100/347 matched pairs.
apache-spark: traced 125/347 matched pairs.
apache-spark: traced 150/347 matched pairs.
apache-spark: traced 175/347 matched pairs.
apache-superset: traced 75/834 matched pairs.
apache-spark: traced 200/347 matched pairs.
apache-spark: traced 225/347 matched pairs.
apache-superset: traced 100/834 matched pairs.
apache-spark: traced 250/347 matched pairs.
apache-superset: traced 125/834 matched pairs.
apache-spark: traced 275/347 matched pairs.
apache-spark: traced 300/347 matched pairs.
apache-superset: traced 150/834 matched pairs.
apache-spark: traced 325/347 matched pairs.
apache-spark: traced 347/347 matched pairs.
apache-superset: traced 175/834 matched pairs.
apache-superset: traced 200/834 matched pairs.
apache-superset: traced 225/834 matched pairs.
apache-superset: traced 250/834 matched pairs.
apache-superset: traced 275/834 matched pairs.
apache-superset: traced 300/834 matched pairs.
apache-superset: traced 325/834 matched pairs.
apache-superset: traced 350/834 matched pairs.
apache-superset: traced 375/834 matched pairs.
apache-superset: traced 400/834 matched pairs.
apache-superset: traced 425/834 matched pairs.
apache-superset: traced 450/834 matched pairs.
apache-superset: traced 475/834 matched pairs.
apache-superset: traced 500/834 matched pairs.
apache-superset: traced 525/834 matched pairs.
apache-superset: traced 550/834 matched pairs.
apache-superset: traced 575/834 matched pairs.
apache-superset: traced 600/834 matched pairs.
apache-superset: traced 625/834 matched pairs.
apache-superset: traced 650/834 matched pairs.
apache-superset: traced 675/834 matched pairs.
apache-superset: traced 700/834 matched pairs.
apache-superset: traced 725/834 matched pairs.
apache-superset: traced 750/834 matched pairs.
apache-superset: traced 775/834 matched pairs.
apache-superset: traced 800/834 matched pairs.
apache-superset: traced 825/834 matched pairs.
apache-superset: traced 834/834 matched pairs.
Saved 1,900 test-file records and AST reports to RZ/results/rq1-ast-full/apache-superset-and-apache-spark.
```

## Unit tests

- Command: `uv run --locked python -m unittest discover -s RZ/tests -v`
- Recorded before the full run on 2026-12-07; re-run during the 2026-12-08 handover.
- Result: `Ran 8 tests` → `OK`

Raw output from the handover re-run:

```text
test_cross_validation_detects_conflict_and_rescue (test_ast_linker.ASTLinkerTests.test_cross_validation_detects_conflict_and_rescue) ... ok
test_drop_last_word_in_ast_requires_mirrored_directory (test_ast_linker.ASTLinkerTests.test_drop_last_word_in_ast_requires_mirrored_directory) ... ok
test_filters_stdlib_third_party_and_test_helpers (test_ast_linker.ASTLinkerTests.test_filters_stdlib_third_party_and_test_helpers) ... ok
test_relative_import_and_1_to_many_disambiguation_and_ambiguity (test_ast_linker.ASTLinkerTests.test_relative_import_and_1_to_many_disambiguation_and_ambiguity) ... ok
test_resolves_init_reexports_and_star_exports (test_ast_linker.ASTLinkerTests.test_resolves_init_reexports_and_star_exports) ... ok
test_resolves_package_alias_attribute_access (test_ast_linker.ASTLinkerTests.test_resolves_package_alias_attribute_access) ... ok
test_spark_scope_excludes_testing_helpers_and_dev_tests (test_ast_linker.RepoScopeTests.test_spark_scope_excludes_testing_helpers_and_dev_tests) ... ok
test_superset_scope_excludes_migrations_and_prod_test_commands (test_ast_linker.RepoScopeTests.test_superset_scope_excludes_migrations_and_prod_test_commands) ... ok
----------------------------------------------------------------------
Ran 8 tests in 0.008s

OK
```

## Output inventory

| File | Rows / content |
| --- | ---: |
| `links.csv` | 1,900 data rows |
| `pairs.csv` | 1,900 data rows |
| `cross_validation.csv` | 1,900 data rows |
| `SUMMARY.md` | Pairing, rule, timing and cross-validation tables |
| `VALIDATION.md` | Scope, spot checks, reliability notes and run verification |
| `pairing.png` | Pairing chart |
| `timing.png` | Timing chart |
