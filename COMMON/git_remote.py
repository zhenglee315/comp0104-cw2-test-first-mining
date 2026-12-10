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


def fetch_blob_batches(repo_path: str | Path, remote: str, oids: Sequence[str], *, check: bool,
                       timeout: float | None = None, noninteractive: bool = False) -> None:
    """Request missing blob IDs in bounded batches and leave branches, tags and FETCH_HEAD intact."""
    args = ["git", "-C", str(repo_path), "-c", "fetch.negotiationAlgorithm=noop", "fetch",
            "--no-tags", "--no-write-fetch-head", "--no-auto-maintenance", "--recurse-submodules=no",
            "--refmap=", "--stdin", "--", remote]
    for start in range(0, len(oids), 2048):
        request = "\n".join(oids[start:start + 2048]) + "\n"
        env = git_object_env(True)
        if noninteractive:
            env["GIT_TERMINAL_PROMPT"] = "0"
        subprocess.run(args, input=request.encode("ascii"), capture_output=True, check=check,
                       env=env, timeout=timeout)


def fetch_pr_refs(repo_path: str | Path, remote: str, numbers: Sequence[int]) -> bool:
    """Explicitly acquire only requested PR heads, without changing normal refs.

    A missing/deleted PR can fail a whole batch. Split such a batch to retain
    any available heads; the caller checks which local refs were acquired.
    Never force-update an existing PR ref or fetch unrelated branches/tags.
    Return False on a transport-wide error (do not retry every missing PR).
    """
    if any(type(number) is not int or number <= 0 for number in numbers):
        raise ValueError("PR numbers must be positive integers.")
    args = ["git", "-C", str(repo_path), "fetch", "--no-tags", "--no-write-fetch-head",
            "--no-auto-maintenance", "--recurse-submodules=no", "--refmap=", "--stdin", "--", remote]

    def existing() -> set[str]:
        result = subprocess.run(["git", "-C", str(repo_path), "for-each-ref", "--format=%(refname)", "refs/pr"],
                                capture_output=True, check=True, env=git_object_env(False))
        return set(os.fsdecode(result.stdout).splitlines())

    def fetch(batch: Sequence[int]) -> bool:
        # Some remote errors can occur after Git already created one of the
        # requested refs. Only retry destinations still absent locally.
        present = existing()
        batch = [n for n in batch if f"refs/pr/{n}" not in present]
        if not batch:
            return True
        refspecs = "".join(f"refs/pull/{n}/head:refs/pr/{n}\n" for n in batch)
        try:
            result = subprocess.run(
                args,
                input=refspecs.encode("ascii"),
                capture_output=True,
                # Git translates this diagnostic. Keep the error wording stable
                # so missing refs can be distinguished from transport failures.
                env={**git_object_env(True), "GIT_TERMINAL_PROMPT": "0", "LC_ALL": "C", "LANG": "C"},
                timeout=180,
            )
        except subprocess.TimeoutExpired:
            return False
        if not result.returncode:
            return True
        error = result.stderr.lower()
        # Only a missing individual ref justifies subdividing. DNS, auth,
        # transport and repository-wide failures must not cause N retries.
        if b"couldn't find remote ref" not in error and b"remote ref does not exist" not in error:
            return False
        if len(batch) > 1:
            middle = len(batch) // 2
            return fetch(batch[:middle]) and fetch(batch[middle:])
        return True

    unique = sorted(set(numbers))
    for start in range(0, len(unique), 64):
        if not fetch(unique[start:start + 64]):
            return False
    return True
