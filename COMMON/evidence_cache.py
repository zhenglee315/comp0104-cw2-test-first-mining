"""Private, versioned disk memoization for immutable Git evidence calculations.

Git snapshots identify *content*, not object availability: a partial clone can
obtain additional old blobs or PR refs later. Cache hits therefore require the
same checked-out implementation, inputs, repository identity and local evidence
inventory. Cache files are bounded gzip JSON, not executable pickles. They are
never archive inputs on their own: callers must validate their result shape and
must not store retryable/incomplete observations as reusable evidence.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from hashlib import sha256
import gzip
from importlib import metadata
import json
import os
from pathlib import Path, PurePath
import platform
import re
import stat
import subprocess
import sys
import zlib
from tempfile import NamedTemporaryFile
from typing import Any

_CACHE_SCHEMA = 1
# Limits are deliberately much higher than one repository's current pair ledger,
# but prevent a corrupt compressed file from expanding without a bound.
_MAX_PAYLOAD_BYTES = 256 * 1024 * 1024
_ROOT = Path(__file__).resolve().parents[1]
RQ1_CACHE_DIR = _ROOT / "Wilson" / "results" / ".cache" / "rq1"
# External object storage and overrides cannot be fully inventoried here.
_UNSUPPORTED_ENV = {
    "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_COMMON_DIR", "GIT_DIR",
    "GIT_WORK_TREE", "GIT_NAMESPACE", "GIT_REPLACE_REF_BASE", "GIT_SHALLOW_FILE", "GIT_CONFIG",
    "GIT_CONFIG_COUNT", "GIT_CONFIG_PARAMETERS", "GIT_QUARANTINE_PATH",
}


def _canonical(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, ensure_ascii=True, separators=(",", ":"),
                      allow_nan=False).encode("ascii")


def _payload_bytes(value: Any) -> bytes:
    # Preserve dict insertion order: several CSV cells encode nested JSON
    # without sort_keys, so cache hits should preserve even their byte order.
    return json.dumps(value, ensure_ascii=True, separators=(",", ":"),
                      allow_nan=False).encode("ascii")


def _input(value: Any) -> Any:
    """Normalize immutable arguments, including mode pytest-item frozensets."""
    if isinstance(value, PurePath):
        return str(value)
    if isinstance(value, Mapping):
        if not all(isinstance(key, str) for key in value):
            raise TypeError("Cache mappings require string keys")
        return {key: _input(item) for key, item in value.items()}
    if isinstance(value, (set, frozenset)):
        return sorted((_input(item) for item in value), key=_canonical)
    if isinstance(value, (tuple, list)):
        return [_input(item) for item in value]
    if value is None or type(value) in (bool, int, float, str):
        return value
    raise TypeError(f"Unsupported cache input type: {type(value).__name__}")


def _git(repo_path: str, *args: str) -> bytes:
    env = {**os.environ, "GIT_NO_LAZY_FETCH": "1", "GIT_ALLOW_PROTOCOL": "", "GIT_OPTIONAL_LOCKS": "0"}
    return subprocess.check_output(["git", "-C", repo_path, *args], env=env,
                                   stderr=subprocess.PIPE, timeout=60)


def _implementation_fingerprint() -> str:
    """Hash actual backend source and grammar/package versions, not just HEAD."""
    digest = sha256()
    sources = [*_ROOT.joinpath("COMMON").rglob("*.py"),
               *_ROOT.joinpath("Wilson", "scripts").rglob("*.py"),
               _ROOT / "pyproject.toml", _ROOT / "uv.lock", _ROOT / "Vic/scripts/mine.py"]
    for source in sorted(sources):
        if source.is_file():
            digest.update(_canonical(str(source.relative_to(_ROOT))))
            digest.update(sha256(source.read_bytes()).digest())
    installed = sorted((str(dist.metadata.get("Name", "")), str(dist.version)) for dist in metadata.distributions())
    digest.update(_canonical({"python": sys.version, "machine": platform.machine(),
                              "system": platform.system(), "packages": installed}))
    return digest.hexdigest()


def _inventory_fingerprint(repo_path: str) -> str | None:
    """Conservative local object/ref identity without enumerating entire history.

    Git objects are immutable by object ID. Include file identities, sizes and
    modification/change timestamps for packs, indexes and loose objects so an
    acquisition, removal, corruption repair or replacement invalidates a hit.
    Unusual storage (symlinks, external alternates or object-env overrides) is
    intentionally unsupported. Hash local Git configuration and refs as well
    because replace refs, shallow boundaries and moving PR refs affect evidence.
    """
    if any(key in os.environ for key in _UNSUPPORTED_ENV):
        return None
    try:
        git_dir, common_dir = _git(repo_path, "rev-parse", "--path-format=absolute",
                                   "--git-dir", "--git-common-dir").decode("utf-8", "surrogateescape").splitlines()
        git_dir, common_dir = Path(git_dir).resolve(), Path(common_dir).resolve()
        objects = common_dir / "objects"
        if not objects.is_dir() or objects.is_symlink():
            return None
        for alternate in (objects / "info" / "alternates", objects / "info" / "http-alternates"):
            if alternate.exists() or alternate.is_symlink():
                return None
        digest = sha256()
        digest.update(_canonical([str(git_dir), str(common_dir)]))
        # Process-level Git toggles (e.g. GIT_NO_REPLACE_OBJECTS or pathspec
        # behavior) can alter otherwise identical local evidence. Hash only;
        # never persist their raw values in the cache or published archive.
        digest.update(sha256(_canonical({key: value for key, value in os.environ.items()
                                        if key.startswith("GIT_")})).digest())
        # A directory traversal costs O(local objects/packs), not O(commits).
        def visit(directory: Path):
            with os.scandir(directory) as entries:
                for entry in sorted(entries, key=lambda item: item.name):
                    path = Path(entry.path)
                    info = entry.stat(follow_symlinks=False)
                    name = str(path.relative_to(objects))
                    if stat.S_ISDIR(info.st_mode):
                        visit(path)
                    elif stat.S_ISREG(info.st_mode):
                        digest.update(_canonical([name, info.st_dev, info.st_ino, info.st_size,
                                                  info.st_mtime_ns, info.st_ctime_ns]))
                    else:
                        raise ValueError("Unsupported Git object storage entry")
        visit(objects)
        # Use actual refs, rather than assuming a particular refs storage backend.
        digest.update(sha256(_git(repo_path, "for-each-ref", "--format=%(refname)%00%(objectname)%00%(symref)")).digest())
        digest.update(sha256(_git(repo_path, "config", "--null", "--list", "--show-origin")).digest())
        digest.update(sha256(_git(repo_path, "version")).digest())
        for directory in dict.fromkeys((git_dir, common_dir)):
            for name in ("HEAD", "shallow", "info/grafts"):
                path = directory / name
                if path.is_symlink():
                    return None
                digest.update(_canonical([str(directory), name]))
                if path.is_file():
                    digest.update(sha256(path.read_bytes()).digest())
        return digest.hexdigest()
    except (OSError, UnicodeError, ValueError, RecursionError, subprocess.SubprocessError):
        return None


@dataclass(frozen=True)
class DiskEvidenceCache:
    repo_path: str
    directory: Path
    namespace: str
    state: str
    implementation: str

    @classmethod
    def create(cls, repo_path: str | Path, cache_dir: str | Path | None,
               namespace: str) -> DiskEvidenceCache | None:
        if cache_dir is None:
            return None
        if not re.fullmatch(r"[a-zA-Z0-9_-]+", namespace):
            raise ValueError("Invalid cache namespace")
        try:
            repo_path = str(Path(repo_path).resolve())
            state = _inventory_fingerprint(repo_path)
            if state is None:
                return None
            return cls(repo_path, Path(cache_dir), namespace, state, _implementation_fingerprint())
        except (OSError, ValueError, TypeError):
            return None

    def key(self, inputs: Any) -> str:
        return sha256(_canonical([_CACHE_SCHEMA, self.namespace, self.implementation,
                                  self.state, self.repo_path, _input(inputs)])).hexdigest()

    def still_current(self) -> bool:
        """Check once around a stage; do not persist evidence from changing storage."""
        try:
            return (_inventory_fingerprint(self.repo_path) == self.state
                    and _implementation_fingerprint() == self.implementation)
        except (OSError, ValueError, TypeError):
            return False

    def _path(self, key: str) -> Path:
        return self.directory / self.namespace / key[:2] / (key + ".json.gz")

    def load(self, inputs: Any) -> Any | None:
        try:
            key = self.key(inputs)
            path = self._path(key)
            with gzip.open(path, "rb") as stream:
                encoded = stream.read(_MAX_PAYLOAD_BYTES + 1)
            if len(encoded) > _MAX_PAYLOAD_BYTES:
                return None
            envelope = json.loads(encoded)
            if (not isinstance(envelope, dict) or envelope.get("schema") != _CACHE_SCHEMA
                    or envelope.get("key") != key or "payload" not in envelope):
                return None
            payload = envelope["payload"]
            if sha256(_payload_bytes(payload)).hexdigest() != envelope.get("digest"):
                return None
            return payload
        except (OSError, EOFError, UnicodeError, ValueError, TypeError, OverflowError, RecursionError, zlib.error):
            return None

    def store(self, inputs: Any, payload: Any) -> bool:
        """Atomically write a memoized value; failures never fail the analysis."""
        temporary = None
        try:
            key = self.key(inputs)
            # Validate JSON serialization before creating/replacing a file.
            digest = sha256(_payload_bytes(payload)).hexdigest()
            body = _payload_bytes({"schema": _CACHE_SCHEMA, "key": key, "digest": digest, "payload": payload})
            if len(body) > _MAX_PAYLOAD_BYTES:
                return False
            path = self._path(key)
            path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            with NamedTemporaryFile(dir=path.parent, prefix=".tmp-", suffix=".gz", delete=False) as handle:
                temporary = Path(handle.name)
                with gzip.GzipFile(fileobj=handle, mode="wb", compresslevel=3, mtime=0) as output:
                    output.write(body)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, path)
            return True
        except (OSError, ValueError, TypeError, OverflowError, RecursionError):
            return False
        finally:
            if temporary is not None:
                try:
                    temporary.unlink(missing_ok=True)
                except OSError:
                    pass


_RETRYABLE_STATUS = {"git_error", "no_ref", "origin_unverified", "ambiguous_ref", "no_ref_or_history"}
_RETRYABLE_TEXT = re.compile(
    r"historical source unavailable|missing local|missing git blob|missing blob|"
    r"unable to (?:read|enumerate|trace|determine)|could not be (?:read|verified)|"
    r"(?:source|blob|history|ancestry|object|git diffs?) (?:is |are |were )?(?:unavailable|missing)|"
    r"pr acquisition (?:could not|failed)|no matching pr head|transport unavailable|"
    r"git (?:error|failed|could not (?:read|verify|determine))|incomplete git|bad object|not a valid object",
    re.IGNORECASE,
)


def contains_retryable_evidence(value: Any) -> bool:
    """Reject missing/transient observations rather than freezing them in cache."""
    if isinstance(value, Mapping):
        for key, item in value.items():
            if key in {"git_detail_status", "git_diffs_unavailable", "git_reference_unavailable"} and item:
                return True
            if key in {"vicHistoryStatus","historyStatus"} and item == "unavailable":
                return True
            if key == "rq1_git_incomplete_files" and isinstance(item, int) and item > 0:
                return True
            if key == "parse_has_error" and item is None:
                return True
            if key == "status" and isinstance(item, str) and item in _RETRYABLE_STATUS:
                return True
            if contains_retryable_evidence(item):
                return True
        return False
    if isinstance(value, (tuple, list)):
        return any(contains_retryable_evidence(item) for item in value)
    if isinstance(value, str):
        # Pair rows contain nested structured JSON. Parse these fields for exact
        # status flags instead of relying solely on a wording match.
        if value.startswith(("{", "[")):
            try:
                nested = json.loads(value)
                if isinstance(nested, (dict, list)):
                    return contains_retryable_evidence(nested)
            except (ValueError, RecursionError):
                pass
        return bool(_RETRYABLE_TEXT.search(value))
    return False
