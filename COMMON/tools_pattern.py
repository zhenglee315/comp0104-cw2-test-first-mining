# ◆—< Pack >—————————————————————————————————◆ Python
from collections.abc import Iterable
from fnmatch import fnmatchcase
from pathlib import Path, PurePosixPath

from .tools_repo import RepoControl


# ■—< CLS >———————————————————————————————————————————————————————————————————■ Filename Matching
class MatchPattern(RepoControl):
    """Discover test-file candidates by repository-relative folder and filename."""

    def __init__(
        self,
        repo: str | None = None,
        repo_path: str | Path = "",
        revision: str = "HEAD",
        *,
        batch: bool = False,
        extensions: Iterable[str] | None = None,
        patterns: Iterable[str] = ("test_*.py",),
        test_folders: Iterable[str] = (".",),
        exclude_folders: Iterable[str] | None = None,
        remote: str | None = None,
        allow_fetch: bool = True,
    ):
        """
            Configure a name-based search at the same Git snapshot as RepoControl.

            :param repo: Repository name under data/<repo>/upstream.git.
            :param repo_path: Local bare repository or working copy; takes precedence over repo.
            :param revision: Git commit, branch or tag to pin for discovery.
            :param batch: Shared repository option for reading source contents.
            :param extensions: Optional extension filter in addition to the filename patterns.
            :param patterns: Case-sensitive shell globs for the basename, e.g. test_*.py.
            :param test_folders: Search these directory subtrees; "." includes the whole repository.
            :param exclude_folders: Explicit directory exclusions, () for none, or None for
                                    exclusions inferred from the project's test configuration.
            :param remote: Configured Git remote for fetching missing configuration blobs.
            :param allow_fetch: Allow Git to retrieve missing objects while reading the pinned revision.
        """
        if isinstance(extensions, (str, bytes)):
            raise ValueError("Pass extensions as an iterable of file suffixes.")
        super().__init__(repo=repo, repo_path=repo_path, revision=revision, batch=batch,
                         extensions=extensions, exclude_folders=exclude_folders, remote=remote, allow_fetch=allow_fetch)
        self.patterns = self.normalize_patterns(patterns)
        self.test_folders = self.normalize_test_folders(test_folders)

    @staticmethod
    def normalize_patterns(patterns: Iterable[str]) -> tuple[str, ...]:
        """Validate basename globs and preserve their configured order."""
        if isinstance(patterns, (str, bytes)):
            raise ValueError("Pass patterns as an iterable of filename globs.")
        globs = tuple(patterns)
        for pattern in globs:
            if not isinstance(pattern, str) or not pattern or any(c in pattern for c in ("/", "\\", "\0")):
                raise ValueError(f"Patterns must match a filename inside a test folder: {pattern!r}")
        return tuple(dict.fromkeys(globs))

    @classmethod
    def normalize_test_folders(cls, folders: Iterable[str]) -> tuple[str, ...]:
        """Use RepoControl's literal directory convention and allow "." as a search root."""
        if isinstance(folders, (str, bytes)):
            raise ValueError("Pass test_folders as an iterable of repository-relative directories.")
        roots = tuple(folders)
        # A Git repository root can be searched even though it cannot be excluded.
        subfolders = cls.normalize_exclude_folders(folder for folder in roots if folder != ".")
        return (".",) if "." in roots else subfolders

    # ■—< FUNC >----------------------------------------------------------■ Test Discovery
    def matches_name(self, path: str | Path) -> bool:
        """Apply test roots and basename globs before the shared exclusion policy."""
        file = PurePosixPath(path)
        if not file.name or file.is_absolute() or ".." in file.parts:
            return False
        relative = file.as_posix()
        return (
            (self.extensions is None or file.suffix.lower() in self.extensions)
            and ("." in self.test_folders or any(self._inside(relative, root) for root in self.test_folders))
            and any(fnmatchcase(file.name, pattern) for pattern in self.patterns)
        )

    def matches(self, path: str | Path) -> bool:
        """Check a path against the configured names, roots and explicit exclusions.

        Automatic exclusions require the pinned Git configuration and are applied
        by get_test_files() or the repository scan before classification.
        """
        if not self.matches_name(path):
            return False
        relative = PurePosixPath(path).as_posix()
        return not any(relative == root or self._inside(relative, root) for root in self.exclude_folders or ())

    def get_test_files(self) -> list[str]:
        """List matching Git paths in stable order; test source blobs are not needed."""
        return sorted(path for path, _ in self._selected_blobs() if self.matches(path))
