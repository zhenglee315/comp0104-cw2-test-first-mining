"""Read history from a pinned Git snapshot and inspect introductions with PyDriller."""

import os
import re
import subprocess
from collections import Counter
from dataclasses import dataclass
from functools import cache
from pathlib import Path, PurePosixPath

from git import GitCommandError, NULL_TREE
from pydriller import Git, ModificationType, ModifiedFile


@dataclass(frozen=True)
class Origin:
    commit: str | None
    reason: str
    rename_count: int


class GitHistory:
    def __init__(self, repo: Path, revision: str):
        self._repo = repo.resolve()
        if self._git("rev-parse", "--is-shallow-repository").strip() == b"true":
            raise ValueError(f"{self._repo} is shallow. Fetch the complete history before running the pilot.")
        resolved = self._run("rev-parse", "--verify", "--end-of-options", f"{revision}^{{commit}}")
        if resolved.returncode:
            raise ValueError(f"Commit or ref {revision!r} is unavailable in {self._repo}.")
        self.revision = resolved.stdout.decode("ascii").strip()
        self._driller = Git(str(self._repo))

    def _run(self, *args: str) -> subprocess.CompletedProcess[bytes]:
        # These commands only need the commit graph and tree metadata.
        return subprocess.run(
            ["git", "--literal-pathspecs", "-C", str(self._repo), *args],
            env={**os.environ, "GIT_NO_LAZY_FETCH": "1"},
            capture_output=True,
        )

    def _git(self, *args: str) -> bytes:
        result = self._run(*args)
        if result.returncode:
            raise RuntimeError(result.stderr.decode(errors="replace").strip())
        return result.stdout

    def python_paths(self) -> list[str]:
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

    def _has_path(self, revision: str, path: str) -> bool:
        return bool(self._git("ls-tree", "-z", revision, "--", path))

    def _additions(self, revision: str, path: str) -> list[tuple[str, list[str]]]:
        # Full history retains additions on merged side branches. A merge that
        # received the path from any parent is not itself an introduction.
        log = self._git(
            "log", "--full-history", "--diff-merges=separate", "--no-renames",
            "--diff-filter=A", "--name-only", "--format=%H", revision, "--", path,
        )
        hashes = dict.fromkeys(re.findall(rb"^[0-9a-f]{40,64}$", log, flags=re.MULTILINE))
        additions = []
        for raw_hash in hashes:
            commit = self._driller.get_commit(raw_hash.decode("ascii"))
            parents = commit.parents
            inherited = len(parents) > 1 and any(self._has_path(parent, path) for parent in parents)
            if not inherited:
                additions.append((commit.hash, parents))
        return additions

    @cache
    def _diff_without_renames(self, commit_hash: str, parent_hash: str | None):
        commit = self._driller.repo.commit(commit_hash)
        if parent_hash is None:
            return commit.diff(NULL_TREE, create_patch=False, no_renames=True)
        parent = self._driller.repo.commit(parent_hash)
        return parent.diff(commit, create_patch=False, no_renames=True)

    def _detect_rename(
        self, path: str, commit_hash: str, parent_hash: str, candidates: list[str], similarity: str,
    ) -> str | None:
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
    def origin(self, path: str) -> Origin:
        revision = self.revision
        renames = 0
        try:
            while True:
                additions = self._additions(revision, path)
                if len(additions) != 1:
                    return Origin(None, f"Found {len(additions)} possible additions for {path}.", renames)

                commit_hash, parents = additions[0]
                if len(parents) > 1:
                    return Origin(None, "The path was introduced by a merge commit.", renames)

                parent = next(iter(parents), None)
                previous, unresolved = self._introduction(path, commit_hash, parent)
                if unresolved:
                    return Origin(None, unresolved, renames)
                if not previous:
                    return Origin(commit_hash, "PyDriller verified the addition.", renames)
                revision, path = parent, previous
                renames += 1
        except GitCommandError:
            return Origin(None, "Git could not read the data needed to verify this path's history.", renames)

    def _is_ancestor(self, earlier: str, later: str) -> bool:
        result = self._run("merge-base", "--is-ancestor", earlier, later)
        if result.returncode not in (0, 1):
            raise RuntimeError(result.stderr.decode(errors="replace").strip())
        return result.returncode == 0

    def timing(self, test_commit: str, module_commit: str) -> str:
        if test_commit == module_commit:
            return "Same"
        if self._is_ancestor(test_commit, module_commit):
            return "Before"
        if self._is_ancestor(module_commit, test_commit):
            return "After"
        return "Unclear"
