"""Validate and serve the native, same-run stage CSVs without rerunning mining.

Original bytes stay immutable in the archive. A local-only lazy adapter preserves
the CSV cells, typing counts and booleans for browser filtering, and attaches the
verified containing run identity. Missing stages never inherit another stage's
observations. The public Pages package excludes all native-stage detail files.
"""
from __future__ import annotations

from collections import Counter, defaultdict
import csv
import hashlib
import json
import math
from pathlib import Path
import re
import sys

# Direct package_pages.py imports this helper before update_data's bootstrap.
# Keep the command usable with the standard-library system Python.
if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from Wilson.scripts.stage_outputs import (STAGE_FILES, STAGE_FIELDS, LEGACY_STAGE_FIELDS,
                                         _PR_SUMMARY_GROUPS, _pr_edge_values)
if __package__:
    from .export_audit_data import (_atomic_write, _digest, _file, _json, _loads, _path,
                                    _validate_discovery, _MATCH_FIELDS, _MATCH_LABELS,
                                    _PAIR_TIMINGS, _FILE_TIMINGS, _pr_observation, _check_pr_partitions)
else:
    from export_audit_data import (_atomic_write, _digest, _file, _json, _loads, _path,
                                   _validate_discovery, _MATCH_FIELDS, _MATCH_LABELS,
                                   _PAIR_TIMINGS, _FILE_TIMINGS, _pr_observation, _check_pr_partitions)

STAGE_AUDIT_KEYS = {"stageAuditSource", "stageAuditAvailability"}
STAGE_AUDIT_SCHEMA = 3
_RUN = re.compile(r"\d{4}_\d{2}_\d{2}_v\d{3,}")
NA = "N/A"
_ALL = "All selected repositories"
_MATCH_CATEGORIES = ("single", "multiple", "linked", "review", "ambiguous", "unmatched", "unsupported")
_ASSERT_MATCH = {"Matched": "single", "Multiple modules": "multiple",
                 "Review required": "review", "Ambiguous": "ambiguous", "Unmatched": "unmatched"}
_BASE_LINK = {"linked": "Heuristic link", "ambiguous": "Ambiguous",
              "unmatched": "Unmatched", "unsupported": "Unsupported"}
_BASE_POLICY = {1: "vic-naming-adapted", 2: "vic-name-code-v2"}
_BOOL_FIELDS = {"candidate_in_mode", "rq1_selected", "filename_pattern_match",
                "target_evidence_complete", "baseline_imports_module", "baseline_parse_has_error"}
_INT_FIELDS = {"pair_index", "baseline_schema_version", "test_candidates", "rq1_selected", "pairs_or_links",
               "pr_number", "pr_timing_schema_version"}


def _typed_cell(field, value, stage):
    if value in {NA, ""}:
        return value
    if field in _BOOL_FIELDS and not (stage == "summary" and field == "rq1_selected"):
        if value.lower() not in {"true", "false"}:
            raise ValueError(f"Invalid native stage boolean: {field}.")
        return value.lower() == "true"
    if field in _INT_FIELDS or field.endswith("_count"):
        if re.fullmatch(r"[0-9]+", value) is None:
            raise ValueError(f"Invalid native stage integer: {field}.")
        return int(value)
    if field.endswith("_percent"):
        number = float(value)
        if not math.isfinite(number) or not 0 <= number <= 100:
            raise ValueError(f"Invalid native stage percentage: {field}.")
        return number
    return value


