# Apache Burr · pinned source and test-runner audit

Git history acquired on 9 December 2026 from [apache/burr](https://github.com/apache/burr) as a full bare clone. Burr joins the new Wilson Python cohort; the observations below establish test-runner and source-layout evidence, not RQ1 matching or timing results.

| Repository metadata | Verified value |
| --- | --- |
| Local research name | `apache-burr` |
| Local clone | `data/apache-burr/upstream.git` |
| Default branch | `main` |
| Pinned commit | `d55f80c52ed98a176a2ff77f610198687e801e4f` |
| Committer timestamp at pin | `2026-12-05T04:24:38+11:00` |
| Commits reachable from pin | 1,065 |
| Shallow repository | `false` |

## Recreate and verify the history input

From the team repository root, run the clone command only if this local clone is absent. A full bare clone allows ordinary offline analysis to read source and historical blobs without lazy fetching. The exact study revision is the SHA below; a future clone's default tip may differ.

```bash
git clone --bare https://github.com/apache/burr.git data/apache-burr/upstream.git
git -C data/apache-burr/upstream.git rev-parse --is-shallow-repository
git -C data/apache-burr/upstream.git cat-file -e 'd55f80c52ed98a176a2ff77f610198687e801e4f^{commit}'
git -C data/apache-burr/upstream.git rev-list --count d55f80c52ed98a176a2ff77f610198687e801e4f
```

The shallow check is `false`, and the pinned history count is `1065`. Supply the exact revision using `RepositoryAnalysis`'s per-repository `revision` mapping for a reproduction. Do not commit the upstream Git object store to the team repository.

## Official test entry and source evidence (at the pin)

| Evidence | What it establishes |
| --- | --- |
| [Python package CI](https://github.com/apache/burr/blob/d55f80c52ed98a176a2ff77f610198687e801e4f/.github/workflows/python-package.yml#L74-L76) | The regular tests run via `python -m pytest tests --ignore=tests/integrations/persisters --ignore=tests/integrations/test_bip0042_bedrock.py`. The two explicit ignores are policy evidence, not a reason to exclude every path named `integrations`. |
| [pytest.ini](https://github.com/apache/burr/blob/d55f80c52ed98a176a2ff77f610198687e801e4f/tests/pytest.ini#L18-L19) | Configures `asyncio_mode=auto`; no custom filename convention is declared there. The regular suite uses the usual pytest filename hints `test_*.py` and `*_test.py`. |
| [Dedicated S3 job](https://github.com/apache/burr/blob/d55f80c52ed98a176a2ff77f610198687e801e4f/.github/workflows/python-package.yml#L97-L99), [Bedrock job](https://github.com/apache/burr/blob/d55f80c52ed98a176a2ff77f610198687e801e4f/.github/workflows/python-package.yml#L120-L122), and [database persister job](https://github.com/apache/burr/blob/d55f80c52ed98a176a2ff77f610198687e801e4f/.github/workflows/python-package.yml#L144-L186) | Independent integration/service-oriented jobs explicitly execute paths omitted or separately addressed in the regular workflow. A dedicated S3 run alone does not prove that its test is absent from the regular suite. |
| [Example validation job](https://github.com/apache/burr/blob/d55f80c52ed98a176a2ff77f610198687e801e4f/.github/workflows/python-package.yml#L124-L142) | CI explicitly calls `pytest validate_examples.py` under `examples/` and `pytest test_ml_training.py` under `examples/ml-training/`. These are separately executed example validations, not evidence that they check a production module in scope. |
| [UI workflow](https://github.com/apache/burr/blob/d55f80c52ed98a176a2ff77f610198687e801e4f/.github/workflows/ui.yml#L47-L51) | Frontend Vitest and lint are separate from the Python research cohort. |
| [Flit build/module declaration](https://github.com/apache/burr/blob/d55f80c52ed98a176a2ff77f610198687e801e4f/pyproject.toml#L277-L278) | The installed production Python package is `burr/`. |

The evidence is read statically from tracked source at the recorded pin. No remote services, Python package installation, pytest or coverage collection was run for this audit. Discovery and research exclusions remain separate; no RQ1 results are implied.

## Wilson's configured research scope

| Setting | Configured value | Reason |
| --- | --- | --- |
| Filename detection roots | `tests`, `examples` | Preserve candidates from both regular and explicit example CI before research selection. |
| Filename patterns | `test_*.py`, `*_test.py`, `validate_examples.py` | Default pytest filename hints plus the explicit CI target. Tree-sitter also supplies candidates outside these patterns/roots. |
| Baseline test/source layout hints | `tests` / `burr` | Actual test and package paths; do not narrow the shared eligible production index or change test discovery. |
| Manual scan exclusion folders | `examples`, `tests/integration_tests`, `tests/integrations/persisters` | Remove the separately validated examples and the integration test trees, including the persister group explicitly skipped by ordinary CI. |
| Automatic scan scope | Supported static scope rules only | v007 used v2 and did not apply these literal CI ignores. Current v3 recognises supported ordinary pytest `--ignore` targets; see the separate v3 audit below. This does not reproduce the full CI runner. |

The following literal `research_exclusions` remove detected candidates from RQ1 before **both** matching methods and in all scan modes. Raw discovery statistics remain recorded; tests under folders left out by a scan mode cannot also be counted as a research removal in that mode.

| Path(s) | Kind / reason key | Pinned evidence and rationale |
| --- | --- | --- |
| `examples` | folder / `educational_example` | Separate example CI above; [`examples/validate_examples.py`](https://github.com/apache/burr/blob/d55f80c52ed98a176a2ff77f610198687e801e4f/examples/validate_examples.py#L23-L30) verifies required example files and [`examples/validate_examples.py`](https://github.com/apache/burr/blob/d55f80c52ed98a176a2ff77f610198687e801e4f/examples/validate_examples.py#L73-L91) validates naming/content rather than an installed product module. |
| `tests/core/test_streaming_early_stop_example.py` | file / `educational_example` | [`tests/core/test_streaming_early_stop_example.py`](https://github.com/apache/burr/blob/d55f80c52ed98a176a2ff77f610198687e801e4f/tests/core/test_streaming_early_stop_example.py#L18-L35) explicitly imports and checks the demo application. |
| `tests/test_apache_release.py`, `tests/test_apache_release_email.py`, `tests/test_verify_apache_artifacts.py` | three files / `developer_tooling` | Each loads a release or artifact-check script, not Burr product code: [`tests/test_apache_release.py`](https://github.com/apache/burr/blob/d55f80c52ed98a176a2ff77f610198687e801e4f/tests/test_apache_release.py#L30-L35), [`tests/test_apache_release_email.py`](https://github.com/apache/burr/blob/d55f80c52ed98a176a2ff77f610198687e801e4f/tests/test_apache_release_email.py#L24-L33), [`tests/test_verify_apache_artifacts.py`](https://github.com/apache/burr/blob/d55f80c52ed98a176a2ff77f610198687e801e4f/tests/test_verify_apache_artifacts.py#L28-L35). |
| `tests/test_check_asf_headers.py`, `tests/test_release_config.py` | two files / `repository_policy` | [`tests/test_check_asf_headers.py`](https://github.com/apache/burr/blob/d55f80c52ed98a176a2ff77f610198687e801e4f/tests/test_check_asf_headers.py#L23-L35) loads header checker; [`tests/test_release_config.py`](https://github.com/apache/burr/blob/d55f80c52ed98a176a2ff77f610198687e801e4f/tests/test_release_config.py#L18-L23) declares validation of release configuration and example lists. |
| `tests/test_ci_smoke_server.py`, `tests/test_milestone_management_preview.py` | two files / `ci_infrastructure` | Tests CI and release-management tooling: [`tests/test_ci_smoke_server.py`](https://github.com/apache/burr/blob/d55f80c52ed98a176a2ff77f610198687e801e4f/tests/test_ci_smoke_server.py#L23-L33); [`tests/test_milestone_management_preview.py`](https://github.com/apache/burr/blob/d55f80c52ed98a176a2ff77f610198687e801e4f/tests/test_milestone_management_preview.py#L24-L35). |
| `tests/test_end_to_end.py`, `tests/integration_tests` | file and folder / `integration_e2e` | [`tests/test_end_to_end.py`](https://github.com/apache/burr/blob/d55f80c52ed98a176a2ff77f610198687e801e4f/tests/test_end_to_end.py#L18-L21) explicitly describes end-to-end smoke/integration behavior; [`tests/integration_tests/test_app.py`](https://github.com/apache/burr/blob/d55f80c52ed98a176a2ff77f610198687e801e4f/tests/integration_tests/test_app.py#L56-L74) constructs an application joining actions, transitions and persistence, a cross-component integration suite. |
| `tests/integrations/persisters/test_b_aerospike.py`, `tests/integrations/persisters/test_b_mongodb.py`, `tests/integrations/persisters/test_b_redis.py`, `tests/integrations/persisters/test_postgresql.py` | four files / `integration_e2e` | Require explicit `BURR_CI_INTEGRATION_TESTS` service mode and the separately configured database CI job: [`tests/integrations/persisters/test_b_aerospike.py`](https://github.com/apache/burr/blob/d55f80c52ed98a176a2ff77f610198687e801e4f/tests/integrations/persisters/test_b_aerospike.py#L24-L27), [`tests/integrations/persisters/test_b_mongodb.py`](https://github.com/apache/burr/blob/d55f80c52ed98a176a2ff77f610198687e801e4f/tests/integrations/persisters/test_b_mongodb.py#L28-L35), [`tests/integrations/persisters/test_b_redis.py`](https://github.com/apache/burr/blob/d55f80c52ed98a176a2ff77f610198687e801e4f/tests/integrations/persisters/test_b_redis.py#L31-L39), [`tests/integrations/persisters/test_postgresql.py`](https://github.com/apache/burr/blob/d55f80c52ed98a176a2ff77f610198687e801e4f/tests/integrations/persisters/test_postgresql.py#L28-L38). |

**Deliberate retained exceptions:** avoid a blanket exclusion of `tests/integrations`. For example, [`tests/integrations/persisters/test_b_aiosqlite.py`](https://github.com/apache/burr/blob/d55f80c52ed98a176a2ff77f610198687e801e4f/tests/integrations/persisters/test_b_aiosqlite.py#L35-L51) uses an in-memory SQLite persister and [`tests/integrations/persisters/test_b_pymongo_driver_info.py`](https://github.com/apache/burr/blob/d55f80c52ed98a176a2ff77f610198687e801e4f/tests/integrations/persisters/test_b_pymongo_driver_info.py#L36-L45) mocks the MongoClient constructor; these remain in Included (and historical v2 Automatic), although Manual and current v3 Automatic remove the whole persister test folder to reflect ordinary CI. Similarly, [`tests/integrations/test_bip0042_bedrock.py`](https://github.com/apache/burr/blob/d55f80c52ed98a176a2ff77f610198687e801e4f/tests/integrations/test_bip0042_bedrock.py#L70-L84) and [`tests/tracking/test_bip0042_s3_buffering.py`](https://github.com/apache/burr/blob/d55f80c52ed98a176a2ff77f610198687e801e4f/tests/tracking/test_bip0042_s3_buffering.py#L18-L34) contain mocked or static product API checks and remain eligible under the Wilson product-test research policy despite separate dependency-specific CI jobs. Current v3 Automatic respects the exact Bedrock ignore; Included and Manual still use their independent scan rules. This is an explicit research policy, not a claim that identical tests execute in the ordinary CI job. No matching or timing outcome is reported for Burr until the new cohort completes an analysis run.

## Historical v2 discovery-only preflight · 9 December 2026

The configured `main.py` discovery settings were checked against the pinned local Git tree without pairing, lineage or timing analysis and without publishing a versioned result. The following counts verify the new scope only; they are not a completed RQ1 archive.

| Scan mode | Eligible Python files scanned | Unique test candidates | Research-scope removals | Selected files before matching |
| --- | ---: | ---: | ---: | ---: |
| Included | 254 | 53 | 18 | 35 |
| Automatic | 254 | 53 | 18 | 35 |
| Manual | 125 | 42 | 9 | 33 |

The historical v2 Automatic parser reported `no_supported_rule` at this pin. Manual skips 122 eligible Python source files under `examples`, six under the persister folder and one under `tests/integration_tests` (129 in total). Of the remaining 42 detected candidates, nine additional research exclusions leave 33 selected files. The two fewer selected files in Manual relative to Included/Automatic reflect its deliberate broader persister-folder exclusion; no matching, timing or new archived figures were produced by this preflight.

## Independent Vic-style runner discovery · pinned replay

The ordinary Python CI command at this exact pin defines the separate Vic-style filename reference: root `tests`, default pytest basename patterns `test_*.py` and `*_test.py`, and the two explicit runner ignores (six Python files under `tests/integrations/persisters` plus the Bedrock file). The measured Git-tree partition is 52 regular files = 1 non-Python + 7 excluded Python + 44 retained Python (2 other names + **42 filename-selected tests**). The separately executed example jobs outside the root are not included. Ordinary CI still retains integration/E2E and educational-example tests: this is an independent runner-based filename cohort, not a pure-unit guarantee or Wilson's product-research cohort of 35 selected files. The replay records the pin and evidence in [VIC_DISCOVERY_AUDIT.md](../../Wilson/VIC_DISCOVERY_AUDIT.md) and does not modify original Vic results or any Wilson RQ1 archive.

## Runner-aware Automatic v3 · discovery-only preflight

The v3 Automatic parser recognises the ordinary Python CI pytest command at python-package.yml:76. It excludes the persisters directory (six eligible Python files) and the exact Bedrock file (one), not the complete integrations subtree. Pinned discovery preflight: 247 scanned, 46 candidates, 14 explicit research removals, 32 selected. The two mocked/in-memory persister tests and the exact Bedrock file previously selected under v007 Automatic are removed by the upstream runner scope; the shared product research policy is unchanged. Included and Manual remain independent and no matching/timing was measured. See [the v3 pinned policy audit](../../Wilson/RUNNER_SCOPE_V3.md).
