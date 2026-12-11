# Shared analysis modules

| Module/folder | Contents |
| --- | --- |
| [`tools_repo.py`](tools_repo.py) | `RepoControl` reads Git snapshots and applies scope rules. `RepoTestAnalysis` pairs retained test candidates with production modules and compares their file histories. |
| [`tools_match.py`](tools_match.py) | Shared `MatchTreeSitter` class for multi-language source analysis, test discovery, summaries and plotting. |
| [`tools_pattern.py`](tools_pattern.py) | `MatchPattern` discovers candidate test files at the pinned revision using repository-specific folders and basename globs. |
| [`tools_history.py`](tools_history.py) | Git file introduction and rename-history tracing. |
| [`rq1_baseline.py`](rq1_baseline.py) | `NameBaseline`, a separate Vic-derived Python heuristic comparator (ordered names + static-code fallback in v2) sharing Wilson's selected test cohort and Git introduction engine. |
| [`rq1_pilot.py`](rq1_pilot.py) | Wilson's earlier pilot RQ1 analysis for Airflow and Beam. |
| [`wilson/rq1_pilot.py`](wilson/rq1_pilot.py) | Preserved historical class-based pilot API used by RZ's independent workflow; not Wilson's current RQ1 runner. |
| [`repo_scope.py`](repo_scope.py) | Declarative per-repository scoping (`RepoScope`), Python package-root mapping, and test-stem normalization (`test_*`, `*_test`, `*_tests`). |
| [`ast_linker.py`](ast_linker.py) | Batch `git archive` source loader, static Python `ast` import & `__init__.py` re-export resolver (`ASTLinker`), 1-to-many disambiguation, and filename-vs-AST cross-validation. |

Run `uv run --locked python -m Wilson.scripts.main` from the repository root to generate the selected charts. Enable `csv_summary=True` for the summary CSV.

Additional entry points

- `uv run --locked python COMMON/rq1_pilot.py` opens Wilson's analysis.
- `uv run --locked python -m RZ.scripts.rq1_ast --repo apache-superset --repo apache-spark` runs the scoped + AST-augmented RQ1 pipeline using `COMMON/repo_scope.py` and `COMMON/ast_linker.py`.

## RepoControl

Configure a local repository by name or path, and select a Git revision. No source parser is required. The revision is resolved to a commit SHA on the first repository read and reused until the configuration changes or `clear_cache()` is called.

`RepoControl.available_repositories()` discovers the local repositories stored at `data/<name>/upstream.git` and returns their names in sorted order. It does not download repositories. `RepoControl` itself accesses one repository at a time; use `RepositoryAnalysis` for selecting and analyzing all available repositories together.

```python
from COMMON.tools_repo import RepoControl

repo = RepoControl(repo="apache-airflow", revision="HEAD", batch=True)
files = repo.get_files()
groups = repo.files_group_path()
history = repo.trace_files(["README.md"])

# Supply a custom extension set or path filter for source reading.
repo = RepoControl(repo_path="path/to/repository", extensions={".py", ".java"}, batch=True)
for path, content in repo.files_iter_contents():
    print(path)
```

`get_files()` lists all repository paths at the pinned revision, without applying folder exclusions. `files_group_path()` groups selected paths by extension; set `code_only=False` to bypass its configured filters, including folder exclusions. `files_iter_contents()` reads the selected files, using batched Git blob reads when `batch=True`. `trace_files()` delegates to the cached `GitFileHistory` tracer. For a single repository, `RepositoryAnalysis` exposes its controller as `analysis.repo_control` and the configured scanner as `analysis.matcher`. Use these shared tools directly for repository-specific operations, such as `analysis.repo_control.snapshot_sha`. Use `analysis.repository_results` after `run()` to access previously scanned records instead of calling the scanner again.

### Filename pattern discovery

`MatchPattern` accepts the same `repo`, `repo_path`, `revision`, `remote`, `allow_fetch`, `batch` and `exclude_folders` arguments. For example, Vic's PyIceberg settings can be used directly.

```python
from COMMON.tools_pattern import MatchPattern

tests = MatchPattern(
    repo="apache-iceberg-python", revision="HEAD",
    patterns=["test_*.py", "*_test.py"], test_folders=["tests"],
    exclude_folders=["tests/integration", "tests/benchmark", "tests/notebooks"],
).get_test_files()
```

In [main.py](../Wilson/scripts/main.py), `RepositoryAnalysis` accepts either shared lists or lists keyed by repository name. Each worker applies its patterns to basenames anywhere beneath its test folders. Use `["."]` for the entire repository. A repository without configured patterns uses Tree-sitter alone. The report records the discovery source separately from RQ1's evidence for a production module.

### Folder exclusions

Both ordinary and batch source reading apply the same folder exclusions before passing files to Tree-sitter. Configure exclusions with `exclude_folders`:

