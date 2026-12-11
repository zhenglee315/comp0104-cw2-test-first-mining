"""Write compact repository summaries and render Seaborn comparison charts."""

import csv
import json
from collections import Counter
from contextlib import contextmanager
from numbers import Integral
from pathlib import Path
from tempfile import NamedTemporaryFile

from COMMON.tools_match import MatchTreeSitter
from COMMON.tools_repo import RepoTestAnalysis
from COMMON.research_scope import research_rule_counts


SCOPE_FIELDS = ("scope_status", "scope_rules", "scope_notes", "excluded_in_both", "excluded_only_in_mode",
                "pytest_unit_items", "pytest_non_unit_items", "pytest_unknown_items", "pytest_mixed_files",
                "research_scope_excluded_files", "research_scope_rules")


FIGURE_OUTPUTS = {
    "languages": ("figure_0", "repository_language_composition.png"),
    "files": ("figure_1", "test_file_counts.png"),
    "exclusions": ("figure_2", "folder_exclusion_counts.png"),
    "test_exclusions": ("figure_3", "test_file_exclusion_counts.png"),
    "rq1_matching": ("figure_4", "rq1_matching_by_exclusion_mode.png"),
    "rq1_timing": ("figure_5", "rq1_timing_by_exclusion_mode.png"),
    "baseline_matching": ("figure_6", "rq1_baseline_matching_by_exclusion_mode.png"),
    "baseline_timing": ("figure_7", "rq1_baseline_timing_by_exclusion_mode.png"),
    "pair_git_timing": ("figure_8", "rq1_pair_git_timing.png"),
    "pair_pr_adjusted_timing": ("figure_9", "rq1_pair_pr_adjusted_timing.png"),
    "vic_original_matching": ("figure_10", "vic_original_matching.png"),
    "vic_original_timing": ("figure_11", "vic_original_timing.png"),
}


def _chart_row(repo, categories, values, **metadata):
    """Keep measured zeroes distinct from missing measurements."""
    available = values is not None
    if available and any(isinstance(values[key], bool) or not isinstance(values[key], Integral)
                         or values[key] < 0 for key in categories):
        raise ValueError(f"Expected nonnegative integer counts for {repo}.")
    counts = {key: int(values[key]) if available else None for key in categories}
    return {"repo": repo, **metadata, "values": counts,
            "total": sum(counts.values()) if available else None, "available": available}


def _chart_data(figure_id, kind, categories, rows, **metadata):
    return {
        "schemaVersion": 1, "id": figure_id, "kind": kind, "unit": "files",
        "categories": list(categories), "rows": rows, **metadata,
    }


def _capture_chart(charts, figure_id, kind, categories, rows, **metadata):
    if charts is not None:
        charts[figure_id] = _chart_data(figure_id, kind, categories, rows, **metadata)


def capture_test_file_chart(charts, statistics, discovery_counts):
    """Normalize the exact statistics supplied to MatchTreeSitter.graph_test_files."""
    if charts is None:
        return
    categories = ["other_parsed", "test_candidates", "parse_errors", "incomplete_artifacts"]
    if discovery_counts is not None:
        categories[1:2] = [key for key, *_ in MatchTreeSitter.GRAPH_DISCOVERY_CATEGORIES]
    rows = []
    for repo, values in statistics.items():
        counts = dict(values)
        if discovery_counts is not None:
            counts.update(discovery_counts[repo])
        rows.append(_chart_row(repo, categories, counts, candidates=values["test_candidates"]))
    _capture_chart(charts, "files", "stacked", categories, rows)


def discovery_source(record):
    """Report the detectors that admitted this path to the candidate count."""
    return MatchTreeSitter.discovery_source(record)


def _scope_summary(result, mode, configured, include_discovery):
    report = result.exclusion_report or {}
    status = report.get("status", "unknown")
    if mode == "included":
        status = "baseline"
    elif mode == "manual":
        if not configured:
            status = "not_configured"
        elif status == "disabled":
            status = "configured_empty"
    # Many class-specific rules share the same build declarations. Store the source
    # once per rule and retain all affected paths for reproducibility.
    groups = {}
    for row in report.get("folders", []):
        key = (row["source"], row["reason"], row.get("kind", "folder"))
        group = groups.setdefault(key, {"source": key[0], "reason": key[1], "kind": key[2], "targets": []})
        target = {"path": row["folder"], "eligible": row["skipped_files"]}
        if row.get("also_supported_by"):
            target["also_supported_by"] = row["also_supported_by"]
        group["targets"].append(target)
    item_counts = Counter()
    mixed = 0
    for record in result.records:
        items = record.get("pytest_items", {})
        item_counts.update(value for name, value in items.items() if "<" not in name)
        mixed += {"unit", "non_unit"}.issubset(items.values())
    # Test-only research selection is orthogonal to discovered source-file counts.
    # It is evaluated first; candidates already removed by the folder policy are not
    # counted again. Rules with no candidates are still recorded for provenance.
    research = research_rule_counts(
        (record["path"] for record in result.records
         if MatchTreeSitter._file_status(record) == "test_candidates"),
        getattr(result, "research_exclusions", ()),
    )
    data = {"scope_status": status, "scope_rules": json.dumps(list(groups.values()), ensure_ascii=True),
            "scope_notes": json.dumps(report.get("notes", []), ensure_ascii=True),
            "research_scope_excluded_files": sum(rule["excluded_files"] for rule in research),
            "research_scope_rules": json.dumps(research, ensure_ascii=True)}
    if item_counts:
        data.update({f"pytest_{kind}_items": item_counts[kind] for kind in ("unit", "non_unit", "unknown")})
        data["pytest_mixed_files"] = mixed
    if include_discovery:
        data.update(patterns=json.dumps(result.patterns), test_folders=json.dumps(result.test_folders),
                    **MatchTreeSitter.discovery_counts(result.records))
    return data


