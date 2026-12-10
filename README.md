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
| Apache Airflow | [apache/airflow](https://github.com/apache/airflow) | `data/apache-airflow/` | Final Python RQ1 cohort |
| Apache Beam | [apache/beam](https://github.com/apache/beam) | `data/apache-beam/` | Historical workspace inventory |
| Apache Burr | [apache/burr](https://github.com/apache/burr) | `data/apache-burr/` | Final Python RQ1 cohort |
| Apache Iceberg | [apache/iceberg](https://github.com/apache/iceberg) | `data/apache-iceberg/` | Java/Scala; outside Python RQ1 |
| Apache Iceberg Python | [apache/iceberg-python](https://github.com/apache/iceberg-python) | `data/apache-iceberg-python/` | Final Python RQ1 cohort |
| Apache Libcloud | [apache/libcloud](https://github.com/apache/libcloud) | `data/apache-libcloud/` | Final Python RQ1 cohort |
| Apache Superset | [apache/superset](https://github.com/apache/superset) | `data/apache-superset/` | Final Python RQ1 cohort |
| Apache Spark | [apache/spark](https://github.com/apache/spark) | `data/apache-spark/` | Historical workspace inventory |

Wilson's final Python RQ1 cohort is Airflow, Superset, Iceberg Python, Libcloud and Burr. Beam, Spark and the Java Apache Iceberg repository remain in the workspace inventory for historical and other team workflows but are excluded from new Wilson runs. Historical six-repository results retain their original scope. The exact final pins are recorded in [the frozen manifest](Wilson/results/frozen/manifest.csv).

## Recreate the upstream history inputs

Run these commands once per working copy. Each bare, blobless clone preserves the commit ancestry and trees reachable from upstream branches and tags. Git fetches file contents on demand. The `upstream.git/` directories are ignored by the team repository.

```bash
git clone --bare --filter=blob:none https://github.com/apache/airflow.git data/apache-airflow/upstream.git
git clone --bare --filter=blob:none https://github.com/apache/beam.git data/apache-beam/upstream.git
git clone --bare --filter=blob:none https://github.com/apache/burr.git data/apache-burr/upstream.git
git clone --bare --filter=blob:none https://github.com/apache/libcloud.git data/apache-libcloud/upstream.git
```

The final cohort's exact commit pins, default branches and freeze date are in [the frozen manifest](Wilson/results/frozen/manifest.csv). The Airflow and Beam counts below document the earlier history acquisition; they are not the final RQ1 pins.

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

## Run the RQ1 test-to-module analysis

Run the analysis from the team repository root after synchronizing the environment and acquiring the Git clones.

```bash
uv run --locked python -m Wilson.scripts.main
```

The main workflow explicitly selects `apache-airflow`, `apache-burr`, `apache-iceberg-python`, `apache-libcloud` and `apache-superset` under three exclusion settings. It selects test files at the frozen revisions in [the manifest](Wilson/results/frozen/manifest.csv) and identifies the modules checked in their first committed versions. The main script uses `languages=["python"]` to focus the source/test cohort on Python; set `languages=None` (or use an empty list) to restore the unrestricted language scope for the configured repositories. Airflow, Iceberg Python and Superset use automatic exclusions as the active policy. Libcloud and Burr have no supported automatic rules, so their reviewed manual unit-suite lists also define the active policy; the exact lists are in `Wilson/scripts/main.py`. Configuration, production matching evidence and Git history remain available outside the selected languages. Reports and figures for a selected language set go to a separate directory (e.g. `Wilson/results/origin/python/`); unrestricted reports go to `Wilson/results/origin/`. Figure 0 shows the complete pinned repository's regular tracked file composition by recognised language suffix, with selected research languages hatched and all other files retained. The summary includes the assertion method's current-snapshot comparator for each mode in `rq1_snapshot_baseline`. Static assertion matching supports Python, Java, Scala, JavaScript and TypeScript. Unsupported or unresolved cases remain visible in the summary. Figure 4 shows the counts for Single, Multiple, Ambiguous, Unmatched and Review required in each exclusion mode. Figure 5 breaks each of these counts down by file-level Git timing, with 15 bars per repository. To inspect original and current test-to-module links side by side, enable `csv_pairs=True` in the call to `RepositoryAnalysis.run()`.

**Baseline (Vic)** is a separate naming-based comparator, not the assertion Snapshot comparator. It applies Vic's four ordered file-naming rules (same name, package initializer, underscore-to-path, truncation with an explicit import guard) at the pin to exactly the files selected by the shared discovery workflow for each mode. Test/source roots guide relative-layout disambiguation rather than re-filtering the population. It proposes at most one Python module and never converts a name link into an assertion-verified target. The same Git lineage and timing engine compares both methods; local, independently validated PR evidence for Same pairs is reported separately and never changes the Git-level label. The existing Vic workflow is left intact. See [Baseline matching](MATCH.md#name-baseline-vic), [Baseline timing](TRACE.md#name-baseline-timing) and [NameBaseline](COMMON/rq1_baseline.py).

Open [Method comparison](Wilson/index.html#method-comparison) to select a saved run, exclusion mode, any subset of repositories and either or both methods. The assertion method's Origin/Snapshot selector distinguishes the primary historical comparison from the pinned-snapshot comparator (the latter better isolates the effect of the name-matching heuristic from the observation time). Baseline retains its pinned-name observation point. Use counts or shares of the same selected files and keep unresolved outcomes in the denominator. Export the selected comparison as a derived JSON view of the saved run and filters, not a new mining result. A legacy run that lacks `rq1_name_baseline` has unavailable Baseline data; do not join it to a different run or infer accuracy from the coverage figures.

See [test-file detection](MATCH.md) for how tests enter RQ1 and [module matching and Git timing](TRACE.md) for how the analysis identifies targets, compares their introductions and records uncertainty. [Wilson’s RQ1 instructions](COMMON/README.md#main-repository-analysis) cover the run options. The [earlier full Airflow and Beam report](results/rq1-full/apache-airflow-and-apache-beam/SUMMARY.md) and [Top 20 pilot validation](results/rq1-pilot/apache-airflow-and-apache-beam/VALIDATION.md) document the earlier naming-based study.

Open [Wilson/index.html](Wilson/index.html) for the local research website: methodology, architecture and execution flow, rules, interactive CSV results, figures, conclusions and report-writing guidance. Its separate same-tab Flow Explorer demonstrates actual pinned-file discovery with highlighted code and an interactive classification lab. It supports English (default), Thai and Simplified Chinese. The main script refreshes its report data and flow evidence after a completed run; to reload an existing report without repeating analysis, run `python3 Wilson/web/update_data.py` (report data) or `uv run --locked python -m Wilson.web.update_flow_data` (limited detector replays and source excerpts). The website distinguishes the configured cohort from the latest complete saved results. See [Wilson/.agent](Wilson/.agent) for required methodology, data and multilingual maintenance.

### Versioned research data

`main.py` enables `RepositoryAnalysis.run(json_output_dir=.../Wilson/web/data)`. Every successful execution creates a new date-based directory such as `2026_12_09_v001/` (Europe/London day, increasing version number). [COMMON/tools_json.py](COMMON/tools_json.py) provides the reusable JSON normalization, immutable archive, atomic index and artifact digests. Each archive includes a manifest, `run.json`, selected chart JSON and exact PNG copies, and the original CSVs plus typed JSON when enabled. Disabled outputs are not copied from earlier runs; incomplete RQ1 runs remain explicitly partial.

The website reads the generated offline adapter, validates the version data and draws interactive charts exclusively from structured JSON numeric values, both in the gallery and in enlarged previews. It follows the newest complete archive by default and can select older versions. Without verified chart data, the website displays an unavailable state, not a PNG preview. The original `Wilson/results/` files and archived PNGs remain available as research evidence, not as chart rendering inputs. Legacy chart values derived from a validated summary or exact pinned Git tree are labeled separately; no values are inferred from PNG pixels. Run `uv run --locked python -m Wilson.web.legacy_census` only when legacy Figure 0 recovery is needed and the pinned local Git trees are available. The Python-scope archive `2026_12_09_v001` is a fresh Figure 0-only census at the six exact pins from the saved Origin summary, not a completed Python RQ1 run; its manifest documents the pin source. The frozen five-repository cohort is archived as `2026_12_09_v0041` with its results in `Wilson/results/RZ_1209/python/`; earlier complete archives retain their original scope.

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