| Value | Behaviour |
| --- | --- |
| `None` (default) | Inspect the pinned repository's test configuration for explicit folder exclusions. |
| `[]` | Disable folder exclusions; retain the original scan of all supported files. |
| `["tests/integration", "tests/benchmark"]` | Use only these manually specified repository-relative folders; do not infer additional exclusions. |

Manual exclusions match entire folders and their descendants, not substrings of path names. For example, `tests/integration` does not exclude `tests/integration_helpers`.

```python
# Automatic exclusions from test configuration.
repo = RepoControl(repo="apache-iceberg-python", batch=True)
groups = repo.files_group_path()
print(repo.exclusion_report)

# Manually specified folders, or use [] to obtain an unfiltered source scan.
repo = RepoControl(
    repo="apache-iceberg-python", batch=True,
    exclude_folders=["tests/integration", "tests/benchmark", "tests/notebooks"],
)
```

Automatic exclusions are conservative, static evidence from supported configuration syntax:

| Configuration | Recognized evidence |
| --- | --- |
| Makefile | Explicit, literal pytest `--ignore` paths in a unit-test/default test target, within a clearly test-specific selected directory. |
| pytest configuration | Literal `norecursedirs` in test roots, and test-directory `--ignore` or supported folder-wide `--ignore-glob` patterns in `addopts`. |
| GitHub Actions | Explicit pytest unit and integration targets in run steps and directly invoked shell scripts, resolved in their working directory. Supported literal ordinary pytest `--ignore` / `--ignore-glob` targets can exclude exact test files or directories; competing ordinary/unit targets keep uncertain paths. |
| tox.ini | Supported literal pytest commands in ordinary test environments, reconciled across relevant command branches. Only their common, resolved ignore evidence is applied; unexpanded runner logic is not executed. |
| Airflow Breeze | Static AST recognition of the explicit Core/Provider integration test-group exclusion guards and their folder mapping in `dev/breeze/src/airflow_breeze/utils/run_tests.py`; supported provider directory globs are expanded against the pinned Git tree. |
| Maven `pom.xml` | Folder-wide Surefire excludes and dedicated test roots of explicitly declared integration modules in opt-in profiles. |
| Gradle settings, builds and convention plugins | Independent non-unit source sets, bound integration tasks and class filters in the projects that apply them. Java class rules require matching declarations in the actual source file. |

Configuration is read at the same pinned revision as the source code. Build/test commands are never executed. Unrecognized, dynamic or ambiguous rules are not applied. Broad or mixed production roots such as `src/` are not treated as test-only roots. A folder name containing `integration`, `benchmark` or `notebook` is not by itself sufficient evidence for automatic exclusion. Custom runners and more complex build rules may require manual exclusions. Breeze is a narrowly supported exception, not a full interpreter of its test runner. A recognized exclusion carries its source line range; unsupported syntax or conflicting explicit unit targets preserve uncertain paths. Only Automatic uses this rule; Included and the explicit Manual list remain independent. The first Breeze-aware archives recorded `automaticScopePolicy="airflow-breeze-v1"`; older archives remain historical measurements and do not establish that the current Airflow policy has run.

The Automatic parser also recognises the native `[tool.pytest]` table and supported exact `norecursedirs` paths beneath actual test directories, including literal fixture paths in a monorepo with no usable declared test root. Historical `airflow-breeze-pytest-v2` added these checks; `airflow-breeze-pytest-runner-v3` additionally records supported literal tox/CI runner exclusions. Earlier archived counts are unchanged; a new run is required to measure v3. See [runner policy audit](../Wilson/RUNNER_SCOPE_V3.md).

For PyIceberg, `pytest tests/ -m unit --ignore=tests/integration` establishes a folder exclusion. The positive unit selector and the project’s collection hook also supply evidence about individual pytest definitions in retained files. The scanner records `unit`, `non_unit` and `unknown` when it recognizes the hook and the marker declarations. A mixed file stays in the analysis. The chart still counts the Tree-sitter candidates among all retained source paths.

After source selection, `exclusion_report` records the exclusion mode, exact folder/file targets with configuration source and reason, skipped file counts and any detection notes (the legacy field name `folders` is preserved). The skipped-file total counts distinct eligible paths before scan exclusion, including overlapping rules only once; other extension/path filters still apply. Use `exclude_folders=[]` for a baseline comparison without scan exclusions.

## Local object access and execution performance

Repeated pinned historical lookups reuse bounded process-local Git batch readers. Each child uses the explicit offline Git environment; only the existing acquisition policy can download objects, after which the reader is refreshed. Missing objects are rechecked and not permanently memoized. Optional versioned evidence caches require an exact input, implementation, dependency and Git object/ref inventory match; retryable failures and unverified evidence are recomputed. They do not supply new findings or rewrite archived measurements. Wilson's optional native performance telemetry measures fresh worker spans/counters independently of RQ1 results. See [performance audit and reproduction](../Wilson/PERFORMANCE.md).

## MatchTreeSitter

Run from the repository root after `uv sync --locked`. The shared matcher analyses source code without executing it and provides reusable summary and plotting methods. Git access and repository orchestration remain separate.

