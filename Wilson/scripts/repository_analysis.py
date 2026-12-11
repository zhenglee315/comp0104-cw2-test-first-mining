"""Parallel repository analysis and cached exclusion comparisons."""

from collections import Counter
from collections.abc import Callable, Iterable, Mapping
from concurrent.futures import ProcessPoolExecutor
from contextlib import nullcontext
from dataclasses import dataclass
from datetime import datetime, timezone
from functools import partial
from pathlib import Path, PurePosixPath
from tempfile import NamedTemporaryFile, TemporaryDirectory
from time import perf_counter, process_time
import json
import os
import shutil

# ◆—< Pack >—————————————————————————————————◆ Common
from COMMON.tools_match import FileScanInfo, MatchTreeSitter, ScanStatistics, SourceContents
from COMMON.tools_pattern import MatchPattern
from COMMON.tools_repo import RepoControl, RepoTestAnalysis, normalize_rq1_methods
from COMMON.evidence_cache import DiskEvidenceCache, RQ1_CACHE_DIR, contains_retryable_evidence
from COMMON.tools_json import JsonRunArchive
from COMMON.performance_metrics import record_metrics, span, counter
from Wilson.scripts.performance_outputs import (PERFORMANCE_FILE, PerformanceRun, write_performance_metrics)
from COMMON.research_scope import normalize_research_exclusions, research_rule_for
from Wilson.scripts.discovery_outputs import write_test_files_csv
from Wilson.scripts.flow_metrics import flow_metrics_from_summary, write_flow_metrics
from Wilson.scripts.stage_outputs import (
    STAGE_FILES, write_discovery_csv, write_pairing_csv, write_timing_csv,
    write_method_summary_csv, write_pr_timing_csv,
)
from Wilson.scripts.analysis_outputs import (
    FIGURE_OUTPUTS, capture_test_file_chart, discovery_source, plot_exclusion_comparison,
    plot_baseline_matching_comparison, plot_baseline_timing_comparison, plot_pair_timing_comparison, plot_vic_original,
    plot_language_composition, plot_rq1_matching_comparison, plot_rq1_timing_comparison,
    plot_stacked_exclusion_comparison, read_pairs_json_rows, write_pairs_csv, write_summary_csv,
)


@dataclass
class RepositoryResult:
    """Complete, serializable analysis of one repository snapshot."""

    repo: str
    repo_path: str
    revision: str
    records: list[FileScanInfo]
    statistics: ScanStatistics
    exclusion_report: dict | None = None
    remote: str | None = None
    patterns: tuple[str, ...] = ()
    test_folders: tuple[str, ...] = ()
    languages: tuple[str, ...] | None = None
    research_exclusions: tuple[dict, ...] = ()
    performance: dict | None = None  # Worker-only executed-work telemetry; not a scientific result.


# ■—< FUNC >----------------------------------------------------------■ Worker Tools
def _normalize_languages(languages: Iterable[str] | None) -> tuple[str, ...] | None:
    """Freeze selected language names, treating an empty selection as unrestricted."""
    if languages is None:
        return None
    if not isinstance(languages, Iterable) or isinstance(languages, (str, bytes, Mapping)):
        raise ValueError("Pass languages as an iterable of language names.")
    supported = set(MatchTreeSitter.LANGUAGES.values())
    names = []
    for language in languages:
        if not isinstance(language, str):
            raise ValueError("Language names must be strings.")
        name = language.strip().lower()
        if not name:
            continue
        if name not in supported:
            raise ValueError(f"Unsupported language: {name!r}. Supported: {', '.join(sorted(supported))}.")
        # TSX is a parser grammar, not a separate source language for this selection.
        names.append("typescript" if name == "tsx" else name)
    return tuple(dict.fromkeys(names)) or None


def _language_extensions(languages: tuple[str, ...] | None) -> set[str] | None:
    if languages is None:
        return None
    return {suffix for suffix, language in MatchTreeSitter.LANGUAGES.items()
            if ("typescript" if language == "tsx" else language) in languages}


def _parallel_map(worker, jobs, max_workers):
    """Run independent jobs in order, without launching a pool for one worker."""
    workers = min(len(jobs), max_workers or os.cpu_count() or 1)
    if workers <= 1:
        return [worker(*job) for job in jobs]
    with ProcessPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(worker, *job) for job in jobs]
        return [future.result() for future in futures]


def _valid_cached_comparison(payload, args, methods):
    """A memoized result must cover the exact measured cohort and methods."""
    if not isinstance(payload, (list, tuple)) or len(payload) != (4 if {"vic_original","hybrid"} <= set(methods) else 3 if "vic_original" in methods else 2):
        return False
    summaries, rows = payload[:2]
    if not isinstance(summaries, dict) or not isinstance(rows, list):
        return False
    repo, _, revision, selections, include_pairs = args[:5]
    if not include_pairs or list(summaries) != list(selections):
        return False
    expected = [(mode, path) for mode, paths in selections.items() for path in sorted(paths)]
    actual = []
    for row in rows:
        if (not isinstance(row, dict) or row.get("repo") != repo or row.get("snapshot_sha") != revision
                or ("assertion" in methods and ("match_status" not in row or "module_results" not in row))
                or ("baseline" in methods and "name_baseline" not in row)
                or ("hybrid" in methods and "vic_original" not in methods and "vic_hybrid" not in row)):
            return False
        actual.append((row.get("mode"), row.get("test_path")))
    if actual != expected:
        return False
    for mode, summary in summaries.items():
        if (not isinstance(summary, dict) or summary.get("rq1_selected") != len(selections[mode])
                or summary.get("rq1_status") not in ("compared", "baseline_compared", "no_tests_retained")
                or ("baseline" in methods and not isinstance(summary.get("rq1_name_baseline"), dict))
                or ("hybrid" in methods and (not isinstance(summary.get("rq1_vic_hybrid"), dict)
                    or summary["rq1_vic_hybrid"].get("vicHistoryStatus") == "unavailable"))):
            return False
    if "vic_original" in methods:
        detail = payload[2]
        if (not isinstance(detail,dict) or detail.get("repo") != repo or detail.get("sha") != revision
                or detail.get("summary",{}).get("historyStatus") == "unavailable"
                or any(v.get("rq1_vic_original") != detail.get("summary") for v in summaries.values())):
            return False
    if {"vic_original","hybrid"} <= set(methods):
        from COMMON.hybrid_union_contract import validate_audit
        try:
            validate_audit(payload[3],[{"repo":repo,"sha":revision,"mode":mode,**summary} for mode,summary in summaries.items()])
        except (ValueError,TypeError,KeyError):
            return False
    return not contains_retryable_evidence(payload)


