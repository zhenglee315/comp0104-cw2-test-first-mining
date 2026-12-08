# RQ1 analysis summary

The analysis includes every eligible Python test file at each pinned snapshot.

## Snapshots

| Repository | Pinned snapshot |
| --- | --- |
| apache-superset | `4669e2767ebc2674d7beefd4418c0979521f863a` |
| apache-spark | `4d0c91cb9a53b374432cba3889fda7978c703876` |

## Pairing coverage

Each pairing status uses the number of selected test files as its denominator. The unresolved history column uses the number of matched test files.

| Repository | Selected tests | Matched | Unmatched | Ambiguous | Matched with unresolved history |
| --- | ---: | ---: | ---: | ---: | ---: |
| apache-superset | 1065 | 834/1065 (78.3%) | 42/1065 (3.9%) | 189/1065 (17.7%) | 46/834 (5.5%) |
| apache-spark | 835 | 347/835 (41.6%) | 350/835 (41.9%) | 138/835 (16.5%) | 51/347 (14.7%) |

## Pairing rule counts

Each test contributes one count. A successful pair is counted under its chosen rule. Unmatched and ambiguous tests are counted under their own statuses.

The CSV's `name_key` is the test filename after removing `test_` or `_test` and the `.py` extension. These rules infer links from names and paths. Review source evidence, especially for `drop_last_word` matches.

- `same_name` looks for a module with the normalized filename.
- `name_as_path` uses underscores in the normalized name to match an actual module path.
- `drop_last_word` tries the name after removing its final underscore-separated word in a corresponding directory.

| Repository | same_name | name_as_path | drop_last_word | ast_disambiguated | ast_unique | ast_name_aligned | ast_dominant | Unmatched | Ambiguous |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| apache-superset | 519 | 22 | 46 | 27 | 67 | 0 | 153 | 42 | 189 |
| apache-spark | 98 | 15 | 8 | 5 | 101 | 0 | 120 | 350 | 138 |

## Relative timing

Each percentage uses the matched pairs with two confirmed addition commits. Unclear means the two commits are on incomparable lines of ancestry.

| Repository | Known origins | Before | Same | After | Unclear |
| --- | ---: | ---: | ---: | ---: | ---: |
| apache-superset | 788 | 6/788 (0.8%) | 311/788 (39.5%) | 471/788 (59.8%) | 0/788 (0.0%) |
| apache-spark | 296 | 4/296 (1.4%) | 45/296 (15.2%) | 247/296 (83.4%) | 0/296 (0.0%) |

The [pairing CSV](links.csv) records each test's normalized name, candidates and outcome. The [pairing chart](pairing.png) shows counts for all selected tests.

The [per-file CSV](pairs.csv) adds the two commit hashes and reasons for unresolved history. The [timing chart](timing.png) uses the same denominators as the relative timing table.

## Filename vs. AST cross-validation (`mode=hybrid`)

Each selected test is evaluated independently by filename rules and by static AST import resolution.

| Repository | Total | Agree | AST contains filename | Conflict | AST rescues filename | Filename only | Both unresolved |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| apache-superset | 1065 | 520/1065 (48.8%) | 0/1065 (0.0%) | 65/1065 (6.1%) | 247/1065 (23.2%) | 2/1065 (0.2%) | 231/1065 (21.7%) |
| apache-spark | 835 | 76/835 (9.1%) | 0/835 (0.0%) | 39/835 (4.7%) | 226/835 (27.1%) | 6/835 (0.7%) | 488/835 (58.4%) |

The [cross-validation CSV](cross_validation.csv) records both filename and AST candidates side-by-side for every test.