Configure the source once when creating `MatchTreeSitter`. Provide either `path` (with optional `content`) or `contents`.

```python
from COMMON.tools_match import MatchTreeSitter

# Read a single local file.
matcher = MatchTreeSitter(path="path/to/test.py")
info = matcher.scan_file()

# Analyse supplied source without reading a local file (e.g. a Git blob).
matcher = MatchTreeSitter(path="tests/test_x.py", content="def test_x():\n    assert True\n")
info = matcher.scan_file()

# Recursively scan a normal working copy; paths are relative to this directory.
matcher = MatchTreeSitter(path="path/to/working-copy")
for info in matcher.scan_directory():
    print(info)

# Scan an iterable of (path, source content) pairs, including Git blobs.
matcher = MatchTreeSitter(contents=[("tests/test_x.py", "def test_x():\n    assert True\n")])
for info in matcher.scan_files():
    print(info)
```

All three scan methods accept the optional keyword `include_imports=True`. Set `include_imports=False` to skip import extraction while retaining test-function discovery and file classification (for example, `matcher.scan_files(include_imports=False)`). `scan_file()` returns a single information dictionary. `scan_directory()` and `scan_files()` yield dictionaries. The latter automatically handles a configured single file, directory, or iterable source. Use a callable that supplies a fresh iterable for repeated scans when the source is a generator (for example, `MatchTreeSitter(contents=analysis.repo_control.files_iter_contents)`).

Each scan record is a dictionary containing `path`, `language`, `imports`, `test_functions`, and `parse_error`. Import records identify the module, imported symbol, alias, local name, relative import level, and line number; `imports` is an empty list when extraction is disabled. Check file support with `MatchTreeSitter.supports_path(path)`. `scan_file()` raises `ValueError` for unsupported files, which bulk scans skip. This includes `Dockerfile.*` variants because they contain deployment configuration. `scan_directory()` also skips `.git`, `.venv`, `node_modules`, `__pycache__`, and symbolic links.

### Parser recovery

The scanner first uses the bundled grammar from `tree-sitter-language-pack==0.13.0`. When parsing fails for Go, Scala, Kotlin, TypeScript, or TSX, it retries the original source unchanged using these pinned fallback grammars.

- Go — `tree-sitter-golang==1.27.1`
- Scala — official `tree-sitter/tree-sitter-scala` at `5bcbc364dd22214a2b7266da7fb9f8150846845a` (0.26.15)
- Kotlin — `fwcd/tree-sitter-kotlin` at `d6af96d2e23ef0a8ff5ab512864378cf08fba311`
- TypeScript/TSX — the `inth3shadows/tree-sitter-typescript` fork at `efefd6db2125863d6ba36450ac7071ab0ac864e9`

Two narrow parser-input recoveries are also available: literal NUL-only quoted strings in JavaScript/TypeScript are represented by equivalent Unicode escapes, and Scala soft-keyword identifiers are backquoted only in confirmed annotation argument, function call, or bound-variable reference contexts. A recovery is accepted only if the entire source parses successfully. The original repository bytes, extracted identifier text and source line numbers are retained; custom Scala interpolators are not rewritten.

When recovery succeeds, the record includes an optional `recovered_with` field identifying the fallback parser or parser-input adjustment. For unresolved syntax errors, `parse_error` reports up to three source locations. The record may retain partial import and test evidence extracted from intact syntax. Source dependency versions are fixed in `uv.lock`. A fresh installation may require a native C compiler and build toolchain to compile the pinned grammar bindings.

### Incomplete fixtures and templates

An unresolved parse failure with positive artifact evidence is marked with `non_runnable_reason` rather than treated as an ordinary compatibility error in repository statistics. Rules currently recognize IDE completion fixtures with caret markers inside error nodes, unexpanded Maven archetype package placeholders, and editor display examples with explicit editable/read-only section markers. Ordinary valid source files in fixture or example directories remain eligible. The parser diagnostic is retained and these artifacts are not used as test-to-production evidence.

Test functions and imports provide candidate evidence. Callers supply source snapshots, resolve test-to-production-file relationships, and perform Git history analysis to establish when tests were created.

### Detailed CSV export

Call `matcher.export_csv(records, repo="apache-airflow", revision="<commit SHA>")` directly to write one row per analyzed file. If existing records are supplied, the matcher does not scan the source again. The default destination is `<repo>_scan.csv` beside the calling script (or `scan_results.csv` if no repository name was supplied). Set `output_path` to override the destination; relative paths are also resolved from the caller directory. This remains a shared matcher feature; the main repository-analysis workflow offers an aggregate summary CSV and an optional RQ1 pairs CSV.

