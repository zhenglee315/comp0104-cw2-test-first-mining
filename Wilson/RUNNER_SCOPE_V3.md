# Automatic runner exclusions v3

Policy marker: `airflow-breeze-pytest-runner-v3`. The previous `airflow-breeze-pytest-v2` policy used by saved run `2026_12_09_v007` did not apply the relevant tox and ordinary CI pytest ignores. That run remains valid and immutable for its policy. Its [historical decision rationale](DISCOVERY_RATIONALE.md) and [independent Vic-style discovery reference](VIC_DISCOVERY_AUDIT.md) remain separate evidence.

## Why extend Automatic?

The earlier policy understood supported Makefile, pytest configuration, dedicated CI suite-root segregation and Breeze rules, but not these particular literal command ignores. Therefore Libcloud and Burr conservatively passed through at scan level and relied on the separate product-scope policy to remove research-ineligible candidates. A filename or an integration-like directory name alone still cannot justify pruning.

The new parser examines supported ordinary pytest invocation syntax in pinned tox configuration and GitHub Actions. It resolves literal `--ignore PATH` / `--ignore=PATH` and supported `--ignore-glob` targets against the tracked tree and test roots, differentiates directories from exact files, and records the source and reason for each rule. It does not run tox, GitHub Actions, pytest, shell code, expand arbitrary templates, or claim that the entire runner can be interpreted. Dedicated external-service, integration or benchmark runners do not by themselves establish ordinary-unit membership. Conflicting ordinary/unit evidence or unsupported commands keep uncertain paths.

The new command recognizer is deliberately bounded. It requires a direct supported pytest invocation, concrete in-repository test root (an explicit positional root or literal pytest `testpaths`), and literal target below that root. Its new glob rule handles a limited leading-star basename form resolved to tracked Python files (at most 512 matches); it does not treat arbitrary shell globs as folder rules. GitHub Actions shell globs must be quoted. Ordinary tox branches must agree; unsupported environment variants that could change the commands, conditional or non-static CI steps, uncertain checkout/working directory, shell control flow, collection overrides and conflicting test targets retain uncertainty rather than invent an exclusion.

The policy applies **only to Automatic**. Included remains the no-scan-exclusion control; Manual remains the independently reviewed folder-prefix alternative. The same research exclusions, filename roots/patterns, Tree-sitter detection and matching algorithms remain unchanged. Scan exclusions happen before discovery and before the shared research filter; overlapping rules and paths excluded earlier do not get counted twice. Figure 2 and scope details cover both folder and exact-file scan rules. Neither policy nor static discovery proves runtime collection or TDD intent.

## Pinned runner evidence

### Libcloud

- [tox.ini, ordinary testenv commands](https://github.com/apache/libcloud/blob/7969fcb07ea2a0846157e55f6e5a68568de00fab/tox.ini#L36-L44): serial and non-serial ordinary pytest commands both ignore `libcloud/test/benchmarks/` and `*test_list_objects_filtering_performance*`. The performance filename matches a file already in the excluded folder. The union must count that file once; the two ordinary branches must not be treated as mutually exclusive test types.
- [pytest configuration](https://github.com/apache/libcloud/blob/7969fcb07ea2a0846157e55f6e5a68568de00fab/pyproject.toml#L203-L210): declares `libcloud/test` as the test root. [Dedicated benchmark runner](https://github.com/apache/libcloud/blob/7969fcb07ea2a0846157e55f6e5a68568de00fab/tox.ini#L395-L399) and [separate integration jobs](https://github.com/apache/libcloud/blob/7969fcb07ea2a0846157e55f6e5a68568de00fab/tox.ini#L310-L331) explain separation. The latter do not create a new arbitrary scan exclusion outside the ordinary test root.
- The earlier research exclusions for mock-base files, integration and benchmarks remain independent.

### Burr

- [ordinary Python CI](https://github.com/apache/burr/blob/d55f80c52ed98a176a2ff77f610198687e801e4f/.github/workflows/python-package.yml#L74-L76): `python -m pytest tests --ignore=tests/integrations/persisters --ignore=tests/integrations/test_bip0042_bedrock.py`. The first target is a directory, the second one exact file. Never exclude the entire `tests/integrations` subtree based on its name.
- [special Bedrock job](https://github.com/apache/burr/blob/d55f80c52ed98a176a2ff77f610198687e801e4f/.github/workflows/python-package.yml#L120-L122), [database persister job](https://github.com/apache/burr/blob/d55f80c52ed98a176a2ff77f610198687e801e4f/.github/workflows/python-package.yml#L144-L186) and [example jobs](https://github.com/apache/burr/blob/d55f80c52ed98a176a2ff77f610198687e801e4f/.github/workflows/python-package.yml#L124-L142) establish separate execution contexts. Explicit ordinary runner rules can exclude files even if those files would otherwise be eligible under the independent shared research policy.
- Ordinary CI still includes some mixed integration/E2E and example-related tests. The existing research filter remains necessary, as do separate Included and Manual sensitivity comparisons.

## Verified local discovery-only preflight (same five pins)

The revised parser was exercised against the tracked Git trees without matching, lineage or PR mining. The new Automatic policy changes two repositories’ discovery partitions:

| Repository | Policy | Eligible source files scanned | Scan exclusions (distinct) | Test candidates | Shared research removals | Selected for matching |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| Libcloud | v2 (v007 saved) | 682 | 0 | 145 | 12 | 133 |
| Libcloud | v3 (discovery preflight) | 680 | 2 | 143 | 10 | 133 |
| Burr | v2 (v007 saved) | 254 | 0 | 53 | 18 | 35 |
| Burr | v3 (discovery preflight) | 247 | 7 | 46 | 14 | 32 |
| Airflow | v3 (matches v007) | 7,762 | 1,080 | 2,348 | 342 | 2,006 |
| PyIceberg | v3 (matches v007) | 211 | 21 | 101 | 0 | 93 |
| Superset | v3 (matches v007) | 3,192 | 272 | 1,151 | 17 | 1,134 |

Libcloud's two newly scan-excluded benchmark candidates had already been removed by research scope under v2; they are now counted at the earlier stage, and the selected test count remains 133. The overlapping file ignore is not an additional third removal. Burr's seven scan-excluded files comprise six in the persisters folder and one exact Bedrock file. Four were already removed at research selection. The three formerly selected paths now removed by Automatic are `tests/integrations/persisters/test_b_aiosqlite.py`, `tests/integrations/persisters/test_b_pymongo_driver_info.py`, and `tests/integrations/test_bip0042_bedrock.py`. Their absence is runner-scope evidence, not a new semantic judgement that those tests contain no product checks. Included retains the broader control; Manual still independently excludes its configured folders.

All five Automatic scans were measured from pinned source discovery, and all ten Included/Manual repository-mode scans reproduced v007's scanned/candidate/research/selected counts. Airflow, PyIceberg and Superset preserved the same exact Automatic rule target sets and discovery counts. PyIceberg additionally removes eight all-non-unit candidate files through the unchanged item policy. No new full RQ1 run was published by the preflight. The independent Vic-style folder census and all older archives remain unchanged.

## Reproduce and report

The new configuration marker becomes measured only when a full new run completes:

```sh
uv run --locked python -m Wilson.scripts.main
```

Website data refreshes after success. Until then it displays v007 with its historical policy and clearly labels the v3 configuration pending. No old CSV, pair-level Git/PR evidence or archive digest is revised to represent the new policy.