def _read_stage(path, stage, run_id):
    rows = []
    # The recorded per-file assertion evidence may exceed the csv module's
    # default 128 KiB field cap. Bound this offline parser explicitly.
    previous_limit = csv.field_size_limit(64 * 1024 * 1024)
    try:
        with _file(path).open(encoding="utf-8-sig", newline="") as stream:
            reader = csv.DictReader(stream, strict=True)
            headers = tuple(reader.fieldnames or ())
            # PR evidence gained two optional provenance fields after the
            # earlier identical-tree-only schema; keep original archives readable.
            accepted = {tuple(STAGE_FIELDS[stage]), tuple(LEGACY_STAGE_FIELDS.get(stage, ()))}
            if stage in {"pairing", "pr_timing"}:
                accepted.add(tuple(key for key in STAGE_FIELDS[stage]
                                   if key not in {"pr_squash_parent_sha", "pr_verification"}))
            if not headers or headers not in accepted:
                raise ValueError(f"Unexpected native {stage} CSV columns.")
            for raw in reader:
                if None in raw or any(value is None for value in raw.values()):
                    raise ValueError("Truncated or malformed native stage CSV row.")
                if raw["run_id"] not in {"", run_id}:
                    raise ValueError("Native stage CSV belongs to a different run.")
                row = {field: _typed_cell(field, value, stage) for field, value in raw.items()}
                row["run_id"] = run_id
                if stage != "summary" and row.get("evidence_provenance") != "run-exported":
                    raise ValueError("Native stage CSV has unrecorded provenance.")
                rows.append(row)
    finally:
        csv.field_size_limit(previous_limit)
    return rows


def _expected_views(dataset):
    """Typed per-repo views, including a measured Snapshot comparator only."""
    views = {}
    for row in dataset["rows"]:
        key = row["repo"], row["mode"]
        for method in dataset["completedMethods"]:
            if method == "assertion":
                basis = dataset["targetBasis"]
                views[(*key, "Assertion", basis)] = _assertion_view(row, row)
                if (basis == "origin" and isinstance(row.get("rq1_snapshot_baseline"), dict)
                        and row["rq1_snapshot_baseline"].get("rq1_target_basis") == "snapshot"):
                    views[(*key, "Assertion", "snapshot")] = _assertion_view(row, row["rq1_snapshot_baseline"])
            elif method == "hybrid":
                for measured in (row, row.get("rq1_snapshot_baseline") or {}):
                    hybrid = measured.get("rq1_vic_hybrid")
                    if hybrid is not None and hybrid.get("schemaVersion")==1:
                        views[(*key, "Wilson pairing + Vic timing", hybrid["rq1_target_basis"])] = {**_assertion_view(row, hybrid), "hybrid": True}
            elif method == "baseline":
                views[(*key, "Vic Baseline", "snapshot")] = _baseline_view(row)
            elif method!="vic_original":
                raise ValueError("Unknown completed native stage method.")
    return views


def _assertion_view(row, measured):
    matching = {category: NA for category in _MATCH_CATEGORIES}
    matching.update({_ASSERT_MATCH[label]: measured[field] for label, field in _MATCH_FIELDS.items()})
    timing = {label: measured[f"rq1_file_{label}"] for label in _FILE_TIMINGS}
    pairs = {label: measured[f"rq1_pair_{label}"] for label in _PAIR_TIMINGS}
    return {"sha": row["sha"], "candidates": row["test_candidates"], "selected": row["rq1_selected"],
            "matching": matching, "timing": timing, "pairs": pairs,
            "schema": NA, "policy": NA, "pr": measured.get("rq1_pr_timing")}


def _baseline_view(row):
    measured = row["rq1_name_baseline"]
    matching = {category: measured[category] if category in _BASE_LINK else NA
                for category in _MATCH_CATEGORIES}
    timing = {label: measured[label] for label in ("before", "same", "after", "unclear")}
    timing.update(mixed=0, unresolved=sum(measured[label] for label in
                  ("ambiguous", "unmatched", "unsupported", "history_unresolved")))
    return {"sha": row["sha"], "candidates": row["test_candidates"], "selected": row["rq1_selected"],
            "matching": matching, "timing": timing,
            "pairs": {label: measured[label] for label in _PAIR_TIMINGS},
            "schema": measured["schemaVersion"], "policy": _BASE_POLICY[measured["schemaVersion"]],
            "pr": measured.get("pr_timing")}