The CSV retains repository/revision, file path, language, the four mutually exclusive file statuses, test function and import counts, complete JSON arrays of test names and import records, parser recovery information, and diagnostic reasons. Set `include_imports=False` to omit the `import_count` and `imports` columns (and skip import extraction if scanning internally). Unresolved files may retain partial evidence; restrict test function totals to rows with `file_status=test_candidates`. `test_path` is populated only for candidate test files. Pass an optional `test_history` mapping from test paths to `FileHistoryInfo` dictionaries to populate `test_sha`, `test_author_date`, `test_commit_files`, and `test_history_note`. The matcher itself does not read Git history. Test-to-production pair paths are not inferred by this export.

### Git file history

`COMMON.tools_history.GitFileHistory(repo_path, revision)` works with a local Git repository, including bare repositories, and pins the supplied revision. `trace_files(paths)` returns a dictionary mapping repository-relative paths to their introduction commit information; `trace_file(path)` returns the information for one file. The author date uses Git's `%as` calendar date format. The `commit_files` count uses changed path entries, with uniquely paired identical-content renames counted once; edited renames count as two path entries. The history records describe introduction of the *file lineage*, not necessarily the first appearance of a test function. Exact renames and bounded similarity-based rename checks are used to trace earlier paths. Ambiguous origins are left blank rather than assigned an arbitrary commit, with an explanation in `test_history_note`.

Use `RepoControl.trace_files()` or `GitFileHistory.trace_files()` directly when detailed Git history is required, and pass its result into the shared matcher's detailed CSV export. The main repository-analysis workflow mines file history when an RQ1 output is requested. Custom source contents have no verified Git history.

## Main repository analysis

Run the main script from the repository root with `uv run --locked python -m Wilson.scripts.main`. The short `Wilson/scripts/main.py` entry point imports `RepositoryAnalysis` from `repository_analysis.py`; `analysis_outputs.py` contains the CSV and comparison chart rendering. `RepositoryAnalysis` coordinates the shared tools and scans repositories in parallel (up to `max_workers`). The main process stores the active-mode scan results in `analysis.repository_results`, keyed by repository name, with the pinned commit SHA, repository path, file scan records, summary statistics, and exclusion report. By default, `include_imports=False` skips import extraction in this workflow; set `include_imports=True` to collect import evidence in the cached records without changing the file or test counts.

Omitting `repo`, or specifying `repo=None`, `repo=[]`, or `repo=""`, automatically selects all locally available repositories from `data/<name>/upstream.git`. A supplied `repo_path` overrides this empty selection and analyzes just that custom repository. Pass a name or list of names to limit the analysis to particular repositories.

The new Wilson main entry point explicitly selects five names: `apache-airflow`, `apache-iceberg-python`, `apache-superset`, `apache-libcloud` and `apache-burr`. The previously studied `apache-beam` and `apache-spark`, and Java `apache-iceberg`, remain available to other callers and earlier saved archives, but are not part of new Wilson Python runs. Do not present historical counts as measurements of the new cohort. Consult the pinned [Libcloud](../data/apache-libcloud/ANALYSIS.md) and [Burr](../data/apache-burr/ANALYSIS.md) runner/source audits for the exact new filename roots, scan exclusions and research rules; neither audit claims a completed RQ1 measurement.

For repositories stored elsewhere, pass a dictionary of report names and local Git paths. Those names also select per-repository settings. Each repository uses its local `HEAD` by default. A partial clone can retrieve missing Git objects by their IDs. Set `remote` to a configured Git remote name for all repositories, or use a dictionary for individual overrides. Repositories omitted from that dictionary use their own Git configuration.

`main.py` sets `allow_fetch=False` to rerun the analysis using only Git objects already in each local repository. A missing source file required for the snapshot scan stops that scan. Missing historical evidence can leave RQ1 results unresolved. Set `allow_fetch=True` to let workers download missing objects on demand for the same pinned commit. This is the default for callers constructing `RepositoryAnalysis`. Both settings run the analysis again.

```python
analysis = RepositoryAnalysis(
    repo={"library": "/projects/library", "service": "/mirrors/service.git"},
    remote={"service": "upstream"},
    batch=True,
)
```

`RepositoryAnalysis` accepts the same exclusion settings as `RepoControl`: `None` enables automatic exclusions by default, `[]` disables them, and a list applies manual exclusions to every selected repository. A mapping provides repository-specific settings; omitted repositories use automatic detection and an empty list disables exclusions for that repository. For custom source contents, no Git configuration is discovered; manual folder exclusions can still filter the supplied repository-relative paths.

Use `languages=["python"]` or `languages=["python", "java"]` to restrict the source/test discovery cohort in every exclusion mode. Names are stripped, lowercased and de-duplicated; `None`, `[]` and lists containing only blank strings leave the original unrestricted discovery behaviour unchanged. JavaScript includes `.js` and `.jsx`; TypeScript includes `.ts` and `.tsx`. Unknown non-blank language names are rejected. This setting filters the input to both discovery detectors, not the configuration, production declarations, fixtures or Git history used as supporting evidence during RQ1. Python-only discovery identifies candidate Python test files statically; it does not execute a test runner or claim complete runtime collection.

