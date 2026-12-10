# Apache Libcloud · pinned source and test-runner audit

Git history acquired on 9 December 2026 from [apache/libcloud](https://github.com/apache/libcloud) as a full bare clone. Libcloud joins the new Wilson Python cohort; the observations below establish test-runner and source-layout evidence, not RQ1 matching or timing results.

| Repository metadata | Verified value |
| --- | --- |
| Local research name | `apache-libcloud` |
| Local clone | `data/apache-libcloud/upstream.git` |
| Default branch | `trunk` |
| Pinned commit | `7969fcb07ea2a0846157e55f6e5a68568de00fab` |
| Committer timestamp at pin | `2026-12-09T14:21:49+01:00` |
| Commits reachable from pin | 10,702 |
| Shallow repository | `false` |

## Recreate and verify the history input

From the team repository root, run the clone command only if this local clone is absent. A full bare clone allows the ordinary offline analysis to read both source and historical blobs without on-demand network retrieval. Upstream branches can move; the analysis revision must be the recorded commit SHA, not whatever a future clone's HEAD points to.

```bash
git clone --bare https://github.com/apache/libcloud.git data/apache-libcloud/upstream.git
git -C data/apache-libcloud/upstream.git rev-parse --is-shallow-repository
git -C data/apache-libcloud/upstream.git cat-file -e '7969fcb07ea2a0846157e55f6e5a68568de00fab^{commit}'
git -C data/apache-libcloud/upstream.git rev-list --count 7969fcb07ea2a0846157e55f6e5a68568de00fab
```

The shallow check is `false`, and the pinned history count is `10702`. Use `RepositoryAnalysis`'s per-repository `revision` mapping to reproduce this exact pin even if the local default ref moves. Do not commit the upstream Git object store to the team repository.

## Official unit-test entry and source evidence (at the pin)

| Evidence | What it establishes |
| --- | --- |
| [GitHub Actions unit-test job](https://github.com/apache/libcloud/blob/7969fcb07ea2a0846157e55f6e5a68568de00fab/.github/workflows/main.yml#L25-L28) and [tox invocation](https://github.com/apache/libcloud/blob/7969fcb07ea2a0846157e55f6e5a68568de00fab/.github/workflows/main.yml#L73-L74) | The regular CI unit suite calls `tox -e py${{ matrix.python_version }}`. |
| [pytest configuration](https://github.com/apache/libcloud/blob/7969fcb07ea2a0846157e55f6e5a68568de00fab/pyproject.toml#L203-L210) | `testpaths = "libcloud/test"`; `python_classes = "*Test"`. There is no custom `python_files` in this configuration, so the standard pytest filename conventions (`test_*.py` and `*_test.py`) are the appropriate filename hints. |
| [Default tox test commands](https://github.com/apache/libcloud/blob/7969fcb07ea2a0846157e55f6e5a68568de00fab/tox.ini#L36-L44) | The serial and non-serial branches together cover the regular suite. Both ignore `libcloud/test/benchmarks/` and `*test_list_objects_filtering_performance*`. Serial tests are not excluded merely because they run sequentially. |
| [Dedicated benchmark CI job](https://github.com/apache/libcloud/blob/7969fcb07ea2a0846157e55f6e5a68568de00fab/.github/workflows/main.yml#L386-L387) | Micro-benchmarks are run separately with `tox -e micro-benchmarks`. |
| [Integration compute/storage tox jobs](https://github.com/apache/libcloud/blob/7969fcb07ea2a0846157e55f6e5a68568de00fab/tox.ini#L310-L331) and [separate integration CI job](https://github.com/apache/libcloud/blob/7969fcb07ea2a0846157e55f6e5a68568de00fab/.github/workflows/integration-tests.yml#L62-L64) | Integration compute invokes `python -m integration.compute`; storage tests run under `integration/storage`, apart from the regular unit suite. |
| [Package metadata](https://github.com/apache/libcloud/blob/7969fcb07ea2a0846157e55f6e5a68568de00fab/pyproject.toml#L151-L173) and the pinned tree | The library source package is `libcloud/`, with its test tree nested inside it. Package-data inclusion of `libcloud.test` does not make test helpers production modules. |

The evidence is read statically from tracked source at the recorded pin. Neither tox nor pytest has been executed, and the presence of a filename or test declaration is not proof of runtime collection or test coverage.

## Wilson's configured research scope

| Setting | Configured value | Reason |
| --- | --- | --- |
| Filename detection roots | `libcloud/test`, `integration/storage` | Include the normal pytest root and the explicitly executed separate storage integration suite in auditable raw discovery. |
| Filename patterns | `test_*.py`, `*_test.py` | Standard filename hints; syntax recognition also contributes candidates outside the patterns or configured roots. |
| Baseline test/source layout hints | `libcloud/test` / `libcloud` | Provide relative-layout evidence for pairing; not a second discovery filter or a restriction of the shared eligible production index. |
| Manual scan exclusion folders | `integration`, `libcloud/test/benchmarks` | Separate integration and micro-benchmark test commands are outside the ordinary unit-test scope. |
| Automatic scan scope | Supported static scope rules only | v007 used v2 and did not interpret these tox runner ignores. Current v3 supports reconciled literal ordinary pytest ignores; see the separate v3 audit below. It is not a general tox interpreter. |

These literal `research_exclusions` apply in every scan mode and to both matching methods, without altering raw discovery, the shared production evidence or repository-language census. Removed candidates are reported separately from scan-level exclusions.

| Path(s) | Kind / reason key | Pinned evidence and rationale |
| --- | --- | --- |
| `integration` | folder / `integration_e2e` | The separately executed compute/storage integration suites in [tox.ini](https://github.com/apache/libcloud/blob/7969fcb07ea2a0846157e55f6e5a68568de00fab/tox.ini#L310-L331) are not ordinary product-unit tests. |
| `libcloud/test/benchmarks` | folder / `performance_harness` | Both regular tox test commands explicitly ignore the benchmark folder and the performance-filtering filename; dedicated benchmark CI runs separately. |
| `contrib/utils_test.py` | file / `developer_tooling` | [`contrib/utils_test.py`](https://github.com/apache/libcloud/blob/7969fcb07ea2a0846157e55f6e5a68568de00fab/contrib/utils_test.py#L24-L36) tests the contributor utility module, not library production code. |
| `libcloud/test/common/test_gandi.py`, `libcloud/test/common/test_gandi_live.py`, `libcloud/test/common/test_ovh.py` | three files / `fixture_only` | These files define mock HTTP base classes used by other tests, not independent test cases: [`libcloud/test/common/test_gandi.py`](https://github.com/apache/libcloud/blob/7969fcb07ea2a0846157e55f6e5a68568de00fab/libcloud/test/common/test_gandi.py#L20-L29), [`libcloud/test/common/test_gandi_live.py`](https://github.com/apache/libcloud/blob/7969fcb07ea2a0846157e55f6e5a68568de00fab/libcloud/test/common/test_gandi_live.py#L23-L29), [`libcloud/test/common/test_ovh.py`](https://github.com/apache/libcloud/blob/7969fcb07ea2a0846157e55f6e5a68568de00fab/libcloud/test/common/test_ovh.py#L23-L32). |
| `libcloud/test/backup/__init__.py`, `libcloud/test/compute/__init__.py`, `libcloud/test/container/__init__.py` | three files / `fixture_only` | The initializers contain shared `TestCaseMixin` definitions inherited by actual test cases, not independent test files: [`libcloud/test/backup/__init__.py`](https://github.com/apache/libcloud/blob/7969fcb07ea2a0846157e55f6e5a68568de00fab/libcloud/test/backup/__init__.py#L19-L30), [`libcloud/test/compute/__init__.py`](https://github.com/apache/libcloud/blob/7969fcb07ea2a0846157e55f6e5a68568de00fab/libcloud/test/compute/__init__.py#L20-L35), [`libcloud/test/container/__init__.py`](https://github.com/apache/libcloud/blob/7969fcb07ea2a0846157e55f6e5a68568de00fab/libcloud/test/container/__init__.py#L19-L24). |

**Deliberate retained cases:** keep file-named product tests that rely on inherited test methods or constructor checks even when Tree-sitter recognizes no qualifying method in that file. Mixed files such as [`libcloud/test/compute/test_ovh.py`](https://github.com/apache/libcloud/blob/7969fcb07ea2a0846157e55f6e5a68568de00fab/libcloud/test/compute/test_ovh.py#L175-L188) and [`libcloud/test/test_connection.py`](https://github.com/apache/libcloud/blob/7969fcb07ea2a0846157e55f6e5a68568de00fab/libcloud/test/test_connection.py#L327-L338) contain individually network-gated tests alongside product tests; the entire file is not dropped on that basis. Serial tests and mocked product API tests remain eligible. This static audit does not run upstream tests or assert complete runtime unit-test collection. No matching or timing outcome is reported for Libcloud until a new cohort run completes.

## Historical v2 discovery-only preflight · 9 December 2026

The configured `main.py` discovery settings were checked against the pinned local Git tree without pairing, lineage or timing analysis and without publishing a versioned result. The following counts verify the new scope only; they are not a completed RQ1 archive.

| Scan mode | Eligible Python files scanned | Unique test candidates | Research-scope removals | Selected files before matching |
| --- | ---: | ---: | ---: | ---: |
| Included | 682 | 145 | 12 | 133 |
| Automatic | 682 | 145 | 12 | 133 |
| Manual | 663 | 140 | 7 | 133 |

The historical v2 Automatic parser reported `no_supported_rule` at this pin. Manual skips 19 eligible source files under its folders, including five detected test candidates; those removals are counted at scan level rather than counted a second time at research selection. The retained count is 133 for each mode. Matching, Git timing and any new archived figures remain unmeasured by this preflight.

## Independent Vic-style runner discovery · pinned replay

The ordinary tox serial and non-serial commands and pytest configuration at this exact pin establish the separate Vic-style filename reference: root `libcloud/test`, default pytest basename patterns `test_*.py` and `*_test.py`, and the explicitly ignored benchmarks folder (the performance filename ignore overlaps it). The measured Git-tree partition is 2,395 regular files = 2,246 non-Python + 2 excluded Python + 147 retained Python (11 other names + **136 filename-selected tests**). The three mock-base test-named files excluded by Wilson's research scope are intentionally retained in this filename reference, explaining 136 versus Wilson's 133 selected files. See [VIC_DISCOVERY_AUDIT.md](../../Wilson/VIC_DISCOVERY_AUDIT.md) for the recorded runner evidence and pinned replay; it does not claim runtime collection, modify original Vic results or replace Wilson RQ1 results.

## Runner-aware Automatic v3 · discovery-only preflight

The v3 Automatic parser recognises both ordinary pytest commands in tox.ini:43–44. The benchmark folder skips two eligible Python source files and the performance filename rule overlaps one of them; the distinct scan exclusion count is two. Pinned discovery preflight: 680 scanned, 143 candidates, 10 explicit research removals, 133 selected. The two benchmark candidates were already removed by the research filter in v007; no matching or timing was measured by this preflight. Included and Manual remain independent. See [the v3 pinned policy audit](../../Wilson/RUNNER_SCOPE_V3.md).
