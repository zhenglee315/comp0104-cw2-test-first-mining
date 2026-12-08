# RQ1 analysis summary

The analysis includes up to 20 eligible Python test files per repository. It ranks files by the number of non-merge commits that changed their current pathname.

## Snapshots

| Repository | Pinned snapshot |
| --- | --- |
| apache-superset | `4669e2767ebc2674d7beefd4418c0979521f863a` |
| apache-spark | `4d0c91cb9a53b374432cba3889fda7978c703876` |

## Pairing coverage

Each pairing status uses the number of selected test files as its denominator. The unresolved history column uses the number of matched test files.

| Repository | Selected tests | Matched | Unmatched | Ambiguous | Matched with unresolved history |
| --- | ---: | ---: | ---: | ---: | ---: |
| apache-superset | 20 | 19/20 (95.0%) | 0/20 (0.0%) | 1/20 (5.0%) | 2/19 (10.5%) |
| apache-spark | 20 | 16/20 (80.0%) | 0/20 (0.0%) | 4/20 (20.0%) | 3/16 (18.8%) |

## Pairing rule counts

Each test contributes one count. A successful pair is counted under its chosen rule. Unmatched and ambiguous tests are counted under their own statuses.

The CSV's `name_key` is the test filename after removing `test_` or `_test` and the `.py` extension. These rules infer links from names and paths. Review source evidence, especially for `drop_last_word` matches.

- `same_name` looks for a module with the normalized filename.
- `name_as_path` uses underscores in the normalized name to match an actual module path.
- `drop_last_word` tries the name after removing its final underscore-separated word in a corresponding directory.

| Repository | same_name | name_as_path | drop_last_word | ast_disambiguated | ast_unique | ast_name_aligned | ast_dominant | Unmatched | Ambiguous |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| apache-superset | 19 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 |
| apache-spark | 11 | 2 | 0 | 1 | 0 | 0 | 2 | 0 | 4 |

## Relative timing

Each percentage uses the matched pairs with two confirmed addition commits. Unclear means the two commits are on incomparable lines of ancestry.

| Repository | Known origins | Before | Same | After | Unclear |
| --- | ---: | ---: | ---: | ---: | ---: |
| apache-superset | 17 | 0/17 (0.0%) | 4/17 (23.5%) | 13/17 (76.5%) | 0/17 (0.0%) |
| apache-spark | 13 | 1/13 (7.7%) | 3/13 (23.1%) | 9/13 (69.2%) | 0/13 (0.0%) |

The [pairing CSV](links.csv) records each test's normalized name, candidates and outcome. The [pairing chart](pairing.png) shows counts for all selected tests.

The [per-file CSV](pairs.csv) adds the two commit hashes and reasons for unresolved history. The [timing chart](timing.png) uses the same denominators as the relative timing table.

## Filename vs. AST cross-validation (`mode=hybrid`)

Each selected test is evaluated independently by filename rules and by static AST import resolution.

| Repository | Total | Agree | AST contains filename | Conflict | AST rescues filename | Filename only | Both unresolved |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| apache-superset | 20 | 19/20 (95.0%) | 0/20 (0.0%) | 0/20 (0.0%) | 0/20 (0.0%) | 0/20 (0.0%) | 1/20 (5.0%) |
| apache-spark | 20 | 9/20 (45.0%) | 0/20 (0.0%) | 4/20 (20.0%) | 3/20 (15.0%) | 0/20 (0.0%) | 4/20 (20.0%) |

The [cross-validation CSV](cross_validation.csv) records both filename and AST candidates side-by-side for every test.
