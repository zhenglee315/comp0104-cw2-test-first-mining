# RQ1 analysis summary

The analysis includes every eligible Python test file at each pinned snapshot.

## Snapshots

| Repository | Pinned snapshot |
| --- | --- |
| apache-airflow | `3d1c11431dd33273b5971e257d51225fd2dbf4f2` |
| apache-beam | `dfa76d747fa258ed4b343b3630007be32cb768e0` |

## Pairing coverage

Each pairing status uses the number of selected test files as its denominator. The unresolved history column uses the number of matched test files.

| Repository | Selected tests | Matched | Unmatched | Ambiguous | Matched with unresolved history |
| --- | ---: | ---: | ---: | ---: | ---: |
| apache-airflow | 462 | 302/462 (65.4%) | 128/462 (27.7%) | 32/462 (6.9%) | 20/302 (6.6%) |
| apache-beam | 358 | 308/358 (86.0%) | 49/358 (13.7%) | 1/358 (0.3%) | 14/308 (4.5%) |

## Pairing rule counts

Each test contributes one count. A successful pair is counted under its chosen rule. Unmatched and ambiguous tests are counted under their own statuses.

The CSV's `name_key` is the test filename after removing `test_` or `_test` and the `.py` extension. These rules infer links from names and paths. Review source evidence, especially for `drop_last_word` matches.

- `same_name` looks for a module with the normalized filename.
- `name_as_path` uses underscores in the normalized name to match an actual module path.
- `drop_last_word` tries the name after removing its final underscore-separated word in a corresponding directory.

| Repository | same_name | name_as_path | drop_last_word | Unmatched | Ambiguous |
| --- | ---: | ---: | ---: | ---: | ---: |
| apache-airflow | 286 | 4 | 12 | 128 | 32 |
| apache-beam | 302 | 0 | 6 | 49 | 1 |

## Relative timing

Each percentage uses the matched pairs with two confirmed addition commits. Unclear means the two commits are on incomparable lines of ancestry.

| Repository | Known origins | Before | Same | After | Unclear |
| --- | ---: | ---: | ---: | ---: | ---: |
| apache-airflow | 282 | 3/282 (1.1%) | 182/282 (64.5%) | 97/282 (34.4%) | 0/282 (0.0%) |
| apache-beam | 294 | 7/294 (2.4%) | 230/294 (78.2%) | 57/294 (19.4%) | 0/294 (0.0%) |

The [pairing CSV](links.csv) records each test's normalized name, candidates and outcome. The [pairing chart](pairing.png) shows counts for all selected tests.

The [per-file CSV](pairs.csv) adds the two commit hashes and reasons for unresolved history. The [timing chart](timing.png) uses the same denominators as the relative timing table.
