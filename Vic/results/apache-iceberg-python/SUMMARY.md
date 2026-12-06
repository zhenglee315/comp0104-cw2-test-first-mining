# PyIceberg · RQ1 results (Vic)

| | |
|---|---|
| Repository | https://github.com/apache/iceberg-python, branch `main` |
| HEAD analysed | `c7f78348921410028441d246b044198fc682c805` (2026-12-03T11:43:22Z) |
| History | 3,328 commits, 0 merges (merge commits disabled; squash and rebase allowed, in practice squash: 2,677 of 2,685 native commits end in `(#N)`); 642 commits copied from the apache/iceberg monorepo (`python/` folder), last copied `b44b00a9` |
| Script | [`Vic/scripts/mine.py`](../../scripts/mine.py), command in the [README](../../README.md#run-it) |
| Run | 6 Dec 2026, about 10 seconds |

## Counts

| Step | Result | File |
|---|---|---|
| 1 List | 90 unit-test files, 98 module files (excluded `tests/integration`, `tests/benchmark`, `tests/notebooks`) | — |
| 2 Link | 76 linked (65 `same_name`, 1 `test_init`, 3 `name_as_path`, 7 `drop_last_word`), 14 unmatched | `links.csv` |
| 3 Birth | 148 files (76 tests + 72 modules; 3 modules have several tests); renamed at least once: 4 tests, 27 modules | `history.csv` |
| 4 Details | 80 different birth commits, 1–31 files each (median 5), 0 merges | `commits.csv` |
| 5–6 Order | see below | `pairs.csv` |
| 7 PR order | 18 native `same` pairs, 18 PRs fetched | `pairs.csv` (`pr_*` columns) |

## Order of the 76 pairs

| | before | same | after |
|---|---:|---:|---:|
| All pairs | 1 | 50 (66%) | 25 (33%) |
| Only pairs born after the copy (`transplant` = False, 25 pairs) | 1 | 18 | 6 |

- The only `before` (`test_deletion_vector.py`) is code moved out of `puffin.py` (`01a86f98`); test and code were born together in 2025.
- `after` gaps: median 460 days, min 1.1, max 1,567; 14 of 25 more than a year.
- Dates and ancestry agree for all 76 pairs (straight-line history).
- `same` pairs by birth-commit size: ≤5 files 24, 6–15 files 17, >15 files 9.
- Moved-code hints: 21 pairs have at least one (10 of them `before`/`after`) → to check by hand.

## Inside the squashed PRs (step 7, 18 native `same` pairs)

| | before | same | after |
|---|---:|---:|---:|
| Order of the first commits that add test / module inside the PR | 0 | 15 | 3 |

- PR commits: 1–29 (2 PRs have only 1 commit). Example `same`: PR #2068 (8 commits), both files added in the first commit.
- `after`: #1452 (locations; module started as `io/locations.py`, renamed inside the PR, test added later), #1935, #3968.
- So squash merging does not hide test-first here: even inside the PRs no test file came first.
- The 32 copied `same` pairs are not checked: their PRs are in the old monorepo.

## Not done yet

- Manual check: all `before` pairs, the hinted pairs, and a random sample (link and label correct?).
- The 11 links from `test_init`, `name_as_path` and `drop_last_word` are not hand-checked yet.