The separate `production_include_folders` constructor argument controls which source files RQ1 can consider as targets for those tests. The default is empty. For example, `production_include_folders={"library": ["src/listeners/spec"]}` makes ordinary source files under that exact directory eligible in all three modes for `library`. A new excluded directory below it, such as `src/listeners/spec/fixtures/`, still requires its own exception. Adding an eligible file requires assertion or historical evidence before RQ1 can count a verified pair. Record any supplied prefixes alongside the snapshot SHA when reporting a comparison.

Set `research_exclusions={repo: [{"path": "dev/example/tests", "kind": "folder", "reason": "developer_tooling"}]}` on `RepositoryAnalysis` to specify an independently justified test-only research perimeter. The mapping also accepts exact file rules and is applied equally to all modes and both matching methods. Paths are explicit and disjoint; reason codes represent the audit. It does not modify the language census or remove unrelated production evidence.

Set `auto_detect_production_modules=True` on `RepositoryAnalysis` to check directory-filtered Python files for explicit Hatch wheel membership and a resolved use by a production caller in the same wheel. It defaults to `False`. With `csv_summary=True` and `csv_RQ1=True`, the summary includes the recovered paths and their evidence in `rq1_recovered_modules`. [Implemented rules and measured effects](../MATCH.md#automatic-recovery-of-directory-filtered-python-modules)

Set `methods=["assertion", "baseline"]` to run both independent matching methods (the current `main.py` configuration), `methods=["assertion"]` for assertion only, or `methods=["baseline"]` for the independent Vic-derived `NameBaseline` only. Baseline-only skips all assertion matching and Origin replay, keeps assertion columns absent, and always observes pinned snapshot names and source. The legacy `name_baseline=True` flag still enables both methods for older callers; omitting method options retains assertion-only behavior. The constructor's `name_baseline_source_folders` and `name_baseline_test_folders` accept per-repository roots for relative-layout hints; the latter defaults to the configured discovery test folders. These hints do not change the selected tests or shared production index. A verified corresponding physical subproject restricts candidates for Baseline only. The four ordered name rules apply at the pinned snapshot, with a uniquely resolved explicit import guard for truncation. Baseline schema v2 adds Tree-sitter static import and call evidence for unresolved names, excludes helpers imported by more than 10% of a repository’s unique selected Python tests across the union of modes, and selects rounded name similarity ≥0.60 (tie: more calls, then lexical path). No runtime coverage, pytest or most-called-only fallback is enabled. Heuristic links remain independent of verified assertion checks. Baseline schema v1 archives retain earlier name-only measurements, while the outer archive schema remains unchanged. Both methods use the shared PR engine; raw Git timing never changes. Explicit `pr_mode="fetch"` fetches needed PR refs, `"local"` is offline and `"off"` leaves refinement unmeasured. See [shared PR timing](../TRACE.md#shared-pr-timing-and-adjusted-pair-view). [Naming rules](../MATCH.md#name-baseline-vic) · [Timing rules](../TRACE.md#name-baseline-timing).

```python
from Wilson.scripts.main import RepositoryAnalysis

if __name__ == "__main__":
    analysis = RepositoryAnalysis(
        repo=None, batch=True, max_workers=2,
        languages=["python"],  # Source/test cohort only; evidence remains repository-wide.
        exclude_folders=None,  # Active scan mode: automatic exclusions.
        include_imports=False,
    )
    analysis.run(
        csv_summary=True,
        draw_languages=True,
        draw_files=True,
        draw_exclusions=True,
        draw_test_exclusions=True,
        draw_rq1_matching=True,
        draw_rq1_timing=True,
        csv_RQ1=True,
        manual_exclude_folders={
            "apache-airflow": ["airflow-core/tests/integration"],
            "apache-iceberg-python": ["tests/integration", "tests/benchmark", "tests/notebooks"],
        },
        output_dir="Wilson/results",
    )
```

`run()` returns the summary mapping for the active mode. Set `csv_summary=True` to write one `summary.csv` for all repositories. Each of the six chart switches defaults to `False` and independently enables its figure when set to `True`. Figure 0 (`draw_languages=True`) uses the full pinned regular-file inventory before language and folder exclusions. It counts recognized source-language suffixes, groups all other tracked files under Other, and hatches segments for explicitly selected research languages (no hatching when unrestricted). If an `output_dir` is supplied, the CSV and PNG files are saved in that directory; without one, the CSV defaults to `Wilson/results` and charts remain in memory. The active scan and comparison scans reuse cached data at the pinned commit SHA; a new revision or `clear_cache()` discards the collected data. One repository or `max_workers=1` runs sequentially.

Optional `json_output_dir` enables a versioned archive of the exact outputs from the call, without changing the return value or rerunning the analysis. The reusable [`JsonRunArchive`](tools_json.py) normalizes typed data and publishes a date/version folder with `run.json`, manifest digests, chart JSON/PNG copies, and CSV/JSON pairs for enabled exports. Wilson's main workflow passes `Wilson/web/data`; other callers can choose their own root or leave the option unset. Results remain separated by language cohort, basis and exclusion mode.

### Summary CSV

`summary.csv` contains one row per repository and each of the three comparison modes (`included`, `automatic`, `manual`). The `active` column is `True` for rows representing the active scan policy and `False` otherwise; identical comparison policies may share an active result. When that policy differs from all three comparison policies, an additional row with `mode=active` represents it.

The original counts cover retained source files in the selected language cohort (or the unrestricted discovery population). Four file status counts sum to `total`. When a language cohort is explicitly selected, the `languages` column records its normalised names as a JSON list. The additional fields describe how the selection was made.

| Fields | Interpretation |
| --- | --- |
| `scope_status` | `baseline` for the unfiltered scan. `not_configured` and `configured_empty` distinguish missing manual input from an explicit empty list. `applied`, `partial_match` and `no_eligible_match` describe rule hits. `unresolved_rule` marks a selector that could not establish an exclusion. `no_supported_rule` and `incomplete_evidence` flag missing rules and incomplete configuration evidence. |
| `scope_rules`, `scope_notes` | JSON containing rule sources, reasons, targets, eligible path counts, positive suite evidence and unresolved cases. Overlapping targets count once in `excluded_files`. |
| `excluded_in_both`, `excluded_only_in_mode` | Exact path-set overlap and unique removals for the automatic and manual modes. Blank when manual settings were omitted. |
| `pytest_*_items`, `pytest_mixed_files` | Static counts of named Python test definitions classified by the recognized marker policy and files containing both unit and non-unit definitions. Blank if no definitions were classified. Parameterized invocations and upstream test runs are outside these counts. |
| `rq1_*` | With `run(csv_summary=True, csv_RQ1=True)`, the same CSV includes selected tests, matching outcomes (including multiple modules and review cases), known and unresolved file origins, and timing counts for every selected repository. `rq1_unsupported_language` is the subset of review-required files whose language has no assertion matcher. |
| `research_scope_excluded_files`, `research_scope_rules` | Count and per-rule exact path/kind/reason/excluded-files evidence for the shared research selection. Sum of rule counts equals the research count; it is part of the candidate-to-RQ1-scope reduction, not an additional raw-scan exclusion. Older entries without the fields are unavailable. |
| `rq1_snapshot_baseline` | Assertion observation-point comparator for the same cohort when the primary basis is Origin. This is not the Vic-derived naming method. |
| `rq1_name_baseline` | Separate versioned JSON object when Baseline timing is enabled: `selected` (equals `rq1_selected`); `linked`, `ambiguous`, `unmatched`, `unsupported` sum to selected; `before`, `same`, `after`, `unclear`, `history_unresolved` and the separate `rule_counts` sum to linked (four name rules in `schemaVersion: 1`; the same four plus `similar_name` in `schemaVersion: 2`). Historical version-1 counts are not relabeled or recomputed. Supplemental `pr` order counts sum to same. Missing field means unavailable, never zero. |

When `json_flow_metrics=True` (enabled in the main entry point), the runner requires `csv_summary=True` and `csv_RQ1=True`, and emits `flow_metrics.json` from the same typed cached summary rows. The website's measured repository-flow visualization reads these aggregate metrics. The archive validates exact equivalence with the summary; separate file and pair denominators and missing PR stages are preserved.

The fourth and fifth figures both request RQ1 analysis. Set `csv_RQ1=True` with `csv_summary=True` for an aggregate RQ1 export, or `csv_pairs=True` to inspect individual test files. All requested outputs share one RQ1 comparison per repository, using each exclusion mode’s retained test-path dictionary and the pinned production snapshot. See the [RQ1 guide](../TRACE.md) for matching evidence, timing and CSV field definitions.

Five independent stage switches (all default `False` on `RepositoryAnalysis.run()`) provide native CSV evidence corresponding directly to the research dashboard. `csv_discovery=True` writes `discovery.csv` from cached scan records without requesting RQ1. `csv_pairing=True` writes `pairing.csv` (one row per verified pair/heuristic link, plus explicit no-link records). `csv_timing=True` writes `timing.csv` (one selected test file per measured method and observation basis). `csv_method_summary=True` writes `method_summary.csv` with exact per-repository and full-cohort counts and percentages by exclusion mode, method and observation basis. Pairing and timing share a single detailed RQ1 comparison; method summary can use its aggregate metrics without collecting detailed rows. These switches do not require `csv_summary` or `csv_pairs`. The `csv_pr_timing=True` switch writes `pr_timing.csv` with one row per actual pair and original/adjusted labels and PR evidence. The main entry point enables all five. The original files are copied unchanged into enabled versioned archives and use blank `run_id` before version allocation. The local dashboard validates their pin, cohort and counts before offering the original whole-run file and filtered download; older archives retain their original export behavior. See [the stage CSV table](../README.md#original-stage-csvs). All stage sources and their detail adapters are local/private.

With `csv_pairs=True`, a new run also captures the `test_files.csv` discovery ledger from the same cached scans. It lists each included candidate path for each mode, whether it survived that mode and whether it entered RQ1, detector evidence and explicit exclusion reasons. This is an output-only operation; no second mining pass is needed. The detailed archive remains local/private.

The current main script sets `csv_pairs=True` to write `pairs.csv` to the output directory, and set `csv_summary=True` to also write the summary. The detailed CSV identifies the repository, snapshot, mode and test path. Each row records the available module evidence, introduction commits and timing status. The summary, timing chart and optional CSV use the same analysis. File order describes the earliest identifiable Git additions. A code move, a split or a same-commit introduction may require separate historical interpretation.

To reproduce a multi-repository scan, pass the CSV’s repo-to-SHA mapping as `RepositoryAnalysis(revision=pins, ...)` and use the same manual settings. An explicit mapping must cover every selected repository.

The graph CLI (`uv run --locked python -m Wilson.scripts.graph_test_files`) also selects all locally available repositories by default; pass `--repo <name>` one or more times to choose a subset. Folder exclusions default to automatic detection. Use `--no-exclusions` for the original unfiltered baseline, or repeat `--exclude-folder <path>` for manual exclusions applied to every selected repository (these options are mutually exclusive).

```sh
uv run --locked python -m Wilson.scripts.graph_test_files --repo apache-iceberg-python --no-exclusions
uv run --locked python -m Wilson.scripts.graph_test_files --repo apache-iceberg-python --exclude-folder tests/integration --exclude-folder tests/benchmark
```

### Shared matcher summaries and charts

The shared matcher retains its individual chart and category switches. Summarize scan records once and reuse the resulting dictionary for any number of charts:

```python
summary = MatchTreeSitter.summarize_records(matcher.scan_files())
# {"files": {"test_candidates": ..., "other_parsed": ...,
#            "parse_errors": ..., "incomplete_artifacts": ...},
#  "test_functions": ...}

figures = MatchTreeSitter.graph_results(
    {"repo": summary},
    draw_files=True,
    draw_functions=True,
    draw_test_candidates=True,
    draw_other_parsed=False,
    draw_parse_errors=True,
    draw_incomplete_artifacts=False,
    output_dir="results",
)
```

`draw_files` and `draw_functions` independently enable file and test-function charts and default to `True` and `False`, respectively. Each file category has its own boolean switch, which defaults to `True`. Set `draw_test_candidates`, `draw_other_parsed`, `draw_parse_errors`, or `draw_incomplete_artifacts` to `False` to omit that category. Setting all four category switches to `False` skips the file chart. Test-function counts include candidate functions only from fully parsed files, excluding unresolved parse failures and incomplete artifacts. Repository labels on the X-axis are vertical. Counts describe the selected source files after folder exclusions, not the complete repository inventory or a verified unit-test count.

The charts use Seaborn: `sns.histplot()` with weighted categorical counts for the stacked file chart, and `sns.barplot()` for the test-function chart. `MatchTreeSitter.graph_results()` returns their underlying Matplotlib `Figure` objects in a dictionary keyed by `files` and/or `functions`. If `output_dir` is supplied, the selected figures are also saved as `test_file_counts.png` and `test_function_counts.png`. Plotting uses the supplied summaries without rescanning repository files.

### Main exclusion comparison charts

`RepositoryAnalysis` can also compare three independent folder-selection modes at the same pinned commit SHA. Its grouped Seaborn bar chart shows the **retained** source file count for each mode:

| Bar | Count |
| --- | --- |
| No exclusions | All supported source files, without folder exclusion (`exclude_folders=[]`). |
| Automatic exclusions | Source files retained after static test-configuration-based exclusions (`exclude_folders=None`). |
| Manual exclusions | Source files retained after applying the specified manual folders. |

Each count is the sum of the four file classification counts for that mode, not the number of excluded files, the number of tests, or the full inventory of every tracked file. Pass a list of manual folders to compare the same manual policy across repositories, or a mapping for repository-specific manual folders. A repository omitted from an explicit comparison mapping uses no manual exclusions. If `manual_exclude_folders` is omitted altogether, the comparison uses the manually selected folders from the active analysis configuration; when no manual policy is available, the charts mark the baseline-height manual bar as unset.

```python
analysis = RepositoryAnalysis(repo="apache-iceberg-python", batch=True)
analysis.run()
manual_folders = ["tests/integration", "tests/benchmark", "tests/notebooks"]
# Draw the three file-count charts.
figures = analysis.graph_results(
    draw_files=True, draw_exclusions=True,
    draw_test_exclusions=True,
    manual_exclude_folders=manual_folders,
    output_dir="results",
)
```

For example, at PyIceberg commit `9abf5b1919f5767b8bd70a8fc9135183a7026257`, the expected retained counts for the above three policies are **233**, **212**, and **204** files respectively.

`RepositoryAnalysis.graph_results(draw_exclusions=True)` includes the source comparison figure under the `exclusions` key and saves it as `folder_exclusion_counts.png` when `output_dir` is set.

Call `analysis.compare_exclusions(manual_exclude_folders=...)` directly to collect the comparison results. Full results are cached in `analysis.exclusion_comparison_results[repo]`, keyed by `included`, `automatic`, and `manual`. Each entry is a `RepositoryResult` for that mode, pinned to the active analysis's commit. The comparison reuses matching active results and identical policies (such as a manual empty list and the no-exclusions baseline), scans only missing policies, and reuses the resulting cache when redrawing or exporting the summary. It does not change the active `analysis.repository_results` or the ordinary file chart.

#### Test file classification by exclusion mode

`RepositoryAnalysis.graph_results(draw_test_exclusions=True)` draws **Test files by exclusion mode** as a grouped, stacked bar chart with three bars per repository (no exclusions, automatic exclusions, and manual exclusions). The Y-axis is **Files**. Each bar shows Others, Test files, Parse errors, and Incomplete files. With filename patterns configured, both this chart and the ordinary file-count chart split Test files into green (both detectors), teal (Tree-sitter only), and yellow (path pattern only). The candidate subtotal is the sum of these three segments and matches the discovery counts in the summary CSV. The total stack height is the number of retained source files for that mode. Candidate counts precede RQ1 method-level filtering. The charts use the same cached scan results.

The PyIceberg commit and policies in the preceding example yield these stack heights and Test files segments:

| Mode | Total files | Test files segment |
| --- | ---: | ---: |
| No exclusions | 233 | 119 |
| Automatic exclusions | 212 | 99 |
| Manual exclusions | 204 | 92 |

To request this figure alongside the other charts, set `graph_results(draw_test_exclusions=True, ...)`. The returned figure uses the `test_exclusions` key and is saved as `test_file_exclusion_counts.png` if an `output_dir` is supplied.

#### Module matching and Git timing by exclusion mode

For Assertion, Figure 4 shows the five matching statuses for each exclusion mode. The fifth figure places repositories in a single column. Within each repository, the three mode groups run down the page, with five horizontal bars per group. Each bar breaks one matching status down by file-level Git timing. The `Unresolved` segment retains files with insufficient evidence. The five bars for a mode sum to `rq1_selected`. Add `rq1_scope_excluded_files` to reconcile this number with the third figure. For PyIceberg in automatic mode, 92 selected files plus 7 files outside RQ1 scope account for all 99 test candidates.

The main workflow enables all six chart switches. Set `csv_summary=True` to also export the summary. Both `RepositoryAnalysis.run()` and `RepositoryAnalysis.graph_results()` accept the following switches.

| Switch | `run()` default | `graph_results()` default | Returned figure key | Output PNG |
| --- | --- | --- | --- | --- |
| `draw_languages` | `False` | `False` | `languages` | `repository_language_composition.png` |
| `draw_files` | `False` | `True` | `files` | `test_file_counts.png` |
| `draw_exclusions` | `False` | `True` | `exclusions` | `folder_exclusion_counts.png` |
| `draw_test_exclusions` | `False` | `True` | `test_exclusions` | `test_file_exclusion_counts.png` |
| `draw_rq1_matching` | `False` | `False` | `rq1_matching` | `rq1_matching_by_exclusion_mode.png` |
| `draw_rq1_timing` | `False` | `False` | `rq1_timing` | `rq1_timing_by_exclusion_mode.png` |
| `draw_pair_git_timing` | `False` | `False` | `pair_git_timing` | `rq1_pair_git_timing.png` |
| `draw_pair_pr_adjusted_timing` | `False` | `False` | `pair_pr_adjusted_timing` | `rq1_pair_pr_adjusted_timing.png` |

The shared `MatchTreeSitter.graph_results()` and the standalone graph CLI still support the separate test-function chart and detailed file-category switches.

For method-specific output, the shared Figures 0–3 are rendered once. Figure 4/5 are Assertion matching/timing and Figure 6/7 are Baseline matching/timing (all selected-file denominator). Figures 8/9 use the same actual pair denominator per method and basis before/after verified PR refinement, not selected files. The archive lists `requestedMethods`, `completedMethods` and the actual figure outputs. `rq1Complete` retains assertion-complete semantics; a complete Baseline-only run is a distinct measured method run, not missing data.

- `rq1_vic_hybrid.py`: independent Vic chronological earliest-add and PR timing adapter; historical Hybrid v1 retimes Wilson pairs.
- `rq1_hybrid_union.py`: active Full Hybrid v2 discovery/link union and asymmetric Before supplementation, with stdlib validation in `hybrid_union_contract.py`. See [hybrid methodology](../Wilson/HYBRID_TIMING.md).

- `rq1_vic_original.py`: independent Vic original scope, direct standalone name/code functions, and Vic chronology; see [three-method design](../Wilson/VIC_ORIGINAL.md).
