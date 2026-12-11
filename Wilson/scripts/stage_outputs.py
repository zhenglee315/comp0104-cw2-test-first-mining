"""Original-run, spreadsheet-friendly audit views of cached RQ1 evidence.

No scan, repository access, matching, or history traversal occurs here. The
archive allocates its run ID after these files have been produced, so run_id
is deliberately blank; the containing manifest identifies the measured run.
The schemas mirror the selectable browser CSV projections, with both measured
Assertion observation bases exported in one file when the saved comparator
exists. Keep imports stdlib-only for the archive validator and Pages packager.
"""
from __future__ import annotations

import csv
import json
from pathlib import Path
import re
from tempfile import NamedTemporaryFile

NA = "N/A"
STAGE_FILES = {
    "discovery": "discovery.csv",
    "pairing": "pairing.csv",
    "timing": "timing.csv",
    "summary": "method_summary.csv",
    "pr_timing": "pr_timing.csv",
}

_COMMON = ("run_id", "repo", "snapshot_sha", "mode", "method", "target_basis",
           "evidence_provenance", "test_path")
_METHOD = (*_COMMON, "discovery_source", "recorded_match_status", "chart_matching_status",
           "link_rule", "match_reason", "target_evidence_complete", "origin_test_path",
           "origin_test_commit", "verified_or_heuristic_module_paths", "candidate_paths",
           "file_timing", "file_timing_reason", "baseline_schema_version", "baseline_policy",
           "baseline_imports_module", "baseline_parse_has_error", "baseline_former_name_status",
           "baseline_former_name_rule", "baseline_former_name_reason", "baseline_former_name_candidates",
           "baseline_code_candidates", "baseline_excluded_helper_paths")
_MATCH_PRIMARY = {"single": "rq1_matched", "multiple": "rq1_multiple_modules",
                  "review": "rq1_review_required", "ambiguous": "rq1_ambiguous", "unmatched": "rq1_unmatched"}
_MATCH_BASELINE = ("linked", "ambiguous", "unmatched", "unsupported")
_MATCH = ("single", "multiple", "linked", "review", "ambiguous", "unmatched", "unsupported")
_TIMING = ("before", "same", "after", "unclear", "mixed", "unresolved")
_BASE_TIMING = ("before", "same", "after", "unclear", "history_unresolved")
_PR_OUTCOMES = ("before", "same", "after", "unclear", "unavailable")
_MODES = ("included", "automatic", "manual", "active")
_LABELS = {"Matched": "Single", "Multiple modules": "Multiple", "linked": "Heuristic link",
           "ambiguous": "Ambiguous", "unmatched": "Unmatched", "unsupported": "Unsupported"}

LEGACY_STAGE_FIELDS = {
    "discovery": (*_COMMON, "language", "scan_status", "candidate_in_mode", "rq1_selected",
                  "selection_status", "evidence_mode", "discovery_source", "filename_pattern_match",
                  "detected_test_function_count", "detected_test_functions", "pytest_item_scope",
                  "excluded_pytest_methods", "research_exclusion_path", "research_exclusion_reason",
                  "selection_exclusion_reason", "scan_exclusion_path", "scan_exclusion_reason",
                  "scan_exclusion_source", "scan_exclusion_rules"),
    "pairing": (*_METHOD, "pair_kind", "pair_index", "pair_count", "module_path",
                "test_add_commit", "module_add_commit", "pair_timing", "history_note",
                "order_witness", "reference_commits", "first_verified_reference_commit",
                "assertion_evidence", "pr_evidence"),
    "timing": (*_METHOD, "pair_count", "module_paths", "test_add_commits", "module_add_commits",
               "pair_timings", "history_notes", "order_witnesses", "first_verified_reference_commits",
               "module_results", "history_note"),
    "summary": ("run_id", "mode", "repo", "snapshot_sha", "method", "baseline_schema_version",
                "baseline_policy", "target_basis", "test_candidates", "rq1_selected", "pairs_or_links",
                *(f"matching_{k}_{suffix}" for k in _MATCH for suffix in ("count", "percent")),
                *(f"timing_{k}_{suffix}" for k in _TIMING for suffix in ("count", "percent"))),
}


# Do not require these columns on older immutable native-stage CSVs. Keep the
# original column order as a stable prefix of the extended exports.
_PR_EDGE_FIELDS = ("test_origin_path", "module_origin_path", "pr_adjusted_timing", "pr_timing", "pr_status", "pr_reason", "pr_number",
                   "pr_squash_sha", "pr_head_sha", "pr_base_sha", "pr_commit_count",
                   "pr_test_add_commit", "pr_module_add_commit", "pr_squash_parent_sha", "pr_verification")
