"""Run the RQ1 analysis with one class for pairing, Git history and reporting."""

from __future__ import annotations

import argparse
import csv
import os
import re
import subprocess
import sys
from collections import Counter, defaultdict
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from functools import cache, cached_property, partial
from pathlib import Path, PurePosixPath
from tempfile import TemporaryDirectory
from typing import NamedTuple

from git import GitCommandError, NULL_TREE
from pydriller import Git, ModificationType, ModifiedFile


type ReportRow = dict[str, str | int]


class RQ1Analysis:
    """Analyze one pinned repository and provide the shared command and reports."""

    ROOT = Path(__file__).resolve().parents[2]

    PINNED_TIPS = {
        "apache-airflow": "3d1c11431dd33273b5971e257d51225fd2dbf4f2",
        "apache-beam": "dfa76d747fa258ed4b343b3630007be32cb768e0",
    }

    AIRFLOW_TEST_ROOT = PurePosixPath("airflow-core/tests/unit")
    AIRFLOW_MODULE_ROOT = PurePosixPath("airflow-core/src/airflow")
    BEAM_ROOT = PurePosixPath("sdks/python/apache_beam")

    TEST_DIRECTORIES = {"test", "tests"}
    EXCLUDED_DIRECTORIES = {
        "docs",
        "example",
        "example_dags",
        "examples",
        "fixture",
        "fixtures",
        "integration",
        "integration_tests",
        "test_data",
        "testdata",
    }

    FIELDS = (
        "repo",
        "test_path",
        "name_key",
        "history_commits",
        "match_status",
        "match_rule",
        "module_path",
        "candidates",
        "test_add_commit",
        "module_add_commit",
        "test_renames",
        "module_renames",
        "timing",
        "history_note",
    )
    LINK_FIELDS = (
        "repo",
        "test_path",
        "name_key",
        "match_status",
        "match_rule",
        "module_path",
        "candidates",
    )
    MATCH_STATUSES = ("Matched", "Unmatched", "Ambiguous")
    MATCH_RULES = ("same_name", "name_as_path", "drop_last_word")
    PAIRING_CATEGORIES = (*MATCH_RULES, "Unmatched", "Ambiguous")
    TIMING_STATUSES = ("Before", "Same", "After", "Unclear")
    REPORT_FILES = ("links.csv", "pairs.csv", "SUMMARY.md", "pairing.png", "timing.png")

    # These immutable records carry evidence between the analysis steps.
    Source = NamedTuple("Source", [("folder", Path), ("repository", Path | None), ("message", str)])
    Match = NamedTuple(
        "Match",
        [
            ("status", str), ("rule", str), ("module_path", str | None),
            ("candidates", tuple[str, ...]), ("name_key", str),
        ],
    )
    Origin = NamedTuple("Origin", [("commit", str | None), ("reason", str), ("rename_count", int)])
    RepositorySummary = NamedTuple(
        "RepositorySummary",
        [
            ("repo", str), ("snapshot", str), ("matches", Counter[str]), ("rules", Counter[str]),
            ("timing", Counter[str]), ("selected", int), ("known_origins", int),
        ],
    )

    def __init__(self, repo_name: str, repo: Path, revision: str = "HEAD"):
        """Open the pinned Git snapshot and index its Python paths."""
        self.repo_name = repo_name
        self._repo = repo.resolve()
        if self._git("rev-parse", "--is-shallow-repository").strip() == b"true":
            raise ValueError(f"{self._repo} is shallow. Fetch the complete history before running the pilot.")
        resolved = self._run("rev-parse", "--verify", "--end-of-options", f"{revision}^{{commit}}")
        if resolved.returncode:
            raise ValueError(f"Commit or ref {revision!r} is unavailable in {self._repo}.")
        self.revision = resolved.stdout.decode("ascii").strip()
        self._driller = Git(str(self._repo))
        self._index_python_files(self.python_paths())

    # Command options, repository selection and analysis orchestration.

    @staticmethod
    def parse_arguments() -> tuple[argparse.ArgumentParser, argparse.Namespace]:
        """Read the command-line options and validate the optional sample size."""
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument(
            "--repo", action="append", metavar="FOLDER",
            help="Select a data/ folder without the menu. Repeat to compare repositories.",
        )
        parser.add_argument(
            "--revision", metavar="REF",
            help="Override the snapshot commit when selecting one repository.",
        )
        parser.add_argument(
            "--top", type=int, metavar="N",
            help="Analyze only the N most frequently changed test paths for a pilot sample.",
        )
        args = parser.parse_args()
        if args.top is not None and args.top < 1:
            parser.error("--top must be a positive number.")
        return parser, args

    @classmethod
    def select_sources(
        cls, parser: argparse.ArgumentParser, args: argparse.Namespace,
    ) -> list[RQ1Analysis.Source]:
        """Resolve repository flags or prompt for a local clone."""
        data = cls.ROOT / "data"
        if not data.is_dir():
            parser.error(f"Data directory not found: {data}")
        sources = cls._discover_sources(data)
        if not sources:
            parser.error(f"No repository folders found under {data}")
        if args.repo:
            names = list(dict.fromkeys(args.repo))
            unknown = [name for name in names if name not in sources]
            if unknown:
                parser.error(f"Unknown data folder(s): {', '.join(unknown)}. Available: {', '.join(sources)}")
            selected = [sources[name] for name in names]
            for source in selected:
                if source.repository is None:
                    parser.error(f"{source.folder.name}: {source.message}")
        else:
            source = cls._choose_source(sources)
            if source is None:
                return []
            selected = [source]

        if args.revision and len(selected) != 1:
            parser.error("--revision can only be used with one repository.")
        return selected

    @staticmethod
    def _is_repository(path: Path) -> bool:
        """Recognize a working copy, worktree, or bare Git clone."""
        return (path / ".git").exists() or (
            (path / "HEAD").is_file() and (path / "objects").is_dir()
        )


    @classmethod
    def _discover_sources(cls, data: Path) -> dict[str, RQ1Analysis.Source]:
        """Identify available repositories and explain incomplete folders."""
        sources = {}
        for folder in sorted(data.iterdir()):
            if folder.name.startswith(".") or not folder.is_dir():
                continue
            preferred = folder / "upstream.git"
            if cls._is_repository(preferred):
                sources[folder.name] = cls.Source(folder, preferred, "")
                continue
            if cls._is_repository(folder):
                sources[folder.name] = cls.Source(folder, folder, "")
                continue

            clones = [child for child in folder.iterdir() if child.is_dir() and cls._is_repository(child)]
            if len(clones) == 1:
                sources[folder.name] = cls.Source(folder, clones[0], "")
            elif clones:
                sources[folder.name] = cls.Source(
                    folder,
                    None,
                    "Multiple Git clones found. Name the intended bare clone upstream.git.",
                )
            else:
                sources[folder.name] = cls.Source(
                    folder,
                    None,
                    "No Git clone found. Clone the upstream repository into this folder first.",
                )
        return sources


    @staticmethod
    def _choose_source(sources: dict[str, RQ1Analysis.Source]) -> RQ1Analysis.Source | None:
        """Keep polling the menu until the user selects a clone or exits."""
        options = list(sources.values())
        while True:
            print("\nSelect a repository from data/:")
            for index, source in enumerate(options, start=1):
                status = "ready" if source.repository else source.message
                print(f"  {index}. {source.folder.name} ({status})")
            print("  0. Exit")
            try:
                selection = input("Repository number: ").strip()
            except EOFError:
                print()
                return None

            if selection == "0":
                return None
            if not selection.isascii() or not selection.isdecimal() or len(selection) > 6:
                print("Enter one of the displayed numbers.")
                continue

            index = int(selection) - 1
            if not 0 <= index < len(options):
                print("Enter one of the displayed numbers.")
                continue

            source = options[index]
            if source.repository is not None:
                return source
            print(f"{source.folder.name}: {source.message}")

    @classmethod
    def analyze_sources(
        cls, sources: list[RQ1Analysis.Source], revision: str | None, limit: int | None,
    ) -> tuple[dict[str, str], list[ReportRow]]:
        """Run the selected repositories and keep their report order stable."""
        analyze_source = partial(cls._analyze_source, revision=revision, limit=limit)
        snapshots = {}
        rows = []
        # Isolate Git and PyDriller state in one instance per repository.
        with ThreadPoolExecutor(max_workers=min(len(sources), 2)) as executor:
            for source, (snapshot, repo_rows) in zip(sources, executor.map(analyze_source, sources), strict=True):
                snapshots[source.folder.name] = snapshot
                rows.extend(repo_rows)
        return snapshots, rows

    @classmethod
    def _analyze_source(
        cls, source: RQ1Analysis.Source, revision: str | None, limit: int | None,
    ) -> tuple[str, list[ReportRow]]:
        """Apply the configured revision and run one repository analysis."""
        name = source.folder.name
        if source.repository is None:
            raise ValueError(f"{name}: {source.message}")
        snapshot = revision or cls.PINNED_TIPS.get(name, "HEAD")
        analysis = cls(name, source.repository, snapshot)
        return analysis.revision, analysis.analyze(limit)

    @classmethod
    def output_directory(cls, sources: list[RQ1Analysis.Source], limit: int | None) -> Path:
        """Use separate output folders for full and ranked runs."""
        scope = "rq1-full" if limit is None else f"rq1-top-{limit}"
        return cls.ROOT / "results" / scope / "-and-".join(source.folder.name for source in sources)

    def analyze(self, limit: int | None = None) -> list[ReportRow]:
        """Pair tests, then collect addition and timing evidence for selected matches."""
        name = self.repo_name
        if not self.tests:
            raise ValueError(f"{name}: no Python test files matched the discovery rules at this revision.")

        selected = self.tests
        counts = self.touch_counts(selected)
        if limit is not None:
            selected = sorted(selected, key=lambda path: (-counts[path], path))[:limit]

        # Pair the selected tests before reading any file origins.
        matches = [(test_path, self.match(test_path)) for test_path in selected]
        coverage = Counter(match.status for _, match in matches)
        print(
            f"{name}: paired {coverage['Matched']:,} of {len(matches):,} tests at {self.revision[:12]} "
            f"({coverage['Unmatched']:,} unmatched, {coverage['Ambiguous']:,} ambiguous).",
            flush=True,
        )

        # Keep a report row for every test, including unmatched and ambiguous tests.
        traced = 0
        rows = []
        for test_path, match in matches:
            row = {
                "repo": name,
                "test_path": test_path,
                "name_key": match.name_key,
                "history_commits": counts[test_path],
                "match_status": match.status,
                "match_rule": match.rule,
                "module_path": match.module_path or "",
                "candidates": "; ".join(match.candidates),
                "test_add_commit": "",
                "module_add_commit": "",
                "test_renames": "",
                "module_renames": "",
                "timing": "",
                "history_note": "",
            }
            # Trace both additions once the test has a selected module.
            if match.module_path:
                test = self.origin(test_path)
                module = self.origin(match.module_path)
                row.update(
                    test_add_commit=test.commit or "",
                    module_add_commit=module.commit or "",
                    test_renames=test.rename_count,
                    module_renames=module.rename_count,
                    timing=(
                        self.timing(test.commit, module.commit)
                        if test.commit and module.commit
                        else "History unresolved"
                    ),
                    history_note=f"Test: {test.reason} Module: {module.reason}",
                )
                traced += 1
                if traced == 1 or traced % 25 == 0 or traced == coverage["Matched"]:
                    print(f"{name}: traced {traced:,}/{coverage['Matched']:,} matched pairs.", flush=True)
            rows.append(row)
        return rows

    # Python test discovery and test-to-module matching.

    def _index_python_files(self, paths: list[str]) -> None:
        """Index eligible tests and production module names from the snapshot."""
        self.tests: list[str] = []
        self._test_stems: dict[str, str] = {}
        self._modules: dict[str, list[str]] = defaultdict(list)
        self._modules_by_path_key: dict[str, list[str]] = defaultdict(list)

        for name in sorted(set(paths)):
            path = PurePosixPath(name)
            if path.suffix != ".py" or self.EXCLUDED_DIRECTORIES.intersection(path.parts[:-1]):
                continue
            stem = self._test_stem(path)
            if stem:
                self.tests.append(name)
                self._test_stems[name] = stem
            elif self._is_module(path):
                self._modules[path.stem].append(name)
                for key in self._path_keys(path):
                    self._modules_by_path_key[key].append(name)

    def _path_keys(self, path: PurePosixPath) -> Iterator[str]:
        """Generate name-as-path keys from the real module path components."""
        if self.repo_name == "apache-airflow":
            path = path.relative_to(self.AIRFLOW_MODULE_ROOT)
        elif self.repo_name == "apache-beam":
            path = path.relative_to(self.BEAM_ROOT)

        # Build aliases from real path components so each component keeps its underscores.
        parts = path.with_suffix("").parts
        for start in range(len(parts) - 1):
            yield "_".join(parts[start:])

    def _test_stem(self, path: PurePosixPath) -> str | None:
        """Normalize eligible test names according to the project's conventions."""
        if self.repo_name == "apache-airflow" and not path.is_relative_to(self.AIRFLOW_TEST_ROOT):
            return None
        if self.repo_name == "apache-beam":
            if not path.is_relative_to(self.BEAM_ROOT) or self._is_beam_integration_test(path.stem):
                return None
            # Beam's co-located unit tests use the suffix. Names such as
            # testing/test_pipeline.py belong to the SDK's testing utilities.
            if not path.stem.endswith("_test") and not self.TEST_DIRECTORIES.intersection(
                path.parts[:-1]
            ):
                return None
            return self._test_module_stem(path.stem, suffix_first=True)
        return self._test_module_stem(path.stem)

    def _is_module(self, path: PurePosixPath) -> bool:
        """Check whether a path belongs to the production scope."""
        if self.TEST_DIRECTORIES.intersection(path.parts[:-1]):
            return False
        if self.repo_name == "apache-airflow":
            return path.is_relative_to(self.AIRFLOW_MODULE_ROOT)
        if self.repo_name == "apache-beam":
            return path.is_relative_to(self.BEAM_ROOT) and not path.stem.endswith("_test")
        return True

    def _mirrored_paths(self, test: PurePosixPath, module_name: str) -> set[str]:
        """Map test paths to corresponding production directories."""
        if self.repo_name == "apache-airflow":
            relative = test.relative_to(self.AIRFLOW_TEST_ROOT).with_name(module_name)
            return {str(self.AIRFLOW_MODULE_ROOT / relative)}
        directories = test.parts[:-1]
        if not self.TEST_DIRECTORIES.intersection(directories):
            return set()
        package = PurePosixPath(*(part for part in directories if part not in self.TEST_DIRECTORIES))
        relative = package / module_name
        return {str(relative), str(PurePosixPath("src") / relative)}

    def _match_basename(
        self, test: PurePosixPath, stem: str, rule: str, name_key: str
    ) -> RQ1Analysis.Match | None:
        """Resolve basename candidates using directory evidence when available."""
        module_name = f"{stem}.py"
        candidates = tuple(self._modules.get(stem, ()))
        if not candidates:
            return None

        colocated = str(test.with_name(module_name))
        mirrored_paths = self._mirrored_paths(test, module_name)
        if rule == "drop_last_word":
            aligned_paths = mirrored_paths | {colocated}
            aligned = tuple(path for path in candidates if path in aligned_paths)
            if len(aligned) == 1:
                return self.Match("Matched", rule, aligned[0], candidates, name_key)
            if aligned:
                return self.Match("Ambiguous", rule, None, candidates, name_key)
            return self.Match("Unmatched", "", None, candidates, name_key)

        if colocated in candidates:
            return self.Match("Matched", rule, colocated, candidates, name_key)

        mirrored = tuple(path for path in candidates if path in mirrored_paths)
        if len(mirrored) == 1:
            return self.Match("Matched", rule, mirrored[0], candidates, name_key)
        if len(candidates) == 1:
            return self.Match("Matched", rule, candidates[0], candidates, name_key)
        return self.Match("Ambiguous", rule, None, candidates, name_key)

    def match(self, test_path: str) -> RQ1Analysis.Match:
        """Try the three pairing rules in priority order."""
        name_key = self._test_stems.get(test_path)
        if name_key is None:
            raise ValueError(f"Path is outside the selected test scope: {test_path}")

        test = PurePosixPath(test_path)
        exact = self._match_basename(test, name_key, "same_name", name_key)
        if exact is not None:
            return exact

        path_matches = tuple(self._modules_by_path_key.get(name_key, ()))
        if len(path_matches) == 1:
            return self.Match("Matched", "name_as_path", path_matches[0], path_matches, name_key)
        if path_matches:
            return self.Match("Ambiguous", "name_as_path", None, path_matches, name_key)

        shortened, separator, suffix = name_key.rpartition("_")
        if shortened and separator and suffix:
            fallback = self._match_basename(test, shortened, "drop_last_word", name_key)
            if fallback is not None:
                return fallback
        return self.Match("Unmatched", "", None, (), name_key)

    @staticmethod
    def _test_module_stem(stem: str, *, suffix_first: bool = False) -> str | None:
        """Strip one test marker, retaining names such as Beam's test_pipeline."""
        prefix = stem.removeprefix("test_") if stem.startswith("test_") else None
        suffix = stem.removesuffix("_test") if stem.endswith("_test") else None
        return (suffix or prefix) if suffix_first else (prefix or suffix)


    @staticmethod
    def _is_beam_integration_test(stem: str) -> bool:
        """Recognize explicit Beam integration-test name patterns."""
        return stem in {"it_test", "integration_test"} or stem.endswith(
            ("_it_test", "_integration_test")
        )

    # Git history inspection and commit-order classification.

    def _run(self, *args: str) -> subprocess.CompletedProcess[bytes]:
        # These commands only need the commit graph and tree metadata.
        """Run Git with local metadata only."""
        return subprocess.run(
            ["git", "--literal-pathspecs", "-C", str(self._repo), *args],
            env={**os.environ, "GIT_NO_LAZY_FETCH": "1"},
            capture_output=True,
        )

    def _git(self, *args: str) -> bytes:
        """Return Git output or raise its diagnostic."""
        result = self._run(*args)
        if result.returncode:
            raise RuntimeError(result.stderr.decode(errors="replace").strip())
        return result.stdout

    def python_paths(self) -> list[str]:
        """List regular Python files in the pinned tree."""
        paths = []
        for entry in self._git("ls-tree", "-rz", self.revision).split(b"\0"):
            header, _, path = entry.partition(b"\t")
            if header.startswith((b"100644 blob ", b"100755 blob ")) and path.endswith(b".py"):
                paths.append(os.fsdecode(path))
        return sorted(paths)

    def touch_counts(self, paths: list[str]) -> dict[str, int]:
        """Count non-merge commits changing each exact current pathname."""
        if not paths:
            return {}
        encoded = {os.fsencode(path) for path in paths}
        log = self._git(
            "log", "--no-merges", "--no-renames", "--name-only", "-z", "--format=format:",
            self.revision,
        )
        counts = Counter(entry for entry in log.split(b"\0") if entry in encoded)
        return {path: counts[os.fsencode(path)] for path in paths}

    @cached_property
    def _addition_index(self) -> dict[bytes, list[tuple[str, tuple[str, ...]]]]:
        """Index path additions across the full pinned history with one Git walk."""
        log = self._git(
            "log", "--full-history", "--diff-merges=combined", "--no-renames",
            "--diff-filter=A", "--raw", "-z", "--format=%x00%x00%H%x00%P", self.revision,
        )
        index = defaultdict(list)
        # The format places two NULs before each commit SHA and its parent list.
        headers = list(re.finditer(rb"\0\0([0-9a-f]{40,64})\0([0-9a-f ]*)\0", log))
        for offset, header in enumerate(headers):
            commit, parents = header.groups()
            end = headers[offset + 1].start() if offset + 1 < len(headers) else len(log)
            changes = log[header.end():end]
            addition = (commit.decode("ascii"), tuple(parents.decode("ascii").split()))
            fields = changes.lstrip(b"\0\n").split(b"\0")
            for metadata, path in zip(fields[::2], fields[1::2]):
                # Combined diffs give one status per parent. Keep a merge
                # addition only when the path was absent from every parent.
                status = metadata.rpartition(b" ")[2]
                if status and not status.strip(b"A"):
                    index[path].append(addition)
        return index

    def _additions(self, revision: str, path: str) -> list[tuple[str, tuple[str, ...]]]:
        """Look up additions that are reachable from the current lineage tip."""
        additions = self._addition_index.get(os.fsencode(path), [])
        if revision == self.revision:
            return additions
        # A rename can take us behind one parent of a merge. Keep only the
        # additions reachable from that older parent.
        return [addition for addition in additions if self._is_ancestor(addition[0], revision)]

    @cache
    def _diff_without_renames(self, commit_hash: str, parent_hash: str | None):
        """Read the raw path changes for an addition candidate."""
        commit = self._driller.repo.commit(commit_hash)
        if parent_hash is None:
            return commit.diff(NULL_TREE, create_patch=False, no_renames=True)
        parent = self._driller.repo.commit(parent_hash)
        return parent.diff(commit, create_patch=False, no_renames=True)

    def _detect_rename(
        self, path: str, commit_hash: str, parent_hash: str, candidates: list[str], similarity: str,
    ) -> str | None:
        """Ask Git and PyDriller to verify a plausible predecessor."""
        parent = self._driller.repo.commit(parent_hash)
        commit = self._driller.repo.commit(commit_hash)
        with self._driller.repo.git.custom_environment(GIT_LITERAL_PATHSPECS="1"):
            changes = parent.diff(
                commit, paths=[path, *candidates], create_patch=False, find_renames=similarity,
            )
        for change in changes:
            modification = ModifiedFile(change)
            if modification.new_path == path and modification.change_type == ModificationType.RENAME:
                return modification.old_path
        return None

    def _introduction(
        self, path: str, commit_hash: str, parent_hash: str | None,
    ) -> tuple[str | None, str | None]:
        """Return the predecessor path or a reason the addition could not be resolved."""
        changes = self._diff_without_renames(commit_hash, parent_hash)
        addition = next(
            (change for change in changes if change.b_path == path and change.new_file), None,
        )
        if addition is None or ModifiedFile(addition).change_type != ModificationType.ADD:
            return None, "PyDriller could not verify the candidate addition."
        if parent_hash is None:
            return None, None

        deletions = [change for change in changes if change.deleted_file]
        exact = [change.a_path for change in deletions if change.a_blob.binsha == addition.b_blob.binsha]
        if len(exact) > 1:
            return None, "Several deleted paths have identical content to the added file."
        if exact:
            previous = self._detect_rename(path, commit_hash, parent_hash, exact, "100%")
            if previous:
                return previous, None
            return None, "PyDriller could not verify the identical-content rename."

        python_deletions = [change.a_path for change in deletions if change.a_path.endswith(".py")]
        basename = PurePosixPath(path).name
        same_name = [candidate for candidate in python_deletions if PurePosixPath(candidate).name == basename]
        # Similarity matching needs blob contents. Restrict broad rewrites to
        # plausible same-name sources and report an unresolved case otherwise.
        candidates = python_deletions if len(python_deletions) <= 32 else same_name
        if python_deletions and not candidates:
            return None, "A bulk change left too many possible predecessor paths."
        if candidates:
            previous = self._detect_rename(path, commit_hash, parent_hash, candidates, "50%")
            if previous:
                return previous, None
            if same_name:
                return None, "A same-name deletion could not be verified as a rename."
        return None, None

    @cache
    def origin(self, path: str) -> RQ1Analysis.Origin:
        """Trace verified renames back to the first identifiable file addition."""
        revision = self.revision
        renames = 0
        try:
            while True:
                additions = self._additions(revision, path)
                if len(additions) != 1:
                    return self.Origin(None, f"Found {len(additions)} possible additions for {path}.", renames)

                commit_hash, parents = additions[0]
                if len(parents) > 1:
                    return self.Origin(None, "The path was introduced by a merge commit.", renames)

                parent = next(iter(parents), None)
                previous, unresolved = self._introduction(path, commit_hash, parent)
                if unresolved:
                    return self.Origin(None, unresolved, renames)
                if not previous:
                    return self.Origin(commit_hash, "PyDriller verified the addition.", renames)
                revision, path = parent, previous
                renames += 1
        except GitCommandError:
            return self.Origin(None, "Git could not read the data needed to verify this path's history.", renames)

    @cache
    def _is_ancestor(self, earlier: str, later: str) -> bool:
        """Check reachability in the commit graph."""
        result = self._run("merge-base", "--is-ancestor", earlier, later)
        if result.returncode not in (0, 1):
            raise RuntimeError(result.stderr.decode(errors="replace").strip())
        return result.returncode == 0

    def timing(self, test_commit: str, module_commit: str) -> str:
        """Classify the relative order of two known addition commits."""
        if test_commit == module_commit:
            return "Same"
        if self._is_ancestor(test_commit, module_commit):
            return "Before"
        if self._is_ancestor(module_commit, test_commit):
            return "After"
        return "Unclear"

    # CSV, Markdown and Seaborn report generation.

    @staticmethod
    def _fraction(count: int, total: int) -> str:
        """Format a count with its denominator and percentage."""
        if total == 0:
            return "0/0 (unavailable)"
        return f"{count}/{total} ({count / total:.1%})"


    @staticmethod
    def _table_row(*cells: str) -> str:
        """Format one Markdown table row and escape literal pipe characters."""
        return "| " + " | ".join(cell.replace("|", r"\|") for cell in cells) + " |"


    @classmethod
    def _write_summary(cls, path: Path, summaries: list[RQ1Analysis.RepositorySummary], limit: int | None) -> None:
        """Explain coverage, pairing rules and timing with their denominators."""
        if limit is None:
            selection = "The analysis includes every eligible Python test file at each pinned snapshot."
        else:
            selection = (
                f"The analysis includes up to {limit} eligible Python test files per repository. "
                "It ranks files by the number of non-merge commits that changed their current pathname."
            )

        lines = [
            "# RQ1 analysis summary",
            "",
            selection,
            "",
            "## Snapshots",
            "",
            "| Repository | Pinned snapshot |",
            "| --- | --- |",
            *[cls._table_row(summary.repo, f"`{summary.snapshot}`") for summary in summaries],
            "",
            "## Pairing coverage",
            "",
            "Each pairing status uses the number of selected test files as its denominator. "
            "The unresolved history column uses the number of matched test files.",
            "",
            "| Repository | Selected tests | Matched | Unmatched | Ambiguous | Matched with unresolved history |",
            "| --- | ---: | ---: | ---: | ---: | ---: |",
        ]
        for summary in summaries:
            lines.append(
                cls._table_row(
                    summary.repo,
                    str(summary.selected),
                    *[cls._fraction(summary.matches[status], summary.selected) for status in cls.MATCH_STATUSES],
                    cls._fraction(summary.timing["History unresolved"], summary.matches["Matched"]),
                )
            )

        lines += [
            "",
            "## Pairing rule counts",
            "",
            "Each test contributes one count. A successful pair is counted under its chosen rule. "
            "Unmatched and ambiguous tests are counted under their own statuses.",
            "",
            "The CSV's `name_key` is the test filename after removing `test_` or `_test` and the `.py` extension. "
            "These rules infer links from names and paths. Review source evidence, especially for `drop_last_word` matches.",
            "",
            "- `same_name` looks for a module with the normalized filename.",
            "- `name_as_path` uses underscores in the normalized name to match an actual module path.",
            "- `drop_last_word` tries the name after removing its final underscore-separated word in a corresponding directory.",
            "",
            "| Repository | same_name | name_as_path | drop_last_word | Unmatched | Ambiguous |",
            "| --- | ---: | ---: | ---: | ---: | ---: |",
        ]
        for summary in summaries:
            lines.append(
                cls._table_row(
                    summary.repo,
                    *[str(summary.rules[category]) for category in cls.PAIRING_CATEGORIES],
                )
            )

        lines += [
            "",
            "## Relative timing",
            "",
            "Each percentage uses the matched pairs with two confirmed addition commits. "
            "Unclear means the two commits are on incomparable lines of ancestry.",
            "",
            "| Repository | Known origins | Before | Same | After | Unclear |",
            "| --- | ---: | ---: | ---: | ---: | ---: |",
        ]
        for summary in summaries:
            lines.append(
                cls._table_row(
                    summary.repo,
                    str(summary.known_origins),
                    *[cls._fraction(summary.timing[status], summary.known_origins) for status in cls.TIMING_STATUSES],
                )
            )

        lines += [
            "",
            "The [pairing CSV](links.csv) records each test's normalized name, candidates and outcome. "
            "The [pairing chart](pairing.png) shows counts for all selected tests.",
            "",
            "The [per-file CSV](pairs.csv) adds the two commit hashes and reasons for unresolved history. "
            "The [timing chart](timing.png) uses the same denominators as the relative timing table.",
            "",
        ]
        path.write_text("\n".join(lines), encoding="utf-8")


    @classmethod
    def _write_timing_chart(cls, path: Path, summaries: list[RQ1Analysis.RepositorySummary]) -> None:
        """Plot timing percentages for matched pairs with known origins."""
        import matplotlib.pyplot as plt
        import seaborn as sns
        from matplotlib.ticker import PercentFormatter

        plotted = [summary for summary in summaries if summary.known_origins]
        missing = [summary.repo for summary in summaries if not summary.known_origins]

        with sns.axes_style("whitegrid"):
            figure, axis = plt.subplots(figsize=(9, 5), layout="constrained")
            try:
                axis.set_title("Relative timing of test and production file additions")
                if plotted:
                    data = {"timing": [], "percentage": [], "repo": []}
                    for summary in plotted:
                        for status in cls.TIMING_STATUSES:
                            data["timing"].append(status)
                            data["percentage"].append(100 * summary.timing[status] / summary.known_origins)
                            data["repo"].append(summary.repo)
                    sns.barplot(
                        data=data,
                        x="timing",
                        y="percentage",
                        hue="repo",
                        order=cls.TIMING_STATUSES,
                        hue_order=[summary.repo for summary in plotted],
                        palette="colorblind",
                        errorbar=None,
                        ax=axis,
                    )
                    for bars, summary in zip(axis.containers, plotted, strict=True):
                        axis.bar_label(
                            bars,
                            labels=[
                                f"{summary.timing[status]}/{summary.known_origins}"
                                for status in cls.TIMING_STATUSES
                            ],
                            padding=3,
                        )
                    axis.yaxis.set_major_formatter(PercentFormatter())
                    axis.set_ylim(0, 112)
                    axis.set_yticks(range(0, 101, 20))
                    axis.set_ylabel("Share of matched pairs with known origins")
                    axis.set_xlabel("Timing category")
                    axis.legend(title="Repository", loc="upper left", bbox_to_anchor=(1.01, 1))
                    if missing:
                        figure.supxlabel("Timing unavailable for " + ", ".join(missing), fontsize=9)
                else:
                    axis.set_axis_off()
                    axis.text(
                        0.5, 0.5, "No matched pairs with two confirmed addition commits",
                        ha="center", va="center", transform=axis.transAxes,
                    )
                figure.savefig(path, dpi=180)
            finally:
                plt.close(figure)


    @classmethod
    def _write_pairing_chart(cls, path: Path, summaries: list[RQ1Analysis.RepositorySummary]) -> None:
        """Plot test counts by the chosen rule or pairing status."""
        import matplotlib.pyplot as plt
        import seaborn as sns
        from matplotlib.ticker import MaxNLocator

        with sns.axes_style("whitegrid"):
            figure, axis = plt.subplots(figsize=(10, 5), layout="constrained")
            try:
                axis.set_title("Test-to-module pairing by rule")
                if any(summary.selected for summary in summaries):
                    data = {"category": [], "count": [], "repo": []}
                    for summary in summaries:
                        for category in cls.PAIRING_CATEGORIES:
                            data["category"].append(category)
                            data["count"].append(summary.rules[category])
                            data["repo"].append(summary.repo)
                    sns.barplot(
                        data=data,
                        x="category",
                        y="count",
                        hue="repo",
                        order=cls.PAIRING_CATEGORIES,
                        hue_order=[summary.repo for summary in summaries],
                        palette="colorblind",
                        errorbar=None,
                        ax=axis,
                    )
                    for bars, summary in zip(axis.containers, summaries, strict=True):
                        axis.bar_label(
                            bars,
                            labels=[str(summary.rules[category]) for category in cls.PAIRING_CATEGORIES],
                            padding=3,
                        )
                    axis.set_ylim(0, max(1, max(data["count"]) * 1.15))
                    axis.yaxis.set_major_locator(MaxNLocator(integer=True))
                    axis.set_ylabel("Number of test files")
                    axis.set_xlabel("Pairing rule or status")
                    axis.legend(title="Repository", loc="upper left", bbox_to_anchor=(1.01, 1))
                else:
                    axis.set_axis_off()
                    axis.text(
                        0.5, 0.5, "No eligible test files selected",
                        ha="center", va="center", transform=axis.transAxes,
                    )
                figure.savefig(path, dpi=180)
            finally:
                plt.close(figure)


    @staticmethod
    def _write_csv(
        path: Path, fields: tuple[str, ...], rows: list[ReportRow],
    ) -> None:
        """Export the requested columns with consistent newline handling."""
        with path.open("w", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=fields, extrasaction="ignore", lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)


    @classmethod
    def write_reports(
        cls,
        output_dir: Path,
        rows: list[ReportRow],
        snapshots: dict[str, str],
        *,
        limit: int | None = None,
    ) -> None:
        """Export pairing and history evidence, a summary and two charts."""
        import matplotlib

        matplotlib.use("Agg")
        summaries = []
        for repo, snapshot in snapshots.items():
            repo_rows = [row for row in rows if row["repo"] == repo]
            matches = Counter(str(row["match_status"]) for row in repo_rows)
            matched_rows = [row for row in repo_rows if row["match_status"] == "Matched"]
            rules = Counter(str(row["match_rule"]) for row in matched_rows)
            for status in ("Unmatched", "Ambiguous"):
                rules[status] = matches[status]
            timing = Counter(str(row["timing"]) for row in matched_rows)
            known_origins = sum(timing[status] for status in cls.TIMING_STATUSES)
            summaries.append(
                cls.RepositorySummary(repo, snapshot, matches, rules, timing, len(repo_rows), known_origins)
            )

        output_dir.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=output_dir) as directory:
            staging = Path(directory)
            cls._write_csv(staging / "links.csv", cls.LINK_FIELDS, rows)
            cls._write_csv(staging / "pairs.csv", cls.FIELDS, rows)
            cls._write_summary(staging / "SUMMARY.md", summaries, limit)
            cls._write_pairing_chart(staging / "pairing.png", summaries)
            cls._write_timing_chart(staging / "timing.png", summaries)
            for filename in cls.REPORT_FILES:
                (staging / filename).replace(output_dir / filename)


def main() -> int:
    """Run the command as a short sequence of analysis steps."""
    #---------------------------> step1. Read the repository, revision and sample options.
    parser, args = RQ1Analysis.parse_arguments()

    #---------------------------> step2. Select and validate the local Git clones.
    sources = RQ1Analysis.select_sources(parser, args)
    if not sources:
        return 0

    #---------------------------> step3. Pair tests and trace the matched file histories.
    try:
        snapshots, rows = RQ1Analysis.analyze_sources(sources, args.revision, args.top)

        #---------------------------> step4. Write the CSV files, summary and charts.
        output = RQ1Analysis.output_directory(sources, args.top)
        RQ1Analysis.write_reports(output, rows, snapshots, limit=args.top)
    except (ValueError, OSError, RuntimeError, GitCommandError) as error:
        print(f"Analysis failed: {error}", file=sys.stderr)
        return 1

    #---------------------------> step5. Show where the completed reports were saved.
    print(f"Saved {len(rows):,} test-file records and the reports to {output.relative_to(RQ1Analysis.ROOT)}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
