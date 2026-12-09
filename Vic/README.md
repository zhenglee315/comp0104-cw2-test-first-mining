# Vic · RQ1 mining: PyIceberg and Airflow

`scripts/mine.py` answers RQ1 for one repository: **is each Python test file created before, in the same commit as, or after
the module it tests?** `scripts/analyse.py` adds the runs up per repository and makes the tables and figures.
Mined so far: Apache PyIceberg (HEAD `c7f78348`) and Apache Airflow (HEAD `3d1c1143`, its four Breeze unit-test groups).

```
Vic/
├── README.md
├── scripts/
│   ├── mine.py          one run = one repository (or one test group): steps 1-7 below, writes 4 CSVs
│   └── analyse.py       all runs -> summary table, stage counts, left-out list, figures
├── data/
│   ├── repo_info.csv                       HEAD, commit and merge counts per clone
│   ├── pyiceberg_{links,history,commits,pairs}.csv
│   ├── airflow_{core,task_sdk,ctl,providers}_{links,history,commits,pairs}.csv
│   ├── summary_by_repo.csv                 one row per repository (numbers for the results table)
│   ├── stage_counts.csv                    files kept / left out at every step, with the flag that marks them
│   └── filtered_out.csv                    every file of the test folders that is not in a pair, with its flag
├── figures/             (png + pdf)
    ├── rq1_linking      test files linked by name / by code / not linked
    ├── rq1_order        test-module pairs: before / same / after
    ├── rq1_order_pr     main-branch order vs order with the PR detail
    └── stage_counts     the method as a flow diagram with the counts and flags of every step
└── results/             earlier runs (6-7 Dec: PyIceberg before step 3.2, Airflow core trial); kept because
                         MATCH.md links to them. Current numbers are in data/.
```

## Results so far

| Repository | Test files | Linked (pairs) | before | same | after | with PR detail: before / same / after |
|---|---|---|---|---|---|---|
| PyIceberg | 90 | 77 | 1 (1%) | 51 (66%) | 25 (32%) | 1 / 48 / 28 |
| Airflow | 1,987 | 1,864 | 269 (14%) | 1,214 (65%) | 381 (20%) | 278 / 1,001 / 585 |

Read with care:
- PyIceberg: 50 of 77 pairs are in history copied from the old apache/iceberg monorepo (`transplant`); without them 1 / 19 / 7.
- Airflow `before`: 190 of 269 have a moved-code hint. Most are the 2020 provider moves (AIP-21): the old module stayed as a
  deprecation stub, so Git sees the provider module as a new file while the moved test keeps its old birth → a fake `before`.
  Option for the group: copy detection (`git log -C`).
- 62 links made by reading the code (step 3.2) and 124 linked tests that do not import their module need a hand check.

## The method (group design) and where it is in mine.py

| Design step | What | mine.py |
|---|---|---|
| 1 | Test folders = where the project's own test command looks (Makefile, own tool such as Breeze, pytest settings, CI), minus integration / system / benchmark tests | by hand: `--src --tests --exclude` |
| 2 | Test files = names like the project's pytest `python_files` (default `test_*.py`, `*_test.py`) | step 1 (`--pattern`) |
| 3.1 | Link each test to ONE module by file name: `same_name` → `test_init` → `name_as_path` → `drop_last_word` (only if the test imports that module) | step 2a |
| 3.2 | Tests 3.1 cannot link: Tree-sitter reads the imports and calls → remove helpers (imported by > 10% of all tests) → pytest coverage if given (`--coverage`) → most similar name (difflib ratio ≥ 0.6) → else **unmatched** (or `ambiguous` if 3.1 found several modules) | step 2b |
| 4 | First commit of each file, following renames (`git log -M50%`); details with PyDriller | steps 3-4 |
| 5 | Order by commit ancestry (`git merge-base --is-ancestor`, not dates); for `same` pairs: order inside the squashed PR | steps 5-7 |

Step 5 labels: same hash → `same`; test commit is an ancestor of module commit → `before` (test first);
module commit is an ancestor of test commit → `after`; neither → `unclear` (only possible with merges).

## Run it

Python 3.12; run from the team repository root. `uv sync --locked` installs everything (PyDriller, Tree-sitter with
`tree-sitter-python`, matplotlib). Use **full** clones (never `--depth` / `--shallow-since`).