_PR_SUMMARY_GROUPS = {"git_pair": _BASE_TIMING, "pr_adjusted_pair": _BASE_TIMING,
                      "pr_same": _PR_OUTCOMES, "pr_adjusted_file": _TIMING}
STAGE_FIELDS = {**LEGACY_STAGE_FIELDS,
    "pairing": (*LEGACY_STAGE_FIELDS["pairing"], "pr_adjusted_file_timing", *_PR_EDGE_FIELDS),
    "timing": (*LEGACY_STAGE_FIELDS["timing"], "pr_adjusted_file_timing", "pr_adjusted_pair_timings",
               "pr_evidence"),
    "summary": (*LEGACY_STAGE_FIELDS["summary"], "pr_timing_schema_version",
                *(f"{prefix}_{key}_{suffix}" for prefix, keys in _PR_SUMMARY_GROUPS.items()
                  for key in keys for suffix in ("count", "percent"))),
    "pr_timing": (*_METHOD, "pair_kind", "pair_index", "pair_count", "module_path", "test_add_commit",
                  "module_add_commit", "pair_timing", "history_note", "order_witness", "reference_commits",
                  "first_verified_reference_commit", "pr_adjusted_file_timing", *_PR_EDGE_FIELDS, "pr_evidence"),
}


def _present(value):
    return NA if value is None or value == "" else value


def _json(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _detail(value):
    return _json(value) if isinstance(value, (list, dict)) else _present(value)


def _list(value):
    return "\n".join(str(_present(item)) for item in value) if isinstance(value, (list, tuple)) else NA


def _nested(row, key):
    """Deserialize nested JSON fields already produced by compare_modes."""
    value = row.get(key)
    if isinstance(value, str):
        return json.loads(value) if value else None
    return value


def _array(value):
    return list(value) if isinstance(value, (list, tuple)) else None


def _cell(value):
    """Use the browser's spreadsheet-safe quoting without rewriting source objects."""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(value)
    text = NA if value is None else _json(value) if isinstance(value, (dict, list)) else str(value)
    if re.match(r"^(?:\s*[=+\-@]|[\t\r\n])", text):
        return "'" + text
    return text


def _write(stage, rows, output_path):
    path = Path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = None
    try:
        with NamedTemporaryFile(mode="w", encoding="utf-8-sig", newline="", dir=path.parent,
                                prefix=f".{path.name}.", suffix=".tmp", delete=False) as stream:
            tmp = Path(stream.name)
            fields = STAGE_FIELDS[stage]
            writer = csv.writer(stream, quoting=csv.QUOTE_ALL)
            writer.writerow(fields)
            for row in rows:
                writer.writerow(_cell(row.get(key, NA)) for key in fields)
        tmp.replace(path)
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)
    return path


def _base(row, method=NA, basis=NA):
    return {"run_id": "", "repo": row["repo"], "snapshot_sha": row["snapshot_sha"],
            "mode": row["mode"], "method": method, "target_basis": basis,
            "evidence_provenance": "run-exported", "test_path": row["test_path"]}


def _discovery_rows(active, comparison, select_paths):
    from .discovery_outputs import discovery_modes, discovery_rows
    json_fields = {"detected_test_functions", "pytest_item_scope", "excluded_pytest_methods",
                   "scan_exclusion_rules"}
    for repo, mode, result, included in discovery_modes(active, comparison):
        for raw in discovery_rows(repo, mode, result, included, select_paths(result)):
            row = _base(raw)
            for key in STAGE_FIELDS["discovery"][len(_COMMON):]:
                if key == "selection_status":
                    row[key] = ("selected" if raw["rq1_selected"] else "not a candidate in selected mode"
                                if not raw["candidate_in_mode"] else "detected but not retained for matching")
                elif key in json_fields:
                    row[key] = _detail(_nested(raw, key))
                else:
                    row[key] = _present(raw.get(key))
            yield row


def write_discovery_csv(active, comparison, path, *, select_paths):
    """List every included candidate per available scan mode, including exclusions."""
    return _write("discovery", _discovery_rows(active, comparison, select_paths), path)


def _count(value):
    return value if type(value) is int and value >= 0 else None


def _sum(values):
    values = list(values)
    return None if any(_count(value) is None for value in values) else sum(values)


