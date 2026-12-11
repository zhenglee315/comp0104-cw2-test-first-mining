"""Native aggregate data flow from the same typed RQ1 summary observations.

The research flow is a projection of cached, measured counts, not another
repository scan or a replay of matching. A historical summary may omit a stage;
missing measurements remain null. All denominators are explicit: discovery
partitions eligible source files, pairing partitions selected test files, and
Git/PR timing partitions actual test-module pairs (not test files).

Keep this module stdlib-only for the offline archive and Pages validators.
"""
from __future__ import annotations

import json
from pathlib import Path
import re
from tempfile import NamedTemporaryFile

SCHEMA_VERSION = 1
FLOW_METRICS_FILE = "flow_metrics.json"
PAIR_TIMINGS = ("before", "same", "after", "unclear", "history_unresolved")
FILE_TIMINGS = ("before", "same", "after", "unclear", "mixed", "unresolved")
PR_OUTCOMES = ("before", "same", "after", "unclear", "unavailable")
ASSERTION_MATCH = {"single": "rq1_matched", "multiple": "rq1_multiple_modules",
                   "review": "rq1_review_required", "ambiguous": "rq1_ambiguous",
                   "unmatched": "rq1_unmatched"}
BASELINE_MATCH = ("linked", "ambiguous", "unmatched", "unsupported")
_NAME_RULES = ("same_name", "test_init", "name_as_path", "drop_last_word")
_BASELINE_RULES = {1: _NAME_RULES, 2: (*_NAME_RULES, "similar_name")}
DISCOVERY_PARTITION = ("test_candidates", "other_parsed", "parse_errors", "incomplete_artifacts")
DETECTORS = ("tree_sitter_only", "pattern_only", "both_detectors")
_MODES = ("included", "automatic", "manual", "active")


def _count(row, key):
    value = row.get(key)
    if value is not None and (type(value) is not int or value < 0):
        raise ValueError(f"Invalid measured flow count: {key}.")
    return value


def _partition(row, fields, label, *, denominator=None):
    """A partition must be wholly measured, or wholly unavailable."""
    if not isinstance(fields, dict):
        fields = {key: key for key in fields}
    values = {name: _count(row, key) for name, key in fields.items()}
    if all(value is None for value in values.values()):
        return None
    if any(value is None for value in values.values()):
        raise ValueError(f"Incomplete measured {label} partition.")
    if denominator is not None and sum(values.values()) != denominator:
        raise ValueError(f"Inconsistent measured {label} partition.")
    return values


def _optional_partition(row, key, fields, label, *, denominator=None):
    value = row.get(key)
    if value is None:
        return None
    if not isinstance(value, dict) or set(value) != set(fields):
        raise ValueError(f"Invalid {label} partition shape.")
    partition = _partition(value, fields, label, denominator=denominator)
    if partition is None:
        raise ValueError(f"Invalid empty {label} partition.")
    return partition


