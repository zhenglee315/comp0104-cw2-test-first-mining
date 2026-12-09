"""Publish completed Wilson analysis summaries for the offline results website.

This module intentionally reads existing reports only. It neither scans source
repositories nor starts the research pipeline, and uses just the standard library.
"""

from __future__ import annotations

import argparse
import ast
import csv
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
from tempfile import NamedTemporaryFile


WILSON_DIR = Path(__file__).resolve().parents[1]
_UNSET = object()
_MODES = {"included", "automatic", "manual"}
_FIGURES = (
    ("languages", "Figure 0 · Repository language composition", "repository_language_composition.png"),
    ("files", "Figure 1 · Test-file discovery", "test_file_counts.png"),
    ("exclusions", "Figure 2 · Folder exclusions", "folder_exclusion_counts.png"),
    ("test_exclusions", "Figure 3 · Test files by exclusion mode", "test_file_exclusion_counts.png"),
    ("rq1_matching", "Figure 4 · Test-to-module matching", "rq1_matching_by_exclusion_mode.png"),
    ("rq1_timing", "Figure 5 · Git introduction order", "rq1_timing_by_exclusion_mode.png"),
)
_LANGUAGE_LABELS = {
    "python": "Python", "java": "Java", "scala": "Scala", "javascript": "JavaScript",
    "typescript": "TypeScript", "go": "Go", "c": "C", "cpp": "C++", "rust": "Rust",
    "dart": "Dart", "kotlin": "Kotlin", "r": "R",
}
_FILE_FIELDS = ("test_candidates", "other_parsed", "parse_errors", "incomplete_artifacts")
_MATCH_FIELDS = ("rq1_matched", "rq1_multiple_modules", "rq1_ambiguous", "rq1_unmatched", "rq1_review_required")
_SINGLE_TIMING = tuple("rq1_" + v for v in ("before", "same", "after", "unclear", "history_unresolved"))
_FILE_TIMING = tuple("rq1_file_" + v for v in ("before", "same", "after", "unclear", "mixed", "unresolved"))
_PAIR_TIMING = tuple("rq1_pair_" + v for v in ("before", "same", "after", "unclear", "history_unresolved"))
_TEXT_FIELDS = {"repo", "sha", "mode", "scope_status", "rq1_cohort", "rq1_status", "rq1_target_basis"}
_JSON_FIELDS = {"scope_rules", "scope_notes", "patterns", "test_folders", "languages",
                "rq1_timing_by_match", "rq1_snapshot_baseline", "rq1_recovered_modules"}
_MEASURED = {"compared", "no_tests_retained", "no_python_tests_in_cohort"}


def _iso(timestamp: float | None = None) -> str:
    return (datetime.now(timezone.utc) if timestamp is None else datetime.fromtimestamp(timestamp, timezone.utc)).isoformat()


def _relative(path: Path, wilson_dir: Path) -> str:
    return Path(os.path.relpath(path, wilson_dir)).as_posix()


def _languages(value) -> list[str] | None:
    if value is None:
        return None
    if not isinstance(value, (tuple, list)) or not all(isinstance(v, str) for v in value):
        raise ValueError("Expected a language list or null.")
    names = {v.strip().lower() for v in value if v.strip()}
    if "tsx" in names:
        names.remove("tsx")
        names.add("typescript")
    if names - _LANGUAGE_LABELS.keys():
        raise ValueError("Unrecognized language setting.")
    return sorted(names) or None


def _configured_main(wilson_dir: Path) -> tuple[list[str] | None, str, set[str] | None]:
    """Read literal constructor options without importing or executing main.py."""
    tree = ast.parse((wilson_dir / "scripts/main.py").read_text(encoding="utf-8"))
    calls = [node for node in ast.walk(tree) if isinstance(node, ast.Call)
             and isinstance(node.func, ast.Name) and node.func.id == "RepositoryAnalysis"]
    if len(calls) != 1:
        raise ValueError("Expected one RepositoryAnalysis configuration in main.py.")
    keywords = {kw.arg: kw.value for kw in calls[0].keywords}
    literal = lambda key, default: ast.literal_eval(keywords[key]) if key in keywords else default
    languages = _languages(literal("languages", None))
    basis = literal("target_basis", "snapshot")
    if basis not in {"origin", "snapshot"}:
        raise ValueError("Invalid configured target basis.")
    repo = literal("repo", None)
    if isinstance(repo, str):
        repos = {repo}
    elif isinstance(repo, (tuple, list, dict)) and repo:
        repos = set(repo)
    elif not literal("repo_path", ""):
        repos = {path.parent.name for path in wilson_dir.parent.glob("data/*/upstream.git") if path.is_dir()} or None
    else:
        repos = None
    return languages, basis, repos


