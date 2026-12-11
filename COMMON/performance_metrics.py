"""Opt-in, process-local wall/CPU spans for Wilson's research pipeline.

Timers observe executed work only. They do not modify scientific counts, launch
extra work, or replay old timings. Child process CPU is not included in the
Python process CPU timer; inclusive nested wall spans must not be summed.
"""
from __future__ import annotations

from collections import defaultdict
from contextlib import contextmanager
from contextvars import ContextVar
from time import perf_counter, process_time

_CURRENT = ContextVar("wilson_performance_recorder", default=None)
# Keep live diagnostic output at coarse task boundaries; thousands of Git
# commands and per-commit cache lookups remain aggregated in the final JSON.
_PROGRESS_STAGES = {
    "snapshot_index", "snapshot_assertions", "snapshot_enrich", "snapshot_matching",
    "git_history", "snapshot_summary", "origin_replay", "origin_summary",
    "subsequent_evidence", "baseline", "vic_history", "vic_original_discovery_pairing", "vic_pr_acquisition", "rq1_total",
    "initial_discovery_wait", "comparison_discovery_wait", "rq1_workers_wait",
    "csv_exports", "figure_exports",
}


class Recorder:
    """Aggregate durations/counters by fixed stage name in this process."""

    def __init__(self, label=None):
        self.label = label
        self._stages = defaultdict(lambda: [0, 0.0, 0.0])
        self._counters = defaultdict(int)

    def add(self, name, wall, cpu):
        entry = self._stages[name]
        entry[0] += 1
        entry[1] += wall
        entry[2] += cpu
        if self.label is not None and name in _PROGRESS_STAGES:
            print(f"[Performance] {self.label}: {name} {wall:.3f}s wall / {cpu:.3f}s Python CPU", flush=True)

    def counter(self, name, amount):
        self._counters[name] += amount

    def snapshot(self):
        return {
            "stages": {name: {"calls": values[0], "wallSeconds": round(values[1], 6),
                               "cpuSeconds": round(values[2], 6)}
                       for name, values in sorted(self._stages.items())},
            "counters": dict(sorted(self._counters.items())),
        }


@contextmanager
def record_metrics(enabled=True, *, label=None):
    """Isolate one job, including jobs run serially in the parent process."""
    recorder = Recorder(label) if enabled else None
    token = _CURRENT.set(recorder)
    try:
        yield recorder
    finally:
        _CURRENT.reset(token)


@contextmanager
def span(name):
    """Time a named stage, cheaply bypassed when instrumentation is disabled."""
    recorder = _CURRENT.get()
    if recorder is None:
        yield
        return
    wall, cpu = perf_counter(), process_time()
    try:
        yield
    finally:
        recorder.add(name, perf_counter() - wall, process_time() - cpu)


def counter(name, amount=1):
    """Increment a measured count in the active stage/job recorder."""
    if recorder := _CURRENT.get():
        recorder.counter(name, amount)


def timed(name):
    """Decorate a normal (non-generator) function with its own stage timer."""
    from functools import wraps

    def decorate(function):
        @wraps(function)
        def measured(*args, **kwargs):
            if _CURRENT.get() is None:
                return function(*args, **kwargs)
            with span(name):
                return function(*args, **kwargs)
        return measured
    return decorate