```bash
uv sync --locked && source .venv/bin/activate
git clone https://github.com/apache/iceberg-python.git repos/iceberg-python
git clone --single-branch --branch main --no-tags https://github.com/apache/airflow.git repos/airflow
git -C repos/iceberg-python checkout c7f78348      # our HEADs, to get exactly our numbers
git -C repos/airflow checkout 3d1c1143
```

**PyIceberg** (about 10 s):

```bash
python3 Vic/scripts/mine.py --repo repos/iceberg-python --src pyiceberg --tests tests \
  --exclude tests/integration tests/benchmark tests/notebooks \
  --links-out Vic/data/pyiceberg_links.csv --history-out Vic/data/pyiceberg_history.csv \
  --commits-out Vic/data/pyiceberg_commits.csv --pairs-out Vic/data/pyiceberg_pairs.csv \
  --copied-until b44b00a9 --pr-order
```

**Airflow**, one run per Breeze unit-test group (`dev/breeze/.../run_tests.py`, `TEST_GROUP_TO_TEST_FOLDERS`), run from
**inside** the clone so the shell expands the `providers/*` globs. `--same-package`: a test links only to modules of its own
provider / package. `--pattern 'test_*.py'` = Airflow's pytest `python_files` (its `example_*.py` are system tests).

```bash
cd repos/airflow
M=../../Vic/scripts/mine.py; D=../../Vic/data
out() { echo --links-out $D/airflow_$1_links.csv --history-out $D/airflow_$1_history.csv \
             --commits-out $D/airflow_$1_commits.csv --pairs-out $D/airflow_$1_pairs.csv; }
run() { g=$1; shift; python3 $M --repo . --pattern 'test_*.py' --same-package --pr-order "$@" $(out $g); }
run ctl      --src airflow-ctl/src/airflowctl  --tests airflow-ctl/tests/airflow_ctl
run task_sdk --src task-sdk/src/airflow/sdk    --tests task-sdk/tests/task_sdk
run core     --src airflow-core/src/airflow    --tests airflow-core/tests/unit \
  --exclude airflow-core/tests/unit/_internals airflow-core/tests/unit/dags \
            airflow-core/tests/unit/dags_corrupted airflow-core/tests/unit/dags_with_system_exit
run providers --src providers/*/src/airflow/providers providers/*/*/src/airflow/providers \
  --tests providers/*/tests/unit providers/*/*/tests/unit
cd ../..
```

**Tables and figures** (needs the clones for the step 1-2 counts; without them it writes only the summary and the bar charts):

```bash
python3 Vic/scripts/analyse.py --data Vic/data --figures Vic/figures --repos repos
```

`repo_info.csv` must hold one row per clone (`repo` = clone folder name, `head`): the stage counts list the files of that commit.
To add a repository: add it to `REPOS` (output names) and `STEP1` (test folders, skipped folders, patterns) in `analyse.py`.

### mine.py options