def _discovery(row):
    values = {key: _count(row, key) for key in (
        "total", "excluded_files", *DISCOVERY_PARTITION, "test_functions",
        "excluded_in_both", "excluded_only_in_mode", *DETECTORS,
        "pytest_unit_items", "pytest_non_unit_items", "pytest_unknown_items", "pytest_mixed_files")}
    total, excluded = values["total"], values["excluded_files"]
    candidates = values["test_candidates"]
    if _partition(row, DISCOVERY_PARTITION, "eligible scan", denominator=total) is not None and total is None:
        raise ValueError("Measured discovery partition lacks its total.")
    if _partition(row, DETECTORS, "test detector union", denominator=candidates) is not None and candidates is None:
        raise ValueError("Measured test detector union lacks its candidate total.")
    values["eligible_total"] = total + excluded if total is not None and excluded is not None else None
    if row.get("mode") == "included" and excluded not in (None, 0):
        raise ValueError("Included mode cannot exclude eligible source files.")
    overlap, only = values["excluded_in_both"], values["excluded_only_in_mode"]
    if excluded is not None and (any(n is not None and n > excluded for n in (overlap, only)) or
                                 overlap is not None and only is not None and overlap + only != excluded):
        raise ValueError("Inconsistent measured scan exclusion overlap.")

    selected = _count(row, "rq1_selected")
    scope_excluded = _count(row, "rq1_scope_excluded_files")
    if selected is not None and candidates is not None:
        if selected > candidates:
            raise ValueError("Selected RQ1 files exceed the discovered test candidates.")
        difference = candidates - selected
        if scope_excluded is not None and scope_excluded != difference:
            raise ValueError("Inconsistent measured RQ1 candidate exclusions.")
        # An exact arithmetic projection is available even in older summaries
        # that omitted this redundant field; no exclusion cause is inferred.
        scope_excluded = difference
    research_excluded = _count(row, "research_scope_excluded_files")
    if (research_excluded is not None and scope_excluded is not None and research_excluded > scope_excluded or
            candidates is not None and any(n is not None and n > candidates for n in (scope_excluded, research_excluded))):
        raise ValueError("Research exclusions exceed the measured RQ1-excluded candidate cohort.")
    values.update(selected=selected, scope_excluded=scope_excluded, research_scope_excluded=research_excluded)
    return values


def _baseline_file_counts(git, selected):
    if git is None or selected is None:
        return None
    result = {key: git[key] for key in ("before", "same", "after", "unclear")}
    result.update(mixed=0, unresolved=selected - sum(result.values()))
    if result["unresolved"] < 0:
        raise ValueError("Baseline resolved pairs exceed selected files.")
    return result


def _pr_counts(value, git, selected, *, baseline=False):
    if value is None:
        return None, None, None
    if (not isinstance(value, dict) or type(value.get("schemaVersion")) is not int or value["schemaVersion"] not in (1,2) or
            git is None or selected is None):
        raise ValueError("PR-adjusted flow observations lack their measured Git/file cohort.")
    adjusted = _optional_partition(value, "pair_counts", PAIR_TIMINGS, "PR-adjusted pair timing",
                                   denominator=sum(git.values()))
    outcomes = _optional_partition(value, "same_pair_outcomes", PR_OUTCOMES, "Same-pair PR outcomes",
                                   denominator=git["same"])
    file_timing = _optional_partition(value, "file_counts", FILE_TIMINGS, "PR-adjusted file timing",
                                      denominator=selected)
    if any(partition is None for partition in (adjusted, outcomes, file_timing)):
        raise ValueError("Incomplete measured PR timing observations.")
    expected = {**git, "before": git["before"] + outcomes["before"],
                "after": git["after"] + outcomes["after"],
                "same": git["same"] - outcomes["before"] - outcomes["after"]}
    if value["schemaVersion"]==2:
        from COMMON.hybrid_union_contract import valid_pr
        if baseline or not valid_pr(value,git,selected):
            raise ValueError("Invalid Hybrid PR transition matrix.")
    elif adjusted != expected:
        raise ValueError("PR-adjusted pair counts do not preserve the Git pair cohort.")
    if baseline and file_timing != _baseline_file_counts(adjusted, selected):
        raise ValueError("Baseline PR-adjusted file counts disagree with its one-link-per-file cohort.")
    return outcomes, adjusted, file_timing


def _method(method, basis, matching, git, file_timing, pr, selected, *, supplemental=None, baseline_version=None):
    outcomes, adjusted, adjusted_files = _pr_counts(pr, git, selected, baseline=method == "baseline")
    # Legacy Baseline archives can contain genuinely measured local PR outcome
    # counts but no PR-adjusted result. Keep the former; never invent the latter.
    if supplemental is not None:
        if outcomes is not None and outcomes != supplemental:
            raise ValueError("Baseline PR outcome counters disagree with its adjustment measurement.")
        if outcomes is None:
            outcomes = supplemental
    return {"method": method, "basis": basis, "matching": matching,
            "pair_total": sum(git.values()) if git is not None else None,
            "git_timing": git, "pr_outcomes": outcomes, "adjusted_timing": adjusted,
            "file_timing": file_timing, "adjusted_file_timing": adjusted_files,
            "baseline_schema_version": baseline_version, "rule_yield": None,
            "pr_source": "refinement" if pr is not None else "legacy-supplement" if supplemental is not None else None}


