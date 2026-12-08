# Apache Superset Git history

Snapshot acquired on 7 December 2026 from [apache/superset](https://github.com/apache/superset).
The default branch is `master` at `4669e2767ebc2674d7beefd4418c0979521f863a`.

## Snapshot summary

| Measure | Count or date range |
| --- | ---: |
| Fetched branch tips | 681 |
| Fetched tags | 570 |
| Commits reachable from the default tip | 25,032 |
| Unique commits reachable from all branches | 34,278 |
| Unique commits reachable from all branches and tags | 35,336 |
| Extra commits reachable only when tags are included | 1,058 |
| Default-branch merge commits | 204 (0.81%) |
| Commits on the default tip's first-parent chain | 22,619 |
| Root commits reachable from the default tip | 2 |
| Default history committer times (UTC) | 2015-07-02 22:16:59 to 2026-12-07 22:49:19 |

## Commits by year

Years use the recorded committer timestamp converted to UTC. Each column counts a commit once within its own scope. The merge column is a subset of the default column. 2026 covers only the snapshot available on 7 December.

| Year (UTC) | `master` ancestry | Merges in `master` ancestry | All branches | All branches and tags |
| ---: | ---: | ---: | ---: | ---: |
| 2015 | 432 | 78 | 432 | 433 |
| 2016 | 1,167 | 86 | 1,205 | 1,230 |
| 2017 | 1,016 | 2 | 1,019 | 1,060 |
| 2018 | 1,127 | 30 | 1,127 | 1,265 |
| 2019 | 963 | 6 | 963 | 1,114 |
| 2020 | 1,680 | 0 | 1,680 | 1,805 |
| 2021 | 4,394 | 2 | 4,752 | 5,035 |
| 2022 | 1,933 | 0 | 2,380 | 2,442 |
| 2023 | 1,594 | 0 | 2,108 | 2,115 |
| 2024 | 2,068 | 0 | 2,588 | 2,788 |
| 2025 | 1,996 | 0 | 3,588 | 3,613 |
| 2026 | 6,662 | 0 | 12,436 | 12,436 |
| **Total** | **25,032** | **204** | **34,278** | **35,336** |

## Confirmed RQ1 Python scope & exclusion rationale

At the pinned snapshot (`4669e2767ebc2674d7beefd4418c0979521f863a`), the tree contains 12,307 regular files, of which 3,468 (28.2%) are `.py` files (alongside frontend `.ts`/`.tsx`, JSON, and documentation). To focus strictly on **unit-level test-first behavior** and align methodologically with the Airflow/Beam pipeline (`COMMON/wilson/rq1_pilot.py`), the RQ1 analysis uses the following scope:

- **In-scope tests (`tests/unit_tests/`, excluding `tests/unit_tests/migrations/`)**: **1,068** unit test files spanning three naming conventions:
  - `test_*.py`: 667
  - `*_test.py`: 358
  - `*_tests.py`: 43
- **In-scope production modules (`superset/`, excluding `superset/migrations/`)**: **1,093** non-`__init__.py` modules (with `__init__.py` files indexed for static AST import resolution).
- **Explicit exclusions and rationale**:
  1. **`tests/integration_tests/` (272 `.py`), `tests/testcontainers/` (30), `tests/example_data/` (20), fixtures (`tests/fixtures/`, `tests/mypy_fixtures/`, `tests/e2e_extensions/`)**: Excluded to match the Airflow/Beam unit-test-only policy; integration tests exercise multi-module/HTTP/DB flows rather than unit-level test-first pairs.
  2. **`superset/migrations/` (434 `.py`, incl. 421 in `versions/`) & `tests/unit_tests/migrations/` (48 `.py`: 44 tests, 3 `__init__.py`, 1 `utils.py`)**: Excluded because Alembic `versions/` scripts are hash-prefixed, one-off DB schema migrations unresolvable by static AST imports, and 28 of 44 migration tests validate schema invariants rather than 1-to-1 Python modules.
  3. **`superset-core/` (61 `.py`) & `superset-extensions-cli/` (18 `.py`)**: Excluded as separate SDK/CLI sub-packages outside `superset/`. They reuse common module stems (`models.py`, `daos.py`, `types.py`, `api.py`) that collide with `superset/` and introduce sub-package extraction/split noise (analogous to excluding `providers/` and `task-sdk/` in Airflow).
  4. **Production `test_*.py` command modules outside `tests/`**: `superset/cli/test_db.py`, `superset/cli/test_loaders.py`, and `superset/commands/database/test_connection.py` are production CLI/command modules rather than tests; restricting tests to `tests/unit_tests/` prevents misclassifying them.
  5. **`conftest.py`, `__init__.py`, and test-dir helper files (`fixtures.py`, `utils.py`)**: Excluded from eligible test files.

## Notes for selecting an analysis range

- The default `master` ancestry has 0 multi-parent merge commits from 2022 through the snapshot (`204` merges total, `0.81%`), reflecting squash-and-merge workflow on `master`.
- Reachable commits on `master` contain `2` root commits (`22,619` commits on the first-parent chain).
- Use the commit graph (`merge-base --is-ancestor`) rather than author timestamps to establish `Before`/`After`/`Unclear` ordering, and trace renames back to earliest identifiable additions.

## Reproduce the counts

```bash
repo=data/apache-superset/upstream.git
tip=4669e2767ebc2674d7beefd4418c0979521f863a
git -C "$repo" rev-parse --is-shallow-repository
git -C "$repo" rev-list --count "$tip"
git -C "$repo" rev-list --first-parent --count "$tip"
git -C "$repo" rev-list --count --branches
git -C "$repo" rev-list --count --all
TZ=UTC git -C "$repo" log --format=%cd --date=format-local:%Y "$tip" | sort | uniq -c
```