def _compare_rq1_repository(args, test_roots, source_roots, research_test_paths=(), *, target_basis, allow_fetch,
                            methods, pr_mode='local', rq1_cache_dir=None, performance_metrics=False, vic_history_fetch=False):
    """Run selected methods, with optional validated private memoization."""
    options = {"target_basis": target_basis, "allow_fetch": allow_fetch, "methods": methods, "pr_mode": pr_mode}
    if {"hybrid","vic_original"} & set(methods):
        options["vic_history_fetch"] = vic_history_fetch
    if "baseline" in methods:
        options.update(name_baseline_test_folders=test_roots,
                       name_baseline_source_folders=source_roots)
    if research_test_paths:
        options["known_test_paths"] = research_test_paths
    # Include the exact mode order as well as the selection/item filters. The
    # cache is independent of output archives, which are always generated afresh.
    inputs = {"args": args, "mode_order": list(args[3]), "options": options}
    with record_metrics(performance_metrics, label=args[0]) as recorder, span("rq1_total"):
        cache = None
        cached = None
        if rq1_cache_dir is not None and args[4]:
            with span("rq1_cache_lookup"):
                cache = DiskEvidenceCache.create(args[1], rq1_cache_dir, "comparison")
                if cache is not None:
                    loaded = cache.load(inputs)
                    if _valid_cached_comparison(loaded, args, methods) and cache.still_current():
                        cached = tuple(loaded)
            if cached is not None:
                counter("cache_hits")
                print(f"[RepositoryAnalysis] {args[0]}: validated RQ1 cache hit", flush=True)
            else:
                counter("cache_misses")
        if cached is None:
            compute_options = dict(options)
            if rq1_cache_dir is not None:
                # The expensive Origin groups have their own independently
                # validated cache, even if the final PR result is unavailable.
                compute_options["rq1_cache_dir"] = rq1_cache_dir
            result = RepoTestAnalysis.compare_modes(*args, **compute_options)
            if cache is not None:
                with span("rq1_cache_write"):
                    # A run that downloaded an object or ref may have observed
                    # incomplete earlier evidence. Do not relabel it by the
                    # new inventory; require a subsequent unchanged run.
                    if _valid_cached_comparison(result, args, methods) and cache.still_current():
                        if cache.store(inputs, result):
                            counter("cache_writes")
                    else:
                        counter("cache_rejected")
        else:
            result = cached
    return (*result, recorder.snapshot()) if performance_metrics else result


def _source_tools(repo, repo_path, revision, batch, contents=None, exclude_folders=None, remote=None,
                  patterns=(), test_folders=(".",), *, allow_fetch: bool = True,
                  languages: tuple[str, ...] | None = None):
    # Both detectors share a Git pin, one path listing and the same exclusions.
    extensions = _language_extensions(languages)
    if patterns:
        controller = MatchPattern(repo=repo, repo_path=repo_path, revision=revision, remote=remote, batch=batch,
                                  allow_fetch=allow_fetch, extensions=extensions,
                                  exclude_folders=exclude_folders, patterns=patterns, test_folders=test_folders)
        controller.path_filter = lambda path: MatchTreeSitter.supports_path(path) or controller.matches_name(path)
    else:
        controller = RepoControl(repo=repo, repo_path=repo_path, revision=revision, remote=remote, batch=batch,
                                 allow_fetch=allow_fetch,
                                 exclude_folders=exclude_folders,
                                 extensions=MatchTreeSitter.CODE_EXTENSIONS if extensions is None else extensions,
                                 path_filter=MatchTreeSitter.supports_path)
    source = (
        controller.files_iter_contents if contents is None
        else lambda: controller.filter_contents(contents() if callable(contents) else contents)
    )
    return controller, MatchTreeSitter(contents=source)


def _scan(controller, matcher, *, custom_source=False, include_imports=False,
          report_name=None, languages: tuple[str, ...] | None = None,
          performance_metrics=False) -> RepositoryResult:
    start = perf_counter()
    with record_metrics(performance_metrics) as recorder, span("scan_total"):
        revision = controller.revision if custom_source else controller.pin_revision()
        pattern = controller if isinstance(controller, MatchPattern) else None
        match_filename = pattern.matches_name if pattern is not None else None
        records = list(matcher.scan_files(include_imports=include_imports, match_pattern=match_filename,
                                          classify_items=partial(controller.pytest_items, match_filename=match_filename)))
        statistics = MatchTreeSitter.summarize_records(records)
        counter("source_files", len(records))
    files = statistics["files"]
    name = report_name or controller.repo_name
    print(f"[PID {os.getpid()}] {name}: {sum(files.values()):,} files, "
          f"{files['test_candidates']:,} test candidates in {perf_counter() - start:.3f}s", flush=True)
    return RepositoryResult(
        name,
        str(Path(controller.repo_path).resolve()),
        revision,
        records,
        statistics,
        exclusion_report=controller.exclusion_report,
        remote=controller.remote,
        patterns=pattern.patterns if pattern is not None else (),
        test_folders=pattern.test_folders if pattern is not None else (),
        languages=languages,
        performance=recorder.snapshot() if recorder is not None else None,
    )


def _scan_repository(repo, repo_path, revision, batch, exclude_folders=None, include_imports=False,
                     remote=None, report_name=None, patterns=(), test_folders=(".",), *, allow_fetch: bool = True,
                     languages: tuple[str, ...] | None = None, performance_metrics=False):
    return _scan(*_source_tools(repo, repo_path, revision, batch, exclude_folders=exclude_folders, remote=remote,
                                patterns=patterns, test_folders=test_folders, allow_fetch=allow_fetch,
                                languages=languages),
                 include_imports=include_imports, report_name=report_name, languages=languages,
                 performance_metrics=performance_metrics)


def _rq1_paths(result: RepositoryResult) -> dict[str, frozenset[str]]:
    """Apply shared research scope, then map test paths to excluded pytest methods."""
    paths = {}
    for record in result.records:
        if MatchTreeSitter._file_status(record) != "test_candidates":
            continue
        if research_rule_for(record["path"], result.research_exclusions) is not None:
            continue
        items = record.get("pytest_items", {})
        if items and set(items.values()) == {"non_unit"}:
            covered = {name.split(".")[-1] for name in items}
            if all(name in covered for name in record["test_functions"]):
                continue
        paths[record["path"]] = frozenset(name for name, status in items.items() if status == "non_unit")
    return paths


