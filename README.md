# COMP0104 Coursework 2 · Test-first development in Apache projects

UCL Software Development Practice · Group 002

We will use public Apache Git histories to investigate when test files first appear relative to the production files they exercise, and check how reliably the repository evidence supports that classification. A test and a production file introduced in the same commit leave their edit order unknown. An earlier test may have exercised different behaviour. Git commits do not record when tests ran.

The group will agree on the research question, analysis range and matching rules before mining. This workspace currently contains the environment setup, the upstream source list and initial history snapshots.

## Set up the workspace

Install Git and [uv](https://docs.astral.sh/uv/getting-started/installation/). Accept the team repository invitation, clone it from GitHub, then run these commands from the repository root.

```bash
uv sync --locked
uv run --locked python --version
```

The project uses Python 3.12. PyDriller is available in the locked environment for repository inspection. The setup was verified with Git 2.54.0, uv 0.12.10 and Python 3.12.14.

## Upstream projects

| Project | Source | Local folder | Initial state |
| --- | --- | --- | --- |
| Apache Airflow | [apache/airflow](https://github.com/apache/airflow) | `data/apache-airflow/` | [History acquired · analysis](data/apache-airflow/ANALYSIS.md) |
| Apache Beam | [apache/beam](https://github.com/apache/beam) | `data/apache-beam/` | [History acquired · analysis](data/apache-beam/ANALYSIS.md) |
| Apache Iceberg | [apache/iceberg](https://github.com/apache/iceberg) | `data/apache-iceberg/` | Folder ready |
| Apache Iceberg Python | [apache/iceberg-python](https://github.com/apache/iceberg-python) | `data/apache-iceberg-python/` | Folder ready |
| Apache Superset | [apache/superset](https://github.com/apache/superset) | `data/apache-superset/` | Folder ready |
| Apache Spark | [apache/spark](https://github.com/apache/spark) | `data/apache-spark/` | Folder ready |
| Apache Libcloud | [apache/libcloud](https://github.com/apache/libcloud) | `data/apache-libcloud/` | [Full history · pinned runner audit](data/apache-libcloud/ANALYSIS.md) |
| Apache Burr | [apache/burr](https://github.com/apache/burr) | `data/apache-burr/` | [Full history · pinned runner audit](data/apache-burr/ANALYSIS.md) |

Wilson's **new active Python cohort** comprises Airflow, Iceberg Python, Superset, Libcloud and Burr. Beam and Spark are no longer selected in new Wilson runs; they remain available in the workspace and earlier saved archives. The Java Apache Iceberg clone likewise remains available for historical and other team workflows, but is not part of the new Python cohort. Historical results retain their original repositories, pins and scope. The new cohort requires a fresh completed run before its results can be cited.

## Recreate the original Airflow and Beam history inputs

These instructions document the original historical study inputs; Beam is not required for new Wilson runs. Run these commands once per working copy if reproducing an original study. Each bare, blobless clone preserves the commit ancestry and trees reachable from upstream branches and tags. Git fetches file contents on demand. The `upstream.git/` directories are ignored by the team repository.

```bash
git clone --bare --filter=blob:none https://github.com/apache/airflow.git data/apache-airflow/upstream.git
git clone --bare --filter=blob:none https://github.com/apache/beam.git data/apache-beam/upstream.git
git clone --bare --filter=blob:none https://github.com/apache/burr.git data/apache-burr/upstream.git
git clone --bare --filter=blob:none https://github.com/apache/libcloud.git data/apache-libcloud/upstream.git
```

RZ's independent frozen five-repository run is preserved as [2026_12_09_v0041](Wilson/web/data/2026_12_09_v0041/run.json), with [its recorded pin manifest](Wilson/results/frozen/manifest.csv) and [original output files](Wilson/results/RZ_1209/python/). Wilson's current configured methodology and latest complete run are independently recorded in [the version catalog](Wilson/web/data/index.json). The Airflow and Beam counts below document the earlier history acquisition.

The initial snapshots were collected on 5 December 2026. The default-branch pins identify the exact ancestry counted below, even if upstream branch tips move. The group will record the final analysis range separately.

| Project | Default branch | Pinned tip | Commits reachable from pinned tip | Unique commits across all fetched refs |
| --- | --- | --- | ---: | ---: |
| Airflow | `main` | `3d1c11431dd33273b5971e257d51225fd2dbf4f2` | 43,674 | 62,302 |
| Beam | `master` | `dfa76d747fa258ed4b343b3630007be32cb768e0` | 49,369 | 113,303 |

Verify that both snapshots are present. The shallow checks should print `false`. The pinned counts should print `43674` and `49369`.

```bash
git -C data/apache-airflow/upstream.git rev-parse --is-shallow-repository
git -C data/apache-airflow/upstream.git rev-list --count 3d1c11431dd33273b5971e257d51225fd2dbf4f2
git -C data/apache-beam/upstream.git rev-parse --is-shallow-repository
git -C data/apache-beam/upstream.git rev-list --count dfa76d747fa258ed4b343b3630007be32cb768e0
```

## Acquire the two new Wilson repositories

The new Libcloud and Burr inputs use full bare clones so the offline analysis can inspect both source and history. Follow their pinned acquisition and test-runner audits: [Libcloud](data/apache-libcloud/ANALYSIS.md) (`7969fcb07ea2a0846157e55f6e5a68568de00fab`) and [Burr](data/apache-burr/ANALYSIS.md) (`d55f80c52ed98a176a2ff77f610198687e801e4f`). Reproduction requires those exact pins, not updated upstream branch tips. Both metadata files include the verified discovery-only preflight, which is not a completed RQ1 measurement. Only the audit metadata is tracked; local Git object stores remain ignored.

## Run the RQ1 test-to-module analysis

Run the analysis from the team repository root after synchronizing the environment and acquiring the Git clones.

```bash
uv run --locked python -m Wilson.scripts.main
```

The main workflow selects `apache-airflow`, `apache-iceberg-python`, `apache-superset`, `apache-libcloud` and `apache-burr` under three scan policies. Beam and Spark remain selectable in their historical archive runs, not in the new cohort. It selects test files at the pinned revision and runs the configured matching method(s); the Assertion Origin method identifies modules checked in the test's first committed version. The main script uses `languages=["python"]` to focus the source/test cohort on Python; set `languages=None` (or use an empty list) to restore the unrestricted language scope for the configured repositories. Configuration, production matching evidence and Git history remain available outside the selected languages. Reports and figures for a selected language set go to a separate directory (e.g. `Wilson/results/origin/python/`); unrestricted reports go to `Wilson/results/origin/`. Figure 0 shows the complete pinned repository's regular tracked file composition by recognised language suffix, with selected research languages hatched and all other files retained. The summary includes the assertion method's current-snapshot comparator for each mode in `rq1_snapshot_baseline`. Static assertion matching supports Python, Java, Scala, JavaScript and TypeScript. Unsupported or unresolved cases remain visible in the summary. Figure 4 shows the counts for Single, Multiple, Ambiguous, Unmatched and Review required in each exclusion mode. Figure 5 breaks each of these counts down by file-level Git timing, with 15 bars per repository. The current main script uses `csv_pairs=True` to retain one local detailed `pairs.csv` audit row per selected test file and mode, including the recorded assertion and/or Baseline heuristic evidence. Older runs with this option disabled do not contain per-file matching or timing records.

Select the matching methods in [`Wilson/scripts/main.py`](Wilson/scripts/main.py)'s `RepositoryAnalysis(...)` constructor (the current configuration runs both):

| `methods` | What executes | Conventional Python-scope output (Origin configured) |
|---|---|---|
| `["assertion", "baseline"]` | Assertion + Vic Baseline on the same cohort | `Wilson/results/origin/python/` |
| `["assertion"]` | Assertion only; Origin or Snapshot as configured | `Wilson/results/assertion/origin/python/` |
| `["baseline"]` | Vic Baseline only at the pin; no assertion matching or Origin replay | `Wilson/results/baseline/python/` |

The two standalone modes use separate output folders so older method-specific PNGs are not confused with a new run. Shared Figures 0–3 are generated once. Assertion Figure 4 (matching) and Figure 5 (timing) retain their established filenames; Baseline Figure 6 and Figure 7 use `rq1_baseline_matching_by_exclusion_mode.png` and `rq1_baseline_timing_by_exclusion_mode.png`. The selected `draw_rq1_matching` / `draw_rq1_timing` flags produce the appropriate figure for each requested method and matching chart JSON. The immutable archive records only the figures actually produced. `target_basis` controls Assertion only; Baseline always uses the fixed snapshot. The old `name_baseline=True` comparator flag is still accepted for existing callers.

**Baseline (Vic)** is an independent heuristic comparator, not the assertion Snapshot comparator. Current Baseline schema version 2 adapts Vic's stage 3.1 four ordered naming rules (same name, package initializer, underscore-to-path, import-guarded truncation) followed by stage 3.2 for unresolved conventional Python test names. It reads pinned tests using Tree-sitter, resolves explicit imports uniquely against the common eligible Python production index, and counts static calls. For the code fallback it excludes modules imported by more than 10% of that repository's unique selected Python tests across the union of modes; selects the highest rounded name similarity (≥0.60) with ties resolved by call count then path; and otherwise retains Unmatched/Ambiguous. Runtime coverage, pytest execution and a most-called-only fallback are not enabled. Test/source roots guide relative layout; paired physical subproject evidence (e.g. Airflow providers) imposes a conservative same-package restriction for both Baseline stages but not discovery or Assertion. The method proposes at most one module and never converts a heuristic link into an assertion-verified target. The same strict Git lineage and PR timing engine compares both methods, including Assertion Origin and its Snapshot comparator. PR-adjusted timing is a separate view of the same pairs; it never changes the original Git-level label. The standalone Vic workflow is left intact and may have different scope/history. **Schema version 1 archives are historical name-only Baseline results**; existing counts are never reclassified as version 2, and the surrounding archive schema remains unchanged. See [Baseline matching](MATCH.md#name-baseline-vic), [Baseline timing](TRACE.md#name-baseline-timing) and [NameBaseline](COMMON/rq1_baseline.py).

Open [the research dashboard](Wilson/index.html#results). Its single top filter selects a saved run, exclusion mode, any repository subset, one or more methods, and count/share for all result views, conclusions, report text and chart previews. The analysis reads in order: discovery and selection, matching, file-level timing plus the two pair-level timing views, then the consolidated summary. The assertion method's Origin/Snapshot selector distinguishes the primary historical comparison from the pinned-snapshot comparator (the latter better isolates the effect of heuristic matching from the observation time). Baseline retains its pinned-snapshot observation point. The dashboard labels the measured Baseline version; do not combine v1 and v2 results. Use counts or shares of the same selected files and keep unresolved outcomes in the denominator. Download the selected run’s exact original summary CSV or (locally, when saved) original per-selected-test-file pairs.csv. The visualization filters never rewrite these whole-run artifacts; public Pages removes the private detail link and file. The stage-specific audit CSV buttons instead export the selected run/repository/mode/method projection. Discovery records candidate and selection flags; Pairing lists recorded individual edges and unlinked test files; Timing retains one file-level result per selected test and method with introduction-commit evidence; PR timing lists each linked pair with raw and adjusted order and PR evidence; Summary exports the consolidated table. The detailed exports require validated local evidence and remain unavailable when not saved or recoverable. The original CSVs remain authoritative. Local audit-browser caches are rebuildable and not tracked; after a fresh clone or an older running main finishes, run `python3 Wilson/web/update_data.py` with the locally available original archives and verified discovery ledgers to rebuild them. No matching rerun is needed for saved evidence. `test_candidates` counts discovered files; `rq1_selected` counts files retained for matching. A legacy run that lacks `rq1_name_baseline` has unavailable Baseline data; version 1 of that object contains only earlier naming-rule measurements; do not join it to a different run or infer accuracy from the coverage figures.

Automatic exclusion selection recognises Airflow Breeze's explicit integration-group ignores, supported pytest options and literal ordinary pytest runner ignores from tox and GitHub Actions. Folder/file targets and supported globs are resolved against the pinned Git tree; conflicts, unsupported runner expressions and uncertain scope remain in scope. No upstream test command executes. Included and Manual are independent and unchanged. New archives carry `automaticScopePolicy="airflow-breeze-pytest-runner-v3"`; earlier v1/v2 measurements (including v007) remain historical, not measurements of this version. See [runner policy audit](Wilson/RUNNER_SCOPE_V3.md). A Baseline-only run does not make prior Assertion results current.

The new `research_exclusions={repo: [{"path": ..., "kind": "folder" or "file", "reason": ...}]}` is separate from scan policy. It excludes audited developer tooling, test-input fixtures, non-unit suites and non-Python targets from the selected RQ1 cohort in **every Wilson** mode for Wilson (and the historical adapted Baseline). Full Hybrid may explicitly re-include a Vic-selected path in its union. Vic Original applies its own independent runner roots/exclusions. Rules are literal non-overlapping paths and include stable reasons; the original detected candidates remain measurable. The dashboard shows saved and planned test roots, patterns, scan exclusions, researcher rules and their per-rule selected-candidate reduction. The matching production evidence and full Figure 0 census remain distinct. A new run is required to measure revised scope.

See [test-file detection](MATCH.md) for how tests enter RQ1 and [module matching and Git timing](TRACE.md) for how the analysis identifies targets, compares their introductions and records uncertainty. [Wilson’s RQ1 instructions](COMMON/README.md#main-repository-analysis) cover the run options. The [earlier full Airflow and Beam report](results/rq1-full/apache-airflow-and-apache-beam/SUMMARY.md) and [Top 20 pilot validation](results/rq1-pilot/apache-airflow-and-apache-beam/VALIDATION.md) document the earlier naming-based study.

Open [Wilson/index.html](Wilson/index.html) for the local research website: methodology, architecture and execution flow, rules, interactive CSV results, figures, conclusions and report-writing guidance. Its separate same-tab Flow Explorer demonstrates actual pinned-file discovery with highlighted code and an interactive classification lab. It supports English (default), Thai and Simplified Chinese. The main script refreshes its report data and flow evidence after a completed run; to reload an existing report without repeating analysis, run `python3 Wilson/web/update_data.py` (report data) or `uv run --locked python -m Wilson.web.update_flow_data` (limited detector replays and source excerpts). The website distinguishes the configured cohort from the latest complete saved results. See [Wilson/.agent](Wilson/.agent) for required methodology, data and multilingual maintenance.

### Execution performance

See [Performance audit and optimization](Wilson/PERFORMANCE.md). Main prepares offline multi-pack-index lookup metadata for fragmented local Git clones, reuses process-local Git object readers, enables conservative private persistent computation caching and collects native `performance_metrics.json` for the selected run. No scientific method, commit/PR rule or output option is disabled. The first execution still computes uncached evidence. Exact compatible cache hits accelerate subsequent runs; changed or missing evidence is checked again. Set `rq1_cache=False` to force a cold computation, `prepare_git_indexes=False` to skip lookup preparation, or `show_figures=True` to open the saved plots after reporting elapsed time. The dashboard shows native execution diagnostics under Architecture, independently of the scientific results.

### Git and pull request timing in one run

The configured `Wilson/scripts/main.py` runs all three methods and enables `draw_pair_git_timing=True`, `draw_pair_pr_adjusted_timing=True` and `csv_pr_timing=True`. Figures 8 and 9 compare raw and PR-adjusted **test–module pairs**, using the same denominator within each method/basis/mode. Figures 5 and 7 remain the selected-file views. Assertion may produce multiple verified pairs from a test; the Baseline proposes at most one. Do not compare pair shares as if they were test-file adoption rates.

`pr_mode="fetch"` in main is explicit opt-in to targeted PR acquisition for Same pairs from the configured upstream remote. `"local"` (constructor default) uses only locally available refs; `"off"` leaves the new PR measurement unavailable. Normal pinned-source fetching remains controlled separately by `allow_fetch`. PR evidence is shared across methods/modes at the same pin. A verified PR must have an identical squash tree or, for a diverged base, an exactly equivalent raw path/mode/blob delta from its unique merge base. Otherwise it remains unavailable. Only verified intra-PR Before/After moves a pair out of Same in the adjusted view; unknown, incomparable, or unavailable evidence remains Same and is disclosed separately. Raw Git Unclear and History unresolved remain unchanged. Each new archive records the PR policy, measured outcomes, exact CSV evidence and chart JSON; earlier archives are not rewritten.

### Independent runner-based discovery reference

The separate Vic-style discovery comparison now covers all five pinned repositories. Native Vic original data is preserved; a distinct runner-based replay supplies same-pin evidence for the missing repos and for the newer PyIceberg pin. It performs only the all-type test-folder census, planned exclusions and basename selection; it is not Wilson Baseline matching, PR mining or runtime pytest collection. See [Vic discovery runner audit](Wilson/VIC_DISCOVERY_AUDIT.md) for exact runner evidence, counts, caveats and the reproduction command.

For report writing, see [Discovery decision rationale](Wilson/DISCOVERY_RATIONALE.md) and the website’s Discovery scope settings and Report toolkit. These distinguish runner-derived roots and filename patterns, the Included control, supported Automatic exclusions or conservative pass-through, reviewed Manual prefixes, and the separate product-research exclusions. Report the saved mode and pin rather than the current configuration; pass-through is not a validated unit-only filter.

### Measured research data flow

The Evidence navigation contains an independent repository-selectable **Measured repository flow** chapter with directional animated dashed connectors. The Architecture section retains the conceptual execution diagram and a link to the measured chapter. The configured `json_flow_metrics=True` writes `flow_metrics.json` from the same in-memory summary rows as the CSV, with discovery, scope, matching, pair totals, Git order, PR evidence and adjusted order per repository, exclusion mode, method and observation basis. The native JSON is archived and validated against the exact same-run summary. It contains aggregate counts only. Earlier completed archives expose a labeled summary-derived projection where measured fields exist; absent PR refinement stays unavailable. The flow starts from the same saved full regular-file inventory in Figure 0 (when validated and available), then shows the selected-language subtotal and eligible source files before folder exclusions. These are different denominators; configuration and documentation files outside the selected language remain in Figure 0. This is not the illustrative Flow Explorer and is not an extra mining pass.

### Original stage CSVs

Five independent flags in `Wilson/scripts/main.py` (enabled for the configured full run) write the same research stages as the dashboard **during Python analysis**, not by interpreting the figures or reconstructing individual files from aggregate counts.

| Flag | Output file | Row unit |
| --- | --- | --- |
| `csv_discovery=True` | `discovery.csv` | Candidate test path per repository and exclusion mode, including excluded candidates and recorded reasons |
| `csv_pairing=True` | `pairing.csv` | Each verified assertion pair or Vic heuristic link; explicit no-link rows for unlinked files |
| `csv_timing=True` | `timing.csv` | Each selected test file per measured method/observation basis, including original path/commit/timing evidence |
| `csv_pr_timing=True` | `pr_timing.csv` | Each actual test–module pair per method, basis and mode, raw/adjusted order and verified PR evidence |
| `csv_method_summary=True` | `method_summary.csv` | Repository and full-cohort totals per measured method, observation basis and mode, with counts and percentages |

Files are written under the configured output directory and copied byte-for-byte to the new versioned archive when enabled. The existing raw `summary.csv`, `pairs.csv` and `test_files.csv` remain independently controlled by their legacy flags. A native CSV's `run_id` is blank until the archive version is allocated; the website's filtered download annotates that ID. Discovery uses the common Wilson cohort; standalone Vic reference counts remain a distinct cohort. Native pairing and timing exports do not treat a heuristic link as a verified assertion pair. All local stage actions prefer the native CSVs once validated and offer both the original whole-run CSV and a filtered export. For a subset summary, only the stored exact per-repository rows are aggregated. Historical archives remain unchanged and can still use the prior validated local audit projection; unavailable detailed records are not fabricated. The new stage files and their lazy adapter are not published on Pages.

### Versioned research data

`main.py` enables `RepositoryAnalysis.run(json_output_dir=.../Wilson/web/data)`. Every successful execution creates a new date-based directory such as `2026_12_09_v001/` (Europe/London day, increasing version number). [COMMON/tools_json.py](COMMON/tools_json.py) provides the reusable JSON normalization, immutable archive, atomic index and artifact digests. Each archive includes a manifest, `run.json`, selected chart JSON and exact PNG copies, and the original CSVs plus typed JSON when enabled. Disabled outputs are not copied from earlier runs; incomplete RQ1 runs remain explicitly partial.

The website reads the generated offline adapter, validates the version data and draws interactive charts exclusively from structured JSON numeric values, both in the gallery and in enlarged previews. The archive's `requestedMethods` and `completedMethods` distinguish a completed Baseline-only run from an incomplete/discovery-only run; its assertion columns are unavailable rather than zero. The Assertion report remains separately labeled, and Method comparison can select the completed Baseline-only dataset. It follows the newest complete archive by default and can select older versions. Without verified chart data, the website displays an unavailable state, not a PNG preview. The original `Wilson/results/` files and archived PNGs remain available as research evidence, not as chart rendering inputs. Legacy chart values derived from a validated summary or exact pinned Git tree are labeled separately; no values are inferred from PNG pixels. Run `uv run --locked python -m Wilson.web.legacy_census` only when legacy Figure 0 recovery is needed and the pinned local Git trees are available. The Python-scope archive `2026_12_09_v001` is a fresh Figure 0-only census at the six exact pins from the saved Origin summary, not a completed Python RQ1 run; its manifest documents the pin source.

For older complete runs that recorded the Baseline counts without separate Baseline images, export reproducible derived PNG/JSON copies without re-mining or altering the archive:

```bash
uv run --locked python -m Wilson.web.export_baseline_figures 2026_12_09_v004
```

The exporter verifies the archived summary and manifest and writes `Wilson/results/derived/2026_12_09_v004/` with provenance. The website can render the derived Baseline chart data directly from the verified older summary, explicitly labeled as derived.

For an older complete archive that did not save `pairs.csv`, recover a local **discovery-only** per-file ledger without rerunning RQ1:
```bash
uv run --locked python -m Wilson.web.export_test_files 2026_12_09_v004
```
This uses the archived settings and local pinned Git objects, verifies all saved discovery and selection counts, and writes `Wilson/results/derived/2026_12_09_v004/test_files.csv` alongside `test_files_provenance.json`. Filter by `mode`, `repo`, and `rq1_selected=True` for the matching cohort; `candidate_in_mode=True` includes all discovered candidates. There is one row per unfiltered candidate path per mode, including explicit exclusions. Do not add the three modes as if they were independent tests. This ledger does not reconstruct unrecorded matching or timing and is not published by Pages. For complete per-file matching and timing evidence, retain the original same-run `pairs.csv` from a run with `csv_pairs=True`.


### Three-method RQ1 experiment

The current Wilson configuration runs **Wilson Assertion**, **Vic Original** (its independent discovery, pairing and Vic timing), and **Full Hybrid v2** in one execution. Hybrid unions discovery and matching, evaluates both timing engines per pair, retains Vic Before/After and supplements Vic Same or History unresolved only with Wilson Before. Each method has its own denominator; historical Hybrid v1 only retimed Wilson pairs. Historical Vic Baseline v2 remains an adapted comparator, not the original workflow. See [independent Vic scope and methodology](Wilson/VIC_ORIGINAL.md) and [hybrid timing](Wilson/HYBRID_TIMING.md).

### Hosting the research website

The [GitHub Pages workflow](.github/workflows/wilson-pages.yml) packages the static website, its committed data snapshots and referenced summary CSVs and figures. It does not publish the repository root, Python source files, raw upstream Git objects, detailed mining results or other team members' folders. Methodology links in the hosted copy point to the corresponding GitHub revision.

After the team has approved public release of the website and the repository is eligible for GitHub Pages, set **Settings → Pages → Build and deployment → Source** to **GitHub Actions**. The deployment runs on pushes to `main` (or manually in **Actions → Deploy Wilson research website**). It publishes the site at the project Pages URL when successful; it does not change the repository's visibility. A private repository does not guarantee a private Pages site.

To update the hosted research results, commit the new version directory and `Wilson/web/data/index.json`, the regenerated `Wilson/web/data.js`, `Wilson/web/flow_data.js`, plus any referenced legacy summary CSVs and figures together, then push to the deployment branch. The real archive files are Git-trackable; only transient writer locks/staging directories are ignored. The workflow validates and packages the allowlisted archived data without repeating mining or inferring research timestamps from Git checkout. Optional detailed pair exports remain private to the research repository.

For open research questions and the planned validation, see the [RQ1 research notes](RQ1_RESEARCH_NOTES.md).

## Work together

Put Python modules shared by multiple project analyses in [`COMMON/`](COMMON/README.md).

- Create a branch from `main` for each change and ask a teammate to review the pull request.
- Agree on the project and language scope, test-to-production matching rules, and how commit ancestry, timestamps, merges and renames will be handled. Pilot the rules against manually checked cases before scaling the analysis.
- Record each source URL, analysed commit or range, tool version, command and corresponding report output as the analysis develops.
- Collect the metadata needed for the research question and report at project or aggregate level. Keep contributor identifiers and raw clones out of shared outputs. Consult the module lecturer before collecting or analysing any data for which the need for ethics approval is unclear.
- Keep examples of AI prompts and responses and note how the team verified the resulting suggestions, code or outputs. The group writes the report and draws its own conclusions.

## Submission

The deadline is 16:00 UK time on Monday, 11 January 2027. The group submits one ACM-format report PDF and one reproducibility ZIP containing code, necessary supporting data and repeatable commands. The two files have a combined limit of 500 MB. Each member completes IPAC by the same deadline.

The report has up to four main pages, including figures and tables, up to one page of references and one page of ethical considerations. The AI Usage and Declarations sections follow in the appendix.

See the [Moodle coursework brief and submission page](https://moodle.ucl.ac.uk/mod/assign/view.php?id=8512825).
