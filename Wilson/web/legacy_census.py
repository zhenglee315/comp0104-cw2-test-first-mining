"""Recover Figure 0 for legacy summaries from their exact local Git tree pins.

This is a legacy census recovery, not a new RQ1 mining run. No file content,
network fetch, or current HEAD is used; a missing pin leaves the chart unavailable.
New version archives capture Figure 0 directly during analysis instead.
"""
from __future__ import annotations

import json
from pathlib import Path
from subprocess import CalledProcessError
import sys
from tempfile import NamedTemporaryFile

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from COMMON.tools_repo import RepoControl
from Wilson.scripts.repository_analysis import RepositoryAnalysis
from Wilson.scripts.analysis_outputs import build_language_chart_data
from Wilson.web.update_data import _read_summary

WILSON_DIR = Path(__file__).resolve().parents[1]


def refresh_legacy_census(wilson_dir=WILSON_DIR):
    wilson = Path(wilson_dir).resolve()
    datasets = {}
    cached = {}
    available = set(RepoControl.available_repositories())
    for summary in sorted((wilson / "results").rglob("summary.csv")):
        folder = summary.parent.relative_to(wilson / "results")
        dataset_id = folder.as_posix() if folder.parts else "legacy-root"
        try:
            rows, _, languages = _read_summary(summary)
            pins = {}
            for row in rows:
                repo, sha = row["repo"], row["sha"]
                # Repo names refer only to the known local repository inventory.
                if repo not in available:
                    raise ValueError(f"No known local repository: {repo}")
                if repo in pins and pins[repo] != sha:
                    raise ValueError(f"Inconsistent pin for {repo}")
                pins[repo] = sha
            key = tuple(sorted(pins.items()))
            if key not in cached:
                cached[key] = RepositoryAnalysis(
                    repo=sorted(pins), revision=pins, allow_fetch=False
                ).language_composition()
            data = build_language_chart_data(cached[key], languages=languages)
            datasets[dataset_id] = {
                "repositories": [{"repo": repo, "sha": sha} for repo, sha in key],
                "data": data,
            }
        except (OSError, ValueError, KeyError, TypeError, RuntimeError, CalledProcessError) as error:
            print(f"[Wilson web] Legacy census unavailable for {dataset_id}: {error}")

    target = wilson / "web/data/legacy_census.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with NamedTemporaryFile(mode="w", encoding="utf-8", newline="\n", dir=target.parent,
                                prefix=".run-census-", suffix=".tmp", delete=False) as stream:
            temporary = Path(stream.name)
            json.dump({"schemaVersion": 1, "datasets": datasets}, stream, indent=2, sort_keys=True)
            stream.write("\n")
        temporary.replace(target)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    print(f"[Wilson web] Recovered {len(datasets)} exact pinned-tree legacy census dataset(s).")
    return datasets


if __name__ == "__main__":
    refresh_legacy_census()