def _parse_cell(key: str, value: str):
    if value == "":
        return None
    if key in _JSON_FIELDS:
        def invalid_constant(token):
            raise ValueError(f"Invalid JSON constant in {key}: {token}.")
        return json.loads(value, parse_constant=invalid_constant)
    if key == "active":
        if value.lower() not in {"true", "false"}:
            raise ValueError(f"Invalid {key} value.")
        return value.lower() == "true"
    if key in _TEXT_FIELDS:
        return value
    if re.fullmatch(r"-?\d+", value):
        return int(value)
    return value


def _has_counts(row: dict, fields) -> bool:
    return all(type(row.get(key)) is int and row[key] >= 0 for key in fields)


def _validate_rq1(row: dict) -> bool:
    fields = ("rq1_selected", *_MATCH_FIELDS, *_SINGLE_TIMING, *_FILE_TIMING, *_PAIR_TIMING)
    if row.get("rq1_status") not in _MEASURED or not _has_counts(row, fields):
        return False
    selected = row["rq1_selected"]
    if (sum(row[key] for key in _MATCH_FIELDS) != selected or
            sum(row[key] for key in _FILE_TIMING) != selected or
            sum(row[key] for key in _SINGLE_TIMING) != row["rq1_matched"]):
        return False
    # Legacy reports may lack nested timing data; do not fabricate zeroes for it.
    breakdown = row.get("rq1_timing_by_match")
    if breakdown is not None:
        if not isinstance(breakdown, dict):
            return False
        labels = dict(zip(("Single", "Multiple", "Ambiguous", "Unmatched", "Review required"), _MATCH_FIELDS))
        timing = ("Before", "Same", "After", "Unclear", "Mixed", "Unresolved")
        for label, field in labels.items():
            values = breakdown.get(label)
            if not isinstance(values, dict) or not _has_counts(values, timing) or sum(values[k] for k in timing) != row[field]:
                return False
    return True


def _read_summary(path: Path) -> tuple[list[dict], str, list[str] | None]:
    """Reject truncated, partial, or arithmetically inconsistent comparisons."""
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream, strict=True)
        if not reader.fieldnames or len(reader.fieldnames) != len(set(reader.fieldnames)):
            raise ValueError("Missing or duplicate CSV fields.")
        rows = []
        for raw in reader:
            if None in raw or any(value is None for value in raw.values()):
                raise ValueError("Truncated or malformed CSV row.")
            rows.append({key: _parse_cell(key, value) for key, value in raw.items()})
    if not rows:
        raise ValueError("Empty summary.")
    basis = {row.get("rq1_target_basis") or "snapshot" for row in rows}
    if len(basis) != 1 or not basis <= {"origin", "snapshot"}:
        raise ValueError("Inconsistent target basis.")
    basis = basis.pop()
    language_options = {tuple(_languages(row.get("languages")) or ()) for row in rows}
    if len(language_options) != 1:
        raise ValueError("Inconsistent language scope.")
    languages = list(language_options.pop()) or None

    by_repo = {}
    for row in rows:
        repo, sha, mode = row.get("repo"), row.get("sha"), row.get("mode")
        if not repo or not isinstance(sha, str) or not re.fullmatch(r"[0-9a-fA-F]{40}|[0-9a-fA-F]{64}", sha):
            raise ValueError("Missing repository or pinned Git SHA.")
        if mode not in _MODES | {"active"} or mode in by_repo.setdefault(repo, {}):
            raise ValueError("Missing or duplicate exclusion mode.")
        if (not _has_counts(row, ("total", "test_functions", "excluded_files", *_FILE_FIELDS))
                or sum(row[key] for key in _FILE_FIELDS) != row["total"] or not _validate_rq1(row)
                or row["rq1_selected"] > row["test_candidates"]):
            raise ValueError("Incomplete or inconsistent matching/timing counts.")
        discovery = ("tree_sitter_only", "pattern_only", "both_detectors")
        if any(row.get(key) is not None for key in discovery) and (
                not _has_counts(row, discovery) or sum(row[key] for key in discovery) != row["test_candidates"]):
            raise ValueError("Inconsistent discovery counts.")
        if basis == "origin":
            baseline = row.get("rq1_snapshot_baseline")
            if (not isinstance(baseline, dict) or not _validate_rq1(baseline)
                    or baseline["rq1_selected"] != row["rq1_selected"]):
                raise ValueError("Missing or inconsistent snapshot baseline.")
        by_repo[repo][mode] = row
    for repo, modes in by_repo.items():
        if not _MODES <= modes.keys() or len({row["sha"] for row in modes.values()}) != 1:
            raise ValueError(f"Incomplete comparison or inconsistent pinned revision for {repo}.")
        total = modes["included"]["total"]
        if any(row["total"] + row["excluded_files"] != total for row in modes.values()):
            raise ValueError(f"Inconsistent exclusion counts for {repo}.")
    return rows, basis, languages


