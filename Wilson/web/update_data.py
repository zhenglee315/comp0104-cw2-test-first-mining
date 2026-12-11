"""Build an offline-compatible projection of saved, versioned research runs.

This module intentionally reads existing reports only. It neither scans source
repositories nor starts the research pipeline, and uses just the standard library.
"""

from __future__ import annotations

import argparse
import ast
import base64
import csv
from datetime import datetime, timezone
import hashlib
import io
import json
import os
from pathlib import Path, PurePosixPath
import re
import sys
from tempfile import NamedTemporaryFile

# Retain the direct, standard-library-only command used by the offline site.
if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from COMMON.research_scope import normalize_research_exclusions
from COMMON.hybrid_union_contract import FILES as UNION_FILES, POLICY as UNION_POLICY, LEGACY_POLICY, validate_summary as validate_union_summary, validate_audit as validate_union_audit, valid_pr as valid_union_pr
from COMMON.vic_original_contract import FILES as VIC_ORIGINAL_FILES, POLICY as VIC_ORIGINAL_POLICY, validate_summary as validate_vic_original, validate_audit as validate_vic_original_audit
# The stage CSV contract is standard-library-only; this offline adapter can
# validate archives without importing the mining/parser dependencies.
from Wilson.scripts.stage_outputs import STAGE_FILES
from Wilson.scripts.flow_metrics import flow_metrics_from_summary
from Wilson.scripts.performance_outputs import PERFORMANCE_FILE, validate_performance_metrics

