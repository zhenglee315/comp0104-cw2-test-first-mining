"""Write a test-candidate ledger from existing, pinned discovery results."""
from __future__ import annotations

import csv
import json
from pathlib import Path
from tempfile import NamedTemporaryFile

from COMMON.research_scope import research_rule_for
from COMMON.tools_match import MatchTreeSitter


DISCOVERY_FIELDS = (
    "source_run_id", "repo", "snapshot_sha", "mode", "test_path", "language",
    "scan_status", "candidate_in_mode", "rq1_selected", "evidence_mode",
    "discovery_source", "filename_pattern_match", "detected_test_function_count",
    "detected_test_functions", "pytest_item_scope", "excluded_pytest_methods",
    "research_exclusion_path", "research_exclusion_reason",
    "selection_exclusion_reason", "scan_exclusion_path", "scan_exclusion_reason",
    "scan_exclusion_source", "scan_exclusion_rules",
)


def discovery_modes(active, comparison):
    """Yield the exact repository/mode runs represented in the summary CSV."""
    for repo, mode_results in comparison.items():
        modes = dict(mode_results)
        if not any(result is active[repo] for result in modes.values()):
            modes["active"] = active[repo]
        for mode, result in modes.items():
            yield repo, mode, result, mode_results["included"]


def _scan_exclusion_rules(path, result):
    rules = []
    for entry in (result.exclusion_report or {}).get("folders", []):
        excluded_path = entry["folder"]
        kind = entry.get("kind", "folder")
        applies = (path == excluded_path if kind == "file"
                   else path.startswith(excluded_path + "/"))
        if not applies:
            continue
        rule = {"path": excluded_path, "kind": kind, "reason": entry["reason"],
                "source": entry["source"]}
        if entry.get("also_supported_by"):
            rule["also_supported_by"] = entry["also_supported_by"]
        rules.append(rule)
    return rules


def discovery_rows(repo, mode, result, included, selected, *, source_run_id=""):
    """List included-cohort candidates even when excluded in the chosen mode.

    Only measured candidates in that mode count towards its candidate and
    selected denominators. Evidence for an absent mode candidate belongs to the
    included cohort. The original-run CSV is produced before allocation of the
    archive ID, so its source_run_id is deliberately blank: the verified
    containing archive supplies this identity, not a guessed next version.
    """
    candidates = {record["path"]: record for record in included.records
                  if MatchTreeSitter.discovery_source(record)}
    records = {record["path"]: record for record in result.records}
    current_candidates = {path for path, record in records.items()
                          if MatchTreeSitter.discovery_source(record)}
    if not current_candidates <= candidates.keys():
        raise ValueError(f"Mode {repo}/{mode} introduces candidates beyond the included cohort.")
    if not set(selected) <= current_candidates:
        raise ValueError(f"Mode {repo}/{mode} selects paths outside its discovery cohort.")
    for path, included_record in sorted(candidates.items()):
        record = records.get(path)
        candidate = path in current_candidates
        evidence = record if candidate else included_record
        research = research_rule_for(path, result.research_exclusions) if candidate else None
        chosen = path in selected
        scan_rules = _scan_exclusion_rules(path, result) if record is None else []
        if chosen:
            exclusion_reason = ""
        elif record is None:
            exclusion_reason = "scan_scope"
        elif not candidate:
            exclusion_reason = "not_detected"
        elif research:
            exclusion_reason = "research_scope"
        else:
            exclusion_reason = "pytest_non_unit"
        # For a candidate removed completely by the observed pytest policy,
        # record the actual non-unit method names too, not merely the count.
        excluded_items = (sorted(selected[path]) if chosen else
                          sorted(name for name, status in record.get("pytest_items", {}).items()
                                 if status == "non_unit") if exclusion_reason == "pytest_non_unit" else None)
        yield {
            "source_run_id": source_run_id, "repo": repo, "snapshot_sha": result.revision,
            "mode": mode, "test_path": path, "language": evidence["language"],
            "scan_status": "test_candidates" if candidate else
            "excluded_from_scan" if record is None else MatchTreeSitter._file_status(record),
            "candidate_in_mode": candidate, "rq1_selected": chosen,
            "evidence_mode": mode if candidate else "included",
            "discovery_source": MatchTreeSitter.discovery_source(evidence),
            "filename_pattern_match": bool(evidence.get("pattern_match")),
            "detected_test_function_count": len(evidence["test_functions"]),
            "detected_test_functions": json.dumps(evidence["test_functions"], ensure_ascii=False),
            "pytest_item_scope": json.dumps(record.get("pytest_items"), ensure_ascii=False, sort_keys=True)
            if candidate else "",
            "excluded_pytest_methods": json.dumps(excluded_items, ensure_ascii=False)
            if excluded_items is not None else "",
            "research_exclusion_path": research["path"] if research else "",
            "research_exclusion_reason": research["reason"] if research else "",
            "selection_exclusion_reason": exclusion_reason,
            "scan_exclusion_path": " | ".join(rule["path"] for rule in scan_rules),
            "scan_exclusion_reason": " | ".join(rule["reason"] for rule in scan_rules),
            "scan_exclusion_source": " | ".join(rule["source"] for rule in scan_rules),
            "scan_exclusion_rules": json.dumps(scan_rules, ensure_ascii=False, sort_keys=True),
        }


def write_discovery_rows(path, rows):
    """Atomically write a UTF-8 CSV with an Excel-compatible BOM."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with NamedTemporaryFile(mode="w", encoding="utf-8-sig", newline="", dir=path.parent,
                                prefix=f".{path.name}.", suffix=".tmp", delete=False) as stream:
            temporary = Path(stream.name)
            writer = csv.DictWriter(stream, fieldnames=DISCOVERY_FIELDS)
            writer.writeheader()
            writer.writerows(rows)
        temporary.replace(path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    return path


def write_test_files_csv(active, comparison, output_path, *, select_paths):
    """Serialize cached discovery and the precise existing selection function."""
    rows = (
        row
        for repo, mode, result, included in discovery_modes(active, comparison)
        for row in discovery_rows(repo, mode, result, included, select_paths(result))
    )
    path = write_discovery_rows(output_path, rows)
    print(f"[RepositoryAnalysis] Test-file discovery CSV exported: {path}", flush=True)
    return path
