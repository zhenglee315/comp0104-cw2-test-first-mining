"""Write the RQ1 pilot evidence and summary reports."""

import csv
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory


FIELDS = (
    "repo",
    "test_path",
    "name_key",
    "history_commits",
    "match_status",
    "match_rule",
    "module_path",
    "candidates",
    "test_add_commit",
    "module_add_commit",
    "test_renames",
    "module_renames",
    "timing",
    "history_note",
)
LINK_FIELDS = (
    "repo",
    "test_path",
    "name_key",
    "match_status",
    "match_rule",
    "module_path",
    "candidates",
)
MATCH_STATUSES = ("Matched", "Unmatched", "Ambiguous")
MATCH_RULES = ("same_name", "name_as_path", "drop_last_word")
PAIRING_CATEGORIES = (*MATCH_RULES, "Unmatched", "Ambiguous")
TIMING_STATUSES = ("Before", "Same", "After", "Unclear")
REPORT_FILES = ("links.csv", "pairs.csv", "SUMMARY.md", "pairing.png", "timing.png")


@dataclass
class RepositorySummary:
    repo: str
    snapshot: str
    matches: Counter[str]
    rules: Counter[str]
    timing: Counter[str]

    @property
    def selected(self) -> int:
        return sum(self.matches.values())

    @property
    def known_origins(self) -> int:
        return sum(self.timing[status] for status in TIMING_STATUSES)


def _fraction(count: int, total: int) -> str:
    if total == 0:
        return "0/0 (unavailable)"
    return f"{count}/{total} ({count / total:.1%})"


def _table_row(*cells: str) -> str:
    return "| " + " | ".join(cell.replace("|", r"\|") for cell in cells) + " |"


def _write_summary(path: Path, summaries: list[RepositorySummary], limit: int | None) -> None:
    if limit is None:
        selection = "The analysis includes every eligible Python test file at each pinned snapshot."
    else:
        selection = (
            f"The analysis includes up to {limit} eligible Python test files per repository. "
            "It ranks files by the number of non-merge commits that changed their current pathname."
        )

    lines = [
        "# RQ1 analysis summary",
        "",
        selection,
        "",
        "## Snapshots",
        "",
        "| Repository | Pinned snapshot |",
        "| --- | --- |",
        *[_table_row(summary.repo, f"`{summary.snapshot}`") for summary in summaries],
        "",
        "## Pairing coverage",
        "",
        "Each pairing status uses the number of selected test files as its denominator. "
        "The unresolved history column uses the number of matched test files.",
        "",
        "| Repository | Selected tests | Matched | Unmatched | Ambiguous | Matched with unresolved history |",
        "| --- | ---: | ---: | ---: | ---: | ---: |",
    ]
    for summary in summaries:
        lines.append(
            _table_row(
                summary.repo,
                str(summary.selected),
                *[_fraction(summary.matches[status], summary.selected) for status in MATCH_STATUSES],
                _fraction(summary.timing["History unresolved"], summary.matches["Matched"]),
            )
        )

    lines += [
        "",
        "## Pairing rule counts",
        "",
        "Each test contributes one count. A successful pair is counted under its chosen rule. "
        "Unmatched and ambiguous tests are counted under their own statuses.",
        "",
        "The CSV's `name_key` is the test filename after removing `test_` or `_test` and the `.py` extension. "
        "These rules infer links from names and paths. Review source evidence, especially for `drop_last_word` matches.",
        "",
        "- `same_name` looks for a module with the normalized filename.",
        "- `name_as_path` uses underscores in the normalized name to match an actual module path.",
        "- `drop_last_word` tries the name after removing its final underscore-separated word in a corresponding directory.",
        "",
        "| Repository | same_name | name_as_path | drop_last_word | Unmatched | Ambiguous |",
        "| --- | ---: | ---: | ---: | ---: | ---: |",
    ]
    for summary in summaries:
        lines.append(
            _table_row(
                summary.repo,
                *[str(summary.rules[category]) for category in PAIRING_CATEGORIES],
            )
        )

    lines += [
        "",
        "## Relative timing",
        "",
        "Each percentage uses the matched pairs with two confirmed addition commits. "
        "Unclear means the two commits are on incomparable lines of ancestry.",
        "",
        "| Repository | Known origins | Before | Same | After | Unclear |",
        "| --- | ---: | ---: | ---: | ---: | ---: |",
    ]
    for summary in summaries:
        lines.append(
            _table_row(
                summary.repo,
                str(summary.known_origins),
                *[_fraction(summary.timing[status], summary.known_origins) for status in TIMING_STATUSES],
            )
        )

    lines += [
        "",
        "The [pairing CSV](links.csv) records each test's normalized name, candidates and outcome. "
        "The [pairing chart](pairing.png) shows counts for all selected tests.",
        "",
        "The [per-file CSV](pairs.csv) adds the two commit hashes and reasons for unresolved history. "
        "The [timing chart](timing.png) uses the same denominators as the relative timing table.",
        "",
    ]
    path.write_text("\n".join(lines), encoding="utf-8")


