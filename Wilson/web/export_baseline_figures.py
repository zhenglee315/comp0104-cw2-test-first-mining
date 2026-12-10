"""Export derived Name Baseline PNG/JSON plots from a verified saved run.

This is a report-only operation, not a new analysis run. The immutable
archive, its index, and the normal latest-output directory are untouched.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from Wilson.scripts.analysis_outputs import (
    FIGURE_OUTPUTS, plot_baseline_matching_comparison, plot_baseline_timing_comparison,
)
from Wilson.web.update_data import _archive_run, _json, _run_id

WILSON_DIR = Path(__file__).resolve().parents[1]


def _write_json(path, payload):
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
                    encoding="utf-8")


def _digest(path):
    return sha256(path.read_bytes()).hexdigest()


def export_baseline_figures(run_id, *, wilson_dir=WILSON_DIR):
    """Publish a separate, provenance-labeled derived export for one saved run."""
    from matplotlib import pyplot as plt

    wilson = Path(wilson_dir).resolve()
    run_id = _run_id(run_id)
    index = _json(wilson / "web/data/index.json")
    if not isinstance(index, dict) or index.get("schemaVersion") != 1 or not isinstance(index.get("runs"), list):
        raise ValueError("Invalid archive index.")
    entries = [entry for entry in index["runs"]
               if isinstance(entry, dict) and entry.get("runId") == run_id]
    if len(entries) != 1:
        raise ValueError(f"Run {run_id} is missing or duplicated in the archive index.")
    dataset, _ = _archive_run(wilson, entries[0])
    if "baseline" not in dataset["completedMethods"] or not dataset.get("summarySource"):
        raise ValueError(f"Run {run_id} has no complete Name Baseline summary.")

    # Plotting functions use only these already-measured candidate counts and
    # matching summaries; they do not read Git trees or rerun test discovery.
    comparison, rq1, manual_configured = {}, {}, {}
    for row in dataset["rows"]:
        mode, repo = row["mode"], row["repo"]
        if mode not in ("included", "automatic", "manual"):
            continue
        comparison.setdefault(repo, {})[mode] = SimpleNamespace(
            statistics={"files": {"test_candidates": row["test_candidates"]}})
        rq1.setdefault(repo, {})[mode] = row
        if mode == "manual":
            manual_configured[repo] = row.get("scope_status") != "not_configured"

    root = wilson / "results/derived"
    destination = root / run_id
    if root.resolve() != root or destination.resolve() != destination:
        raise ValueError("Derived figure output cannot be a redirected path.")
    if destination.exists():
        raise FileExistsError(f"Derived export already exists: {destination}")
    root.mkdir(parents=True, exist_ok=True)

    with TemporaryDirectory(prefix=".baseline-figures-", dir=root) as stage:
        output_dir = Path(stage) / run_id
        output_dir.mkdir()
        artifacts = []
        for figure_id, plot in (
            ("baseline_matching", plot_baseline_matching_comparison),
            ("baseline_timing", plot_baseline_timing_comparison),
        ):
            image = output_dir / FIGURE_OUTPUTS[figure_id][1]
            json_path = image.with_suffix(".json")
            charts = {}
            figure = plot(comparison, rq1, image, manual_configured, charts=charts)
            plt.close(figure)
            chart = {**charts[figure_id], "sourceKind": "summary-derived", "sourceRunId": run_id}
            _write_json(json_path, chart)
            for path in (image, json_path):
                artifacts.append({"path": path.name, "size": path.stat().st_size, "sha256": _digest(path)})
        provenance = {
            "schemaVersion": 1,
            "kind": "derived-baseline-figures",
            "sourceRunId": run_id,
            "sourceRunCompletedAt": dataset["completedAt"],
            "sourceSummary": dataset["summarySource"],
            "sourceSummarySha256": _digest(wilson / dataset["summarySource"]),
            "sourceManifest": dataset["manifestSource"],
            "sourceManifestSha256": _digest(wilson / dataset["manifestSource"]),
            "generatedAt": datetime.now(timezone.utc).isoformat(),
            "languages": dataset["languages"],
            "repositories": dataset["repositories"],
            "targetBasis": "snapshot",
            "note": "Rendered from saved validated Name Baseline aggregates. No analysis rerun or archive change.",
            "artifacts": artifacts,
        }
        _write_json(output_dir / "provenance.json", provenance)
        output_dir.rename(destination)
    return destination


def main():
    import matplotlib
    matplotlib.use("Agg")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_id", help="Archived version ID, e.g. 2026_12_09_v004")
    args = parser.parse_args()
    try:
        output = export_baseline_figures(args.run_id)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    print(f"[Wilson] Derived Name Baseline figures exported: {output}")


if __name__ == "__main__":
    main()
