"""Choose a configured Git remote and fetch individual objects without updating refs."""

from collections.abc import Mapping, Sequence
import os
from pathlib import Path
import subprocess


def git_object_env(allow_fetch: bool, env: Mapping[str, str] | None = None) -> dict[str, str]:
    """Suppress lazy fetches and, when offline, deny every Git transport in this child process."""
    result = dict(os.environ if env is None else env)
    result["GIT_NO_LAZY_FETCH"] = "1"
    if not allow_fetch:
        result["GIT_ALLOW_PROTOCOL"] = ""
    return result


def resolve_remote(repo_path: str | Path, remote: str | None = None, *, promisor_only: bool = False) -> str | None:
    """Resolve an explicit name or infer an object source from the repository's config."""
    git = ["git", "-C", str(repo_path)]

    def read(*args: str) -> str:
        result = subprocess.run([*git, *args], capture_output=True, env=git_object_env(False))
        if result.returncode == 1:  # An unset config key or detached HEAD.
            return ""
        result.check_returncode()
        return os.fsdecode(result.stdout).removesuffix("\n")

    configured = set(read("remote").splitlines())
    if remote is not None:
        if remote not in configured:
            raise ValueError(f"Unknown Git remote {remote!r} in {repo_path}")
        return remote
    if not configured:
        return None
    preferred = read("config", "--get", "extensions.partialClone")
    if preferred in configured:
        return preferred
    entries = read("config", "--null", "--type=bool", "--get-regexp", r"^remote\..*\.promisor$")
    flags = dict(entry.split("\n", 1) for entry in entries.split("\0") if entry)
    candidates = {name for name in configured if flags.get(f"remote.{name}.promisor") == "true"}
    if not candidates and not promisor_only:
        candidates = configured
    if len(candidates) <= 1:
        return next(iter(candidates), None)
    head = read("symbolic-ref", "--quiet", "HEAD")
    if head.startswith("refs/heads/"):
        branch = head.removeprefix("refs/heads/")
        tracking = read("config", "--get", f"branch.{branch}.remote")
        if tracking in candidates:
            return tracking
    names = ", ".join(sorted(candidates))
    raise ValueError(f"Multiple Git remotes can supply objects for {repo_path}. Choose a remote from {names}.")


def fetch_blob_batches(repo_path: str | Path, remote: str, oids: Sequence[str], *, check: bool) -> None:
    """Request missing blob IDs in bounded batches and leave branches, tags and FETCH_HEAD intact."""
    args = ["git", "-C", str(repo_path), "-c", "fetch.negotiationAlgorithm=noop", "fetch",
            "--no-tags", "--no-write-fetch-head", "--no-auto-maintenance", "--recurse-submodules=no",
            "--refmap=", "--stdin", "--", remote]
    for start in range(0, len(oids), 2048):
        request = "\n".join(oids[start:start + 2048]) + "\n"
        subprocess.run(args, input=request.encode("ascii"), capture_output=True, check=check,
                       env=git_object_env(True))