def _assertion(measured, selected, basis):
    matching = _partition(measured, ASSERTION_MATCH, "Assertion matching", denominator=selected)
    if matching is None:
        if measured.get("rq1_pr_timing") is not None:
            raise ValueError("PR measurement exists without measured Assertion matching.")
        return None
    if selected is None or measured.get("rq1_selected") != selected:
        raise ValueError("Assertion matching lacks the common selected-file denominator.")
    git = _partition(measured, {key: "rq1_pair_" + key for key in PAIR_TIMINGS}, "Assertion Git pair timing")
    file_timing = _partition(measured, {key: "rq1_file_" + key for key in FILE_TIMINGS},
                             "Assertion Git file timing", denominator=selected)
    if git is not None:
        # A Single file supplies one verified pair, a Multiple file >=2,
        # and Review required may itself contain a verified pair. Counts of
        # files are not a substitute for the actual number of measured edges.
        n = sum(git.values())
        minimum = matching["single"] + 2 * matching["multiple"]
        if n < minimum or not matching["multiple"] and n > matching["single"] + matching["review"]:
            raise ValueError("Assertion pair total contradicts the measured matching categories.")
    return _method("assertion", basis, matching, git, file_timing, measured.get("rq1_pr_timing"), selected)


def _baseline(row, selected):
    measured = row.get("rq1_name_baseline")
    if measured is None:
        return None
    if (not isinstance(measured, dict) or type(measured.get("schemaVersion")) is not int or
            measured["schemaVersion"] not in (1, 2) or selected is None or _count(measured, "selected") != selected):
        raise ValueError("Baseline matching has an inconsistent policy or selected-file cohort.")
    matching = _partition(measured, BASELINE_MATCH, "Baseline matching", denominator=selected)
    if matching is None:
        raise ValueError("Missing measured Baseline matching partition.")
    git = _partition(measured, PAIR_TIMINGS, "Baseline Git pair timing", denominator=matching["linked"])
    supplemental = _optional_partition(measured, "pr", PR_OUTCOMES, "Baseline Same-pair PR outcomes",
                                       denominator=git["same"] if git is not None else None)
    if supplemental is not None and git is None:
        raise ValueError("Baseline PR outcomes lack the Git Same-pair denominator.")
    method = _method("baseline", "snapshot", matching, git, _baseline_file_counts(git, selected),
                     measured.get("pr_timing"), selected, supplemental=supplemental,
                     baseline_version=measured["schemaVersion"])
    # Baseline links at most one module per selected file; its measured link
    # count therefore remains a known pair total even if timing is unavailable.
    method["pair_total"] = matching["linked"]
    method["rule_yield"] = _optional_partition(measured, "rule_counts", _BASELINE_RULES[measured["schemaVersion"]],
                                                "Baseline rule yield", denominator=matching["linked"])
    return method


