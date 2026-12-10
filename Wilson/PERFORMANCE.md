# Execution performance · audit and changes

This is an execution audit, not an RQ1 result or a different scientific policy. All configured repositories, methods (Assertion Origin and Snapshot plus Vic Baseline), Included/Automatic/Manual scans, Git/PR timing and native CSV/JSON outputs remain enabled. The immutable historical archives are unchanged.

## What made v007 slow?

The archived v007 interval was 1 h 58 min 17 s (2026-12-09 23:53:35 to 2026-12-10 01:51:53 UTC). Its input/output timings were not instrumented; no exact bottleneck percentages can be inferred from this elapsed period. The saved discovery ledger contains 38,496 source-file visits across modes, but 13,474 unique Included source paths. The actual selected union contains 3,660 files and 2,369 different Origin introduction commits: Airflow 1,294, Libcloud 106, PyIceberg 107, Burr 26, Superset 836. Each Origin group constructs a historical production index and re-verifies assertion and lineage evidence; this is not a single HEAD checkout. Matching already deduplicates selected tests across modes within the run.

There are 10,671 original Same pair rows in v007 (including method/mode repeats), 1,162 distinct common commits and 1,052 PR numbers. PR proof and path history are additional operations. Three repositories are blobless partial clones; checked current Python blobs are present, but some historical contents are missing. Normal analysis is offline; explicit PR acquisition has its separate fetch policy. Git subprocess initialization and thousands of pack-index lookups impose real cost even with local data. The repository-level RQ1 pool also cannot automatically distribute a single large repository's many Origin groups across all CPU cores.

### Verified local metadata-only index preparation

At the same five research pins, Airflow, Superset and PyIceberg had no multi-pack-index and many pack files. Created and verified Git multi-pack-index lookup metadata offline for the three large fragmented local stores. Confirmed the complete pack filename/size map and all refs were unchanged; did not repack, garbage-collect, prune, fetch, rewrite commits, or download additional objects. Median of five local trivial `git show -s --format=%H PIN` requests before/after:

| Repository | Pack count | Before (seconds) | After (seconds) | Query speedup |
|---|---:|---:|---:|---:|
| Airflow | 3,064 | 0.1598 | 0.0163 | 9.80× |
| Superset | 2,414 | 0.1247 | 0.0141 | 8.84× |
| PyIceberg | 348 | 0.0269 | 0.0104 | 2.59× |

Libcloud has one pack and Burr has two packs; neither needs this step. Main prepares index metadata for selected local clones with at least 64 packs, skipping disabled/unsupported storage without changing scientific inputs. Rewriting an already-current index is idempotent with the installed Git. No destructive pack consolidation is automated.

### Reused object readers

After the index optimization, a local read-only benchmark (12 small batch checks/reads, 36 blob reads, identical bytes) measured:

| Repository | New process per batch (seconds) | Persistent reader (seconds) | Reader speedup |
|---|---:|---:|---:|
| Airflow | 0.387 | 0.037 | 10.6× |
| Superset | 0.352 | 0.032 | 10.9× |

These are separate narrow microbenchmarks, **not** multiplicative guarantees of total run speedup. The first complete new run will establish end-to-end elapsed time on the actual current policy. Reader reuse is bounded and process-local; explicit acquisition refreshes the reader, missing objects are not permanently memoized, unsupported layouts fall back safely, and process cleanup releases pipes.

### Reuse of unchanged Python syntax facts

The Python binding, fixture and packaging-fact extraction caches are process-local and bounded (up to 2,048 entries and approximately 32 MiB of key/fact memory). Keys include exact source and path (or both relevant packaging sources); relative import semantics are preserved. No mutable AST is shared and parse failures are not permanently inserted. Repeated local extraction (24 production files and 8 fixture files, 30 repeats) measured 0.292 → 0.011 s for Airflow and 0.363 → 0.015 s for Superset, with identical fact outputs. These measurements apply only to repeated syntax-fact extraction, not the entire RQ1 pipeline.

## Configuration and reuse

Main enables private persistent evidence caching (`rq1_cache=True`) and `json_performance_metrics=True`. Cache keys bind scientific inputs, pinned repository and historical commit context, actual implementation/dependency versions, and a conservative local Git object/reference/configuration inventory. A new pin, settings, implementation, dependency, object availability or ref inventory invalidates stale evidence. Files use bounded integrity-checked JSON, not executable pickles, and are local-only under `Wilson/results/.cache/rq1/`. The first execution can populate safe entries; previous archives are never silently imported as compute caches. Retryable evidence failures must run again. Hash comparison and output validation ensure results retain the same semantic evidence and denominators. Set `rq1_cache=False` for a complete cold computation; don't delete original archives.

Whole-repository result reuse is deliberately strict. Incomplete evidence, missing PR refs, unresolved history or a changed evidence store cannot freeze those results. Successful verified Origin groups can independently be reused (even when the rest of the repository still needs recomputing), with exact full-context selection/module/lineage key and stable evidence inventory.

PR verification also checkpoints successful verified head proofs, resolved path histories and determinate verified pair evidence separately. A stable verified pair hit bypasses the repeated head, path and ancestry work. A missing/ambiguous PR, transient Git error or unavailable order is not cached as a resolved observation. If explicit acquisition or another evidence change invalidates the transaction, affected cached annotations are discarded/recomputed. All original Git-level timing labels and uncertainty semantics remain unchanged.

**Actual cold/warm RQ1 check (Burr, pinned v3 retained paths):** one local-only comparison worker ran Assertion Origin/Snapshot and Vic Baseline, all three selected-mode cohorts (35 / 32 / 33), with the existing local PR refs and an initially empty temporary cache. Cold computation was 3.239 s; a fresh repeat with unchanged cache/evidence was 0.144 s (22.44×). The full returned scientific summary and all 100 per-file/mode audit rows were exactly equal. This isolates the RQ1 worker for a small repository; it excludes source discovery, full archive production, remote PR fetch and the other four repositories. It is not a prediction of full-cohort speedup.

## Native diagnostics and output boundaries

`json_performance_metrics=True` records newly measured wall time, Python CPU time, stage spans/calls and cache counters per parent and repository worker. File: `Wilson/results/<basis>/<language>/performance_metrics.json` (same immutable native file in the completed run archive). The archive records the file's exact hash and source; older archives lack native timing data and are not imputed. The web panel under Architecture shows the selected saved run's native execution measurements. RQ1 numbers are separate; repo filtering selects detail, but actual elapsed time is for the whole run.

Worker spans run in parallel and may nest, so never sum all stage durations to estimate overall elapsed time. Python CPU counters exclude Git child CPU. Native capture ends just before immutable archive publication; the console additionally measures publication and total main time. Full plot/CSV output remains enabled. `show_figures=False` prevents a plot window from blocking completion; set True to open saved figures after printing the elapsed time.

To run the configured study:

```sh
uv run --locked python -m Wilson.scripts.main
```

When comparing performance, keep the same Git pins, scope policy, methods, PR policy and scientific outputs. Compare cold vs warm cache separately. New telemetry should guide any further fine-grained Origin parallelization and same-snapshot discovery sharing; those larger algorithmic changes are not assumed or claimed here.