def _counts(values, keys):
    return {k: _count(values.get(k)) for k in keys}


def _partition(values, denominator):
    return values is not None and denominator is not None and _sum(values.values()) == denominator


def _primary_view(row):
    total = _count(row.get("rq1_selected"))
    matching = {key: _count(row.get(field)) for key, field in _MATCH_PRIMARY.items()}
    timing = {k: _count(row.get("rq1_file_" + k)) for k in _TIMING}
    pair_timing = {k: _count(row.get("rq1_pair_" + k)) for k in _BASE_TIMING}
    pairs = _sum(pair_timing.values())
    if not _partition(matching, total):
        return None
    return {"total": total, "matching": matching, "timing": timing if _partition(timing, total) else None,
            "pairs": pairs, "version": None, "git_pairs": pair_timing if pairs is not None else None,
            "pr": row.get("rq1_pr_timing")}


def _baseline_view(row):
    saved = row.get("rq1_name_baseline")
    total = _count(row.get("rq1_selected"))
    if (not isinstance(saved, dict) or type(saved.get("schemaVersion")) is not int or
            saved["schemaVersion"] not in (1, 2) or _count(saved.get("selected")) != total):
        return None
    matching = _counts(saved, _MATCH_BASELINE)
    if not _partition(matching, total):
        return None
    timing = _counts(saved, _BASE_TIMING)
    if _partition(timing, matching["linked"]):
        timing = {"before": timing["before"], "same": timing["same"], "after": timing["after"],
                  "unclear": timing["unclear"], "mixed": 0,
                  "unresolved": _sum([matching[k] for k in ("ambiguous", "unmatched", "unsupported")] +
                                     [timing["history_unresolved"]])}
    else:
        timing = None
    return {"total": total, "matching": matching, "timing": timing if _partition(timing, total) else None,
            "pairs": matching["linked"], "version": saved["schemaVersion"],
            "git_pairs": _counts(saved, _BASE_TIMING), "pr": saved.get("pr_timing")}


def _views(row, methods):
    """Yield only recorded and internally consistent method/basis measurements."""
    if "assertion" in methods:
        basis = row.get("rq1_target_basis")
        primary = _primary_view(row)
        if basis in ("origin", "snapshot") and primary is not None:
            yield "assertion", basis, primary
            nested = row.get("rq1_snapshot_baseline")
            if basis == "origin" and isinstance(nested, dict) and nested.get("rq1_target_basis") == "snapshot":
                snapshot = _primary_view(nested)
                if (snapshot is not None and snapshot["total"] == primary["total"] and
                        snapshot["timing"] is not None):
                    yield "assertion", "snapshot", snapshot
    if "hybrid" in methods:
        for measured in (row, row.get("rq1_snapshot_baseline") or {}):
            hybrid = measured.get("rq1_vic_hybrid")
            if isinstance(hybrid, dict) and hybrid.get("schemaVersion")==1:
                yield "hybrid", hybrid["rq1_target_basis"], _primary_view(hybrid)
    if "baseline" in methods:
        baseline = _baseline_view(row)
        if baseline is not None:
            yield "baseline", "snapshot", baseline


def _method_name(method):
    return {"assertion": "Assertion", "baseline": "Vic Baseline", "hybrid": "Wilson pairing + Vic timing"}[method]


def _policy(version):
    return {1: "vic-naming-adapted", 2: "vic-name-code-v2"}.get(version)


