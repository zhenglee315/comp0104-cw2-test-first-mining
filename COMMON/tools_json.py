"""Write reusable, immutable JSON run archives with an atomic history index."""

from __future__ import annotations

from collections.abc import Mapping
from contextlib import contextmanager
from dataclasses import fields, is_dataclass
from datetime import date, datetime, timezone
from enum import Enum
import hashlib
import json
import math
from numbers import Integral, Real
import os
from pathlib import Path, PurePath, PurePosixPath
import re
import shutil
from tempfile import NamedTemporaryFile, TemporaryDirectory
from zoneinfo import ZoneInfo


_RUN_ID = re.compile(r"\d{4}_\d{2}_\d{2}_v(\d{3,})")


def normalize_json(value):
    """Convert Python data to JSON-compatible values, preserving types and missingness."""
    if value is None or isinstance(value, (bool, str)):
        return value
    if isinstance(value, Enum):
        return normalize_json(value.value)
    if isinstance(value, Integral):
        return int(value)
    if isinstance(value, Real):
        number = float(value)
        if not math.isfinite(number):
            raise ValueError("JSON data must contain finite numbers.")
        return number
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, PurePath):
        return value.as_posix()
    if is_dataclass(value) and not isinstance(value, type):
        return {field.name: normalize_json(getattr(value, field.name)) for field in fields(value)}
    if isinstance(value, Mapping):
        if any(not isinstance(key, str) for key in value):
            raise TypeError("JSON object keys must be strings.")
        return {key: normalize_json(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [normalize_json(item) for item in value]
    if isinstance(value, (set, frozenset)):
        items = [normalize_json(item) for item in value]
        return sorted(items, key=lambda item: json.dumps(item, sort_keys=True, ensure_ascii=True))
    raise TypeError(f"Unsupported JSON value: {type(value).__name__}")


def _json_bytes(value):
    return (json.dumps(normalize_json(value), ensure_ascii=True, allow_nan=False,
                       sort_keys=True, indent=2) + "\n").encode("utf-8")


def _stamp(value):
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("Archive timestamps must include a timezone.")
    return value.astimezone(timezone.utc).isoformat()


def _artifact_path(value):
    if not isinstance(value, str):
        raise TypeError("Archive paths must be strings.")
    path = PurePosixPath(value)
    if (not value or path.is_absolute() or "\\" in value or ":" in value
            or any(part in {"", ".", ".."} for part in value.split("/"))):
        raise ValueError(f"Unsafe archive artifact path: {value!r}")
    if value in {"manifest.json", "run.json"}:
        raise ValueError(f"Reserved archive artifact path: {value!r}")
    return path


def _digest(path):
    sha256 = hashlib.sha256()
    size = 0
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            sha256.update(chunk)
            size += len(chunk)
    return {"sha256": sha256.hexdigest(), "size": size}


def _write_atomic(path, content):
    temporary = None
    try:
        with NamedTemporaryFile(dir=path.parent, prefix=f".{path.name}.", delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(content)
        temporary.replace(path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


@contextmanager
def _archive_lock(root):
    # The lock is released automatically when the process exits. Keeping this
    # small file avoids stale mkdir/PID locks after unexpected termination.
    with (root / ".archive.lock").open("a+b") as stream:
        if os.name == "nt":
            import msvcrt
            if stream.tell() == 0:
                stream.write(b"0")
                stream.flush()
            stream.seek(0)
            msvcrt.locking(stream.fileno(), msvcrt.LK_LOCK, 1)
            try:
                yield
            finally:
                stream.seek(0)
                msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            fcntl.flock(stream, fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(stream, fcntl.LOCK_UN)


class JsonRunArchive:
    """Publish fully written version directories and a newest-first JSON catalog."""

    SCHEMA_VERSION = 1

    def __init__(self, output_root, *, local_timezone="Europe/London"):
        self.output_root = Path(output_root)
        self.local_timezone = ZoneInfo(local_timezone)

    def _catalog_entries(self):
        entries = []
        for directory in sorted(self.output_root.iterdir()):
            if not directory.is_dir() or not _RUN_ID.fullmatch(directory.name):
                continue
            manifest_path = directory / "manifest.json"
            if not manifest_path.is_file():
                continue
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            if (manifest.get("schemaVersion") != self.SCHEMA_VERSION
                    or manifest.get("runId") != directory.name
                    or manifest.get("run") != "run.json"
                    or not (directory / "run.json").is_file()):
                raise ValueError(f"Inconsistent archive manifest: {manifest_path}")
            entry = {
                **manifest.get("catalog", {}),
                "runId": directory.name,
                "createdAt": manifest["createdAt"],
                "completedAt": manifest["completedAt"],
                "manifest": f"{directory.name}/manifest.json",
                "source": f"{directory.name}/run.json",
            }
            entries.append(entry)
        entries.sort(key=lambda entry: (entry["completedAt"], entry["runId"]), reverse=True)
        return entries

    def publish(self, *, payload, documents=None, files=None, metadata=None, catalog=None,
                created_at=None, completed_at=None):
        """Write a run. Paths in payload and documents are relative to its directory.

        The caller supplies data already captured from the same execution and exact
        output files to copy. The next index is generated only after all artifacts
        and their manifest have been written successfully.
        """
        created_at = created_at or datetime.now(timezone.utc)
        completed_at = completed_at or datetime.now(timezone.utc)
        created = _stamp(created_at)
        completed = _stamp(completed_at)
        if completed_at < created_at:
            raise ValueError("A run cannot finish before it started.")
        documents = documents or {}
        files = files or {}
        if set(documents) & set(files):
            raise ValueError("JSON documents and file artifacts must use distinct paths.")
        for name in (*documents, *files):
            _artifact_path(name)
        # Validate data before touching the public catalog.
        payload = normalize_json(payload)
        metadata = normalize_json(metadata or {})
        catalog = normalize_json(catalog or {})
        self.output_root.mkdir(parents=True, exist_ok=True)
        day = created_at.astimezone(self.local_timezone).strftime("%Y_%m_%d")

        with _archive_lock(self.output_root):
            # Read existing manifests before committing new files. An interrupted
            # or malformed archive should not introduce a partially indexed run.
            entries = self._catalog_entries()
            versions = [int(match.group(1)) for path in self.output_root.iterdir()
                        if (match := _RUN_ID.fullmatch(path.name)) and path.name.startswith(day + "_")]
            run_id = f"{day}_v{max(versions, default=0) + 1:03d}"
            destination = self.output_root / run_id
            with TemporaryDirectory(prefix=".run-", dir=self.output_root) as staging:
                staged = Path(staging)
                run = {**payload, "schemaVersion": self.SCHEMA_VERSION,
                       "runId": run_id, "createdAt": created, "completedAt": completed}
                for name, data in documents.items():
                    path = staged / _artifact_path(name)
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_bytes(_json_bytes(data))
                for name, source in files.items():
                    path = staged / _artifact_path(name)
                    path.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(source, path)
                (staged / "run.json").write_bytes(_json_bytes(run))
                artifacts = [
                    {"path": name, **_digest(staged / name)}
                    for name in sorted({"run.json", *documents, *files})
                ]
                manifest = {
                    "schemaVersion": self.SCHEMA_VERSION, "runId": run_id,
                    "createdAt": created, "completedAt": completed,
                    "run": "run.json", "metadata": metadata, "catalog": catalog,
                    "artifacts": artifacts,
                }
                (staged / "manifest.json").write_bytes(_json_bytes(manifest))
                entries.append({
                    **catalog, "runId": run_id, "createdAt": created, "completedAt": completed,
                    "manifest": f"{run_id}/manifest.json", "source": f"{run_id}/run.json",
                })
                entries.sort(key=lambda entry: (entry["completedAt"], entry["runId"]), reverse=True)
                index = {"schemaVersion": self.SCHEMA_VERSION,
                         "latestId": entries[0]["runId"], "runs": entries}
                index_content = _json_bytes(index)
                staged.rename(destination)

            # An interrupted index update can be recovered from the complete
            # directory on the next publication.
            _write_atomic(self.output_root / "index.json", index_content)
        return destination