def _figures(directory: Path, wilson_dir: Path, *, language_only=False, summary_mtime_ns=None) -> list[dict]:
    figures = []
    for figure_id, label, filename in _FIGURES:
        path = directory / filename
        present = path.is_file() and path.stat().st_size > 0 and (not language_only or figure_id == "languages")
        figure = {"id": figure_id, "label": label, "src": _relative(path, wilson_dir), "available": False}
        if present:
            stat = path.stat()
            # main.py saves the CSV before rendering the figures. If a newer CSV
            # replaces it without all figures being rendered, do not show an older
            # PNG as if it belonged to the current run.
            stale = summary_mtime_ns is not None and stat.st_mtime_ns < summary_mtime_ns
            figure.update(available=not stale, stale=stale)
            figure.update(modifiedAt=_iso(stat.st_mtime), mtimeNs=str(stat.st_mtime_ns), size=stat.st_size)
        figures.append(figure)
    return figures


def _dataset(path: Path, wilson_dir: Path) -> dict:
    initial = path.stat()
    rows, basis, languages = _read_summary(path)
    directory = path.parent
    source = _relative(path, wilson_dir)
    results_dir = wilson_dir / "results"
    if directory.is_relative_to(results_dir):
        folder = directory.relative_to(results_dir)
        dataset_id = folder.as_posix() if folder.parts else "legacy-root"
        # Canonical run directories declare their basis and language scope. A copied
        # all-language summary underneath origin/python must not relabel its figures.
        if folder.parts and folder.parts[0] in {"origin", "snapshot"}:
            if folder.parts[0] != basis:
                raise ValueError("Summary basis conflicts with its results directory.")
            tail = folder.parts[1:]
            if len(tail) == 0 and languages:
                raise ValueError("Restricted-language summary in an unrestricted results directory.")
            if len(tail) == 1 and set(tail[0].split("-")) <= _LANGUAGE_LABELS.keys():
                if tail[0] != "-".join(languages or ()):
                    raise ValueError("Summary language scope conflicts with its results directory.")
    else:
        dataset_id = source
    scope = ", ".join(_LANGUAGE_LABELS[name] for name in languages) if languages else "All languages"
    title = f"{basis.title()} · {scope}"
    if dataset_id == "legacy-root":
        title += " (legacy)"
    elif dataset_id not in {basis, f"{basis}/{'-'.join(languages or ())}"}:
        title += f" ({dataset_id})"
    stat = path.stat()
    if (initial.st_mtime_ns, initial.st_size, initial.st_ino) != (stat.st_mtime_ns, stat.st_size, stat.st_ino):
        raise ValueError("Summary changed while the report was being read; refresh again.")
    dataset = {
        "id": dataset_id, "title": title, "source": source, "modifiedAt": _iso(stat.st_mtime),
        "mtimeNs": str(stat.st_mtime_ns), "targetBasis": basis, "languages": languages,
        "rows": rows, "figures": _figures(directory, wilson_dir, summary_mtime_ns=stat.st_mtime_ns),
    }
    pairs = directory / "pairs.csv"
    if pairs.is_file() and pairs.stat().st_size > 0 and pairs.stat().st_mtime_ns >= stat.st_mtime_ns:
        dataset["pairsSource"] = _relative(pairs, wilson_dir)
    return dataset