def flow_metrics_from_summary(rows):
    """Project typed same-run summary rows into validated aggregate flow metrics.

    Input rows must be actual typed observations rather than CSV strings. When
    historical archives lack a detector or temporal split, that partition is
    unavailable; no zero counts or PR-adjusted results are fabricated.
    """
    result = []
    seen = set()
    pins = {}
    eligible = {}
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("Flow metrics require typed summary rows.")
        repo, sha, mode = row.get("repo"), row.get("sha"), row.get("mode")
        if (not isinstance(repo, str) or not repo or not isinstance(sha, str) or
                not re.fullmatch(r"[0-9a-fA-F]{40}|[0-9a-fA-F]{64}", sha) or mode not in _MODES or
                (repo, mode) in seen or repo in pins and pins[repo] != sha):
            raise ValueError("Missing, duplicate or inconsistent flow repository/mode pin.")
        seen.add((repo, mode))
        pins[repo] = sha
        discovery = _discovery(row)
        total = discovery["eligible_total"]
        if total is not None:
            if repo in eligible and eligible[repo] != total:
                raise ValueError("Flow modes disagree on their eligible source-file inventory.")
            eligible[repo] = total
        selected = discovery["selected"]
        basis = row.get("rq1_target_basis") or "snapshot"  # legacy snapshot summary convention
        if basis not in ("origin", "snapshot"):
            raise ValueError("Invalid Assertion observation basis.")
        methods = []
        primary = _assertion(row, selected, basis)
        if primary is not None:
            methods.append(primary)
        snapshot = row.get("rq1_snapshot_baseline")
        if snapshot is not None:
            if (not isinstance(snapshot, dict) or basis != "origin" or
                    snapshot.get("rq1_target_basis") not in (None, "snapshot") or primary is None):
                raise ValueError("Snapshot flow comparator is inconsistent with the primary observation basis.")
            comparator = _assertion(snapshot, selected, "snapshot")
            if comparator is not None:
                methods.append(comparator)
        for measured in (row, snapshot or {}):
            hybrid = measured.get("rq1_vic_hybrid")
            if hybrid is not None:
                projected = _assertion(hybrid, hybrid["rq1_selected"], hybrid["rq1_target_basis"])
                if projected is None:
                    raise ValueError("Missing hybrid measurements.")
                projected.update(method="hybrid", pr_source="vic-heuristic" if hybrid.get("rq1_pr_timing") else None,
                                 history_status=hybrid["vicHistoryStatus"])
                if hybrid.get("schemaVersion")==2:
                    projected.update(selected=hybrid["rq1_selected"],union_discovery=hybrid["discovery"],
                        pair_sources=hybrid["pair_sources"],git_decisions=hybrid["git_decisions"],
                        pr_decisions=hybrid.get("pr_decisions"),pr_source="hybrid-union" if hybrid.get("rq1_pr_timing") else None,
                        transitions=(hybrid.get("rq1_pr_timing") or {}).get("transitions"))
                methods.append(projected)
        baseline = _baseline(row, selected)
        if baseline is not None:
            methods.append(baseline)
        record={"repo": repo, "sha": sha, "mode": mode, "discovery": discovery, "methods": methods}
        original=row.get("rq1_vic_original")
        if original is not None:
            from COMMON.vic_original_contract import validate_summary
            validate_summary(original)
            independent=_baseline({"rq1_name_baseline":{**original,"schemaVersion":2}},original["selected"])
            independent.update(method="vic_original",baseline_schema_version=None,pr_source="vic-heuristic" if original.get("pr_timing") else None,
                               history_status=original["historyStatus"])
            record["vic_original"]={"discovery":original["discovery"],"selected":original["selected"],"method":independent,"scopeKind":original["scopeKind"]}
        result.append(record)
    # Canonical ordering is independent of input traversal or JSON key order.
    result.sort(key=lambda row: (row["repo"], _MODES.index(row["mode"])))
    return {"schemaVersion": SCHEMA_VERSION, "rows": result}


def write_flow_metrics(rows, path):
    """Atomically write and return this run's native flow metrics payload."""
    payload = flow_metrics_from_summary(rows)
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                prefix=f".{path.name}.", suffix=".tmp", delete=False) as stream:
            temporary = Path(stream.name)
            json.dump(payload, stream, indent=2, ensure_ascii=True, allow_nan=False, sort_keys=True)
            stream.write("\n")
        temporary.replace(path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    return payload
