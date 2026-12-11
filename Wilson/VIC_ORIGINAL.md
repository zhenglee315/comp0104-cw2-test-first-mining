# Method 2: independent Vic Original

The active three-method design is **Wilson / Vic Original / Hybrid**. They
share the repository pins, not necessarily the test-file cohort.

| Stage | Wilson | Vic Original | Hybrid |
|---|---|---|---|
| Discovery | Wilson Tree-sitter + configurable patterns and scope | Vic test roots, Python filename rules and exclusions | union of selected paths |
| Pairing | Wilson assertion verification; multiple retained | Original Vic name/code functions; at most one proposed module | union of native and cross-matched links |
| Git history | Wilson file identity and ancestry | Vic earliest-add, 50% rename, delete/readd keeps earliest birth | Vic priority + Wilson Before supplement |
| PR timing | Wilson squash correspondence proof | Vic PR-number and local birth ancestry, no squash proof | Vic priority + Wilson Before supplement |

Historical Vic Baseline v1/v2 is still selectable in historical archives or
explicit research runs, but is not Method 2. It was a name/code adapter on
Wilson's shared discovery and timing. Neither it nor existing Vic standalone
outputs are overwritten.

## Independent scope configuration

Use [Vic's documented commands](../Vic/README.md#run-it) for Airflow and
PyIceberg. Airflow's **four separate** Breeze invocations (ctl, task_sdk,
core, providers) have separate helper/fallback populations, with
`--same-package` enabled and `test_*.py`. The core fixture/DAG directories
are excluded exactly as documented; providers use only their unit roots.
The PyIceberg command uses `tests`, `pyiceberg`, excludes integration,
benchmark and notebook folders, and retains the copied-history boundary
b44b00a9 when adjusting PRs. The pinned source revision is the current
Wilson run pin, not a checkout of Vic's historical pin.

For the three repositories not in Vic's original measurements, these are
explicit extensions of the **original Vic algorithm**, not claims that Vic
himself previously measured them:

- **Libcloud:** `libcloud/test` (pyproject testpaths) and `libcloud`
  production. Ordinary tox pytest naming; exclude the benchmark folder and
  explicit performance test from ordinary tox. Integration is outside the
  test root. See [runner audit](../data/apache-libcloud/ANALYSIS.md).
- **Burr:** `tests` and `burr`. Ordinary Python CI invokes pytest with the
  persister folder and Bedrock file ignored; dedicated examples live outside
  that test root. Default pytest basenames. See [runner audit](../data/apache-burr/ANALYSIS.md).
- **Superset:** independent test roots `tests`, `superset-core/tests`,
  `superset-extensions-cli/tests`; source roots `superset`,
  `superset-core/src/superset_core`, `superset-extensions-cli/src/superset_extensions_cli`.
  Use the three root pytest basename globs and exclude integration,
  testcontainers, e2e extension, example-data and mypy-fixture directories.
  The independent filename census is a static runner-scope approximation,
  not actual pytest collection or marker execution. See the
  [runner evidence audit](VIC_DISCOVERY_AUDIT.md).

The complete per-group expanded test/source roots, exclusions, patterns,
helper population and scope provenance are stored in each standalone summary
and displayed in the website. Original Vic functions `read_code`,
`resolve_imports`, `count_calls`, `find_helpers` and `link_all` from
`Vic/scripts/mine.py` are called directly; default static fallback, 10%
helper threshold, 0.60 similarity cutoff, no live pytest coverage and
no most-called-only fallback. Git tree and blob input are pinned instead of
relying on a checked-out HEAD. The common Vic timing adapter implements the
original `first_adds`, `classify_pairs`, `pr_births` and `pr_order`
rules on the union of requested pairs, with the same rename threshold.
Ancillary PyDriller diagnostic commit-size/moved-code flags are not used to
change timing and are not recomputed in this timing-focused comparison.

## Archive and comparison

`main.py` selects `methods=["assertion","vic_original","hybrid"]`.
Wilson and Hybrid still measure all Wilson scope modes (Hybrid unions each with Vic’s independent scope) (Included, Automatic,
Manual), and Origin/Snapshot. Vic Original runs once per repository on its
own standalone scope; its observation is separately labeled and unchanged
when the Wilson exclusion selector changes. Never sum its repeated
summary projection across Wilson modes. The pair charts contain a single
standalone row per repo/method, not three duplicate measured runs.

Independent `vic_original_discovery.csv`, `vic_original_pairs.csv`,
`vic_original_pr_timing.csv`, `vic_original_summary.csv` and
`vic_original_audit.json` are same-run manifest artifacts. The validated
summary records `rq1_vic_original` with its own denominator.
Figure 10 and 11 record independent matching and Git file timing; Figures
8 and 9 compare all actual pair denominators. Detailed standalone CSVs
remain local in the static site; aggregate summary is public. No fake
measurement is inferred from historical Vic reference counts.

`vic_history_fetch=True` is explicit permission for the Vic chronological
rename walk to acquire missing remote historical blobs. Both Vic Original
and Hybrid share the same once-per-repo history pass, pair cache and PR
acquisition. Wilson's normal local history policy remains unchanged.
Missing historical evidence stays History unresolved, and unavailable
PR evidence keeps Git-level Same.

## Preflight (not a complete research run)

Exact present local pins were read offline to check the new independent
scope and Vic original pairing. Before any timing phase:

| Repository | Pinned short SHA | Selected Vic files | Linked | Ambiguous | Unmatched |
|---|---|---:|---:|---:|---:|
| Airflow | 3d1c1143 | 1987 | 1864 | 40 | 83 |
| Iceberg Python | 9abf5b19 | 90 | 76 | 0 | 14 |
| Libcloud | 7969fcb0 | 136 | 132 | 3 | 1 |
| Burr | d55f80c5 | 42 | 25 | 0 | 17 |
| Superset | 0966aa6c | 1125 | 684 | 162 | 279 |

These are read-only preflight observations, not archived Git/PR timing
measurements or substitutions for historical cohorts.
