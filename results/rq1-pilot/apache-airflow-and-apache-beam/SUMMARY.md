# RQ1 pilot summary

The pilot ranks Python test files at each pinned snapshot by the number of non-merge commits that changed their current pathname. It describes this ranked sample of tests present at the snapshot.

## Snapshots

| Repository | Pinned snapshot |
| --- | --- |
| apache-airflow | `3d1c11431dd33273b5971e257d51225fd2dbf4f2` |
| apache-beam | `dfa76d747fa258ed4b343b3630007be32cb768e0` |

## Pairing coverage

Each pairing status uses the number of selected test files as its denominator. The unresolved history column uses the number of matched test files.

| Repository | Selected tests | Matched | Unmatched | Ambiguous | Matched with unresolved history |
| --- | ---: | ---: | ---: | ---: | ---: |
| apache-airflow | 20 | 15/20 (75.0%) | 4/20 (20.0%) | 1/20 (5.0%) | 2/15 (13.3%) |
| apache-beam | 20 | 19/20 (95.0%) | 1/20 (5.0%) | 0/20 (0.0%) | 3/19 (15.8%) |

## Relative timing

Each percentage uses the matched pairs with two confirmed addition commits. Unclear means the two commits are on incomparable lines of ancestry.

| Repository | Known origins | Before | Same | After | Unclear |
| --- | ---: | ---: | ---: | ---: | ---: |
| apache-airflow | 13 | 0/13 (0.0%) | 13/13 (100.0%) | 0/13 (0.0%) | 0/13 (0.0%) |
| apache-beam | 16 | 1/16 (6.2%) | 13/16 (81.2%) | 2/16 (12.5%) | 0/16 (0.0%) |

The [per-file CSV](pairs.csv) records the pairing rules, addition commits and reasons for unresolved history. The [timing chart](timing.png) uses the same denominators as the relative timing table.
