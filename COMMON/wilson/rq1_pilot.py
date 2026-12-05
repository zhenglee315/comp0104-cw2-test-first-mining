"""Run the RQ1 pilot on Git clones stored under data/."""

import argparse
import sys
from dataclasses import dataclass
from pathlib import Path

from git.exc import GitCommandError

from .git_history import GitHistory
from .pilot_reports import write_reports
from .python_matching import PythonMatching

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "data"
RESULTS = ROOT / "results" / "rq1-pilot"
SAMPLE_SIZE = 20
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


def analyze(source: Source, requested_revision: str | None) -> tuple[str, list[dict[str, str | int]]]:
    name = source.folder.name
    if source.repository is None:
        raise ValueError(f"{name}: {source.message}")

    revision = requested_revision or PINNED_TIPS.get(name, "HEAD")
    history = GitHistory(source.repository, revision)
    matcher = PythonMatching(name, history.python_paths())

    print(f"{name}: ranking {len(matcher.tests):,} test files at {history.revision[:12]}.", flush=True)
    if not matcher.tests:
        raise ValueError(f"{name}: no Python test files matched the discovery rules at this revision.")

    counts = history.touch_counts(matcher.tests)
    selected = sorted(matcher.tests, key=lambda path: (-counts.get(path, 0), path))[:SAMPLE_SIZE]
    rows = []

    for index, test_path in enumerate(selected, start=1):
        print(f"{name}: tracing {index}/{len(selected)} {test_path}", flush=True)
        match = matcher.match(test_path)
        test = history.origin(test_path)
        module = history.origin(match.module_path) if match.module_path else None
        timing = ""
        notes = [f"Test: {test.reason}"]
        if module is not None:
            notes.append(f"Module: {module.reason}")
            timing = (
                history.timing(test.commit, module.commit)
                if test.commit and module.commit
                else "History unresolved"
            )

        rows.append({
            "repo": name,
            "test_path": test_path,
            "history_commits": counts.get(test_path, 0),
            "match_status": match.status,
            "match_rule": match.rule,
            "module_path": match.module_path or "",
            "candidates": "; ".join(match.candidates),
            "test_add_commit": test.commit or "",
            "module_add_commit": module.commit if module and module.commit else "",
            "test_renames": test.rename_count,
            "module_renames": module.rename_count if module else "",
            "timing": timing,
            "history_note": " ".join(notes),
        })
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
    args = parser.parse_args()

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

    output = RESULTS / "-and-".join(source.folder.name for source in selected)
    snapshots = {}
    rows = []
    try:
        for source in selected:
            snapshot, selected_rows = analyze(source, args.revision)
            snapshots[source.folder.name] = snapshot
            rows.extend(selected_rows)
        write_reports(output, rows, snapshots)
    except (ValueError, OSError, RuntimeError, GitCommandError) as error:
        print(f"Pilot failed: {error}", file=sys.stderr)
        return 1

    print(f"Saved {len(rows)} test-file records and the reports to {output.relative_to(ROOT)}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
