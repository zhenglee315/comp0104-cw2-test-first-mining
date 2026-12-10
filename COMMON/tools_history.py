# ◆—< Pack >—————————————————————————————————◆ Python
from collections import Counter, defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import TypedDict
import os
import re
import subprocess

from .performance_metrics import timed
from .git_remote import fetch_blob_batches, git_object_env, resolve_remote
from .git_object_reader import git_object_reader, invalidate_git_object_reader


class FileHistoryInfo(TypedDict):
    """First identifiable file addition and its commit metadata."""

    sha: str | None
    origin_path: str | None
    author_date: str | None
    commit_files: int | None
    note: str


@dataclass(frozen=True, slots=True)
class _BlobChange:
    path: str
    mode: str
    oid: str

    @property
    def regular(self) -> bool:
        return self.mode in {"100644", "100755"}

    @property
    def identity(self) -> tuple[str, str]:
        return self.mode[:3], self.oid


@dataclass(slots=True)
class _CommitInfo:
    parents: tuple[str, ...]
    author_date: str
    added: tuple[_BlobChange, ...]
    deleted: tuple[_BlobChange, ...]
    commit_files: int


@dataclass(slots=True)
class _Lineage:
    path: str
    tip: str
    exact_renames: int = 0
    similarity_renames: int = 0
    bounded_renames: int = 0
    reused_paths: int = 0


@dataclass(slots=True)
class _RenameCheck:
    lineage: _Lineage
    sha: str
    parent: str
    addition: _BlobChange
    candidates: tuple[_BlobChange, ...]
    restricted: bool