# ■—< CLS >----------------------------------------------------------■ Repository Analysis
class RepositoryAnalysis:
    """Collect repository snapshots, compare exclusions, and produce summary outputs."""

    def __init__(
        self,
        repo: str | list[str] | Mapping[str, str | Path] | None = None,
        repo_path: str | Path = "",
        revision: str | Mapping[str, str] = "HEAD",
        *,
        remote: str | Mapping[str, str] | None = None,
        allow_fetch: bool = True,
        batch: bool = False,
        include_imports: bool = False,
        max_workers: int | None = None,
        contents: SourceContents | Callable[[], SourceContents] | None = None,
        exclude_folders: Iterable[str] | Mapping[str, Iterable[str] | None] | None = None,
        patterns: Iterable[str] | Mapping[str, Iterable[str]] = (),
        test_folders: Iterable[str] | Mapping[str, Iterable[str]] = (".",),
        research_exclusions: Mapping[str, list[dict]] | None = None,
        production_include_folders: Iterable[str] | Mapping[str, Iterable[str]] = (),
        auto_detect_production_modules: bool = False,
        target_basis: str = "snapshot",
        languages: Iterable[str] | None = None,
        name_baseline: bool | None = None,
        name_baseline_source_folders: Iterable[str] | Mapping[str, Iterable[str]] = (".",),
        name_baseline_test_folders: Iterable[str] | Mapping[str, Iterable[str]] | None = None,
        methods: Iterable[str] | None = None,
        vic_history_fetch: bool = False,
        pr_mode: str = "local",
        rq1_cache: bool = False,
    ):
        if isinstance(repo, Mapping):
            if repo_path:
                raise ValueError("Pass repository paths in the mapping or in repo_path.")
            if not repo or any(not isinstance(path, (str, Path)) or not path for path in repo.values()):
                raise ValueError("Provide a nonempty mapping from repository names to local paths.")
            self._repo_paths = dict(repo)
            names = list(repo)
        else:
            self._repo_paths = {}
            names = repo if isinstance(repo, list) else [repo] if repo else []
        if any(not isinstance(name, str) or not name for name in names):
            raise ValueError("Provide a nonempty list of repository names.")
        if not names and not repo_path:
            if contents is not None:
                raise ValueError("Custom source contents require a repository name or path.")
            names = RepoControl.available_repositories()
            if not names:
                raise ValueError(f"No local repositories found under {RepoControl.DATA_DIR}/<repo>/upstream.git.")
        self.repo_names = tuple(dict.fromkeys(names))
        if len(self.repo_names) > 1 and (repo_path or contents is not None):
            raise ValueError("repo_path and custom source contents require a single repository.")
        if batch and contents is not None:
            raise ValueError("Choose batch Git reading or custom source contents, not both.")
        if max_workers is not None and max_workers < 1:
            raise ValueError("max_workers must be at least 1.")
        if target_basis not in ("origin", "snapshot"):
            raise ValueError("target_basis must be 'origin' or 'snapshot'.")

        self.max_workers = max_workers
        self.batch = batch
        self._include_imports = include_imports
        self._revision = dict(revision) if isinstance(revision, Mapping) else revision
        self._remote = dict(remote) if isinstance(remote, Mapping) else remote
        self._allow_fetch = allow_fetch
        if pr_mode not in ("off", "local", "fetch"):
            raise ValueError("pr_mode must be off, local or fetch.")
        self.pr_mode = pr_mode
        self._custom_source = contents is not None
        if type(rq1_cache) is not bool:
            raise ValueError("rq1_cache must be a boolean.")
        # The cache never consumes or invents data from externally supplied
        # source content; only the pinned local-Git RQ1 backend can use it.
        self._rq1_cache_dir = str(RQ1_CACHE_DIR) if rq1_cache and not self._custom_source else None
        self._contents = contents
        self._exclude_folders = self._normalize_folders(exclude_folders)
        self._patterns = self._normalize_settings(patterns, MatchPattern.normalize_patterns)
        self._test_folders = self._normalize_settings(test_folders, MatchPattern.normalize_test_folders)
        self._research_exclusions = normalize_research_exclusions(research_exclusions)
        self._languages = _normalize_languages(languages)
        self._production_include = self._normalize_folders(production_include_folders)
        self.auto_detect_production_modules = auto_detect_production_modules
        self._explicit_methods = methods is not None
        self.methods = normalize_rq1_methods(methods, name_baseline=name_baseline)
        if type(vic_history_fetch) is not bool:
            raise ValueError("vic_history_fetch must be boolean.")
        self.vic_history_fetch = vic_history_fetch
        self.target_basis = target_basis if "assertion" in self.methods else "snapshot"
        self.name_baseline = "baseline" in self.methods
        self._name_baseline_source_folders = self._normalize_settings(
            name_baseline_source_folders, MatchPattern.normalize_test_folders)
        self._name_baseline_test_folders = (self._test_folders if name_baseline_test_folders is None
            else self._normalize_settings(name_baseline_test_folders, MatchPattern.normalize_test_folders))
        self.last_run_archive: Path | None = None
        self.repo_control = self.matcher = None
        if len(self.repo_names) <= 1:
            name = self.repo_names[0] if self.repo_names else None
            path = self._repo_paths.get(name, repo_path)
            self.repo_control, self.matcher = _source_tools(
                name,
                path,
                self._revision_for(name, path),
                batch,
                self._snapshot_contents if self._custom_source else None,
                self._folders_for(name, path),
                self._repo_setting(self._remote, name, path),
                *self._pattern_settings(name, path),
                allow_fetch=self._allow_fetch,
                languages=self.languages,
            )
        self.clear_cache()

    @staticmethod
    def _normalize_settings(settings, normalize):
        """Freeze per-repo iterables before submitting the settings to worker processes."""
        if isinstance(settings, Mapping):
            if any(not isinstance(name, str) or not name for name in settings):
                raise ValueError("Settings must be mapped by repository name.")
            return {name: normalize(value) for name, value in settings.items()}
        return normalize(settings)

    @classmethod
    def _normalize_folders(cls, folders):
        return cls._normalize_settings(folders, RepoControl.normalize_exclude_folders)

    def _pattern_settings(self, repo, repo_path=""):
        patterns = self._repo_setting(self._patterns, repo, repo_path)
        folders = self._repo_setting(self._test_folders, repo, repo_path)
        return patterns or (), (".",) if folders is None else folders

    def _repo_setting(self, settings, repo, repo_path=""):
        if not isinstance(settings, dict):
            return settings
        if repo in self._repo_paths:
            return settings.get(repo)
        path = Path(repo_path or (RepoControl.DATA_DIR / repo / "upstream.git"))
        name = path.parent.name if path.name == "upstream.git" else path.stem
        return settings.get(name, settings.get(repo))

    def _folders_for(self, repo, repo_path=""):
        return self._repo_setting(self._exclude_folders, repo, repo_path)

    def _revision_for(self, repo, repo_path=""):
        if not isinstance(self._revision, dict):
            return self._revision
        revision = self._repo_setting(self._revision, repo, repo_path)
        if not revision:
            raise ValueError(f"Missing revision for {repo or repo_path}.")
        return revision

    def _snapshot_contents(self):
        """Keep external content repeatable across modes without rereading a one-shot iterator."""
        if self._custom_scan_contents is None:
            self._custom_scan_contents = list(self._contents() if callable(self._contents) else self._contents)
        return self._custom_scan_contents

    @property
    def languages(self) -> tuple[str, ...] | None:
        """Selected source languages, or None to scan all eligible source types."""
        return self._languages

    @property
    def output_basis(self) -> str:
        """Keep explicit standalone outputs separate from combined and legacy reports."""
        if self.methods == ("baseline",):
            return "baseline"
        if self._explicit_methods and self.methods == ("assertion",):
            return f"assertion/{self.target_basis}"
        return self.target_basis

    @property
    def revision(self):
        if self.repo_control is not None:
            return self.repo_control.revision
        return self._revision.copy() if isinstance(self._revision, dict) else self._revision

    @revision.setter
    def revision(self, revision: str | Mapping[str, str]) -> None:
        if revision != self.revision:
            self._revision = dict(revision) if isinstance(revision, Mapping) else revision
            if self.repo_control is not None:
                self.repo_control.revision = self._revision_for(
                    self.repo_names[0] if self.repo_names else None, self.repo_control.repo_path)
            self.clear_cache()

    def clear_cache(self) -> None:
        """Discard all results and release the pinned source snapshot."""
        self.repository_results: dict[str, RepositoryResult] | None = None
        self._cache_source = None
        self.exclusion_comparison_results: dict[str, dict[str, RepositoryResult]] | None = None
        self._comparison_cache: dict[tuple[str, tuple[str, ...] | None], RepositoryResult] = {}
        self.manual_configured: dict[str, bool] = {}
        self._custom_scan_contents = None
        if self.repo_control is not None:
            self.repo_control.clear_cache()

    def _source_key(self):
        if self.repo_control is not None:
            return (
                self.repo_control.source_key,
                self.repo_control.snapshot_sha if not self._custom_source else None,
                self.repo_control.exclude_folders,
                (self.repo_control.patterns, self.repo_control.test_folders)
                if isinstance(self.repo_control, MatchPattern) else (),
                self.languages,
            )
        return self.repo_names, self.revision, tuple(self._folders_for(repo) for repo in self.repo_names), self.languages

    def _collect_results(self) -> dict[str, RepositoryResult]:
        if self.repository_results is None or self._cache_source != self._source_key():
            self.repository_results = None
            self.exclusion_comparison_results = None
            self._comparison_cache.clear()
            if self._cache_source is not None:
                self._custom_scan_contents = None
            # Keep result objects in the parent, not live Git or parser instances.
            performance_run = getattr(self, "_performance_run", None)
            perf_options = {"performance_metrics": True} if performance_run is not None else {}
            if self.repo_control is not None:
                report_name = self.repo_names[0] if self._repo_paths else None
                results = [_scan(self.repo_control, self.matcher, custom_source=self._custom_source,
                                 include_imports=self._include_imports, report_name=report_name,
                                 languages=self.languages, **perf_options)]
            else:
                jobs = [
                    (repo, self._repo_paths.get(repo, RepoControl.DATA_DIR / repo / "upstream.git"),
                     self._revision_for(repo), self.batch, self._folders_for(repo), self._include_imports,
                     self._repo_setting(self._remote, repo), repo if self._repo_paths else None,
                     *self._pattern_settings(repo))
                    for repo in self.repo_names
                ]
                worker = partial(_scan_repository, allow_fetch=self._allow_fetch, languages=self.languages, **perf_options)
                results = _parallel_map(worker, jobs, self.max_workers)
            for index, result in enumerate(results):
                configured_name = self.repo_names[index] if self.repo_names else result.repo
                result.research_exclusions = tuple(
                    self._repo_setting(self._research_exclusions, configured_name, result.repo_path) or ())
                if performance_run is not None:
                    policy = (self.repo_control.exclude_folders if self.repo_control is not None
                              else self._folders_for(configured_name, result.repo_path))
                    performance_run.scan(result, "initial", policy)
            collected = {result.repo: result for result in results}
            if len(collected) != len(results):
                raise ValueError("The selected repositories must have distinct report names.")
            self.repository_results = collected
            self._cache_source = self._source_key()
        return self.repository_results

    def language_composition(self) -> dict[str, dict[str, int]]:
        """Count languages in full repository trees, independently of discovery and exclusions."""
        def count(paths):
            counts = Counter()
            for path in paths:
                file = PurePosixPath(path)
                language = MatchTreeSitter.LANGUAGES.get(file.suffix.lower(), "other")
                counts["typescript" if language == "tsx" else language] += 1
            return dict(counts)

        if self._custom_source:
            name = self.repo_names[0] if self._repo_paths else self.repo_control.repo_name
            paths = {PurePosixPath(path).as_posix() for path, _ in self._snapshot_contents()}
            return {name: count(paths)}

        if self.repository_results is not None and self._cache_source == self._source_key():
            # Use exactly the analyzed revisions even if a branch moved since the scan.
            controllers = [
                (name, RepoControl(repo_path=result.repo_path, revision=result.revision,
                                   remote=result.remote, allow_fetch=self._allow_fetch))
                for name, result in self.repository_results.items()
            ]
        elif self.repo_control is not None:
            name = self.repo_names[0] if self._repo_paths else self.repo_control.repo_name
            controllers = [(name, self.repo_control)]
        else:
            controllers = [
                (name if self._repo_paths else None,
                 RepoControl(repo_path=self._repo_paths.get(name, RepoControl.DATA_DIR / name / "upstream.git"),
                             revision=self._revision_for(name), remote=self._repo_setting(self._remote, name),
                             allow_fetch=self._allow_fetch))
                for name in self.repo_names
            ]
        composition = {}
        for name, controller in controllers:
            name = name or controller.repo_name
            if name in composition:
                raise ValueError("The selected repositories must have distinct report names.")
            composition[name] = count(path for path, _ in controller._tree_blobs(regular_only=True))
        return composition

    def run(
        self, *, csv_summary: bool = False, csv_RQ1: bool = False, csv_pairs: bool = False,
        csv_discovery: bool = False, csv_pairing: bool = False,
        csv_timing: bool = False, csv_method_summary: bool = False, csv_pr_timing: bool = False,
        json_flow_metrics: bool = False, json_performance_metrics: bool = False,
        draw_files: bool = False, draw_exclusions: bool = False,
        draw_test_exclusions: bool = False, draw_rq1_matching: bool = False, draw_rq1_timing: bool = False,
        draw_languages: bool = False,
        draw_pair_git_timing: bool = False, draw_pair_pr_adjusted_timing: bool = False,
        manual_exclude_folders: Iterable[str] | Mapping[str, Iterable[str] | None] | None = None,
        output_dir: str | Path | None = None,
        json_output_dir: str | Path | None = None,
    ) -> dict[str, ScanStatistics]:
        """Collect each repository once per policy and optionally archive the same outputs.

        The five stage CSV flags independently export discovery, pair-level,
        file-level timing, PR timing and method-summary evidence from this execution.
        Discovery alone requires only the cached scans. Matching stages reuse
        the same RQ1 comparison as any requested canonical CSVs and figures;
        detailed rows need not be published as the legacy pairs.csv artifact.
        The optional flow JSON projects the native typed summary counters from
        this same execution; it never starts a second scan or matching pass.
        """
        with record_metrics(json_performance_metrics, label="run") as recorder:
            self._performance_run = PerformanceRun(recorder) if recorder is not None else None
            try:
                return self._run_with_outputs(
                    csv_summary=csv_summary, csv_RQ1=csv_RQ1, csv_pairs=csv_pairs,
                    csv_discovery=csv_discovery, csv_pairing=csv_pairing, csv_timing=csv_timing,
                    csv_method_summary=csv_method_summary, csv_pr_timing=csv_pr_timing,
                    json_flow_metrics=json_flow_metrics, json_performance_metrics=json_performance_metrics,
                    draw_files=draw_files, draw_exclusions=draw_exclusions, draw_test_exclusions=draw_test_exclusions,
                    draw_rq1_matching=draw_rq1_matching, draw_rq1_timing=draw_rq1_timing,
                    draw_languages=draw_languages, draw_pair_git_timing=draw_pair_git_timing,
                    draw_pair_pr_adjusted_timing=draw_pair_pr_adjusted_timing,
                    manual_exclude_folders=manual_exclude_folders, output_dir=output_dir,
                    json_output_dir=json_output_dir)
            finally:
                self._performance_run = None

    def _run_with_outputs(
        self, *, csv_summary, csv_RQ1, csv_pairs, csv_discovery, csv_pairing, csv_timing,
        csv_method_summary, csv_pr_timing, json_flow_metrics, json_performance_metrics,
        draw_files, draw_exclusions, draw_test_exclusions, draw_rq1_matching, draw_rq1_timing,
        draw_languages, draw_pair_git_timing, draw_pair_pr_adjusted_timing,
        manual_exclude_folders, output_dir, json_output_dir,
    ):
        started = datetime.now(timezone.utc)
        self.last_run_archive = None
        if json_flow_metrics and not (csv_summary and csv_RQ1):
            raise ValueError("json_flow_metrics requires csv_summary=True and csv_RQ1=True for same-run reconciliation.")
        drawing = {
            "draw_languages": draw_languages, "draw_files": draw_files,
            "draw_exclusions": draw_exclusions, "draw_test_exclusions": draw_test_exclusions,
            "draw_rq1_matching": draw_rq1_matching, "draw_rq1_timing": draw_rq1_timing,
            "draw_pair_git_timing": draw_pair_git_timing,
            "draw_pair_pr_adjusted_timing": draw_pair_pr_adjusted_timing,
        }
        draw_any = any(drawing.values())
        stage_flags = {"discovery": csv_discovery, "pairing": csv_pairing,
                       "timing": csv_timing, "summary": csv_method_summary, "pr_timing": csv_pr_timing}
        stage_any = any(stage_flags.values())
        needs_csv = csv_summary or csv_pairs or stage_any
        needs_pair_rows = csv_pairs or csv_pairing or csv_timing or csv_pr_timing
        needs_rq1 = ((csv_summary and csv_RQ1) or needs_pair_rows or csv_method_summary
                     or draw_rq1_timing or draw_rq1_matching or draw_pair_git_timing or draw_pair_pr_adjusted_timing)
        if needs_rq1 and self._custom_source:
            raise ValueError("RQ1 comparisons require pinned Git sources.")
        with span("initial_discovery_wait"):
            results = self._collect_results()
        rq1 = None
        reports_directory = Path(output_dir) if output_dir is not None else Path(__file__).resolve().parents[1] / "results"
        separate_method_output = self.output_basis != self.target_basis
        if output_dir is None and separate_method_output:
            reports_directory /= self.output_basis
            if self.languages:
                reports_directory /= "-".join(sorted(self.languages))
        if needs_csv or draw_any or json_output_dir is not None:
            manual_exclude_folders = self._normalize_folders(manual_exclude_folders)
        # An archive gets its own working directory. Concurrent calls targeting
        # the same latest-results paths cannot accidentally archive each other's files.
        working = TemporaryDirectory(prefix="wilson-run-") if json_output_dir is not None else nullcontext(None)
        with working as scratch_path:
            scratch = Path(scratch_path) if scratch_path is not None else None
            csv_directory = scratch if scratch is not None else reports_directory
            charts = {} if scratch is not None else None
            if needs_csv:
                with span("comparison_discovery_wait"):
                    comparison = self.compare_exclusions(manual_exclude_folders=manual_exclude_folders)
                if needs_rq1:
                    # Pairing and timing exports consume detailed rows, but do
                    # not force the legacy raw-pair/discovery artifacts.
                    # A discovery CSV alongside a matching-only chart should
                    # not turn that chart into a full timing measurement.
                    include_timing = (csv_summary or needs_pair_rows or csv_method_summary or draw_rq1_timing
                                      or draw_pair_git_timing or draw_pair_pr_adjusted_timing)
                    with span("rq1_workers_wait"):
                        rq1, pairs = self._compare_rq1(results, comparison, needs_pair_rows,
                                                       include_timing=include_timing)
                with span("csv_exports"):
                    if rq1 is not None and "vic_original" in self.methods:
                        from COMMON.rq1_vic_original import write_audit
                        write_audit(self._vic_original_audit,csv_directory)
                    if rq1 is not None and {"vic_original","hybrid"} <= set(self.methods):
                        from COMMON.rq1_hybrid_union import write_audit as write_union_audit
                        write_union_audit(self._hybrid_union_audit,csv_directory,rq1)
                    if csv_summary:
                        flow_rows = [] if json_flow_metrics else None
                        write_summary_csv(results, comparison, csv_directory / "summary.csv",
                                          manual_configured=self.manual_configured, rq1=rq1, row_sink=flow_rows)
                        if json_flow_metrics:
                            write_flow_metrics(flow_rows, csv_directory / "flow_metrics.json")
                    if csv_pairs:
                        write_pairs_csv(pairs, csv_directory / "pairs.csv",
                                        include_discovery=any(result.patterns for result in results.values()))
                        write_test_files_csv(results, comparison, csv_directory / "test_files.csv",
                                             select_paths=_rq1_paths)
                    if csv_discovery:
                        write_discovery_csv(results, comparison, csv_directory / STAGE_FILES["discovery"],
                                            select_paths=_rq1_paths)
                    if csv_pairing:
                        write_pairing_csv(pairs, rq1, csv_directory / STAGE_FILES["pairing"],
                                          methods=self.methods)
                    if csv_timing:
                        write_timing_csv(pairs, rq1, csv_directory / STAGE_FILES["timing"],
                                         methods=self.methods)
                    if csv_pr_timing:
                        write_pr_timing_csv(pairs, rq1, csv_directory / STAGE_FILES["pr_timing"],
                                            methods=self.methods)
                    if csv_method_summary:
                        write_method_summary_csv(results, comparison, rq1, csv_directory / STAGE_FILES["summary"],
                                                 methods=self.methods)
            if draw_any:
                with span("figure_exports"):
                    self.graph_results(**drawing, rq1=rq1, manual_exclude_folders=manual_exclude_folders,
                                       output_dir=scratch if scratch is not None else (
                                           reports_directory if separate_method_output else output_dir),
                                       charts=charts)
            if scratch is not None:
                actual_drawing = {
                    **drawing,
                    "draw_rq1_matching": draw_rq1_matching and "assertion" in self.methods,
                    "draw_rq1_timing": draw_rq1_timing and "assertion" in self.methods,
                    "draw_baseline_matching": draw_rq1_matching and self.name_baseline,
                    "draw_baseline_timing": draw_rq1_timing and self.name_baseline,
                    "draw_vic_original_matching": draw_rq1_matching and "vic_original" in self.methods,
                    "draw_vic_original_timing": draw_rq1_timing and "vic_original" in self.methods,
                }
                self.last_run_archive = self._archive_run(
                    json_output_dir, scratch, results, charts, started,
                    csv_summary=csv_summary, csv_RQ1=csv_RQ1, csv_pairs=csv_pairs,
                    json_flow_metrics=json_flow_metrics,
                    json_performance_metrics=json_performance_metrics,
                    stage_flags=stage_flags,
                    completed_methods=self.methods if csv_summary and needs_rq1 else (),
                    drawing=actual_drawing,
                    manual_exclude_folders=manual_exclude_folders,
                    reports_directory=reports_directory,
                    publish_figures=output_dir is not None or separate_method_output,
                )
        if json_performance_metrics and json_output_dir is None:
            repositories = [{"repo": name, "sha": result.revision} for name, result in results.items()]
            value = self._performance_run.document(repositories, "finished_without_archive")
            write_performance_metrics(value, reports_directory / PERFORMANCE_FILE)
        return {
            name: {"files": result.statistics["files"].copy(), "test_functions": result.statistics["test_functions"]}
            for name, result in results.items()
        }

    def _archive_run(self, json_output_dir, scratch, results, charts, started, *, csv_summary, csv_RQ1,
                     csv_pairs, json_flow_metrics, json_performance_metrics, stage_flags, completed_methods, drawing, manual_exclude_folders, reports_directory,
                     publish_figures):
        """Archive the typed CSV and chart inputs captured during this execution."""
        prepare_wall, prepare_cpu = perf_counter(), process_time()
        from Wilson.web.update_data import (AUTOMATIC_SCOPE_POLICY, NAME_BASELINE_POLICIES,
                                            _measured_baseline_schema, _read_summary_rows, _validate_summary_rows,
                                            _same_json)

        languages = sorted(self.languages) if self.languages else None
        repositories = [{"repo": name, "sha": result.revision} for name, result in results.items()]
        catalog = {"targetBasis": self.target_basis, "languages": languages,
                   "rq1Complete": "assertion" in completed_methods,
                   "requestedMethods": list(self.methods), "completedMethods": list(completed_methods),
                   "automaticScopePolicy": AUTOMATIC_SCOPE_POLICY,
                   "researchExclusions": self._research_exclusions,
                   "prTimingPolicy": {"schemaVersion": 1, "mode": self.pr_mode}}
        if "hybrid" in self.methods:
            from COMMON.rq1_vic_hybrid import POLICY, COPIED_UNTIL
            from COMMON.hybrid_union_contract import POLICY as UNION_POLICY
            full = "vic_original" in self.methods
            catalog["vicHybridPolicy"] = {"schemaVersion": 2 if full else 1, "policy": UNION_POLICY if full else POLICY, "renameThreshold": 50,
                                          "historyFetch": self.vic_history_fetch, "copiedUntil": COPIED_UNTIL}
        if "vic_original" in self.methods:
            from COMMON.rq1_vic_original import POLICY as VIC_ORIGINAL_POLICY
            from hashlib import sha256
            source=Path(__file__).resolve().parents[2]/"Vic/scripts/mine.py"
            catalog["vicOriginalPolicy"] = {"schemaVersion":1,"policy":VIC_ORIGINAL_POLICY,"scope":"standalone",
                "historyFetch":self.vic_history_fetch,"algorithmSha256":sha256(source.read_bytes()).hexdigest(),
                "helperShare":0.10,"nameCutoff":0.60,"fallback":"unmatched","renameThreshold":50}
        payload = {**catalog, "repositories": repositories, "rows": [], "source": None, "figures": []}
        compared = csv_summary or csv_pairs or any(stage_flags.values()) or any(drawing[key] for key in (
            "draw_exclusions", "draw_test_exclusions", "draw_rq1_matching", "draw_rq1_timing",
            "draw_baseline_matching", "draw_baseline_timing", "draw_pair_git_timing", "draw_pair_pr_adjusted_timing"))
        metadata = {**catalog, "repositories": [
            {**repository, "patterns": results[repository["repo"]].patterns,
             "testFolders": results[repository["repo"]].test_folders}
            for repository in repositories
        ], "manualConfigured": dict(self.manual_configured) if compared else {},
            "manualExcludeFolders": manual_exclude_folders,
            "activeExcludeFolders": self._exclude_folders,
            "outputs": {**drawing, "csv_summary": csv_summary, "csv_RQ1": csv_RQ1, "csv_pairs": csv_pairs,
                        "csv_test_files": csv_pairs,
                        "csv_discovery": stage_flags["discovery"],
                        "csv_pairing": stage_flags["pairing"],
                        "csv_timing": stage_flags["timing"],
                        "csv_method_summary": stage_flags["summary"],
                        "csv_pr_timing": stage_flags["pr_timing"], "json_flow_metrics": json_flow_metrics}}
        if json_performance_metrics:
            metadata["outputs"]["json_performance_metrics"] = True
        if self.name_baseline:
            metadata["nameBaseline"] = {
                "enabled": True,
                "cohort": "same-selected-test-files-and-pinned-production-index",
                "sourceFolders": self._name_baseline_source_folders,
                "testFolders": self._name_baseline_test_folders,
                "prPolicy": "shared verified PR refinement; original Git timing preserved",
            }
        files, documents = {}, {}
        latest_files = []
        if csv_summary:
            rows = _read_summary_rows(scratch / "summary.csv")
            if completed_methods:
                _, basis, scope = _validate_summary_rows(rows)
                if basis != self.target_basis or scope != languages:
                    raise ValueError("Archived RQ1 summary disagrees with the configured research scope.")
                if self.name_baseline and any(row.get("rq1_name_baseline") is None for row in rows):
                    raise ValueError("The configured naming comparator was not measured for every repo/mode.")
                schema = _measured_baseline_schema(rows)
                if schema is not None:
                    metadata["nameBaseline"].update(schemaVersion=schema, method=NAME_BASELINE_POLICIES[schema])
            payload.update(rows=rows, source="summary.csv")
            files["summary.csv"] = scratch / "summary.csv"
            documents["summary.json"] = rows
            latest_files.append("summary.csv")
            if json_flow_metrics:
                flow_path = scratch / "flow_metrics.json"
                if not _same_json(json.loads(flow_path.read_text(encoding="utf-8")), flow_metrics_from_summary(rows)):
                    raise ValueError("Native flow metrics differ from the same-run summary.")
                payload["flowMetricsSource"] = "flow_metrics.json"
                files["flow_metrics.json"] = flow_path
                latest_files.append("flow_metrics.json")
        if "vic_original" in completed_methods:
            from COMMON.rq1_vic_original import FILES as VIC_ORIGINAL_FILES
            from COMMON.vic_original_contract import validate_audit
            validate_audit(json.loads((scratch/VIC_ORIGINAL_FILES["audit"]).read_text(encoding="utf-8")),rows)
            payload["vicOriginalSources"] = VIC_ORIGINAL_FILES
            for filename in VIC_ORIGINAL_FILES.values():
                files[filename] = scratch / filename
                latest_files.append(filename)
        if {"vic_original","hybrid"} <= set(completed_methods):
            from COMMON.hybrid_union_contract import FILES as UNION_FILES, validate_audit as validate_union
            validate_union(json.loads((scratch/UNION_FILES["audit"]).read_text(encoding="utf-8")),rows)
            payload["hybridUnionSources"] = UNION_FILES
            for filename in UNION_FILES.values():
                files[filename] = scratch / filename
                latest_files.append(filename)
        if csv_pairs:
            files["pairs.csv"] = scratch / "pairs.csv"
            documents["pairs.json"] = read_pairs_json_rows(scratch / "pairs.csv")
            payload["pairsSource"] = "pairs.csv"
            payload["testFilesSource"] = "test_files.csv"
            files["test_files.csv"] = scratch / "test_files.csv"
            latest_files.extend(("pairs.csv", "test_files.csv"))
        stage_sources = {stage: STAGE_FILES[stage] for stage, enabled in stage_flags.items() if enabled}
        if stage_sources:
            payload["stageCsvSources"] = stage_sources
            for filename in stage_sources.values():
                files[filename] = scratch / filename
                latest_files.append(filename)
        expected = {key for key in FIGURE_OUTPUTS if drawing[f"draw_{key}"]}
        if set(charts) != expected:
            raise ValueError("The archived chart data does not match the selected figures.")
        for figure_id, chart in charts.items():
            archive_name, original_name = FIGURE_OUTPUTS[figure_id]
            image = f"figures/{archive_name}.png"
            data = f"figures/{archive_name}.json"
            files[image] = scratch / original_name
            documents[data] = chart
            payload["figures"].append({"id": figure_id, "src": image, "dataSource": data, "data": chart})
            if publish_figures:
                latest_files.append(original_name)

        # Keep the established results directory populated with the exact files
        # produced by this run, without introducing partially written files.
        for filename in latest_files:
            destination = reports_directory / filename
            destination.parent.mkdir(parents=True, exist_ok=True)
            with NamedTemporaryFile(dir=destination.parent, prefix=f".{filename}.", delete=False) as stream:
                temporary = Path(stream.name)
            try:
                shutil.copy2(scratch / filename, temporary)
                temporary.replace(destination)
            finally:
                temporary.unlink(missing_ok=True)

        if json_performance_metrics:
            self._performance_run.recorder.add("archive_prepare", perf_counter() - prepare_wall,
                                                process_time() - prepare_cpu)
            value = self._performance_run.document(repositories, "pre_archive_publish")
            write_performance_metrics(value, scratch / PERFORMANCE_FILE)
            write_performance_metrics(value, reports_directory / PERFORMANCE_FILE)
            files[PERFORMANCE_FILE] = scratch / PERFORMANCE_FILE
            payload["performanceMetricsSource"] = PERFORMANCE_FILE
        publish_started = perf_counter()
        archived = JsonRunArchive(json_output_dir).publish(
            payload=payload, documents=documents, files=files, metadata=metadata, catalog=catalog,
            created_at=started,
        )
        print(f"[RepositoryAnalysis] Versioned JSON archive exported: {archived}", flush=True)
        if json_performance_metrics:
            print(f"[Performance] Archive publish: {perf_counter() - publish_started:.3f}s; "
                  f"run wall incl. publication: {perf_counter() - self._performance_run.wall_start:.3f}s",
                  flush=True)
        return archived

    def _compare_rq1(self, results, comparison, include_pairs, include_timing=True):
        """Collect mode summaries and optional per-file evidence from the same workers."""
        summaries, pairs, jobs = {}, [], []
        for index, (name, modes) in enumerate(comparison.items()):
            selected = results[name]
            retained = {mode: _rq1_paths(result) for mode, result in modes.items()}
            if not any(result is selected for result in modes.values()):
                retained["active"] = _rq1_paths(selected)
            configured_name = self.repo_names[index] if self.repo_names else name
            includes = self._repo_setting(self._production_include, configured_name, selected.repo_path) or ()
            test_roots = self._repo_setting(self._name_baseline_test_folders, configured_name, selected.repo_path) or ()
            source_roots = self._repo_setting(self._name_baseline_source_folders, configured_name, selected.repo_path) or ()
            args = (name, selected.repo_path, selected.revision, retained, include_pairs, include_timing,
                    selected.remote, includes, self.auto_detect_production_modules)
            # Excluded syntax-only test files must remain identified as tests
            # in the matcher index, never become accidental production targets.
            research_test_paths = tuple(sorted({
                record["path"] for result in [*modes.values(), selected]
                for record in result.records
                if result.research_exclusions
                and MatchTreeSitter._file_status(record) == "test_candidates"
                and research_rule_for(record["path"], result.research_exclusions) is not None
            }))
            jobs.append((args, test_roots, source_roots, research_test_paths))
        performance_run = getattr(self, "_performance_run", None)
        worker_options = {"performance_metrics": True} if performance_run is not None else {}
        if {"hybrid","vic_original"} & set(self.methods):
            worker_options["vic_history_fetch"] = self.vic_history_fetch
        if cache_dir := getattr(self, "_rq1_cache_dir", None):
            worker_options["rq1_cache_dir"] = cache_dir
        worker = partial(_compare_rq1_repository, target_basis=self.target_basis,
                         allow_fetch=self._allow_fetch, methods=self.methods, pr_mode=self.pr_mode,
                         **worker_options)
        responses = _parallel_map(worker, jobs, self.max_workers)
        self._vic_original_audit = {}
        self._hybrid_union_audit = {}
        for job, response in zip(jobs, responses):
            name = job[0][0]
            if performance_run is not None:
                *response, metrics = response
                performance_run.comparison(name, job[0][2], metrics)
            counts, details = response[:2]
            if "vic_original" in self.methods:
                self._vic_original_audit[name] = response[2]
            if {"vic_original","hybrid"} <= set(self.methods):
                self._hybrid_union_audit[name] = response[3]
            summaries[name] = counts
            if details and any(result.patterns for result in results.values()):
                # Each mode selects from this same discovery snapshot, including origin-based RQ1.
                sources = {record["path"]: discovery_source(record)
                           for record in comparison[name]["included"].records}
                for row in details:
                    row["discovery_source"] = sources[row["test_path"]]
            pairs.extend(details)
        return summaries, pairs

    def compare_exclusions(
        self, *, manual_exclude_folders: Iterable[str] | Mapping[str, Iterable[str] | None] | None = None,
    ) -> dict[str, dict[str, RepositoryResult]]:
        """Run all distinct folder policies against each active result's pinned snapshot."""
        active = self._collect_results()
        manual_settings = self._normalize_folders(manual_exclude_folders)
        policies = {}
        jobs = {}
        for index, (name, result) in enumerate(active.items()):
            configured_name = self.repo_names[index] if self.repo_names else name
            current = (self.repo_control.exclude_folders if self.repo_control is not None
                       else self._folders_for(configured_name, result.repo_path))
            self._comparison_cache[(name, current)] = result
            manual = (current if manual_exclude_folders is None
                      else self._repo_setting(manual_settings, configured_name, result.repo_path))
            self.manual_configured[name] = manual is not None
            policies[name] = {"included": (), "automatic": None, "manual": manual or ()}
            for policy in policies[name].values():
                key = (name, policy)
                if key not in self._comparison_cache:
                    jobs[key] = (name, result.repo_path, result.revision, self.batch, policy, self._include_imports,
                                 result.remote, name, result.patterns, result.test_folders)

        if jobs:
            performance_run = getattr(self, "_performance_run", None)
            perf_options = {"performance_metrics": True} if performance_run is not None else {}
            if self._custom_source:
                scanned = [
                    _scan(*_source_tools(name, path, revision, batch, self._snapshot_contents(), policy, remote,
                                         patterns, test_folders, allow_fetch=self._allow_fetch,
                                         languages=self.languages),
                          custom_source=True, include_imports=include_imports, report_name=name,
                          languages=self.languages, **perf_options)
                    for name, path, revision, batch, policy, include_imports, remote, _, patterns, test_folders
                    in jobs.values()
                ]
            else:
                worker = partial(_scan_repository, allow_fetch=self._allow_fetch, languages=self.languages, **perf_options)
                scanned = _parallel_map(worker, list(jobs.values()), self.max_workers)
            for (name, policy), result in zip(jobs, scanned):
                # Same test-only research rules for every repository suite policy.
                result.research_exclusions = active[name].research_exclusions
                if performance_run is not None:
                    performance_run.scan(result, "comparison", policy)
            self._comparison_cache.update(zip(jobs, scanned))

        self.exclusion_comparison_results = {
            name: {mode: self._comparison_cache[(name, policy)] for mode, policy in modes.items()}
            for name, modes in policies.items()
        }
        return self.exclusion_comparison_results

    def graph_results(
        self, *, draw_files: bool = True, draw_exclusions: bool = True, draw_test_exclusions: bool = True,
        draw_rq1_matching: bool = False, draw_rq1_timing: bool = False, rq1: Mapping | None = None,
        draw_languages: bool = False,
        draw_pair_git_timing: bool = False, draw_pair_pr_adjusted_timing: bool = False,
        manual_exclude_folders: Iterable[str] | Mapping[str, Iterable[str] | None] | None = None,
        output_dir: str | Path | None = None,
        charts: dict | None = None,
    ):
        """Draw the selected charts, optionally reusing RQ1 counts from the same modes and snapshot."""
        needs_rq1 = draw_rq1_timing or draw_rq1_matching or draw_pair_git_timing or draw_pair_pr_adjusted_timing
        if needs_rq1 and rq1 is None and self._custom_source:
            raise ValueError("RQ1 comparisons require pinned Git sources.")
        figures = {}
        directory = Path(output_dir) if output_dir is not None else None

        def path(filename):
            return directory / filename if directory is not None else None

        if draw_languages:
            if draw_files or draw_exclusions or draw_test_exclusions or needs_rq1:
                # All requested charts must refer to the same pinned scan snapshots.
                self._collect_results()
            figures["languages"] = plot_language_composition(
                self.language_composition(), output_path=path("repository_language_composition.png"),
                languages=self.languages, charts=charts,
            )
        if draw_files:
            results = self._collect_results()
            statistics = {name: result.statistics["files"] for name, result in results.items()}
            discovery = ({name: MatchTreeSitter.discovery_counts(result.records) for name, result in results.items()}
                         if any(result.patterns for result in results.values()) else None)
            figures["files"] = MatchTreeSitter.graph_test_files(
                statistics, path("test_file_counts.png"), discovery_counts=discovery)
            capture_test_file_chart(charts, statistics, discovery)
        if draw_exclusions or draw_test_exclusions or needs_rq1:
            comparison = self.compare_exclusions(manual_exclude_folders=manual_exclude_folders)
            if draw_exclusions:
                figures["exclusions"] = plot_exclusion_comparison(
                    comparison, path("folder_exclusion_counts.png"), self.manual_configured, charts=charts)
            if draw_test_exclusions:
                figures["test_exclusions"] = plot_stacked_exclusion_comparison(
                    comparison, path("test_file_exclusion_counts.png"), self.manual_configured, charts=charts
                )
            if needs_rq1 and rq1 is None:
                rq1, _ = self._compare_rq1(self._collect_results(), comparison, include_pairs=False,
                                           include_timing=draw_rq1_timing or draw_pair_git_timing or draw_pair_pr_adjusted_timing)
            if draw_rq1_matching and "assertion" in self.methods:
                figures["rq1_matching"] = plot_rq1_matching_comparison(
                    comparison, rq1, path("rq1_matching_by_exclusion_mode.png"), self.manual_configured, charts=charts
                )
            if draw_rq1_timing and "assertion" in self.methods:
                figures["rq1_timing"] = plot_rq1_timing_comparison(
                    comparison, rq1, path("rq1_timing_by_exclusion_mode.png"), self.manual_configured, charts=charts
                )
            if "vic_original" in self.methods:
                for enabled,timing,figure_id in ((draw_rq1_matching,False,"vic_original_matching"),(draw_rq1_timing,True,"vic_original_timing")):
                    if enabled:
                        figures[figure_id]=plot_vic_original(rq1,path(FIGURE_OUTPUTS[figure_id][1]),timing=timing,charts=charts)
            if draw_rq1_matching and self.name_baseline:
                figures["baseline_matching"] = plot_baseline_matching_comparison(
                    comparison, rq1, path(FIGURE_OUTPUTS["baseline_matching"][1]),
                    self.manual_configured, charts=charts)
            if draw_rq1_timing and self.name_baseline:
                figures["baseline_timing"] = plot_baseline_timing_comparison(
                    comparison, rq1, path(FIGURE_OUTPUTS["baseline_timing"][1]),
                    self.manual_configured, charts=charts)
            for figure_id, enabled, adjusted in (
                    ("pair_git_timing", draw_pair_git_timing, False),
                    ("pair_pr_adjusted_timing", draw_pair_pr_adjusted_timing, True)):
                if enabled:
                    figures[figure_id] = plot_pair_timing_comparison(
                        comparison, rq1, path(FIGURE_OUTPUTS[figure_id][1]), self.manual_configured,
                        methods=self.methods, adjusted=adjusted, charts=charts)
        return figures