def _select_discovery(rows, dataset):
    # Reuse the independent validated discovery partition from the previous
    # ledger contract, while preserving the native CSV's original rendered cells.
    records = []
    for row in rows:
        if row["method"] != NA or row["target_basis"] != NA:
            raise ValueError("Discovery is shared, not a method-level observation.")
        candidate = row["candidate_in_mode"]
        chosen = row["rq1_selected"]
        if type(candidate) is not bool or type(chosen) is not bool or type(row["filename_pattern_match"]) is not bool:
            raise ValueError("Native discovery flags are missing.")
        functions = _loads(row["detected_test_functions"])
        if (not isinstance(functions, list) or type(row["detected_test_function_count"]) is not int
                or len(functions) != row["detected_test_function_count"]):
            raise ValueError("Native detected test functions do not reconcile.")
        item = dict(row)
        item["detected_test_functions"] = functions
        item["research_exclusion_path"] = None if item["research_exclusion_path"] in {"", NA} else item["research_exclusion_path"]
        records.append(item)
    return _validate_discovery(records, dataset)


def _view_key(row):
    return row["repo"], row["mode"], row["method"], row["target_basis"]


def _list(value):
    if value == "":
        return []
    if value == NA:
        raise ValueError("Missing measured stage path list.")
    return value.split("\n")


def _module_timing(value):
    if not isinstance(value, str):
        raise ValueError("Missing recorded pair timing.")
    label = value.lower().replace(" ", "_")
    if label not in _PAIR_TIMINGS:
        raise ValueError("Unrecorded native pair timing.")
    return label


def _pr_file_timing(row, expected):
    saved = row.get("pr_adjusted_file_timing", NA)
    if not expected["pr"]:
        if saved != NA:
            raise ValueError("Unmeasured PR-adjusted file timing.")
        return None
    if not isinstance(saved, str) or saved.lower() not in _FILE_TIMINGS:
        raise ValueError("Missing or invalid PR-adjusted file timing.")
    return saved.lower()


def _csv_edge_pr(row, expected):
    raw = row.get("pr_evidence", NA)
    pr = _loads(raw) if raw not in (NA, "") else None
    edge = {"timing": row["pair_timing"], "pr_adjusted_timing": row.get("pr_adjusted_timing", NA),
            "test_add_commit": row["test_add_commit"], "module_add_commit": row["module_add_commit"], "pr": pr,
            "test_origin_path": row.get("test_origin_path", NA), "module_origin_path": row.get("module_origin_path", NA)}
    if expected["pr"]:
        # Explicit audit columns must match the preserved evidence object.
        if any(row.get(key, NA) != value for key, value in _pr_edge_values(edge).items()):
            raise ValueError("Native PR columns contradict their recorded evidence object.")
    return _pr_observation(edge, expected)


def _method_record(row, expected):
    if row["snapshot_sha"] != expected["sha"]:
        raise ValueError("Native stage file belongs to a different pin.")
    path = _path(row["test_path"])
    if (row["baseline_schema_version"] != expected["schema"] or row["baseline_policy"] != expected["policy"]):
        raise ValueError("Native stage method/schema differs from recorded summary.")
    status = row["recorded_match_status"]
    if row["method"] != "Vic Baseline":
        if status not in _ASSERT_MATCH or row["chart_matching_status"] != _MATCH_LABELS[status]:
            raise ValueError("Native assertion match status disagrees with chart category.")
        category = _ASSERT_MATCH[status]
    else:
        if status not in _BASE_LINK or row["chart_matching_status"] != _BASE_LINK[status]:
            raise ValueError("Native Baseline link status disagrees with chart category.")
        category = status
    timing = row["file_timing"].lower()
    if timing not in _FILE_TIMINGS:
        raise ValueError("Unrecorded native file timing.")
    count = row["pair_count"]
    if type(count) is not int:
        raise ValueError("Native stage pair count unavailable.")
    paths = _list(row["verified_or_heuristic_module_paths"])
    if len(paths) != count or len({_path(module) for module in paths}) != count:
        raise ValueError("Native stage pair count and module paths disagree.")
    if row["method"] == "Vic Baseline" and count != int(status == "linked"):
        raise ValueError("Vic Baseline links at most one module per file.")
    if row["method"] != "Vic Baseline" and ((status == "Matched" and count != 1)
            or (status == "Multiple modules" and count < 2) or (status in {"Ambiguous", "Unmatched"} and count)):
        raise ValueError("Assertion pair observations contradict their match status.")
    return path, category, timing, count, paths, _pr_file_timing(row, expected)


