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
from time import perf_counter
import os
import shutil

# ◆—< Pack >—————————————————————————————————◆ Common
from COMMON.tools_match import FileScanInfo, MatchTreeSitter, ScanStatistics, SourceContents
from COMMON.tools_pattern import MatchPattern
from COMMON.tools_repo import RepoControl, RepoTestAnalysis
from COMMON.tools_json import JsonRunArchive
from Wilson.scripts.analysis_outputs import (
    FIGURE_OUTPUTS, capture_test_file_chart, discovery_source, plot_exclusion_comparison,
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


def _compare_rq1_repository(args, test_roots, source_roots, *, target_basis, allow_fetch, name_baseline):
    """Keep the optional naming comparator in the same worker and pinned cohort."""
    options = {"target_basis": target_basis, "allow_fetch": allow_fetch}
    if name_baseline:
        options.update(name_baseline=True, name_baseline_test_folders=test_roots,
                       name_baseline_source_folders=source_roots)
    return RepoTestAnalysis.compare_modes(*args, **options)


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
          report_name=None, languages: tuple[str, ...] | None = None) -> RepositoryResult:
    start = perf_counter()
    revision = controller.revision if custom_source else controller.pin_revision()
    pattern = controller if isinstance(controller, MatchPattern) else None
    match_filename = pattern.matches_name if pattern is not None else None
    records = list(matcher.scan_files(include_imports=include_imports, match_pattern=match_filename,
                                      classify_items=partial(controller.pytest_items, match_filename=match_filename)))
    statistics = MatchTreeSitter.summarize_records(records)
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
    )


def _scan_repository(repo, repo_path, revision, batch, exclude_folders=None, include_imports=False,
                     remote=None, report_name=None, patterns=(), test_folders=(".",), *, allow_fetch: bool = True,
                     languages: tuple[str, ...] | None = None):
    return _scan(*_source_tools(repo, repo_path, revision, batch, exclude_folders=exclude_folders, remote=remote,
                                patterns=patterns, test_folders=test_folders, allow_fetch=allow_fetch,
                                languages=languages),
                 include_imports=include_imports, report_name=report_name, languages=languages)


