# RZ · AI usage disclosure (RZ's contribution)

This file is **RZ's own AI-use disclosure** for the Superset/Spark mining contribution. It records the tools, dates, prompts and checks for that part only.

It is **not** the group's submission-facing AI Usage appendix. The group's designated writer will produce that appendix separately; this file is one input for that writer. It also does not contain the group's conclusions or final report prose.

## Scope of this disclosure

In scope:

- RZ's Superset/Spark scope rules, AST linker, runner, unit tests, full mining run and RZ documentation.

Out of scope:

- Other members' repositories (Airflow, Beam, PyIceberg) and their AI use.
- The group's final AI Usage appendix, Declarations section, report prose and conclusions.
- Group-level ethics or declaration wording.

## Tools and roles

| Tool / model | Period (UTC) | Role |
| --- | --- | --- |
| Google Antigravity CLI, Gemini 4 Hydrogen High | 2026-12-07 | Scoping reconnaissance, implementation of the AST/scoping modules and runner, unit tests, Top-20 pilot, full mining run, first draft of the README/VALIDATION documents. |
| OpenCode, DeepSeek-V4.1-Flash-1017 | 2026-12-08 | Handover verification after the Antigravity quota was exhausted: re-ran unit tests, checked CSV/SUMMARY consistency, scanned for PII, and wrote the RZ report material and run log. |

Both tools were used for code generation, shell commands, result inspection and language editing. They were not used to choose the research question or to write the final report's conclusions.

## Timeline

### 2026-12-07

- Scope reconnaissance on the pinned Superset and Spark snapshots; confirmed unit-test/module roots and exclusions.
- Wrote `COMMON/repo_scope.py`, `COMMON/ast_linker.py`, `RZ/scripts/rq1_ast.py` and `RZ/tests/test_ast_linker.py`.
- Ran the fast pairing-only pass (`--skip-history`): 1,900 test-file records.
- Ran the unit tests: `Ran 8 tests` → `OK`.
- Ran the Top-20 pilot. Manual inspection of the pilot found an `ast_name_aligned` false positive: `test_connect_basic.py` was linked across unrelated packages to `pyspark/errors/exceptions/connect.py`. The rule was tightened to require mirrored-directory alignment, and a regression test was added.
- Re-ran the unit tests: `Ran 8 tests` → `OK`; re-ran the Top-20 pilot successfully.
- Full run: `uv run --locked python -m RZ.scripts.rq1_ast --repo apache-superset --repo apache-spark`, 23:27:20–23:35:08 UTC, exit `0`, 6m22s. Superset paired `834/1,065`; Spark paired `347/835`; all matched pairs were traced (`834/834`, `347/347`); 1,900 records written.
- Wrote the first version of `VALIDATION.md`, `RZ/README.md` and `COMMON/README.md`.
- At about 23:36 UTC the Antigravity quota was exhausted. The session ended before a Git commit was made.

### 2026-12-08

- Work resumed with OpenCode and DeepSeek-V4.1-Flash-1017.
- Independently re-ran `uv run --locked python -m unittest discover -s RZ/tests -v`: `Ran 8 tests` → `OK`.
- Recomputed per-repository status, rule and timing counts from `pairs.csv`; they match `SUMMARY.md`.
- Confirmed `links.csv`, `pairs.csv` and `cross_validation.csv` each contain 1,900 data rows.
- Scanned `RZ/` Markdown and CSV files for contributor names, emails and handles; no contributor identifiers were found.
- Added `REPORT_MATERIAL.md`, `AI_USAGE.md` and `RUN_LOG.md`, and expanded the reproducibility and verification sections of `RZ/README.md` and `VALIDATION.md`.
- The full mining run was **not** re-run during the handover.

## What the AI generated

- Scoping and AST-linking code: `COMMON/repo_scope.py`, `COMMON/ast_linker.py`.
- Runner extending the shared RQ1 analysis: `RZ/scripts/rq1_ast.py`.
- Unit tests for scoping, import filtering, `__init__.py` re-exports, package aliases, relative imports, 1-to-many handling and cross-validation: `RZ/tests/test_ast_linker.py`.
- Mining outputs under `RZ/results/`.
- Draft documentation and tables in `RZ/README.md`, `VALIDATION.md` and `SUMMARY.md`.

## How the output was checked

| Check | Detail |
| --- | --- |
| Unit tests | 8 tests covering scope boundaries, stdlib/third-party/test-helper filtering, re-exports, package aliases, relative imports, 1-to-many disambiguation, mirrored `drop_last_word`, and cross-validation conflict/rescue. All passed before and after the handover. |
| Pilot review | Manual review of the Top-20 pilot caught a cross-package false positive; the AST rule was tightened and a regression test was added before the full run. |
| `Before` spot checks | All 10 `Before` pairs (6 Superset, 4 Spark) were inspected with `git log -1 --format=%h %cs %s`; the per-case table is in `VALIDATION.md`. |
| Count consistency | Status, rule and timing totals were recomputed from `pairs.csv` and compared with `SUMMARY.md`. |
| Completeness | The recorded full-run output shows every matched pair traced (`834/834`, `347/347`) and 1,900 records written. |
| Privacy | Markdown/CSV scan found no contributor names, emails or handles; matches for the substring `email` are production/test filenames. |

## Example prompts and responses

These are paraphrased from the working session; they omit local paths and identifiers.

| Prompt (paraphrased) | Response (paraphrased) | How it was checked |
| --- | --- | --- |
| "Implement per-repository scope rules and a static Python AST test-to-module linker, with 1-to-many handling and filename-vs-AST cross-validation." | Created `COMMON/repo_scope.py`, `COMMON/ast_linker.py` and the runner; added unit tests. | Unit tests; inspection of source; scope counts matched the pinned tree. |
| "Run the unit tests and a Top-20 pilot on Superset and Spark." | Tests passed; pilot produced 40 records. Manual review exposed a false `ast_name_aligned` link. | Inspection of `pairs.csv`; the false positive was reproduced and then fixed with a regression test. |
| "Run the full RQ1 AST mining on Superset and Spark." | Full run exited 0; Superset `834/1,065` matched, Spark `347/835`; 1,900 records. | Recomputed counts from CSVs; checked the recorded run log. |
| "Take over after the quota stop; confirm the full run finished and put the results into the RZ deliverables." | Confirmed the recorded exit-0 run, re-ran unit tests, checked CSV/SUMMARY consistency and PII, and added the RZ report material and run log. | Commands and outputs recorded in `RUN_LOG.md` and `VALIDATION.md`. |

## Handover note

The Antigravity session ended at about 23:36 UTC on 2026-12-07, after the full run and the first documentation draft, because the model quota was exhausted. No Git commit had been made at that point. The next session used an open-source model through OpenCode to verify the existing outputs and finish the documentation. No result file was regenerated during the handover; only checks and documentation were added.

## RZ disclosure boundaries

- This file covers **RZ's part only**. It is not the group's submission-facing AI Usage appendix.
- The group's designated writer can reuse the facts in this file for the submission-facing appendix; the appendix and Declarations section are written separately.
- Every reported count comes from the scripts and CSV outputs; no count, SHA or result was invented.
- The AI proposed code and tables; RZ and the group remain responsible for the research question, interpretation, conclusions and final report prose.
- Facts from RZ's part that the writer may reuse: the two tools/models and dates; the 8 passing unit tests; the Top-20 false-positive fix; the exit-0 full run with 1,900 records; the `Before` spot checks; the absence of contributor identifiers in the outputs.
