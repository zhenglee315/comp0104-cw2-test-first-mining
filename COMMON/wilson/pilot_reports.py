"""Write the RQ1 pilot evidence and summary reports."""

import csv
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory


FIELDS = (
    "repo",
    "test_path",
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
MATCH_STATUSES = ("Matched", "Unmatched", "Ambiguous")
TIMING_STATUSES = ("Before", "Same", "After", "Unclear")
REPORT_FILES = ("pairs.csv", "SUMMARY.md", "timing.png")


@dataclass
class RepositorySummary:
    repo: str
    snapshot: str
    matches: Counter[str]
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


def _write_summary(path: Path, summaries: list[RepositorySummary]) -> None:
    lines = [
        "# RQ1 pilot summary",
        "",
        "The pilot ranks Python test files at each pinned snapshot by the number "
        "of non-merge commits that changed their current pathname. It describes "
        "this ranked sample of tests present at the snapshot.",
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
        "The [per-file CSV](pairs.csv) records the pairing rules, addition commits "
        "and reasons for unresolved history. The [timing chart](timing.png) uses "
        "the same denominators as the relative timing table.",
        "",
    ]
    path.write_text("\n".join(lines), encoding="utf-8")


def _write_chart(path: Path, summaries: list[RepositorySummary]) -> None:
    import matplotlib

    matplotlib.use("Agg")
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


def write_reports(output_dir: Path, rows: list[dict[str, str | int]], snapshots: dict[str, str]) -> None:
    """Export the per-file CSV, summary Markdown and timing chart."""
    summaries = []
    for repo, snapshot in snapshots.items():
        repo_rows = [row for row in rows if row["repo"] == repo]
        matches = Counter(str(row["match_status"]) for row in repo_rows)
        timing = Counter(str(row["timing"]) for row in repo_rows if row["match_status"] == "Matched")
        summaries.append(RepositorySummary(repo, snapshot, matches, timing))

    output_dir.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output_dir) as directory:
        staging = Path(directory)
        with (staging / "pairs.csv").open("w", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=FIELDS, lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)
        _write_summary(staging / "SUMMARY.md", summaries)
        _write_chart(staging / "timing.png", summaries)
        for filename in REPORT_FILES:
            (staging / filename).replace(output_dir / filename)