def _rq1_paths(result: RepositoryResult) -> dict[str, frozenset[str]]:
    """Map retained test candidates to the qualified methods excluded in this mode."""
    paths = {}
    for record in result.records:
        if MatchTreeSitter._file_status(record) != "test_candidates":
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
        production_include_folders: Iterable[str] | Mapping[str, Iterable[str]] = (),
        auto_detect_production_modules: bool = False,
        target_basis: str = "snapshot",
        languages: Iterable[str] | None = None,
        name_baseline: bool = False,
        name_baseline_source_folders: Iterable[str] | Mapping[str, Iterable[str]] = (".",),
        name_baseline_test_folders: Iterable[str] | Mapping[str, Iterable[str]] | None = None,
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
        self._custom_source = contents is not None
        self._contents = contents
        self._exclude_folders = self._normalize_folders(exclude_folders)
        self._patterns = self._normalize_settings(patterns, MatchPattern.normalize_patterns)
        self._test_folders = self._normalize_settings(test_folders, MatchPattern.normalize_test_folders)
        self._languages = _normalize_languages(languages)
        self._production_include = self._normalize_folders(production_include_folders)
        self.auto_detect_production_modules = auto_detect_production_modules
        self.target_basis = target_basis
        self.name_baseline = bool(name_baseline)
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
            if self.repo_control is not None:
                report_name = self.repo_names[0] if self._repo_paths else None
                results = [_scan(self.repo_control, self.matcher, custom_source=self._custom_source,
                                 include_imports=self._include_imports, report_name=report_name,
                                 languages=self.languages)]
            else:
                jobs = [
                    (repo, self._repo_paths.get(repo, RepoControl.DATA_DIR / repo / "upstream.git"),
                     self._revision_for(repo), self.batch, self._folders_for(repo), self._include_imports,
                     self._repo_setting(self._remote, repo), repo if self._repo_paths else None,
                     *self._pattern_settings(repo))
                    for repo in self.repo_names
                ]
                worker = partial(_scan_repository, allow_fetch=self._allow_fetch, languages=self.languages)
                results = _parallel_map(worker, jobs, self.max_workers)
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
        draw_files: bool = False, draw_exclusions: bool = False,
        draw_test_exclusions: bool = False, draw_rq1_matching: bool = False, draw_rq1_timing: bool = False,
        draw_languages: bool = False,
        manual_exclude_folders: Iterable[str] | Mapping[str, Iterable[str] | None] | None = None,
        output_dir: str | Path | None = None,
        json_output_dir: str | Path | None = None,
    ) -> dict[str, ScanStatistics]:
        """Collect each repository once per policy and optionally archive the same outputs."""
        started = datetime.now(timezone.utc)
        self.last_run_archive = None
        drawing = {
            "draw_languages": draw_languages, "draw_files": draw_files,
            "draw_exclusions": draw_exclusions, "draw_test_exclusions": draw_test_exclusions,
            "draw_rq1_matching": draw_rq1_matching, "draw_rq1_timing": draw_rq1_timing,
        }
        draw_any = any(drawing.values())
        needs_rq1 = (csv_summary and csv_RQ1) or csv_pairs or draw_rq1_timing or draw_rq1_matching
        if needs_rq1 and self._custom_source:
            raise ValueError("RQ1 comparisons require pinned Git sources.")
        results = self._collect_results()
        rq1 = None
        reports_directory = Path(output_dir) if output_dir is not None else Path(__file__).resolve().parents[1] / "results"
        if csv_summary or csv_pairs or draw_any or json_output_dir is not None:
            manual_exclude_folders = self._normalize_folders(manual_exclude_folders)
        # An archive gets its own working directory. Concurrent calls targeting
        # the same latest-results paths cannot accidentally archive each other's files.
        working = TemporaryDirectory(prefix="wilson-run-") if json_output_dir is not None else nullcontext(None)
        with working as scratch_path:
            scratch = Path(scratch_path) if scratch_path is not None else None
            csv_directory = scratch if scratch is not None else reports_directory
            charts = {} if scratch is not None else None
            if csv_summary or csv_pairs:
                comparison = self.compare_exclusions(manual_exclude_folders=manual_exclude_folders)
                if needs_rq1:
                    rq1, pairs = self._compare_rq1(results, comparison, csv_pairs)
                if csv_summary:
                    write_summary_csv(results, comparison, csv_directory / "summary.csv",
                                      manual_configured=self.manual_configured, rq1=rq1)
                if csv_pairs:
                    write_pairs_csv(pairs, csv_directory / "pairs.csv",
                                    include_discovery=any(result.patterns for result in results.values()))
            if draw_any:
                self.graph_results(**drawing, rq1=rq1, manual_exclude_folders=manual_exclude_folders,
                                   output_dir=scratch if scratch is not None else output_dir,
                                   charts=charts)
            if scratch is not None:
                self.last_run_archive = self._archive_run(
                    json_output_dir, scratch, results, charts, started,
                    csv_summary=csv_summary, csv_RQ1=csv_RQ1, csv_pairs=csv_pairs,
                    rq1_complete=csv_summary and needs_rq1, drawing=drawing,
                    manual_exclude_folders=manual_exclude_folders,
                    reports_directory=reports_directory, publish_figures=output_dir is not None,
                )
        return {
            name: {"files": result.statistics["files"].copy(), "test_functions": result.statistics["test_functions"]}
            for name, result in results.items()
        }

    def _archive_run(self, json_output_dir, scratch, results, charts, started, *, csv_summary, csv_RQ1,
                     csv_pairs, rq1_complete, drawing, manual_exclude_folders, reports_directory,
                     publish_figures):
        """Archive the typed CSV and chart inputs captured during this execution."""
        from Wilson.web.update_data import _read_summary_rows, _validate_summary_rows

        languages = sorted(self.languages) if self.languages else None
        repositories = [{"repo": name, "sha": result.revision} for name, result in results.items()]
        catalog = {"targetBasis": self.target_basis, "languages": languages, "rq1Complete": rq1_complete}
        payload = {**catalog, "repositories": repositories, "rows": [], "source": None, "figures": []}
        compared = csv_summary or csv_pairs or any(drawing[key] for key in (
            "draw_exclusions", "draw_test_exclusions", "draw_rq1_matching", "draw_rq1_timing"))
        metadata = {**catalog, "repositories": [
            {**repository, "patterns": results[repository["repo"]].patterns,
             "testFolders": results[repository["repo"]].test_folders}
            for repository in repositories
        ], "manualConfigured": dict(self.manual_configured) if compared else {},
            "manualExcludeFolders": manual_exclude_folders,
            "activeExcludeFolders": self._exclude_folders,
            "outputs": {**drawing, "csv_summary": csv_summary, "csv_RQ1": csv_RQ1, "csv_pairs": csv_pairs}}
        if self.name_baseline:
            metadata["nameBaseline"] = {
                "schemaVersion": 1, "enabled": True,
                "method": "vic-naming-adapted",
                "cohort": "same-selected-test-files-and-pinned-production-index",
                "sourceFolders": self._name_baseline_source_folders,
                "testFolders": self._name_baseline_test_folders,
                "prPolicy": "local-refs-only; supplementary; never changes Git timing",
            }
        files, documents = {}, {}
        latest_files = []
        if csv_summary:
            rows = _read_summary_rows(scratch / "summary.csv")
            if rq1_complete:
                _, basis, scope = _validate_summary_rows(rows)
                if basis != self.target_basis or scope != languages:
                    raise ValueError("Archived RQ1 summary disagrees with the configured research scope.")
                if self.name_baseline and any(row.get("rq1_name_baseline") is None for row in rows):
                    raise ValueError("The configured naming comparator was not measured for every repo/mode.")
            payload.update(rows=rows, source="summary.csv")
            files["summary.csv"] = scratch / "summary.csv"
            documents["summary.json"] = rows
            latest_files.append("summary.csv")
        if csv_pairs:
            files["pairs.csv"] = scratch / "pairs.csv"
            documents["pairs.json"] = read_pairs_json_rows(scratch / "pairs.csv")
            payload["pairsSource"] = "pairs.csv"
            latest_files.append("pairs.csv")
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

        archived = JsonRunArchive(json_output_dir).publish(
            payload=payload, documents=documents, files=files, metadata=metadata, catalog=catalog,
            created_at=started,
        )
        print(f"[RepositoryAnalysis] Versioned JSON archive exported: {archived}", flush=True)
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
            jobs.append((args, test_roots, source_roots))
        worker = partial(_compare_rq1_repository, target_basis=self.target_basis,
                         allow_fetch=self._allow_fetch, name_baseline=self.name_baseline)
        responses = _parallel_map(worker, jobs, self.max_workers)
        for job, (counts, details) in zip(jobs, responses):
            name = job[0][0]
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
            if self._custom_source:
                scanned = [
                    _scan(*_source_tools(name, path, revision, batch, self._snapshot_contents(), policy, remote,
                                         patterns, test_folders, allow_fetch=self._allow_fetch,
                                         languages=self.languages),
                          custom_source=True, include_imports=include_imports, report_name=name,
                          languages=self.languages)
                    for name, path, revision, batch, policy, include_imports, remote, _, patterns, test_folders
                    in jobs.values()
                ]
            else:
                worker = partial(_scan_repository, allow_fetch=self._allow_fetch, languages=self.languages)
                scanned = _parallel_map(worker, list(jobs.values()), self.max_workers)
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
        manual_exclude_folders: Iterable[str] | Mapping[str, Iterable[str] | None] | None = None,
        output_dir: str | Path | None = None,
        charts: dict | None = None,
    ):
        """Draw the selected charts, optionally reusing RQ1 counts from the same modes and snapshot."""
        needs_rq1 = draw_rq1_timing or draw_rq1_matching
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
                                           include_timing=draw_rq1_timing)
            if draw_rq1_matching:
                figures["rq1_matching"] = plot_rq1_matching_comparison(
                    comparison, rq1, path("rq1_matching_by_exclusion_mode.png"), self.manual_configured, charts=charts
                )
            if draw_rq1_timing:
                figures["rq1_timing"] = plot_rq1_timing_comparison(
                    comparison, rq1, path("rq1_timing_by_exclusion_mode.png"), self.manual_configured, charts=charts
                )
        return figures