def _method_record(row, method, basis, version, *, pr_measured=False):
    if method == "baseline":
        saved = _nested(row, "name_baseline") or {}
        status = _present(saved.get("link_status"))
        absent = status in ("ambiguous", "unmatched", "unsupported")
        linked = status == "linked" and saved.get("module_path")
        paths = [saved["module_path"]] if linked else [] if absent else None
        edges = [saved] if linked else [] if absent else None
        unresolved = saved.get("timing") == "History unresolved"
        return {"status": status, "reason": _present(saved.get("reason")), "rule": _present(saved.get("link_rule")),
                "complete": NA, "paths": paths, "edges": edges, "candidates": _array(saved.get("candidate_paths")),
                "file_timing": "Unresolved" if absent or unresolved else _present(saved.get("timing")),
                "pr_adjusted_file_timing": _present(saved.get("pr_adjusted_file_timing")) if pr_measured else NA,
                "file_reason": ("No heuristic link; Unresolved in the file-level chart" if absent else
                                "Linked; history unresolved in the file-level chart" if unresolved else NA),
                "history": _present(saved.get("history_note")), "evidence": None, "origin_path": NA,
                "origin_commit": NA, "version": version, "baseline_evidence": saved if version == 2 else {}}
    if method == "hybrid":
        saved = (_nested(row, "vic_hybrid") or {}).get(basis)
        if not isinstance(saved, dict):
            raise ValueError("Missing same-run hybrid row.")
        base = _method_record(row, "assertion", basis, version, pr_measured=pr_measured)
        base.update(status=saved["match_status"], complete=saved["target_evidence_complete"],
                    edges=saved["module_results"], file_timing=saved["file_timing"],
                    file_reason=saved["file_timing_reason"],
                    pr_adjusted_file_timing=_present(saved.get("pr_adjusted_file_timing")),
                    rule="wilson-assertion-pairing-vic-timing", evidence=None)
        return base
    comparator = basis == "snapshot" and row.get("target_basis") == "origin"
    prefix = "snapshot_" if comparator else ""
    return {
        "status": _present(row.get(prefix + "match_status")),
        "reason": NA if comparator else _present(row.get("match_reason")), "rule": NA,
        "complete": NA if comparator else _present(row.get("target_evidence_complete")),
        "paths": _array(_nested(row, prefix + "module_paths")),
        "edges": _array(_nested(row, prefix + "module_results")),
        "candidates": None if comparator else _array(_nested(row, "candidate_paths")),
        "file_timing": _present(row.get(prefix + "file_timing")),
        "pr_adjusted_file_timing": _present(row.get(prefix + "pr_adjusted_file_timing")) if pr_measured else NA,
        "file_reason": NA if comparator else _present(row.get("file_timing_reason")),
        "history": NA if comparator else _present(row.get("history_note")),
        "evidence": None if comparator else _nested(row, "evidence"),
        "origin_path": _present(row.get("origin_test_path")) if basis == "origin" else NA,
        "origin_commit": _present(row.get("origin_test_commit")) if basis == "origin" else NA,
        "version": None, "baseline_evidence": {},
    }


def _method_base(row, method, basis, view):
    baseline = view["baseline_evidence"]
    return {**_base(row, _method_name(method), basis), "discovery_source": _present(row.get("discovery_source")),
            "recorded_match_status": view["status"], "chart_matching_status": _LABELS.get(view["status"], view["status"]),
            "link_rule": view["rule"], "match_reason": view["reason"], "target_evidence_complete": view["complete"],
            "origin_test_path": view["origin_path"], "origin_test_commit": view["origin_commit"],
            "verified_or_heuristic_module_paths": _list(view["paths"]), "candidate_paths": _list(view["candidates"]),
            "file_timing": view["file_timing"], "file_timing_reason": view["file_reason"],
            "pr_adjusted_file_timing": view["pr_adjusted_file_timing"],
            "baseline_schema_version": _present(view["version"]), "baseline_policy": _present(_policy(view["version"])),
            "baseline_imports_module": _present(baseline.get("imports_module")),
            "baseline_parse_has_error": _present(baseline.get("parse_has_error")),
            "baseline_former_name_status": _present(baseline.get("former_name_status")),
            "baseline_former_name_rule": _present(baseline.get("former_name_rule")),
            "baseline_former_name_reason": _present(baseline.get("former_name_reason")),
            "baseline_former_name_candidates": _list(baseline.get("former_name_candidates")),
            "baseline_code_candidates": _detail(baseline.get("candidates")),
            "baseline_excluded_helper_paths": _list(baseline.get("excluded_helper_paths"))}


def _edge_values(edge):
    edge = edge or {}
    return {"module_path": _present(edge.get("module_path")), "test_add_commit": _present(edge.get("test_add_commit")),
            "module_add_commit": _present(edge.get("module_add_commit")), "pair_timing": _present(edge.get("timing")),
            "history_note": _present(edge.get("history_note")), "order_witness": _detail(edge.get("order_witness")),
            "reference_commits": _list(edge.get("reference_commits")),
            "first_verified_reference_commit": _present(edge.get("first_verified_reference_commit"))}