# ■—< CLS >———————————————————————————————————————————————————————————————————■ Git File History
class GitFileHistory:
    """Trace additions of files at a pinned Git snapshot without reading unrelated blobs."""

    _ANCESTRY_QUERIES_BEFORE_INDEX = 16

    def __init__(
        self, repo_path: str | Path, revision: str, *,
        rename_similarity: int = 50, max_rename_candidates: int = 32, remote: str | None = None,
        allow_fetch: bool = True, lower_bound: str | None = None,
    ):
        """
            Initialize the history tracer at an immutable commit SHA.

            :param repo_path: Local Git repository (bare or working copy).
            :param revision: Git commit, branch or tag to resolve.
            :param remote: Configured remote for missing blobs. Defaults to a configured promisor.
            :param allow_fetch: Download missing history blobs when True; otherwise retain incomplete evidence.
            :param lower_bound: Optional verified ancestor; trace only introductions in its excluded-
                ancestry range. All external parent boundaries must belong to its history; a lineage
                already present at any such boundary remains unresolved. Used for short squash PRs.
            :param rename_similarity: Git similarity threshold for edited renames.
            :param max_rename_candidates: Maximum number of deleted paths to compare.
            :raises ValueError: If the history is shallow or the settings are invalid.
        """
        if not 1 <= rename_similarity <= 100 or max_rename_candidates < 1:
            raise ValueError("Invalid rename similarity or candidate limit.")
        self.repo_path = str(Path(repo_path).resolve())
        self.allow_fetch = allow_fetch
        self._object_remote = resolve_remote(self.repo_path, remote) if remote is not None else None
        self.rename_similarity = rename_similarity
        self.max_rename_candidates = max_rename_candidates
        if self._git("rev-parse", "--is-shallow-repository").strip() == b"true":
            raise ValueError("A complete Git history is required; the repository is shallow.")
        self.revision = self._git(
            "rev-parse", "--verify", "--end-of-options", f"{revision}^{{commit}}"
        ).strip().decode("ascii")
        self._additions: dict[str, list[tuple[str, _BlobChange]]] | None = None
        self._commits: dict[str, _CommitInfo] = {}
        self._topology: list[tuple[str, tuple[str, ...]]] = []
        self._position: dict[str, int] = {}
        self._path_breaks: dict[str, dict[str, tuple[str, ...] | None]] = {}
        self._type_restorations: set[str] = set()
        self._current_paths: set[str] | None = None
        self._linear_parents: dict[str, str] = {}
        self._latest_path_boundary: dict[str, str] = {}
        self._traced: dict[str, dict[str, FileHistoryInfo]] = {}
        self._ancestry: dict[tuple[str, str], bool] = {}
        self._first_parent_rank: dict[str, int] | None = None
        self._unavailable: set[str] = set()
        self._paths_by_basename: dict[str, list[str]] | None = None
        self.lower_bound = (self._git("rev-parse", "--verify", "--end-of-options", f"{lower_bound}^{{commit}}")
                            .strip().decode("ascii") if lower_bound is not None else None)
        if self.lower_bound is not None and (self.lower_bound == self.revision or
                                              not self._is_ancestor(self.lower_bound, self.revision)):
            raise ValueError("A bounded history needs a distinct ancestor as its lower bound.")
        self._boundary_presence: dict[str, bool] = {}
        self._boundaries: tuple[str, ...] = ()

    # ■—< FUNC >----------------------------------------------------------■ Git Control
    @timed("history_git_command")
    def _run(self, *args: str, input: bytes | None = None) -> subprocess.CompletedProcess[bytes]:
        """Keep all metadata operations local unless an explicit object fetch is requested."""
        return subprocess.run(
            ["git", "--literal-pathspecs", "-C", self.repo_path, *args],
            input=input, capture_output=True, env=git_object_env(self.allow_fetch),
        )

    def _git(self, *args: str, input: bytes | None = None) -> bytes:
        result = self._run(*args, input=input)
        if result.returncode:
            raise RuntimeError(result.stderr.decode("utf-8", errors="replace").strip())
        return result.stdout

    def _is_ancestor(self, earlier: str, later: str) -> bool:
        if earlier == later:
            return True
        key = (earlier, later)
        if key in self._ancestry:
            return self._ancestry[key]
        if self._first_parent_rank is None and len(self._ancestry) >= self._ANCESTRY_QUERIES_BEFORE_INDEX:
            mainline = self._run("rev-list", "--first-parent", self.revision)
            commits = mainline.stdout.splitlines() if mainline.returncode == 0 else ()
            self._first_parent_rank = {sha.decode("ascii"): rank for rank, sha in enumerate(commits)}
        # Positions prove ancestry only when both commits lie on this same chain.
        ranks = self._first_parent_rank
        if ranks and earlier in ranks and later in ranks:
            return ranks[earlier] > ranks[later]
        result = self._run("merge-base", "--is-ancestor", earlier, later)
        if result.returncode not in (0, 1):
            raise RuntimeError("Git could not determine the candidate commit's ancestry.")
        self._ancestry[key] = result.returncode == 0
        return self._ancestry[key]

    def compare_additions(self, test_sha: str, module_sha: str) -> str:
        """Order two known file additions in the Git commit graph, from the test's perspective."""
        if test_sha == module_sha:
            return "Same"
        if self._is_ancestor(test_sha, module_sha):
            return "Before"
        if self._is_ancestor(module_sha, test_sha):
            return "After"
        return "Unclear"

    def presence_before(self, path: str, known_origin: str) -> str | None:
        """Return the parent witnessing this snapshot file's presence before a known origin.

        The file must be regular at the pin and continuously present at this path
        from that parent to the pin. Only a single-parent chain proves continuity
        here. The witness establishes a bound, never an exact addition SHA.
        """
        self._build_index()
        parent = self._linear_parents.get(known_origin)
        if parent is None or path not in self._current_paths:
            return None
        boundary = self._latest_path_boundary.get(path)
        if boundary is not None and self._position[boundary] >= self._position[known_origin]:
            return None
        return parent

    # ■—< FUNC >----------------------------------------------------------■ History Index
    @staticmethod
    def _raw_fields(data: bytes) -> Iterable[tuple[bytes, bytes]]:
        """Read NUL-delimited raw metadata/path pairs (no rename detection)."""
        fields = data.lstrip(b"\0\n").split(b"\0")
        for metadata, path in zip(fields[::2], fields[1::2]):
            if metadata.startswith(b":"):
                yield metadata, path

    @staticmethod
    def _commit_file_count(
        raw_count: int, additions: Sequence[_BlobChange], deletions: Sequence[_BlobChange]
    ) -> int:
        """
            Count changed path entries, treating a uniquely paired identical-content
            deletion/addition as one file. Edited renames count as two path entries.
            No historical blob contents are required for this count.
        """
        added = Counter(change.identity for change in additions)
        deleted = Counter(change.identity for change in deletions)
        return raw_count - sum(1 for key, count in added.items() if count == 1 and deleted[key] == 1)

    @timed("history_index")
    def _build_index(self) -> None:
        """Index all additions and relevant commit metadata in one raw Git history walk."""
        if self._additions is not None:
            return
        raw = self._git(
            "log", "--topo-order", "--full-history", "--diff-merges=combined", "--no-renames", "--no-abbrev",
            "--raw", "-z", "--format=%x00%x00%H%x00%P%x00%as%x00", self.revision,
            *(("^" + self.lower_bound,) if self.lower_bound else ()),
        )
        headers = list(re.finditer(rb"\0\0([0-9a-f]{40,64})\0([0-9a-f ]*)\0(\d{4}-\d{2}-\d{2})\0", raw))
        if not headers:
            raise RuntimeError("Git history returned no commit metadata.")
        additions: dict[str, list[tuple[str, _BlobChange]]] = defaultdict(list)
        path_breaks = defaultdict(dict)
        linear_tip = self.revision
        for offset, header in enumerate(headers):
            raw_sha, raw_parents, raw_date = header.groups()
            sha = raw_sha.decode("ascii")
            parents = tuple(raw_parents.decode("ascii").split())
            on_linear_suffix = sha == linear_tip and len(parents) == 1
            if on_linear_suffix:
                self._linear_parents[sha] = linear_tip = parents[0]
            self._topology.append((sha, parents))
            end = headers[offset + 1].start() if offset + 1 < len(headers) else len(raw)
            added: list[_BlobChange] = []
            deleted: list[_BlobChange] = []
            count = 0
            for metadata, raw_path in self._raw_fields(raw[header.end():end]):
                values = metadata.lstrip(b":").split()
                status = values[-1]
                count += 1
                path = os.fsdecode(raw_path)
                if on_linear_suffix and status in {b"A", b"D", b"T"}:
                    # Topological log order runs from the pinned child to its parents.
                    self._latest_path_boundary.setdefault(path, sha)
                if status and not status.strip(b"A"):
                    # A combined merge diff is an addition only if every parent lacks the path.
                    n = len(parents) if len(parents) > 1 else 1
                    change = _BlobChange(path, values[n].decode("ascii"), values[2 * n + 1].decode("ascii"))
                    added.append(change)
                    additions[path].append((sha, change))
                elif status and not status.strip(b"D"):
                    n = max(1, len(parents))
                    path_breaks[path][sha] = tuple(values[n + 1 + i].decode("ascii") for i in range(n)
                                                   if values[i].startswith(b"100"))
                    if len(parents) < 2:
                        deleted.append(_BlobChange(path, values[0].decode("ascii"), values[2].decode("ascii")))
                elif len(parents) < 2 and status == b"T":
                    # A symlink or submodule breaks continuous regular-file history.
                    path_breaks[path][sha] = None if values[1].startswith(b"100") else (values[2].decode("ascii"),)
                    if values[1].startswith(b"100"):
                        self._type_restorations.add(path)
            if added:
                self._commits[sha] = _CommitInfo(
                    parents, raw_date.decode("ascii"), tuple(added), tuple(deleted),
                    self._commit_file_count(count, added, deleted),
                )
        self._topology.reverse()  # Parent commits now precede their children.
        self._position = {sha: i for i, (sha, _) in enumerate(self._topology)}
        if self.lower_bound:
            # The PR may have forked earlier and merged a newer base into its
            # own branch. Every excluded parent must be a proven ancestor of
            # the base; otherwise the range might contain disconnected history.
            boundaries = {parent for _, parents in self._topology for parent in parents
                          if parent not in self._position}
            if (any(not parents for _, parents in self._topology) or not boundaries or
                    any(not self._is_ancestor(parent, self.lower_bound) for parent in boundaries)):
                raise RuntimeError("The PR range has a disconnected or unverified parent boundary.")
            self._boundaries = tuple(sorted(boundaries | {self.lower_bound}))
            # A short PR usually needs only a few paths, not a complete copy of
            # the main repository's file inventory for each candidate PR.
        else:
            tree = self._git("ls-tree", "-rz", "--full-tree", self.revision)
            self._current_paths = {
                os.fsdecode(entry.split(b"\t", 1)[1]) for entry in tree.split(b"\0")
                if entry.startswith((b"100644 blob ", b"100755 blob "))
            }
        self._additions = dict(additions)
        self._path_breaks = {p: events for p, events in path_breaks.items()
                             if len(additions.get(p, ())) > 1 or p in self._type_restorations}

    def _merge_parents(self, path: str, merges: dict[str, dict[str, str | None]]) -> dict[str, list[str]]:
        """Compare every competing merge to each actual parent in one tree-only Git call."""
        edges = [(sha, parent) for sha, parents in merges.items() for parent in parents]
        requests = "".join(f"#{i}\n{sha} {parent}\n" for i, (sha, parent) in enumerate(edges))
        raw = self._git("diff-tree", "--stdin", "--no-commit-id", "--no-renames", "--raw",
                        "-r", "-z", "--no-abbrev", "--", path, input=requests.encode("ascii"))
        wanted = os.fsencode(path)
        changes = defaultdict(dict)
        pos = 0
        while pos < len(raw):
            if raw[pos:pos + 1] == b"#":  # diff-tree echoes our per-comparison marker.
                end = raw.index(b"\n", pos)
                sha, parent = edges[int(raw[pos + 1:end])]
                pos = end + 1
            else:
                end = raw.index(b"\0", pos)
                old_mode, new_mode, old, new, _ = raw[pos + 1:end].split()
                next_pos = raw.index(b"\0", end + 1)
                if raw[end + 1:next_pos] == wanted:
                    changes[sha][parent] = (old if old_mode.startswith(b"100") else None,
                                            new if new_mode.startswith(b"100") else None)
                pos = next_pos + 1

        selected = {}
        for sha, changed in changes.items():
            current = next(iter(changed.values()))[1]
            if current is None:
                selected[sha] = []
                continue
            # An omitted diff means this parent supplied an identical tree entry.
            same = [p for p in merges[sha] if p not in changed or changed[p][0] == current]
            selected[sha] = same or [p for p, (previous, _) in changed.items() if previous is not None]
        return selected

    def _live_additions(
        self, path: str, tip: str, candidates: Sequence[tuple[str, _BlobChange]]
    ) -> list[tuple[str, _BlobChange]]:
        """Propagate addition SHAs only along uninterrupted paths to this particular tip."""
        unknown = "type-change"
        events = {sha: unknown if old_oids is None else None
                  for sha, old_oids in self._path_breaks.get(path, {}).items()}
        events.update((sha, sha) for sha, _ in candidates)
        start = min(self._position[sha] for sha, _ in candidates)
        states = {}
        branches = {}
        for sha, parents in self._topology[start:self._position[tip] + 1]:
            if sha in events:
                state = events[sha]
            elif len(parents) < 2:
                state = states.get(parents[0]) if parents else None
            else:
                inputs = {parent: states.get(parent) for parent in parents}
                choices = set(inputs.values()) - {None}
                if len(choices) > 1:
                    # Descendants that inherit this same merge need no further tree comparisons.
                    branches[sha] = inputs
                    state = sha
                else:
                    state = next(iter(choices), None)
            if state:
                states[sha] = state

        # Only expand competing merges that actually reach this tip after any later re-additions.
        required = set()
        pending = [states.get(tip)]
        while pending:
            node = pending.pop()
            if node in branches and node not in required:
                required.add(node)
                pending.extend(branches[node].values())
        merges = {sha: inputs for sha, inputs in branches.items() if sha in required}
        selected = self._merge_parents(path, merges) if merges else {}
        origins = {sha: {sha} for sha, _ in candidates}
        origins.update({None: set(), unknown: {unknown}})
        for sha, inputs in merges.items():
            origins[sha] = set().union(*(origins[inputs[p]] for p in selected.get(sha, inputs)))
        live = origins[states.get(tip)]
        if unknown in live:  # A type change left an unverified regular-file origin.
            return []
        return [(sha, change) for sha, change in candidates if sha in live]

    # ■—< FUNC >----------------------------------------------------------■ Rename Recovery
    def _missing_blobs(self, oids: Sequence[str]) -> set[str]:
        if not oids:
            return set()
        with git_object_reader(self.repo_path) as reader:
            return {oid for oid, kind in zip(oids, reader.check(oids), strict=True) if kind != "blob"}

    def _prefetch(self, oids: Iterable[str]) -> set[str]:
        """Fetch only the missing blobs required by this phase of edited-rename checks."""
        requested = set(oids)
        pending = sorted(requested - self._unavailable)
        if not pending:
            return requested & self._unavailable
        try:
            missing = self._missing_blobs(pending)
            if missing and self.allow_fetch:
                if self._object_remote is None:
                    self._object_remote = resolve_remote(self.repo_path, promisor_only=True)
                if self._object_remote is not None:
                    options = {"timeout": 180, "noninteractive": True} if self.lower_bound else {}
                    try:
                        fetch_blob_batches(self.repo_path, self._object_remote, sorted(missing), check=False, **options)
                    finally:
                        invalidate_git_object_reader(self.repo_path)
                    missing = self._missing_blobs(sorted(missing))
            self._unavailable.update(missing)
        except RuntimeError:
            self._unavailable.update(pending)
        return requested & self._unavailable

    def _detect_rename(
        self, check: _RenameCheck, candidates: Sequence[_BlobChange]
    ) -> tuple[str, int] | None:
        """Ask Git to identify a similarity-based rename among bounded candidate paths."""
        for source, target, score in self._detected_renames(
            check, [check.addition.path, *(item.path for item in candidates)]
        ):
            if target == check.addition.path:
                return source, score
        return None

    def _detected_renames(
        self, check: _RenameCheck, paths: Sequence[str]
    ) -> Iterable[tuple[str, str, int]]:
        raw = self._git(
            "diff-tree", "--no-commit-id", "-r", "--raw", "-z", "--no-abbrev",
            f"-M{self.rename_similarity}%", "-l0", check.parent, check.sha,
            "--", *paths,
        )
        fields = raw.lstrip(b"\0\n").split(b"\0")
        offset = 0
        while offset + 1 < len(fields):
            metadata, raw_path = fields[offset:offset + 2]
            status = metadata.rpartition(b" ")[2]
            offset += 2
            if status.startswith((b"R", b"C")) and offset < len(fields):
                target = os.fsdecode(fields[offset])
                offset += 1
                if status.startswith(b"R"):
                    yield os.fsdecode(raw_path), target, int(status[1:])

    @staticmethod
    def _unresolved(note: str) -> FileHistoryInfo:
        return {"sha": None, "origin_path": None, "author_date": None, "commit_files": None, "note": note}

    def _resolved(self, sha: str, commit: _CommitInfo, lineage: _Lineage) -> FileHistoryInfo:
        if lineage.reused_paths and lineage.path in self._path_breaks:
            addition = next(entry for entry in commit.added if entry.path == lineage.path)
            if any(old_oids and addition.oid in old_oids and self._is_ancestor(deletion, sha)
                   for deletion, old_oids in self._path_breaks[lineage.path].items()):
                return self._unresolved("The reused path restores identical deleted content.")
        note = "Unique addition found."
        if lineage.exact_renames or lineage.similarity_renames:
            note = (f"Unique addition found after tracing {lineage.exact_renames} exact and "
                    f"{lineage.similarity_renames} similarity-based renames.")
        if lineage.bounded_renames:
            note += f" {lineage.bounded_renames} bulk rename checks were restricted to same-name paths."
        if lineage.reused_paths:
            note += " Resolved the current lineage across path reuse."
        return {"sha": sha, "origin_path": lineage.path, "author_date": commit.author_date,
                "commit_files": commit.commit_files, "note": note}

    def _advance(self, lineage: _Lineage) -> FileHistoryInfo | _RenameCheck:
        """Follow exact renames until an addition is resolved or a fuzzy check is needed."""
        assert self._additions is not None
        while True:
            if self.lower_bound:
                if lineage.path not in self._boundary_presence:
                    self._check_boundary_paths([lineage.path])
                if self._boundary_presence[lineage.path]:
                    return self._unresolved("A predecessor path already existed at the PR's verified base or earlier parent boundary.")
            candidates = self._additions.get(lineage.path, [])
            if lineage.tip != self.revision:
                candidates = [(sha, change) for sha, change in candidates if self._is_ancestor(sha, lineage.tip)]
            if len(candidates) > 1 or (candidates and lineage.path in self._type_restorations):
                candidates = self._live_additions(lineage.path, lineage.tip, candidates)
                if not candidates:
                    return self._unresolved("The current regular-file lineage could not be verified across path reuse.")
                lineage.reused_paths += 1
            if len(candidates) != 1:
                return self._unresolved(f"Found {len(candidates)} possible additions for {lineage.path}.")
            sha, addition = candidates[0]
            commit = self._commits[sha]
            if len(commit.parents) > 1:
                return self._unresolved("The path was introduced by a merge commit.")
            if not addition.regular:
                return self._unresolved("The original addition is not a regular file.")
            if not commit.parents:
                return self._resolved(sha, commit, lineage)
            parent = commit.parents[0]
            deletions = [item for item in commit.deleted if item.regular]
            exact = [item for item in deletions if item.identity == addition.identity]
            if exact:
                competing = sum(item.identity == addition.identity for item in commit.added)
                if len(exact) != 1 or competing != 1:
                    return self._unresolved("Several added or deleted paths have identical file content.")
                lineage.path, lineage.tip = exact[0].path, parent
                lineage.exact_renames += 1
                continue

            suffix = PurePosixPath(lineage.path).suffix.lower()
            plausible = [item for item in deletions if PurePosixPath(item.path).suffix.lower() == suffix]
            basename = PurePosixPath(lineage.path).name
            same_name = [item for item in plausible if PurePosixPath(item.path).name == basename]
            restricted = len(plausible) > self.max_rename_candidates
            if restricted:
                plausible = same_name
                if not plausible or len(plausible) > self.max_rename_candidates:
                    return self._unresolved("A bulk change left too many possible predecessor paths.")
            if not plausible:
                return self._resolved(sha, commit, lineage)
            return _RenameCheck(lineage, sha, parent, addition, tuple(plausible), restricted)

    def _competing_additions(
        self, check: _RenameCheck, source: _BlobChange
    ) -> tuple[list[_BlobChange], bool] | None:
        """Find other plausible destinations, or report a bulk ambiguity."""
        peers = [item for item in self._commits[check.sha].added
                 if item.regular and item.path != check.addition.path]
        # Another destination with exactly the source blob beats a fuzzy match.
        if any(item.identity == source.identity for item in peers):
            return None
        suffix = PurePosixPath(source.path).suffix.lower()
        peers = [item for item in peers if PurePosixPath(item.path).suffix.lower() == suffix]
        restricted = len(peers) > self.max_rename_candidates
        if restricted:
            basename = PurePosixPath(source.path).name
            if PurePosixPath(check.addition.path).name != basename:
                return None
            peers = [item for item in peers if PurePosixPath(item.path).name == basename]
            if len(peers) > self.max_rename_candidates:
                return None
        return peers, restricted

    # ■—< FUNC >----------------------------------------------------------■ Public History Interface
    def trace_files(self, paths: Iterable[str]) -> dict[str, FileHistoryInfo]:
        """
            Trace current paths to the first identifiable addition in the pinned history.
            Exact renames use blob IDs. Edited renames use bounded Git similarity
            checks and prefetch only their required objects. Reused paths follow
            the lineage reaching this snapshot across deletions and merges. Ambiguous additions,
            merge-only origins and unverified possible moves remain unresolved.

            :param paths: Repository-relative file paths in the snapshot.
            :return: Path-to-history mapping. Missing values are None, with a reason in note.
        """
        return self.trace_files_at(self.revision, paths)

    def regular_paths_at(self, revision: str, paths: Sequence[str]) -> set[str]:
        """Read exact regular tree entries, without downloading their contents."""
        present = set()
        for offset in range(0, len(paths), 128):
            raw = self._git("ls-tree", "-z", "--full-tree", revision, "--", *paths[offset:offset + 128])
            present.update(os.fsdecode(entry.split(b"\t", 1)[1]) for entry in raw.split(b"\0")
                           if entry.startswith((b"100644 blob ", b"100755 blob ")))
        return present

    def _check_boundary_paths(self, paths: Sequence[str]) -> None:
        """Require path absence at every verified parent entering the bounded range.

        This prevents an earlier fork or a rename from inheriting an old file
        whose introduction is outside the PR range. Query exact tree metadata in
        batches; no missing historical blobs need be downloaded for this check.
        """
        pending = set(paths) - self._boundary_presence.keys()
        present = set()
        for boundary in self._boundaries:
            if pending <= present:
                break
            present.update(self.regular_paths_at(boundary, sorted(pending - present)))
        self._boundary_presence.update({path: path in present for path in pending})

    def historical_parent_presence(self, revision: str, paths: Sequence[str]) -> dict[str, str]:
        """Witness a regular path on both sides of the test's addition commit."""
        if not paths:
            return {}
        self._build_index()
        parents = self._topology[self._position[revision]][1]
        if len(parents) != 1:
            return {}
        present = self.regular_paths_at(revision, paths)
        prior = self.regular_paths_at(parents[0], sorted(present))
        return dict.fromkeys(prior, parents[0])

    @timed("history_trace_at")
    def trace_files_at(self, revision: str, paths: Iterable[str]) -> dict[str, FileHistoryInfo]:
        """Trace paths at a reachable historical SHA using the shared commit index."""
        requested = list(dict.fromkeys(paths))
        if not requested:
            return {}
        self._build_index()
        if revision not in self._position:
            raise ValueError("The historical revision must be a commit in the pinned history.")
        cache = self._traced.setdefault(revision, {})
        missing = [path for path in requested if path not in cache]
        present = (self._current_paths if revision == self.revision and self._current_paths is not None
                   else self.regular_paths_at(revision, missing))
        if self.lower_bound:
            self._check_boundary_paths(missing)
        pending = {}
        for path in missing:
            if path in present:
                pending[path] = _Lineage(path, revision)
            else:
                cache[path] = self._unresolved("The path is not a regular file in the requested snapshot.")

        # Process all current lineages in phases so historical blobs are fetched in batches.
        while pending:
            checks: dict[str, _RenameCheck] = {}
            for path, lineage in pending.items():
                try:
                    result = self._advance(lineage)
                except RuntimeError:
                    cache[path] = self._unresolved("Git could not verify the candidate addition ancestry.")
                    continue
                if isinstance(result, _RenameCheck):
                    checks[path] = result
                else:
                    cache[path] = result
            pending = {}
            unavailable = self._prefetch(
                oid for check in checks.values() for oid in
                (check.addition.oid, *(item.oid for item in check.candidates))
            )
            provisional: dict[str, tuple[_RenameCheck, _BlobChange, int, list[_BlobChange], bool]] = {}
            for path, check in checks.items():
                if check.addition.oid in unavailable or any(item.oid in unavailable for item in check.candidates):
                    cache[path] = self._unresolved("Git could not read the blobs required to verify a possible rename.")
                    continue
                try:
                    rename = self._detect_rename(check, check.candidates)
                    if rename:
                        previous, score = rename
                        others = [item for item in check.candidates if item.path != previous]
                        alternative = self._detect_rename(check, others) if others else None
                        if alternative and alternative[1] >= score:
                            cache[path] = self._unresolved("Several deleted paths have competing rename similarities.")
                            continue
                        source = next(item for item in check.candidates if item.path == previous)
                        competition = self._competing_additions(check, source)
                        if competition is None:
                            cache[path] = self._unresolved("Several added paths may share the same rename source.")
                            continue
                        peers, restricted = competition
                        provisional[path] = (check, source, score, peers, restricted)
                    else:
                        if any(PurePosixPath(item.path).name == PurePosixPath(check.addition.path).name
                               for item in check.candidates):
                            cache[path] = self._unresolved("A same-name deletion could not be verified as a rename.")
                        else:
                            cache[path] = self._resolved(check.sha, self._commits[check.sha], check.lineage)
                except (RuntimeError, ValueError):
                    cache[path] = self._unresolved("Git could not verify the possible similarity-based rename.")

            # A deleted path must not be assigned independently to competing added paths.
            unavailable = self._prefetch(item.oid for _, _, _, peers, _ in provisional.values() for item in peers)
            for path, (check, source, score, peers, restricted) in provisional.items():
                if any(item.oid in unavailable for item in peers):
                    cache[path] = self._unresolved("Git could not verify the competing rename destinations.")
                    continue
                try:
                    alternatives = self._detected_renames(check, [source.path, *(item.path for item in peers)]) if peers else ()
                    if any(old == source.path and other_score >= score
                           for old, _, other_score in alternatives):
                        cache[path] = self._unresolved("Several added paths have competing rename similarities.")
                        continue
                    check.lineage.path, check.lineage.tip = source.path, check.parent
                    check.lineage.similarity_renames += 1
                    check.lineage.bounded_renames += int(check.restricted or restricted)
                    pending[path] = check.lineage
                except (RuntimeError, ValueError):
                    cache[path] = self._unresolved("Git could not verify the competing rename destinations.")

        return {path: cache[path].copy() for path in requested}

    def trace_file(self, path: str) -> FileHistoryInfo:
        """Trace one path, reusing the same history index and result cache."""
        return self.trace_files([path])[path]

    def has_single_regular_addition(self, path: str, sha: str) -> bool:
        """Check that a later declaration has only one possible path lifetime in this history."""
        self._build_index()
        additions = self._additions.get(path, ())
        return (len(additions) == 1 and additions[0][0] == sha and additions[0][1].regular
                and path not in self._type_restorations)

    def competing_paths_since(self, revision: str, candidate_path: str, suffixes: Iterable[str]) -> set[str]:
        """Find alternative spellings of an import introduced after or parallel to test birth.

        A later pin can hide an intermediate package that was also a plausible
        implementation of the original import. Check the full reachable path index.
        """
        self._build_index()
        if self._paths_by_basename is None:
            index = defaultdict(list)
            for path in self._additions:
                index[path.rsplit("/", 1)[-1]].append(path)
            self._paths_by_basename = dict(index)
        alternatives = set()
        for suffix in suffixes:
            suffix = suffix.lstrip("/")
            for path in self._paths_by_basename.get(suffix.rsplit("/", 1)[-1], ()):
                if path != candidate_path and (path == suffix or path.endswith("/" + suffix)):
                    alternatives.add(path)
        competing = set()
        for path in alternatives:
            additions = (sha for sha, change in self._additions[path] if change.regular)
            if path in self._type_restorations or any(
                sha == revision or not self._is_ancestor(sha, revision) for sha in additions
            ):
                competing.add(path)
        return competing
