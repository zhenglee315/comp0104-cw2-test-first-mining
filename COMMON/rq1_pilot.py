"""Select repositories by name and export their filename-discovered test-to-module relationships."""

import argparse
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
import os
from pathlib import Path
import subprocess
import sys

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from COMMON.tools_repo import RepoControl, RepoTestAnalysis
from Wilson.scripts.analysis_outputs import _csv_writer, rq1_csv_values, write_pairs_csv


def _clone(folder):
    def is_repo(path):
        return (path / ".git").exists() or ((path / "HEAD").is_file() and (path / "objects").is_dir())

    for path in (folder / "upstream.git", folder):
        if is_repo(path):
            return path
    nested = [p for p in folder.iterdir() if p.is_dir() and is_repo(p)]
    return nested[0] if len(nested) == 1 else None


def _pick(repositories):
    names = list(repositories)
    for number, name in enumerate(names, 1):
        print(f"{number}. {name}" + ("" if repositories[name] else " (clone unavailable)"))
    while True:
        try:
            choice = input("Repository number (0 to exit): ").strip()
        except EOFError:
            return []
        if choice == "0":
            return []
        if choice in {str(i) for i in range(1, len(names) + 1)}:
            name = names[int(choice) - 1]
            if repositories[name]:
                return [name]
        print("Choose a number with an available clone.")


def _analyze(job):
    name, path, revision, limit, remote, includes, target_basis = job
    analysis = RepoTestAnalysis(name, path, revision, remote=remote, production_include_folders=includes)
    paths = list(analysis.tests)
    if limit and paths:
        log = subprocess.check_output(["git", "-C", path, "log", "--no-merges", "--no-renames",
                                       "--name-only", "-z", "--format=format:", analysis.revision])
        selected = {os.fsencode(p) for p in paths}
        counts = Counter(p for p in log.split(b"\0") if p in selected)
        paths = sorted(paths, key=lambda p: (-counts[os.fsencode(p)], p))[:limit]
    # Keep the historical pilot CSV contract; the full Wilson runner owns the
    # versioned two-view PR analysis and its dedicated evidence ledger.
    summary, pairs = analysis.compare({"included": dict.fromkeys(paths, frozenset())}, include_pairs=True,
                                      target_basis=target_basis, pr_mode="off")
    return {"repo": name, "sha": analysis.revision, "mode": "included", **summary["included"]}, pairs


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", action="append", help="Repository folder under data/. May be repeated.")
    parser.add_argument("--revision", help="Git ref or SHA for a single repository (default: HEAD).")
    parser.add_argument("--remote", help="Configured Git remote for missing objects. By default each clone uses its own configuration.")
    parser.add_argument("--production-include-folder", action="append", default=[], metavar="PATH",
                        help="Allow an exact directory into the candidate module index. May be repeated.")
    parser.add_argument("--top", type=int, metavar="N", help="Take the N most frequently changed test paths.")
    parser.add_argument("--target-basis", choices=("origin", "snapshot"), default="snapshot",
                        help="Match the original test source or the source at the analysed snapshot (default).")
    args = parser.parse_args()
    if args.top is not None and args.top < 1:
        parser.error("--top must be positive")
    repositories = {p.name: _clone(p) for p in sorted(RepoControl.DATA_DIR.glob("*"))
                    if p.is_dir() and not p.name.startswith(".")}
    if not repositories:
        parser.error(f"No repositories found under {RepoControl.DATA_DIR}")
    names = list(dict.fromkeys(args.repo)) if args.repo else _pick(repositories)
    if not names:
        return 0
    if args.revision and len(names) != 1:
        parser.error("--revision requires exactly one repository")
    for name in names:
        if not repositories.get(name):
            parser.error(f"No unique local clone for {name}. Use data/<name>/upstream.git")
    jobs = [(name, repositories[name], args.revision or "HEAD", args.top, args.remote,
             args.production_include_folder, args.target_basis) for name in names]
    try:
        if len(jobs) == 1:
            results = [_analyze(jobs[0])]
        else:
            with ProcessPoolExecutor(max_workers=min(len(jobs), 2)) as pool:
                results = list(pool.map(_analyze, jobs))
        report = "rq1" if args.top is None else f"rq1-top-{args.top}"
        if args.target_basis == "origin":
            report += "-origin"
        output = Path(__file__).resolve().parents[1] / "Wilson/results" / report / "-and-".join(names)
        with _csv_writer(output / "summary.csv", ("repo", "sha", "mode", *RepoTestAnalysis.SUMMARY_FIELDS)) as writer:
            for summary, _ in results:
                writer.writerow(rq1_csv_values(summary))
        write_pairs_csv((row for _, pairs in results for row in pairs), output / "pairs.csv")
        print(f"Saved RQ1 results to {output}")
    except (ValueError, OSError, RuntimeError, subprocess.CalledProcessError) as exc:
        parser.exit(1, f"RQ1 analysis failed: {exc}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