| Option | Meaning |
|---|---|
| `--repo` | path to the clone (normal or bare) |
| `--src`, `--tests` | source and test folder(s) |
| `--pattern` | test file name patterns, default `test_*.py *_test.py` (pytest's default) |
| `--exclude` | folders to leave out (integration, benchmark, fixtures ...) |
| `--same-package` | link a test only to modules of its own package (folders above the first `src/` or `tests/`) |
| `--helper-share` | a module imported by more than this share of all test files is a helper, default 0.10 |
| `--name-cutoff` | step 3.2 name similarity needed to link, default 0.6 |
| `--coverage` | pytest-cov JSON with per-test contexts: step 3.2 first picks the module the test runs most (not used yet) |
| `--fallback` | after 3.2 finds no similar name: `unmatched` (default) or `most_called` |
| `--rename-threshold` | min % of content kept to count as a rename, default 50 (Git's default) |
| `--copied-until` | last commit of copied (transplanted) history; PyIceberg: `b44b00a9` |
| `--pr-order` | step 7: order inside the squashed PR (fetches `refs/pull/<N>/head` as `refs/pr/<N>`) |
| `--pr-remote` | where to fetch PR copies from, default `origin` |
| `--links-out`, `--history-out`, `--commits-out`, `--pairs-out` | where to save each CSV |

After `--pr-order` the clone holds `refs/pr/*` labels: count commits with `git rev-list --count HEAD`, **never `--all`**.

## Flags: what is left out, and why

Every file in the test folders is either in a pair or in `data/filtered_out.csv`
(PyIceberg 138 = 77 + 61; Airflow 4,312 = 1,864 + 2,448). `analyse.py` checks this on every run.

| Step | Flag | Meaning | PyIceberg | Airflow |
|---|---|---|---|---|
| 1 | `not_python` | not a Python file (test data) | 14 | 235 |
| 1 | `skipped_folder` | in a folder the unit tests skip (detail: integration, benchmark, notebooks, system, test DAGs) | 29 | 1,057 |
| 2 | `init_file` | `__init__.py` | 0 | 841 |
| 2 | `conftest` | `conftest.py` | 1 | 143 |
| 2 | `not_test_name` | other file not named like a test (helpers, mocks) | 4 | 49 |
| 3.2 | `only_helpers` | imports only helper modules | 2 | 16 |
| 3.2 | `imports_none` | imports no module it can link to | 0 | 33 |
| 3.2 | `no_similar_name` | best name similarity < 0.6 | 11 | 74 |

For step 3.2 rows the detail column also gives `link_status` (`unmatched` / `ambiguous`), why step 3.1 passed the test on
(`no_name_rule`, `several_fit`, `not_imported`) and the best candidate. `stage_counts.csv` has every count with a `flag`
column: a flag above, or `<column>=<value>` of a mine.py CSV (e.g. `link_rule=similar_name`, `pr_order=not_found`).

## Moved-code hints (step 6)

A file can look new when its code was only moved into it from another file (e.g. `deletion_vector.py` cut out of `puffin.py`
in `01a86f98`, so its test looks older: a fake `before`). These columns point to pairs to **check by hand**; they never change a label.

| Column | True when, in the birth commit of the module / test … |
|---|---|
| `module_keyword_hint`, `test_keyword_hint` | the message contains move, split, extract, refactor, break down, rename or consolidat… |
| `module_lines_hint`, `test_lines_hint` | another `.py` file in the source / test folders lost ≥ 30% of the new file's lines (and ≥ 10 lines) |
| `module_lines_from`, `test_lines_from` | which files lost lines |

## Order inside the PR (step 7)

Squash merges turn all commits of a PR into one commit on `main`, so a test and module written in the same PR always look `same`.
For each `same` pair outside copied history: PR number = the `(#N)` at the end of the message → fetch `refs/pull/<N>/head` →
walk the PR's own commits oldest first (following renames) → `pr_order` = `before` / `same` / `after` by ancestry.
Other values: `no_pr` (no `(#N)`), `no_ref` (fetch failed), `not_found` (file not added in the PR's commits).
Limits: GitHub keeps only the PR's last push, and commits are still snapshots.

## CSV columns

| File | One row per | Columns |
|---|---|---|
| `*_links.csv` | test file | `test_path, module_path, link_status, link_rule, module_kind, imports_module, candidates, link_note` |
| `*_history.csv` | linked file | `path, role, first_add_sha, first_add_author_date, first_add_commit_date, first_path, renames, rename_chain, readded` |
| `*_commits.csv` | birth commit | `sha, author_date, commit_date` (UTC), `files_changed, py_files_changed, lines_added, lines_deleted, merge, parents, message` (first line), `tests_born, modules_born` |
| `*_pairs.csv` | linked pair | `test_path, module_path, link_rule, module_kind, test_sha, module_sha, test_author_date, module_author_date, test_renames, module_renames, order, gap_days, dates_agree, transplant, test_commit_files, module_commit_files, test_first_path, module_first_path` + the 6 hint columns + `pr_number, pr_commits, pr_test_sha, pr_module_sha, pr_order` |

`imports_module` = does the test import its linked module (Tree-sitter). `candidates` = step 3.2 candidates with calls and name
similarity. `link_note` = why a test was not linked by name / not linked at all. `gap_days` = test birth minus module birth
(author dates; > 0 = test later). `dates_agree` = author dates give the same order as ancestry. `transplant` = a birth commit is in copied history.

## Data collected (ethics)

Only commit hashes, dates (UTC), file paths, change counts and the **first line** of commit messages (later lines can contain names,
e.g. `Co-authored-by`). No author names or emails are read into the output.

## Choices the group should agree on

- Copy detection (`git -C`) for the fake `before` from moved code (Airflow providers), or keep renames only and report it.
- Step 3.2: run pytest coverage (`--coverage`)? Require the chosen module to be called at least once? Keep `ambiguous` apart from `unmatched`?
- Rename cut-off (50%), moved-code hint thresholds (30% / 10 lines), helper share (10%), name cut-off (0.6).
- Hand check: all `before`, all 62 code links, a random sample of the rest.