@contextmanager
def _csv_writer(path, fields):
    """Publish a complete report only after every row has been written."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with NamedTemporaryFile(mode="w", encoding="utf-8", newline="", dir=path.parent,
                                prefix=f".{path.name}.", suffix=".tmp", delete=False) as stream:
            temporary = Path(stream.name)
            writer = csv.DictWriter(stream, fieldnames=fields)
            writer.writeheader()
            yield writer
        temporary.replace(path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def rq1_csv_values(summary):
    """Keep nested counts and evidence machine-readable in both RQ1 summary writers."""
    return {
        key: json.dumps(value, sort_keys=key == "rq1_recovered_modules") if isinstance(value, dict) else value
        for key, value in summary.items()
    }


def write_summary_csv(active, comparison, output_path, *, manual_configured=None, rq1=None, row_sink=None):
    """Write cached summaries; optionally retain their original typed RQ1 metrics for JSON."""
    path = Path(output_path)
    fields = ("repo", "sha", "mode", "active", "total", "test_candidates", "other_parsed",
              "parse_errors", "incomplete_artifacts", "test_functions", "excluded_files", *SCOPE_FIELDS)
    include_discovery = any(result.patterns for result in active.values())
    include_languages = any(result.languages is not None for result in active.values())
    if include_languages:
        fields += ("languages",)
    if include_discovery:
        fields += ("patterns", "test_folders", "tree_sitter_only", "pattern_only", "both_detectors")
    if rq1:
        fields += (*RepoTestAnalysis.SUMMARY_FIELDS, "rq1_scope_excluded_files")
        if any("rq1_recovered_modules" in row for modes in rq1.values() for row in modes.values()):
            fields += ("rq1_recovered_modules",)
        if any("rq1_name_baseline" in row for modes in rq1.values() for row in modes.values()):
            fields += ("rq1_name_baseline",)
        if any("rq1_vic_original" in row for modes in rq1.values() for row in modes.values()):
            fields += ("rq1_vic_original",)
        if any("rq1_vic_hybrid" in row for modes in rq1.values() for row in modes.values()):
            fields += ("rq1_vic_hybrid",)
        if any("rq1_pr_timing" in row for modes in rq1.values() for row in modes.values()):
            fields += ("rq1_pr_timing",)
    with _csv_writer(path, fields) as writer:
        for name, modes in comparison.items():
            baseline = sum(modes["included"].statistics["files"].values())
            configured = (manual_configured or {}).get(name, False)
            excluded = {}
            if configured:
                original = {r["path"] for r in modes["included"].records}
                for mode in ("automatic", "manual"):
                    excluded[mode] = original.difference(r["path"] for r in modes[mode].records)
                both = len(excluded["automatic"] & excluded["manual"])
            selected = active[name]
            if not any(result is selected for result in modes.values()):
                modes = {**modes, "active": selected}
            for mode, result in modes.items():
                files = result.statistics["files"]
                total = sum(files.values())
                extra = _scope_summary(result, mode, configured, include_discovery)
                if include_languages:
                    # Record normalized language names, with null representing unrestricted discovery.
                    extra["languages"] = json.dumps(result.languages)
                if mode in excluded:
                    extra.update(excluded_in_both=both, excluded_only_in_mode=len(excluded[mode]) - both)
                original_rq1 = rq1[name].get(mode, {"rq1_status": "not_compared"}) if rq1 else {}
                if rq1:
                    extra.update(rq1_csv_values(original_rq1))
                    if extra.get("rq1_selected") is not None:
                        extra["rq1_scope_excluded_files"] = files["test_candidates"] - int(extra["rq1_selected"])
                row = {"repo": name, "sha": result.revision, "mode": mode,
                       "active": result is selected, "total": total, **files,
                       "test_functions": result.statistics["test_functions"],
                       "excluded_files": baseline - total, **extra}
                writer.writerow(row)
                if row_sink is not None:
                    # No CSV round-trip or extra mining: preserve the actual nested
                    # counters before their serialization for the same-run flow ledger.
                    row_sink.append({**row, **original_rq1})
    print(f"[RepositoryAnalysis] Summary CSV exported: {path}", flush=True)
    return path


def write_pairs_csv(rows, output_path, *, include_discovery=False):
    """Write one row per repository, selection mode and eligible test file."""
    path = Path(output_path)
    if not isinstance(rows, (list, tuple)):
        rows = tuple(rows)
    fields = RepoTestAnalysis.PAIR_FIELDS
    if include_discovery:
        fields += ("discovery_source",)
    if any("name_baseline" in row for row in rows):
        fields += ("name_baseline",)
    if any("vic_hybrid" in row for row in rows):
        fields += ("vic_hybrid",)
    with _csv_writer(path, fields) as writer:
        writer.writerows(rows)
    print(f"[RepositoryAnalysis] RQ1 pairs CSV exported: {path}", flush=True)
    return path


def read_pairs_json_rows(path):
    """Normalize the saved pair evidence without flattening nested JSON fields."""
    nested = {
        "module_paths", "candidate_paths", "evidence", "module_results",
        "snapshot_module_paths", "snapshot_module_results", "subsequent_target_evidence",
        "name_baseline", "vic_hybrid",
    }
    rows = []
    with Path(path).open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream, strict=True)
        if not reader.fieldnames or len(reader.fieldnames) != len(set(reader.fieldnames)):
            raise ValueError("Missing or duplicate pair CSV fields.")
        for source in reader:
            if None in source or any(value is None for value in source.values()):
                raise ValueError("Truncated or malformed pair CSV row.")
            row = {}
            for key, value in source.items():
                if value == "":
                    row[key] = None
                elif key in nested:
                    row[key] = json.loads(value)
                elif key == "target_evidence_complete":
                    if value.lower() not in {"true", "false"}:
                        raise ValueError(f"Invalid pair evidence flag: {value!r}")
                    row[key] = value.lower() == "true"
                else:
                    row[key] = value
            rows.append(row)
    return rows


# Keep the same colors regardless of which languages or repositories are represented.
_LANGUAGE_COLORS = {
    "python": ("Python", "#376C9D"),
    "java": ("Java", "#D9783D"),
    "scala": ("Scala", "#AF4B5D"),
    "javascript": ("JavaScript", "#E9C55E"),
    "typescript": ("TypeScript", "#7862AF"),
    "go": ("Go", "#44A5A8"),
    "c": ("C", "#6D7784"),
    "cpp": ("C++", "#526193"),
    "rust": ("Rust", "#A86747"),
    "dart": ("Dart", "#90BDD4"),
    "kotlin": ("Kotlin", "#B98AC4"),
    "r": ("R", "#87AC65"),
    "other": ("Other", "#C9CED3"),
}


def build_language_chart_data(results, languages=None):
    """Normalize full pinned repository counts independently of discovery scope."""
    def language_key(language):
        key = language.lower()
        return {"tsx": "typescript", "jsx": "javascript", "c++": "cpp"}.get(key, key)

    chosen = {language_key(language) for language in languages or ()}
    counts = {}
    for name, values in results.items():
        row = Counter()
        for language, count in values.items():
            key = language_key(language)
            if count < 0:
                raise ValueError(f"Negative language file count for {name} ({language}).")
            row[key if key in _LANGUAGE_COLORS else "other"] += count
        counts[name] = row
    categories = [key for key in _LANGUAGE_COLORS
                  if key in chosen or any(row[key] for row in counts.values()) or key == "other"]
    return _chart_data("languages", "stacked", categories,
                       [_chart_row(name, categories, row) for name, row in counts.items()],
                       selectedLanguages=sorted(chosen) or None)


def plot_language_composition(results, output_path=None, *, languages=None, charts=None):
    """Show full pinned-tree file counts by language, independently of test discovery scope."""
    import seaborn as sns
    from matplotlib import pyplot as plt
    from matplotlib.colors import to_rgb
    from matplotlib.ticker import MaxNLocator, StrMethodFormatter

    chart = build_language_chart_data(results, languages)
    counts = {row["repo"]: row["values"] for row in chart["rows"]}
    names = list(counts)
    chosen = set(chart["selectedLanguages"] or ())
    categories = chart["categories"]
    totals = [row["total"] for row in chart["rows"]]
    maximum = max(1, max(totals, default=0))
    if charts is not None:
        charts["languages"] = chart

    def foreground(color):
        # WCAG relative luminance for legible labels on both dark and light segments.
        r, g, b = (v / 12.92 if v <= .04045 else ((v + .055) / 1.055) ** 2.4 for v in to_rgb(color))
        return "white" if .2126 * r + .7152 * g + .0722 * b < .179 else "#162631"

    with sns.axes_style("whitegrid"), sns.plotting_context("notebook"):
        figure, (ax, details) = plt.subplots(
            2, figsize=(max(11, 2.8 + .86 * len(categories)), max(5.0, 3.7 + .68 * len(names))),
            height_ratios=(max(1.8, .45 * len(names)), max(.65, .25 * (len(names) + 1))),
            layout="constrained",
        )
        left = [0] * len(names)
        positions = range(len(names))
        for key in categories:
            label, color = _LANGUAGE_COLORS[key]
            values = [counts[name][key] for name in names]
            selected = key in chosen
            ink = foreground(color)
            bars = ax.barh(positions, values, left=left, height=.62, color=color, label=label,
                           edgecolor=ink if selected else "white", linewidth=.55,
                           hatch="//" if selected else None)
            ax.bar_label(bars, labels=[f"{n:,}" if n >= maximum * .065 else "" for n in values],
                         label_type="center", fontsize=9, fontweight="bold", color=ink,
                         bbox={"facecolor": color, "edgecolor": "none", "pad": 1.0} if selected else None)
            left = [base + value for base, value in zip(left, values)]
        for position, total in enumerate(totals):
            ax.annotate(f"{total:,}", (total, position), xytext=(6, 0), textcoords="offset points",
                        ha="left", va="center", fontsize=10, fontweight="bold", color="#243645")
        ax.set_yticks(positions, names)
        ax.invert_yaxis()
        ax.set_xlim(0, maximum * 1.15)
        ax.set_xlabel("Tracked regular files")
        ax.xaxis.set_major_locator(MaxNLocator(nbins=8, integer=True))
        ax.xaxis.set_major_formatter(StrMethodFormatter("{x:,.0f}"))
        ax.grid(axis="y", visible=False)
        ax.set_axisbelow(True)
        ax.tick_params(axis="y", length=0, labelsize=10)
        ax.legend(loc="lower center", bbox_to_anchor=(.5, 1.02), ncol=min(7, len(categories)),
                  frameon=False, fontsize=9, columnspacing=1.2, handlelength=1.4)
        sns.despine(ax=ax, left=True)
        figure.suptitle("Repository language composition", fontsize=16, fontweight="bold")
        ax.set_title("Full pinned snapshot • before language, folder or test selection", fontsize=10,
                     color="#515B66", pad=44 if len(categories) > 7 else 27)

        # A detail matrix keeps all small language counts legible without squeezing text
        # into narrow segments. Use the same colors in headers as in the stacked bars.
        details.axis("off")
        if names:
            table = details.table(
                cellText=[[name, *[f"{row[key]:,}" for key in categories], f"{sum(row.values()):,}"]
                          for name, row in counts.items()],
                colLabels=["Repository", *[_LANGUAGE_COLORS[key][0] for key in categories], "Total"],
                cellLoc="right", colLoc="center", loc="center", bbox=(0, 0, 1, 1),
                colWidths=[.19, *([.73 / len(categories)] * len(categories)), .08],
            )
            table.auto_set_font_size(False)
            table.set_fontsize(8)
            for (row, col), cell in table.get_celld().items():
                cell.set_linewidth(.6)
                cell.set_edgecolor("white")
                if row == 0 and 1 <= col <= len(categories):
                    color = _LANGUAGE_COLORS[categories[col - 1]][1]
                    cell.set_facecolor(color)
                    cell.set_text_props(color=foreground(color), fontweight="bold")
                else:
                    cell.set_facecolor("#E9EDF1" if row == 0 or col in (0, len(categories) + 1)
                                       else "#F5F7F8" if row % 2 else "#E9EDF1")
                    cell.set_text_props(color="#243645", fontweight="bold" if row == 0 or col == len(categories) + 1
                                        else "normal")
                    if col == 0:
                        cell.set_text_props(ha="left")
        else:
            details.text(.5, .5, "No repositories available", ha="center", va="center", color="#515B66")
        note = ("Language inferred from file extensions. Other = all remaining tracked regular files "
                "(including non-code files and unsupported extensions).")
        if chosen:
            names_selected = [_LANGUAGE_COLORS[key][0] for key in _LANGUAGE_COLORS if key in chosen]
            note += "\nHatched segments = selected discovery languages (" + ", ".join(names_selected) + ")."
        figure.supxlabel(note, fontsize=9, color="#515B66")

    if output_path is not None:
        path = Path(output_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        figure.savefig(path, dpi=220, bbox_inches="tight")
    print("[RepositoryAnalysis] Repository language composition chart generated.", flush=True)
    return figure


def plot_exclusion_comparison(results, output_path=None, manual_configured=None, *, charts=None):
    """Render retained source file counts from the collected mode results."""
    import seaborn as sns
    from matplotlib import pyplot as plt
    from matplotlib.ticker import StrMethodFormatter

    categories = ("No exclusions", "Automatic exclusions", "Manual exclusions")
    rows = [
        {"repo": name, "mode": mode, "scope": category, "files": sum(modes[mode].statistics["files"].values())}
        for name, modes in results.items()
        for mode, category in zip(("included", "automatic", "manual"), categories)
    ]
    if charts is not None:
        _capture_chart(charts, "exclusions", "grouped", ("retained",), [
            _chart_row(row["repo"], ("retained",), {"retained": row["files"]},
                       mode=row["mode"],
                       manualConfigured=(manual_configured or {}).get(row["repo"]))
            for row in rows
        ])

    with sns.axes_style("whitegrid"), sns.plotting_context("notebook"):
        palette = dict(zip(categories, MatchTreeSitter.GRAPH_PALETTE[1:]))
        figure, ax = plt.subplots(figsize=(max(8, 2.2 * len(results)), 6.8), layout="constrained")
        sns.barplot(
            data={key: [row[key] for row in rows] for key in ("repo", "scope", "files")},
            x="repo", y="files", hue="scope", order=list(results), hue_order=categories,
            palette=palette, saturation=1, errorbar=None, width=0.8, ax=ax,
        )
        for bars in ax.containers:
            ax.bar_label(bars, labels=[f"{bar.get_height():,.0f}" for bar in bars],
                         padding=4, fontsize=9, fontweight="bold")
        missing = [i for i, name in enumerate(results) if (manual_configured or {}).get(name) is False]
        for index in missing:
            ax.containers[2][index].set_hatch("//")
        ax.set_title("Scan exclusion results by repository", fontsize=15, fontweight="bold", pad=42)
        ax.set_ylabel("Analyzed source files")
        ax.set_xlabel("")
        ax.set_ylim(0, max(1, max(row["files"] for row in rows)) * 1.2)
        ax.yaxis.set_major_formatter(StrMethodFormatter("{x:,.0f}"))
        ax.tick_params(axis="x", rotation=90)
        ax.grid(axis="x", visible=False)
        ax.set_axisbelow(True)
        ax.legend(loc="lower center", bbox_to_anchor=(0.5, 1.015), ncol=3,
                  frameon=False, fontsize=10, title=None)
        if missing:
            ax.get_legend().get_texts()[2].set_text("Manual exclusions (hatched = unset)")
        sns.despine(ax=ax, left=True)

    if output_path is not None:
        path = Path(output_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        figure.savefig(path, dpi=220, bbox_inches="tight")
    print("[RepositoryAnalysis] Scan exclusion chart generated.", flush=True)
    return figure


def plot_stacked_exclusion_comparison(results, output_path=None, manual_configured=None, *, charts=None):
    """Draw file classifications and detector overlap in the three exclusion modes."""
    import seaborn as sns
    from matplotlib import pyplot as plt
    from matplotlib.ticker import StrMethodFormatter

    scopes = ("included", "automatic", "manual")
    bars = [(name, scope, modes[scope])
            for name, modes in results.items() for scope in scopes]
    split = any(getattr(result, "patterns", ()) for _, _, result in bars)
    categories = [
        ("other_parsed", "Others", MatchTreeSitter.GRAPH_PALETTE[0], "#243645", "others"),
        ("test_candidates", "Test files", MatchTreeSitter.GRAPH_PALETTE[1],
         MatchTreeSitter.GRAPH_TEST_COLOR, "tests"),
        ("parse_errors", "Parse errors", MatchTreeSitter.GRAPH_PALETTE[2],
         MatchTreeSitter.GRAPH_WARNING_COLOR, "errors"),
        ("incomplete_artifacts", "Incomplete files", MatchTreeSitter.GRAPH_PALETTE[3],
         MatchTreeSitter.GRAPH_WARNING_COLOR, "incomp."),
    ]
    if split:
        categories[1:2] = MatchTreeSitter.GRAPH_DISCOVERY_CATEGORIES
    category_labels = [label for _, label, _, _, _ in categories]
    highlight_colors = {key: color for key, _, _, color, _ in categories if key != "other_parsed"}
    identifiers = [f"{index}:{name}:{scope}" for index, (name, scope, _) in enumerate(bars)]
    files = []
    test_totals = []
    for _, _, result in bars:
        values = result.statistics["files"].copy()
        test_totals.append(values["test_candidates"])
        if split:
            discovery = MatchTreeSitter.discovery_counts(result.records)
            if sum(discovery.values()) != values["test_candidates"]:
                raise ValueError("Detector counts must sum to the number of candidate test files.")
            values.update(discovery)
        files.append(values)
    counts = [[values[key] for values in files] for key, _, _, _, _ in categories]
    totals = [sum(values) for values in zip(*counts)]
    if charts is not None:
        keys = [key for key, *_ in categories]
        _capture_chart(charts, "test_exclusions", "stacked", keys, [
            _chart_row(name, keys, values, mode=mode,
                       candidates=values["test_candidates"],
                       manualConfigured=(manual_configured or {}).get(name))
            for (name, mode, _), values in zip(bars, files)
        ])
    maximum = max(1, max(totals))
    minimum_label = maximum * 0.05

    with sns.axes_style("whitegrid"), sns.plotting_context("notebook"):
        figure, ax = plt.subplots(figsize=(max(10, 3.15 * len(results)), 8.5 if split else 7.2),
                                  layout="constrained")
        sns.histplot(
            data={
                "bar": identifiers * len(categories),
                "category": [label for label in category_labels for _ in bars],
                "count": [value for layer in counts for value in layer],
            },
            x="bar", hue="category", weights="count", stat="count", discrete=True,
            multiple="stack", hue_order=category_labels[::-1],
            palette={label: fill for _, label, fill, _, _ in categories},
            shrink=0.74, alpha=1, linewidth=0, legend=False, ax=ax,
        )
        for (key, _, _, _, _), container, values in zip(categories, ax.containers, counts):
            ax.bar_label(container, labels=[f"{n:,}" if n >= minimum_label else "" for n in values],
                         label_type="center", color=highlight_colors.get(key, "#243645"),
                         fontsize=8, fontweight="bold")
        for position, total in enumerate(totals):
            details = [(key, f"{values[position]:,} {label}")
                       for (key, _, _, _, label), values in zip(categories, counts)
                       if 0 < values[position] < minimum_label]
            for offset, (key, detail) in enumerate(reversed(details)):
                ax.annotate(detail, (position, total), xytext=(0, 4 + 9 * offset),
                            textcoords="offset points", ha="center", va="bottom",
                            fontsize=7, fontweight="bold" if key in highlight_colors else "normal",
                            color=highlight_colors.get(key, "#49535C"),
                            bbox={"facecolor": "white", "edgecolor": "none", "pad": 0.5})
            # Preserve the original test subtotal above the split stack.
            if split:
                ax.annotate(f"{test_totals[position]:,} tests", (position, total),
                            xytext=(0, 4 + 9 * len(details)), textcoords="offset points",
                            ha="center", va="bottom", fontsize=7, fontweight="bold", color="#46535A",
                            bbox={"facecolor": "white", "edgecolor": "none", "pad": 0.5})
            # Keep the total prominent, with separate smaller text for short segments.
            ax.annotate(f"{total:,}", (position, total),
                        xytext=(0, 5 + 9 * (len(details) + int(split))), textcoords="offset points",
                        ha="center", va="bottom", fontsize=8, fontweight="bold")

        ax.set_title("Test files by exclusion mode", fontsize=15, fontweight="bold",
                     pad=58 if split and len(results) < 3 else 42)
        ax.set_ylabel("Files")
        ax.set_xlabel("")
        ax.set_ylim(0, maximum * (1.31 if split else 1.25))
        ax.yaxis.set_major_formatter(StrMethodFormatter("{x:,.0f}"))
        labels = {"included": "No excl.", "automatic": "Auto", "manual": "Manual"}
        ax.set_xticks(range(len(bars)), [
            "Manual\n(unset)" if scope == "manual" and (manual_configured or {}).get(name) is False
            else labels[scope] for name, scope, _ in bars])
        ax.tick_params(axis="x", labelsize=8, rotation=0, length=0, pad=6)
        groups = ax.secondary_xaxis("bottom")
        groups.spines["bottom"].set_position(("outward", 34 if manual_configured and
                                              not all(manual_configured.values()) else 24))
        groups.spines["bottom"].set_visible(False)
        groups.set_xticks([3 * index + 1 for index in range(len(results))], list(results))
        groups.tick_params(axis="x", labelrotation=0, length=0, pad=4, labelsize=9)
        for index in range(1, len(results)):
            ax.axvline(3 * index - 0.5, color="#D8D8D8", linewidth=0.9, zorder=0)
        ax.grid(axis="x", visible=False)
        ax.set_axisbelow(True)
        ax.legend(ax.containers, category_labels, loc="lower center", bbox_to_anchor=(0.5, 1.015),
                  ncol=3 if split and len(results) < 3 else len(categories), frameon=False, fontsize=10)
        sns.despine(ax=ax, left=True)

    if output_path is not None:
        path = Path(output_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        figure.savefig(path, dpi=220, bbox_inches="tight")
    print("[RepositoryAnalysis] Test-file exclusion chart generated.", flush=True)
    return figure


_RQ1_MODES = {"included": "No excl.", "automatic": "Auto", "manual": "Manual"}
_MEASURED = {"compared", "no_tests_retained", "no_python_tests_in_cohort"}


def _rq1_bar_layout(results):
    bars = [(name, mode) for name in results for mode in _RQ1_MODES]
    return bars, [i + 0.28 * (i // 3) for i in range(len(bars))]


def _rq1_target_basis(rq1):
    bases = {row.get("rq1_target_basis") or "snapshot" for modes in rq1.values() for row in modes.values()
             if row.get("rq1_status")}
    if len(bases) > 1:
        raise ValueError("A figure must use one RQ1 target basis across repositories and modes.")
    return next(iter(bases), "snapshot")


def _label_rq1_modes(ax, bars, centers, manual_configured):
    ax.set_xticks(centers, [
        "Manual\n(unset)" if mode == "manual" and (manual_configured or {}).get(name) is False
        else _RQ1_MODES[mode] for name, mode in bars])
    ax.tick_params(axis="x", length=0, pad=5, labelsize=8)
    if centers:
        ax.set_xlim(centers[0] - 0.52, centers[-1] + 0.52)
    groups = ax.secondary_xaxis("bottom")
    groups.spines["bottom"].set_position(("outward", 32))
    groups.spines["bottom"].set_visible(False)
    groups.set_xticks(centers[1::3], [name for name, mode in bars if mode == "automatic"])
    groups.tick_params(axis="x", length=0, pad=3, labelsize=9)


def _plot_aggregate_rq1_timing(results, rq1, output_path, manual_configured, *, charts=None):
    """Render older summaries that only contain timing totals per mode."""
    import seaborn as sns
    from matplotlib import pyplot as plt
    from matplotlib.ticker import MaxNLocator, StrMethodFormatter

    bars, centers = _rq1_bar_layout(results)
    timings = ("After", "Same", "Before", "Unclear")
    palette = ("#F2B5A5", "#B5D98A", "#A8CFE8", "#D9CBE9")
    # Summaries from earlier runs only contain timings for single-module pairs.
    file_level = any("rq1_file_mixed" in row for modes in rq1.values() for row in modes.values())
    if file_level:
        timings += ("Mixed",)
        palette += ("#E9CC91",)
    prefix = "rq1_file_" if file_level else "rq1_"
    timing_keys = [prefix + name.lower() for name in timings]
    before_style = {"fontsize": 12, "fontweight": "bold", "color": "#1565C0"}
    measured, timing_positions, unavailable = [], [], []
    for center, (name, mode) in zip(centers, bars):
        row = rq1.get(name, {}).get(mode, {})
        if row.get("rq1_status") in _MEASURED and all(row.get(k) not in (None, "") for k in timing_keys):
            measured.append(row)
            timing_positions.append(center)
        else:
            unavailable.append(center)

    totals = [sum(int(row[key]) for key in timing_keys) for row in measured]
    if charts is not None:
        by_position = dict(zip(timing_positions, measured))
        archive_rows = []
        for center, (repo, mode) in zip(centers, bars):
            row = by_position.get(center)
            values = dict(zip(timings, (int(row[key]) for key in timing_keys))) if row is not None else None
            archive_rows.append(_chart_row(
                repo, timings, values, mode=mode,
                manualConfigured=(manual_configured or {}).get(repo),
                selected=row.get("rq1_selected") if row is not None else None,
            ))
        _capture_chart(charts, "rq1_timing", "aggregate", timings, archive_rows,
                       timingScope="file" if file_level else "single")
    maximum = max(1, max(totals, default=0))
    bottoms = [0] * len(measured)
    small_segments = [[] for _ in measured]
    minimum_label = maximum * 0.05

    with sns.axes_style("whitegrid"), sns.plotting_context("notebook"):
        figure, ax = plt.subplots(figsize=(max(10, 3.6 * len(results)), 7.2), layout="constrained")
        # Seaborn measures native-scale widths in units of the closest two x positions.
        spacing = min((b - a for a, b in zip(timing_positions, timing_positions[1:])), default=1)
        for key, label, color in zip(timing_keys, timings, palette):
            values = [int(row[key]) for row in measured]
            if not values:
                ax.bar([], [], color=color, label=label)
                continue
            sns.barplot(x=timing_positions, y=values, bottom=bottoms, width=0.68 / spacing,
                        native_scale=True, errorbar=None, saturation=1, color=color,
                        linewidth=0, label=label, ax=ax)
            text_style = before_style if label == "Before" else {
                "fontsize": 9, "fontweight": "bold", "color": "#243645"}
            ax.bar_label(ax.containers[-1], labels=[f"{v:,}" if v >= minimum_label else "" for v in values],
                         label_type="center", **text_style)
            for i, value in enumerate(values):
                if 0 < value < minimum_label:
                    small_segments[i].append((label, value))
                bottoms[i] += value
        for x, total, details, row in zip(timing_positions, totals, small_segments, measured):
            offset = 4
            for label, value in details:
                text_style = before_style if label == "Before" else {"fontsize": 7, "color": "#243645"}
                detail = f"{value:,}\n{label}" if label == "Before" else f"{value:,} {label}"
                ax.annotate(detail, (x, total), xytext=(0, offset), textcoords="offset points",
                            ha="center", va="bottom", **text_style)
                offset += 1.2 * text_style["fontsize"] * (detail.count("\n") + 1) + 4
            if file_level and row.get("rq1_selected") not in (None, ""):
                ax.annotate(f"of {int(row['rq1_selected']):,}", (x, total), xytext=(0, offset),
                            textcoords="offset points", ha="center", va="bottom", fontsize=8, color="#515B66")
                offset += 11
            ax.annotate(f"{total:,}", (x, total), xytext=(0, offset + 1),
                        textcoords="offset points", ha="center", va="bottom", fontsize=9, fontweight="bold")
        for x in unavailable:
            ax.annotate("N/A", (x, 0), xytext=(0, 5), textcoords="offset points",
                        ha="center", va="bottom", fontsize=9, color="#515B66")
        ax.set_title(f"Assertion · Git timing by exclusion mode ({_rq1_target_basis(rq1).title()} targets, aggregate)",
                     fontsize=15, fontweight="bold", pad=42)
        ax.set_ylabel("Test files with a Git timing outcome" if file_level else "Single-module pairs with timing evidence")
        ax.set_xlabel("")
        ax.set_ylim(0, maximum * 1.25)
        ax.yaxis.set_major_locator(MaxNLocator(nbins=7, integer=True))
        ax.yaxis.set_major_formatter(StrMethodFormatter("{x:,.0f}"))
        legend = ax.legend(ax.containers, timings, loc="lower center", bbox_to_anchor=(0.5, 1.015),
                           ncol=len(timings), frameon=False, fontsize=10)
        legend.get_texts()[timings.index("Before")].update(before_style)
        if file_level:
            note = "Totals show files with a timing outcome out of all RQ1-selected files. Mixed = two or more observed orders."
            if unavailable:
                note += "   N/A = analysis unavailable."
            figure.supxlabel(note, fontsize=9, color="#515B66")
        elif unavailable:
            figure.supxlabel("N/A = timing unavailable     ·     0 = no Single pairs with timing evidence",
                             fontsize=9, color="#515B66")
        _label_rq1_modes(ax, bars, centers, manual_configured)
        for index in range(3, len(centers), 3):
            ax.axvline((centers[index] + centers[index - 1]) / 2, color="#D8D8D8", lw=0.9, zorder=0)
        ax.grid(axis="x", visible=False)
        ax.set_axisbelow(True)
        sns.despine(ax=ax, left=True, right=True)

    if output_path is not None:
        path = Path(output_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        figure.savefig(path, dpi=220, bbox_inches="tight")
    print("[RepositoryAnalysis] RQ1 timing chart generated.", flush=True)
    return figure


def _timing_counts(row, repo, mode):
    """Validate the joint counts against both published margins before plotting."""
    matrix = row.get("rq1_timing_by_match")
    if matrix in (None, "") or row.get("rq1_status") not in _MEASURED:
        return None
    if isinstance(matrix, str):
        matrix = json.loads(matrix)
    statuses = RepoTestAnalysis.MATCH_LABELS
    timings = RepoTestAnalysis.FILE_TIMINGS
    error = f"Inconsistent RQ1 timing counts for {repo} ({mode})."
    if not isinstance(matrix, dict) or set(matrix) != set(statuses.values()):
        raise ValueError(error)
    column_totals = Counter()
    for status, label in statuses.items():
        counts = matrix[label]
        if (not isinstance(counts, dict) or set(counts) != set(timings)
                or any(type(count) is not int or count < 0 for count in counts.values())):
            raise ValueError(error)
        field = "rq1_" + status.lower().replace(" ", "_")
        if sum(counts.values()) != int(row[field]):
            raise ValueError(error)
        column_totals.update(counts)
    if (sum(column_totals.values()) != int(row["rq1_selected"]) or
            any(column_totals[t] != int(row["rq1_file_" + t.lower()]) for t in timings)):
        raise ValueError(error)
    return matrix


def _timing_readout(x, y, bars):
    """Expose small stack segments through Matplotlib's coordinate readout."""
    for center, mode, label, counts in bars:
        if abs(center - y) <= 0.35:
            values = "   ".join(f"{t} {counts[t]:,}" for t in RepoTestAnalysis.FILE_TIMINGS)
            return f"{mode} · {label}     {values}"
    return f"{x:,.0f} files"


