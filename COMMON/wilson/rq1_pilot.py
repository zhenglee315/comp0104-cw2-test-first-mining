"""Pair Python tests and modules, then compare when Git records their additions."""

import argparse
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from functools import partial
from pathlib import Path

from git.exc import GitCommandError

from .git_history import GitHistory
from .pilot_reports import write_reports
from .python_matching import PythonMatching

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "data"
RESULTS = ROOT / "results"
PINNED_TIPS = {
    "apache-airflow": "3d1c11431dd33273b5971e257d51225fd2dbf4f2",
    "apache-beam": "dfa76d747fa258ed4b343b3630007be32cb768e0",
}


@dataclass(frozen=True)
class Source:
    folder: Path
    repository: Path | None
    message: str = ""


def is_repository(path: Path) -> bool:
    """Recognize a working copy, worktree, or bare Git clone."""
    return (path / ".git").exists() or (
        (path / "HEAD").is_file() and (path / "objects").is_dir()
    )


def discover_sources(data: Path) -> dict[str, Source]:
    sources = {}
    for folder in sorted(data.iterdir()):
        if folder.name.startswith(".") or not folder.is_dir():
            continue
        preferred = folder / "upstream.git"
        if is_repository(preferred):
            sources[folder.name] = Source(folder, preferred)
            continue
        if is_repository(folder):
            sources[folder.name] = Source(folder, folder)
            continue

        clones = [child for child in folder.iterdir() if child.is_dir() and is_repository(child)]
        if len(clones) == 1:
            sources[folder.name] = Source(folder, clones[0])
        elif clones:
            sources[folder.name] = Source(
                folder,
                None,
                "Multiple Git clones found. Name the intended bare clone upstream.git.",
            )
        else:
            sources[folder.name] = Source(
                folder,
                None,
                "No Git clone found. Clone the upstream repository into this folder first.",
            )
    return sources


def choose_source(sources: dict[str, Source]) -> Source | None:
    options = list(sources.values())
    while True:
        print("\nSelect a repository from data/:")
        for index, source in enumerate(options, start=1):
            status = "ready" if source.repository else source.message
            print(f"  {index}. {source.folder.name} ({status})")
        print("  0. Exit")
        try:
            selection = input("Repository number: ").strip()
        except EOFError:
            print()
            return None

        if selection == "0":
            return None
        if not selection.isascii() or not selection.isdecimal() or len(selection) > 6:
            print("Enter one of the displayed numbers.")
            continue

        index = int(selection) - 1
        if not 0 <= index < len(options):
            print("Enter one of the displayed numbers.")
            continue

        source = options[index]
        if source.repository is not None:
            return source
        print(f"{source.folder.name}: {source.message}")


def analyze(
    source: Source,
    requested_revision: str | None,
    limit: int | None,
) -> tuple[str, list[dict[str, str | int]]]:
    name = source.folder.name
    if source.repository is None:
        raise ValueError(f"{name}: {source.message}")

    revision = requested_revision or PINNED_TIPS.get(name, "HEAD")
    history = GitHistory(source.repository, revision)
    matcher = PythonMatching(name, history.python_paths())
    if not matcher.tests:
        raise ValueError(f"{name}: no Python test files matched the discovery rules at this revision.")

    selected = matcher.tests
    counts = history.touch_counts(selected)
    if limit is not None:
        selected = sorted(selected, key=lambda path: (-counts[path], path))[:limit]

    matches = [(test_path, matcher.match(test_path)) for test_path in selected]
    coverage = Counter(match.status for _, match in matches)
    print(
        f"{name}: paired {coverage['Matched']:,} of {len(matches):,} tests at {history.revision[:12]} "
        f"({coverage['Unmatched']:,} unmatched, {coverage['Ambiguous']:,} ambiguous).",
        flush=True,
    )

    traced = 0
    rows = []
    for test_path, match in matches:
        row = {
            "repo": name,
            "test_path": test_path,
            "name_key": match.name_key,
            "history_commits": counts[test_path],
            "match_status": match.status,
            "match_rule": match.rule,
            "module_path": match.module_path or "",
            "candidates": "; ".join(match.candidates),
            "test_add_commit": "",
            "module_add_commit": "",
            "test_renames": "",
            "module_renames": "",
            "timing": "",
            "history_note": "",
        }
        if match.module_path:
            test = history.origin(test_path)
            module = history.origin(match.module_path)
            row.update(
                test_add_commit=test.commit or "",
                module_add_commit=module.commit or "",
                test_renames=test.rename_count,
                module_renames=module.rename_count,
                timing=(
                    history.timing(test.commit, module.commit)
                    if test.commit and module.commit
                    else "History unresolved"
                ),
                history_note=f"Test: {test.reason} Module: {module.reason}",
            )
            traced += 1
            if traced == 1 or traced % 25 == 0 or traced == coverage["Matched"]:
                print(f"{name}: traced {traced:,}/{coverage['Matched']:,} matched pairs.", flush=True)
        rows.append(row)
    return history.revision, rows


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--repo", action="append", metavar="FOLDER",
        help="Select a data/ folder without the menu. Repeat to compare repositories.",
    )
    parser.add_argument(
        "--revision", metavar="REF",
        help="Override the snapshot commit when selecting one repository.",
    )
    parser.add_argument(
        "--top", type=int, metavar="N",
        help="Analyze only the N most frequently changed test paths for a pilot sample.",
    )
    args = parser.parse_args()
    if args.top is not None and args.top < 1:
        parser.error("--top must be a positive number.")

    if not DATA.is_dir():
        parser.error(f"Data directory not found: {DATA}")
    sources = discover_sources(DATA)
    if not sources:
        parser.error(f"No repository folders found under {DATA}")
    if args.repo:
        names = list(dict.fromkeys(args.repo))
        unknown = [name for name in names if name not in sources]
        if unknown:
            parser.error(f"Unknown data folder(s): {', '.join(unknown)}. Available: {', '.join(sources)}")
        selected = [sources[name] for name in names]
        for source in selected:
            if source.repository is None:
                parser.error(f"{source.folder.name}: {source.message}")
    else:
        source = choose_source(sources)
        if source is None:
            return 0
        selected = [source]

    if args.revision and len(selected) != 1:
        parser.error("--revision can only be used with one repository.")

    scope = "rq1-full" if args.top is None else f"rq1-top-{args.top}"
    output = RESULTS / scope / "-and-".join(source.folder.name for source in selected)
    analyze_source = partial(analyze, requested_revision=args.revision, limit=args.top)
    snapshots = {}
    rows = []
    try:
        with ThreadPoolExecutor(max_workers=min(len(selected), 2)) as executor:
            for source, result in zip(selected, executor.map(analyze_source, selected), strict=True):
                snapshot, selected_rows = result
                snapshots[source.folder.name] = snapshot
                rows.extend(selected_rows)
        write_reports(output, rows, snapshots, limit=args.top)
    except (ValueError, OSError, RuntimeError, GitCommandError) as error:
        print(f"Analysis failed: {error}", file=sys.stderr)
        return 1

    print(f"Saved {len(rows):,} test-file records and the reports to {output.relative_to(ROOT)}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
