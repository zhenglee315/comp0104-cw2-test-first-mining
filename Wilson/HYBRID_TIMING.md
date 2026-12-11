# Method 3: Full Hybrid (union v2)

| Stage | Wilson | Vic Original | Full Hybrid v2 |
|---|---|---|---|
| Discovery | Wilson selected test paths | Vic independent filename/root scope | Deduplicated union of the two selected path sets |
| Pairing | Assertion-verified targets | Vic original name/code single-target heuristic | Deduplicated union of both matchers' recorded links |
| Git history | Wilson strict lineage and ancestry | Vic earliest-add/rename/readd ancestry | Vic order, with Wilson Before supplement |
| PR timing | Wilson verified squash correspondence | Vic PR-number/PR-local birth ancestry | Same asymmetric rule on each independently PR-adjusted order |

## Discovery and pairing

For each Wilson exclusion mode, union the Wilson selected paths and Vic's
fixed standalone selected paths at the same immutable Git pin. Count
Wilson-only, Vic-only and both. A path excluded by Wilson can re-enter through
Vic's independent scope; this is explicit in the audit, not an assertion that
both scopes collected it. Vic Original does not change with the mode.

Reuse native matching observations for files each method selected. Cross-match
Vic-only files using Wilson assertion matching at the chosen Origin/Snapshot
basis (without Wilson item exclusions for that Vic-only selection). Apply the
original Vic name/code functions to Wilson-only Python files at the pin:
choose the deepest native test root, then the same physical package where
supported; otherwise use the audited source-root union, retaining Airflow's
same-package restriction. The relevant original group supplies the >10% helper
population; retain .60 name similarity and unmatched fallback. For Wilson-only Python files without a Vic filename pattern, use the full filename stem (final `*.py` matching input, not a new discovery pattern). Record it explicitly. The extended
scope is Hybrid-only; neither native method's outputs are overwritten.
Deduplicate each (test path, module path). Record the source of every link
(Wilson-only, Vic-only, both), native Wilson match status and Vic match evidence.
Multiple means more than one distinct recorded target, not multiple verified
assertions; Single may be heuristic. Zero-link files remain unresolved;
different definite pair labels produce Mixed, missing histories Unresolved.
Origin combines Wilson historical targets with Vic pinned-snapshot heuristic
links; it is not a historical replay of Vic's matcher.

## Timing decision (applied per pair separately to raw Git and PR-adjusted order)

| Vic | Wilson | Hybrid |
|---|---|---|
| Before | any | Before (Vic) |
| After | any | After (Vic) |
| Same | Before | Before (Wilson supplement) |
| History unresolved | Before | Before (Wilson supplement) |
| Same / History unresolved | anything else | Vic label |
| Unclear | any | Unclear (Vic) |

Both temporal engines evaluate every union edge. Existing Wilson verified
edges retain their original chronology; Vic-only heuristic edges without a
Wilson verified target receive Wilson strict file-lineage chronology at the
pin, not invented historical assertion evidence. Vic uses reverse -M50%
earliest-add/rename/readd history, the squash subject's PR number and local
PR births. This is not Wilson's verified squash equivalence. See
[Vic original](VIC_ORIGINAL.md). Both methods retain their complete raw
evidence in the Hybrid detail. No claim of accuracy or TDD intent follows
from increased coverage; the asymmetric Before supplement is a deliberate
sensitivity policy, not independent ground truth.

Because the two priority decisions are independent, a Hybrid Git Before may
become PR-adjusted After when Vic finds After inside a PR. Schema 2 records
the full five-by-five pair transition matrix; no constraint that only Git
Same can change is imposed. Same-pair diagnostics are not full PR coverage.
PR off leaves the PR view unavailable. Missing Vic history allows only
Wilson Before to fill an unresolved label.

## Run and evidence

The active configuration in main.py is
`methods=["assertion","vic_original","hybrid"]`. It uses policy
`wilson-vic-union-before-v2` and independently reports each mode and Wilson
observation basis. Both Vic consumers share one history walk and PR cache.
The explicit `vic_history_fetch=True` may acquire missing blobs needed for
Vic rename similarity; normal Wilson history remains local.

The immutable archive includes typed `rq1_vic_hybrid` schema 2 (discovery,
pair_sources, git_decisions, pr_decisions and PR transitions), aggregate
flow metrics and Figures 8/9. The separate manifest-validated
`hybrid_union_{discovery,pairs,timing,pr_timing,summary}.csv` and
`hybrid_union_audit.json` retain exact paths, both evidence records and
decision sources. Shared stage exports cover Wilson and historical Baseline;
the standalone Vic and full Hybrid ledgers are independent. Detailed files
remain local; only the aggregate summary is published. The website shows
independent denominators and supplement counts for the selected repo/mode/basis.

Historical `wilson-pairing-vic-timing-v1` archives still record Wilson
discovery/pairing with Vic-only chronology. They are not full Hybrid v2.
The older optional assertion+baseline+hybrid experiment remains v1 only.
A newly completed v2 run is required for the configured Full Hybrid results.
