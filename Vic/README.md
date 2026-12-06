# Vic · PyIceberg mining (RQ1)

`scripts/mine.py` answers RQ1 for one repository: **is each Python test file created before, in the same commit as, or after the module it tests?**
It was built and checked on Apache PyIceberg; the results are in [`results/apache-iceberg-python/`](results/apache-iceberg-python/SUMMARY.md).

```
Vic/
├── README.md                     this file
├── scripts/
│   └── mine.py                   steps 1–6 below, writes the CSVs
└── results/
    └── apache-iceberg-python/
        ├── SUMMARY.md            headline numbers, exact command, HEAD
        ├── repo_info.csv         HEAD, commit and merge counts
        ├── links.csv             step 2
        ├── history.csv           step 3
        ├── commits.csv           step 4
        └── pairs.csv             steps 5–6 (main result)
```

## What the script does

| Step | What | How | Output |
|---|---|---|---|
| 1 List | Test files and module files in the HEAD commit | `git ls-tree -r --name-only HEAD` (works in normal and bare clones) | printed |
| 2 Link | Each test → the module it tests, by file names only | 4 rules, tried in order (below) | `--links-out` |
| 3 Birth | Commit where each linked file was first added, **following renames** | one `git log --reverse -M50% --name-status` pass over the whole history | `--history-out` |
| 4 Details | Size and message of each birth commit | PyDriller (`Repository(..., only_commits=...)`) | `--commits-out` |
| 5 Order | `same` / `before` / `after` / `unclear` per pair | commit **ancestry**: `git merge-base --is-ancestor` (not dates) | `--pairs-out` |
| 6 Flags | Extra facts per pair (never change the label) | gap in days, dates vs ancestry, copied history, commit size, moved-code hints | extra columns in `--pairs-out` |

Step 5 labels: same hash → `same`; test commit is an ancestor of module commit → `before` (test first);
module commit is an ancestor of test commit → `after`; neither → `unclear` (only possible with merges).

## Run it

Python 3.12 with PyDriller (already in the team `pyproject.toml`). Use a **full** clone (never `--depth` / `--shallow-since`).
Run from the team repository root:

```bash
uv sync --locked
git clone --bare https://github.com/apache/iceberg-python.git data/apache-iceberg-python/upstream.git

uv run --locked python Vic/scripts/mine.py \
  --repo data/apache-iceberg-python/upstream.git \
  --src pyiceberg --tests tests --pattern 'test_*.py' '*_test.py' \
  --exclude tests/integration tests/benchmark tests/notebooks \
  --links-out   Vic/results/apache-iceberg-python/links.csv \
  --history-out Vic/results/apache-iceberg-python/history.csv \
  --commits-out Vic/results/apache-iceberg-python/commits.csv \
  --pairs-out   Vic/results/apache-iceberg-python/pairs.csv \
  --copied-until b44b00a9
```

Takes about 10 seconds on PyIceberg.

- The script analyses whatever **HEAD** is. Our results are for HEAD `c7f78348` (3 Dec 2026). A fresh clone has newer commits,
  so the numbers will differ slightly; to reproduce ours exactly, use a normal clone and `git checkout c7f78348` first.
- Not tested yet on a blobless clone (`--filter=blob:none`): step 3 compares file contents to find renames, so Git would download
  them on demand, which may be slow.

### Options

| Option | Meaning |
|---|---|
| `--repo` | path to the clone (normal or bare) |
| `--src` | source folder(s), e.g. `pyiceberg` |
| `--tests` | test folder(s), e.g. `tests` (for Beam the same as `--src`, tests sit next to the code) |
| `--pattern` | test file name patterns, default `test_*.py` (also `*_test.py`, `*_tests.py`) |
| `--exclude` | folders to leave out (here: not unit tests, following the project's own Makefile and pytest markers) |
| `--rename-threshold` | min % of content kept to count as a rename, default 50 (Git's default) |
| `--copied-until` | last commit of copied (transplanted) history; PyIceberg: `b44b00a9`. Leave out for other repos |
| `--links-out`, `--history-out`, `--commits-out`, `--pairs-out` | where to save each CSV (each optional) |

## Link rules (step 2)

Start from each test, strip the test prefix/suffix (`test_rest_auth.py` → `rest_auth`), then try in order:

| Rule | Finds | Example |
|---|---|---|
| `same_name` | a module `x.py` or package `x/__init__.py` with that name; folder only breaks ties | `test_decoder` → `avro/decoder.py` |
| `test_init` | `test_init.py` → `__init__.py` in the mirrored folder | `tests/table/test_init.py` → `table/__init__.py` |
| `name_as_path` | the name read as folder + file | `test_rest_auth` → `catalog/rest/auth.py` |
| `drop_last_word` | drop the last word and try `same_name` again (weakest, check by hand) | `test_glue_profile` → `catalog/glue.py` |

No match → `unmatched`; several → `ambiguous`. One test links to at most one module; several tests may share a module.

## Moved-code hints (step 6)

A file can look new when its code (or tests) was only moved into it from another file. Example: `deletion_vector.py` was cut out of
`puffin.py` in `01a86f98`, so its test looks older than it ("before"), although code and test were born together in 2025.
These columns point to pairs to **check by hand**; they do not change any label.

| Column | True when, in the birth commit of the module / test … |
|---|---|
| `module_keyword_hint`, `test_keyword_hint` | the message contains move, split, extract, refactor, break down, rename or consolidat… |
| `module_lines_hint`, `test_lines_hint` | another `.py` file in the source / test folders lost ≥ 30% of the new file's lines (and ≥ 10 lines) |
| `module_lines_from`, `test_lines_from` | which files lost lines, e.g. `tests/catalog/test_base.py -577` |

## CSV columns

| File | One row per | Columns |
|---|---|---|
| `links.csv` | test file | `test_path, module_path, link_status, link_rule, module_kind` (file / package) |
| `history.csv` | linked file | `path, role, first_add_sha, first_add_author_date, first_add_commit_date, first_path, renames, rename_chain, readded` |
| `commits.csv` | birth commit | `sha, author_date, commit_date` (UTC), `files_changed, py_files_changed, lines_added, lines_deleted, merge, parents, message` (first line), `tests_born, modules_born` |
| `pairs.csv` | linked pair | `test_path, module_path, link_rule, module_kind, test_sha, module_sha, test_author_date, module_author_date, test_renames, module_renames, order, gap_days, dates_agree, transplant, test_commit_files, module_commit_files, test_first_path, module_first_path` + the 6 hint columns |

`gap_days` = test birth minus module birth (author dates, days; > 0 = test later). `dates_agree` = do the author dates give the same order
as the ancestry (`yes` / `no` / `tie`). `transplant` = either birth commit is in the copied history (empty without `--copied-until`).

## Data collected (ethics)

Only commit hashes, dates (UTC), file paths, change counts and the **first line** of commit messages (later lines can contain names, e.g.
`Co-authored-by`). No author names or emails are read into the output.

## Choices the group should agree on

- Which folders to exclude per repo, and why.
- Rename cut-off (50%, Git's default).
- Moved-code hint thresholds (30% / 10 lines) and the word list.
- One shared script or one per miner with the same output columns (see `COMMON/wilson/`, which uses the same rule names).