def _write_timing_chart(path: Path, summaries: list[RepositorySummary]) -> None:
    import matplotlib.pyplot as plt
    import seaborn as sns
    from matplotlib.ticker import PercentFormatter

    plotted = [summary for summary in summaries if summary.known_origins]
    missing = [summary.repo for summary in summaries if not summary.known_origins]

    with sns.axes_style("whitegrid"):
        figure, axis = plt.subplots(figsize=(9, 5), layout="constrained")
        try:
            axis.set_title("Relative timing of test and production file additions")
            if plotted:
                data = {"timing": [], "percentage": [], "repo": []}
                for summary in plotted:
                    for status in TIMING_STATUSES:
                        data["timing"].append(status)
                        data["percentage"].append(100 * summary.timing[status] / summary.known_origins)
                        data["repo"].append(summary.repo)
                sns.barplot(
                    data=data,
                    x="timing",
                    y="percentage",
                    hue="repo",
                    order=TIMING_STATUSES,
                    hue_order=[summary.repo for summary in plotted],
                    palette="colorblind",
                    errorbar=None,
                    ax=axis,
                )
                for bars, summary in zip(axis.containers, plotted, strict=True):
                    axis.bar_label(
                        bars,
                        labels=[
                            f"{summary.timing[status]}/{summary.known_origins}"
                            for status in TIMING_STATUSES
                        ],
                        padding=3,
                    )
                axis.yaxis.set_major_formatter(PercentFormatter())
                axis.set_ylim(0, 112)
                axis.set_yticks(range(0, 101, 20))
                axis.set_ylabel("Share of matched pairs with known origins")
                axis.set_xlabel("Timing category")
                axis.legend(title="Repository", loc="upper left", bbox_to_anchor=(1.01, 1))
                if missing:
                    figure.supxlabel("Timing unavailable for " + ", ".join(missing), fontsize=9)
            else:
                axis.set_axis_off()
                axis.text(
                    0.5, 0.5, "No matched pairs with two confirmed addition commits",
                    ha="center", va="center", transform=axis.transAxes,
                )
            figure.savefig(path, dpi=180)
        finally:
            plt.close(figure)


def _write_pairing_chart(path: Path, summaries: list[RepositorySummary]) -> None:
    import matplotlib.pyplot as plt
    import seaborn as sns
    from matplotlib.ticker import MaxNLocator

    with sns.axes_style("whitegrid"):
        figure, axis = plt.subplots(figsize=(10, 5), layout="constrained")
        try:
            axis.set_title("Test-to-module pairing by rule")
            if any(summary.selected for summary in summaries):
                data = {"category": [], "count": [], "repo": []}
                for summary in summaries:
                    for category in PAIRING_CATEGORIES:
                        data["category"].append(category)
                        data["count"].append(summary.rules[category])
                        data["repo"].append(summary.repo)
                sns.barplot(
                    data=data,
                    x="category",
                    y="count",
                    hue="repo",
                    order=PAIRING_CATEGORIES,
                    hue_order=[summary.repo for summary in summaries],
                    palette="colorblind",
                    errorbar=None,
                    ax=axis,
                )
                for bars, summary in zip(axis.containers, summaries, strict=True):
                    axis.bar_label(
                        bars,
                        labels=[str(summary.rules[category]) for category in PAIRING_CATEGORIES],
                        padding=3,
                    )
                axis.set_ylim(0, max(1, max(data["count"]) * 1.15))
                axis.yaxis.set_major_locator(MaxNLocator(integer=True))
                axis.set_ylabel("Number of test files")
                axis.set_xlabel("Pairing rule or status")
                axis.legend(title="Repository", loc="upper left", bbox_to_anchor=(1.01, 1))
            else:
                axis.set_axis_off()
                axis.text(
                    0.5, 0.5, "No eligible test files selected",
                    ha="center", va="center", transform=axis.transAxes,
                )
            figure.savefig(path, dpi=180)
        finally:
            plt.close(figure)


def _write_csv(
    path: Path, fields: tuple[str, ...], rows: list[dict[str, str | int]],
) -> None:
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields, extrasaction="ignore", lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def write_reports(
    output_dir: Path,
    rows: list[dict[str, str | int]],
    snapshots: dict[str, str],
    *,
    limit: int | None = None,
) -> None:
    """Export pairing and history evidence, a summary and two charts."""
    import matplotlib

    matplotlib.use("Agg")
    summaries = []
    for repo, snapshot in snapshots.items():
        repo_rows = [row for row in rows if row["repo"] == repo]
        matches = Counter(str(row["match_status"]) for row in repo_rows)
        matched_rows = [row for row in repo_rows if row["match_status"] == "Matched"]
        rules = Counter(str(row["match_rule"]) for row in matched_rows)
        for status in ("Unmatched", "Ambiguous"):
            rules[status] = matches[status]
        timing = Counter(str(row["timing"]) for row in matched_rows)
        summaries.append(RepositorySummary(repo, snapshot, matches, rules, timing))

    output_dir.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output_dir) as directory:
        staging = Path(directory)
        _write_csv(staging / "links.csv", LINK_FIELDS, rows)
        _write_csv(staging / "pairs.csv", FIELDS, rows)
        _write_summary(staging / "SUMMARY.md", summaries, limit)
        _write_pairing_chart(staging / "pairing.png", summaries)
        _write_timing_chart(staging / "timing.png", summaries)
        for filename in REPORT_FILES:
            (staging / filename).replace(output_dir / filename)
