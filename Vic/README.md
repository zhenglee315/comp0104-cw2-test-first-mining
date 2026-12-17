# Vic · RQ1 mining: 5 Apache Python repositories

`scripts/mine.py` answers RQ1 for one repository: **is each Python test file created before, in the same commit as, or after
the module it tests?** `scripts/analyse.py` adds the runs up per repository and makes the tables and figures.
`scripts/validate.py` samples pairs and checks whether each test imports its module and re-runs the Git commands.

Mined repositories (all at freeze date **16 December 2026**):

| Repository | Clone | HEAD | Commits | Merges | Test files | Pairs |
|---|---|---|---|---|---|---|
| PyIceberg | `iceberg-python` | `41b37e9f` | 3,480 | 0 | 92 | 78 |
| Airflow | `airflow` | `97004ce7` | 44,093 | 1,116 | 2,057 | 1,850 |
| Superset | `superset` | `a7cfda2e` | 25,418 | 204 | 1,174 | 739 |
| Burr | `burr` | `d24be40a` | 1,066 | 8 | 42 | 25 |
| libcloud | `libcloud` | `590aaf2b` | 10,704 | 1,333 | 136 | 131 |

```
Vic/
├── README.md
├── scripts/
│   ├── mine.py          one run = one repository (or one test group): steps 1-7 below, writes 4 CSVs
│   ├── analyse.py       all runs -> summary table, stage counts, left-out list, figures
│   └── validate.py      sample pairs, check linking + labelling
├── data/
│   ├── repo_info.csv                       HEAD, commit and merge counts per clone
│   ├── pyiceberg_{links,history,commits,pairs}.csv
│   ├── airflow_{core,task_sdk,ctl,providers}_{links,history,commits,pairs}.csv
│   ├── superset_{unit,core}_{links,history,commits,pairs}.csv
│   ├── burr_{links,history,commits,pairs}.csv
│   ├── libcloud_{links,history,commits,pairs}.csv
│   ├── summary_by_repo.csv                 one row per repository (numbers for the results table)
│   ├── stage_counts.csv                    files kept / left out at every step, with the flag that marks them
│   └── filtered_out.csv                    every file of the test folders that is not in a pair, with its flag
├── figures/             (png + pdf)
│   ├── rq1_linking      test files linked by name / by code / not linked
│   ├── rq1_order        test-module pairs: before / same / after
│   ├── rq1_order_pr     main-branch order vs order with the PR detail
│   └── stage_counts     the method as a flow diagram with the counts and flags of every step
└── results/             earlier runs (6-7 Dec: PyIceberg before step 3.2, Airflow core trial); kept because
                         MATCH.md links to them. Current numbers are in data/.
```

## Results (16 December 2026)

| Repository | Test files | Linked (pairs) | before | same | after | with PR detail: before / same / after |
|---|---|---|---|---|---|---|
| PyIceberg | 92 | 78 | 1 (1%) | 50 (64%) | 27 (35%) | 1 / 47 / 30 |
| Airflow | 2,057 | 1,850 | 277 (15%) | 1,199 (65%) | 374 (20%) | 286 / 984 / 580 |
| Superset | 1,174 | 739 | 6 (1%) | 333 (45%) | 400 (54%) | 10 / 271 / 458 |
| Burr | 42 | 25 | 0 (0%) | 13 (52%) | 12 (48%) | 0 / 13 / 12 |
| libcloud | 136 | 131 | 3 (2%) | 70 (53%) | 56 (43%) | 3 / 70 / 56 (+1 unclear, 1 missing) |

Read with care:
- PyIceberg: 50 of 78 pairs are in history copied from the old apache/iceberg monorepo (`transplant`); without them 1 / 18 / 9.
- Airflow `before`: 203 of 277 have a moved-code hint. Most are the 2020 provider moves (AIP-21): the old module stayed as a
  deprecation stub, so Git sees the provider module as a new file while the moved test keeps its old birth → a fake `before`.
