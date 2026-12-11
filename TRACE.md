# How RQ1 traces a test file and its module through Git

## Primary method: targets at test creation

RQ1 asks whether a test file was introduced before, in the same commit as, or after the modules checked by its **first committed version**. The unit of analysis is one selected test file per repository and exclusion mode. The main script selects `target_basis="origin"`. [Run configuration](Wilson/scripts/main.py) · [Report fields](COMMON/README.md#summary-csv)

Optimized executions reuse immutable Git object reads, unchanged Python syntax facts and compatible verified evidence computations, without changing these decision rules. Missing or retryable evidence is not frozen as a resolved result. [Execution performance audit](Wilson/PERFORMANCE.md).

1. **Locate the original test.** Select the cohort at the study revision, then trace each surviving test file back to its introduction, following verified renames and accounting for path reuse. Read the original source at `origin_test_commit` and `origin_test_path`. [History tracer](COMMON/tools_history.py) · [Origin matcher](COMMON/rq1_origin.py)
2. **Identify what that version checked.** Resolve its assertions and calls using the imports, fixtures and production declarations at that commit. If an original check refers to a module introduced later, a unique binding to a later declaration available at the study revision can corroborate it. The evidence records both `assertion_revision` and `declaration_revision`. A filename or bare import alone leaves the target unverified. [Historical and forward checks](COMMON/rq1_origin.py) · [Forward-reference regression cases](Wilson/tests/test_rq1_forward_targets.py)
3. **Compare and count.** Compare the test introduction with each verified original module’s introduction using Git ancestry. Each pair can contribute to the pair totals. Each test contributes **once** to the file totals. Two or more verified original targets give a `Multiple` match. Different definite orders give `Mixed`; complete pairs with one common definite order give `Before`, `Same` or `After`. Insufficient evidence can yield `Unresolved`, and known introductions on incomparable branches can yield `Unclear`. [Pair and file decisions](COMMON/tools_repo.py)
4. **Record later evidence.** The summary includes the snapshot comparison for the same cohort in `rq1_snapshot_baseline`. When detailed export is enabled, `subsequent_target_evidence` records supported observations for snapshot targets outside the verified original set. An observed commit establishes that the check existed by then. Finding its earliest occurrence requires sufficient intervening history. [Later observations](COMMON/rq1_observations.py)

**Worked example.** T checks A on November 1. B is introduced on November 2, T adds a check for B on November 3, and A is introduced on November 4.

| Basis | Evidence and result | Count |
|---|---|---|
| Origin (primary) | The original check for A precedes A’s introduction. | 1 test file, `Single / Before` |
| Snapshot (assertion comparator) | The final T checks A and B, and the test file predates both module files. | 1 test file, `Multiple / Before`, with 2 verified pairs |
| Later observation | The November 3 check for B follows B’s November 2 introduction. | Supplementary evidence on the same file |

The A/B history is covered by a [Git-backed regression test](Wilson/tests/test_rq1_origin_targets.py).

## Snapshot assertion comparator methods

The following execution table describes assertion matching at the pinned snapshot. The archived study counts used Tree-sitter discovery alone. Each new origin run computes a Snapshot comparator for the cohort selected with its configured detectors. This is distinct from the [Vic-derived Baseline](#name-baseline-timing).

| Method in execution order | Evidence examined | Contribution to RQ1 | Development evidence (UTC) |
|---|---|---|---|
| [1. Select the snapshot and test cohort](#1-select-the-snapshot-and-test-cohort) | Pinned Git tree, exclusion mode and retained test methods | Defines which test files the result describes. | Sets the denominator for all runs. |
| [2. Find candidate production modules](#2-find-candidate-production-modules) | File role, filename, package roots, optional directory exceptions and optional wheel-and-caller evidence | Nominates targets for investigation. | Automatic recovery added three eligible Airflow modules. Every verified pair kept its timing in all 18 repository/mode comparisons. [File counts](#automatic-module-recovery-and-git-timing) |
| [3. Trace Python assertions](#3-trace-python-assertions) | Checked expressions, expected-exception calls, imports and local assignments | Follows a checked value or a verified write to the object under test. | The checked-state rule corrected one Superset Single from Before to After. |
| [4. Resolve Python fixtures and declarations](#4-resolve-python-fixtures-and-declarations) | Fixture definition, constructor, class member, explicit re-export | Verifies the implementation behind a checked name. | Fixture and re-export evidence present by 00:28. Individual timing deltas unavailable. |
| [5. Trace Java and Scala assertions](#5-trace-java-and-scala-assertions) | Framework argument order, types, constructors and local helpers | Resolves the module supplying the actual value, including a duplicate class when its Gradle owner is verified. | The latest trial isolates Gradle project disambiguation. |
| [6. Trace JavaScript and TypeScript assertions](#6-trace-javascript-and-typescript-assertions) | Relative imports, observed expressions and supported React screen checks | Resolves a checked export or a rendered component. | Web changes are included in the combined matching results. |
| [7. Inspect historical test references](#7-inspect-historical-test-references) | Initial version at the current test path and selected subsequent edits | Establishes that a specific check referred to a target in an observed revision. | 113 files with checked references by 01:13. Timing effect measured jointly. |
| [8. Inspect historical co-edits (“Git detail”)](#8-inspect-historical-co-edits) | Old and new test and implementation blobs in the same commit | Can establish or corroborate a link when the checked expression and corresponding declaration change. | 262 files with Git co-edit evidence at 00:28. Timing effect measured jointly. |
| [9. Classify the test-to-module evidence](#9-classify-the-test-to-module-evidence) | Verified targets, unverified candidates and unresolved checks | Determines which pairs can be timed and which files qualify for the strict single-module analysis. | The 01:13 run had 24 more Single files than the 00:33 run. |
| [10. Trace each file’s introduction](#10-trace-the-introduction-of-each-file) | Additions, deletions, file types, object IDs and merge parents reachable from the pin | Identifies the introduction of the file that survives to the snapshot. | 510 existing pairs gained an order after tracing path reuse. [Breakdown below](#which-changes-can-be-traced-to-individual-records) |
| [11. Follow renames](#11-follow-exact-and-edited-renames) | Unique identical blobs, then bounded similarity checks | Preserves file identity across moves or records why the origin is unknown. | No isolated rename-rule comparison was saved. |
| **[12. Compare the two introductions](#12-compare-the-introduction-commits)** | **Commit equality, ancestry and continuous presence in a parent tree** | **Assigns Before, Same, After, Unclear or History unresolved to each verified pair.** | The parent-presence rule recovered 125 previously unresolved baseline pairs. |
| [13. Aggregate and report](#13-aggregate-once-per-selected-test-file) | Pair outcomes and completeness of target evidence | Gives each selected file one timing result per mode and preserves unresolved cases in the denominator. | Whole-file results recorded from 00:28. Adding the by-status breakdown at 00:33 gave zero timing deltas. |

RQ1 asks whether a **test file** was created before, in the same commit as, or after **the module it tests**. The implementation treats a module as a repository file. A test can predate its current target because a later edit changed what the test exercises. A file-level Before result alone cannot establish when that particular assertion was written or whether the developer followed test-driven development.

## What do T and M mean?

For each test–module pair, **T** and **M** stand for two Git commits. The export identifies each commit by its SHA (commit ID).

| Symbol | Meaning | Field in `module_results` |
|---|---|---|
| **T** (test) | The commit that introduced the **test file**. | `test_add_commit` |
| **M** (module) | The commit that introduced the **production file that the test checks**. | `module_add_commit` |

For example, suppose commit `A` adds `parser.py` and its child commit `B` adds `test_parser.py`. Here **M = A** and **T = B**, so the test is **After**. If `A` adds the test and `B` adds the module, the test is **Before**. If `A` adds both files, **T = M** and the result is **Same**.

## Measured changes across analysis runs

The snapshot baseline methods table follows **execution order**. The tables below follow **development history** wherever a comparable run was saved. Each row uses the six pinned repositories in **No exclusions** mode, with 14,179 selected test files. A Single file can enter or leave the strict cohort as its target evidence changes. The companion CSV retains the original counts for each repository and all three modes, the saved run time, and the SHA-256 of its source summary. [Archived checkpoint counts](Wilson/results/history/timing_checkpoints.csv) · [Published summary](Wilson/results/summary.csv)

**How to read the tables.** The first available row for a metric gives absolute counts. Each following row gives the net change from the previous saved run for that metric. The denominator column always gives the absolute total. A zero is a measured net change of zero. A dash means the export had no such metric. Times are the December 2026 summary file timestamps in UTC. A label moving to Before, Same or After measures a classification change. Accuracy requires a separately validated target and history.

### Single-module test files

| Saved run (UTC) | What changed in the recorded run | Single files | Before | Same | After | Unclear | History unresolved |
|---|---|---:|---:|---:|---:|---:|---:|
| 7 Dec 23:39 | First retained six-repository export with Single timing. | 566 | 13 | 296 | 179 | 0 | 78 |
| 8 Dec 00:28 | Expanded checked-target evidence, including fixtures, re-exports and Git co-edits. First export of timing for all selected files and verified pairs. | 774 | +4 | +112 | +64 | 0 | +28 |
| 8 Dec 00:33 | Added the Figure 5 breakdown by matching status. All previously exported timing counts agree. | 774 | 0 | 0 | 0 | 0 | 0 |
| 8 Dec 01:07 | New checked-reference evidence and target matching run. The number of files with historical evidence rose from 262 to 368. | 800 | +1 | +16 | +12 | 0 | −3 |
| 8 Dec 01:09 | Airflow contributed two fewer Same pairs and two fewer files with historical evidence. Its whole-file counts held steady. | 800 | 0 | 0 | 0 | 0 | 0 |
| 8 Dec 01:11 | Match-status counts held steady in each repository. Pairs with unresolved history fell by 374 as pairs with known orders increased. | 800 | 0 | +10 | +12 | 0 | −22 |
| 8 Dec 01:13 | Final verification changed match counts in Beam, Iceberg and Spark. The saved export has two fewer Single files and three more Unresolved files overall. | 798 | 0 | 0 | −2 | 0 | 0 |

The earliest comparable Single cohort had 566 files. The 01:13 cohort had 798, with **18 Before, 434 Same, 265 After, 0 Unclear and 81 History unresolved**. The exports pin the Apache source revisions. They do not record a revision of the analysis code for every edit. Where several rules changed between exports, only their combined timing delta is known.

### All selected test files (Figure 5)

| Saved run (UTC) | Selected files | Before | Same | After | Unclear | Mixed | Unresolved |
|---|---:|---:|---:|---:|---:|---:|---:|
| 7 Dec 23:39 | 14,179 | — | — | — | — | — | — |
| 8 Dec 00:28 | 14,179 | 18 | 423 | 266 | 0 | 640 | 12,832 |
| 8 Dec 00:33 | 14,179 | 0 | 0 | 0 | 0 | 0 | 0 |
| 8 Dec 01:07 | 14,179 | +1 | +17 | +14 | 0 | +27 | −59 |
| 8 Dec 01:09 | 14,179 | 0 | 0 | 0 | 0 | 0 | 0 |
| 8 Dec 01:11 | 14,179 | 0 | +10 | +13 | 0 | +65 | −88 |
| 8 Dec 01:13 | 14,179 | 0 | 0 | −2 | 0 | −1 | +3 |

### Verified test–module pairs

| Saved run (UTC) | Verified pairs | Before | Same | After | Unclear | History unresolved |
|---|---:|---:|---:|---:|---:|---:|
| 7 Dec 23:39 | — | — | — | — | — | — |
| 8 Dec 00:28 | 8,219 | 856 | 2,948 | 3,202 | 1 | 1,212 |
| 8 Dec 00:33 | 8,219 | 0 | 0 | 0 | 0 | 0 |
| 8 Dec 01:07 | 8,306 | +27 | +50 | +139 | 0 | −129 |
| 8 Dec 01:09 | 8,304 | 0 | −2 | 0 | 0 | 0 |
| 8 Dec 01:11 | 8,304 | +56 | +153 | +165 | 0 | −374 |
| 8 Dec 01:13 | 8,294 | −1 | 0 | −6 | 0 | −3 |

### Effects of the three tested rules

Six repository pins and 42,092 selected test-path/mode records were the same throughout the comparison. Each row below shows the change from enabling **one additional rule**. Parent presence was replayed on the saved baseline pairs and its positive paths were checked in the actual parent trees. The second stage ran the normal analysis with Gradle disambiguation disabled. The final stage enabled all three rules. Each denominator is the total after the change in **No exclusions** mode. In the last column, Single and Pair use `History unresolved`. Whole file uses `Unresolved`. [Counts for each repository and mode](Wilson/results/history/timing_checkpoints.csv)

| Rule added | Unit | Denominator | Δ Before | Δ Same | Δ After | Δ Unclear | Δ Mixed | Δ Unresolved |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| Parent presence | Single | 798 | 0 | 0 | +11 | 0 | — | −11 |
| Parent presence | Whole file | 14,179 | 0 | 0 | +13 | 0 | +6 | −19 |
| Parent presence | Pair | 8,294 | +20 | 0 | +105 | 0 | — | −125 |
| Checked state writer | Single | 798 | −1 | 0 | +1 | 0 | — | 0 |
| Checked state writer | Whole file | 14,179 | −1 | 0 | +1 | 0 | 0 | 0 |
| Checked state writer | Pair | 8,294 | −1 | 0 | +1 | 0 | — | 0 |
| Gradle ownership | Single | 872 | 0 | +54 | +7 | 0 | — | +13 |
| Gradle ownership | Whole file | 14,179 | 0 | +55 | +7 | 0 | +14 | −76 |
| Gradle ownership | Pair | 8,549 | +3 | +172 | +31 | 0 | — | +49 |

The writer replaced one verified Superset target. Its Before count fell by one, with the same number of test files and pairs. Gradle contributed evidence in 240 Iceberg test files. It introduced additional pairs whose histories still could not be ordered. The final run contains 130 parent-witness pairs (20 Before, 110 After), including witnesses on newly verified targets. This explains why the final witness total can exceed the first stage’s 125.

**Checks against pinned source and Git history**

| Rule | Verified case in the trial |
|---|---|
| Parent presence | Six of the eight previously unresolved PyIceberg pairs qualified as After. Two of their test files were already Mixed and four still had incomplete target evidence, so the whole-file counts for PyIceberg held steady. [Example test introduction](https://github.com/apache/iceberg-python/commit/ddd8309888a3df6d9cc1317f5c723ef4795082ef) |
| Checked state writer | Superset's `tests/unit_tests/queries/dao_test.py` changed from Before against `superset/utils/json.py` to After against `superset/daos/query.py`. The test's introduction also added the checked write to the existing DAO file. A later change switched the test to the project JSON decoder. [Test and DAO change](https://github.com/apache/superset/commit/93e1db4bd9d045b8a9b345733a60139cb213ab86) · [Decoder import change](https://github.com/apache/superset/commit/07b2449bd777cf04a266f1de3d72af6874b9c305) |
| Gradle ownership | Iceberg's Flink 1.20 `TestPoolWithWakeup` and its production class share introduction `0440aa68`. Three checks support the Same pair. Nine unresolved checks keep the file Unresolved. Across 240 Iceberg files, 1,963 assertion records retained a verified module. Another 114 records carried a Gradle project tag but had an empty module after the remaining checks. [Project mappings](https://github.com/apache/iceberg/blob/bdeb3627537e2f4418553c7af4b7ee64774a0318/settings.gradle#L115-L138) · [Test at the pin](https://github.com/apache/iceberg/blob/bdeb3627537e2f4418553c7af4b7ee64774a0318/flink/v1.20/flink/src/test/java/org/apache/iceberg/flink/source/reader/TestPoolWithWakeup.java#L30-L73) · [Joint introduction](https://github.com/apache/iceberg/commit/0440aa6837337a8109b892d81b27d42cf75348c9) |

### Which changes can be traced to individual records?

We joined the 00:33 and 01:13 detailed exports on repository and test path, and matched pairs by production path. All 14,179 selected test paths and all 8,219 original verified pairs were present in both runs. For the 510 existing pairs whose timing changed, the new `history_note` records that the tracer resolved the current lineage across path reuse. This is the evidence tying those changes to method 10. Newly identified targets have a different denominator. [Path-reuse logic](COMMON/tools_history.py#L412) · [Pair and file decisions](COMMON/tools_repo.py#L1298)

| Change from 00:33 to the 01:13 run | Before | Same | After | Unclear | History unresolved |
|---|---:|---:|---:|---:|---:|
| Existing verified pairs whose file history became traceable | +81 | +175 | +254 | 0 | −510 |
| 75 newly identified pairs added to the analysis | +1 | +26 | +44 | 0 | +4 |
| **All verified pairs, net change** | **+82** | **+201** | **+298** | **0** | **−506** |
| Existing Single files with the same target whose history became traceable | +1 | +11 | +14 | 0 | −26 |
| 24 files newly qualifying as Single | 0 | +15 | +8 | 0 | +1 |
| **Strict Single files, net change** | **+1** | **+26** | **+22** | **0** | **−25** |

Over this interval, 55 selected files gained their first verified target, 113 had evidence of a historical checked reference, and 144 went from Unresolved to a whole-file outcome. A file may appear in more than one of these groups. The archived comparison supports the combined result of the evidence readers. It does not establish how many Before, Same or After outcomes each assertion, fixture, helper or historical-reference rule produced independently.

The earlier two-repository naming pilot and its expansion from 40 to 820 selected Python tests used a different population. On the 40 shared paths, the chosen module, match status and timing agreed. Their overall counts therefore start a separate series. Individual refactors, early chart screenshots and changes without a matched before/after export have **no measured per-change delta** in this record. [Pilot pairs](results/rq1-pilot/apache-airflow-and-apache-beam/pairs.csv) · [Expanded study pairs](results/rq1-full/apache-airflow-and-apache-beam/pairs.csv)

For the next optimisation, save a summary immediately before and after the change using the same repository pins, exclusion mode and selected test paths. Compare Single, whole-file and pair counts separately. Preserve the per-file evidence when claiming that a particular rule changed the answer for a particular target.

## Implemented methods

### 1. Select the snapshot and test cohort

The main analysis pins one commit per repository. Each mode takes the union of Tree-sitter candidates and files matching the configured filename patterns in the specified folders. It applies the mode's scope rules and passes each retained path once, with its excluded methods, to the matcher. The optional per-file export records which detector found the path. Evidence from the original test source determines its production targets. [Test-file detection and report fields](MATCH.md#reading-the-counts) · [Analysis entry point](Wilson/scripts/repository_analysis.py)

The `allow_fetch` setting controls which Git objects are available as evidence. A local-only run (`False`) can leave an original target unresolved when its source is missing. Enabling downloads (`True`) can supply that source on a later run at the same commit. Record the setting when comparing runs on a partial clone. [Run options](COMMON/README.md#main-repository-analysis)

When an original assertion calls a helper from another selected test file, the matcher checks that file's Git lineage and its role in the historical version. A confirmed test dependency is recorded as `test_dependency`. A production file that previously occupied the same pathname can still qualify as a target. [Origin matcher](COMMON/rq1_origin.py) · [Regression cases](Wilson/tests/test_tools_pattern.py)

**RQ1 alignment.** Specifies the population for every count and keeps changes in repository contents from confounding the mode comparison.

**Suggested report wording.** “We evaluated all exclusion modes at the same commit and recorded the number of test files remaining after test-method selection.”

### 2. Find candidate production modules

The matcher indexes supported production blobs at the pin and omits recognized test, fixture, example and documentation paths. It strips naming conventions such as `test_`, `Test`, `.test`, `Spec` or `Suite` from test filenames and looks up the resulting stem within the relevant language family. Python package roots also help resolve import paths. Several files can share a stem, and an assertion can lead to a file with a different name. [Production index and candidate lookup](COMMON/tools_repo.py#L824) · [Python package index](COMMON/rq1_python.py)

A researcher can use `production_include_folders` to admit a repository-relative folder whose name would otherwise exclude a production package. For instance, allowing `src/listeners/spec` permits ordinary modules directly inside that package and its eligible subdirectories. A nested `fixtures` directory remains excluded. The same exception applies across the three exclusion modes within the specified repository. Selected tests and conventional test filenames remain ineligible as production targets. A newly eligible module still needs independent evidence linking it to the test before its Git introduction can contribute to timing. [Directory rule](COMMON/tools_repo.py) · [Matching and timing regression](Wilson/tests/test_rq1_production_folders.py)

**Verification, 8 December 2026.** We reran the six local HEADs with automatic remote selection, the existing manual exclusions and empty production-directory exceptions. All 50 fields agreed in all 18 repository/mode rows, including file and pair timing counts. An isolated Airflow run at `3d1c11431d` admitted `airflow-core/src/airflow/listeners/spec`. Four additional files became eligible. One test moved from Unmatched to Review required in each mode. All verified target sets and file timing outcomes agreed with the baseline. [Reference summary](Wilson/results/summary.csv) · [Directory exception trial](MATCH.md#airflow-directory-exception-trial)

**RQ1 alignment.** Narrows the search for “the module it tests”. A matching filename alone supplies no verified timing pair.

**Suggested report wording.** “Filename conventions nominated possible counterparts. A target contributed a timing observation only when the analysis found evidence linking it to checked behaviour.”

#### Automatic module recovery and Git timing

We compared the optional Python module recovery switch off and on using the same snapshot and retained test methods within each repository and mode. The Manual cohort uses the historical six-repository folder list from that experiment, not the final five-repository cohort. Newly eligible modules go through the existing assertion and Git evidence checks before a pair can contribute to timing. The switch supplies no introduction date or ancestry evidence. [Matching rules, pinned revisions and results](MATCH.md#automatic-recovery-of-directory-filtered-python-modules)

| Selection | Test files | Before | Same | After | Unclear | Mixed | Unresolved |
|---|---:|---:|---:|---:|---:|---:|---:|
| No exclusions | 14,179 | 18 | 505 | 312 | 0 | 751 | 12,593 |
| Automatic | 13,761 | 17 | 504 | 305 | 0 | 736 | 12,199 |
| Manual | 13,862 | 17 | 504 | 307 | 0 | 738 | 12,296 |

These file counts apply to both runs. The delta was **0 in every timing column**, including pair-level History unresolved. Joining individual records also found zero added pairs, removed pairs, or changed orderings for existing pairs. Figure 5 does show one file moving between rows in each mode. Airflow's `test_importerrors.py` remains in the Unresolved timing column, moving from the Unmatched row to Review required when a plausible module becomes available.

**Suggested report wording.** “Recovering three additional eligible production modules changed one test file's matching status. No verified pair or file-level timing assignment changed in the observed repositories.”

### 3. Trace Python assertions

The Python reader parses test functions with `ast`. For a statement such as `value = parse(raw)` followed by `assert value == 3`, it follows the assignment to the imported binding of `parse`. It also handles supported `self.assert*` calls, `pytest.raises` and `self.assertRaises` forms. Mere imports and setup calls supply no checked value. Rebinding a local name, a recognized monkeypatch, a branch-dependent value or a comparison with competing production operands can prevent attribution. [Python assertion reader](COMMON/tools_repo.py#L941) · [Assertion cases](Wilson/tests/test_repo_assertions.py)

The checked-state rule handles one additional Python pattern. A test passes a freshly constructed object and a literal payload to a writer, then immediately checks a key in a collection decoded from that object’s field. It requires evidence that the selected literal input item initially lacks the checked key, and rejects unsupported codec settings that could replace the output. The matcher follows the writer’s loop, the assignment that adds the checked key, and the setter that serializes the collection back to the same field. It checks the collection, index, input keys, receiver and codec bindings at the pin. In the Superset case the payload initially has `name`, and `QueryDAO.save_metadata` adds `column_name`. The later call to `json.loads` exposes the result. The exported evidence records both the writer and the observer, including the write and setter locations. [Checked-state implementation](COMMON/rq1_python_state.py) · [Writer regression cases](Wilson/tests/test_rq1_python_writer.py)

**RQ1 alignment.** Identifies the production binding the reader can resolve from a checked expression. The line containing the assertion provides evidence for a link, with no date or order attached.

**Suggested report wording.** “For Python tests, we traced supported assertions and expected-exception checks through local assignments and imports to identify candidate production declarations. For a supported state-mutation pattern, we traced the checked key to the call that wrote the observed field.”

### 4. Resolve Python fixtures and declarations

For supported pytest fixtures, the reader follows a constructor in the test file or an ancestor `conftest.py`, accounts for nearer definitions and looks up the checked member on the resolved class. It checks that the production module contains the declaration at the pin and can follow one explicit re-export to a verified destination. Shadowed or dynamic bindings and missing declarations can leave a check open. For a fixture link, the export can identify the fixture path, line and constructor. [Fixture and package binding](COMMON/rq1_python.py) · [Pinned declaration checks](COMMON/tools_repo.py#L1187)

**RQ1 alignment.** Allows a test to be paired with the implementation it calls through a fixture or imported name.

**Suggested report wording.** “We resolved supported fixture constructors and explicit re-exports against the same repository snapshot and retained unresolved bindings for review.”

### 5. Trace Java and Scala assertions

The JVM reader resolves imported or qualified classes, constructors and local bindings. To attribute a member to a production file, it normally requires a unique path for the declaring type in the production index at the pin. It uses the assertion framework to identify the actual operand. For example, the usual JUnit equality call puts the expected value first, while TestNG puts the actual value first. Supported Google Truth chains use the subject of `assertThat`. For an eligible local assertion-only helper, the reader can map the caller’s arguments to the checked argument one call deep. Expected-value providers can appear separately in the evidence. [JVM reader](COMMON/rq1_jvm.py#L277) · [JVM cases](Wilson/tests/test_rq1_jvm.py)

For duplicate qualified types the Gradle reader can narrow the candidates. It reads the pinned settings, project-directory mappings, local build scripts and supported local script applications. A test in a conventional Java or Scala test source set must have a matching declaration in its own project’s main sources. The reader checks the project dependencies it can resolve for competing declarations. Unsupported source layouts, competing reachable declarations or an incomplete build model leave the candidates open. The analysis models the pinned repository’s supported build declarations. Arbitrary plugin code and classes supplied by external binaries are outside this model. The rows record `gradle_settings` and `gradle_project_dir`. Count a verified link only when the row also has a nonempty `module`. Historical single-file replay lacks the build evidence to certify that link at an older revision. [Gradle reader](COMMON/rq1_gradle.py) · [Build ownership regressions](Wilson/tests/test_rq1_jvm_gradle.py)

**RQ1 alignment.** Distinguishes the module under test from a module used to construct the expected answer.

**Suggested report wording.** “For Java and Scala, framework-specific argument positions, local type bindings and supported assertion helpers identified the declaration supplying the actual value. For duplicate declarations, we accepted the test’s own Gradle project when its supported build configuration identified a single applicable source.”

### 6. Trace JavaScript and TypeScript assertions

The web reader follows supported `expect(actual)` and assertion calls through local bindings, relative imports and exports. For a React Testing Library screen check, it can link the query to a single rendered component when it recognizes the render, the query and the corresponding JSX literal. A competing render, an unknown helper or a dynamic value can leave the target open. [Web reader](COMMON/rq1_web.py#L430) · [Web cases](Wilson/tests/test_rq1_web.py)

**RQ1 alignment.** Links a checked result or rendered UI to a production module, including tests whose filenames differ from the component.

**Suggested report wording.** “For JavaScript and TypeScript, we followed the observed expression to a repository export and attributed supported screen assertions to a uniquely identified rendered component.”

### 7. Inspect historical test references

The reader uses `git log --first-parent --diff-merges=first-parent --root --no-renames --raw` to recover blob IDs. For nominated checks, it examines the initial version at the **current path**, when reachable, plus up to eight recent modifications. A merge changing the test or a break in that path’s lifetime stops the search. A change to the test alone can provide evidence. Supported cases include Python imported class members and explicitly raised project exceptions, Java Google Truth subjects and React screen checks. It accepts an observed introduction of the checked binding or assertion signature when it appears in the new version and was absent from the previous one (or the path was newly added). If it uses the pinned declaration to verify a reference to a module introduced later, the export records that declaration revision separately. [Historical reference reader](COMMON/rq1_git_references.py#L61) · [History evidence tests](Wilson/tests/test_rq1_git_detail.py)

**RQ1 alignment.** Explains when the available evidence places a checked reference in a test. The bounded search generally cannot establish its earliest occurrence. A reference is reported as present at test creation only when its SHA equals the traced test origin.

**Suggested report wording.** “We inspected selected historical versions for a checked reference, recorded the revision supporting the binding, and distinguished a reference at file creation from one observed in a later edit.”

### 8. Inspect historical co-edits

The co-edit reader uses `git log --no-merges --topo-order --raw --no-renames` to locate commits that modified both existing paths. It examines at most eight qualifying commits per nominated pair, with at most 32 changed paths per commit. It reads the old and new objects using `git cat-file --batch`. For supported Python cases, a check added or removed in the test must correspond to a changed declaration, with the fixture binding verified on the relevant revision where required. This can resolve a previously unverified candidate. For selected JVM and web cases, an added checked expression and a changed implementation can corroborate an existing link. An unavailable or oversized blob can leave this evidence missing. [Co-edit reader](COMMON/rq1_git_detail.py#L341)

In Airflow, for example, the reader can compare a removed fixture-based check of `get_role` with the change to that member. The SHA of this co-edit goes in `git_commit`. The pair classifier separately looks up when the two files were created. [Airflow co-edit](https://github.com/apache/airflow/commit/ae8cdf76eb5b39199380ae720ace5e967d86d844)

**RQ1 alignment.** Addresses uncertainty about the target. Modification of two existing files in the same commit cannot establish joint creation.

**Suggested report wording.** “We used bounded commit-diff inspection to corroborate test–module relationships when a changed check referred to a changed declaration. Joint modification alone was insufficient evidence for a Same result.”

### 9. Classify the test-to-module evidence

**Figure 4** counts selected test files. The implementation assigns **Multiple** first when at least two targets are verified, even if another assertion is unresolved. Exactly one verified target gives **Single** (CSV `Matched`) when the retained evidence is complete, otherwise **Review required**. With no verified target, missing methods or evidence flagged for review take precedence. Of the remaining cases, multiple candidates give **Ambiguous**, one unverified candidate gives **Review required**, and zero candidates gives **Unmatched**. The five groups sum to `rq1_selected`. Adding `rq1_scope_excluded_files` reconciles this number with Figure 3’s test candidates. [Matching implementation](COMMON/tools_repo.py#L1237) · [Chart definitions](COMMON/README.md#summary-csv)

With a verified target the reader can time that individual pair even if other checks in the same file remain open. A selected test with no verified target has zero pair records and retains its file-level row. Target resolution supports Python, Java, Scala, JavaScript and TypeScript. The discovery scanner also detects tests in other languages. [Target readers and status precedence](COMMON/tools_repo.py)

**RQ1 alignment.** The Single group answers the singular-module question directly. Partial and multiple matches preserve evidence for individual targets and show how much of the initial test population the strict result covers.

**Suggested report wording.** “We report complete single-module matches as the primary RQ1 cohort and give separate counts for verified pairs, multi-module files and files whose targets remain uncertain.”

### 10. Trace the introduction of each file

The history index enumerates regular files at the pin (`git ls-tree -rz --full-tree`) and scans reachable commit IDs, parent IDs and raw tree changes (`git log --topo-order --full-history --diff-merges=combined --no-renames --raw`). When several commits added the same path, it follows the surviving regular-file lineage across deletions, re-additions and type changes. For competing branch histories it compares the merge tree with each parent using `git diff-tree --stdin`. A unique regular-file addition in a root commit is an observed origin. An initial import or a later file split limits what that origin tells us about earlier development. [History index and merge-parent checks](COMMON/tools_history.py#L176) · [Reviewed import and split examples](results/rq1-pilot/apache-airflow-and-apache-beam/VALIDATION.md)

**RQ1 alignment.** Supplies the introduction commit for each side of a verified test–module pair. Looking up only the oldest addition with today’s pathname could assign a previous occupant’s history to the current file.

**Suggested report wording.** “For each verified pair, we traced the regular files present at the pinned commit to their surviving introductions, checking path reuse and competing merge parents.”

### 11. Follow exact and edited renames

Git records an addition and a deletion for a file move. The tracer tests whether they represent the same file, first by blob identity and then, for an edited move, with `git diff-tree -M50%` at the default threshold. It repeats this process along verified predecessors. The table explains how it handles competing histories for either side of a pair. [Rename and lineage implementation](COMMON/tools_history.py#L403) · [Executable history cases](Wilson/tests/test_file_history.py)

| Situation | Implemented decision |
|---|---|
| A path was deleted, recreated or changed type | Follow additions that can reach the pinned regular file across uninterrupted history. A later genuine recreation may have a new origin. Restoring identical deleted content or crossing an unresolved type change can leave the lineage open. |
| Several branches added the path | Inspect the merge against its actual parents. An identical surviving entry can identify the contributing parent. Multiple surviving origins, no verifiable addition, or an introduction attributable only to a merge leave the origin unknown. |
| A path moved with identical content | Follow the predecessor when exactly one deleted file and one added file share the identity. Competing identical blobs leave the origin unknown. |
| A path moved and its content changed | Check same-extension candidates using the project’s default Git rename similarity threshold of 50%. Check competing sources and destinations. The default candidate limit is 32. In bulk changes the search can narrow to the same basename and records that restriction. Equal or stronger competing matches, an unverified same-name deletion, or an unmanageable set leave the origin unknown. With no plausible predecessor, the tracer can accept the unique addition. |
| A required object or verification is unavailable | A missing/nonregular path at the pin or at its proposed addition, unavailable rename blobs after attempted retrieval, or failure to verify a candidate’s ancestry or similarity can leave that file’s SHA empty. The affected side and reason are recorded in `history_note`. |
| The history analysis cannot run | A shallow repository is rejected. An invalid revision, failure to build the history index, or Git error during the final ancestry comparison is an execution failure. A chart can show `N/A` when a timing breakdown is unavailable. These conditions do not generate an Unclear pair. |

**RQ1 alignment.** Preserves an older introduction across a verified move and explains which file identities lack sufficient history for an order.

**Suggested report wording.** “We followed unique exact or similarity-supported renames. When more than one predecessor remained plausible or required history was unavailable, we recorded the affected origin and reason as unresolved.”

### 12. Compare the introduction commits

A *pair* is one selected test path and one verified production module path in one repository and mode. The tracer follows each file through verified renames to find its [introduction commit (T or M)](#what-do-t-and-m-mean). With both SHAs available, it compares them in the commit graph. With exactly one available, it can sometimes prove that the other file already existed. Read each label from the **test’s** perspective. A selected test with zero verified targets has a file-level result and contributes zero pairs. [Pair decision](COMMON/tools_repo.py) · [SHA comparison](COMMON/tools_history.py#L141) · [Parent-presence rule](COMMON/tools_history.py#L151)

| Decision | Pair outcome | Example from the six pinned repositories |
|---|---|---|
| T and M have the same SHA | **Same** | Beam, the `it/common` pair `ExceptionUtilsTest.java` → `ExceptionUtils.java`. Both origins are `d639cc8e62`. Git records one commit for both additions. The editing order within that commit is unknown. [Joint introduction](https://github.com/apache/beam/commit/d639cc8e62569803d1afdf8087d60f4945ca12de) |
| T is a strict ancestor of M | **Before** | Airflow, `dev/breeze/tests/test_general_utils.py` → `dev/breeze/src/airflow_breeze/utils/packages.py`. T (`d87ca90374`) precedes M (`da86802370`). The test file already existed when a refactor made it refer to this module. [Test introduction](https://github.com/apache/airflow/commit/d87ca903742cc0f75df165377e5f8d343df6dc03) · [Refactor](https://github.com/apache/airflow/commit/da868023707ceb5a5672d52a3da9bf6018428231) |
| M is a strict ancestor of T | **After** | PyIceberg, `tests/catalog/test_rest_response.py` → `pyiceberg/catalog/rest/response.py`. M (`62ad2cac89`) precedes T (`401c297eec`). [Module introduction](https://github.com/apache/iceberg-python/commit/62ad2cac890224b7d65015d88aff27a0fb80c6d0) · [Test introduction](https://github.com/apache/iceberg-python/commit/401c297eec334b1c8ee0fc4e9418cb0d5e815308) |
| Both SHAs are known and neither is an ancestor of the other | **Unclear** | Beam, `FlinkMetricContainerTest.java` → `SimpleMonitoringInfoBuilder.java`. T is `f57def8955`, M is `c314dfeee0`, and Git answers “no” in both ancestry directions. Both commits are reachable from the analysed snapshot. [Test introduction](https://github.com/apache/beam/commit/f57def89551a6118d79d2a49cfff51ca4715adf1) · [Module introduction](https://github.com/apache/beam/commit/c314dfeee026ea021c34590c524c19235376e2b6) |
| Only M is known, and the test’s current path has continuous regular-file history from M’s parent to the pin | **Before** | Spark, `LiteralExpressionSuite.scala` → `TimestampNanosVal.java`. The test already existed in parent `4a61083f22` when M (`683fd83ae7`) introduced the module. T stays empty. [Test in the parent tree](https://github.com/apache/spark/blob/4a61083f22e605fa0a4c73915499514200902b79/sql/catalyst/src/test/scala/org/apache/spark/sql/catalyst/expressions/LiteralExpressionSuite.scala) · [Module introduction](https://github.com/apache/spark/commit/683fd83ae77a58b9ae7a22b78dd53bcad18ad820) |
| Only T is known, and the module’s current path has continuous regular-file history from T’s parent to the pin | **After** | PyIceberg, `tests/table/test_commit_retry.py` → `pyiceberg/table/__init__.py`. T (`ddd8309888`) added the test and modified the module that already existed in its parent (`63ad2a34e2`). Competing identical predecessor blobs leave M empty. [Module in the parent tree](https://github.com/apache/iceberg-python/blob/63ad2a34e20091dc1f7a27082c34eb6a3690262d/pyiceberg/table/__init__.py) · [Test introduction](https://github.com/apache/iceberg-python/commit/ddd8309888a3df6d9cc1317f5c723ef4795082ef) |
| Both origins are missing, or only one is known and the parent-presence check fails | **History unresolved** | PyIceberg, `tests/io/test_pyarrow.py` → `pyiceberg/table/__init__.py`. T is `4cbf3c2d33`. Competing identical predecessors leave M unknown, and the present module path first appears later in a package rename. T’s parent contains no file at that path. [Test introduction](https://github.com/apache/iceberg-python/commit/4cbf3c2d3322dec24a489ea566d6b99afa18dfd1) · [Package rename](https://github.com/apache/iceberg-python/commit/a001931d0235f6f51a273726ada2f2890ee45ea4) |

**How the parent proves an order.** Let K be the known origin and P its only parent. The history index walks back from the pin along consecutive single-parent commits. K must lie on that chain. Git’s pinned tree must contain the other path as a regular file, and its raw diffs must show no addition, deletion or type change at that path from K through the pin, inclusive. Together these facts prove that the file already existed in P. Ordinary edits preserve this evidence. A root K, a merge between K and the pin (including either endpoint), or a break in path continuity prevents this proof. A successful pair records P, the observed path and K in `module_results[].order_witness`. The earlier file’s exact SHA remains empty. [History index and witness check](COMMON/tools_history.py#L151) · [Positive and negative regression cases](Wilson/tests/test_file_history.py)

**How to reproduce the Unclear decision.** From the project root, run the two queries against the recorded Beam history. Exit status `0` means ancestor, `1` means not an ancestor, and other error statuses require investigation. The classifier checks SHA equality first. For two distinct SHAs, the status pairs `(0,1)`, `(1,0)` and `(1,1)` correspond to Before, After and Unclear. For commits on the same indexed first-parent chain, the implementation can establish the same ancestry relation from their positions. Author dates, commit timestamps and PR numbers do not break ties. [Git ancestry semantics](https://git-scm.com/docs/git-merge-base) · [Executable ancestry tests](Wilson/tests/test_file_history.py)

```sh
beam_repo=data/apache-beam/upstream.git
test_sha=f57def89551a6118d79d2a49cfff51ca4715adf1
module_sha=c314dfeee026ea021c34590c524c19235376e2b6

git -C "$beam_repo" merge-base --is-ancestor "$test_sha" "$module_sha"
echo "$?"  # 1
git -C "$beam_repo" merge-base --is-ancestor "$module_sha" "$test_sha"
echo "$?"  # 1
```

**RQ1 alignment.** This is the operation that assigns the five pair-level RQ1 outcomes. Git authorship dates, commit messages and the order in which files appear in a diff do not establish ancestry.

**Suggested report wording.** “We classified identical introduction commits as Same and used Git ancestry to assign Before, After or Unclear to distinct commits. With one unknown introduction, we accepted a strict ordering when the other file was demonstrably present in the known introduction’s parent and its path remained continuous to the snapshot. We recorded History unresolved when the available history could not establish the order.”

### 13. Aggregate once per selected test file

**Figure 5** counts each selected test file once within a mode. Apply these rules in order:

1. At least two different definite orders among Before, Same and After give **Mixed**, even if other targets or histories remain open. Airflow’s `useLoopFilterOptions.test.ts` is After one module and Same as another, giving one Mixed file. [Test at the pin](https://github.com/apache/airflow/blob/3d1c11431dd33273b5971e257d51225fd2dbf4f2/airflow-core/src/airflow/ui/src/queries/useLoopFilterOptions.test.ts#L23)
2. Otherwise, incomplete target evidence gives **Unresolved**. If targets are complete but any pair has **History unresolved**, the file also receives **Unresolved**.
3. With complete targets and no pending history, any pair whose two known origins are incomparable gives **Unclear**. Other pairs in that file can have an order supported by a parent witness.
4. Otherwise all pairs agree. The file receives their common **Before**, **Same** or **After**. [File timing tests](Wilson/tests/test_rq1_file_timing.py)

The Beam example above illustrates why the totals can differ. One of its pairs is Unclear and another is Before. Some target evidence is incomplete, so the whole file is Unresolved. This accounts for the **one Unclear pair** and **zero Unclear files** in the baseline.

**RQ1 alignment.** Preserves a file-level denominator and makes multi-module outcomes interpretable. A file with one Before pair can still be Mixed or Unresolved overall.

**Suggested report wording.** “Each selected test contributed once per exclusion mode. We reported Mixed when verified targets had conflicting definite orders and retained files with incomplete evidence in the reported denominator.”

## Name Baseline timing

The [independent Vic-derived Baseline](MATCH.md#name-baseline-vic) proposes at most one Python production module for each selected test at the pinned revision. It shares the main assertion method's file selection and Git lineage/timing engine (the same pin, repository and mode; candidate modules come from the assertion Snapshot production population); it does not replace the assertion method's Origin result or its Snapshot observation-point comparator. The name-stage or static-code fallback (v2) rule and linked target are heuristics, never evidence of checked behaviour during first creation. Saved Baseline schema v1 used naming rules alone; the v2 method adds static-code fallback and conservative project-local matching while retaining the same strict shared history rules. The overall archive schema does not change and saved v1 timing remains historical.

Each linked test–module pair is classified by the shared Git timing rules into Before, Same, After, Unclear or History unresolved. For a file-level method comparison, the denominator is every selected file; combine no-link, unsupported and missing-history cases into unresolved timing, while preserving the individual counters. Baseline cannot produce Mixed because it proposes at most one target. Do not calculate a test-first proportion by silently removing unmatched or unresolved files from one method's denominator. Higher heuristic link coverage is not evidence of higher accuracy.

### Shared PR timing and adjusted pair view

Assertion Origin, Assertion Snapshot and Baseline use a shared PR timing engine for Git-level Same pairs. A single-parent squash candidate with a PR-number marker, a unique matching PR ref, distinct PR ancestry and verified file introductions inside the PR range are required. For a PR based on the squash parent, the final trees must match. For a diverged PR branch, require a unique merge base and exact raw path, file-mode and blob-OID delta equality between (merge base, PR head) and (squash parent, squash commit); unrelated changes on main do not invalidate this proof. The actual introduction paths (not later renamed paths) identify the two files. The bounded PR range excludes the merge base and its ancestors; if a merged topic branch enters from an older ancestor, all such external parent boundaries must be ancestors of the verified base and each traced file/rename predecessor must be absent at every boundary. Both introductions must be reachable from the PR head and outside the base's ancestry. Missing refs, failed verification and missing history remain unavailable. `pr_mode="local"` (default) never fetches; explicit `"fetch"` acquires only required refs and is configured in main, while `"off"` omits the new measurement. Normal `allow_fetch` is independent. The rule is conservative: genuine PRs whose squash required conflict resolution or whose final delta differs remain unavailable.

The original Git-level classification is immutable. Only verified PR Before or After reclassifies an originally Same edge in the **separate** adjusted view. Unknown, PR-Unclear and PR-Same stay adjusted Same, with distinct diagnostics. Raw Unclear and History unresolved stay unchanged. Thus adjusted Before = raw Before + PR Before, adjusted After = raw After + PR After, adjusted Same = raw Same − PR Before − PR After. Pair denominators agree and both views include unresolved history. Assertion multi-target file aggregates are recomputed with the existing Mixed/incomplete rules. A verified PR-level order concerns commit history before squashing, not edit order within one commit, test execution or TDD intent. This refinement does not re-match the first unsquashed test blob or establish when its assertion was first written; the original matching observation and pair cohort are preserved.

The original timing fields remain unchanged; versioned `rq1_pr_timing` (including the nested assertion snapshot) and `rq1_name_baseline.pr_timing` store adjusted pair/file counts and Same-pair outcomes. A missing structure in older archives is unmeasured, not zero. Figures 8/9 and the native pair-granular `pr_timing.csv` expose the two timing views and the archived PR evidence.

### Summary and website

The revised explicit product-test research scope is applied before either matcher in all scan modes. Candidate discovery counts, research removals, and the selected-file denominator are independently recorded. Do not compare a new scoped run against an old archive as though they share the same cohort.

When selected as the only method via `methods=["baseline"]`, no assertion or Origin analysis executes; the Assertion counters remain unavailable. Both methods use the same discovery policy within a run. After the Airflow Breeze scope change, compare methods only within the same run and policy; do not treat an earlier assertion cohort and the new Baseline-only cohort as paired results. The complete Baseline-only archive is selectable independently in Method comparison. `rq1_name_baseline` holds its own matching, timing, rule-use and supplemental PR counts plus adjusted timing for the selected repository/mode. Its selected count matches `rq1_selected`; Linked plus Ambiguous, Unmatched and Unsupported sums to selected. Timing and rule-use counts sum to Linked; PR categories sum to Git-level Same. Older runs without this field have unavailable Baseline data, and saved schema v1 contains only the historical naming stage. Read the method version before comparing; v1 and v2 are separate measured algorithms, not interchangeable results. Use the [Method comparison](Wilson/index.html#method-comparison) section to choose saved run, mode, repositories and method(s), and compare same-run counts or selected-file shares. Choose Origin as the primary assertion method or Snapshot for a same-observation-point comparison; the latter helps distinguish matching-rule effects from the origin-versus-current-source effect without conflating either with accuracy. Baseline always uses the pin’s source and names (historical v1 used names alone, with an import guard). Download the run’s original summary CSV to inspect all repositories and modes; the web filters change the charts but do not rewrite the CSV. For individual matching and timing details, the local `pairs.csv` is produced when enabled.

## Observed results and their denominators

The counts below combine the six pinned repositories in `mode=included`. Each test path counts once within that mode. Automatic and manual results have their own denominators. The summary supplies the status and timing totals. The per-test export supplies the missing-SHA and witness breakdown. [Summary by repository and mode](Wilson/results/summary.csv)

| Unit | Denominator | Results |
|---|---:|---|
| Selected files by matching status | 14,179 files | 872 Single, 1,438 Multiple, 1,154 Ambiguous, 2,909 Unmatched, 7,806 Review required. |
| Single-module test files, `rq1_before` and related columns | 872 files | **17 Before**, 488 Same, 284 After, 0 Unclear, 83 History unresolved. 776 have two exact origins. |
| All selected files, `rq1_file_*` | 14,179 files | **18 Before**, 505 Same, 312 After, 0 Unclear, 751 Mixed, 12,593 Unresolved. |
| Verified test–module links, `rq1_pair_*` | 8,549 pairs | **960 Before**, 3,321 Same, 3,637 After, 1 Unclear, 630 History unresolved. |
| Verified links lacking an exact introduction | 760 pairs | 304 lack only T, 301 lack only M and 155 lack both. A parent witness establishes an order for 130 of these pairs. |
| Selected tests with corroborating historical references or co-edits | 366 files | `rq1_git_evidence_files` counts each file once. Parent witnesses support timing and are recorded independently. |

The 960 Before pairs belong to 698 distinct tests. At file level, 18 are Before, 373 Mixed and 307 Unresolved.

The historical 9 December 2026 schema-v1 Baseline-only run `2026_12_09_v005` retains the exact v004 pins but uses the revised Breeze Automatic policy. For Airflow Automatic, 2,406 files were selected; 116 Before, 1,174 Same, 395 After and 261 history-unresolved were recorded among 1,946 heuristic name links. The detailed export retains 15,522 selected file/mode rows across all five repositories and modes. Assertion was not measured in this run; earlier Assertion results are not a common-cohort comparison with its scope. These figures are not v2 measurements.

## How to audit one test in the export

1. Enable `csv_pairs=True` in `RepositoryAnalysis.run()` for the detailed export. Enable both `csv_summary=True` and `csv_RQ1=True` for the summary with timing counts. Use the same repository revision and exclusion configuration as the result under review. [Main entry point](Wilson/scripts/main.py)
2. In `pairs.csv`, select `repo`, `snapshot_sha`, `mode` and `test_path`. Each row represents **one test file in one mode**. Read `match_status`, `match_reason`, `candidate_paths`, `module_paths`, `evidence` and `target_evidence_complete` to trace the link.
3. Open the JSON array `module_results`. Each entry identifies one verified `module_path`, its `test_add_commit` and `module_add_commit`, pair `timing`, and the separate test/module reasons in `history_note`. A missing SHA is exported as an empty string. The row-level SHA, timing and history-note columns are populated only for Single matches. Read `module_results` for partial or multiple matches.
4. Keep three kinds of commit separate. The **addition SHAs**, or a verified `order_witness` when one is missing, determine the pair label. A **co-edit** in `evidence.git_commit` corroborates a link. A **checked reference** in `evidence.git_reference_commit` shows that a checked binding was observed in that revision. If a later snapshot supplied the declaration, `git_reference_declaration_revision` identifies it. A module entry’s `first_verified_reference_commit` is populated only when a verified reference coincides with the traced test origin. An empty field leaves open when the test first exercised that module.
5. Read `file_timing` and `file_timing_reason` to reproduce the Figure 5 category. For a mode-level cross-check, the row totals of `rq1_timing_by_match` sum to the corresponding Figure 4 statuses. When only matching has been measured (`rq1_status=matched_only`), timing fields are unmeasured. [CSV writer and aggregation](COMMON/tools_repo.py) · [Figure and CSV definitions](COMMON/README.md#summary-csv)

## Full Hybrid chronology

Full Hybrid v2 runs both Vic and Wilson chronology for union pairs. Vic Before/After are retained; Wilson Before fills Vic Same or History unresolved. Apply independently to Git and PR-adjusted order; retain each original evidence object and a full transition matrix. Vic PR-number inference is heuristic, not Wilson squash proof. See [Hybrid timing](Wilson/HYBRID_TIMING.md).