def plot_rq1_timing_comparison(results, rq1, output_path=None, manual_configured=None, *, charts=None):
    """Stack repository panels vertically, with one horizontal timing bar per status and mode."""
    import seaborn as sns
    from matplotlib import pyplot as plt
    from matplotlib.patches import Patch
    from matplotlib.ticker import MaxNLocator, StrMethodFormatter
    from matplotlib.transforms import blended_transform_factory
    from functools import partial
    from textwrap import fill

    rows = [row for modes in rq1.values() for row in modes.values()]
    if (not any("rq1_timing_by_match" in row for row in rows)
            and any("rq1_file_after" in row or "rq1_after" in row for row in rows)):
        return _plot_aggregate_rq1_timing(results, rq1, output_path, manual_configured, charts=charts)

    timings = RepoTestAnalysis.FILE_TIMINGS
    labels = tuple(RepoTestAnalysis.MATCH_LABELS.values())
    # Pair each pastel bar fill with a darker text color for white backgrounds.
    palette = {
        "After": ("#F2B5A5", "#A74430"),
        "Same": ("#B5D98A", "#497322"),
        "Before": ("#A8CFE8", "#1565C0"),
        "Unclear": ("#D9CBE9", "#765098"),
        "Mixed": ("#E9CC91", "#895F14"),
        "Unresolved": ("#E6E9EC", "#59636C"),
    }
    unresolved_style = {"hatch": "//", "edgecolor": "#BDC4CA", "linewidth": 0.35}
    # Keep all seven columns aligned down the page, allowing extra space for "Unresolved".
    columns = dict(zip((*timings, "Total"), (0.577, 0.631, 0.686, 0.745, 0.806, 0.875, 0.960), strict=True))
    nrows = max(1, len(results))
    width = 9.5
    scope_notes = []
    matrices = {}
    for name, modes in results.items():
        for mode in _RQ1_MODES:
            row = rq1.get(name, {}).get(mode, {})
            matrix = _timing_counts(row, name, mode)
            matrices[name, mode] = matrix
            if matrix is None:
                continue
            selected = int(row["rq1_selected"])
            candidates = modes[mode].statistics["files"]["test_candidates"]
            if selected > candidates:
                raise ValueError(f"More RQ1-selected files than test candidates for {name} ({mode}).")
            if selected < candidates:
                scope_notes.append(f"{name} ({_RQ1_MODES[mode]})  {selected:,} selected + "
                                   f"{candidates - selected:,} outside RQ1 = {candidates:,} candidates.")
    basis = _rq1_target_basis(rq1)
    if charts is not None:
        _capture_chart(charts, "rq1_timing", "matrix", timings, [
            _chart_row(name, timings, matrix[label] if matrix is not None else None,
                       mode=mode, matchStatus=label, manualConfigured=(manual_configured or {}).get(name))
            for (name, mode), matrix in matrices.items()
            for label in labels
        ], timingScope="file", targetBasis=basis)
    footnote = "Hatching shows files with unresolved timing."
    if len(results) > 1:
        footnote += " Each repository has its own file-count scale."
    if any(matrix is None for matrix in matrices.values()):
        footnote += " N/A = timing breakdown unavailable."
    if scope_notes:
        footnote += "\n" + "   ".join(scope_notes)
    footnote = "\n".join(fill(line, width=108) for line in footnote.splitlines())
    footer_height = 0.8 + 0.16 * footnote.count("\n")
    panel_height, panel_gap = 4.65, 0.78
    height = 1.15 + nrows * panel_height + (nrows - 1) * panel_gap + footer_height
    group_stride = 6.5
    centers = [group * group_stride + category for group in range(3) for category in range(5)]

    with sns.axes_style("whitegrid"), sns.plotting_context("notebook"):
        figure, axes = plt.subplots(nrows, 1, squeeze=False, figsize=(width, height))
        figure.subplots_adjust(left=0.28, right=0.54, top=1 - 1.15 / height,
                               bottom=footer_height / height, hspace=panel_gap / panel_height)
        figure.suptitle(f"Assertion · Git timing by exclusion mode ({basis.title()} targets)",
                        fontsize=16, fontweight="bold", y=1 - 0.10 / height)
        handles = [Patch(facecolor=palette[t][0], label=t, **(unresolved_style if t == "Unresolved" else {}))
                   for t in timings]
        legend = figure.legend(handles=handles, loc="upper center", bbox_to_anchor=(0.5, 1 - 0.40 / height),
                               ncol=6, frameon=False, fontsize=9, columnspacing=1.5)
        for entry in legend.get_texts():
            entry.set_color(palette[entry.get_text()][1])
            if entry.get_text() == "Before":
                entry.set(fontweight="bold", fontsize=10)
        figure.text(0.5, 0.06 / height, footnote, fontsize=8, color="#515B66", ha="center", va="bottom")

        for ax, name in zip(axes.flat, results):
            positions, stacks, readout = [], [], []
            for index, (mode, group) in enumerate(_RQ1_MODES.items()):
                matrix = matrices[name, mode]
                start = index * group_stride
                if mode == "manual" and (manual_configured or {}).get(name) is False:
                    group = "Manual (unset)"
                if matrix is None:
                    group += " · N/A"
                else:
                    group_centers = centers[index * 5:(index + 1) * 5]
                    positions.extend(group_centers)
                    stacks.extend(matrix[label] for label in labels)
                    readout.extend((y, group, label, matrix[label]) for y, label in zip(group_centers, labels))
                    group += f" · {sum(sum(values.values()) for values in matrix.values()):,}"
                ax.text(0, start - 0.98, group, transform=ax.get_yaxis_transform(), va="center",
                        fontsize=9, fontweight="bold", color="#364452", bbox={"facecolor": "white", "edgecolor": "none", "pad": 1})

            totals = [sum(stack.values()) for stack in stacks]
            maximum = max(1, max(totals, default=0))
            axis_max = maximum * 1.05
            lefts = [0] * len(stacks)
            for timing in timings:
                if not stacks:
                    break
                values = [stack[timing] for stack in stacks]
                style = unresolved_style if timing == "Unresolved" else {"linewidth": 0}
                sns.barplot(x=values, y=positions, left=lefts, orient="y", width=0.70, color=palette[timing][0],
                            saturation=1, native_scale=True, errorbar=None, ax=ax, **style)
                lefts = [left + value for left, value in zip(lefts, values)]
            table_coords = blended_transform_factory(figure.transFigure, ax.transData)
            for label, x in columns.items():
                color = "#273440" if label == "Total" else palette[label][1]
                size = 10 if label == "Before" else 8.5
                ax.text(x, -0.98, label, transform=table_coords, ha="center", va="center",
                        fontsize=size, fontweight="bold", color=color)
                values = totals if label == "Total" else [stack[label] for stack in stacks]
                for y, value in zip(positions, values):
                    ax.text(x, y, f"{value:,}", transform=table_coords, ha="center", va="center",
                            fontsize=size, fontweight="bold" if label in ("Before", "Total") else "normal",
                            color=color)
            ax.format_coord = partial(_timing_readout, bars=readout)
            ax.set(xlabel="Test files", xlim=(0, axis_max), ylim=(centers[-1] + 0.68, -1.55))
            # The first mode heading sits above its rows. Center the name on the bars themselves.
            bottom, top = ax.get_ylim()
            group_midpoint = (centers[0] + centers[-1]) / 2
            ax.set_ylabel(fill(name, width=15), y=(group_midpoint - bottom) / (top - bottom),
                          rotation=0, ha="right", va="center", labelpad=10, fontsize=10, fontweight="bold")
            ax.xaxis.label.set_size(9)
            ax.xaxis.set_major_locator(MaxNLocator(nbins=5, integer=True))
            ax.xaxis.set_major_formatter(StrMethodFormatter("{x:,.0f}"))
            ax.set_yticks(centers, list(labels) * 3)
            ax.tick_params(axis="both", labelsize=9, length=0)
            ax.grid(axis="y", visible=False)
            ax.grid(axis="x", color="#E3E6E8", lw=0.65)
            ax.set_axisbelow(True)
            sns.despine(ax=ax, left=True)
        for ax in list(axes.flat)[len(results):]:
            ax.remove()
    if output_path is not None:
        path = Path(output_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        figure.savefig(path, dpi=220, bbox_inches="tight")
    return figure


def plot_rq1_matching_comparison(results, rq1, output_path=None, manual_configured=None, *, charts=None):
    """Draw five mutually exclusive file statuses for every repository and exclusion mode."""
    import seaborn as sns
    from matplotlib import pyplot as plt
    from matplotlib.ticker import MaxNLocator, StrMethodFormatter

    layers = (
        ("Single", "rq1_matched", "#B5D98A"),
        ("Multiple", "rq1_multiple_modules", "#A8CFE8"),
        ("Ambiguous", "rq1_ambiguous", "#E9CC91"),
        ("Unmatched", "rq1_unmatched", "#F2B5A5"),
        ("Review required", "rq1_review_required", "#D9CBE9"),
    )
    bars, centers = _rq1_bar_layout(results)
    measured = {}
    scope_notes = []
    for x, (repo, mode) in zip(centers, bars):
        row = rq1.get(repo, {}).get(mode, {})
        if (row.get("rq1_status") not in _MEASURED | {"matched_only"}
                or row.get("rq1_selected") in (None, "")
                or any(row.get(key) in (None, "") for _, key, _ in layers)):
            continue
        counts = [int(row[key]) for _, key, _ in layers]
        selected = int(row["rq1_selected"])
        candidates = results[repo][mode].statistics["files"]["test_candidates"]
        if min(counts) < 0 or sum(counts) != selected or selected > candidates:
            raise ValueError(f"Inconsistent RQ1 file counts for {repo} ({mode}).")
        measured[x] = counts
        if candidates > selected:
            scope_notes.append(f"{repo} ({_RQ1_MODES[mode]}): {selected:,} of {candidates:,} candidates selected, "
                               f"{candidates - selected:,} outside RQ1 scope.")
    if charts is not None:
        categories = [label for label, _, _ in layers]
        _capture_chart(charts, "rq1_matching", "stacked", categories, [
            _chart_row(repo, categories, dict(zip(categories, measured[x])) if x in measured else None,
                       mode=mode, candidates=results[repo][mode].statistics["files"]["test_candidates"],
                       manualConfigured=(manual_configured or {}).get(repo))
            for x, (repo, mode) in zip(centers, bars)
        ], targetBasis=_rq1_target_basis(rq1))

    with sns.axes_style("whitegrid"), sns.plotting_context("notebook"):
        figure, (ax, counts_ax) = plt.subplots(
            2, sharex=True, height_ratios=(5, 1.2), figsize=(max(10, 3.6 * len(results)), 8.2),
            layout="constrained")
        positions = list(measured)
        bottoms = [0] * len(positions)
        spacing = min((b - a for a, b in zip(positions, positions[1:])), default=1)
        for index, (label, _, color) in enumerate(layers):
            values = [counts[index] for counts in measured.values()]
            if values:
                sns.barplot(x=positions, y=values, bottom=bottoms, width=0.68 / spacing, native_scale=True,
                            errorbar=None, saturation=1, color=color, linewidth=0, label=label, ax=ax)
                bottoms = [base + value for base, value in zip(bottoms, values)]
            else:
                ax.bar([], [], color=color, label=label)
            # Aligned counts keep small segments (including zero) legible on a shared scale.
            for x, value in zip(positions, values):
                counts_ax.text(x, index, f"{value:,}", ha="center", va="center", fontsize=8,
                               color="#283744" if value else "#6D7881")

        for x in centers:
            total = sum(measured.get(x, ()))
            ax.annotate(f"{total:,}" if x in measured else "N/A", (x, total),
                        xytext=(0, 4), textcoords="offset points", ha="center", va="bottom",
                        fontsize=9, fontweight="bold")
        ax.set(ylabel="RQ1-selected test files", xlabel="")
        basis = _rq1_target_basis(rq1)
        title = f"Assertion · Test-to-module matching by exclusion mode ({basis.title()} targets)"
        ax.set_title(title, fontsize=15, fontweight="bold", pad=42)
        ax.set_ylim(0, max(1, max(bottoms, default=0)) * 1.12)
        ax.yaxis.set_major_locator(MaxNLocator(nbins=7, integer=True))
        ax.yaxis.set_major_formatter(StrMethodFormatter("{x:,.0f}"))
        ax.legend(loc="lower center", bbox_to_anchor=(0.5, 1.015), ncol=5, frameon=False, fontsize=10)
        ax.tick_params(axis="x", bottom=False, labelbottom=False)
        ax.grid(axis="x", visible=False)
        counts_ax.set_yticks(range(len(layers)), [label for label, _, _ in layers])
        counts_ax.set_ylim(len(layers) - 0.5, -0.5)
        counts_ax.tick_params(axis="y", length=0, labelsize=8)
        counts_ax.grid(visible=False)
        _label_rq1_modes(counts_ax, bars, centers, manual_configured)
        for axis in (ax, counts_ax):
            sns.despine(ax=axis, left=True, bottom=True)
            for i in range(3, len(centers), 3):
                axis.axvline((centers[i] + centers[i - 1]) / 2, color="#D8D8D8", lw=0.8, zorder=0)
        from textwrap import fill
        basis_note = ("Targets checked at test creation." if basis == "origin"
                      else "Targets at the analysed repository snapshot.")
        if scope_notes:
            basis_note += "\n" + fill("   ".join(scope_notes), width=max(72, 30 * len(results)))
        figure.supxlabel(basis_note, fontsize=9, color="#515B66")

    if output_path is not None:
        path = Path(output_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        figure.savefig(path, dpi=220, bbox_inches="tight")
    return figure


_BASELINE_MATCHING_LAYERS = (
    ("Linked", "#D9CBE9"),
    ("Ambiguous", "#E9CC91"),
    ("Unmatched", "#F2B5A5"),
    ("Unsupported", "#DCE4EA"),
)
_BASELINE_TIMING_LAYERS = (
    ("Before", "#A8CFE8"),
    ("Same", "#B5D98A"),
    ("After", "#F2B5A5"),
    ("Unclear", "#D9CBE9"),
    ("Unresolved", "#E6E9EC"),
)


def _baseline_chart_counts(row, repo, mode, *, timing):
    """Project the recorded Baseline heuristic onto the selected-file denominator."""
    baseline = row.get("rq1_name_baseline")
    if baseline in (None, ""):
        return None
    if isinstance(baseline, str):
        baseline = json.loads(baseline)
    from Wilson.web.update_data import NAME_BASELINE_RULES
    error = f"Inconsistent Name Baseline counts for {repo} ({mode})."
    matching = ("linked", "ambiguous", "unmatched", "unsupported")
    timings = ("before", "same", "after", "unclear", "history_unresolved")
    fields = ("selected", *matching, *timings)
    if (not isinstance(baseline, dict) or type(baseline.get("schemaVersion")) is not int
            or baseline["schemaVersion"] not in NAME_BASELINE_RULES
            or any(isinstance(baseline.get(key), bool) or not isinstance(baseline.get(key), Integral)
                   or baseline[key] < 0 for key in fields)):
        raise ValueError(error)
    rules = baseline.get("rule_counts")
    expected_rules = NAME_BASELINE_RULES[baseline["schemaVersion"]]
    if (not isinstance(rules, dict) or set(rules) != set(expected_rules)
            or any(isinstance(value, bool) or not isinstance(value, Integral) or value < 0
                   for value in rules.values()) or sum(rules.values()) != baseline["linked"]):
        raise ValueError(error)
    selected = row.get("rq1_selected")
    if (isinstance(selected, bool) or not isinstance(selected, Integral)
            or baseline["selected"] != selected
            or sum(baseline[key] for key in matching) != selected
            or sum(baseline[key] for key in timings) != baseline["linked"]):
        raise ValueError(error)
    if not timing:
        return {key.title(): int(baseline[key]) for key in matching}
    counts = {key.title(): int(baseline[key]) for key in timings[:-1]}
    # Each heuristic links at most one module. A file without a heuristic
    # link (or with missing history) has no observed Git order.
    counts["Unresolved"] = int(sum(baseline[key] for key in
                                   ("ambiguous", "unmatched", "unsupported", "history_unresolved")))
    return counts


def _plot_baseline_comparison(results, rq1, output_path, manual_configured, charts, *, timing):
    """Draw the separate heuristic figures from precisely the archived chart rows."""
    import seaborn as sns
    from matplotlib import pyplot as plt
    from matplotlib.ticker import MaxNLocator, StrMethodFormatter
    from textwrap import fill

    figure_id = "baseline_timing" if timing else "baseline_matching"
    layers = _BASELINE_TIMING_LAYERS if timing else _BASELINE_MATCHING_LAYERS
    categories = [label for label, _ in layers]
    bars, centers = _rq1_bar_layout(results)
    scope_notes = []
    rows = []
    versions = set()
    for repo, mode in bars:
        row = rq1.get(repo, {}).get(mode, {})
        counts = _baseline_chart_counts(row, repo, mode, timing=timing)
        candidates = results[repo][mode].statistics["files"]["test_candidates"]
        if counts is not None:
            baseline = row["rq1_name_baseline"]
            if isinstance(baseline, str):
                baseline = json.loads(baseline)
            versions.add(baseline["schemaVersion"])
            selected = row["rq1_selected"]
            if selected > candidates:
                raise ValueError(f"More Name Baseline-selected files than test candidates for {repo} ({mode}).")
            if candidates > selected:
                scope_notes.append(f"{repo} ({_RQ1_MODES[mode]}): {selected:,} of {candidates:,} candidates "
                                   f"selected, {candidates - selected:,} outside RQ1 scope.")
        rows.append(_chart_row(repo, categories, counts, mode=mode, candidates=candidates,
                               manualConfigured=(manual_configured or {}).get(repo)))
    if len(versions) > 1:
        raise ValueError("Cannot combine different Vic Baseline policies in one figure.")
    version = next(iter(versions), None)
    _capture_chart(charts, figure_id, "stacked", categories, rows, targetBasis="snapshot")

    measured = [(x, row) for x, row in zip(centers, rows) if row["available"]]
    with sns.axes_style("whitegrid"), sns.plotting_context("notebook"):
        figure, (ax, counts_ax) = plt.subplots(
            2, sharex=True, height_ratios=(5, 1.2), figsize=(max(10, 3.6 * len(results)), 8.2),
            layout="constrained")
        positions = [x for x, _ in measured]
        bottoms = [0] * len(positions)
        for index, (label, color) in enumerate(layers):
            values = [row["values"][label] for _, row in measured]
            style = {"hatch": "//", "edgecolor": "#BDC4CA", "linewidth": 0.35} if label == "Unresolved" else {
                "linewidth": 0}
            ax.bar(positions, values, bottom=bottoms, width=0.68, color=color, label=label, **style)
            bottoms = [base + value for base, value in zip(bottoms, values)]
            # An aligned exact count for every category retains small and zero
            # segments without visually exaggerating their width or height.
            for x, value in zip(positions, values):
                counts_ax.text(x, index, f"{value:,}", ha="center", va="center", fontsize=8,
                               fontweight="bold" if label == "Before" else "normal",
                               color="#1565C0" if label == "Before" else ("#283744" if value else "#6D7881"))
        for x, row in zip(centers, rows):
            ax.annotate(f"{row['total']:,}" if row["available"] else "N/A", (x, row["total"] or 0),
                        xytext=(0, 4), textcoords="offset points", ha="center", va="bottom",
                        fontsize=9, fontweight="bold")
        ax.set(ylabel="RQ1-selected test files", xlabel="")
        method_label = "Vic Baseline (v2: name + code)" if version == 2 else "Name Baseline (Vic)"
        title = method_label + (" · Git introduction timing by exclusion mode" if timing
                                else " · Heuristic matching by exclusion mode")
        ax.set_title(title, fontsize=15, fontweight="bold", pad=42)
        ax.set_ylim(0, max(1, max(bottoms, default=0)) * 1.12)
        ax.yaxis.set_major_locator(MaxNLocator(nbins=7, integer=True))
        ax.yaxis.set_major_formatter(StrMethodFormatter("{x:,.0f}"))
        legend = ax.legend(loc="lower center", bbox_to_anchor=(0.5, 1.015), ncol=len(layers),
                           frameon=False, fontsize=10)
        if timing:
            legend.get_texts()[0].set(color="#1565C0", fontweight="bold")
        ax.tick_params(axis="x", bottom=False, labelbottom=False)
        ax.grid(axis="x", visible=False)
        counts_ax.set_yticks(range(len(layers)), categories)
        counts_ax.set_ylim(len(layers) - 0.5, -0.5)
        counts_ax.tick_params(axis="y", length=0, labelsize=8)
        counts_ax.grid(visible=False)
        _label_rq1_modes(counts_ax, bars, centers, manual_configured)
        for axis in (ax, counts_ax):
            sns.despine(ax=axis, left=True, bottom=True)
            for i in range(3, len(centers), 3):
                axis.axvline((centers[i] + centers[i - 1]) / 2, color="#D8D8D8", lw=0.8, zorder=0)
        note = "Pinned Snapshot. Heuristic links are not assertion-verified."
        if timing:
            note += " Unresolved includes unlinked files and missing Git history."
        if any(not row["available"] for row in rows):
            note += " N/A = measurement unavailable."
        note_width = max(72, 30 * len(results))
        note = fill(note, width=note_width)
        if scope_notes:
            note += "\n" + fill("   ".join(scope_notes), width=note_width)
        figure.supxlabel(note, fontsize=9, color="#515B66")
    if output_path is not None:
        path = Path(output_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        figure.savefig(path, dpi=220, bbox_inches="tight")
    return figure


def plot_baseline_matching_comparison(results, rq1, output_path=None, manual_configured=None, *, charts=None):
    """Render selected-file heuristic link status separately from verified assertions."""
    return _plot_baseline_comparison(results, rq1, output_path, manual_configured, charts, timing=False)


def plot_baseline_timing_comparison(results, rq1, output_path=None, manual_configured=None, *, charts=None):
    """Render the heuristic Git order partition over all selected files."""
    return _plot_baseline_comparison(results, rq1, output_path, manual_configured, charts, timing=True)


PAIR_TIMING_KEYS = ("before", "same", "after", "unclear", "history_unresolved")
PAIR_TIMING_LABELS = ("Before", "Same", "After", "Unclear", "History unresolved")


def _pair_chart_counts(row, method, *, adjusted):
    """Read measured pair counts, never substitute selected-file counts."""
    if method in {"baseline","vic_original"}:
        raw = row.get("rq1_name_baseline" if method=="baseline" else "rq1_vic_original")
        if not isinstance(raw, dict):
            return None
        pr = raw.get("pr_timing")
        git = {k: raw.get(k) for k in PAIR_TIMING_KEYS}
    else:
        git = {k: row.get("rq1_pair_" + k) for k in PAIR_TIMING_KEYS}
        pr = row.get("rq1_pr_timing")
    if not all(type(n) is int and n >= 0 for n in git.values()):
        return None
    if method in {"baseline","vic_original"} and sum(git.values()) != raw.get("linked"):
        raise ValueError("Baseline pair counts do not partition the linked cohort.")
    counts = git
    if adjusted:
        if not isinstance(pr, dict):
            return None
        counts, outcomes = pr.get("pair_counts"), pr.get("same_pair_outcomes")
        if pr.get("schemaVersion")==2:
            from COMMON.hybrid_union_contract import valid_pr
            if method!="hybrid" or not valid_pr(pr,git,row["rq1_selected"]):
                raise ValueError("Invalid full Hybrid PR refinement.")
            return dict(zip(PAIR_TIMING_LABELS, (counts[k] for k in PAIR_TIMING_KEYS)))
        if (pr.get("schemaVersion") != 1 or not isinstance(counts, dict)
                or set(counts) != set(PAIR_TIMING_KEYS)
                or not all(type(n) is int and n >= 0 for n in counts.values())
                or not isinstance(outcomes, dict)
                or set(outcomes) != {"before", "same", "after", "unclear", "unavailable"}
                or not all(type(n) is int and n >= 0 for n in outcomes.values())
                or sum(outcomes.values()) != git["same"]):
            raise ValueError("Invalid pair-level PR evidence counts.")
        expected = dict(git)
        expected["before"] += outcomes["before"]
        expected["after"] += outcomes["after"]
        expected["same"] -= outcomes["before"] + outcomes["after"]
        if expected != counts:
            raise ValueError("PR-adjusted counts do not reconcile with Git Same pairs.")
    return dict(zip(PAIR_TIMING_LABELS, (counts[k] for k in PAIR_TIMING_KEYS)))


def pair_timing_chart_data(rq1, manual_configured=None, *, methods=("assertion", "baseline"), adjusted=False):
    """Both methods and measured observation points, with their own pair denominators."""
    rows = []
    for repo, modes in rq1.items():
        for mode, row in modes.items():
            if mode not in _RQ1_MODES:
                continue
            observations = []
            if "assertion" in methods:
                basis = row.get("rq1_target_basis") or "snapshot"
                observations.append(("assertion", basis, row))
                snapshot = row.get("rq1_snapshot_baseline")
                if basis == "origin" and isinstance(snapshot, dict):
                    observations.append(("assertion", "snapshot", snapshot))
            if "baseline" in methods:
                observations.append(("baseline", "snapshot", row))
            if "hybrid" in methods:
                for method, basis, observation in tuple(observations):
                    if method == "assertion" and isinstance(observation.get("rq1_vic_hybrid"), dict):
                        observations.append(("hybrid", basis, observation["rq1_vic_hybrid"]))
            for method, basis, observation in observations:
                rows.append(_chart_row(repo, PAIR_TIMING_LABELS,
                                       _pair_chart_counts(observation, method, adjusted=adjusted),
                                       mode=mode, method=method, targetBasis=basis,
                                       manualConfigured=(manual_configured or {}).get(repo),
                                       **({"hybridPolicyVersion":2} if method=="hybrid" and observation.get("schemaVersion")==2 else {})))
    if "vic_original" in methods:
        for repo,modes in rq1.items():
            rows.append(_chart_row(repo,PAIR_TIMING_LABELS,_pair_chart_counts(modes["included"],"vic_original",adjusted=adjusted),
                        mode="standalone",method="vic_original",targetBasis="snapshot",manualConfigured=None))
    figure_id = "pair_pr_adjusted_timing" if adjusted else "pair_git_timing"
    return _chart_data(figure_id, "stacked", PAIR_TIMING_LABELS, rows,
                       unit="pairs", timingScope="pair")


def plot_pair_timing_comparison(results, rq1, output_path=None, manual_configured=None, *,
                                methods=("assertion", "baseline"), adjusted=False, charts=None):
    """Report-style pair-level distributions with exact pair counts and no imputation."""
    from matplotlib import pyplot as plt
    from matplotlib.patches import Patch
    from matplotlib.ticker import PercentFormatter

    payload = pair_timing_chart_data(rq1, manual_configured, methods=methods, adjusted=adjusted)
    if charts is not None:
        charts[payload["id"]] = payload
    rows = payload["rows"]
    colors = ("#98c9b4", "#aac8e8", "#eed0a3", "#bfcbd7", "#e2e7ec")
    fig, ax = plt.subplots(figsize=(10.8, max(3.4, 0.36 * len(rows) + 2.0)), layout="constrained")
    labels = []
    for index, row in enumerate(rows):
        method = {"assertion": "Assertion", "baseline": "Vic Baseline", "hybrid": "Hybrid","vic_original":"Vic Original"}[row["method"]]
        labels.append(f"{row['repo']} · {_RQ1_MODES.get(row['mode'],'Vic standalone')} · {method} {row['targetBasis'].title()}")
        total = row["total"]
        if not row["available"] or not total:
            ax.text(0.015, index, "N/A" if not row["available"] else "0 pairs", va="center", fontsize=8)
            continue
        left = 0
        for key, color in zip(PAIR_TIMING_LABELS, colors):
            count = row["values"][key]
            width = count / total
            ax.barh(index, width, left=left, height=0.72, color=color)
            if width >= 0.075:
                ax.text(left + width / 2, index, f"{count:,} · {width:.0%}",
                        ha="center", va="center", fontsize=7.5, color="#263747")
            left += width
        ax.text(1.015, index, f"n={total:,}", va="center", fontsize=8)
    ax.set_yticks(range(len(rows)), labels, fontsize=8)
    ax.invert_yaxis()
    ax.set_xlim(0, 1.13)
    ax.set_xticks((0, .25, .5, .75, 1))
    ax.xaxis.set_major_formatter(PercentFormatter(1))
    ax.set_xlabel("Share of test–module pairs (method-specific denominator)")
    title = "PR-adjusted timing" if adjusted else "Git-level introduction timing"
    method_title = ("three methods" if len(methods) == 3 else "both matching methods" if len(methods) == 2 else
                    "Assertion" if "assertion" in methods else "Vic Baseline")
    ax.set_title(title + " · " + method_title, fontsize=14, fontweight="bold")
    ax.legend(handles=[Patch(color=color, label=label) for label, color in zip(PAIR_TIMING_LABELS, colors)],
              loc="lower center", bbox_to_anchor=(0.5, 1.04), ncol=5, frameon=False, fontsize=8)
    ax.spines[["top", "right", "left"]].set_visible(False)
    ax.tick_params(axis="y", length=0)
    if adjusted:
        fig.supxlabel("Wilson/legacy Baseline require verified PR correspondence; Vic Original/Hybrid use Vic PR-number ancestry. Unavailable retains Same.",
                      fontsize=8, color="#515B66")
    if output_path is not None:
        path = Path(output_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        fig.savefig(path, dpi=220, bbox_inches="tight")
    return fig

def plot_vic_original(rq1, output_path=None, *, timing=False, charts=None):
    """Standalone Vic selected-file denominator (not a Wilson exclusion mode)."""
    from matplotlib import pyplot as plt
    from matplotlib.ticker import PercentFormatter
    from matplotlib.patches import Patch
    figure_id="vic_original_timing" if timing else "vic_original_matching"
    keys=("Before","Same","After","Unclear","Unresolved") if timing else ("Linked","Ambiguous","Unmatched","Unsupported")
    colors=("#98c9b4","#aac8e8","#eed0a3","#bfcbd7","#e2e7ec") if timing else ("#c8b5e6","#f0d4a0","#bacbd5","#e2e7ec")
    rows=[]
    for repo,modes in rq1.items():
        value=modes["included"]["rq1_vic_original"]
        if timing:
            counts={k:value[k.lower()] for k in keys[:-1]}
            counts["Unresolved"]=value["selected"]-sum(counts.values())
        else:
            counts={k:value[k.lower()] for k in keys}
        rows.append(_chart_row(repo,keys,counts,candidates=value["selected"]))
    payload=_chart_data(figure_id,"stacked",keys,rows,targetBasis="snapshot")
    if charts is not None:charts[figure_id]=payload
    fig,ax=plt.subplots(figsize=(10,max(3.5,.7*len(rows)+1.5)),layout="constrained")
    for index,row in enumerate(rows):
        left=0;total=row["total"]
        for key,color in zip(keys,colors):
            width=row["values"][key]/total if total else 0
            ax.barh(index,width,left=left,color=color,height=.65)
            if width>.08:ax.text(left+width/2,index,f"{row['values'][key]} ({width:.1%})",ha="center",va="center",fontsize=9)
            left+=width
        ax.text(1.015,index,f"n={total:,}",va="center")
    ax.set_yticks(range(len(rows)),[r["repo"] for r in rows]);ax.invert_yaxis()
    ax.set_xlim(0,1.15);ax.xaxis.set_major_formatter(PercentFormatter(1));ax.set_xlabel("Share of independently selected Vic test files")
    ax.set_title("Vic Original - Git file timing" if timing else "Vic Original - matching outcomes")
    ax.legend(handles=[Patch(color=c,label=k) for k,c in zip(keys,colors)],ncol=len(keys),loc="lower center",bbox_to_anchor=(.5,1.01),frameon=False)
    if output_path is not None:fig.savefig(output_path,dpi=220,bbox_inches="tight")
    return fig
