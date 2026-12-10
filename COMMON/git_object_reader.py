"""Reusable, offline Git object readers for repeated pinned-source analysis.

A process can serve many historical RepoControl instances. Only complete,
immutable object IDs are accepted; no source text or inspection result is
persisted here. In particular, unavailable objects are never memoized. A miss
is rechecked in a fresh Git process, so objects acquired during the run are
visible even if a prior cat-file process had a stale pack list.
"""
from __future__ import annotations

import atexit
from collections import OrderedDict
from collections.abc import Sequence
from contextlib import contextmanager
import os
from pathlib import Path
import re
import subprocess
from threading import RLock
from multiprocessing.util import Finalize

from .git_remote import git_object_env
from .performance_metrics import counter, span


_MAX_IDLE_REPOSITORIES = 4
_OID = re.compile(r"(?:[0-9a-f]{40}|[0-9a-f]{64})\Z", re.IGNORECASE)
_TYPES = {b"blob", b"tree", b"commit", b"tag"}
_LOCK = RLock()
_READERS = OrderedDict()
_SESSIONS = set()
_WORKER_CLEANUP = None


def _stat(path: Path):
    """Fingerprint cheap metadata, not all pack files or object contents."""
    try:
        st = path.stat()
    except FileNotFoundError:
        return None
    return st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns


def _source_stamp(root: Path, env: dict[str, str]):
    """Conservatively restrict persistence to standard self-contained repos.

    Worktree/alternate/object-directory overrides continue to use short-lived
    batch readers. Ordinary bare clones and working copies can reuse pipes;
    detect a replaced repository, its configuration, pack-list updates and
    replacement-ref updates before handing out a reader for a new batch.
    """
    if any(name in env for name in (
        "GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR", "GIT_OBJECT_DIRECTORY",
        "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_NAMESPACE", "GIT_REPLACE_REF_BASE",
    )):
        return None
    git_dir = root / ".git"
    if not git_dir.is_dir():
        git_dir = root
    objects = git_dir / "objects"
    if not objects.is_dir() or not (git_dir / "HEAD").is_file():
        return None
    if ((git_dir / "commondir").exists() or
            (objects / "info" / "alternates").exists() or
            (objects / "info" / "http-alternates").exists()):
        return None
    paths = (root, git_dir, git_dir / "config", git_dir / "packed-refs",
             git_dir / "refs" / "replace", objects, objects / "pack")
    return tuple(_stat(path) for path in paths)


def _id_bytes(oid: str) -> bytes:
    if not isinstance(oid, str) or not _OID.fullmatch(oid):
        raise RuntimeError("Git object inspection requires a complete hexadecimal object ID")
    return oid.encode("ascii")


class _Session:
    def __init__(self, root: Path, env: dict[str, str], stamp):
        self.path = root
        self.env = env
        self.stamp = stamp
        self.pipes: dict[str, subprocess.Popen] = {}
        self.pid = os.getpid()
        self.leases = 0
        self.retired = stamp is None
        _SESSIONS.add(self)

    def _close(self, key: str, inherited=False):
        process = self.pipes.pop(key, None)
        if process is None:
            return
        for stream in (process.stdin, process.stdout):
            if stream is not None:
                try:
                    stream.close()
                except (OSError, ValueError):
                    pass
        # A child of a fork must never signal or wait for its parent's Git
        # process. Only close its copies of those pipes in that child.
        if inherited or self.pid != os.getpid():
            return
        try:
            process.wait(timeout=1)
        except subprocess.TimeoutExpired:
            process.terminate()
            try:
                process.wait(timeout=1)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()

    def close(self, inherited=False):
        for key in tuple(self.pipes):
            self._close(key, inherited)
        if inherited or not self.leases:
            _SESSIONS.discard(self)

    def _pipe(self, key: str):
        process = self.pipes.get(key)
        if process is not None and process.poll() is None:
            return process
        self._close(key)
        option = "--batch-check=%(objectname) %(objecttype)" if key == "check" else "--batch"
        process = subprocess.Popen(
            ["git", "-C", str(self.path), "cat-file", option],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            env=self.env,
        )
        self.pipes[key] = process
        counter("git_batch_starts")
        return process

    def _exchange(self, key: str, oid: str):
        if self.pid != os.getpid():
            raise RuntimeError("Git object reader cannot be inherited across processes")
        request = _id_bytes(oid)
        for attempt in range(2):
            try:
                process = self._pipe(key)
                assert process.stdin is not None and process.stdout is not None
                process.stdin.write(request + b"\n")
                process.stdin.flush()
                line = process.stdout.readline()
                header = line.split()
                if not line.endswith(b"\n") or not header or header[0].lower() != request.lower():
                    raise RuntimeError("Incomplete or unexpected Git cat-file response")
                if len(header) == 2 and header[1] == b"missing":
                    return b"missing", None
                expected = 2 if key == "check" else 3
                if len(header) != expected or header[1] not in _TYPES:
                    raise RuntimeError("Invalid Git cat-file response")
                if key == "check":
                    return header[1], None
                if not header[2].isdigit():
                    raise RuntimeError("Invalid Git cat-file object size")
                size = int(header[2])
                data = process.stdout.read(size)
                if len(data) != size or process.stdout.read(1) != b"\n":
                    raise RuntimeError("Incomplete Git cat-file object")
                return header[1], data
            except (OSError, ValueError, RuntimeError) as exc:
                # A failed request can break framing; never reuse that stream.
                self._close(key)
                if attempt:
                    raise RuntimeError(f"git cat-file {key} failed at {self.path}: {exc}") from exc
                counter("git_batch_retries")
        raise AssertionError("unreachable")

    def check(self, oids: Sequence[str]) -> list[str]:
        """Return one object type per request, including explicit 'missing'."""
        if not oids:
            return []
        counter("git_object_check_requests", len(oids))
        with _LOCK, span("git_object_check"):
            values = [self._exchange("check", oid)[0] for oid in oids]
            misses = [index for index, kind in enumerate(values) if kind == b"missing"]
            if misses:
                # No negative cache. Also refresh the pack view on actual
                # misses when another explicit acquisition updated the store.
                self._close("check")
                for index in misses:
                    values[index] = self._exchange("check", oids[index])[0]
            return [kind.decode("ascii") for kind in values]

    def read_blob(self, oid: str, path: str) -> bytes:
        counter("git_object_read_requests")
        with _LOCK, span("git_object_read"):
            kind, data = self._exchange("read", oid)
            if kind == b"missing":
                self._close("read")
                kind, data = self._exchange("read", oid)
            if kind != b"blob" or data is None:
                raise RuntimeError(f"Unable to read Git blob {oid} at {path}")
            return data


