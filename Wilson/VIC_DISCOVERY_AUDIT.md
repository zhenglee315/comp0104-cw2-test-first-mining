# Independent Vic-style discovery replay · current five-repository cohort

The original Vic study is preserved unchanged under `Vic/`. Its committed aggregate files only cover Airflow and PyIceberg. This separate Wilson-owned audit replays **Vic's discovery steps 1–2 only** on the five exact Git pins used in Wilson run `2026_12_09_v007`. The scope comes from each project's own pinned runner configuration rather than Wilson's selected RQ1 files or a guessed test-folder convention. The same-pin original Vic count is preferred if available; a separate replay supplies missing references. The historical PyIceberg reference remains preserved at `c7f78348921410028441d246b044198fc682c805`.

## Counting policy

1. Count all tracked regular files within the evidenced test-folder roots (all file types, including fixture data). A broader parent folder can be used to show excluded suites and helpers, as in Vic's `STEP1` definition.
2. Count non-Python files separately. Apply the documented runner folder/file exclusions to Python files only, deduplicating overlapping rules.
3. Apply the runner's Python **basename** patterns (pytest defaults if unconfigured). This is static filename discovery, not pytest's runtime collection, execution, function count, assertion matching, or a proof that every selected file contains a unit test.
4. Check `folderFiles = nonPython + excludedPython + pythonKept` and `pythonKept = nonTestName + detectedTests`. Do not substitute Wilson's counts or pool these independent cohorts.

The aggregate JSON records the exact pin, roots, exclusions, filename patterns, source path/line evidence, and count partitions. Reproduce locally from the pinned Git trees:

```bash
uv run --locked python -m Wilson.scripts.vic_discovery_replay
python3 Wilson/web/update_data.py
```

No test execution, dependencies, network access, matching or history mining is required for this discovery audit once the pinned Git objects are local. The original Vic CSVs and immutable Wilson research archives are not changed.

The reproducible per-file CSV is written to `Wilson/results/derived/vic_discovery_replay_paths.csv` (local only). Each row records a tracked path, Git pin, scope root, disposition, matched exclusion or filename pattern. Only the aggregate `Wilson/web/data/vic_discovery_replay.json` is published with the website. Replay scopes and their independent count checks are tied to the reviewed pins; if a future research run changes pins, review the runner changes and replay at those new pins before presenting a current-pin reference.

## Results

| Repository | Exact pin (short) | All test-folder files | Non-Python | Excluded Python | Retained Python | Non-test names | Filename-selected |
|---|---|---:|---:|---:|---:|---:|---:|
| Airflow | `3d1c1143` | 4,312 | 235 | 1,057 | 3,020 | 1,033 | **1,987** |
| PyIceberg | `9abf5b19` | 138 | 14 | 29 | 95 | 5 | **90** |
| Libcloud | `7969fcb0` | 2,395 | 2,246 | 2 | 147 | 11 | **136** |
| Burr | `d55f80c5` | 52 | 1 | 7 | 44 | 2 | **42** |
| Superset | `0966aa6c` | 1,653 | 12 | 325 | 1,316 | 191 | **1,125** |

Airflow reproduces the original Vic count at the same pin; PyIceberg reproduces its discovery counts at the newer Wilson pin. Burr's 42 and Libcloud's 136 match the supplied report's displayed test-file totals. The report alone is not proof of the exact underlying original mining scope; the figures above were measured independently from the pinned trees.

## Per-repository runner evidence

### Airflow — Breeze (four unit groups)