def _pairing_edges(rows, first, count, paths, method, expected):
    if count == 0:
        if (len(rows) != 1 or first["pair_kind"] != "no_link" or first["pair_index"] != NA
                or first["module_path"] not in ("", NA)):
            raise ValueError("Native pairing must preserve an explicit unlinked file.")
        return []
    expected_kind = "verified_pair" if method != "Vic Baseline" else "heuristic_link"
    ordered = sorted(rows, key=lambda row: row["pair_index"] if type(row["pair_index"]) is int else 0)
    if (len(ordered) != count or [row["pair_index"] for row in ordered] != list(range(1, count + 1))
            or [row["module_path"] for row in ordered] != paths
            or any(row["pair_kind"] != expected_kind for row in ordered)):
        raise ValueError("Native pair edges do not match their recorded file module paths.")
    return [(row["module_path"], _module_timing(row["pair_timing"]), _csv_edge_pr(row, expected))
            for row in ordered]


def _timing_edges(rows, first, count, paths, expected):
    if len(rows) != 1:
        raise ValueError("Native timing must have exactly one row per test/method/basis.")
    raw = first["module_results"]
    edges = _loads(raw) if raw not in ("", NA) else None
    if not isinstance(edges, list) or len(edges) != count or any(not isinstance(edge, dict) for edge in edges):
        raise ValueError("Native timing must retain recorded pair edges.")
    if [edge.get("module_path") for edge in edges] != paths:
        raise ValueError("Native timing module paths do not reconcile.")
    if count and (_list(first["module_paths"]) != paths
                  or _list(first["pair_timings"]) != [edge.get("timing") for edge in edges]):
        raise ValueError("Native timing parallel columns contradict saved pair observations.")
    if expected["pr"]:
        if count and _list(first["pr_adjusted_pair_timings"]) != [edge.get("pr_adjusted_timing") for edge in edges]:
            raise ValueError("PR-adjusted parallel columns disagree with evidence.")
        if _loads(first["pr_evidence"]) != [edge.get("pr") for edge in edges]:
            raise ValueError("Native PR evidence column differs from recorded module results.")
    return [(edge["module_path"], _module_timing(edge["timing"]), _pr_observation(edge, expected)) for edge in edges]


def _validate_method_stage(rows, dataset, stage):
    views = _expected_views(dataset)
    groups = defaultdict(lambda: defaultdict(list))
    for row in rows:
        key = _view_key(row)
        if key not in views:
            raise ValueError("Native stage contains an unmeasured repo, mode, method or basis.")
        path, *_ = _method_record(row, views[key])
        groups[key][path].append(row)
    cohorts = {}
    evidence = {}
    for key, expected in views.items():
        files = groups[key]
        if len(files) != expected["selected"]:
            raise ValueError("Native stage has the wrong distinct selected-file count.")
        selected = set(files)
        repo_mode = key[:2]
        if repo_mode in cohorts and cohorts[repo_mode] != selected:
            raise ValueError("Native stage methods use different selected test paths.")
        cohorts[repo_mode] = selected
        matches, timings, pair_timings = Counter(), Counter(), Counter()
        adjusted_files, adjusted_pairs, pr_outcomes = Counter(), Counter(), Counter()
        for path, observations in files.items():
            first = observations[0]
            record = _method_record(first, expected)
            if any(_method_record(row, expected) != record for row in observations[1:]):
                raise ValueError("Native pairing repeats conflicting file-level observations.")
            _, category, timing, count, modules, adjusted_file = record
            edges = (_pairing_edges(observations, first, count, modules, key[2], expected) if stage == "pairing"
                     else _timing_edges(observations, first, count, modules, expected))
            matches[category] += 1
            timings[timing] += 1
            pair_timings.update(label for _, label, _ in edges)
            if expected["pr"]:
                adjusted_files[adjusted_file] += 1
                adjusted_pairs.update(pr[0] for _, _, pr in edges)
                pr_outcomes.update(pr[1] for _, _, pr in edges if pr[1] is not None)
            evidence[(*key, path)] = (category, timing, tuple(edges), adjusted_file)
        for actual, measured in ((matches, expected["matching"]), (timings, expected["timing"]),
                                 (pair_timings, expected["pairs"])):
            if any(actual[label] != (0 if value == NA else value) for label, value in measured.items()):
                raise ValueError("Native stage counts differ from recorded matching/timing summary.")
        if expected["pr"]:
            _check_pr_partitions(expected["pr"], adjusted_files, adjusted_pairs, pr_outcomes)
    return {(repo, mode, path) for (repo, mode), paths in cohorts.items() for path in paths}, evidence