- Superset: 435 test files (37%) could not be linked. The highest "after" share (54%) among the five repos.
- Burr and libcloud: most `same` pairs could not be checked inside the PR (`no_pr`), because commits lack `(#N)` references.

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
git clone --single-branch --branch master --no-tags https://github.com/apache/superset.git repos/superset
git clone https://github.com/apache/burr.git repos/burr
git clone https://github.com/apache/libcloud.git repos/libcloud
# Check out our freeze-date HEADs to get exactly our numbers:
git -C repos/iceberg-python checkout 41b37e9f
git -C repos/airflow checkout 97004ce7
git -C repos/superset checkout a7cfda2e
git -C repos/burr checkout d24be40a
git -C repos/libcloud checkout 590aaf2b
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
run ctl      --src airflow-ctl/src  --tests airflow-ctl/tests
run task_sdk --src task-sdk/src/airflow/sdk  --tests task-sdk/tests
run core     --src airflow-core/src  --tests airflow-core/tests/unit \
  --exclude airflow-core/tests/unit/_internals airflow-core/tests/unit/dags \
            airflow-core/tests/unit/dags_corrupted airflow-core/tests/unit/dags_with_system_exit
run providers --src providers  --tests providers \
  --exclude 'providers/*/tests/system' 'providers/*/*/tests/system' \
            'providers/*/tests/integration' 'providers/*/*/tests/integration'
cd ../..
```

**Superset**, two groups (CI: `superset-python-unittest.yml`). `--pattern` adds `*_tests.py` (Superset's pytest `python_files`).

```bash
python3 Vic/scripts/mine.py --repo repos/superset --src superset --tests tests/unit_tests \
  --pattern 'test_*.py' '*_test.py' '*_tests.py' \
  --links-out Vic/data/superset_unit_links.csv --history-out Vic/data/superset_unit_history.csv \
  --commits-out Vic/data/superset_unit_commits.csv --pairs-out Vic/data/superset_unit_pairs.csv \
  --pr-order

python3 Vic/scripts/mine.py --repo repos/superset --src superset-core/src --tests superset-core/tests \
  --pattern 'test_*.py' '*_test.py' '*_tests.py' \
  --links-out Vic/data/superset_core_links.csv --history-out Vic/data/superset_core_history.csv \
  --commits-out Vic/data/superset_core_commits.csv --pairs-out Vic/data/superset_core_pairs.csv \
  --pr-order
```

**Burr** (CI: `python-package.yml`):

```bash
python3 Vic/scripts/mine.py --repo repos/burr --src burr --tests tests \
  --exclude tests/integrations/persisters tests/integrations/test_bip0042_bedrock.py \
  --links-out Vic/data/burr_links.csv --history-out Vic/data/burr_history.csv \
  --commits-out Vic/data/burr_commits.csv --pairs-out Vic/data/burr_pairs.csv \
  --pr-order
```

**libcloud** (pyproject `testpaths`; tox):

```bash
python3 Vic/scripts/mine.py --repo repos/libcloud --src libcloud --tests libcloud/test \
  --exclude libcloud/test/benchmarks \
  --links-out Vic/data/libcloud_links.csv --history-out Vic/data/libcloud_history.csv \
  --commits-out Vic/data/libcloud_commits.csv --pairs-out Vic/data/libcloud_pairs.csv \
  --pr-order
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
| `--coverage` | pytest-cov JSON with per-test contexts: step 3.2 first picks the module the test runs most (not used) |
| `--fallback` | after 3.2 finds no similar name: `unmatched` (default) or `most_called` |
| `--rename-threshold` | min % of content kept to count as a rename, default 50 (Git's default) |
| `--copied-until` | last commit of copied (transplanted) history; PyIceberg: `b44b00a9` |
| `--pr-order` | step 7: order inside the squashed PR (fetches `refs/pull/<N>/head` as `refs/pr/<N>`) |
| `--pr-remote` | where to fetch PR copies from, default `origin` |
| `--links-out`, `--history-out`, `--commits-out`, `--pairs-out` | where to save each CSV |

After `--pr-order` the clone holds `refs/pr/*` labels: count commits with `git rev-list --count HEAD`, **never `--all`**.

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