- [Breeze group mapping and provider globs](https://github.com/apache/airflow/blob/3d1c11431dd33273b5971e257d51225fd2dbf4f2/dev/breeze/src/airflow_breeze/utils/run_tests.py#L338-L377): core, task-sdk, ctl, providers; integration, Helm and client groups are separate. Count `airflow-core/tests/unit`, `task-sdk/tests`, `airflow-ctl/tests`, `providers/*/tests`, `providers/*/*/tests` and exclude provider system/integration and core fixture directories.
- [Root pytest rules](https://github.com/apache/airflow/blob/3d1c11431dd33273b5971e257d51225fd2dbf4f2/pyproject.toml#L1025-L1034), [filename options](https://github.com/apache/airflow/blob/3d1c11431dd33273b5971e257d51225fd2dbf4f2/pyproject.toml#L1061-L1064); [CTL](https://github.com/apache/airflow/blob/3d1c11431dd33273b5971e257d51225fd2dbf4f2/airflow-ctl/pyproject.toml#L208-L213), [Task SDK](https://github.com/apache/airflow/blob/3d1c11431dd33273b5971e257d51225fd2dbf4f2/task-sdk/pyproject.toml#L305-L310). Vic's per-group unit filename convention uses `test_*.py`; provider system examples are excluded. The replay reproduces Vic's recorded STEP1 scope rather than trying to execute every Breeze branch.

### PyIceberg — Makefile and pytest

- [Makefile: unit target](https://github.com/apache/iceberg-python/blob/9abf5b1919f5767b8bd70a8fc9135183a7026257/Makefile#L110-L111) executes `pytest tests/ -m unit --ignore=tests/integration`; [integration target](https://github.com/apache/iceberg-python/blob/9abf5b1919f5767b8bd70a8fc9135183a7026257/Makefile#L122-L123) is separate.
- [pytest configuration](https://github.com/apache/iceberg-python/blob/9abf5b1919f5767b8bd70a8fc9135183a7026257/pyproject.toml#L233-L242) identifies the test root and marker semantics. Reuse Vic's benchmark and notebooks folder exclusions and default `test_*.py`, `*_test.py` basename rules. Marker execution is not simulated.

### Libcloud — tox and pytest

- [pytest configuration](https://github.com/apache/libcloud/blob/7969fcb07ea2a0846157e55f6e5a68568de00fab/pyproject.toml#L203-L210) declares `libcloud/test`. [tox normal tests](https://github.com/apache/libcloud/blob/7969fcb07ea2a0846157e55f6e5a68568de00fab/tox.ini#L36-L44) explicitly ignore benchmarks; [separate benchmark runner](https://github.com/apache/libcloud/blob/7969fcb07ea2a0846157e55f6e5a68568de00fab/tox.ini#L395-L399) executes the two excluded Python files; [integration runner](https://github.com/apache/libcloud/blob/7969fcb07ea2a0846157e55f6e5a68568de00fab/tox.ini#L310-L331) is outside the test root.
- Default pytest basename patterns retain 136 files. The three test-named mock-base helper files are intentionally included as filename candidates; Wilson's separate product-test policy excludes them. Thus 136 here versus 133 Wilson selected is expected, not an inconsistency.

### Burr — Python package GitHub Actions

- [Ordinary Python CI](https://github.com/apache/burr/blob/d55f80c52ed98a176a2ff77f610198687e801e4f/.github/workflows/python-package.yml#L74-L76) runs `python -m pytest tests --ignore=tests/integrations/persisters --ignore=tests/integrations/test_bip0042_bedrock.py`. The folder contains six Python files and the explicit file adds one exclusion. [Separate example jobs](https://github.com/apache/burr/blob/d55f80c52ed98a176a2ff77f610198687e801e4f/.github/workflows/python-package.yml#L124-L142) are outside the ordinary test root. [pytest.ini](https://github.com/apache/burr/blob/d55f80c52ed98a176a2ff77f610198687e801e4f/tests/pytest.ini#L18-L19) does not override default filename patterns.
- This is the ordinary runner's **filename** cohort, not a verified pure-unit suite: it still contains `tests/test_end_to_end.py` and `tests/integration_tests/test_app.py`, and a test of an example application. A strictly unit-only scope would require additional exclusion decisions. The replay does not silently apply Wilson's research exclusions to this independent reference.

### Superset — separate Python CI jobs and pytest

- [Core SDK and root unit CI](https://github.com/apache/superset/blob/0966aa6cf70451fb518c2f3fc636f1c65857195b/.github/workflows/superset-python-unittest.yml#L76-L105) explicitly run `superset-core/tests` and `tests/common` + `tests/unit_tests`; [extension CLI CI](https://github.com/apache/superset/blob/0966aa6cf70451fb518c2f3fc636f1c65857195b/.github/workflows/superset-extensions-cli.yml#L53-L56) runs pytest within the CLI subproject.
- [Root pytest configuration](https://github.com/apache/superset/blob/0966aa6cf70451fb518c2f3fc636f1c65857195b/pytest.ini#L17-L28) declares basename patterns `test_*.py`, `*_test.py`, `*_tests.py` and a special path selector for `viz/utils.py`. The latter is a helper, not a Vic basename-selected test; CLI uses ordinary pytest-style patterns documented at [pyproject.toml](https://github.com/apache/superset/blob/0966aa6cf70451fb518c2f3fc636f1c65857195b/superset-extensions-cli/pyproject.toml#L86-L103).
- Use the broader roots `tests`, `superset-core/tests`, `superset-extensions-cli/tests` and exclude root integration tests (272 Python), testcontainers (30), E2E extensions (1), example data (20) and mypy fixtures (2). Exclusion evidence: [integration runner](https://github.com/apache/superset/blob/0966aa6cf70451fb518c2f3fc636f1c65857195b/scripts/python_tests.sh#L36), [testcontainers CI](https://github.com/apache/superset/blob/0966aa6cf70451fb518c2f3fc636f1c65857195b/.github/workflows/testcontainers.yml#L193-L195), [E2E CI](https://github.com/apache/superset/blob/0966aa6cf70451fb518c2f3fc636f1c65857195b/.github/workflows/superset-e2e.yml#L275-L279), [typecheck fixtures](https://github.com/apache/superset/blob/0966aa6cf70451fb518c2f3fc636f1c65857195b/.github/workflows/pre-commit.yml#L270-L282).
- The 1,125 filename-selected paths from broader roots minus these suites equal **exactly** the set obtained directly from the four CI unit/CLI roots (1,316 all-type file entries before basename selection). Shared root helpers are only counted as non-test names. This does not simulate marker collection or dynamic test execution.