def _validate_pr_stage(rows, dataset):
    """The pair-only ledger omits unlinked files, not any recorded pair."""
    views = {key: value for key, value in _expected_views(dataset).items() if value["pr"] is not None}
    groups = defaultdict(lambda: defaultdict(list))
    evidence = {}
    for row in rows:
        key = _view_key(row)
        if key not in views:
            raise ValueError("Native PR timing contains an unmeasured method or basis.")
        path, *_ = _method_record(row, views[key])
        groups[key][path].append(row)
    for key, expected in views.items():
        files = groups[key]
        if len(files) > expected["selected"]:
            raise ValueError("Native PR pair evidence exceeds the selected-file cohort.")
        pair_timings, adjusted_files, adjusted_pairs, outcomes = Counter(), Counter(), Counter(), Counter()
        # Every selected file with no verified/heuristic edges is unresolved.
        adjusted_files["unresolved"] = expected["selected"] - len(files)
        for path, observations in files.items():
            first = observations[0]
            record = _method_record(first, expected)
            if any(_method_record(row, expected) != record for row in observations[1:]):
                raise ValueError("Native PR timing repeats conflicting file evidence.")
            _, category, timing, count, modules, adjusted_file = record
            if count == 0:
                raise ValueError("Pair-only PR timing contains an unlinked file.")
            edges = _pairing_edges(observations, first, count, modules, key[2], expected)
            pair_timings.update(label for _, label, _ in edges)
            adjusted_files[adjusted_file] += 1
            adjusted_pairs.update(pr[0] for _, _, pr in edges)
            outcomes.update(pr[1] for _, _, pr in edges if pr[1] is not None)
            evidence[(*key, path)] = (category, timing, tuple(edges), adjusted_file)
        if any(pair_timings[label] != count for label, count in expected["pairs"].items()):
            raise ValueError("Native PR stage has a different Git pair distribution.")
        _check_pr_partitions(expected["pr"], adjusted_files, adjusted_pairs, outcomes)
    return bool(views), evidence


def _aggregate_view(views):
    result = {"sha": "\n".join(f"{repo}: {data['sha']}" for repo, data in views),
              "candidates": sum(view["candidates"] for _, view in views),
              "selected": sum(view["selected"] for _, view in views)}
    for dimension in ("matching", "timing", "pairs"):
        categories = views[0][1][dimension]
        result[dimension] = {
            label: NA if any(view[dimension][label] == NA for _, view in views)
            else sum(view[dimension][label] for _, view in views) for label in categories
        }
    pr_views = [view.get("pr") for _, view in views]
    result["pr"] = None
    if all(pr_views) and all(pr["schemaVersion"] == 1 for pr in pr_views):
        result["pr"] = {"schemaVersion": 1, **{
            group: {label: sum(pr[group][label] for pr in pr_views) for label in pr_views[0][group]}
            for group in ("pair_counts", "file_counts", "same_pair_outcomes")}}
    result["schema"] = views[0][1]["schema"]
    result["policy"] = views[0][1]["policy"]
    return result


