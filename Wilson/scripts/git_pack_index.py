"""Optional, offline Git multi-pack-index preparation for the local mining clones.

This adds/rebuilds only Git's lookup metadata; never fetch, repack, prune, expire
objects, rewrite refs or change the scientific input. Analysis can continue
with ordinary Git lookup if the installation or repository does not support it.
"""
from __future__ import annotations

import os
from pathlib import Path
import subprocess
from time import perf_counter


def prepare_multi_pack_index(repo_path, *, min_packs=64):
    """Prepare a large local clone, or return an explicit skip/failure status."""
    path = Path(repo_path)
    result = {"repository": path.parent.name, "status": "unavailable", "packs": None, "wallSeconds": None}
    start = perf_counter()
    env = {**os.environ, "GIT_NO_LAZY_FETCH": "1", "GIT_ALLOW_PROTOCOL": "",
           "GIT_OPTIONAL_LOCKS": "0"}
    def git(*args, check=True):
        return subprocess.run(["git", "-C", str(path), *args], env=env, capture_output=True,
                              text=True, check=check, timeout=60)
    try:
        if not path.is_dir():
            result["status"] = "missing_clone"
            return result
        # Only ordinary local object directories; never write into an alternate
        # object store selected through the caller's environment.
        if any(key in os.environ for key in ("GIT_DIR", "GIT_COMMON_DIR", "GIT_OBJECT_DIRECTORY",
                                              "GIT_ALTERNATE_OBJECT_DIRECTORIES")):
            result["status"] = "unsupported_environment"
            return result
        common = Path(git("rev-parse", "--path-format=absolute", "--git-common-dir").stdout.strip()).resolve()
        objects = common / "objects"
        pack_dir = objects / "pack"
        if (not pack_dir.is_dir() or objects.is_symlink() or pack_dir.is_symlink()
                or (objects / "info" / "alternates").exists()):
            result["status"] = "unsupported_storage"
            return result
        packs = len(list(pack_dir.glob("*.pack")))
        result["packs"] = packs
        if packs < min_packs:
            result["status"] = "small_pack_count"
            return result
        setting = git("config", "--type=bool", "--get", "core.multiPackIndex", check=False)
        if setting.returncode == 0 and setting.stdout.strip() == "false":
            result["status"] = "disabled_by_git_config"
            return result
        # Git does not rewrite an already-current index. This is safe to
        # repeat after a previous PR acquisition creates additional packs.
        git("multi-pack-index", "write", "--no-progress")
        result["status"] = "ready"
        return result
    except (OSError, ValueError, subprocess.SubprocessError):
        result["status"] = "unavailable"
        return result
    finally:
        result["wallSeconds"] = round(perf_counter() - start, 6)


def prepare_repositories(repos, data_dir, *, min_packs=64):
    """Prepare only the explicitly selected local repository clones."""
    outcomes = []
    for repo in repos:
        result = prepare_multi_pack_index(Path(data_dir) / repo / "upstream.git", min_packs=min_packs)
        outcomes.append(result)
        print(f"[GitIndex] {repo}: {result['status']}; packs={result['packs']}; "
              f"{result['wallSeconds']:.3f}s", flush=True)
    return outcomes