def _pr_edge_values(edge):
    edge = edge or {}
    pr = edge.get("pr") or {}
    fields = {key: _present(edge.get(key)) for key in ("test_origin_path", "module_origin_path", "pr_adjusted_timing")}
    fields.update({"pr_" + key: _present(pr.get(source)) for key, source in
                   (("timing", "timing"), ("status", "status"), ("reason", "reason"), ("number", "number"),
                    ("squash_sha", "squash"), ("head_sha", "head"), ("base_sha", "base"),
                    ("commit_count", "commit_count"), ("test_add_commit", "test_add_commit"),
                    ("module_add_commit", "module_add_commit"), ("squash_parent_sha", "squash_parent"),
                    ("verification", "verification"))})
    return fields


def _iter_method_records(pairs, rq1, methods, *, pr_only=False):
    groups = {(repo, mode): row for repo, modes in rq1.items() for mode, row in modes.items()}
    lookups = {key: tuple(_views(row, methods)) for key, row in groups.items()}
    seen = set()
    counts = dict.fromkeys(groups, 0)
    for row in pairs:
        group = row["repo"], row["mode"]
        identity = (*group, row["test_path"])
        if group not in groups or identity in seen:
            raise ValueError(f"Unexpected or duplicate pair audit identity: {identity}.")
        seen.add(identity)
        counts[group] += 1
        for method, basis, view in lookups[group]:
            if not pr_only or view["pr"] is not None:
                yield row, method, basis, _method_record(row, method, basis, view["version"],
                                                        pr_measured=view["pr"] is not None)
    for key, summary in groups.items():
        expected = _count(summary.get("rq1_selected"))
        if lookups[key] and counts[key] != expected:
            raise ValueError(f"Pair audit file count differs from measured cohort: {key}.")


def _pairing_rows(pairs, rq1, methods):
    for row, method, basis, view in _iter_method_records(pairs, rq1, methods):
        edges = view["edges"]
        for i, recorded in enumerate(edges or [None], 1):
            kind = ("verified_pair" if method != "baseline" else "heuristic_link") if recorded and recorded.get("module_path") else (
                "no_link" if edges == [] else "pair_record_unavailable")
            yield {**_method_base(row, method, basis, view), "pair_kind": kind,
                   "pair_index": i if recorded is not None else NA,
                   "pair_count": len(edges) if edges is not None else NA,
                   **_edge_values(recorded), **_pr_edge_values(recorded), "assertion_evidence": _detail(view["evidence"]),
                   "pr_evidence": _detail(recorded.get("pr") if recorded else None)}


def write_pairing_csv(pairs, rq1, path, *, methods):
    """Export one row per saved edge, plus explicit no-link rows for test files."""
    return _write("pairing", _pairing_rows(pairs, rq1, methods), path)


def _timing_rows(pairs, rq1, methods):
    for row, method, basis, view in _iter_method_records(pairs, rq1, methods):
        edges = view["edges"]

        def values(key):
            return _list([edge.get(key) for edge in edges]) if edges else NA

        yield {**_method_base(row, method, basis, view),
               "pair_count": len(edges) if edges is not None else NA, "module_paths": values("module_path"),
               "test_add_commits": values("test_add_commit"), "module_add_commits": values("module_add_commit"),
               "pair_timings": values("timing"), "history_notes": values("history_note"),
               "pr_adjusted_pair_timings": values("pr_adjusted_timing"),
               "pr_evidence": _detail([edge.get("pr") for edge in edges] if edges is not None else None),
               "order_witnesses": _detail([edge.get("order_witness") for edge in edges] if edges is not None else None),
               "first_verified_reference_commits": values("first_verified_reference_commit"),
               "module_results": _detail(edges), "history_note": view["history"]}


def write_timing_csv(pairs, rq1, path, *, methods):
    """Export one row per test/method/basis, preserving ordered pair evidence."""
    return _write("timing", _timing_rows(pairs, rq1, methods), path)


def _pr_timing_rows(pairs, rq1, methods):
    for row, method, basis, view in _iter_method_records(pairs, rq1, methods, pr_only=True):
        edges = view["edges"]
        if edges is None:
            raise ValueError("PR timing requires recorded pair evidence.")
        for i, edge in enumerate(edges, 1):
            yield {**_method_base(row, method, basis, view),
                   "pair_kind": "verified_pair" if method != "baseline" else "heuristic_link",
                   "pair_index": i, "pair_count": len(edges), **_edge_values(edge),
                   **_pr_edge_values(edge), "pr_evidence": _detail(edge.get("pr"))}


def write_pr_timing_csv(pairs, rq1, path, *, methods):
    """One row per measured pair, including non-Same and unavailable PR cases."""
    return _write("pr_timing", _pr_timing_rows(pairs, rq1, methods), path)


