"""Build an offline-compatible projection of saved, versioned research runs.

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
from pathlib import Path, PurePosixPath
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
                "rq1_timing_by_match", "rq1_snapshot_baseline", "rq1_recovered_modules", "rq1_name_baseline"}
_NAME_RULES = ("same_name", "test_init", "name_as_path", "drop_last_word")
_NAME_TIMINGS = ("before", "same", "after", "unclear", "history_unresolved")
_MEASURED = {"compared", "no_tests_retained", "no_python_tests_in_cohort"}
_DETECTOR_FIELDS = ("both_detectors", "tree_sitter_only", "pattern_only")
_MATCH_LABELS = dict(zip(("Single", "Multiple", "Ambiguous", "Unmatched", "Review required"), _MATCH_FIELDS))
_TIMING_LABELS = ("After", "Same", "Before", "Unclear", "Mixed", "Unresolved")
_RUN_ID_PATTERN = re.compile(r"\d{4}_\d{2}_\d{2}_v\d{3,}")
_VERSIONED_ARTIFACTS = {
    "run.json", "summary.csv", "summary.json", "pairs.csv", "pairs.json",
    *(f"figures/figure_{number}.{suffix}" for number in range(len(_FIGURES)) for suffix in ("json", "png")),
}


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


def _baseline_folders(value):
    """Normalize literal layout hints exactly as the analysis constructor does."""
    if isinstance(value, dict):
        return {key: _baseline_folders(items) for key, items in value.items()}
    if not isinstance(value, (tuple, list)) or not all(isinstance(v, str) for v in value):
        raise ValueError("Invalid naming Baseline layout hints.")
    if "." in value:
        return ["."]
    return list(dict.fromkeys(PurePosixPath(v).as_posix() for v in value))


def _configured_main(wilson_dir: Path) -> tuple[list[str] | None, str, set[str] | None, bool, dict]:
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
    name_baseline = literal("name_baseline", False)
    if type(name_baseline) is not bool:
        raise ValueError("Invalid configured naming Baseline flag.")
    baseline_settings = {}
    if name_baseline:
        for parameter, key in (("name_baseline_source_folders", "sourceFolders"),
                               ("name_baseline_test_folders", "testFolders")):
            if parameter in keywords and literal(parameter, None) is not None:
                baseline_settings[key] = _baseline_folders(literal(parameter, None))
    return languages, basis, repos, name_baseline, baseline_settings


def _parse_cell(key: str, value: str):
    if value == "":
        return None
    if key in _JSON_FIELDS:
        def invalid_constant(token):
            raise ValueError(f"Invalid JSON constant in {key}: {token}.")
        return json.loads(value, parse_constant=invalid_constant, object_pairs_hook=_unique_pairs)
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
        if set(breakdown) != set(_MATCH_LABELS):
            return False
        for label, field in _MATCH_LABELS.items():
            values = breakdown.get(label)
            if (not isinstance(values, dict) or set(values) != set(_TIMING_LABELS)
                    or not _has_counts(values, _TIMING_LABELS)
                    or sum(values.values()) != row[field]):
                return False
        if any(sum(values[label] for values in breakdown.values()) != row[f"rq1_file_{label.lower()}"]
               for label in _TIMING_LABELS):
            return False
    return True


def _validate_name_baseline(row: dict) -> bool:
    """Do not treat absent historical comparison results as zero observations."""
    baseline = row.get("rq1_name_baseline")
    if baseline is None:
        return True
    if (not isinstance(baseline, dict) or type(baseline.get("schemaVersion")) is not int
            or baseline["schemaVersion"] != 1):
        return False
    partition = ("linked", "ambiguous", "unmatched", "unsupported")
    if (not _has_counts(baseline, ("selected", *partition, *_NAME_TIMINGS))
            or baseline["selected"] != row.get("rq1_selected")
            or sum(baseline[key] for key in partition) != baseline["selected"]
            or sum(baseline[key] for key in _NAME_TIMINGS) != baseline["linked"]):
        return False
    rules = baseline.get("rule_counts")
    if (not isinstance(rules, dict) or set(rules) != set(_NAME_RULES)
            or not _has_counts(rules, _NAME_RULES) or sum(rules.values()) != baseline["linked"]):
        return False
    pr = baseline.get("pr")
    if pr is not None:
        outcomes = {"before", "same", "after", "unclear", "unavailable"}
        if (not isinstance(pr, dict) or set(pr) != outcomes or not _has_counts(pr, outcomes)
                or sum(pr.values()) != baseline["same"]):
            return False
    return True


def _read_summary_rows(path: Path) -> list[dict]:
    """Interpret CSV cells without losing missing values or typed nested data."""
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream, strict=True)
        if not reader.fieldnames or len(reader.fieldnames) != len(set(reader.fieldnames)):
            raise ValueError("Missing or duplicate CSV fields.")
        rows = []
        for raw in reader:
            if None in raw or any(value is None for value in raw.values()):
                raise ValueError("Truncated or malformed CSV row.")
            rows.append({key: _parse_cell(key, value) for key, value in raw.items()})
    return rows


def _validate_summary_rows(rows: list[dict]) -> tuple[list[dict], str, list[str] | None]:
    """Reject truncated, partial, or arithmetically inconsistent comparisons."""
    if not rows or not all(isinstance(row, dict) for row in rows):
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
                or row["rq1_selected"] > row["test_candidates"]
                or not _validate_name_baseline(row)):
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
    if (any(row.get("rq1_name_baseline") is not None for row in rows)
            and any(row.get("rq1_name_baseline") is None for row in rows)):
        raise ValueError("Incomplete naming Baseline coverage across repository modes.")
    for repo, modes in by_repo.items():
        if not _MODES <= modes.keys() or len({row["sha"] for row in modes.values()}) != 1:
            raise ValueError(f"Incomplete comparison or inconsistent pinned revision for {repo}.")
        total = modes["included"]["total"]
        if any(row["total"] + row["excluded_files"] != total for row in modes.values()):
            raise ValueError(f"Inconsistent exclusion counts for {repo}.")
    return rows, basis, languages


def _read_summary(path: Path) -> tuple[list[dict], str, list[str] | None]:
    return _validate_summary_rows(_read_summary_rows(path))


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


def _legacy_chart_data(summary: list[dict]) -> dict[str, dict]:
    """Reconstruct aggregate charts only where exact published CSV counts exist.

    The original PNG remains the saved artifact; these browser projections are
    explicitly distinguished from the normalized data captured during new runs.
    A language census cannot be inferred from these test-cohort summary rows.
    """
    standard = [row for row in summary if row["mode"] in _MODES]
    detection = any(any(row.get(key) is not None for key in _DETECTOR_FIELDS) for row in standard)
    file_categories = ["other_parsed", *(_DETECTOR_FIELDS if detection else ("test_candidates",)),
                       "parse_errors", "incomplete_artifacts"]

    def chart(figure_id, kind, categories, rows, **extra):
        return {"schemaVersion": 1, "id": figure_id, "kind": kind, "unit": "files",
                "categories": list(categories), "rows": rows, "sourceKind": "summary-derived", **extra}

    def bar(row, values, *, total=None, mode=True, **extra):
        available = _has_counts(values, values.keys())
        data = {"repo": row["repo"], "values": values, "total": total if available else None,
                "available": available, **extra}
        if mode:
            data["mode"] = row["mode"]
            if row["mode"] == "manual":
                data["manualConfigured"] = row.get("scope_status") != "not_configured"
        return data

    def file_bar(row, *, mode=True):
        return bar(row, {key: row.get(key) for key in file_categories},
                   total=row["total"], candidates=row["test_candidates"], mode=mode)

    # Every repository must identify its active discovery scope. If two policies
    # used the same object both can be marked active: require equal counts.
    active = []
    for repo in dict.fromkeys(row["repo"] for row in summary):
        rows = [row for row in summary if row["repo"] == repo and row.get("active") is True]
        if not rows:
            active = []
            break
        first = file_bar(rows[0], mode=False)
        if any(file_bar(row, mode=False) != first for row in rows[1:]):
            active = []
            break
        active.append(first)
    result = {
        "exclusions": chart("exclusions", "grouped", ["retained"],
                            [bar(row, {"retained": row["total"]}, total=row["total"]) for row in standard]),
        "test_exclusions": chart("test_exclusions", "stacked", file_categories,
                                 [file_bar(row) for row in standard]),
        "rq1_matching": chart("rq1_matching", "stacked", _MATCH_LABELS,
                              [bar(row, {label: row.get(field) for label, field in _MATCH_LABELS.items()},
                                   total=row["rq1_selected"], candidates=row["test_candidates"])
                               for row in standard]),
    }
    if active:
        result["files"] = chart("files", "stacked", file_categories, active)
    if any(row.get("rq1_timing_by_match") is not None for row in standard):
        rows = []
        for row in standard:
            matrix = row.get("rq1_timing_by_match") or {}
            for label, field in _MATCH_LABELS.items():
                values = {timing: matrix.get(label, {}).get(timing) for timing in _TIMING_LABELS}
                rows.append(bar(row, values, total=row[field], matchStatus=label))
        result["rq1_timing"] = chart("rq1_timing", "matrix", _TIMING_LABELS, rows, timingScope="file")
    elif standard:
        # Some older saved reports include only the timing margins. Preserve
        # the aggregate chart's measured categories rather than inventing a matrix.
        categories = _TIMING_LABELS[:-1]
        rows = []
        for row in standard:
            values = {label: row.get(f"rq1_file_{label.lower()}") for label in categories}
            total = sum(values.values()) if _has_counts(values, values.keys()) else None
            rows.append(bar(row, values, total=total, candidates=row["rq1_selected"]))
        result["rq1_timing"] = chart("rq1_timing", "aggregate", categories, rows, timingScope="file")
    return result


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
    figures = _figures(directory, wilson_dir, summary_mtime_ns=stat.st_mtime_ns)
    chart_data = _legacy_chart_data(rows)
    for figure in figures:
        if figure["id"] in chart_data:
            figure.update(data=chart_data[figure["id"]], sourceKind="summary-derived")
    dataset = {
        "id": dataset_id, "title": title, "source": source, "modifiedAt": _iso(stat.st_mtime),
        "mtimeNs": str(stat.st_mtime_ns), "targetBasis": basis, "languages": languages,
        "rows": rows, "figures": figures, "archive": False, "status": "complete", "rq1Complete": True,
    }
    pairs = directory / "pairs.csv"
    if pairs.is_file() and pairs.stat().st_size > 0 and pairs.stat().st_mtime_ns >= stat.st_mtime_ns:
        dataset["pairsSource"] = _relative(pairs, wilson_dir)
    return dataset


def _unique_pairs(items):
    data = {}
    for key, value in items:
        if key in data:
            raise ValueError(f"Duplicate JSON key: {key}.")
        data[key] = value
    return data


def _same_json(first, second):
    """Compare typed JSON, not Python equality (where booleans equal integers)."""
    canonical = lambda value: json.dumps(value, sort_keys=True, allow_nan=False, separators=(",", ":"))
    return canonical(first) == canonical(second)


def _json(path: Path):
    """Read non-executable, unambiguous JSON from a regular file."""
    if not path.is_file() or path.resolve() != path:
        raise ValueError(f"Missing or symlinked archive artifact: {path.name}.")
    def invalid(token):
        raise ValueError(f"Invalid JSON constant in {path.name}: {token}.")
    return json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=_unique_pairs, parse_constant=invalid)


def _run_id(value) -> str:
    if not isinstance(value, str) or not _RUN_ID_PATTERN.fullmatch(value):
        raise ValueError("Invalid dated run identifier.")
    datetime.strptime(value.split("_v")[0], "%Y_%m_%d")
    if int(value.split("_v")[1]) <= 0:
        raise ValueError("Run versions start at one.")
    return value


def _run_date(value):
    if not isinstance(value, str):
        raise ValueError("Missing run timestamp.")
    stamp = datetime.fromisoformat(value)
    if stamp.tzinfo is None or stamp.utcoffset() is None:
        raise ValueError("Run timestamps require a timezone.")
    return stamp.astimezone(timezone.utc)


def _repository_set(items, *, pinned=True):
    if not isinstance(items, list):
        raise ValueError("Missing archive repositories.")
    names = set()
    result = set()
    for row in items:
        if not isinstance(row, dict):
            raise ValueError("Invalid repository metadata.")
        repo, sha = row.get("repo"), row.get("sha")
        if (not isinstance(repo, str) or not repo.strip() or repo in names
                or (sha is not None and not isinstance(sha, str))
                or (pinned and (not isinstance(sha, str) or not re.fullmatch(r"[0-9a-fA-F]{40}|[0-9a-fA-F]{64}", sha)))):
            raise ValueError("Missing or duplicate repository/pin metadata.")
        names.add(repo)
        result.add((repo, sha))
    return result


def _validate_chart(data, figure_id, repos):
    """Validate chart rows before either the offline adapter or Pages sees them."""
    if (not isinstance(data, dict) or data.get("schemaVersion") != 1 or data.get("id") != figure_id
            or data.get("kind") not in {"stacked", "grouped", "matrix", "aggregate"}
            or data.get("unit") != "files"):
        raise ValueError(f"Invalid chart format: {figure_id}.")
    categories, rows = data.get("categories"), data.get("rows")
    if (not isinstance(categories, list) or not categories
            or not all(isinstance(value, str) and value for value in categories)
            or len(set(categories)) != len(categories) or not isinstance(rows, list)):
        raise ValueError(f"Invalid chart categories or rows: {figure_id}.")
    allowed_repos = {repo for repo, _ in repos}
    identifiers = set()
    count = lambda value: type(value) is int and value >= 0
    for row in rows:
        if not isinstance(row, dict) or row.get("repo") not in allowed_repos:
            raise ValueError(f"Chart repository does not match run: {figure_id}.")
        mode, status = row.get("mode"), row.get("matchStatus")
        if ((mode is not None and mode not in _MODES | {"active"})
                or (status is not None and status not in _MATCH_LABELS)):
            raise ValueError(f"Invalid chart row classification: {figure_id}.")
        key = row["repo"], mode, status
        if key in identifiers:
            raise ValueError(f"Duplicate chart row: {figure_id}.")
        identifiers.add(key)
        values, total = row.get("values"), row.get("total")
        if (not isinstance(values, dict) or set(values) != set(categories)
                or any(value is not None and not count(value) for value in values.values())
                or (total is not None and not count(total))
                or type(row.get("available")) is not bool):
            raise ValueError(f"Invalid numerical chart counts: {figure_id}.")
        if row["available"] and (not count(total) or not all(count(value) for value in values.values())
                                 or sum(values.values()) != total):
            raise ValueError(f"Inconsistent numerical chart counts: {figure_id}.")


def _chart_counts(data):
    """Represent numeric chart rows independently of presentation metadata/order."""
    return {(row["repo"], row.get("mode"), row.get("matchStatus")): (row["available"], row["total"], row["values"])
            for row in data["rows"]}


def _legacy_census(dataset, sidecar, wilson_dir):
    """Attach an exact revision-matched full-tree census when available."""
    if not sidecar:
        return
    entry = sidecar["datasets"].get(dataset["id"])
    if entry is None:
        return
    if not isinstance(entry, dict) or not isinstance(entry.get("data"), dict):
        raise ValueError("Invalid legacy language census.")
    repos = {(row["repo"], row["sha"]) for row in dataset["rows"]}
    data = entry["data"]
    # A stale sidecar is not a substitute for this dataset's own pinned tree.
    if _repository_set(entry.get("repositories")) != repos or _languages(data.get("selectedLanguages")) != dataset["languages"]:
        return
    data = dict(data)
    data.update(schemaVersion=1, id="languages", unit="files", sourceKind="pinned-tree-derived")
    if not isinstance(data.get("rows"), list):
        raise ValueError("Invalid legacy language census rows.")
    data["rows"] = [dict(row, available=True) if isinstance(row, dict) else row for row in data["rows"]]
    _validate_chart(data, "languages", repos)
    if ({row["repo"] for row in data["rows"]} != {repo for repo, _ in repos}
            or len(data["rows"]) != len(repos)
            or data["kind"] != "stacked"
            or set(data["categories"]) - (_LANGUAGE_LABELS.keys() | {"other"})):
        raise ValueError("Invalid legacy language census coverage.")
    # The source cells are counts of every tracked regular file; they cannot
    # be smaller than the corresponding included discovery population.
    included = {row["repo"]: row["total"] for row in dataset["rows"] if row["mode"] == "included"}
    if any(row["total"] < included[row["repo"]] for row in data["rows"]):
        raise ValueError("Language census is smaller than the measured file cohort.")
    figure = next(figure for figure in dataset["figures"] if figure["id"] == "languages")
    figure.update(data=data, sourceKind="pinned-tree-derived",
                  dataSource=_relative(wilson_dir / "web/data/legacy_census.json", wilson_dir))


def _load_legacy_census(wilson_dir):
    path = wilson_dir / "web/data/legacy_census.json"
    if not path.exists():
        return None
    census = _json(path)
    if not isinstance(census, dict) or census.get("schemaVersion") != 1 or not isinstance(census.get("datasets"), dict):
        raise ValueError("Invalid legacy language census file.")
    return census


def _archive_run(wilson_dir, entry) -> tuple[dict, set[str]]:
    """Verify a completed archive manifest and adapt its run for the dashboard."""
    if not isinstance(entry, dict):
        raise ValueError("Invalid archive index entry.")
    run_id = _run_id(entry.get("runId"))
    prefix = f"web/data/{run_id}"
    root = wilson_dir / prefix
    if (entry.get("manifest") != f"{run_id}/manifest.json" or entry.get("source") != f"{run_id}/run.json"
            or root.resolve() != root):
        raise ValueError("Invalid archive index paths.")
    manifest = _json(root / "manifest.json")
    if not isinstance(manifest, dict) or manifest.get("schemaVersion") != 1 or manifest.get("runId") != run_id or manifest.get("run") != "run.json":
        raise ValueError("Invalid run manifest.")
    artifacts = manifest.get("artifacts")
    if not isinstance(artifacts, list):
        raise ValueError("Invalid run artifact list.")
    declared = {}
    for item in artifacts:
        if not isinstance(item, dict):
            raise ValueError("Invalid run artifact.")
        name, size, digest = item.get("path"), item.get("size"), item.get("sha256")
        if (not isinstance(name, str) or name not in _VERSIONED_ARTIFACTS or name in declared
                or type(size) is not int or size < 0 or not isinstance(digest, str)
                or not re.fullmatch(r"[0-9a-f]{64}", digest)):
            raise ValueError("Unsafe or invalid archive artifact path/metadata.")
        path = root / name
        if not path.is_file() or path.resolve() != path or path.stat().st_size != size:
            raise ValueError(f"Archive artifact is missing or differs from manifest: {name}.")
        # Keep the standalone report and Pages tools usable with the local
        # system Python, where hashlib.file_digest may not yet be available.
        checksum = hashlib.sha256()
        with path.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                checksum.update(chunk)
        actual = checksum.hexdigest()
        if actual != digest:
            raise ValueError(f"Archive artifact hash differs from manifest: {name}.")
        declared[name] = item

    def require(name):
        if name not in declared:
            raise ValueError(f"Missing manifest entry for {name}.")
        return root / name

    run = _json(require("run.json"))
    if not isinstance(run, dict) or run.get("schemaVersion") != 1 or run.get("runId") != run_id:
        raise ValueError("Invalid run JSON.")
    for key in ("createdAt", "completedAt", "targetBasis", "languages", "rq1Complete"):
        if key not in run or not _same_json(run[key], entry.get(key)):
            raise ValueError(f"Run metadata differs from index: {key}.")
    for key in ("createdAt", "completedAt"):
        if run[key] != manifest.get(key):
            raise ValueError(f"Run metadata differs from manifest: {key}.")
    catalog = manifest.get("catalog")
    if catalog is not None and (not isinstance(catalog, dict)
                                 or any(not _same_json(catalog.get(key), run[key]) for key in
                                        ("targetBasis", "languages", "rq1Complete"))):
        raise ValueError("Archive catalog differs from run metadata.")
    created, completed = _run_date(run["createdAt"]), _run_date(run["completedAt"])
    if completed < created:
        raise ValueError("Run completion precedes its start.")
    basis, languages = run["targetBasis"], _languages(run["languages"])
    complete = run["rq1Complete"]
    if basis not in {"origin", "snapshot"} or type(complete) is not bool:
        raise ValueError("Invalid run scope or completion status.")
    repos = _repository_set(run.get("repositories"), pinned=complete)
    rows = run.get("rows")
    if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
        raise ValueError("Invalid run summary rows.")
    if rows:
        if {(row.get("repo"), row.get("sha")) for row in rows} != repos:
            raise ValueError("Summary pins differ from archived run metadata.")
        if any(_languages(row.get("languages")) != languages for row in rows):
            raise ValueError("Summary languages differ from archived run metadata.")
    source = run.get("source")
    if source is not None:
        if source != "summary.csv":
            raise ValueError("Unexpected archive summary path.")
        if (not _same_json(_read_summary_rows(require(source)), rows)
                or not _same_json(_json(require("summary.json")), rows)):
            raise ValueError("Archived summary.csv, summary.json and run.json differ.")
    elif rows or complete:
        raise ValueError("Complete or nonempty archived summary requires its CSV and JSON.")
    if complete:
        _, row_basis, row_languages = _validate_summary_rows(rows)
        if row_basis != basis or row_languages != languages:
            raise ValueError("Archive scope differs from summary.")
    summary_charts = _legacy_chart_data(rows) if complete else {}
    refs = {"run.json"}
    if source:
        refs.update({"summary.csv", "summary.json"})
    pairs = run.get("pairsSource")
    if pairs is not None:
        if pairs != "pairs.csv":
            raise ValueError("Unexpected archive pair details path.")
        require(pairs)
        require("pairs.json")
        refs.update({"pairs.csv", "pairs.json"})

    provided = run.get("figures")
    if not isinstance(provided, list) or not all(isinstance(figure, dict) for figure in provided):
        raise ValueError("Invalid archive figure list.")
    by_id = {figure.get("id"): figure for figure in provided}
    if len(provided) != len(by_id) or set(by_id) - {item[0] for item in _FIGURES}:
        raise ValueError("Unknown or duplicate archive figure.")
    figures = []
    for number, (figure_id, label, _) in enumerate(_FIGURES):
        src, data_src = f"figures/figure_{number}.png", f"figures/figure_{number}.json"
        figure = {"id": figure_id, "label": label, "src": f"{prefix}/{src}", "available": False}
        if figure_id in by_id:
            archived = by_id[figure_id]
            if archived.get("src") != src or archived.get("dataSource") != data_src:
                raise ValueError("Unexpected archive figure path.")
            refs.update({src, data_src})
            require(src)
            data = _json(require(data_src))
            if not _same_json(data, archived.get("data")):
                raise ValueError("Run chart differs from archived chart JSON.")
            _validate_chart(data, figure_id, repos)
            if figure_id == "languages":
                if (_languages(data.get("selectedLanguages")) != languages
                        or {row["repo"] for row in data["rows"]} != {repo for repo, _ in repos}
                        or len(data["rows"]) != len(repos)
                        or not all(row["available"] for row in data["rows"])
                        or set(data["categories"]) - (_LANGUAGE_LABELS.keys() | {"other"})):
                    raise ValueError("Archived language census does not match run metadata.")
                included = {row["repo"]: row.get("total") for row in rows if row.get("mode") == "included"}
                if any(type(included.get(row["repo"])) is int and row["total"] < included[row["repo"]]
                       for row in data["rows"]):
                    raise ValueError("Archived language census is smaller than the measured cohort.")
            elif figure_id in summary_charts:
                expected = summary_charts[figure_id]
                if (data["kind"] != expected["kind"] or set(data["categories"]) != set(expected["categories"])
                        or _chart_counts(data) != _chart_counts(expected)):
                    raise ValueError(f"{figure_id} chart differs from its RQ1 summary.")
            figure.update(available=True, data=data, dataSource=f"{prefix}/{data_src}",
                          sourceKind="run-exported", size=declared[src]["size"],
                          sha256=declared[src]["sha256"], modifiedAt=manifest["completedAt"],
                          mtimeNs=str(int(completed.timestamp() * 1_000_000_000)))
        figures.append(figure)
    if set(declared) != refs:
        raise ValueError("Archive manifest contains unreferenced artifacts.")
    metadata = manifest.get("metadata")
    if not isinstance(metadata, dict):
        raise ValueError("Invalid archive metadata.")
    baseline_metadata = metadata.get("nameBaseline")
    if baseline_metadata is not None:
        if (not isinstance(baseline_metadata, dict) or baseline_metadata.get("schemaVersion") != 1
                or baseline_metadata.get("enabled") is not True):
            raise ValueError("Invalid naming Baseline archive metadata.")
        for key in ("sourceFolders", "testFolders"):
            if key in baseline_metadata and _baseline_folders(baseline_metadata[key]) != baseline_metadata[key]:
                raise ValueError("Invalid normalized naming Baseline archive layout hints.")
        if complete and any(row.get("rq1_name_baseline") is None for row in rows):
            raise ValueError("Naming Baseline enabled, but missing a complete comparison.")
    outputs = metadata.get("outputs")
    if outputs is not None:
        expected = {f"draw_{figure_id}": figure_id in by_id for figure_id, *_ in _FIGURES}
        expected.update(csv_summary=source is not None, csv_pairs=pairs is not None)
        if (not isinstance(outputs, dict)
                or any(not _same_json(outputs.get(key), value) for key, value in expected.items())):
            raise ValueError("Archive output flags differ from saved artifacts.")
    scope = ", ".join(_LANGUAGE_LABELS[name] for name in languages) if languages else "All languages"
    dataset = {"schemaVersion": 1, "archive": True, "id": run_id, "runId": run_id,
               "title": f"{basis.title()} · {scope} · {run_id}", "status": "complete" if complete else "partial",
               "rq1Complete": complete, "createdAt": run["createdAt"], "completedAt": run["completedAt"],
               "modifiedAt": run["completedAt"], "mtimeNs": str(int(completed.timestamp() * 1_000_000_000)),
               "targetBasis": basis, "languages": languages, "rows": rows, "figures": figures,
               "repositories": run["repositories"], "source": f"{prefix}/{source}" if source else None,
               "runSource": f"{prefix}/run.json", "manifestSource": f"{prefix}/manifest.json"}
    if baseline_metadata is not None:
        dataset["nameBaselineSettings"] = {
            key: baseline_metadata[key] for key in ("sourceFolders", "testFolders") if key in baseline_metadata}
    if source:
        dataset["summarySource"] = f"{prefix}/summary.json"
    if pairs:
        dataset["pairsSource"] = f"{prefix}/{pairs}"
    # Detailed pairs remain local/private and are not public site artifacts.
    public_files = {f"{prefix}/{name}" for name in refs - {"pairs.csv", "pairs.json"}}
    public_files.add(f"{prefix}/manifest.json")
    return dataset, public_files


def _archives(wilson_dir, *, strict=False):
    """Load the committed catalog, ignoring incomplete/corrupt entries locally."""
    wilson_dir = Path(wilson_dir).resolve()
    root = wilson_dir / "web/data"
    index_path = root / "index.json"
    complete, partial, ignored, files = [], [], [], set()
    directories = {path.name for path in root.iterdir()
                   if path.is_dir() and _RUN_ID_PATTERN.fullmatch(path.name)} if root.is_dir() else set()
    if not index_path.exists():
        if directories:
            reason = "Run folders exist but their archive index is missing."
            if strict:
                raise ValueError(reason)
            ignored.append({"source": _relative(index_path, wilson_dir), "reason": reason})
        return complete, partial, ignored, files
    try:
        index = _json(index_path)
        if not isinstance(index, dict) or index.get("schemaVersion") != 1 or not isinstance(index.get("runs"), list):
            raise ValueError("Invalid archive index schema.")
        entries = index["runs"]
        ids = [_run_id(entry.get("runId") if isinstance(entry, dict) else None) for entry in entries]
        if len(ids) != len(set(ids)) or index.get("latestId") != (ids[0] if ids else None):
            raise ValueError("Inconsistent archive index versions.")
    except (OSError, UnicodeError, ValueError, TypeError, KeyError, OverflowError) as exc:
        if strict:
            raise
        return complete, partial, [{"source": _relative(index_path, wilson_dir), "reason": str(exc)}], files
    files.add("web/data/index.json")
    for run_id in sorted(directories - set(ids)):
        reason = "Unindexed archive directory; publish a verified archive index before uploading."
        if strict:
            raise ValueError(f"{run_id}: {reason}")
        ignored.append({"source": f"web/data/{run_id}/manifest.json", "reason": reason})
    for entry in entries:
        try:
            dataset, assets = _archive_run(wilson_dir, entry)
            (complete if dataset["rq1Complete"] else partial).append(dataset)
            files.update(assets)
        except (OSError, UnicodeError, csv.Error, ValueError, TypeError, KeyError, OverflowError) as exc:
            if strict:
                raise
            ignored.append({"source": f"web/data/{entry['runId']}/manifest.json", "reason": str(exc)})
    for datasets in (complete, partial):
        datasets.sort(key=lambda dataset: (int(dataset["mtimeNs"]), dataset["id"].split("_v")[0],
                                           int(dataset["id"].split("_v")[1])), reverse=True)
    return complete, partial, ignored, files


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
    """Refresh the generated offline adapter from verified immutable runs.

    Archives take precedence over the mutable results/ directory. Distinct older
    CSV reports are kept as legacy fallbacks and retain their separate provenance.
    Explicit languages and target_basis are used by main.py after a successful
    run; a standalone refresh reads those settings from the literal constructor.
    """
    wilson_dir = Path(wilson_dir).resolve()
    preferred = Path(preferred_output_dir).resolve() if preferred_output_dir is not None else None
    configuration_error = None
    expected_repos = None
    name_baseline = False
    baseline_settings = {}
    try:
        defaults, basis, expected_repos, name_baseline, baseline_settings = _configured_main(wilson_dir)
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
    archived, partial, ignored, _ = _archives(wilson_dir)
    latest = sorted([*archived, *partial], key=lambda item: (int(item["mtimeNs"]),
                                                            item["id"].split("_v")[0],
                                                            int(item["id"].split("_v")[1])), reverse=True)
    latest = latest[0] if latest else None
    try:
        census = _load_legacy_census(wilson_dir)
    except (OSError, UnicodeError, ValueError, TypeError, KeyError) as exc:
        census = None
        ignored.append({"source": "web/data/legacy_census.json", "reason": str(exc)})
    legacy, duplicates = [], []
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
            duplicate = next((dataset for dataset in archived if dataset["rows"] == candidate["rows"]
                              and dataset["languages"] == candidate["languages"]
                              and dataset["targetBasis"] == candidate["targetBasis"]), None)
            if duplicate:
                duplicates.append({"source": candidate["source"], "runId": duplicate["runId"]})
                continue
            try:
                _legacy_census(candidate, census, wilson_dir)
            except (ValueError, TypeError, KeyError) as exc:
                ignored.append({"source": "web/data/legacy_census.json", "dataset": candidate["id"], "reason": str(exc)})
            legacy.append(candidate)
        except (OSError, UnicodeError, csv.Error, ValueError, TypeError, KeyError, OverflowError) as exc:
            ignored.append({"source": _relative(path, wilson_dir), "reason": str(exc)})

    legacy.sort(key=lambda item: (-int(item["mtimeNs"]), item["id"]))
    datasets = [*archived, *legacy]
    expected_source = _relative(expected_summary, wilson_dir)
    def configured_scope(dataset):
        return (dataset["targetBasis"] == chosen_basis and dataset["languages"] == chosen
                and (expected_repos is None or {row["repo"] for row in dataset["rows"]} == expected_repos)
                and (not name_baseline or (
                    all(row.get("rq1_name_baseline") is not None for row in dataset["rows"])
                    and all(dataset.get("nameBaselineSettings", {}).get(k) == v
                            for k, v in baseline_settings.items()))))
    configured_dataset = next((d for d in archived if configured_scope(d)), None)
    configured_dataset = configured_dataset or next((d for d in legacy if d["source"] == expected_source
                                                          and configured_scope(d)), None)
    ready = configured_dataset is not None and configuration_error is None
    preferred_source = _relative(preferred / "summary.csv", wilson_dir) if preferred is not None else None
    # A new successful archive is the canonical source (including when main.py
    # passes its mutable results/ directory). An explicit version directory may
    # still be requested for reproducibility.
    preferred_run = next((d for d in archived if d["source"] == preferred_source), None)
    manual_preferred = None
    if preferred_source and not languages_explicit:
        manual_preferred = next((d for d in legacy if d["source"] == preferred_source), None)
        alias = next((item["runId"] for item in duplicates if item["source"] == preferred_source), None)
        manual_preferred = manual_preferred or next((d for d in archived if d["id"] == alias), None)
    selected = preferred_run or manual_preferred or (archived[0] if archived else None)
    selected = selected or next((d for d in legacy if d["source"] == preferred_source), None) or (configured_dataset if ready else None)
    selected = selected or (datasets[0] if datasets else None)
    partial_configured = next((run for run in partial if run["targetBasis"] == chosen_basis
                               and run["languages"] == chosen
                               and (expected_repos is None or {r["repo"] for r in run["repositories"]} == expected_repos)), None)
    # With the explicit two-method configuration, old mutable PNG-only output
    # has no repository/policy provenance and cannot represent this new cohort.
    pending_figures = (partial_configured["figures"] if partial_configured else
                       [] if name_baseline else _figures(expected_dir, wilson_dir, language_only=True))
    configured = {"languages": chosen, "targetBasis": chosen_basis, "expectedSummary": expected_source,
                  "repositories": sorted(expected_repos) if expected_repos is not None else None,
                  "nameBaseline": name_baseline,
                  "nameBaselineSettings": baseline_settings,
                  "ready": ready, "figures": configured_dataset["figures"] if ready else pending_figures}
    if partial_configured:
        configured["partialRunId"] = partial_configured["runId"]
    if configured_dataset and configured_dataset.get("archive"):
        configured["runId"] = configured_dataset["runId"]
    if configuration_error:
        configured["error"] = configuration_error
    payload = {"configured": configured, "selectedId": selected["id"] if selected else None,
               "datasets": datasets, "partialRuns": partial, "ignoredReports": ignored,
               "duplicatedLegacyReports": duplicates, "latestRunId": latest["runId"] if latest else None,
               "latestRunComplete": latest["rq1Complete"] if latest else None}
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