def _summary_row(row, expected):
    if row["repo"] == _ALL:
        if sorted(row["snapshot_sha"].splitlines()) != sorted(expected["sha"].splitlines()):
            raise ValueError("Native summary aggregate pins disagree with the run.")
    elif row["snapshot_sha"] != expected["sha"]:
        raise ValueError("Native summary pin differs from the run.")
    if (row["baseline_schema_version"] != expected["schema"] or row["baseline_policy"] != expected["policy"]
            or row["test_candidates"] != expected["candidates"] or row["rq1_selected"] != expected["selected"]
            or row["pairs_or_links"] != sum(expected["pairs"].values())):
        raise ValueError("Native summary totals or method schema disagree with source.")
    for dimension in ("matching", "timing"):
        for label, count in expected[dimension].items():
            if row[f"{dimension}_{label}_count"] != count:
                raise ValueError("Native summary count differs from measured category.")
            actual = row[f"{dimension}_{label}_percent"]
            if count == NA or not expected["selected"]:
                if actual != NA:
                    raise ValueError("Native summary supplies an unmeasured percentage.")
            elif (type(actual) not in (int, float) or
                  not math.isclose(actual, count * 100 / expected["selected"], rel_tol=1e-12, abs_tol=1e-10)):
                raise ValueError("Native summary percentage differs from selected-file denominator.")


    if "pr_timing_schema_version" not in row:
        if expected["pr"] is not None:
            raise ValueError("Native summary omits measured PR timing columns.")
        return
    pr = expected["pr"] or {}
    if row["pr_timing_schema_version"] != pr.get("schemaVersion", NA):
        raise ValueError("Native summary PR policy differs from measured summary.")
    pairs = sum(expected["pairs"].values())
    groups = (("git_pair", expected["pairs"], pairs),
              ("pr_adjusted_pair", pr.get("pair_counts", {}), pairs),
              ("pr_same", pr.get("same_pair_outcomes", {}), expected["pairs"]["same"]),
              ("pr_adjusted_file", pr.get("file_counts", {}), expected["selected"]))
    for prefix, values, total in groups:
        for label in _PR_SUMMARY_GROUPS[prefix]:
            count = values.get(label, NA)
            if row[f"{prefix}_{label}_count"] != count:
                raise ValueError("Native summary PR count differs from measured category.")
            actual = row[f"{prefix}_{label}_percent"]
            if count == NA or not total:
                if actual != NA:
                    raise ValueError("Native summary supplies an unmeasured PR percentage.")
            elif (type(actual) not in (int, float) or
                  not math.isclose(actual, count * 100 / total, rel_tol=1e-12, abs_tol=1e-10)):
                raise ValueError("Native summary PR percentage differs from its denominator.")


def _validate_method_summary(rows, dataset):
    views = _expected_views(dataset)
    repo_groups = defaultdict(list)
    for (repo, mode, method, basis), view in views.items():
        repo_groups[(mode, method, basis)].append((repo, view))
    expected_repos = {repo["repo"] for repo in dataset["repositories"]}
    for (mode, method, basis), group in repo_groups.items():
        if {repo for repo, _ in group} == expected_repos:
            views[(_ALL, mode, method, basis)] = _aggregate_view(group)
    found = set()
    for row in rows:
        key = _view_key(row)
        if key not in views or key in found:
            raise ValueError("Unexpected or duplicate native summary row.")
        found.add(key)
        _summary_row(row, views[key])
    if found != views.keys():
        raise ValueError("Native summary omits measured repository or aggregate rows.")