WILSON_DIR = Path(__file__).resolve().parents[1]
_UNSET = object()
_MODES = {"included", "automatic", "manual"}
AUTOMATIC_SCOPE_POLICY = "airflow-breeze-pytest-runner-v3"
_AUTOMATIC_SCOPE_POLICIES = {"airflow-breeze-v1", "airflow-breeze-pytest-v2", AUTOMATIC_SCOPE_POLICY}
_RESEARCH_SCOPE_REQUIRED_POLICIES = {"airflow-breeze-pytest-v2", AUTOMATIC_SCOPE_POLICY}
_FIGURES = (
    ("languages", "Figure 0 · Repository language composition", "repository_language_composition.png"),
    ("files", "Figure 1 · Test-file discovery", "test_file_counts.png"),
    ("exclusions", "Figure 2 · Scan exclusions", "folder_exclusion_counts.png"),
    ("test_exclusions", "Figure 3 · Test files by exclusion mode", "test_file_exclusion_counts.png"),
    ("rq1_matching", "Figure 4 · Test-to-module matching", "rq1_matching_by_exclusion_mode.png"),
    ("rq1_timing", "Figure 5 · Git introduction order", "rq1_timing_by_exclusion_mode.png"),
    ("baseline_matching", "Figure 6 · Baseline (Vic) matching", "rq1_baseline_matching_by_exclusion_mode.png"),
    ("baseline_timing", "Figure 7 · Baseline (Vic) Git introduction order", "rq1_baseline_timing_by_exclusion_mode.png"),
    ("pair_git_timing", "Figure 8 · Git-level test–module pair timing", "rq1_pair_git_timing.png"),
    ("pair_pr_adjusted_timing", "Figure 9 · PR-adjusted test–module pair timing", "rq1_pair_pr_adjusted_timing.png"),
    ("vic_original_matching","Figure 10 - Vic Original matching","vic_original_matching.png"),
    ("vic_original_timing","Figure 11 - Vic Original Git timing","vic_original_timing.png"),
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
_JSON_FIELDS = {"rq1_vic_original", "rq1_vic_hybrid", "scope_rules", "scope_notes", "patterns", "test_folders", "languages",
                "rq1_timing_by_match", "rq1_snapshot_baseline", "rq1_recovered_modules", "rq1_name_baseline",
                "research_scope_rules", "rq1_pr_timing"}
_NAME_RULES = ("same_name", "test_init", "name_as_path", "drop_last_word")
NAME_BASELINE_RULES = {1: _NAME_RULES, 2: (*_NAME_RULES, "similar_name")}
NAME_BASELINE_POLICIES = {1: "vic-naming-adapted", 2: "vic-name-code-v2"}
NAME_BASELINE_SCHEMA_VERSION = 2
_NAME_TIMINGS = ("before", "same", "after", "unclear", "history_unresolved")
_METHODS = ("assertion", "baseline", "vic_original", "hybrid")
_PR_SCHEMA_VERSION = 1
_PR_MODES = {"off", "local", "fetch"}
_PR_OUTCOMES = ("before", "same", "after", "unclear", "unavailable")
_PAIR_FIGURES = {"pair_git_timing", "pair_pr_adjusted_timing"}
_PAIR_LABELS = dict(zip(_NAME_TIMINGS, ("Before", "Same", "After", "Unclear", "History unresolved")))
_FILE_KEYS = ("before", "same", "after", "unclear", "mixed", "unresolved")
_BASELINE_FIGURES = {"baseline_matching", "baseline_timing"}
_MEASURED = {"compared", "no_tests_retained", "no_python_tests_in_cohort"}
_DETECTOR_FIELDS = ("both_detectors", "tree_sitter_only", "pattern_only")
_MATCH_LABELS = dict(zip(("Single", "Multiple", "Ambiguous", "Unmatched", "Review required"), _MATCH_FIELDS))
_TIMING_LABELS = ("After", "Same", "Before", "Unclear", "Mixed", "Unresolved")
_RUN_ID_PATTERN = re.compile(r"\d{4}_\d{2}_\d{2}_v\d{3,}")
_VERSIONED_ARTIFACTS = {
    "run.json", "summary.csv", "summary.json", "flow_metrics.json", PERFORMANCE_FILE, "pairs.csv", "pairs.json", "test_files.csv", *STAGE_FILES.values(), *VIC_ORIGINAL_FILES.values(), *UNION_FILES.values(),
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


def _methods(value, *, allow_empty=False, dedupe=False):
    """Canonical method list; empty is allowed only for completed-method metadata."""
    if (not isinstance(value, (list, tuple)) or not all(isinstance(v, str) for v in value)
            or (not dedupe and len(value) != len(set(value))) or set(value) - set(_METHODS)
            or (not value and not allow_empty)):
        raise ValueError("Invalid RQ1 method selection.")
    if {"hybrid","vic_original"} & set(value) and "assertion" not in value:
        raise ValueError("Hybrid requires recorded Assertion pairing.")
    return [method for method in _METHODS if method in value]


def _folder_list(value, *, allow_root=False):
    """Mirror the analyzer's normalized literal Git-relative directory prefixes."""
    if not isinstance(value, (tuple, list)) or not all(isinstance(v, str) for v in value):
        raise ValueError("Expected a list of repository-relative directories.")
    folders = []
    for folder in value:
        path = PurePosixPath(folder)
        if folder == "." and allow_root:
            continue
        if (path == PurePosixPath(".") or path.is_absolute() or ".." in path.parts
                or any(c in folder for c in "\0*?[]\\")):
            raise ValueError(f"Invalid repository directory: {folder!r}.")
        folders.append(path.as_posix())
    return ["."] if allow_root and "." in value else list(dict.fromkeys(folders))


def _pattern_list(value):
    if not isinstance(value, (tuple, list)) or not all(
            isinstance(p, str) and p and not any(c in p for c in "/\\\0") for p in value):
        raise ValueError("Expected a list of filename globs.")
    return list(dict.fromkeys(value))


def _repo_settings(value, repos, normalize, *, default=None):
    """Project per-repository config without pretending to know absent repositories."""
    if isinstance(value, dict):
        if any(not isinstance(repo, str) or not repo for repo in value):
            raise ValueError("Settings must be mapped by repository name.")
        normalized = {repo: normalize(setting) if setting is not None else None
                      for repo, setting in value.items()}
        return {repo: normalized.get(repo, default) for repo in sorted(repos or value)}
    if repos is None:
        return {}
    normalized = normalize(value) if value is not None else default
    return dict.fromkeys(sorted(repos), normalized)


def _configured_main(wilson_dir: Path):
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
    name_baseline = literal("name_baseline", None)
    if name_baseline is not None and type(name_baseline) is not bool:
        raise ValueError("Invalid configured naming Baseline flag.")
    explicit = literal("methods", None)
    methods = (_methods(explicit, dedupe=True) if explicit is not None
               else ["assertion", "baseline"] if name_baseline else ["assertion"])
    if explicit is not None and name_baseline is not None and (
            name_baseline != ("baseline" in methods)):
        raise ValueError("Conflicting methods and name_baseline settings.")
    if methods == ["baseline"]:
        basis = "snapshot"
    baseline_settings = {}
    if "baseline" in methods:
        for parameter, key in (("name_baseline_source_folders", "sourceFolders"),
                               ("name_baseline_test_folders", "testFolders")):
            if parameter in keywords and literal(parameter, None) is not None:
                baseline_settings[key] = _baseline_folders(literal(parameter, None))
    research_settings = normalize_research_exclusions(literal("research_exclusions", None))
    # Manual mode is configured on run(), not on the constructor. With no
    # explicit argument the actual analysis uses its active exclusion setting.
    run_calls = [node for node in ast.walk(tree) if isinstance(node, ast.Call)
                 and isinstance(node.func, ast.Attribute) and node.func.attr == "run"
                 and any(kw.arg == "manual_exclude_folders" for kw in node.keywords)]
    if len(run_calls) > 1:
        raise ValueError("Expected at most one manual exclusion policy in main.py.")
    manual_arg = next((kw.value for node in run_calls for kw in node.keywords
                       if kw.arg == "manual_exclude_folders"), None)
    manual = ast.literal_eval(manual_arg) if manual_arg is not None else None
    manual = literal("exclude_folders", None) if manual is None else manual
    manual_map = _repo_settings(manual, repos, _folder_list)
    pattern_map = _repo_settings(literal("patterns", ()), repos, _pattern_list, default=[])
    root_map = _repo_settings(literal("test_folders", (".",)), repos,
                              lambda value: _folder_list(value, allow_root=True), default=["."])
    scope_settings = {
        "researchExclusions": research_settings,
        "testFolders": {repo: folders if folders is not None else ["."] for repo, folders in root_map.items()},
        "patterns": {repo: patterns or [] for repo, patterns in pattern_map.items()},
        "manualExcludeFolders": {repo: folders for repo, folders in manual_map.items() if folders is not None},
        "manualConfigured": {repo: folders is not None for repo, folders in manual_map.items()},
    }
    # If a historical minimal run omits these settings, do not declare
    # explicitly configured discovery policies to have been measured.
    checks = {key for parameter, key in (("patterns", "patterns"), ("test_folders", "testFolders"))
              if parameter in keywords}
    if manual_arg is not None or "exclude_folders" in keywords:
        checks.update(("manualExcludeFolders", "manualConfigured"))
    if "research_exclusions" in keywords:
        checks.add("researchExclusions")
    pr_mode = literal("pr_mode", None)
    if pr_mode is not None and pr_mode not in _PR_MODES:
        raise ValueError("Invalid configured PR timing mode.")
    pr_policy = {"schemaVersion": _PR_SCHEMA_VERSION, "mode": pr_mode} if pr_mode is not None else None
    if {"hybrid","vic_original"} & set(methods):
        history_fetch = literal("vic_history_fetch", False)
        if type(history_fetch) is not bool:
            raise ValueError("Invalid hybrid history acquisition option.")
        scope_settings["vicHybridHistoryFetch"] = history_fetch
    return languages, basis, repos, methods, baseline_settings, explicit is not None, scope_settings, checks, pr_policy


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


def _row_research_rules(row):
    """Verify a unique, non-overlapping partition of measured scope exclusions."""
    count, rules = row.get("research_scope_excluded_files"), row.get("research_scope_rules")
    if count is None and rules is None:
        return None  # Historical evidence is unavailable, not a measured zero.
    if (type(count) is not int or count < 0 or not isinstance(rules, list)
            or any(not isinstance(rule, dict) or set(rule) != {"path", "kind", "reason", "excluded_files"}
                   or type(rule["excluded_files"]) is not int or rule["excluded_files"] < 0 for rule in rules)):
        raise ValueError("Invalid research scope exclusion counts or rules.")
    settings = [{key: value for key, value in rule.items() if key != "excluded_files"} for rule in rules]
    canonical = normalize_research_exclusions({row["repo"]: settings})[row["repo"]]
    if canonical != settings or sum(rule["excluded_files"] for rule in rules) != count:
        raise ValueError("Research scope rule counts do not reconcile.")
    if type(row.get("test_candidates")) is not int or count > row["test_candidates"]:
        raise ValueError("Research scope exclusions exceed test candidates.")
    selected = row.get("rq1_selected")
    if selected is not None:
        total_excluded = row["test_candidates"] - selected
        if count > total_excluded or row.get("rq1_scope_excluded_files") != total_excluded:
            raise ValueError("Research scope exclusions do not reconcile with the selected cohort.")
    return canonical


def _measured_scope_settings(rows):
    """Saved CSV settings, available only when all relevant rows agree."""
    repo_rows = {}
    for row in rows:
        repo_rows.setdefault(row["repo"], []).append(row)
    projection = {}
    for source, target, normalize in (
            ("patterns", "patterns", _pattern_list),
            ("test_folders", "testFolders", lambda value: _folder_list(value, allow_root=True))):
        mapping = {}
        for repo, values in repo_rows.items():
            settings = [row.get(source) for row in values]
            if all(value is None for value in settings):
                continue
            if any(value is None or normalize(value) != value or value != settings[0] for value in settings):
                raise ValueError(f"Saved {source} differs across rows for {repo}.")
            mapping[repo] = settings[0]
        if mapping:
            projection[target] = mapping
    research = {}
    row_rules = {repo: [_row_research_rules(row) for row in values] for repo, values in repo_rows.items()}
    if any(rule is not None for rules in row_rules.values() for rule in rules):
        for repo, rules in row_rules.items():
            if any(rule is None or rule != rules[0] for rule in rules):
                raise ValueError(f"Incomplete or inconsistent research scope evidence for {repo}.")
            research[repo] = rules[0]
        projection["researchExclusions"] = research
    return projection


def _validate_pr_timing(value, git, selected, *, baseline=False):
    """Reconcile the second timing view with the original, immutable pair counts."""
    if value is None:
        return True
    if isinstance(value,dict) and value.get("schemaVersion")==2:
        return not baseline and valid_union_pr(value,git,selected)
    if not isinstance(value, dict) or type(value.get("schemaVersion")) is not int or value["schemaVersion"] != _PR_SCHEMA_VERSION:
        return False
    pair, same, files = (value.get(k) for k in ("pair_counts", "same_pair_outcomes", "file_counts"))
    if any(not isinstance(obj, dict) or set(obj) != set(keys) or not _has_counts(obj, keys)
           for obj, keys in ((pair, _NAME_TIMINGS), (same, _PR_OUTCOMES), (files, _FILE_KEYS))):
        return False
    if sum(same.values()) != git["same"] or sum(pair.values()) != sum(git.values()) or sum(files.values()) != selected:
        return False
    expected = {**git, "before": git["before"] + same["before"], "after": git["after"] + same["after"],
                "same": git["same"] - same["before"] - same["after"]}
    if pair != expected:
        return False
    if baseline:
        expected_file = {key: pair[key] for key in ("before", "same", "after", "unclear")}
        expected_file.update(mixed=0, unresolved=selected - sum(expected_file.values()))
        if files != expected_file:
            return False
    return True


def _pr_presence(rows):
    """A measurement policy must cover all measured methods/bases/modes, not some."""
    present = []
    for row in rows:
        if row.get("rq1_status") in _MEASURED:
            present.append(row.get("rq1_pr_timing") is not None)
            if row.get("rq1_target_basis") == "origin":
                snapshot = row.get("rq1_snapshot_baseline")
                present.append(isinstance(snapshot, dict) and snapshot.get("rq1_pr_timing") is not None)
        for measured in (row, row.get("rq1_snapshot_baseline") or {}):
            if measured.get("rq1_vic_hybrid") is not None:
                present.append(measured["rq1_vic_hybrid"].get("rq1_pr_timing") is not None)
        if row.get("rq1_vic_original") is not None:
            present.append(row["rq1_vic_original"].get("pr_timing") is not None)
        if row.get("rq1_name_baseline") is not None:
            present.append(row["rq1_name_baseline"].get("pr_timing") is not None)
    if any(present) and not all(present):
        raise ValueError("Incomplete PR timing coverage across methods, bases or modes.")
    return bool(present) and all(present)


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
    if (row.get("rq1_pr_timing") or {}).get("schemaVersion")==2 and row.get("timingPolicy")!=UNION_POLICY:
        return False
    return _validate_pr_timing(row.get("rq1_pr_timing"), {key: row["rq1_pair_" + key] for key in _NAME_TIMINGS}, selected)


def _validate_name_baseline(row: dict) -> bool:
    """Do not treat absent historical comparison results as zero observations."""
    baseline = row.get("rq1_name_baseline")
    if baseline is None:
        return True
    if (not isinstance(baseline, dict) or type(baseline.get("schemaVersion")) is not int
            or baseline["schemaVersion"] not in NAME_BASELINE_RULES):
        return False
    partition = ("linked", "ambiguous", "unmatched", "unsupported")
    if (not _has_counts(baseline, ("selected", *partition, *_NAME_TIMINGS))
            or baseline["selected"] != row.get("rq1_selected")
            or sum(baseline[key] for key in partition) != baseline["selected"]
            or sum(baseline[key] for key in _NAME_TIMINGS) != baseline["linked"]):
        return False
    rules = baseline.get("rule_counts")
    measured_rules = NAME_BASELINE_RULES[baseline["schemaVersion"]]
    if (not isinstance(rules, dict) or set(rules) != set(measured_rules)
            or not _has_counts(rules, measured_rules) or sum(rules.values()) != baseline["linked"]):
        return False
    pr = baseline.get("pr")
    if pr is not None:
        outcomes = {"before", "same", "after", "unclear", "unavailable"}
        if (not isinstance(pr, dict) or set(pr) != outcomes or not _has_counts(pr, outcomes)
                or sum(pr.values()) != baseline["same"]):
            return False
    refinement = baseline.get("pr_timing")
    if refinement is not None and (not isinstance(refinement, dict) or
                                   (pr is not None and refinement.get("same_pair_outcomes") != pr)):
        return False
    return _validate_pr_timing(refinement, {key: baseline[key] for key in _NAME_TIMINGS},
                               baseline["selected"], baseline=True)


def _measured_baseline_schema(rows):
    """One measured Baseline contract per run; missing metrics remain missing."""
    schemas = {
        row["rq1_name_baseline"]["schemaVersion"] for row in rows
        if row.get("rq1_name_baseline") is not None
    }
    if len(schemas) > 1:
        raise ValueError("Mixed naming Baseline schema versions in one run.")
    return next(iter(schemas), None)


def _measured_baseline_metadata(rows):
    schema = _measured_baseline_schema(rows)
    return ({"nameBaselineSchemaVersion": schema,
             "nameBaselinePolicy": NAME_BASELINE_POLICIES[schema]} if schema is not None else {})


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


def _validate_hybrid(measured, vic_selected=None):
    hybrid = measured.get("rq1_vic_hybrid")
    if hybrid is None:
        return True
    if isinstance(hybrid,dict) and hybrid.get("schemaVersion")==2:
        return (_validate_rq1(hybrid) and hybrid.get("rq1_target_basis")==measured.get("rq1_target_basis")
                and hybrid.get("vicHistoryStatus") in {"complete","unavailable","not_needed"}
                and type(hybrid.get("vicHistoryFetch")) is bool
                and validate_union_summary(hybrid,measured["rq1_selected"],vic_selected))
    return (isinstance(hybrid, dict) and hybrid.get("schemaVersion") == 1
            and hybrid.get("timingPolicy") == "wilson-pairing-vic-timing-v1"
            and hybrid.get("vicHistoryStatus") in {"complete", "unavailable", "not_needed"}
            and type(hybrid.get("vicHistoryFetch")) is bool
            and _validate_rq1(hybrid)
            and hybrid.get("rq1_target_basis") == measured.get("rq1_target_basis")
            and all(hybrid.get(k) == measured.get(k) for k in ("rq1_selected", *_MATCH_FIELDS))
            and sum(hybrid[k] for k in _PAIR_TIMING) == sum(measured[k] for k in _PAIR_TIMING))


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
    baseline_only = all(row.get("rq1_status") == "baseline_compared" for row in rows)
    if any(row.get("rq1_status") == "baseline_compared" for row in rows) and not baseline_only:
        raise ValueError("A single run cannot mix baseline-only and assertion-measured rows.")
    if baseline_only and basis != "snapshot":
        raise ValueError("The naming Baseline measures pinned snapshot targets.")

    by_repo = {}
    for row in rows:
        repo, sha, mode = row.get("repo"), row.get("sha"), row.get("mode")
        if not repo or not isinstance(sha, str) or not re.fullmatch(r"[0-9a-fA-F]{40}|[0-9a-fA-F]{64}", sha):
            raise ValueError("Missing repository or pinned Git SHA.")
        if mode not in _MODES | {"active"} or mode in by_repo.setdefault(repo, {}):
            raise ValueError("Missing or duplicate exclusion mode.")
        assertion_fields = (*_MATCH_FIELDS, *_SINGLE_TIMING, *_FILE_TIMING, *_PAIR_TIMING,
                            "rq1_snapshot_baseline", "rq1_timing_by_match", "rq1_known_origins",
                            "rq1_git_evidence_files", "rq1_git_incomplete_files", "rq1_unsupported_language",
                            "rq1_recovered_modules", "rq1_pr_timing")
        measured = (_has_counts(row, ("rq1_selected",)) and row.get("rq1_name_baseline") is not None
                    and all(row.get(field) is None for field in assertion_fields)) if baseline_only else _validate_rq1(row)
        if (not _has_counts(row, ("total", "test_functions", "excluded_files", *_FILE_FIELDS))
                or sum(row[key] for key in _FILE_FIELDS) != row["total"] or not measured
                or row["rq1_selected"] > row["test_candidates"]
                or not _validate_name_baseline(row) or not _validate_hybrid(row, (row.get("rq1_vic_original") or {}).get("selected"))):
            raise ValueError("Incomplete or inconsistent matching/timing counts.")
        discovery = ("tree_sitter_only", "pattern_only", "both_detectors")
        if any(row.get(key) is not None for key in discovery) and (
                not _has_counts(row, discovery) or sum(row[key] for key in discovery) != row["test_candidates"]):
            raise ValueError("Inconsistent discovery counts.")
        scope_excluded = row.get("rq1_scope_excluded_files")
        if scope_excluded is not None and (type(scope_excluded) is not int
                                           or scope_excluded != row["test_candidates"] - row["rq1_selected"]):
            raise ValueError("Inconsistent scope-excluded count.")
        if basis == "origin":
            baseline = row.get("rq1_snapshot_baseline")
            if (not isinstance(baseline, dict) or not _validate_rq1(baseline)
                    or baseline["rq1_selected"] != row["rq1_selected"] or not _validate_hybrid(baseline, (row.get("rq1_vic_original") or {}).get("selected"))
                    or (row.get("rq1_vic_hybrid") is None) != (baseline.get("rq1_vic_hybrid") is None)):
                raise ValueError("Missing or inconsistent snapshot baseline.")
        if row.get("rq1_vic_original") is not None:
            validate_vic_original(row["rq1_vic_original"])
        by_repo[repo][mode] = row
    if (any(row.get("rq1_name_baseline") is not None for row in rows)
            and any(row.get("rq1_name_baseline") is None for row in rows)):
        raise ValueError("Incomplete naming Baseline coverage across repository modes.")
    if any(row.get("rq1_vic_hybrid") is not None for row in rows) and any(row.get("rq1_vic_hybrid") is None for row in rows):
        raise ValueError("Incomplete hybrid coverage across repository modes.")
    if any(row.get("rq1_vic_original") is not None for row in rows):
        if any(row.get("rq1_vic_original") is None for row in rows):
            raise ValueError("Incomplete Vic Original coverage.")
        for modes in by_repo.values():
            if any(v["rq1_vic_original"] != next(iter(modes.values()))["rq1_vic_original"] for v in modes.values()):
                raise ValueError("Vic Original scope must be independent of Wilson modes.")
    _measured_baseline_schema(rows)
    _pr_presence(rows)
    for repo, modes in by_repo.items():
        if not _MODES <= modes.keys() or len({row["sha"] for row in modes.values()}) != 1:
            raise ValueError(f"Incomplete comparison or inconsistent pinned revision for {repo}.")
        total = modes["included"]["total"]
        if any(row["total"] + row["excluded_files"] != total for row in modes.values()):
            raise ValueError(f"Inconsistent exclusion counts for {repo}.")
    _measured_scope_settings(rows)
    return rows, basis, languages


def _completed_methods(rows):
    """Infer methods only from a reconciled complete summary (including old archives)."""
    if not rows:
        return []
    if all(row.get("rq1_status") == "baseline_compared" for row in rows):
        return ["baseline"]
    return ["assertion"] + (["baseline"] if all(row.get("rq1_name_baseline") is not None for row in rows) else []) + (["vic_original"] if all(row.get("rq1_vic_original") is not None for row in rows) else []) + (["hybrid"] if all(row.get("rq1_vic_hybrid") is not None for row in rows) else [])


def _read_summary(path: Path) -> tuple[list[dict], str, list[str] | None]:
    return _validate_summary_rows(_read_summary_rows(path))


def _summary_csv_download(path: Path, *, expected=None):
    """Embed exact original CSV bytes for a download from an offline file:// page."""
    content = path.read_bytes()
    digest = hashlib.sha256(content).hexdigest()
    if expected is not None and (len(content) != expected["size"] or digest != expected["sha256"]):
        raise ValueError("Original summary CSV differs from its archive manifest.")
    return {"encoding": "base64", "content": base64.b64encode(content).decode("ascii"),
            "size": len(content), "sha256": digest}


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
    }
    methods = _completed_methods(summary)
    if "assertion" in methods:
        result["rq1_matching"] = chart("rq1_matching", "stacked", _MATCH_LABELS,
                                      [bar(row, {label: row.get(field) for label, field in _MATCH_LABELS.items()},
                                           total=row["rq1_selected"], candidates=row["test_candidates"])
                                       for row in standard])
    if active:
        result["files"] = chart("files", "stacked", file_categories, active)
    if "assertion" in methods and any(row.get("rq1_timing_by_match") is not None for row in standard):
        rows = []
        for row in standard:
            matrix = row.get("rq1_timing_by_match") or {}
            for label, field in _MATCH_LABELS.items():
                values = {timing: matrix.get(label, {}).get(timing) for timing in _TIMING_LABELS}
                rows.append(bar(row, values, total=row[field], matchStatus=label))
        result["rq1_timing"] = chart("rq1_timing", "matrix", _TIMING_LABELS, rows, timingScope="file")
    elif standard and "assertion" in methods:
        # Some older saved reports include only the timing margins. Preserve
        # the aggregate chart's measured categories rather than inventing a matrix.
        categories = _TIMING_LABELS[:-1]
        rows = []
        for row in standard:
            values = {label: row.get(f"rq1_file_{label.lower()}") for label in categories}
            total = sum(values.values()) if _has_counts(values, values.keys()) else None
            rows.append(bar(row, values, total=total, candidates=row["rq1_selected"]))
        result["rq1_timing"] = chart("rq1_timing", "aggregate", categories, rows, timingScope="file")
    if "baseline" in methods:
        matching = ("Linked", "Ambiguous", "Unmatched", "Unsupported")
        timing = ("Before", "Same", "After", "Unclear", "Unresolved")
        matching_rows, timing_rows = [], []
        for row in standard:
            base = row["rq1_name_baseline"]
            matching_rows.append(bar(row, {label: base[label.lower()] for label in matching},
                                     total=row["rq1_selected"], candidates=row["test_candidates"]))
            values = {label: base[label.lower()] for label in timing[:-1]}
            values["Unresolved"] = sum(base[key] for key in
                                       ("ambiguous", "unmatched", "unsupported", "history_unresolved"))
            timing_rows.append(bar(row, values, total=row["rq1_selected"], candidates=row["test_candidates"]))
        result["baseline_matching"] = chart("baseline_matching", "stacked", matching, matching_rows,
                                            targetBasis="snapshot")
        result["baseline_timing"] = chart("baseline_timing", "stacked", timing, timing_rows,
                                          targetBasis="snapshot")
    if "vic_original" in methods:
        for timing,figure_id in ((False,"vic_original_matching"),(True,"vic_original_timing")):
            categories=("Before","Same","After","Unclear","Unresolved") if timing else ("Linked","Ambiguous","Unmatched","Unsupported")
            original_rows=[]
            for row in standard:
                if row["mode"]!="included":continue
                original=row["rq1_vic_original"]
                values={key:original[key.lower()] for key in (categories[:-1] if timing else categories)}
                if timing:values["Unresolved"]=original["selected"]-sum(values.values())
                original_rows.append(bar(row,values,total=original["selected"],mode=False,candidates=original["selected"]))
            result[figure_id]=chart(figure_id,"stacked",categories,original_rows,targetBasis="snapshot")
    for figure_id in _PAIR_FIGURES:
        adjusted = figure_id == "pair_pr_adjusted_timing"
        pair_rows = []
        for row in standard:
            views = []
            if "assertion" in methods:
                views.append(("assertion", row.get("rq1_target_basis") or "snapshot", row, False))
                if row.get("rq1_target_basis") == "origin" and isinstance(row.get("rq1_snapshot_baseline"), dict):
                    views.append(("assertion", "snapshot", row["rq1_snapshot_baseline"], False))
            if "baseline" in methods:
                views.append(("baseline", "snapshot", row["rq1_name_baseline"], True))
            if "hybrid" in methods:
                for method, basis, view, is_baseline in tuple(views):
                    if method == "assertion" and isinstance(view.get("rq1_vic_hybrid"), dict):
                        views.append(("hybrid", basis, view["rq1_vic_hybrid"], False))
            for method, basis, view, is_baseline in views:
                if adjusted:
                    refinement = view.get("pr_timing" if is_baseline else "rq1_pr_timing")
                    raw = refinement.get("pair_counts", {}) if isinstance(refinement, dict) else {}
                else:
                    raw = {key: view.get(key if is_baseline else "rq1_pair_" + key) for key in _NAME_TIMINGS}
                values = {label: raw.get(key) for key, label in _PAIR_LABELS.items()}
                total = sum(values.values()) if _has_counts(values, values.keys()) else None
                pair_rows.append(bar(row, values, total=total, method=method, targetBasis=basis, **({"hybridPolicyVersion":2} if method=="hybrid" and view.get("schemaVersion")==2 else {})))
        if "vic_original" in methods:
            for row in standard:
                if row["mode"]!="included":
                    continue
                view=row["rq1_vic_original"]
                if adjusted:
                    raw=(view.get("pr_timing") or {}).get("pair_counts",{})
                else:
                    raw={k:view[k] for k in _NAME_TIMINGS}
                values={label:raw.get(key) for key,label in _PAIR_LABELS.items()}
                total=sum(values.values()) if _has_counts(values,values.keys()) else None
                pair_rows.append(bar({**row,"mode":"standalone"},values,total=total,method="vic_original",targetBasis="snapshot"))
        result[figure_id] = chart(figure_id, "stacked", _PAIR_LABELS.values(), pair_rows,
                                  timingScope="pair", unit="pairs")
    return result


def _dataset(path: Path, wilson_dir: Path) -> dict:
    initial = path.stat()
    rows, basis, languages = _read_summary(path)
    methods = _completed_methods(rows)
    baseline_only = methods == ["baseline"]
    directory = path.parent
    source = _relative(path, wilson_dir)
    results_dir = wilson_dir / "results"
    if directory.is_relative_to(results_dir):
        folder = directory.relative_to(results_dir)
        dataset_id = folder.as_posix() if folder.parts else "legacy-root"
        # Canonical run directories declare their basis and language scope. A copied
        # all-language summary underneath origin/python must not relabel its figures.
        if folder.parts and folder.parts[0] in {"origin", "snapshot", "baseline", "assertion"}:
            assertion_folder = folder.parts[0] == "assertion"
            if (assertion_folder and (methods != ["assertion"] or len(folder.parts) < 2 or folder.parts[1] != basis)
                    or not assertion_folder and folder.parts[0] != ("baseline" if baseline_only else basis)):
                raise ValueError("Summary basis conflicts with its results directory.")
            tail = folder.parts[2:] if assertion_folder else folder.parts[1:]
            if len(tail) == 0 and languages:
                raise ValueError("Restricted-language summary in an unrestricted results directory.")
            if len(tail) == 1 and set(tail[0].split("-")) <= _LANGUAGE_LABELS.keys():
                if tail[0] != "-".join(languages or ()):
                    raise ValueError("Summary language scope conflicts with its results directory.")
    else:
        dataset_id = source
    scope = ", ".join(_LANGUAGE_LABELS[name] for name in languages) if languages else "All languages"
    title = f"{'Baseline (Vic)' if baseline_only else basis.title()} · {scope}"
    if dataset_id == "legacy-root":
        title += " (legacy)"
    elif dataset_id not in {basis, f"{basis}/{'-'.join(languages or ())}"}:
        title += f" ({dataset_id})"
    csv_download = _summary_csv_download(path)
    stat = path.stat()
    if (initial.st_mtime_ns, initial.st_size, initial.st_ino) != (stat.st_mtime_ns, stat.st_size, stat.st_ino):
        raise ValueError("Summary changed while the report was being read; refresh again.")
    figures = _figures(directory, wilson_dir, summary_mtime_ns=stat.st_mtime_ns)
    chart_data = _legacy_chart_data(rows)
    for figure in figures:
        if figure["id"] in chart_data:
            figure.update(data=chart_data[figure["id"]], sourceKind="summary-derived")
        elif (baseline_only and figure["id"] in {"rq1_matching", "rq1_timing"}
              or "baseline" not in methods and figure["id"] in _BASELINE_FIGURES
              or "vic_original" not in methods and figure["id"] in {"vic_original_matching","vic_original_timing"}):
            # A mutable conventional folder can contain older method outputs.
            # Never present a figure from a method that was not measured.
            figure["available"] = False
    dataset = {
        "id": dataset_id, "title": title, "source": source, "modifiedAt": _iso(stat.st_mtime),
        "mtimeNs": str(stat.st_mtime_ns), "targetBasis": basis, "languages": languages,
        "rows": rows, "figures": figures, "archive": False,
        "summaryCsv": csv_download,
        "status": "baseline-complete" if baseline_only else "complete",
        "rq1Complete": not baseline_only, "requestedMethods": methods, "completedMethods": methods,
        "repositories": [{"repo": repo, "sha": sha}
                         for repo, sha in sorted({(row["repo"], row["sha"]) for row in rows})],
    }
    dataset.update(_measured_scope_settings(rows))
    dataset.update(_measured_baseline_metadata(rows))
    # Older CSVs retain their exact measured counters, not an invented native run export.
    dataset.update(flowMetrics=flow_metrics_from_summary(rows), flowMetricsSourceKind="summary-derived")
    # A mutable legacy pair file with a recent timestamp is not proof that
    # its selected paths came from the same run. Only verified archives may
    # advertise a detailed test-file download.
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


def _archived_scope_settings(run, entry, catalog, metadata, rows, repos, *, completed_methods, policy):
    """Expose only this run's own settings and reconcile its measured rules."""
    projection = _measured_scope_settings(rows)
    specs = metadata.get("repositories")
    if specs is not None:
        if _repository_set(specs, pinned=bool(completed_methods)) != repos:
            raise ValueError("Discovery settings pins differ from archived run.")
        for key, row_key, normalize in (
                ("patterns", "patterns", _pattern_list),
                ("testFolders", "test_folders", lambda value: _folder_list(value, allow_root=True))):
            if any(key in spec for spec in specs):
                values = {}
                for spec in specs:
                    setting = spec.get(key)
                    if normalize(setting) != setting:
                        raise ValueError(f"Invalid normalized archived {key}.")
                    values[spec["repo"]] = setting
                if any(row.get(row_key) is not None and row[row_key] != values[row["repo"]] for row in rows):
                    raise ValueError(f"Archived {key} differs from summary rows.")
                projection[key] = values

    if "manualExcludeFolders" in metadata:
        manual = metadata["manualExcludeFolders"]
        if manual is None and "activeExcludeFolders" not in metadata:
            manual = _UNSET
        elif manual is None:
            manual = metadata["activeExcludeFolders"]
        if manual is not _UNSET:
            values = _repo_settings(manual, {repo for repo, _ in repos}, _folder_list)
            manual_configured = {repo: folders is not None for repo, folders in values.items()}
            saved_configured = metadata.get("manualConfigured")
            # Discovery-only archives that never compared modes do not carry
            # measured manual coverage; the declared list is still useful.
            if saved_configured and saved_configured != manual_configured:
                raise ValueError("Archived manual exclusions disagree with configured policy coverage.")
            projection["manualExcludeFolders"] = {repo: folders for repo, folders in values.items()
                                                   if folders is not None}
            projection["manualConfigured"] = manual_configured

    owners = (run, entry, catalog or {}, metadata)
    key = "researchExclusions"
    if any(key in owner for owner in owners):
        settings = run.get(key)
        normalized = normalize_research_exclusions(settings)
        if (not isinstance(settings, dict) or not _same_json(settings, normalized)
                or any(key not in owner or not _same_json(owner[key], settings) for owner in owners)):
            raise ValueError("Research exclusion settings differ between run, index and manifest.")
        for row in rows:
            if _row_research_rules(row) != settings.get(row["repo"], []):
                raise ValueError("Research exclusion rules differ from archived settings.")
        projection[key] = settings
    elif policy in _RESEARCH_SCOPE_REQUIRED_POLICIES or any(projection.get(key, {}).values()):
        raise ValueError("Missing archived research exclusion settings.")
    else:
        # Old measured zero values without a complete archived config do not
        # establish the policy of the current constructor.
        projection.pop(key, None)
    return projection


def _validate_chart(data, figure_id, repos):
    """Validate chart rows before either the offline adapter or Pages sees them."""
    if (not isinstance(data, dict) or data.get("schemaVersion") != 1 or data.get("id") != figure_id
            or data.get("kind") not in {"stacked", "grouped", "matrix", "aggregate"}
            or data.get("unit") != ("pairs" if figure_id in _PAIR_FIGURES else "files")):
        raise ValueError(f"Invalid chart format: {figure_id}.")
    categories, rows = data.get("categories"), data.get("rows")
    if (not isinstance(categories, list) or not categories
            or not all(isinstance(value, str) and value for value in categories)
            or len(set(categories)) != len(categories) or not isinstance(rows, list)):
        raise ValueError(f"Invalid chart categories or rows: {figure_id}.")
    if figure_id in _PAIR_FIGURES and (data["kind"] != "stacked" or data.get("timingScope") != "pair"
                                      or categories != list(_PAIR_LABELS.values())):
        raise ValueError(f"Invalid pair timing chart contract: {figure_id}.")
    allowed_repos = {repo for repo, _ in repos}
    identifiers = set()
    count = lambda value: type(value) is int and value >= 0
    for row in rows:
        if not isinstance(row, dict) or row.get("repo") not in allowed_repos:
            raise ValueError(f"Chart repository does not match run: {figure_id}.")
        mode, status = row.get("mode"), row.get("matchStatus")
        if ((mode is not None and mode not in _MODES | {"active"} and not (figure_id in _PAIR_FIGURES and mode=="standalone" and row.get("method")=="vic_original"))
                or (status is not None and status not in _MATCH_LABELS)):
            raise ValueError(f"Invalid chart row classification: {figure_id}.")
        if figure_id in _PAIR_FIGURES:
            if ((mode not in _MODES and not (row.get("method")=="vic_original" and mode=="standalone")) or status is not None or row.get("method") not in _METHODS
                    or row.get("targetBasis") not in {"origin", "snapshot"}
                    or (row["method"] in {"baseline","vic_original"} and row["targetBasis"] != "snapshot")
                    or (row["method"]=="vic_original" and mode!="standalone")):
                raise ValueError(f"Invalid pair chart row classification: {figure_id}.")
        key = (row["repo"], mode, status, row.get("method"), row.get("targetBasis")) if figure_id in _PAIR_FIGURES else (row["repo"], mode, status)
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
        if figure_id in _PAIR_FIGURES and not row["available"] and (total is not None or any(v is not None for v in values.values())):
            raise ValueError(f"Unmeasured pair chart contains numerical counts: {figure_id}.")


def _chart_counts(data):
    """Represent numeric chart rows independently of presentation metadata/order."""
    return {(row["repo"], row.get("mode"), row.get("matchStatus"), row.get("method"), row.get("targetBasis")): (row["available"], row["total"], row["values"])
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
    method_keys = ("requestedMethods", "completedMethods")
    explicit_methods = any(key in run or key in entry for key in method_keys)
    if explicit_methods:
        if any(key not in run or not _same_json(run[key], entry.get(key)) for key in method_keys):
            raise ValueError("Method selection differs from archive index.")
        requested_methods = _methods(run["requestedMethods"])
        completed_methods = _methods(run["completedMethods"], allow_empty=True)
        if (run["requestedMethods"] != requested_methods or run["completedMethods"] != completed_methods
                or completed_methods and completed_methods != requested_methods):
            raise ValueError("Invalid completed method selection.")
        if not isinstance(catalog, dict) or any(not _same_json(catalog.get(key), run[key]) for key in method_keys):
            raise ValueError("Method selection differs from archive manifest.")
    else:
        requested_methods, completed_methods = [], []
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
    if explicit_methods and complete != ("assertion" in completed_methods):
        raise ValueError("Assertion completion flag disagrees with completed methods.")
    if requested_methods == ["baseline"] and basis != "snapshot":
        raise ValueError("Baseline-only runs must use snapshot targets.")
    repos = _repository_set(run.get("repositories"), pinned=complete or bool(completed_methods))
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
    elif rows or complete or completed_methods:
        raise ValueError("Complete or nonempty archived summary requires its CSV and JSON.")
    if complete or completed_methods:
        _, row_basis, row_languages = _validate_summary_rows(rows)
        if row_basis != basis or row_languages != languages:
            raise ValueError("Archive scope differs from summary.")
        inferred_methods = _completed_methods(rows)
        if explicit_methods and completed_methods != inferred_methods:
            raise ValueError("Completed methods differ from measured summary fields.")
        if not explicit_methods:
            if "assertion" not in inferred_methods:
                raise ValueError("Legacy complete run has no assertion results.")
            requested_methods = completed_methods = inferred_methods
    summary_charts = _legacy_chart_data(rows) if completed_methods else {}
    refs = {"run.json"}
    if source:
        refs.update({"summary.csv", "summary.json"})
    flow_source = run.get("flowMetricsSource")
    flow_metrics = flow_metrics_from_summary(rows) if completed_methods else None
    if flow_source is not None:
        if flow_source != "flow_metrics.json" or flow_metrics is None or source != "summary.csv":
            raise ValueError("Native flow metrics require a complete same-run summary and the canonical path.")
        recorded = _json(require(flow_source))
        if not _same_json(recorded, flow_metrics):
            raise ValueError("Native flow metrics differ from the same-run summary.")
        flow_metrics = recorded
        refs.add(flow_source)
    performance_source = run.get("performanceMetricsSource")
    performance_metrics = None
    if performance_source is not None:
        if performance_source != PERFORMANCE_FILE:
            raise ValueError("Unexpected native performance metrics archive path.")
        performance_metrics = validate_performance_metrics(
            _json(require(performance_source)), run["repositories"])
        if performance_metrics["captureBoundary"] != "pre_archive_publish":
            raise ValueError("Archived performance metrics require the native publish boundary.")
        refs.add(performance_source)
    pairs = run.get("pairsSource")
    if pairs is not None:
        if pairs != "pairs.csv":
            raise ValueError("Unexpected archive pair details path.")
        require(pairs)
        require("pairs.json")
        refs.update({"pairs.csv", "pairs.json"})
    test_files = run.get("testFilesSource")
    if test_files is not None:
        if test_files != "test_files.csv":
            raise ValueError("Unexpected archive discovery detail path.")
        require(test_files)
        refs.add(test_files)
    stage_csv = run.get("stageCsvSources", {})
    if (not isinstance(stage_csv, dict) or any(stage not in STAGE_FILES or filename != STAGE_FILES[stage]
                                             for stage, filename in stage_csv.items())):
        raise ValueError("Unexpected native stage CSV archive path.")
    for filename in stage_csv.values():
        require(filename)
        refs.add(filename)

    original_sources = run.get("vicOriginalSources")
    if "vic_original" in completed_methods:
        if original_sources != VIC_ORIGINAL_FILES:
            raise ValueError("Missing independent Vic Original audit sources.")
        for filename in original_sources.values():
            require(filename)
            refs.add(filename)
        validate_vic_original_audit(_json(require(original_sources["audit"])),rows)
    elif original_sources is not None:
        raise ValueError("Unmeasured Vic Original artifacts.")
    union_sources = run.get("hybridUnionSources")
    full_hybrid = (run.get("vicHybridPolicy") or {}).get("schemaVersion")==2
    if full_hybrid and "hybrid" in completed_methods:
        if union_sources != UNION_FILES:
            raise ValueError("Missing full Hybrid union audit sources.")
        for filename in union_sources.values():
            require(filename)
            refs.add(filename)
        validate_union_audit(_json(require(union_sources["audit"])),rows)
    elif union_sources is not None:
        raise ValueError("Unmeasured Hybrid union artifacts.")
    provided = run.get("figures")
    if not isinstance(provided, list) or not all(isinstance(figure, dict) for figure in provided):
        raise ValueError("Invalid archive figure list.")
    by_id = {figure.get("id"): figure for figure in provided}
    if len(provided) != len(by_id) or set(by_id) - {item[0] for item in _FIGURES}:
        raise ValueError("Unknown or duplicate archive figure.")
    if explicit_methods and (("assertion" not in requested_methods and {"rq1_matching", "rq1_timing"} & by_id.keys())
                             or ("baseline" not in requested_methods and _BASELINE_FIGURES & by_id.keys())):
        raise ValueError("An archived figure belongs to an unrequested matching method.")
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
            if figure_id in _PAIR_FIGURES and explicit_methods and any(row["method"] not in requested_methods for row in data["rows"]):
                raise ValueError("Pair chart contains an unrequested method.")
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
        elif figure_id in (_BASELINE_FIGURES | {"pair_git_timing"}) and figure_id in summary_charts:
            # Older complete two-method archives saved the ledger but not
            # separate Baseline PNGs. Display a labeled derived JSON chart
            # without ever inventing an original run artifact.
            figure.update(data=summary_charts[figure_id], sourceKind="summary-derived")
        figures.append(figure)
    if set(declared) != refs:
        raise ValueError("Archive manifest contains unreferenced artifacts.")
    metadata = manifest.get("metadata")
    if not isinstance(metadata, dict):
        raise ValueError("Invalid archive metadata.")
    # Older immutable archives have no policy marker. Their measurements remain
    # valid for the old scope, but cannot satisfy the current Airflow configuration.
    policy_key = "automaticScopePolicy"
    policy = run.get(policy_key)
    if any(policy_key in owner for owner in (run, entry, catalog or {}, metadata)):
        if (policy not in _AUTOMATIC_SCOPE_POLICIES or not isinstance(catalog, dict)
                or any(owner.get(policy_key) != policy for owner in (entry, catalog, metadata))):
            raise ValueError("Automatic scope policy differs between run, index and manifest.")
    pr_policy = run.get("prTimingPolicy")
    if any("prTimingPolicy" in owner for owner in (run, entry, catalog or {}, metadata)):
        if (not isinstance(pr_policy, dict) or type(pr_policy.get("schemaVersion")) is not int
                or pr_policy.get("schemaVersion") != _PR_SCHEMA_VERSION
                or pr_policy.get("mode") not in _PR_MODES or not isinstance(catalog, dict)
                or any(owner.get("prTimingPolicy") != pr_policy for owner in (entry, catalog, metadata))):
            raise ValueError("PR timing policy differs between run, index and manifest.")
        if completed_methods and _pr_presence(rows) != (pr_policy["mode"] != "off"):
            raise ValueError("PR timing policy disagrees with measured result coverage.")
    elif _pr_presence(rows):
        raise ValueError("Measured PR timing requires archive policy metadata.")
    original_policy = run.get("vicOriginalPolicy")
    if "vic_original" in requested_methods:
        if (not isinstance(original_policy,dict) or original_policy.get("policy")!=VIC_ORIGINAL_POLICY
                or original_policy.get("scope")!="standalone" or original_policy.get("schemaVersion")!=1
                or not isinstance(original_policy.get("algorithmSha256"),str) or not re.fullmatch(r"[0-9a-f]{64}",original_policy["algorithmSha256"])
                or original_policy.get("helperShare")!=0.10 or original_policy.get("nameCutoff")!=0.60
                or original_policy.get("fallback")!="unmatched" or original_policy.get("renameThreshold")!=50
                or type(original_policy.get("historyFetch")) is not bool
                or any(owner.get("vicOriginalPolicy")!=original_policy for owner in (entry,catalog,metadata))):
            raise ValueError("Vic Original policy metadata differs.")
        if "vic_original" in completed_methods and any(row["rq1_vic_original"]["historyFetch"]!=original_policy["historyFetch"] for row in rows):
            raise ValueError("Vic Original history policy differs from summary.")
    elif original_policy is not None:
        raise ValueError("Unexpected Vic Original policy.")
    hybrid_policy = run.get("vicHybridPolicy")
    if "hybrid" in requested_methods:
        if (not isinstance(hybrid_policy, dict) or hybrid_policy.get("schemaVersion") not in (1,2)
                or hybrid_policy.get("policy") != (UNION_POLICY if hybrid_policy.get("schemaVersion")==2 else LEGACY_POLICY)
                or hybrid_policy.get("renameThreshold") != 50 or type(hybrid_policy.get("historyFetch")) is not bool
                or hybrid_policy.get("copiedUntil") != {"apache-iceberg-python": "b44b00a9"}
                or any(owner.get("vicHybridPolicy") != hybrid_policy for owner in (entry, catalog, metadata))):
            raise ValueError("Hybrid timing policy differs between run, index and manifest.")
        if "hybrid" in completed_methods and any(
            (measured["rq1_vic_hybrid"]["vicHistoryFetch"] != hybrid_policy["historyFetch"]
             or measured["rq1_vic_hybrid"]["schemaVersion"] != hybrid_policy["schemaVersion"])
            for row in rows for measured in (row, row.get("rq1_snapshot_baseline") or {}) if measured):
            raise ValueError("Hybrid historical acquisition policy differs from measured rows.")
    elif hybrid_policy is not None:
        raise ValueError("Unexpected hybrid policy for a run without hybrid.")
    scope_settings = _archived_scope_settings(
        run, entry, catalog, metadata, rows, repos, completed_methods=completed_methods, policy=policy)
    baseline_metadata = metadata.get("nameBaseline")
    # Only a reconciled measured summary identifies the performed method.
    schema = _measured_baseline_schema(rows) if "baseline" in completed_methods else None
    if baseline_metadata is not None:
        if (not isinstance(baseline_metadata, dict)
                or baseline_metadata.get("enabled") is not True):
            raise ValueError("Invalid naming Baseline archive metadata.")
        saved_schema = baseline_metadata.get("schemaVersion")
        if (saved_schema is not None and
                (type(saved_schema) is not int or saved_schema not in NAME_BASELINE_POLICIES)):
            raise ValueError("Invalid naming Baseline archive schema.")
        if schema is not None and saved_schema != schema:
            raise ValueError("Naming Baseline archive schema differs from measured summary.")
        if saved_schema == 2 and baseline_metadata.get("method") != NAME_BASELINE_POLICIES[2]:
            raise ValueError("Naming Baseline archive method differs from measured schema.")
        if saved_schema == 1 and baseline_metadata.get("method", NAME_BASELINE_POLICIES[1]) != NAME_BASELINE_POLICIES[1]:
            raise ValueError("Naming Baseline archive method differs from measured schema.")
        if saved_schema is None and (schema is not None or baseline_metadata.get("method") is not None):
            raise ValueError("Unmeasured naming Baseline archive cannot declare a method.")
        for key in ("sourceFolders", "testFolders"):
            if key in baseline_metadata and _baseline_folders(baseline_metadata[key]) != baseline_metadata[key]:
                raise ValueError("Invalid normalized naming Baseline archive layout hints.")
        if completed_methods and ("baseline" not in completed_methods or
                                  any(row.get("rq1_name_baseline") is None for row in rows)):
            raise ValueError("Naming Baseline enabled, but missing a complete comparison.")
    if schema == 2 and baseline_metadata is None:
        raise ValueError("Measured schema-2 naming Baseline archive requires policy metadata.")
    if explicit_methods and (("baseline" in requested_methods) != (baseline_metadata is not None)):
        raise ValueError("Naming Baseline metadata differs from requested methods.")
    if not explicit_methods and not requested_methods:
        requested_methods = ["assertion", "baseline"] if baseline_metadata else ["assertion"]
    outputs = metadata.get("outputs")
    stage_flags = {stage: "csv_method_summary" if stage == "summary" else "csv_" + stage
                   for stage in STAGE_FILES}
    if stage_csv or any(flag in (outputs if isinstance(outputs, dict) else {}) for flag in stage_flags.values()):
        if (not isinstance(outputs, dict) or any(type(outputs.get(flag, False) if stage == "pr_timing" else outputs.get(flag)) is not bool
                                                or outputs.get(flag, False) != (stage in stage_csv)
                                                for stage, flag in stage_flags.items())):
            raise ValueError("Archive native stage CSV output flags differ from saved artifacts.")
    if outputs is not None:
        expected = {f"draw_{figure_id}": figure_id in by_id for figure_id, *_ in _FIGURES}
        expected.update(csv_summary=source is not None, csv_pairs=pairs is not None)
        # Historical runs never recorded discovery details; optional field
        # remains absent in their immutable output metadata.
        if test_files is not None or (isinstance(outputs, dict) and "csv_test_files" in outputs):
            expected["csv_test_files"] = test_files is not None
        if (not isinstance(outputs, dict)
                or any(not _same_json(outputs.get(key, False) if (key in {"draw_pair_git_timing", "draw_pair_pr_adjusted_timing","draw_vic_original_matching","draw_vic_original_timing"}
                                       or key in {"draw_baseline_matching", "draw_baseline_timing"} and not explicit_methods)
                                       else outputs.get(key), value)
                       for key, value in expected.items())):
            raise ValueError("Archive output flags differ from saved artifacts.")
    if flow_source is not None or (isinstance(outputs, dict) and "json_flow_metrics" in outputs):
        if not isinstance(outputs, dict) or type(outputs.get("json_flow_metrics")) is not bool or outputs["json_flow_metrics"] != (flow_source is not None):
            raise ValueError("Archive flow metrics output flag differs from the saved artifact.")
    if performance_source is not None or (isinstance(outputs, dict) and "json_performance_metrics" in outputs):
        if (not isinstance(outputs, dict) or type(outputs.get("json_performance_metrics")) is not bool
                or outputs["json_performance_metrics"] != (performance_source is not None)):
            raise ValueError("Native performance metrics output flag differs from archived artifacts.")
    scope = ", ".join(_LANGUAGE_LABELS[name] for name in languages) if languages else "All languages"
    baseline_only = completed_methods == ["baseline"]
    dataset = {"schemaVersion": 1, "archive": True, "id": run_id, "runId": run_id,
               "title": f"{'Baseline (Vic)' if baseline_only else basis.title()} · {scope} · {run_id}",
               "status": "complete" if complete else "baseline-complete" if baseline_only else "partial",
               "requestedMethods": requested_methods, "completedMethods": completed_methods,
               "rq1Complete": complete, "createdAt": run["createdAt"], "completedAt": run["completedAt"],
               "modifiedAt": run["completedAt"], "mtimeNs": str(int(completed.timestamp() * 1_000_000_000)),
               "targetBasis": basis, "languages": languages, "rows": rows, "figures": figures,
               "repositories": run["repositories"], "source": f"{prefix}/{source}" if source else None,
               "runSource": f"{prefix}/run.json", "manifestSource": f"{prefix}/manifest.json"}
    if policy is not None:
        dataset["automaticScopePolicy"] = policy
    if pr_policy is not None:
        dataset["prTimingPolicy"] = pr_policy
    dataset.update(scope_settings)
    if original_policy is not None:
        dataset["vicOriginalPolicy"] = original_policy
    if original_sources:
        dataset["vicOriginalSources"] = {stage:f"{prefix}/{filename}" for stage,filename in original_sources.items()}
    if union_sources:
        dataset["hybridUnionSources"] = {stage:f"{prefix}/{filename}" for stage,filename in union_sources.items()}
    if hybrid_policy is not None:
        dataset["vicHybridPolicy"] = hybrid_policy
    if schema is not None:
        dataset.update(_measured_baseline_metadata(rows))
    if baseline_metadata is not None:
        dataset["nameBaselineSettings"] = {
            key: baseline_metadata[key] for key in ("sourceFolders", "testFolders") if key in baseline_metadata}
    if source:
        dataset["summarySource"] = f"{prefix}/summary.json"
        dataset["summaryCsv"] = _summary_csv_download(root / source, expected=declared[source])
    if flow_metrics is not None:
        dataset["flowMetrics"] = flow_metrics
        dataset["flowMetricsSourceKind"] = "run-exported" if flow_source else "summary-derived"
        if flow_source:
            dataset["flowMetricsSource"] = f"{prefix}/{flow_source}"
    if performance_metrics is not None:
        dataset["performanceMetrics"] = performance_metrics
        dataset["performanceMetricsSource"] = f"{prefix}/{performance_source}"
        dataset["performanceMetricsSourceKind"] = "run-exported"
    if pairs:
        dataset["pairsSource"] = f"{prefix}/{pairs}"
    if test_files:
        dataset["testFilesSource"] = f"{prefix}/{test_files}"
    if stage_csv:
        dataset["stageCsvSources"] = {stage: f"{prefix}/{filename}" for stage, filename in stage_csv.items()}
    # Detailed pairs, discovery and native stage ledgers remain local/private.
    public_files = {f"{prefix}/{name}" for name in refs - {"pairs.csv", "pairs.json", "test_files.csv",
                                                           *STAGE_FILES.values(), *(v for k,v in VIC_ORIGINAL_FILES.items() if k!="summary"), *(v for k,v in UNION_FILES.items() if k!="summary")}}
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


# Native Vic discovery is a separate, committed folder-census study, not a
# substitute for Wilson's selected run/mode/method cohort.
_VIC_DISCOVERY_REPOS = {
    "apache-airflow": ("Airflow", "airflow"),
    "apache-iceberg-python": ("PyIceberg", "iceberg-python"),
}
_VIC_DISCOVERY_FILES = (
    "Vic/data/stage_counts.csv", "Vic/data/repo_info.csv", "Vic/data/summary_by_repo.csv",
)
_VIC_DISCOVERY_STAGES = {
    "folderFiles": ("1", "files in the test folders", ""),
    "stage1LeftOut": ("1", "left out", ""),
    "nonPython": ("1", "not a Python file (test data)", "not_python"),
    "excludedPython": ("1", "Python file in a folder the unit tests skip", "skipped_folder"),
    "pythonKept": ("1", "Python files kept", ""),
    "nonTestName": ("2", "left out: not named like a test", ""),
    "initFiles": ("2", "__init__.py", "init_file"),
    "conftest": ("2", "conftest.py", "conftest"),
    "otherNonTest": ("2", "other Python file (helpers, mocks, test DAGs ...)", "not_test_name"),
    "detectedTests": ("2", "test files", ""),
}


def _vic_csv(repository, relative, required):
    path = repository / relative
    if not path.is_file() or path.resolve() != path:
        raise ValueError(f"Missing or symlinked native Vic source: {relative}.")
    content = path.read_bytes()
    reader = csv.DictReader(io.StringIO(content.decode("utf-8-sig"), newline=""), strict=True)
    if (not reader.fieldnames or len(set(reader.fieldnames)) != len(reader.fieldnames)
            or not set(required) <= set(reader.fieldnames)):
        raise ValueError(f"Invalid native Vic CSV header: {relative}.")
    rows = list(reader)
    if not rows or any(None in row or any(value is None for value in row.values()) for row in rows):
        raise ValueError(f"Missing or malformed native Vic CSV rows: {relative}.")
    return rows, {"path": relative, "sha256": hashlib.sha256(content).hexdigest(), "size": len(content)}


def _vic_int(value):
    if not isinstance(value, str) or re.fullmatch(r"[0-9]+", value.strip()) is None:
        raise ValueError("Invalid native Vic discovery count.")
    return int(value.strip())


def _vic_index(rows, fields):
    indexed = {}
    for row in rows:
        key = tuple(row[field].strip() for field in fields)
        if key in indexed:
            raise ValueError("Duplicate native Vic records.")
        indexed[key] = row
    return indexed


def _load_vic_discovery_reference(wilson_dir):
    """Validate and project only independent stage-1/2 aggregate observations.

    Never infer native Vic counts from Wilson or import/run Vic mining. No
    detailed test paths, pair rows or other stages enter this projection.
    """
    repository = Path(wilson_dir).resolve().parent
    if not all((repository / relative).exists() for relative in _VIC_DISCOVERY_FILES):
        return None
    stages, stage_source = _vic_csv(repository, _VIC_DISCOVERY_FILES[0],
                                   ("step", "stage", "flag", *(name for name, _ in _VIC_DISCOVERY_REPOS.values())))
    pins, pin_source = _vic_csv(repository, _VIC_DISCOVERY_FILES[1], ("repo", "head"))
    summaries, summary_source = _vic_csv(repository, _VIC_DISCOVERY_FILES[2], ("repo", "tests"))
    stage_index = _vic_index([row for row in stages if row["step"].strip() in {"1", "2"}],
                             ("step", "stage", "flag"))
    pin_index = _vic_index(pins, ("repo",))
    summary_index = _vic_index(summaries, ("repo",))
    repositories = {}
    for repo, (name, pin_name) in _VIC_DISCOVERY_REPOS.items():
        try:
            sha = pin_index[(pin_name,)]["head"].strip()
            counts = {key: _vic_int(stage_index[stage][name]) for key, stage in _VIC_DISCOVERY_STAGES.items()}
            summary_tests = _vic_int(summary_index[(name,)]["tests"])
        except KeyError as exc:
            raise ValueError(f"Missing native Vic discovery record for {repo}.") from exc
        if re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", sha) is None:
            raise ValueError(f"Missing exact native Vic pinned revision for {repo}.")
        if (counts["nonPython"] + counts["excludedPython"] != counts["stage1LeftOut"]
                or counts["stage1LeftOut"] + counts["pythonKept"] != counts["folderFiles"]
                or counts["initFiles"] + counts["conftest"] + counts["otherNonTest"] != counts["nonTestName"]
                or counts["nonTestName"] + counts["detectedTests"] != counts["pythonKept"]
                or counts["detectedTests"] != summary_tests):
            raise ValueError(f"Native Vic discovery counts do not reconcile for {repo}.")
        repositories[repo] = {
            "sha": sha, "name": name,
            "counts": {key: counts[key] for key in ("folderFiles", "nonPython", "excludedPython",
                                                    "pythonKept", "nonTestName", "detectedTests")},
        }
    return {"schemaVersion": 1, "sourceKind": "native-vic-aggregate",
            "sources": [stage_source, pin_source, summary_source], "repositories": repositories}


def _vic_discovery_reference(wilson_dir, *, warn=lambda message: None):
    # Missing/malformed external reference data must not invalidate legitimate
    # research archives or replace absent measurements with zeroes.
    try:
        return _load_vic_discovery_reference(wilson_dir)
    except (ValueError, OSError, UnicodeError, csv.Error) as exc:
        warn(str(exc))
        return None



_VIC_REPLAY_SOURCE = "web/data/vic_discovery_replay.json"


def _load_vic_discovery_replay(wilson_dir):
    """Validate a separate Vic-style pinned replay; never run it or read clones.

    The replay artifact carries only independently measured aggregate discovery
    counts and runner scope. The adapter adds the exact artifact byte digest,
    so even a semantics-preserving source edit requires regeneration.
    """
    from Wilson.scripts.vic_discovery_replay import load_replay

    wilson = Path(wilson_dir).resolve()
    replay = load_replay(wilson)
    if replay is None:
        return None
    if replay.get("source") != _VIC_REPLAY_SOURCE:
        raise ValueError("Unexpected Vic-style discovery replay artifact path.")
    path = wilson / _VIC_REPLAY_SOURCE
    if not path.is_file() or path.resolve() != path:
        raise ValueError("Missing or symlinked Vic-style discovery replay artifact.")
    content = path.read_bytes()
    if not _same_json(replay, json.loads(content.decode("utf-8"), object_pairs_hook=_unique_pairs)):
        raise ValueError("Vic-style discovery replay changed while being validated.")
    return {**replay, "sources": [{"path": "Wilson/" + _VIC_REPLAY_SOURCE,
                                    "sha256": hashlib.sha256(content).hexdigest(), "size": len(content)}]}


def _vic_discovery_replay(wilson_dir, *, warn=lambda message: None):
    try:
        return _load_vic_discovery_replay(wilson_dir)
    except (ValueError, OSError, UnicodeError, KeyError, TypeError) as exc:
        # A missing or corrupt independent replay is not a zero or a failure
        # of a valid archived Wilson research run. Pages validates strictly.
        warn(str(exc))
        return None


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
    requested_methods = ["assertion"]
    explicit_methods = False
    baseline_settings = {}
    scope_settings = {}
    scope_checks = set()
    pr_policy = None
    try:
        (defaults, basis, expected_repos, requested_methods, baseline_settings,
         explicit_methods, scope_settings, scope_checks, pr_policy) = _configured_main(wilson_dir)
    except (OSError, SyntaxError, ValueError, TypeError) as exc:
        defaults, basis = None, "snapshot"
        if languages is _UNSET or target_basis is _UNSET:
            configuration_error = f"Could not read main.py settings: {exc}"
    languages_explicit = languages is not _UNSET or target_basis is not _UNSET
    chosen = defaults if languages is _UNSET else _languages(languages)
    chosen_basis = basis if target_basis is _UNSET else target_basis
    baseline_only = requested_methods == ["baseline"]
    name_baseline = "baseline" in requested_methods
    if baseline_only:
        chosen_basis = "snapshot"
    if chosen_basis not in {"origin", "snapshot"}:
        raise ValueError("target_basis must be origin or snapshot.")
    output_basis = ("baseline" if baseline_only else f"assertion/{chosen_basis}"
                    if explicit_methods and requested_methods == ["assertion"] else chosen_basis)
    expected_dir = wilson_dir / "results" / output_basis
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
            duplicate = next((dataset for dataset in [*archived, *partial] if dataset.get("completedMethods")
                              and dataset["rows"] == candidate["rows"]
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
    legacy_baseline = [item for item in legacy if item["status"] == "baseline-complete"]
    legacy = [item for item in legacy if item["rq1Complete"]]
    datasets = [*archived, *legacy]
    partial_runs = [*partial, *legacy_baseline]
    expected_source = _relative(expected_summary, wilson_dir)
    def current_policy(dataset):
        active_repos = {item["repo"] for item in dataset["repositories"]}
        saved_policy = dataset.get("automaticScopePolicy")
        if ((saved_policy is not None
             or active_repos.intersection({"apache-airflow", "apache-libcloud", "apache-burr"})
             or "researchExclusions" in scope_checks)
                and saved_policy != AUTOMATIC_SCOPE_POLICY):
            return False
        for key in scope_checks:
            saved = dataset.get(key)
            if saved is None:
                return False
            planned = scope_settings[key]
            default = [] if key == "researchExclusions" else None
            if any(saved.get(repo, default) != planned.get(repo, default) for repo in active_repos):
                return False
        return True

    def configured_scope(dataset):
        return ((pr_policy is None or dataset.get("prTimingPolicy") == pr_policy)
                and dataset["targetBasis"] == chosen_basis and dataset["languages"] == chosen
                and dataset.get("completedMethods") == requested_methods
                and ("hybrid" not in requested_methods or (dataset.get("vicHybridPolicy", {}).get("historyFetch") == scope_settings.get("vicHybridHistoryFetch") and dataset.get("vicHybridPolicy", {}).get("schemaVersion")== (2 if "vic_original" in requested_methods else 1)))
                and ("vic_original" not in requested_methods or dataset.get("vicOriginalPolicy", {}).get("historyFetch") == scope_settings.get("vicHybridHistoryFetch"))
                and current_policy(dataset)
                and (expected_repos is None or {row["repo"] for row in dataset["rows"]} == expected_repos)
                and (not name_baseline or (
                    dataset.get("nameBaselineSchemaVersion") == NAME_BASELINE_SCHEMA_VERSION
                    and all(row.get("rq1_name_baseline") is not None for row in dataset["rows"])
                    and all(dataset.get("nameBaselineSettings", {}).get(k) == v
                            for k, v in baseline_settings.items()))))
    configured_dataset = next((d for d in [*archived, *partial] if configured_scope(d)), None)
    configured_dataset = configured_dataset or next((d for d in [*legacy, *legacy_baseline] if d["source"] == expected_source
                                                          and configured_scope(d)), None)
    method_ready = configured_dataset is not None and configuration_error is None
    ready = method_ready and not baseline_only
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
    partial_configured = (configured_dataset if method_ready and baseline_only else
                         next((run for run in partial if not run.get("completedMethods") and run["targetBasis"] == chosen_basis
                               and run["languages"] == chosen
                               and current_policy(run)
                               and (expected_repos is None or {r["repo"] for r in run["repositories"]} == expected_repos)), None))
    # With the explicit two-method configuration, old mutable PNG-only output
    # has no repository/policy provenance and cannot represent this new cohort.
    pending_figures = (partial_configured["figures"] if partial_configured else
                       [] if name_baseline else _figures(expected_dir, wilson_dir, language_only=True))
    configured = {"languages": chosen, "targetBasis": chosen_basis, "expectedSummary": expected_source,
                  "repositories": sorted(expected_repos) if expected_repos is not None else None,
                  "requestedMethods": requested_methods, "baselineOnly": baseline_only,
                  "automaticScopePolicy": AUTOMATIC_SCOPE_POLICY,
                  "methodReady": method_ready,
                  "nameBaseline": name_baseline,
                  "nameBaselineSettings": baseline_settings,
                  **scope_settings,
                  "ready": ready, "figures": configured_dataset["figures"] if method_ready else pending_figures}
    if pr_policy is not None:
        configured["prTimingPolicy"] = pr_policy
    if name_baseline:
        configured.update(nameBaselineSchemaVersion=NAME_BASELINE_SCHEMA_VERSION,
                          nameBaselinePolicy=NAME_BASELINE_POLICIES[NAME_BASELINE_SCHEMA_VERSION])
    if partial_configured:
        configured["partialRunId"] = partial_configured["id"]
    if method_ready:
        configured["methodRunId"] = configured_dataset["id"]
    if ready and configured_dataset.get("archive"):
        configured["runId"] = configured_dataset["runId"]
    if configuration_error:
        configured["error"] = configuration_error
    payload = {"configured": configured, "selectedId": selected["id"] if selected else None,
               "datasets": datasets, "partialRuns": partial_runs, "ignoredReports": ignored,
               "duplicatedLegacyReports": duplicates, "latestRunId": latest["runId"] if latest else None,
               "latestRunComplete": latest["rq1Complete"] if latest else None,
               "latestRunCompletedMethods": latest["completedMethods"] if latest else []}
    payload["vicDiscoveryReference"] = _vic_discovery_reference(
        wilson_dir, warn=lambda note: print(f"[Wilson Vic discovery] {note}", flush=True))
    payload["vicDiscoveryReplay"] = _vic_discovery_replay(
        wilson_dir, warn=lambda note: print(f"[Wilson Vic replay] {note}", flush=True))
    # Private audit adapters are generated outside immutable archives and
    # intentionally omitted by the public Pages package. No mining is run.
    if __package__:
        from .export_audit_data import register_audits
    else:
        from export_audit_data import register_audits
    register_audits(wilson_dir, [*datasets, *partial_runs],
                    warn=lambda note: print(f"[Wilson audit] {note}", flush=True))
    if __package__:
        from .export_stage_audit import register_stage_audits
    else:
        from export_stage_audit import register_stage_audits
    register_stage_audits(wilson_dir, [*datasets, *partial_runs],
                          warn=lambda note: print(f"[Wilson stage audit] {note}", flush=True))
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