def _write_data(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with NamedTemporaryFile(mode="w", encoding="utf-8", newline="\n", dir=path.parent,
                                prefix=".data.", suffix=".tmp", delete=False) as stream:
            temporary = Path(stream.name)
            stream.write("window.RQ1_DATA = ")
            json.dump(payload, stream, ensure_ascii=True, allow_nan=False, separators=(",", ":"))
            stream.write(";\n")
        temporary.replace(path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def refresh_report(preferred_output_dir: str | Path | None = None, *, languages=_UNSET, target_basis=_UNSET,
                   wilson_dir: str | Path = WILSON_DIR) -> dict:
    """Refresh the website from complete CSV reports; prefer the configured run.

    Explicit languages and target_basis are used by main.py after a successful run.
    A standalone refresh reads those settings from main.py's literal constructor.
    """
    wilson_dir = Path(wilson_dir).resolve()
    preferred = Path(preferred_output_dir).resolve() if preferred_output_dir is not None else None
    configuration_error = None
    expected_repos = None
    try:
        defaults, basis, expected_repos = _configured_main(wilson_dir)
    except (OSError, SyntaxError, ValueError, TypeError) as exc:
        defaults, basis = None, "snapshot"
        if languages is _UNSET or target_basis is _UNSET:
            configuration_error = f"Could not read main.py settings: {exc}"
    languages_explicit = languages is not _UNSET or target_basis is not _UNSET
    chosen = defaults if languages is _UNSET else _languages(languages)
    chosen_basis = basis if target_basis is _UNSET else target_basis
    if chosen_basis not in {"origin", "snapshot"}:
        raise ValueError("target_basis must be origin or snapshot.")
    expected_dir = wilson_dir / "results" / chosen_basis
    if chosen:
        expected_dir /= "-".join(chosen)
    if preferred is not None and languages_explicit:
        expected_dir = preferred
    expected_summary = expected_dir / "summary.csv"

    paths = set((wilson_dir / "results").rglob("summary.csv"))
    if preferred is not None and (preferred / "summary.csv").is_file():
        paths.add(preferred / "summary.csv")
    datasets, ignored = [], []
    for path in sorted(paths):
        try:
            if path == expected_summary:
                candidate = _dataset(path, wilson_dir)
                if candidate["targetBasis"] != chosen_basis or candidate["languages"] != chosen:
                    raise ValueError("Summary does not match the configured research cohort.")
                actual_repos = {row["repo"] for row in candidate["rows"]}
                if expected_repos is not None and expected_repos != actual_repos:
                    raise ValueError("Summary does not contain all configured repositories.")
            else:
                candidate = _dataset(path, wilson_dir)
            datasets.append(candidate)
        except (OSError, UnicodeError, csv.Error, ValueError, TypeError, KeyError, OverflowError) as exc:
            ignored.append({"source": _relative(path, wilson_dir), "reason": str(exc)})

    datasets.sort(key=lambda item: (-int(item["mtimeNs"]), item["id"]))
    expected_source = _relative(expected_summary, wilson_dir)
    configured_dataset = next((d for d in datasets if d["source"] == expected_source), None)
    ready = configured_dataset is not None and configuration_error is None
    preferred_source = _relative(preferred / "summary.csv", wilson_dir) if preferred is not None else None
    selected = next((d for d in datasets if d["source"] == preferred_source), None) or (configured_dataset if ready else None)
    selected = selected or (datasets[0] if datasets else None)
    configured = {"languages": chosen, "targetBasis": chosen_basis, "expectedSummary": expected_source,
                  "ready": ready, "figures": configured_dataset["figures"] if ready else
                  _figures(expected_dir, wilson_dir, language_only=True)}
    if configuration_error:
        configured["error"] = configuration_error
    payload = {"configured": configured, "selectedId": selected["id"] if selected else None,
               "datasets": datasets, "ignoredReports": ignored}
    canonical = json.dumps(payload, ensure_ascii=True, allow_nan=False, sort_keys=True, separators=(",", ":"))
    payload["digest"] = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    payload["generatedAt"] = _iso()
    _write_data(wilson_dir / "web/data.js", payload)
    print(f"[Wilson web] Updated {wilson_dir / 'web/data.js'} ({len(datasets)} complete dataset(s)).", flush=True)
    return payload


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output_dir", nargs="?", type=Path, help="Prefer an existing completed report directory.")
    parser.add_argument("--output-dir", type=Path, dest="output_option", help="Prefer a completed report directory.")
    args = parser.parse_args()
    if args.output_dir is not None and args.output_option is not None:
        parser.error("Provide an output directory only once.")
    refresh_report(args.output_option or args.output_dir)


if __name__ == "__main__":
    main()