def _validated_stages(wilson, dataset, warn):
    stages = {name: [] for name in STAGE_FILES}
    availability = dict.fromkeys(STAGE_FILES, False)
    cohorts, evidence = {}, {}
    pr_evidence = None
    for stage, relative in dataset.get("stageCsvSources", {}).items():
        try:
            expected = f"web/data/{dataset['runId']}/{STAGE_FILES[stage]}"
            if relative != expected:
                raise ValueError("Unexpected native stage source path.")
            rows = _read_stage(wilson / relative, stage, dataset["runId"])
            if stage == "discovery":
                cohorts[stage] = _select_discovery(rows, dataset)
            elif stage in {"pairing", "timing"}:
                cohorts[stage], evidence[stage] = _validate_method_stage(rows, dataset, stage)
            elif stage == "pr_timing":
                measured, pr_evidence = _validate_pr_stage(rows, dataset)
                if not measured:
                    continue
            else:
                _validate_method_summary(rows, dataset)
            stages[stage] = rows
            availability[stage] = True
        except (ValueError, OSError, UnicodeError, csv.Error, TypeError, KeyError, AttributeError) as exc:
            warn(f"{dataset['runId']}: {stage} unavailable ({exc}).")
    # Independently requested stages still work, but conflicting sets/records
    # cannot be attributed to the correct stage. Do not choose one by guess.
    if (cohorts and any(paths != next(iter(cohorts.values())) for paths in cohorts.values())
            or len(evidence) == 2 and evidence["pairing"] != evidence["timing"]):
        for stage in cohorts:
            stages[stage], availability[stage] = [], False
        warn(f"{dataset['runId']}: native stage selected paths or pair observations disagree.")
    if pr_evidence is not None and any(
            {key: record for key, record in source.items() if record[2] and record[3] is not None} != pr_evidence
            for source in evidence.values()):
        for stage in ("pr_timing", *evidence):
            stages[stage], availability[stage] = [], False
        warn(f"{dataset['runId']}: native PR evidence disagrees with pairing or timing evidence.")
    return stages, availability


def _cached(dataset, adapter, proof, inputs):
    if not adapter.is_file() or not proof.is_file():
        return None
    try:
        doc = _json(proof)
        available = doc.get("availability")
        if (doc.get("schemaVersion") != STAGE_AUDIT_SCHEMA or doc.get("runId") != dataset["runId"]
                or doc.get("inputs") != inputs or doc.get("sha256") != _digest(adapter)
                or not isinstance(available, dict) or set(available) != set(STAGE_FILES)
                or any(type(value) is not bool or value and key not in dataset["stageCsvSources"]
                       for key, value in available.items())):
            return None
        return available
    except (ValueError, OSError, TypeError, KeyError):
        return None


def register_stage_audits(wilson, datasets, *, warn=lambda note: None):
    """Register a local verified cache for complete runs, without touching archives."""
    wilson = Path(wilson).resolve()
    for dataset in datasets:
        if not dataset.get("archive") or not dataset.get("stageCsvSources"):
            continue
        dataset["stageAuditAvailability"] = dict.fromkeys(STAGE_FILES, False)
        run_id = dataset.get("runId")
        if not dataset.get("completedMethods") or not isinstance(run_id, str) or not _RUN.fullmatch(run_id):
            continue
        base = wilson / "results/derived" / run_id
        adapter = base / "stage_audit_data.js"
        proof = base / "stage_audit_data_provenance.json"
        try:
            inputs = {"manifest": _digest(wilson / dataset["manifestSource"])}
            availability = _cached(dataset, adapter, proof, inputs)
            if availability is None:
                stages, availability = _validated_stages(wilson, dataset, warn)
                if not any(availability.values()):
                    continue
                payload = {"runId": run_id, "stages": stages}
                text = ("window.RQ1_STAGE_AUDIT_DATA = window.RQ1_STAGE_AUDIT_DATA || {};\n"
                        f"window.RQ1_STAGE_AUDIT_DATA[{json.dumps(run_id)}] = " +
                        json.dumps(payload, ensure_ascii=True, allow_nan=False, separators=(",", ":")) + ";\n").encode("utf-8")
                _atomic_write(adapter, text)
                metadata = {"schemaVersion": STAGE_AUDIT_SCHEMA, "runId": run_id, "inputs": inputs,
                            "availability": availability, "sha256": hashlib.sha256(text).hexdigest()}
                _atomic_write(proof, (json.dumps(metadata, indent=2) + "\n").encode("utf-8"))
            if any(availability.values()):
                dataset["stageAuditSource"] = adapter.relative_to(wilson).as_posix()
            dataset["stageAuditAvailability"] = availability
        except (ValueError, OSError, TypeError, KeyError) as exc:
            warn(f"{run_id}: native stage adapter unavailable ({exc}).")
