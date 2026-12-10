"""Local, aggregate-only performance diagnostics independent of RQ1 results."""
from __future__ import annotations

import json
import math
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
from time import perf_counter, process_time

PERFORMANCE_FILE = "performance_metrics.json"
SCHEMA_VERSION = 1
CAPTURE_BOUNDARIES = ("pre_archive_publish", "finished_without_archive")
_POLICIES = ("automatic", "included", "manual")
_LABEL = re.compile(r"[a-z][a-z0-9_]*\Z")


def _duration(value):
    return ((type(value) is int and value >= 0)
            or (type(value) is float and math.isfinite(value) and value >= 0))


def _measurements(metrics):
    if not isinstance(metrics, dict) or set(metrics) != {"stages", "counters"}:
        raise ValueError("Invalid performance measurement shape.")
    stages, counters = metrics["stages"], metrics["counters"]
    if not isinstance(stages, dict) or not isinstance(counters, dict):
        raise ValueError("Invalid performance stages/counters.")
    for name, stage in stages.items():
        if (not isinstance(name, str) or not _LABEL.fullmatch(name)
                or not isinstance(stage, dict) or set(stage) != {"calls", "wallSeconds", "cpuSeconds"}
                or type(stage["calls"]) is not int or stage["calls"] <= 0
                or not _duration(stage["wallSeconds"]) or not _duration(stage["cpuSeconds"])):
            raise ValueError("Invalid performance stage.")
    if any(not isinstance(name, str) or not _LABEL.fullmatch(name)
           or type(value) is not int or value < 0 for name, value in counters.items()):
        raise ValueError("Invalid performance counter.")


def validate_performance_metrics(value, repositories):
    """Validate timing-only data and reconcile exact repo names/pins.

    No comparison with scientific counters is meaningful here: timings describe
    work performed (including cached-result lookups), not scientific outcomes.
    """
    if (not isinstance(value, dict)
            or set(value) != {"schemaVersion", "captureBoundary", "wallSeconds", "parentCpuSeconds",
                              "parent", "repositories"}
            or type(value["schemaVersion"]) is not int or value["schemaVersion"] != SCHEMA_VERSION
            or value["captureBoundary"] not in CAPTURE_BOUNDARIES
            or not _duration(value["wallSeconds"]) or not _duration(value["parentCpuSeconds"])):
        raise ValueError("Invalid performance metrics header.")
    _measurements(value["parent"])
    if not isinstance(value["repositories"], list):
        raise ValueError("Invalid performance repository list.")
    expected = {repository["repo"]: repository["sha"] for repository in repositories}
    observed = {}
    for row in value["repositories"]:
        if (not isinstance(row, dict) or set(row) != {"repo", "sha", "scans", "rq1"}
                or not isinstance(row["repo"], str) or row["repo"] in observed
                or not isinstance(row["sha"], str) or not isinstance(row["scans"], list)
                or not isinstance(row["rq1"], list)):
            raise ValueError("Invalid performance repository row.")
        observed[row["repo"]] = row["sha"]
        for scan in row["scans"]:
            if (not isinstance(scan, dict) or set(scan) != {"phase", "policy", "metrics"}
                    or scan["phase"] not in ("initial", "comparison")
                    or scan["policy"] not in _POLICIES):
                raise ValueError("Invalid performance scan job.")
            _measurements(scan["metrics"])
        for rq1 in row["rq1"]:
            _measurements(rq1)
    if expected != observed:
        raise ValueError("Performance metrics pins differ from the archived run.")
    return value


class PerformanceRun:
    """Parent-owned collection of freshly measured, serialized worker spans."""

    def __init__(self, recorder):
        self.wall_start = perf_counter()
        self.cpu_start = process_time()
        self.recorder = recorder
        self.scans = {}
        self.rq1 = {}

    def scan(self, result, phase, policy):
        if result.performance is None:
            return
        name = "automatic" if policy is None else ("manual" if policy else "included")
        self.scans.setdefault((result.repo, result.revision), []).append(
            {"phase": phase, "policy": name, "metrics": result.performance})

    def comparison(self, repo, sha, metrics):
        self.rq1.setdefault((repo, sha), []).append(metrics)

    def document(self, repositories, boundary):
        rows = [{"repo": repo["repo"], "sha": repo["sha"],
                 "scans": self.scans.get((repo["repo"], repo["sha"]), []),
                 "rq1": self.rq1.get((repo["repo"], repo["sha"]), [])}
                for repo in repositories]
        result = {"schemaVersion": SCHEMA_VERSION, "captureBoundary": boundary,
                  "wallSeconds": round(perf_counter() - self.wall_start, 6),
                  "parentCpuSeconds": round(process_time() - self.cpu_start, 6),
                  "parent": self.recorder.snapshot(), "repositories": rows}
        return validate_performance_metrics(result, repositories)


def write_performance_metrics(value, destination):
    """Atomic update; never change an existing immutable archive."""
    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    path = None
    try:
        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=destination.parent,
                                prefix=f".{destination.name}.", delete=False) as stream:
            path = Path(stream.name)
            json.dump(value, stream, ensure_ascii=True, allow_nan=False, indent=2, sort_keys=True)
            stream.write("\n")
        path.replace(destination)
    finally:
        if path is not None:
            path.unlink(missing_ok=True)