def _retire(reader):
    reader.retired = True
    reader.close()


def _trim():
    while len(_READERS) > _MAX_IDLE_REPOSITORIES:
        idle = next((path for path, reader in _READERS.items() if not reader.leases), None)
        if idle is None:
            return
        _retire(_READERS.pop(idle))


@contextmanager
def git_object_reader(repo_path):
    """Lease a process-owned reader across one complete batch of requests.

    Never launch a network operation here; caller policy governs explicit
    acquisition separately. Input/output is synchronous per request, so a
    partially consumed source generator leaves no unread response in the pipe.
    """
    global _WORKER_CLEANUP
    root = Path(repo_path).resolve()
    env = git_object_env(False)
    with _LOCK:
        # multiprocessing's fork workers can exit without ordinary atexit
        # handlers. Its own Finalize registry also waits for our Git children.
        if _WORKER_CLEANUP is None:
            _WORKER_CLEANUP = Finalize(None, close_git_object_readers, exitpriority=10)
        stamp = _source_stamp(root, env)
        reader = _READERS.get(root) if stamp is not None else None
        if reader is not None and (reader.stamp != stamp or reader.env != env):
            _retire(_READERS.pop(root))
            reader = None
        if reader is None:
            reader = _Session(root, env, stamp)
            if stamp is not None:
                _READERS[root] = reader
        else:
            counter("git_batch_reader_reuses")
            _READERS.move_to_end(root)
        reader.leases += 1
        _trim()
    try:
        yield reader
    finally:
        with _LOCK:
            reader.leases -= 1
            if reader.retired and not reader.leases:
                reader.close()
            _trim()


def invalidate_git_object_reader(repo_path):
    """Refresh any process-local readers for a repository after explicit fetch."""
    root = Path(repo_path).resolve()
    with _LOCK:
        reader = _READERS.pop(root, None)
        if reader is not None:
            _retire(reader)


def close_git_object_readers():
    """Release all local Git subprocesses (including partially consumed batches)."""
    with _LOCK:
        _READERS.clear()
        for reader in tuple(_SESSIONS):
            _retire(reader)


def _fork_prepare():
    _LOCK.acquire()


def _fork_parent():
    _LOCK.release()


def _fork_child():
    # No reader operation can be in progress because the prepare callback held
    # the registry lock. File descriptors are not safe to share after fork.
    global _LOCK, _WORKER_CLEANUP
    for reader in tuple(_SESSIONS):
        reader.close(inherited=True)
    _READERS.clear()
    _SESSIONS.clear()
    _LOCK = RLock()
    _WORKER_CLEANUP = None


atexit.register(close_git_object_readers)
if hasattr(os, "register_at_fork"):
    os.register_at_fork(before=_fork_prepare, after_in_parent=_fork_parent, after_in_child=_fork_child)
