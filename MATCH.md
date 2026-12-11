# How RQ1 finds test files and matches them to production modules

The flow below describes test discovery and the snapshot matching baseline. The primary RQ1 run uses the same selected files and matches their original test source. [Targets at test creation](TRACE.md#primary-method-targets-at-test-creation)

```mermaid
flowchart TD
    A["Pin the revision and list supported source paths and configured filename matches"] --> B{"Does the chosen mode exclude this path?"}
    B -->|Yes| X["Count the path as skipped by the test-file scan"]
    B -->|No| P1{"Is a Tree-sitter grammar available for this path?"}
    P1 -->|Yes| C{"Did parsing finish without a syntax or encoding error?"}
    P1 -->|No| G1{"Does the filename match a configured pattern inside a test folder?"}
    C -->|No| D["Count as a parse error or an incomplete file"]
    C -->|Yes| E{"Does a declaration or call match a test-detection rule?"}
    E -->|"Framework annotation or GoogleTest declaration"| F["Count one candidate test file"]
    E -->|"Test context plus Go signature, framework call, or test name with assertion"| F
    E -->|"No qualifying syntax"| G1
    G1 -->|Yes| F
    G1 -->|No| G["Count as other parsed"]
    F --> H{"Does verified pytest scope place every detected test outside RQ1?"}
    H -->|Yes| I["Record the file as outside RQ1 scope"]
    H -->|No| J["Select the file and record any excluded test methods"]
    J --> K["Pass selected paths and excluded methods to the RQ1 matcher"]
    A --> P["Index eligible production files at the same commit"]
    P --> R{"Is Python recovery enabled and does a skipped file satisfy both wheel and caller checks?"}
    R -->|Yes| S["Add that individual file to the module index"]
    S --> L
    R -->|No| L["Resolve what the retained test methods check"]
    K --> L
    L --> M["Inspect supported historical references and co-edits"]
    M --> N["Assign one of five matching statuses per selected test file"]
    N --> O["Compare Git introductions for verified test–module pairs"]
```

[Test discovery rules](#implemented-methods) · [Module matching rules](#how-the-selected-tests-are-matched) · [Measured changes to matching](#measured-changes-to-matching)

## Implemented methods

The main analysis takes the union of two forms of evidence at the same Git revision. Tree-sitter finds test declarations and calls across the repository. The optional filename detector matches a basename glob under one of that repository's configured test folders. Its folders restrict only the filename search. Each eligible path contributes one candidate file, including when both detectors find it. [Filename detector](COMMON/tools_pattern.py) · [Per-repository configuration](Wilson/scripts/main.py)

The optional `languages` setting restricts the source/test discovery cohort before either detector and before the exclusion-mode counts; it does not restrict the production index, configuration evidence or Git history. Figure 0 independently counts all regular tracked files at the pinned revision by recognised language suffix (Other includes unrecognised files), without language or folder exclusions. Selected languages are hatched for observation only. Figures 1–5 describe the selected analysis cohort.

| # | Method | Evidence used | Effect in the analysis |
|---|---|---|---|
| 1 | [Snapshot and source eligibility](COMMON/tools_repo.py#L110) | Repository, revision, tracked path and extension | Defines the source population. |
| 2 | [Exclusion mode](Wilson/scripts/repository_analysis.py#L321) | Baseline, automatic rules or manually supplied directory prefixes | Defines which source paths reach the parser in each comparison. |
| 3 | [Python suite configuration](COMMON/scope_python.py#L208) | Make recipes, pytest settings and CI commands | Can remove an explicitly separate test directory in automatic mode. |
| 4 | [JVM suite configuration](COMMON/scope_jvm.py#L281) | Maven descriptors, Gradle source sets, tasks and class filters | Can remove an evidenced directory or an individually verified Java file in automatic mode. |
| 5 | [Parse and classify failures](COMMON/tools_match.py#L642) | UTF-8, Tree-sitter grammar, bounded recovery and specific fixture signatures | Separates parse errors and incomplete files from the candidate count. |
| 6 | [Test context](COMMON/tools_match.py#L577) | Filename stem or exact parent directory component | Enables the context-dependent rules in rows 9–11. |
| 7 | [Annotated declaration](COMMON/tools_match.py#L541) | Recognised JVM annotation or Rust test attribute | Qualifies a declaration, including outside a conventional test directory. |
| 8 | [GoogleTest declaration](COMMON/tools_match.py#L546) | Recognised C++ test macro in a declaration | Qualifies a test and records its suite and case when available. |
| 9 | [Go test signature](COMMON/tools_match.py#L551) | Test context, Go filename, function name and parameter syntax | Qualifies a conventionally declared Go test. |
| 10 | [Framework registration call](COMMON/tools_match.py#L559) | Test context, recognised callee, quoted title and an argument for the body | Qualifies a named test case. |
| 11 | [Test-named function with an assertion](COMMON/tools_match.py#L630) | Test context, function name and an assertion or recognised check in its subtree | Qualifies a declaration without an explicit framework marker. |
| 12 | [File-level count](COMMON/tools_match.py) | Parse status, recognised tests and configured filename matches | One eligible file contributes to exactly one of four scan categories. |
| 13 | [RQ1 file and method selection](Wilson/scripts/repository_analysis.py#L87) | Candidate path and, where available, a verified pytest item policy | Produces the per-mode path dictionary used for module matching. |

## Implementation and wording for the report

### 1. Snapshot and source eligibility

**Implementation.** The main program uses local repositories under `data/<repo>/upstream.git` when no repository is specified. `RepoControl.pin_revision` resolves the revision to a commit SHA. The scanner reads paths and contents from that tree. Tree-sitter accepts the suffixes `.py`, `.java`, `.scala`, `.go`, `.js`, `.jsx`, `.ts`, `.tsx`, `.c`, `.cpp`, `.rs`, `.dart`, `.kt` and `.r`, case-insensitively. It skips filenames beginning with `Dockerfile.`, also case-insensitively. A configured filename rule can also identify a candidate in a language without a supported grammar. [Run configuration](Wilson/scripts/main.py) · [Repository input](COMMON/tools_repo.py#L110) · [Scanner eligibility](COMMON/tools_match.py#L156)

**RQ1 alignment.** The selected revision defines which test files can be observed. A test deleted before that revision falls outside the cohort.

**Suggested report wording.** “For each repository we recorded the commit analysed and scanned tracked source files in the supported formats.”

### 2. Exclusion mode

**Implementation.** `RepositoryAnalysis.compare_exclusions` compares three policies at the same SHA. **No exclusions** retains every eligible source path. **Automatic** reads the repository configuration described in rows 3 and 4. **Manual** starts from the full eligible file set and applies the directory prefixes supplied for that repository. Matching uses whole path components. Each matching rule increments its own count, and the total counts a skipped file once. An unset manual policy reuses the unfiltered scope and is labelled `Manual (unset)`. The main script selects Airflow, Libcloud, Iceberg Python, Burr and Superset; Beam and Spark retain their optional settings and historical archives. Only the explicit active repository subset is analyzed. Older experiments below retain their original scope. [Policy comparison](Wilson/scripts/repository_analysis.py#L321) · [Editable folder lists](Wilson/scripts/main.py) · [Measured selection changes](#manual-folder-configuration-after-the-yaml-audit)

**RQ1 alignment.** The same test detector can be evaluated on three different selections of the same snapshot. The reported exclusion count measures eligible source paths skipped by the scan.

`production_include_folders` applies later, when the selected tests are matched to potential production modules. The same selected tests enter matching for that mode with or without a production directory exception. [Production module selection](TRACE.md#2-find-candidate-production-modules)

**Suggested report wording.** “We compared candidate counts under an unfiltered baseline, exclusions inferred from project configuration, and repository-specific manual exclusions.”

### Shared product-Python research scope

The current explicit `research_exclusions` mapping in [main.py](Wilson/scripts/main.py) records audited researcher-selected folder/file rules and reason keys. Apply the same mapping to candidate test files in all three scan modes before either matching method, preserving raw discovery counts and the full production evidence index. Airflow examples include developer tooling (Breeze, Registry, Mypy, shared development scripts), DAG fixtures, independent end-to-end/integration suites, Helm/YAML targets, benchmark utilities and specific repository-policy/documentation tests. Comparable explicit tool exclusions for Beam, Spark and Superset are configured even when those repositories are not selected for a run. Treat `test_folders` as filename-detector roots, not a Tree-sitter whitelist. The dashboard separates current settings from same-run measured rules/counts.

The new Automatic native pytest parser supports explicit, existing, test-specific `norecursedirs` paths (including Airflow DAG fixtures) in `[tool.pytest]`, retaining uncertain and conflicting evidence. This is distinct from the explicit research perimeter. v005 and earlier archives predate the revised research settings and must not be relabeled as new results.

### Libcloud and Burr runner audit (new cohort, historical v2)

The newly configured Python repositories were inspected at their exact local Git pins before changing `main.py`: [Libcloud's tox and pytest configuration](data/apache-libcloud/ANALYSIS.md) and [Burr's pytest and GitHub Actions suites](data/apache-burr/ANALYSIS.md). Libcloud's ordinary test root is `libcloud/test`; its dedicated integration and benchmark suites are outside product RQ1. Burr's regular suite is `tests`; the example-validation job, release/CI policy tests, whole-app tests and actual external database-service tests are excluded from product RQ1. Do not infer that every test under Burr's `tests/integrations` is non-unit: local/mocked adapter tests can remain under the product research policy, but the selected Manual or v3 Automatic scan policy can exclude entire explicitly ignored suites. Both repositories' raw discovery records retain evidenced candidates before the explicit research exclusions, while the Baseline layout hints remain independent of the shared production index.

The historical v2 Automatic parser did not establish the tox or generic CI ignores at these pins, so v007 records `no_supported_rule`. The new v3 implementation supports those literal ignores; see [v3 runner audit](Wilson/RUNNER_SCOPE_V3.md) for the verified new discovery-only counts. Manual uses the documented concrete folders and research exclusions apply before both matching methods in **all** modes. The historical v2 discovery preflight measured:

| Repository | Included / Automatic scanned Python files | Candidates | RQ1 retained | Manual scanned Python files | Candidates | RQ1 retained |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Libcloud | 682 | 145 | 133 | 663 | 140 | 133 |
| Burr | 254 | 53 | 35 | 125 | 42 | 33 |

The two repository-specific audits preserve the exact evidence and exclusion reasons. These preflight counts are not matching coverage or timing. v007 subsequently recorded the complete v2 run; it retains those measurements, not the v3 policy.

### 3. Python suite configuration

**Implementation.** The automatic rules recognise literal pytest `--ignore` paths in supported Make unit/test recipes, `norecursedirs` beneath explicit `testpaths`, and directory-wide `addopts` ignores, including supported trailing globs. GitHub Actions workflows and referenced shell scripts can identify separate unit and integration roots in the same test tree. Explicit unit targets can override an inferred exclusion. For example, PyIceberg's unit recipe runs `pytest tests/ -m unit --ignore=tests/integration`. That is evidence for excluding that directory from this run. The exclusion report records the applicable source, reason and skipped count. **Airflow Breeze** is also supported by [a narrowly scoped AST recognizer](COMMON/scope_breeze.py): the literal integration-group mapping and explicit `test_group != GroupOfTests.INTEGRATION_*` guards that append `--ignore-glob={group_folder}/*` are checked. Supported provider globs are expanded against directories at the same Git pin, never against a mutable worktree. No runner code executes. Explicit unit conflicts and unsupported expressions retain uncertain paths. This affects Automatic only. [Make and pytest rules](COMMON/tools_repo.py#L278) · [Pytest configuration and workflow rules](COMMON/scope_python.py#L208)

**Runner extension (v3).** Support literal ordinary pytest command ignores in tox and GitHub Actions; validate concrete directory/file targets at the pinned tree and retain paths when ordinary invocation evidence does not agree. A supported file ignore affects only that exact file, not siblings. See the [pinned runner policy audit](Wilson/RUNNER_SCOPE_V3.md) for Libcloud and Burr, including the difference from v007's pass-through. No history or timing is inferred from this scope change.

**RQ1 alignment.** Project-declared suite boundaries can narrow the candidate population. Uncertain paths remain eligible.

**Suggested report wording.** “For Python suites we inferred exclusions from literal collection settings and disjoint CI suite roots. We retained paths when the configuration did not establish a separation.”

### 4. JVM suite configuration

**Implementation.** Maven rules recognise folder-wide Surefire exclusions and opt-in integration or end-to-end profiles with a declared child test module. Gradle rules recognise supported independent non-unit source sets and integration tasks tied to dedicated roots. A separate path handles literal class filters. It checks the integration and default test filters, then parses a candidate Java file to verify its top-level type and check for nested unit-class matches. Shared roots, dynamic declarations and unverified class matches can stay in scope. [Maven and Gradle rules](COMMON/tools_repo.py#L383) · [JVM scope verification](COMMON/scope_jvm.py#L281)

**RQ1 alignment.** These rules extend scope selection to JVM repositories where the build can assign separate suites within a module or directory.

**Suggested report wording.** “For JVM projects we used explicit source-set, build-profile and class-filter evidence to identify code outside the ordinary test suite.”

### 5. Parse and classify failures

**Implementation.** `MatchTreeSitter._scan_file` validates UTF-8 and parses using the extension's grammar. Failed parses can trigger an alternative Go, Kotlin, Scala, TypeScript or TSX grammar. Limited retries handle recognised Scala soft-keyword identifier positions and JavaScript-family files in which every NUL byte is the sole character of a recognised quoted string. Temporary parser edits map back to the original bytes. After a failed parse, any of the following three signatures qualifies the file for `incomplete_artifacts`.

- A `testdata` path with an IDE `<caret>` placeholder inside a syntax error.
- An `archetype-resources` path with an unexpanded Maven package placeholder.
- A path containing both `examples` and `content`, with both the unfold and read-only editor markers.

Other failures count as `parse_errors`, including invalid UTF-8. A raw record may preserve evidence from an intact sibling subtree, but a parse-error record contributes no candidate file or counted test function. [Parser and artifact rules](COMMON/tools_match.py#L161)

**RQ1 alignment.** The parse-failure counts expose how many eligible source files the detector could not classify from a complete syntax tree.

**Suggested report wording.** “For files processed by a parser, we reported failures and identifiable incomplete source artifacts separately from candidate tests.”

### 6. Test context

**Implementation.** `_scan_tree` checks each parent component against `test`, `tests`, `__tests__`, `spec` or `specs` in lower case. Alternatively, the case-sensitive filename-stem rule recognises prefixes `test_`, `test-` or `Test` followed by an uppercase letter or underscore. It also recognises the endings `test` or `spec` after a dot, underscore or hyphen, or the literal suffixes `Test`, `Tests`, `Suite` and `Spec`. For example, `src/dag.test.ts` gives test context. A helper in `tests/` still needs qualifying syntax. [Context rules](COMMON/tools_match.py#L577)

**RQ1 alignment.** An ordinary source path without test context cannot qualify through a test-named function or a registration call alone.

**Suggested report wording.** “We used naming and directory conventions to identify contexts in which assertion-bearing functions and test-registration calls could qualify.”

### 7. Annotated declarations

**Implementation.** `_test_name` checks function or method modifiers for `@Test`, `@ParameterizedTest`, `@RepeatedTest`, `@TestFactory` and `@TestTemplate`, including qualified spellings. It also checks immediately preceding Rust attributes such as `#[test]` and `#[tokio::test]`. A matching marker on a recognised declaration suffices even when the method has an ordinary name or no visible assertion. Matching uses the marker's spelling and syntax. [Declaration rules](COMMON/tools_match.py#L515)

**RQ1 alignment.** The detector can include framework-declared tests such as a Rust test embedded in a source module.

**Suggested report wording.** “We recognised test declarations from known annotation and attribute spellings, including annotated methods without test-prefixed names.”

### 8. GoogleTest declarations

**Implementation.** For a declaration parsed with the name `TEST`, `TEST_F`, `TEST_P` or `TYPED_TEST`, the detector extracts the declarator's arguments when available. For example, `TEST(DAGTest, Create)` yields `DAGTest.Create`. This rule also operates outside conventional test paths. [Macro rules](COMMON/tools_match.py#L547) · [C++ example](Wilson/tests/test_tools_match.py)

**RQ1 alignment.** A C++ test case declared through a supported macro can enter the candidate-file count.

**Suggested report wording.** “We recognised four GoogleTest declaration macros and recorded suite and case names where the parsed declaration exposed them.”

### 9. Go test signatures

**Implementation.** In test context, the detector accepts a test-named function in a path ending in `_test.go` when its parameters contain a pointer of the form `*qualifier.T`. For example, `TestDAG(t *testing.T)` qualifies without an assertion. The signature shortcut excludes `TestMain`. The qualifier’s package identity remains unverified. [Go signature rule](COMMON/tools_match.py#L551)

**RQ1 alignment.** Go tests that signal failure through helpers can enter even when the scanner sees no direct check.

**Suggested report wording.** “In Go test files we accepted conventionally named functions with a testing-style pointer parameter as candidate tests.”

### 10. Framework registration calls

**Implementation.** Within test context, the terminal callee can be `test`, `it`, `specify`, `test_that`, `testWidgets`, `TEST_CASE` or `asyncTest`. The first argument must have a quoted title. The parsed call must have another argument or an outer argument list supplying the body, as in Scala's `test("create") { ... }`. The scanner records the title. A title-only call fails this check. These rules inspect call shape without executing or validating the body. [Call rules](COMMON/tools_match.py#L559) · [Cross-language examples](Wilson/tests/test_tools_match.py#L26)

**RQ1 alignment.** Registration-based tests in languages such as JavaScript, Scala, R and Dart can enter under the same file-level counting rule.

**Suggested report wording.** “We detected supported registration-style tests from a recognised callee, a literal case title and an argument position for the test body.”

### 11. Test-named functions with assertions

**Implementation.** Within test context, a recognised function or method declaration beginning with `test_`, `test` plus an uppercase letter, or `Test` plus an uppercase letter opens a candidate. The tree walk counts it when it encounters an intact assertion statement or a recognised check in that function’s syntax subtree. Checks include terminal call names starting with `assert`, `expect`, `Fatal`, `Error` or `Fail` (case-insensitive), as well as the exact calls `pytest.raises` and `pytest.warns`. For example, `def test_dag(): assert Workflow()` qualifies in `tests/test_dag.py`. A bare import supplies no assertion evidence. The optional `include_imports` flag controls dependency records in this scan. Downstream module matching reads the source separately to resolve assertion targets. [Assertion rules](COMMON/tools_match.py#L577) · [Detection tests](Wilson/tests/test_tools_match.py#L127)

**RQ1 alignment.** A recognised check qualifies a test-named function as a candidate. Identifying which production module it checks requires the downstream matching step.

**Suggested report wording.** “For conventionally named functions without an explicit framework marker, we required a recognised assertion or failure check in the function's syntax subtree.”

### 12. File-level count

**Implementation.** `_file_status` and `summarize_records` assign each source path its first qualifying category in the sequence `incomplete_artifacts`, `parse_errors`, `test_candidates` (recognised test syntax or a configured filename match), then `other_parsed`. For PyIceberg, the filename search accepts `test_*.py` and `*_test.py` beneath `tests/`. A pattern-only candidate adds one file and zero recognised test functions. Figure 1 shows the categories under the active policy. Figure 2 shows all analysed source files per mode. Figure 3 splits each Figure 2 total into the four categories. [Scan aggregation](COMMON/tools_match.py) · [Vic's PyIceberg rules](Vic/README.md#run-it)

**RQ1 alignment.** The candidate count measures observed test files at the snapshot. Suite execution would require runner evidence. The module identity and creation order require the later matching and history stages.

**Suggested report wording.** “We counted each candidate test path once per exclusion mode and recorded which detectors found it.”

### 13. RQ1 file and method selection

**Implementation.** In automatic mode, a supported Make recipe with a literal `-m unit` selector and a recognised `pytest_collection_modifyitems` default-unit hook can establish a pytest item policy. For supported default filenames, a Python AST pass inspects `pytestmark`, class and method markers. An unknown decorator or dynamic marker yields `unknown` first. With known markers, an explicit `unit` wins a conflict, a configured non-unit marker yields `non_unit`, and remaining items default to `unit`, including unmarked tests. Dynamic collection can introduce additional unknown items. Custom collection names and unsupported hooks restrict when this policy can be applied. [Pytest item classification](COMMON/scope_python.py#L345)

`_rq1_paths` omits a whole candidate file only when all classified items are `non_unit` and their bare names cover every detected test name. Other candidate files enter a dictionary keyed by repository-relative test path. Each value contains the qualified names of individually excluded methods, or an empty set. This dictionary supplies the cohort for `RepoTestAnalysis.compare_modes`. The standalone constructor also offers a filename-based fallback when no explicit test paths are passed. The main analysis supplies the detected paths. [RQ1 selection](Wilson/scripts/repository_analysis.py#L87) · [Matching entry point](COMMON/tools_repo.py#L1331)

**RQ1 alignment.** Figure 4 partitions selected **files** into Single, Multiple, Ambiguous, Unmatched and Review required. The five categories sum to `rq1_selected` for each repository and mode. Tests with unresolved module links remain visible in that total. The downstream assertion matchers support Python, Java/Scala and JavaScript/TypeScript (including JSX/TSX). A file in another scanned language still contributes to the selected count and can require review. A Single match is the directly interpretable case for comparing one test file with one module. Figure 5 reports timing within each matching category. The checked-state writer and Gradle ownership rules operate on these selected tests during module matching. The parent-commit check operates on verified pairs during timing. All three take the selected test paths as input. [Matching and Git timing](TRACE.md)

**Suggested report wording.** “We retained uncertain and mixed-scope files, suppressed individually evidenced non-unit methods, and reported test-to-module matching outcomes for every selected file.”

## Reading the counts

When filename rules are enabled, `summary.csv` records the effective `patterns` and `test_folders`. The three exclusive counts `tree_sitter_only`, `pattern_only` and `both_detectors` sum to `test_candidates` before pytest item filtering. The optional `pairs.csv` records `discovery_source` for each selected path. Project runner configuration and markers supply separate evidence about unit-test scope. [Report writer](Wilson/scripts/analysis_outputs.py)

The file-count and stacked exclusion-mode charts split candidate test files into three colored segments when filename rules are configured: green for both detectors, teal for Tree-sitter only, and yellow for path pattern only. Each segment counts distinct files, and their sum is the candidate-test subtotal in the chart.

At Vic's PyIceberg commit `c7f78348`, with `tests/integration`, `tests/benchmark` and `tests/notebooks` excluded, both detectors found 89 files. Tree-sitter alone found 3 and the filename rules alone found 1. This gives 93 distinct candidates for the manual scope. [Vic's revision and exclusions](Vic/results/apache-iceberg-python/SUMMARY.md)

In the archived Tree-sitter-only run, PyIceberg automatic mode analysed **212 source files**. Of those, **99 were candidate test files**. The item-level rule placed **7 entire files outside RQ1 scope**, leaving **92 selected files** for Figure 4. The baseline selected all **119** candidates from **233** source files. Manual mode selected all **92** candidates from **204** source files. Airflow's **2,809** is its own baseline candidate count, from **10,637** source files. The CSV records the revision and mode beside each set of counts. [Recorded summary](Wilson/results/summary.csv)

## How the selected tests are matched

Figure 4 assigns each selected test file one status per mode. A file can have verified links even when some of its checks remain unresolved. The table identifies where a change can affect the set of eligible modules, the identity of a verified target or the final file status.

| Implemented method | How it contributes to RQ1 | Suggested report wording |
|---|---|---|
| Production file eligibility | The matcher inspects regular, supported files at the pin. It skips selected tests, conventional test filenames, `setup.py`, `conftest.py` and excluded directory components. An explicit `production_include_folders` prefix can admit files beneath that directory. Nested excluded folders still need their own exception. The default is empty. [Production index](COMMON/tools_repo.py#L824) | “We defined an eligible production population at the same commit and recorded any directory exceptions.” |
| [Automatic recovery of directory-filtered Python modules](#automatic-recovery-of-directory-filtered-python-modules) | An optional check admits an individual file when its wheel configuration and a uniquely resolved use in an ordinary production caller agree at the pin. The assertion matcher then tests its relationship to each selected test. | “We evaluated an optional module-eligibility rule using distribution configuration and statically resolved calls from the same package.” |
| Filename and import candidates | A normalised filename can nominate files with the same stem in the same language family. For Python, repository layout, packaging markers and package initialisers give possible import paths. Collisions can leave several alternatives. [Filename lookup](COMMON/tools_repo.py#L1237) · [Python import index](COMMON/rq1_python.py#L14) | “Names and package structure nominated possible targets. Verification required evidence of checked behaviour.” |
| Python assertions and exceptions | Follows supported checked operands and expected-exception calls through assignments and imported names. Rebinding, competing operands and unrecognised checks can leave a method incomplete. [Assertion reader](COMMON/tools_repo.py#L941) | “We traced the value under assertion to a repository binding where the expression and assignments could be resolved.” |
| Python fixtures, declarations and re-exports | Resolves supported fixture constructors in the test or an ancestor `conftest.py`, verifies members and declarations at the pin, and follows one supported explicit re-export. A missing declaration can demote a provisional link to a candidate. [Binding checks](COMMON/tools_repo.py#L1159) · [Fixture resolution](COMMON/rq1_python.py) | “We checked the implementation behind imported and fixture-provided names against the pinned source.” |
| Python checked-state writer | For a supported mutation pattern, follows the checked field through the decoder and setter to the method that wrote it. A verified writer can replace the module initially assigned to the reader. [Writer verification](COMMON/rq1_python_state.py#L228) | “Where source evidence connected the asserted state to a preceding write, we attributed the check to the writer.” |
| Java and Scala assertions and helpers | Resolves imported types, constructors, framework-specific actual operands, supported Google Truth subjects and one level of eligible assertion-only helpers. A competing owner or an unverified helper can leave a check unresolved. [JVM assertions](COMMON/rq1_jvm.py) | “We traced the actual value checked by each supported JVM assertion to its declaring production file.” |
| Gradle ownership of duplicate types | Reads supported project mappings and dependencies. A conventional test/main source-set relationship can select one same-project declaration when no competing declaration is reachable in the resolved dependency graph. [Gradle resolver](COMMON/rq1_gradle.py#L208) | “We resolved duplicate qualified types when the pinned build configuration identified a unique owner for the test.” |
| JavaScript, TypeScript and React assertions | Resolves supported checked expressions through local bindings, relative imports and local exports. For supported screen checks, it requires evidence of the rendered component and the queried JSX. [Web reader](COMMON/rq1_web.py) | “We linked an assertion to a verified export or to a uniquely identified rendered component.” |
| Git checked references and corroborating diffs | Inspects bounded historical test edits for supported checked references. For eligible Python candidates, a corresponding change in the checked expression and implementation can establish a link. Some JVM and web checks gain corroboration for an existing link. [Reference checks](COMMON/rq1_git_references.py#L123) · [Co-edit checks](COMMON/rq1_git_detail.py#L388) | “We recorded which historical check and declaration supported each link. A shared commit alone supplied insufficient evidence.” |
| Method coverage and five-way classification | Two or more verified targets give **Multiple**, even with open checks. One gives **Single** if evidence is complete, otherwise **Review required**. With zero targets, missing retained methods or explicit review evidence takes precedence, including unsupported languages. For the remaining files, several candidates give **Ambiguous**, one gives **Review required**, and none gives **Unmatched**. [Classifier](COMMON/tools_repo.py#L1237) | “We assigned one matching status per test file and kept verified links for partially resolved files.” |

Git introduction, rename and parent-presence checks operate on verified pairs after this classification. They can change Figure 5 timing while all five Figure 4 counts stay constant. [Timing decisions](TRACE.md#12-compare-the-introduction-commits)

## Independent Vic-style discovery reference (separate cohort)

The five pinned runner-based test-folder/filename discovery counts are documented in [Wilson/VIC_DISCOVERY_AUDIT.md](Wilson/VIC_DISCOVERY_AUDIT.md). This separate replay reproduces Vic's discovery-only counting approach from actual project Makefile/Breeze/pytest/tox/CI evidence, without modifying the original Vic CSVs, deriving counts from Wilson selected files, or changing either matching method. It is not a runtime collection, verified unit-only cohort, or matching/timing measurement.

The [per-repository discovery rationale](Wilson/DISCOVERY_RATIONALE.md) documents why roots and patterns were chosen, the pinned evidence for explicit excludes, conservative Automatic pass-through where parser support is absent, and the distinct Wilson research-scope policy. Report toolkit regenerates copy-ready English reasons from the selected saved run, repositories and mode; the historical counts and settings are never rewritten from a later audit.

## Name Baseline (Vic)

Git-level and PR-adjusted timing are subsequent shared analyses, not new matching rules. A PR cannot create a target link or convert a heuristic link to verified assertion evidence; both views preserve each method’s original test–module pair cohort. See [shared PR timing](TRACE.md#shared-pr-timing-and-adjusted-pair-view).

The independent [`NameBaseline`](COMMON/rq1_baseline.py) now implements Vic-inspired stages 3.1 (four ordered name rules) and 3.2 (static code fallback), measured as Baseline `schemaVersion: 2`. The [standalone Vic workflow](Vic/README.md) remains unchanged. Wilson compares both methods on identical selected file paths, exclusion mode and pinned Git revision. Baseline uses the eligible Python portion of the assertion method’s Snapshot production index; it observes names, layout and imports/calls at the pin, not the first committed test. Assertion Origin separately replays historical source and declarations. Non-Python selected tests are Unsupported; Python tests outside the conventional `test_*.py` and `*_test.py` patterns remain Unmatched rather than leaving the denominator.

Source and test roots supply relative-layout evidence using the longest matching prefix. When a physical subproject is established by corresponding test/source folders (such as `providers/<provider>/tests` and `providers/<provider>/src`, or `task-sdk/tests` and its source root), both name and code stages are restricted to that project, rather than merely favoring it in a tie. If no reliable paired project boundary exists, the common eligible pool remains available. This conservative same-package restriction changes only Baseline's candidate matching, not the discovered test cohort or Assertion's production index. Duplicate names within the allowed pool use relative-layout evidence; an immediate suite folder such as `unit` can be removed from the relative test path. Equally supported name candidates remain ambiguous at stage 3.1. The configured roots are not a second discovery filter.

### Stage 3.1 · Name rules

| Rule | Candidate example | Decision |
|---|---|---|
| `same_name` | `test_decoder.py → decoder.py` or `decoder/__init__.py` | Look up the normalised module/package name. Disambiguate using the matching relative folder when unique. |
| `test_init` | `tests/table/test_init.py → table/__init__.py` | Match the package initializer of the relative test folder. |
| `name_as_path` | `test_rest_auth.py → rest/auth.py` | Try underscore splits as module/package path suffixes; prefer the unique matching relative folder, then a unique candidate within the relative subtree. |
| `drop_last_word` | `test_glue_profile.py → glue.py` | Successively shorten the name until a candidate exists; choose by name/layout first, then require that the test explicitly imports the uniquely resolved module. Stop this stage on ambiguous or unimported candidates. |

Stop the name stage on a unique accepted link or unresolved candidate choice; an absent candidate advances to the next rule. The first three name rules do not verify imports or assertion behavior. Successful name links retain priority even when the import flag is false. A test with no accepted link proceeds to code fallback only if its Python test filename is supported. Neither method's counts overwrite the other.

### Stage 3.2 · Static-code fallback

1. Tree-sitter reads explicit imports and call names from the pinned test source. Resolve imports against the shared eligible production index with unique resolution; malformed imports and wildcard imports do not establish targets. Count attributable static calls by module using the longest imported dotted-name prefix when the binding resolves uniquely (lexical evidence, not a call graph or runtime coverage). Intact imports may remain usable if another portion has a parse error; the parse flag is retained.
2. Within one repository, a module imported by **more than 10%** of the unique selected Python test files across the union of comparison modes is a helper for the fallback. Files retained in any compared mode are counted once in that helper population; successful links and the selected-file denominator are unchanged.
3. For an unresolved name choice, consider the resolved imported production modules within the allowed project, excluding helpers. Choose the candidate with the highest `difflib.SequenceMatcher` name similarity rounded to two decimal places, provided it is **at least 0.60**. On an exact rounded-score tie, choose more static calls, then the lexicographically first path. A candidate can meet this criterion with zero calls. The original code-level import/call evidence and name-stage ambiguity remain auditable.
4. If no candidate passes, retain the original Unmatched or Ambiguous outcome. The optional standalone Vic `pytest_coverage` and `most_called`-only fallback are not enabled; no pytest execution or runtime coverage collection is added to Wilson. All links are proposals, not verified checks.

The link audit records the former name-stage status/rule/reason/candidates, uniquely resolved import flag, fallback candidate paths with calls and name similarity, excluded helper paths and parse uncertainty. `rq1_name_baseline` version 2 retains the same status and timing partitions while adding `similar_name` to its rule counts. Existing schema version 1 archives record only the earlier four ordered name rules, without the v2 static-code fallback or hard project restriction; they remain immutable. Do not infer unavailable v2 evidence from v1 summaries or relabel historical name-only measurements. The run archive schema itself remains unchanged.

The same selected-file denominator allows a method comparison, not an accuracy estimate. A heuristic proposal can select an imported helper or an untested module, miss additional assertion targets, or use a current filename that did not exist at the test's first commit. Review project-specific test commands, task-runner scripts, Make/pytest settings and CI workflows to validate the configured discovery roots and scope rules. Automatic analysis recognises supported static evidence but does not interpret every custom runner (such as arbitrary Breeze, tox or nox configuration). Do not infer runtime unit-suite coverage from a filename or folder match. Vic's standalone results can use different cohorts, source roots, history and denominators; evaluate links on the same selected paths and manually validate samples before asserting greater accuracy.

### Five-repository runner audit

The following static check of the configured repositories' local Git trees records concrete scope evidence and residual limits; no project test runner was executed or assumed to be completely supported. These are the pins inspected for this audit (check the run's recorded pin before applying its conclusions to other versions).

| Repository / pin | Observed runner configuration | Interpretation and residual limit |
|---|---|---|
| Airflow / `3d1c11431dd3` | [Root pytest settings](https://github.com/apache/airflow/blob/3d1c11431dd33273b5971e257d51225fd2dbf4f2/pyproject.toml#L1007-L1034) ignore system-test paths; [unit CI script](https://github.com/apache/airflow/blob/3d1c11431dd33273b5971e257d51225fd2dbf4f2/scripts/ci/testing/run_unit_tests.sh#L51-L79) calls Breeze with independent core scopes and separately calls provider tests. [Registry CI](https://github.com/apache/airflow/blob/3d1c11431dd33273b5971e257d51225fd2dbf4f2/.github/workflows/registry-tests.yml#L72-L73) runs `pytest tests/` in `dev/registry`; [mypy configuration](https://github.com/apache/airflow/blob/3d1c11431dd33273b5971e257d51225fd2dbf4f2/dev/mypy/pyproject.toml#L97-L99) declares `testpaths = ["tests"]`. Separate [E2E](https://github.com/apache/airflow/blob/3d1c11431dd33273b5971e257d51225fd2dbf4f2/.github/workflows/airflow-e2e-tests.yml#L207-L208) and [Task SDK integration](https://github.com/apache/airflow/blob/3d1c11431dd33273b5971e257d51225fd2dbf4f2/.github/workflows/additional-prod-image-tests.yml#L292-L294) CI runners call distinct Breeze commands. | The configured filename and Baseline test roots include `dev/registry/tests` and `dev/mypy/tests`. Manual scope adds `airflow-e2e-tests/tests` and `task-sdk-integration-tests/tests` as explicit non-unit exclusions. The new Automatic recognizer also uses [Breeze group definitions and provider globs](https://github.com/apache/airflow/blob/3d1c11431dd33273b5971e257d51225fd2dbf4f2/dev/breeze/src/airflow_breeze/utils/run_tests.py#L335-L366) and [explicit integration ignore guards](https://github.com/apache/airflow/blob/3d1c11431dd33273b5971e257d51225fd2dbf4f2/dev/breeze/src/airflow_breeze/utils/run_tests.py#L609-L616). At this pin, the guards give evidence for 19 concrete integration roots. This does not turn the automatic rules into a complete interpreter of Breeze's dynamic group selection. Earlier archives (including v004) predate this rule; their saved counts remain unchanged. |
| Beam / `dfa76d747fa2` | [pytest.ini](https://github.com/apache/beam/blob/dfa76d747fa258ed4b343b3630007be32cb768e0/sdks/python/pytest.ini#L27-L49) lists four Python basename patterns and integration/runner markers; [tox.ini](https://github.com/apache/beam/blob/dfa76d747fa258ed4b343b3630007be32cb768e0/sdks/python/tox.ini#L80-L100) delegates to the project's pytest wrapper. | Supports the SDK test root and additional configured globs. Integration markers and dynamic wrapper selection still need scope validation. |
| Iceberg Python / `9abf5b1919f5` | [Makefile](https://github.com/apache/iceberg-python/blob/9abf5b1919f5767b8bd70a8fc9135183a7026257/Makefile#L110-L119) runs `pytest tests/ -m unit --ignore=tests/integration` and has a separate integration recipe. | Direct evidence for the unit marker and integration-folder distinction. The Python project is included; the Java repository is not. |
| Spark / `54d8fc34ea41` | [CI](https://github.com/apache/spark/blob/54d8fc34ea41a0da59f06850518e0c586bcbd45d/.github/workflows/build_and_test.yml#L679-L707) invokes the custom runner; [python/run-tests.py](https://github.com/apache/spark/blob/54d8fc34ea41a0da59f06850518e0c586bcbd45d/python/run-tests.py#L429-L440) selects Python modules, classes, functions and doctests. | Supports explicit PySpark layout hints, but filename and syntax discovery do not reproduce every module/test-name or doctest selection. |
| Superset / `0966aa6cf704` | [pytest.ini](https://github.com/apache/superset/blob/0966aa6cf70451fb518c2f3fc636f1c65857195b/pytest.ini#L17-L28) lists `test_*.py`, `*_test.py`, `*_tests.py` and `*viz/utils.py` and excludes testcontainers by default; [unit CI](https://github.com/apache/superset/blob/0966aa6cf70451fb518c2f3fc636f1c65857195b/.github/workflows/superset-python-unittest.yml#L78-L105) runs the core SDK tests, common tests and unit tests. | Baseline layout hints use `superset-core/src/superset_core` and `superset-extensions-cli/src/superset_extensions_cli` (actual package directories) and nested `tests/unit_tests` and `tests/integration_tests` roots. These hints are not exclusions. The exceptional path-specific glob is not an explicit discovery basename rule; the syntax detector may discover additional files, but complete collection is not proved. |

The `methods` constructor setting selects Assertion, Baseline, or both. A Baseline-only run skips assertion verification entirely; none of its heuristic links fills an Assertion column. The nested `rq1_name_baseline` summary records matching and timing counts from the same run and mode. The [methodological Git/PR order distinction](TRACE.md#name-baseline-timing) applies. The web page's [Method comparison](Wilson/index.html#method-comparison) compares repositories and methods without merging differently pinned data or converting missing counts to zero.

### Airflow Breeze automatic scope validation (9 December 2026)

A historical name-only Baseline (schema v1) run (`2026_12_09_v005`) used the same five Python repository pins as v004 with the new Automatic policy. Airflow's statically verified 19 integration roots removed 128 additional eligible Python files, including 38 previously selected tests. Automatic retained 7,834 Python source paths and 2,406 selected tests (previously 7,962 and 2,444). The other 14 repository/mode rows reproduced v004's Baseline counts exactly. In the new Airflow Automatic cohort, the naming Baseline linked 1,946 files, of which 116 were Before, 1,174 Same, 395 After and 261 history-unresolved; the remaining 460 selected files had no linked module under the naming heuristic (156 ambiguous and 304 unmatched). This is an independent historical Baseline-only measurement for v005; v004 Assertion totals are not a paired comparator for v005. Later same-run Assertion and schema-v1 Baseline archives retain their own scope and method version; none represents schema v2. The exact summary is archived with the policy marker, and the local detailed `pairs.csv` has one row per selected file and mode.

## Measured changes to matching

The same six repository revisions contributed **14,179 selected files** to every **No exclusions** checkpoint below. The first row gives counts. Each following row gives the net change since the preceding row. Zero is a measured count difference. Earlier checkpoints bundle several edits, so their totals cannot establish how much any individual assertion or fixture rule contributed. The full source summaries were checked against the SHA-256 hashes in the checkpoint index. [Checkpoint identifiers and source hashes](Wilson/results/history/timing_checkpoints.csv)

| Checkpoint (UTC) | Change represented | Single | Multiple | Ambiguous | Unmatched | Review required |
|---|---|---:|---:|---:|---:|---:|
| 7 Dec 23:39 | First retained full-sample checkpoint | 566 | 1,715 | 1,395 | 3,304 | 7,199 |
| 8 Dec 00:28 | Combined assertion, fixture and Git evidence changes | +208 | −305 | −90 | −380 | +567 |
| 00:33 | Figure 5 breakdown by matching status | 0 | 0 | 0 | 0 | 0 |
| 01:07 | Combined checked-reference and target-matching changes | +26 | +11 | −5 | +6 | −38 |
| 01:09 | Evidence verification checkpoint | 0 | 0 | 0 | 0 | 0 |
| 01:11 | History tracing checkpoint | 0 | 0 | 0 | 0 | 0 |
| 01:13 | Final verification in this series | −2 | −1 | 0 | 0 | +3 |
| 08:28 | Parent-presence timing rule | 0 | 0 | 0 | 0 | 0 |
| 08:32 | Checked-state writer | 0 | 0 | 0 | 0 | 0 |
| 08:40 | Gradle project ownership | +74 | +18 | −146 | −21 | +75 |

The 23:39 to 00:28 change also affected the other two exclusion modes. Their individual net changes are shown below. From 00:28 onwards, each subsequent row in the checkpoint table had the same five net changes under all three modes, with each mode retaining its own population.

| 23:39 to 00:28 | Single | Multiple | Ambiguous | Unmatched | Review required |
|---|---:|---:|---:|---:|---:|
| Automatic | +201 | −296 | −90 | −351 | +536 |
| Manual | +208 | −305 | −90 | −376 | +563 |

At 08:32, Superset's `dao_test.py` remained Single. The writer rule changed its target from `superset/utils/json.py` to `superset/daos/query.py`, changing the pair from **Before** to **After**. At 08:40, Gradle evidence reached 240 Iceberg test files. **176** changed matching status and the six-repository baseline gained **255 verified pairs** (8,294 to 8,549). Counts of files changing status and counts of distinct test–module pairs use different units. [Worked cases and staged comparisons](TRACE.md#effects-of-the-three-tested-rules)

| Mode at the 08:40 checkpoint | Selected test files | Single | Multiple | Ambiguous | Unmatched | Review required |
|---|---:|---:|---:|---:|---:|---:|
| No exclusions | 14,179 | 872 | 1,438 | 1,154 | 2,909 | 7,806 |
| Automatic | 13,761 | 858 | 1,405 | 1,152 | 2,707 | 7,639 |
| Manual | 14,152 | 872 | 1,436 | 1,154 | 2,891 | 7,799 |

Each row sums to its own selected population. An unset manual policy reuses the baseline for that repository. After repository paths and Git remotes became configurable, the empty production-directory exception was checked against all 18 reference rows. All 50 summary fields agreed. [Per-repository counts](Wilson/results/summary.csv) · [Default-configuration comparison](TRACE.md#2-find-candidate-production-modules)

### Manual folder configuration after the YAML audit

We scanned the same six historical revisions with the manual directory lists from that experiment. The previous run had a manual list only for PyIceberg. The last two columns count distinct test files selected for RQ1. The source-file column also counts helpers and files in which the detector found no tests. [Folder configuration](Wilson/scripts/main.py#L35) · [Workflow and build evidence](RQ1_RESEARCH_NOTES.md#six-repository-yaml-audit-for-unit-test-scope)

| Repository | Manual scope at these revisions | Eligible source files skipped | Previous Manual test files | New Manual test files |
|---|---|---:|---:|---:|
| Airflow | Core system tests and Breeze integration tests | 5 | 2,809 | 2,808 |
| Beam | Tour of Beam backend Go integration suite | 6 | 3,139 | 3,137 |
| Iceberg | AWS, Azure and GCP integration source sets and the Flink 1.20, 2.2 and 2.3 runtime integration source sets | 39 | 2,045 | 2,019 |
| Iceberg Python | Existing integration, benchmark and notebook directories | 29 | 92 | 92 |
| Spark | Test roots of the AWS credential, Docker and Kubernetes integration modules | 68 | 3,081 | 3,052 |
| Superset | Python integration tests, testcontainers tests and the Playwright E2E test root | 351 | 2,986 | 2,754 |
| **Total** | | **498** | **14,152** | **13,862** |

The selection decreased by **290 test files** under Manual. The audit's figure of 48 counts verified files still present under Automatic. Matching-status and timing deltas for the new Manual cohort were not measured in this selection run.

### Airflow directory exception trial

At Airflow commit `3d1c11431dd33273b5971e257d51225fd2dbf4f2`, we compared the published configuration with an isolated run whose only override was `production_include_folders={"apache-airflow": ["airflow-core/src/airflow/listeners/spec"]}`. We joined the two runs on snapshot, mode and test path. The same **2,809**, **2,808** and **2,809** tests entered the included, automatic and manual modes respectively.

| Observation | Effect of enabling the existing manual exception |
|---|---|
| Eligible production files | 5,183 → 5,187. The additions were `__init__.py`, `asset.py`, `dagrun.py` and `importerrors.py`. |
| Tests gaining a candidate path | The same five tests in each mode gained a filename candidate. |
| Figure 4 classifications | In each mode, `airflow-core/tests/unit/listeners/test_importerrors.py` moved from Unmatched to Review required. The other four kept their statuses. Net changes were Single 0, Multiple 0, Ambiguous 0, Unmatched −1, Review required +1. |
| Verified pairs and Figure 5 timing | Zero tests changed their set of verified modules or their file timing in any mode. The newly nominated `importerrors.py` had insufficient assertion evidence for a verified pairing. |

This comparison measures the manual exception at one snapshot. The next experiment tests automatic recovery using individual files and the six-repository Manual configuration. [Current Airflow test at the pin](https://github.com/apache/airflow/blob/3d1c11431dd33273b5971e257d51225fd2dbf4f2/airflow-core/tests/unit/listeners/test_importerrors.py)

### Automatic recovery of directory-filtered Python modules

**RQ1 alignment.** This rule changes which files can be considered as “the module it tests.” Set `auto_detect_production_modules=True` in the `RepositoryAnalysis` constructor to enable it for every selected repository. The default is `False`. The comparison uses each mode's original test paths and method exclusions. [Main configuration](Wilson/scripts/main.py#L24) · [Index construction](COMMON/tools_repo.py#L824) · [Detection code](COMMON/rq1_production.py)

1. **Find a file and its owning build.** Start from tracked Python paths omitted by the directory rule at the pinned Git commit. Skip selected tests, conventional test filenames, `conftest.py` and `setup.py`. Locate the nearest project configuration. The implementation recognises the Hatchling backend with explicit `tool.hatch.build.targets.wheel.packages`, maps the package root to its installed import name and checks supported exclusion and VCS-ignore patterns. Unsupported build selectors, custom wheel hooks or unresolved configuration leave the file excluded. A build artifact is never constructed or executed. [Wheel membership check](COMMON/rq1_production.py#L35) · [Hatch file-selection reference](https://hatch.pypa.io/latest/config/build/#file-selection)
2. **Find an independent use at the same commit.** A caller must already be eligible under the ordinary directory rule and belong to the same wheel. Resolve an unconditional module-level import, including supported aliases and relative imports, to a unique file. Accept a straight-line call to a locally declared callable, or a module passed directly to a call named `register`, `register_*` or `add_*`. Examples of withheld evidence include unresolved names, a shadowed binding, a type-checking branch and imports seen only in tests. This is evidence in source code. Whether that call executed in a particular run is unknown. [Import and call checks](COMMON/rq1_production.py)
3. **Admit and audit each file independently.** A manually admitted module or another discarded module cannot serve as the independent caller. Recovery adds the file as an eligible target. The existing assertion and historical-reference rules still decide whether a particular test verifies it. When `csv_summary=True` and `csv_RQ1=True`, the enabled run writes its per-file evidence to `rq1_recovered_modules` in the summary. The target path, installed module name, wheel configuration, caller, import and use lines, use kind and snapshot SHA make each admission inspectable. An empty JSON object means the detector recovered zero files for that repository. [Regression cases](Wilson/tests/test_rq1_production_folders.py)

**Six-repository comparison.** We ran the switch off and on at the same six local revisions with empty production-directory overrides. The included, automatic and manual selections contained 14,179, 13,761 and 13,862 test files respectively. We compared the same selected paths and method exclusions in each mode, then joined the results by repository, commit, mode and test path. Each path appears once within a mode.

| Repository | Git revision | Eligible module files, off → on | Recovered Python modules |
|---|---|---:|---|
| Airflow | `3d1c11431dd3` | 5,183 → 5,186 | `airflow.listeners.spec.asset`, `airflow.listeners.spec.dagrun`, `airflow.listeners.spec.importerrors` |
| Beam | `dfa76d747fa2` | 6,391 → 6,391 | 0 |
| Iceberg | `bdeb3627537e` | 3,696 → 3,696 | 0 |
| Iceberg Python | `9abf5b1919f5` | 108 → 108 | 0 |
| Spark | `54d8fc34ea41` | 4,775 → 4,775 | 0 |
| Superset | `0966aa6cf704` | 4,667 → 4,667 | 0 |

Airflow's wheel includes `src/airflow`. Its `listener.py` imports all three modules on line 24 and passes `dagrun`, `asset` and `importerrors` to `add_hookspecs` on lines 43, 45 and 46. The package initialiser supplied no separate qualifying use. The earlier manual directory trial admitted that fourth file. JVM, Go and frontend build layouts fall outside this detector. Superset's TypeScript `src/spec/index.tsx` exports test helpers and remains outside its scope. [Airflow wheel](https://github.com/apache/airflow/blob/3d1c11431dd33273b5971e257d51225fd2dbf4f2/airflow-core/pyproject.toml#L270-L283) · [Airflow use sites](https://github.com/apache/airflow/blob/3d1c11431dd33273b5971e257d51225fd2dbf4f2/airflow-core/src/airflow/listeners/listener.py#L22-L46) · [Superset test helper](https://github.com/apache/superset/blob/0966aa6cf70451fb518c2f3fc636f1c65857195b/superset-frontend/packages/superset-ui-core/src/spec/index.tsx#L19-L47)

| Figure 4, all six repositories | Single, Δ | Multiple, Δ | Ambiguous, Δ | Unmatched, off → on | Review required, off → on | Verified pairs added / removed |
|---|---:|---:|---:|---:|---:|---:|
| No exclusions | 0 | 0 | 0 | 2,909 → 2,908 | 7,806 → 7,807 | 0 / 0 |
| Automatic | 0 | 0 | 0 | 2,707 → 2,706 | 7,639 → 7,640 | 0 / 0 |
| Manual | 0 | 0 | 0 | 2,785 → 2,784 | 7,656 → 7,657 | 0 / 0 |

The same five Airflow test files each gained a filename candidate in every mode. One changed classification. For `tests/unit/listeners/test_importerrors.py`, the new candidate declares listener hooks, while the test exercises an update through the collection module and checks captured events and mock calls. The matcher found insufficient evidence to attribute those checks to `listeners/spec/importerrors.py`. Its status became Review required and its timing remained Unresolved. The other four files kept their matching status. [Airflow test at the pin](https://github.com/apache/airflow/blob/3d1c11431dd33273b5971e257d51225fd2dbf4f2/airflow-core/tests/unit/listeners/test_importerrors.py#L24-L85) · [Figure 5 timing comparison](TRACE.md#automatic-module-recovery-and-git-timing)

**Suggested report wording.** “Across six repositories, combining explicit wheel configuration with statically resolved production use recovered three Airflow modules and gave five test files an additional candidate each. One file moved from unmatched to review required. The verified test–module pairs and their Git introduction orderings remained identical under all three exclusion modes.”

## Hybrid comparison

Full Hybrid v2 unions Wilson and Vic selected paths and distinct links, cross-matches missing native cohorts and preserves the source of each link. Its Single/Multiple labels include heuristic links and are not proof of assertion completeness. See [Hybrid timing](Wilson/HYBRID_TIMING.md).
