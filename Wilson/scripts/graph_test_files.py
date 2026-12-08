"""Generate selected test-file and test-function charts from repository snapshots."""
import argparse
import csv
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

from COMMON.tools_match import MatchTreeSitter, TestFileStatistics
from COMMON.tools_repo import RepoControl
from .main import RepositoryAnalysis


def collect_statistics(analysis: RepositoryAnalysis) -> list[dict]:
    """Collect aggregate rows from the central analysis cache for all repositories."""
    summaries = analysis.run()
    rows = []
    for repo, summary in summaries.items():
        statistics = summary["files"]
        row = {"repo": repo, "sha": analysis.repository_results[repo].revision,
               "total": sum(statistics.values()), **statistics,
               "test_functions": summary["test_functions"]}
        print(f"{repo}: {row['total']:,} files; {row['test_candidates']:,} test candidates; "
              f"{row['parse_errors']:,} parse errors; {row['incomplete_artifacts']:,} incomplete artifacts; "
              f"{row['test_functions']:,} candidate test functions", flush=True)
        rows.append(row)
    return rows


def graph_repositories(
    rows: list[dict], output_dir: Path, *, draw_files: bool = True,
    draw_functions: bool = False, draw_test_candidates: bool = True,
    draw_other_parsed: bool = True, draw_parse_errors: bool = True,
    draw_incomplete_artifacts: bool = True
) -> dict[str, Path]:
    """Save complete aggregate statistics and the selected charts."""
    output_dir.mkdir(parents=True, exist_ok=True)
    with (output_dir / "test_file_counts.csv").open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=(
            "repo", "sha", "total", "test_candidates", "other_parsed", "parse_errors",
            "incomplete_artifacts", "test_functions"
        ))
        writer.writeheader()
        writer.writerows(rows)

    statistics = {
        row["repo"]: {
            "files": {key: row[key] for key in TestFileStatistics.__annotations__},
            "test_functions": row["test_functions"]
        }
        for row in rows
    }
    figures = MatchTreeSitter.graph_results(
        statistics, draw_files=draw_files, draw_functions=draw_functions,
        draw_test_candidates=draw_test_candidates, draw_other_parsed=draw_other_parsed,
        draw_parse_errors=draw_parse_errors, draw_incomplete_artifacts=draw_incomplete_artifacts,
        output_dir=output_dir
    )
    filenames = {"files": "test_file_counts.png", "functions": "test_function_counts.png"}
    paths = {}
    for kind, figure in figures.items():
        plt.close(figure)
        paths[kind] = output_dir / filenames[kind]
    return paths


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", action="append", choices=RepoControl.available_repositories(),
                        help="Select a repository; repeat to compare several (default: all local repositories).")
    parser.add_argument("--jobs", type=int, default=3, help="Maximum number of concurrent scans.")
    parser.add_argument("--remote", help="Configured Git remote for missing objects (default: select per clone).")
    exclusion_options = parser.add_mutually_exclusive_group()
    exclusion_options.add_argument("--no-exclusions", dest="exclude_folders", action="store_const", const=[],
                                   help="Disable automatic folder exclusions and scan all supported files.")
    exclusion_options.add_argument("--exclude-folder", dest="exclude_folders", action="append", metavar="PATH",
                                   help="Manually exclude a repository-relative folder; repeat as needed. "
                                        "Applies to each selected repository instead of automatic exclusions.")
    parser.add_argument("--output-dir", type=Path, default=Path("Wilson/results"))
    parser.add_argument("--draw-files", action=argparse.BooleanOptionalAction, default=True,
                        help="Draw the file classification chart.")
    parser.add_argument("--draw-functions", action=argparse.BooleanOptionalAction, default=False,
                        help="Draw the candidate test function chart.")
    parser.add_argument("--draw-test-candidates", action=argparse.BooleanOptionalAction, default=True)
    parser.add_argument("--draw-other-parsed", action=argparse.BooleanOptionalAction, default=True)
    parser.add_argument("--draw-parse-errors", action=argparse.BooleanOptionalAction, default=True)
    parser.add_argument("--draw-incomplete-artifacts", action=argparse.BooleanOptionalAction, default=True)
    args = parser.parse_args()
    if args.jobs < 1:
        parser.error("--jobs must be positive.")

    analysis = RepositoryAnalysis(repo=args.repo, batch=True, max_workers=args.jobs,
                                  exclude_folders=args.exclude_folders, remote=args.remote)
    rows = collect_statistics(analysis)
    paths = graph_repositories(
        rows, args.output_dir, draw_files=args.draw_files, draw_functions=args.draw_functions,
        draw_test_candidates=args.draw_test_candidates, draw_other_parsed=args.draw_other_parsed,
        draw_parse_errors=args.draw_parse_errors, draw_incomplete_artifacts=args.draw_incomplete_artifacts
    )
    for kind, path in paths.items():
        print(f"Saved {kind} chart: {path}")


if __name__ == "__main__":
    main()