def _aggregate(views):
    if not views or len({view["version"] for view in views}) != 1:
        return None
    result = {"total": _sum(view["total"] for view in views), "pairs": _sum(view["pairs"] for view in views),
              "version": views[0]["version"]}
    for key in ("matching", "timing"):
        groups = [view[key] for view in views]
        if all(group is not None for group in groups):
            values = {category: _sum(group[category] for group in groups) for category in groups[0]}
            result[key] = values if _partition(values, result["total"]) else None
        else:
            result[key] = None
    result["git_pairs"] = None
    if all(view.get("git_pairs") is not None for view in views):
        result["git_pairs"] = {key: _sum(view["git_pairs"][key] for view in views) for key in _BASE_TIMING}
    observations = [view.get("pr") for view in views]
    result["pr"] = None
    if all(pr is not None and pr.get("schemaVersion") == 1 for pr in observations):
        result["pr"] = {"schemaVersion": 1, **{
            group: {key: _sum(pr[group][key] for pr in observations) for key in keys}
            for group, keys in (("pair_counts", _BASE_TIMING), ("same_pair_outcomes", _PR_OUTCOMES),
                                ("file_counts", _TIMING))}}
    return result if result["matching"] is not None else None


def _summary_row(repo, pin, mode, method, basis, candidates, view):
    row = {"run_id": "", "mode": mode, "repo": repo, "snapshot_sha": pin, "method": _method_name(method),
           "baseline_schema_version": _present(view["version"]), "baseline_policy": _present(_policy(view["version"])),
           "target_basis": basis, "test_candidates": candidates, "rq1_selected": view["total"],
           "pairs_or_links": _present(view["pairs"])}
    for prefix, keys in (("matching", _MATCH), ("timing", _TIMING)):
        for key in keys:
            n = (view[prefix] or {}).get(key)
            row[f"{prefix}_{key}_count"] = _present(n)
            row[f"{prefix}_{key}_percent"] = n * 100 / view["total"] if n is not None and view["total"] and n <= view["total"] else NA
    pr = view.get("pr") or {}
    git_pairs = view.get("git_pairs") or {}
    row["pr_timing_schema_version"] = _present(pr.get("schemaVersion"))
    groups = (("git_pair", git_pairs, view["pairs"]),
              ("pr_adjusted_pair", pr.get("pair_counts", {}), view["pairs"]),
              ("pr_same", pr.get("same_pair_outcomes", {}), git_pairs.get("same")),
              ("pr_adjusted_file", pr.get("file_counts", {}), view["total"]))
    for prefix, values, denominator in groups:
        for key in _PR_SUMMARY_GROUPS[prefix]:
            count = values.get(key)
            row[f"{prefix}_{key}_count"] = _present(count)
            row[f"{prefix}_{key}_percent"] = (count * 100 / denominator if count is not None and denominator and
                                                count <= denominator else NA)
    return row


def _summary_rows(active, comparison, rq1, methods):
    from .discovery_outputs import discovery_modes
    groups = {}
    for repo, mode, result, _ in discovery_modes(active, comparison):
        for method, basis, view in _views(rq1.get(repo, {}).get(mode, {}), methods):
            key = (mode, method, basis)
            groups.setdefault(key, {})[repo] = (result.revision, result.statistics["files"]["test_candidates"], view)
    for mode, method, basis in sorted(groups, key=lambda k: (
            _MODES.index(k[0]) if k[0] in _MODES else len(_MODES),
            ("assertion", "baseline", "hybrid").index(k[1]), ("origin", "snapshot").index(k[2]))):
        group = groups[mode, method, basis]
        repos = sorted(group)
        # An aggregate row represents the entire run, not whichever repositories
        # happen to have a measurement for this method/basis/mode.
        if set(repos) == set(active):
            aggregate = _aggregate([group[repo][2] for repo in repos])
            if aggregate is not None:
                pins = "\n".join(f"{repo}: {group[repo][0]}" for repo in repos)
                candidates = _sum(group[repo][1] for repo in repos)
                yield _summary_row("All selected repositories", pins, mode, method, basis, candidates, aggregate)
        for repo in repos:
            pin, candidates, view = group[repo]
            yield _summary_row(repo, pin, mode, method, basis, candidates, view)


def write_method_summary_csv(active, comparison, rq1, path, *, methods):
    """Export exact repository rows and valid, complete run aggregates."""
    return _write("summary", _summary_rows(active, comparison, rq1, methods), path)
