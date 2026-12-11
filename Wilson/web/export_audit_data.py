"""Build private, lazy-loaded audit data from verified saved run artifacts.

Nothing here scans a repository or runs matching. Historical discovery recovery
is accepted only with a verified replay ledger, identical pinned scope inputs,
explicit recorded scope changes, and reconciliation against the saved summary
(and original selected paths where present). Derived data never becomes part of
an immutable archive or the public site package.
"""
from __future__ import annotations

import csv
import hashlib
import json
import re
from collections import Counter, defaultdict
from pathlib import Path
from tempfile import NamedTemporaryFile

# Increment when validation or serialized audit schema changes.
AUDIT_SCHEMA = 6
AUDIT_KEYS = {"auditSource", "auditAvailability", "auditProvenance", "auditLocalOnly"}
_RUN_ID = re.compile(r"\d{4}_\d{2}_\d{2}_v\d{3,}")
_MATCH_FIELDS = {
    "Matched": "rq1_matched", "Multiple modules": "rq1_multiple_modules",
    "Ambiguous": "rq1_ambiguous", "Unmatched": "rq1_unmatched",
    "Review required": "rq1_review_required",
}
_MATCH_LABELS = {"Matched": "Single", "Multiple modules": "Multiple", "Ambiguous": "Ambiguous",
                 "Unmatched": "Unmatched", "Review required": "Review required"}
_FILE_TIMINGS = ("before", "same", "after", "unclear", "mixed", "unresolved")
_PAIR_TIMINGS = ("before", "same", "after", "unclear", "history_unresolved")
NA = "N/A"
_PAIR_NESTED = {
    "module_paths", "candidate_paths", "evidence", "module_results",
    "snapshot_module_paths", "snapshot_module_results", "subsequent_target_evidence", "name_baseline", "vic_hybrid",
}
_DISCOVERY_REQUIRED = {
    "source_run_id", "repo", "snapshot_sha", "mode", "test_path", "language",
    "scan_status", "candidate_in_mode", "rq1_selected", "evidence_mode",
    "discovery_source", "filename_pattern_match", "detected_test_function_count",
    "detected_test_functions", "pytest_item_scope", "excluded_pytest_methods",
}
_DISCOVERY_NESTED = {"detected_test_functions", "pytest_item_scope", "excluded_pytest_methods", "scan_exclusion_rules"}
_DETECTOR_FIELDS = {"both": "both_detectors", "tree_sitter": "tree_sitter_only", "pattern": "pattern_only"}


def _file(path):
    path = Path(path)
    if not path.is_file() or path.resolve() != path:
        raise ValueError(f"Missing or symlinked local audit input: {path.name}")
    return path


def _digest(path):
    checksum = hashlib.sha256()
    with _file(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            checksum.update(chunk)
    return checksum.hexdigest()


def _unique(items):
    result = {}
    for key, value in items:
        if key in result:
            raise ValueError("Duplicate JSON key.")
        result[key] = value
    return result


def _invalid_constant(value):
    raise ValueError(f"Invalid JSON constant: {value}")


def _loads(value):
    return json.loads(value, object_pairs_hook=_unique, parse_constant=_invalid_constant)


def _json(path):
    return _loads(_file(path).read_text(encoding="utf-8"))


def _csv_rows(path):
    with _file(path).open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream, strict=True)
        fields = reader.fieldnames
        if not fields or len(fields) != len(set(fields)):
            raise ValueError("Missing or duplicate CSV fields.")
        for row in reader:
            if None in row or any(value is None for value in row.values()):
                raise ValueError("Malformed or truncated CSV row.")
            yield row


def _bool(value):
    if value.lower() not in {"true", "false"}:
        raise ValueError("Invalid CSV boolean.")
    return value.lower() == "true"


def _path(value):
    if not isinstance(value, str) or not value or "\\" in value or "\0" in value or any(
            part in {"", ".", ".."} for part in value.split("/")):
        raise ValueError("Invalid repository-relative audit path.")
    return value


def _pairs_csv(path):
    rows = []
    for raw in _csv_rows(path):
        row = {}
        for key, value in raw.items():
            if not value:
                row[key] = None
            elif key in _PAIR_NESTED:
                row[key] = _loads(value)
            elif key == "target_evidence_complete":
                row[key] = _bool(value)
            else:
                row[key] = value
        rows.append(row)
    return rows


def _discovery_csv(path, run_id):
    rows = []
    for raw in _csv_rows(path):
        if not _DISCOVERY_REQUIRED <= raw.keys():
            raise ValueError("Missing discovery ledger fields.")
        if raw["source_run_id"] not in ("", run_id):
            raise ValueError("Discovery ledger belongs to another run.")
        row = dict(raw)
        row["source_run_id"] = run_id
        for key in ("candidate_in_mode", "rq1_selected", "filename_pattern_match"):
            row[key] = _bool(row[key])
        value = row["detected_test_function_count"]
        if not value.isdecimal():
            raise ValueError("Invalid detected function count.")
        row["detected_test_function_count"] = int(value)
        for key in _DISCOVERY_NESTED & row.keys():
            row[key] = _loads(row[key]) if row[key] else None
        if (not isinstance(row["detected_test_functions"], list)
                or len(row["detected_test_functions"]) != row["detected_test_function_count"]):
            raise ValueError("Detected function count disagrees with the candidate row.")
        rows.append(row)
    return rows


def _summary_groups(dataset):
    return {(row["repo"], row["mode"]): row for row in dataset["rows"]}


def _group_rows(rows, dataset):
    groups = defaultdict(list)
    keys = set()
    summary = _summary_groups(dataset)
    for row in rows:
        key = row.get("repo"), row.get("mode")
        path = _path(row.get("test_path"))
        if (key not in summary or row.get("snapshot_sha") != summary[key]["sha"]
                or (*key, path) in keys):
            raise ValueError("Duplicate audit path or audit row outside the saved cohort.")
        keys.add((*key, path))
        groups[key].append(row)
    return {key: groups[key] for key in summary}


def _edge_timing(value):
    label = str(value).lower().replace(" ", "_")
    if label not in _PAIR_TIMINGS:
        raise ValueError("Missing or invalid recorded pair timing.")
    return label


def _pr_observation(edge, expected):
    """Check the supplemental evidence and preserve the immutable Git ordering."""
    if not expected["pr"]:
        if edge.get("pr_adjusted_timing") not in (None, NA, ""):
            raise ValueError("Unmeasured PR-adjusted pair timing.")
        return None
    git = _edge_timing(edge.get("timing"))
    adjusted = _edge_timing(edge.get("pr_adjusted_timing"))
    pr = edge.get("pr")
    paths = {key: _path(edge[key]) if edge.get(key) not in (None, NA, "") else None
             for key in ("test_origin_path", "module_origin_path")}
    # The native CSV exposes the historical rename-resolved paths separately
    # from the snapshot pair identity; compare them with the timing ledger.
    if git != "same":
        if pr is not None or adjusted != git:
            raise ValueError("PR refinement cannot modify non-Same Git evidence.")
        return adjusted, None, json.dumps(paths, sort_keys=True, separators=(",", ":"))
    if not isinstance(pr, dict):
        raise ValueError("Missing same-pair PR evidence.")
    timing = pr.get("timing")
    status = pr.get("status")
    if timing not in {"before", "same", "after", "unclear", "unavailable"}:
        raise ValueError("Invalid same-pair PR outcome.")
    if expected.get("hybrid"):
        if (pr.get("verification") != "vic_pr_number" or not isinstance(pr.get("reason"), str)
                or not pr["reason"] or status not in {"vic_pr_order", "no_pr", "transplant", "no_ref_or_history", "not_found"}
                or adjusted != (timing if timing in ("before", "after") else "same")
                or pr.get("squash") != edge.get("test_add_commit") or pr.get("squash") != edge.get("module_add_commit")):
            raise ValueError("Invalid Vic hybrid PR evidence.")
        if timing != "unavailable":
            if (status != "vic_pr_order" or type(pr.get("number")) is not int or pr["number"] <= 0
                    or type(pr.get("commit_count")) is not int or pr["commit_count"] < 1
                    or not all(paths.values()) or any(not isinstance(pr.get(key), str)
                         or not re.fullmatch(r"[0-9a-fA-F]{40}|[0-9a-fA-F]{64}", pr[key])
                         for key in ("head", "squash_parent", "squash", "test_add_commit", "module_add_commit"))
                    or ((timing == "same") != (pr["test_add_commit"] == pr["module_add_commit"]))):
                raise ValueError("Missing Vic PR-number ancestry evidence.")
        elif status == "vic_pr_order":
            raise ValueError("Unavailable hybrid PR order cannot be classified.")
        return adjusted, timing, json.dumps({**paths, "pr": pr}, sort_keys=True, separators=(",", ":"))
    if (not isinstance(pr.get("reason"), str) or not pr["reason"] or status not in
            {"verified", "no_pr", "no_ref", "ambiguous_ref", "tree_mismatch", "ancestry_mismatch",
             "origin_unverified", "git_error"}):
        raise ValueError("Missing or invalid PR status or reason.")
    # Optional proof provenance: older observations only recorded the original
    # pair commits, head and base. Current evidence distinguishes a mainline
    # squash parent from the actual base when exact net deltas were compared.
    parent, verification = pr.get("squash_parent"), pr.get("verification")
    def is_sha(value):
        return isinstance(value, str) and bool(re.fullmatch(r"[0-9a-fA-F]{40}|[0-9a-fA-F]{64}", value))
    if parent not in (None, "") and not is_sha(parent):
        raise ValueError("Invalid PR squash parent SHA.")
    if verification not in (None, ""):
        if (verification not in {"identical_tree", "exact_delta"} or
                not all(is_sha(pr.get(key)) for key in ("squash_parent", "base", "head", "squash")) or
                type(pr.get("commit_count")) is not int or pr["commit_count"] < 1 or
                status not in {"verified", "origin_unverified", "git_error"}):
            raise ValueError("Invalid recorded PR equivalence verification.")
        if (verification == "identical_tree") != (pr["base"] == parent):
            raise ValueError("PR equivalence mode contradicts its actual base and squash parent.")
    elif parent and status == "verified":
        raise ValueError("Verified PR evidence with a recorded squash parent lacks an equivalence mode.")
    if adjusted != (timing if timing in ("before", "after") else "same"):
        raise ValueError("PR-adjusted order does not agree with verified same-pair outcome.")
    if timing != "unavailable":
        if (status != "verified" or not all(paths.values()) or type(pr.get("number")) is not int or pr["number"] <= 0 or
                type(pr.get("commit_count")) is not int or pr["commit_count"] < 1 or
                any(not isinstance(pr.get(key), str) or not re.fullmatch(r"[0-9a-fA-F]{40}|[0-9a-fA-F]{64}", pr[key])
                    for key in ("head", "base", "squash", "test_add_commit", "module_add_commit"))):
            raise ValueError("Missing verified PR evidence commits.")
        same_sha = pr["test_add_commit"] == pr["module_add_commit"]
        if (timing == "same") != same_sha or (not same_sha and pr["commit_count"] < 2):
            raise ValueError("PR introduction SHA equality contradicts its timing.")
    elif status == "verified":
        raise ValueError("Unavailable PR evidence cannot be verified.")
    if pr.get("squash") and (pr["squash"] != edge.get("test_add_commit") or
                             pr["squash"] != edge.get("module_add_commit")):
        raise ValueError("PR squash disagrees with original Same commits.")
    return adjusted, timing, json.dumps({**paths, "pr": pr}, sort_keys=True, separators=(",", ":"))


def _check_pr_partitions(pr, files, pairs, outcomes):
    for actual, expected in ((files, pr["file_counts"]), (pairs, pr["pair_counts"]),
                             (outcomes, pr["same_pair_outcomes"])):
        if any(actual[key] != count for key, count in expected.items()):
            raise ValueError("Native PR timing counts differ from recorded summary.")


def _adjusted_file_timing(value, pr):
    if not pr:
        if value not in (None, "N/A", ""):
            raise ValueError("Unmeasured PR-adjusted file timing in pair ledger.")
        return None
    if not isinstance(value, str) or value.lower() not in _FILE_TIMINGS:
        raise ValueError("Missing or invalid PR-adjusted file timing in pair ledger.")
    return value.lower()


def _match_counts(rows, summary, *, snapshot=False):
    prefix = "snapshot_" if snapshot else ""
    statuses = Counter(row.get(prefix + "match_status") for row in rows)
    if set(statuses) - _MATCH_FIELDS.keys():
        raise ValueError("Unrecorded assertion match status.")
    for label, field in _MATCH_FIELDS.items():
        if summary.get(field) != statuses[label]:
            raise ValueError(f"Assertion match counts differ from summary: {field}")
    timing = Counter(str(row.get(prefix + "file_timing")).lower() for row in rows)
    if set(timing) - set(_FILE_TIMINGS):
        raise ValueError("Unrecorded assertion file timing.")
    for label in _FILE_TIMINGS:
        if summary.get("rq1_file_" + label) != timing[label]:
            raise ValueError("Assertion file timing differs from summary.")
    breakdown = summary.get("rq1_timing_by_match")
    if breakdown is not None:
        by_status = Counter((_MATCH_LABELS[row[prefix + "match_status"]],
                             row[prefix + "file_timing"].title()) for row in rows)
        if any(by_status[status, label] != value for status, timings in breakdown.items()
               for label, value in timings.items()):
            raise ValueError("Assertion timing-by-status counts differ from summary.")
    pair_counts = Counter()
    pr = summary.get("rq1_pr_timing")
    pr_files, pr_pairs, outcomes = Counter(), Counter(), Counter()
    for row in rows:
        file_timing = _adjusted_file_timing(row.get(prefix + "pr_adjusted_file_timing"), pr)
        if pr:
            pr_files[file_timing] += 1
        modules = row.get(prefix + "module_results")
        if not isinstance(modules, list):
            raise ValueError("Missing assertion pair observations.")
        paths = [_path(module.get("module_path")) for module in modules]
        if len(paths) != len(set(paths)) or set(paths) != set(row.get(prefix + "module_paths") or []):
            raise ValueError("Inconsistent assertion module paths.")
        for module in modules:
            label = str(module.get("timing")).lower().replace(" ", "_")
            if label not in _PAIR_TIMINGS:
                raise ValueError("Unrecorded assertion pair timing.")
            pair_counts[label] += 1
            observation = _pr_observation(module, {"pr": pr, "hybrid": summary.get("timingPolicy") == "wilson-pairing-vic-timing-v1"})
            if observation:
                adjusted, outcome, _ = observation
                pr_pairs[adjusted] += 1
                if outcome is not None:
                    outcomes[outcome] += 1
    if pr:
        _check_pr_partitions(pr, pr_files, pr_pairs, outcomes)
    for label in _PAIR_TIMINGS:
        if summary.get("rq1_pair_" + label) != pair_counts[label]:
            raise ValueError("Assertion pair timing differs from summary.")


def _baseline_v2_evidence(link):
    """Preserve and validate the recorded code-fallback evidence, not a replay."""
    required = {"imports_module", "candidates", "former_name_status", "former_name_rule",
                "former_name_reason", "former_name_candidates", "excluded_helper_paths", "parse_has_error"}
    if not required <= link.keys():
        raise ValueError("Missing schema-2 Baseline code evidence.")
    for flag in ("imports_module", "parse_has_error"):
        if link[flag] is not None and type(link[flag]) is not bool:
            raise ValueError("Invalid Baseline code evidence flag.")
    if (link["former_name_status"] not in {"linked", "ambiguous", "unmatched", "unsupported"}
            or link["former_name_rule"] not in {None, "same_name", "test_init", "name_as_path", "drop_last_word"}
            or not isinstance(link["former_name_reason"], str)):
        raise ValueError("Invalid former name-link decision.")
    for field in ("former_name_candidates", "excluded_helper_paths"):
        paths = link[field]
        if not isinstance(paths, list):
            raise ValueError("Missing Baseline code evidence paths.")
        if len({_path(path) for path in paths}) != len(paths):
            raise ValueError("Duplicate Baseline code evidence paths.")
    candidates = link["candidates"]
    if not isinstance(candidates, list):
        raise ValueError("Missing Baseline code candidates.")
    paths = set()
    for item in candidates:
        if not isinstance(item, dict):
            raise ValueError("Invalid Baseline code candidate.")
        path = _path(item.get("module_path"))
        score, calls = item.get("name_similarity"), item.get("calls")
        if (path in paths or type(calls) is not int or calls < 0
                or type(score) not in {int, float} or not 0 <= score <= 1):
            raise ValueError("Invalid Baseline code candidate counts.")
        paths.add(path)
    if link.get("link_status") == "linked" and link.get("link_rule") == "similar_name":
        if link["former_name_status"] not in {"ambiguous", "unmatched"} or link.get("module_path") not in paths:
            raise ValueError("Baseline code fallback differs from saved candidate evidence.")


def _baseline_counts(rows, summary):
    expected = summary.get("rq1_name_baseline")
    if not isinstance(expected, dict):
        raise ValueError("Baseline counts were not recorded.")
    links = [row.get("name_baseline") for row in rows]
    if not all(isinstance(link, dict) for link in links):
        raise ValueError("Missing Baseline observation.")
    statuses = Counter(link.get("link_status") for link in links)
    labels = ("linked", "ambiguous", "unmatched", "unsupported")
    if set(statuses) - set(labels) or any(expected.get(label) != statuses[label] for label in labels):
        raise ValueError("Baseline match counts differ from summary.")
    timing, rules, pr = Counter(), Counter(), Counter()
    pr_measurement = expected.get("pr_timing")
    pr_files, pr_pairs, outcomes = Counter(), Counter(), Counter()
    for link in links:
        file_timing = _adjusted_file_timing(link.get("pr_adjusted_file_timing"), pr_measurement)
        if pr_measurement:
            pr_files[file_timing] += 1
        if expected.get("schemaVersion") == 2:
            _baseline_v2_evidence(link)
        if link["link_status"] == "linked":
            _path(link.get("module_path"))
            label = str(link.get("timing")).lower().replace(" ", "_")
            if label not in _PAIR_TIMINGS:
                raise ValueError("Unrecorded Baseline pair timing.")
            timing[label] += 1
            observation = _pr_observation(link, {"pr": pr_measurement})
            if observation:
                adjusted, outcome, _ = observation
                pr_pairs[adjusted] += 1
                if outcome is not None:
                    outcomes[outcome] += 1
            rules[link.get("link_rule")] += 1
            if label == "same":
                pr[link.get("pr", {}).get("timing", "unavailable")] += 1
        elif link.get("module_path") is not None or link.get("timing") is not None:
            raise ValueError("Unlinked Baseline test has a purported module/timing.")
    if pr_measurement:
        _check_pr_partitions(pr_measurement, pr_files, pr_pairs, outcomes)
    if any(expected.get(label) != timing[label] for label in _PAIR_TIMINGS):
        raise ValueError("Baseline pair timing differs from summary.")
    for field, counts in (("rule_counts", rules), ("pr", pr)):
        expected_counts = expected.get(field)
        if (not isinstance(expected_counts, dict) or set(counts) - expected_counts.keys()
                or any(counts[key] != value for key, value in expected_counts.items())):
            raise ValueError(f"Baseline {field} differs from summary.")


def _validate_pairs(pairs, dataset):
    methods = set(dataset["completedMethods"])
    groups = _group_rows(pairs, dataset)
    for key, summary in _summary_groups(dataset).items():
        rows = groups[key]
        if summary.get("rq1_selected") != len(rows):
            raise ValueError("Pair ledger does not match the selected-file denominator.")
        if "assertion" in methods:
            _match_counts(rows, summary)
            if summary.get("rq1_snapshot_baseline") is not None:
                _match_counts(rows, summary["rq1_snapshot_baseline"], snapshot=True)
        if "baseline" in methods:
            _baseline_counts(rows, summary)
        if "hybrid" in methods:
            for measured in (summary, summary.get("rq1_snapshot_baseline") or {}):
                hybrid = measured.get("rq1_vic_hybrid")
                if hybrid is None or hybrid.get("schemaVersion")==2:
                    continue
                basis = hybrid["rq1_target_basis"]
                prefix = "snapshot_" if basis == "snapshot" and summary["rq1_target_basis"] == "origin" else ""
                projected = []
                for row in rows:
                    saved = (row.get("vic_hybrid") or {}).get(basis)
                    if (not isinstance(saved, dict) or saved.get("match_status") != row.get(prefix + "match_status")
                            or [e.get("module_path") for e in saved.get("module_results", [])] != row.get(prefix + "module_paths")):
                        raise ValueError("Hybrid changed the verified pairing cohort.")
                    projected.append({**saved, "module_paths": row[prefix + "module_paths"]})
                _match_counts(projected, hybrid)

    return {(row["repo"], row["mode"], row["test_path"]) for row in pairs}


def _validate_discovery(rows, dataset, selected=None):
    groups = _group_rows(rows, dataset)
    selected_keys = set()
    summary = _summary_groups(dataset)
    for key, saved in summary.items():
        mode, repo = key[1], key[0]
        records = groups[key]
        included = groups.get((repo, "included"), [])
        if set(row["test_path"] for row in records) != set(row["test_path"] for row in included):
            raise ValueError("Discovery ledger omits included-cohort paths.")
        candidates = []
        selected_count = 0
        for row in records:
            if row["candidate_in_mode"]:
                if row["scan_status"] != "test_candidates" or row["evidence_mode"] != mode:
                    raise ValueError("Invalid in-mode candidate evidence.")
                candidates.append(row)
            elif row["rq1_selected"] or row["evidence_mode"] != "included":
                raise ValueError("Out-of-mode candidate treated as selected.")
            if row["rq1_selected"]:
                selected_keys.add((*key, row["test_path"]))
                selected_count += 1
        if (len(candidates) != saved["test_candidates"]
                or selected_count != saved.get("rq1_selected")
                or sum(row["detected_test_function_count"] for row in candidates) != saved["test_functions"]):
            raise ValueError("Discovery counts differ from the saved summary.")
        if mode == "included" and len(candidates) != len(records):
            raise ValueError("The included ledger contains non-candidates.")
        detectors = Counter(row["discovery_source"] for row in candidates)
        if set(detectors) - _DETECTOR_FIELDS.keys():
            raise ValueError("Unknown discovery source.")
        if any(saved.get(field) is not None and detectors[key] != saved[field]
               for key, field in _DETECTOR_FIELDS.items()):
            raise ValueError("Discovery detector partitions differ from the saved summary.")
        if saved.get("research_scope_rules") is not None:
            counts = Counter(row.get("research_exclusion_path") for row in candidates
                             if row.get("research_exclusion_path") and not row["rq1_selected"])
            expected = {rule["path"]: rule["excluded_files"] for rule in saved["research_scope_rules"]}
            if set(counts) - expected.keys() or any(counts[path] != count for path,count in expected.items()):
                raise ValueError("Research rule counts differ from the saved summary.")
    if selected is not None and selected_keys != selected:
        raise ValueError("Discovery selection does not match the original pair ledger paths.")
    return selected_keys


def _derived_inputs(wilson, dataset):
    root = wilson / "results/derived" / dataset["runId"]
    ledger = root / "test_files.csv"
    proof = root / "test_files_provenance.json"
    if not (ledger.is_file() and proof.is_file()):
        return None
    doc = _json(proof)
    if (doc.get("kind") != "derived-discovery-replay" or doc.get("sourceRunId") != dataset["runId"]
            or doc.get("sourceRunCompletedAt") != dataset["completedAt"]
            or doc.get("repositories") != dataset["repositories"] or doc.get("languages") != dataset["languages"]
            or doc.get("sourceSummary") != dataset.get("summarySource")
            or doc.get("sourceManifest") != dataset["manifestSource"]
            or doc.get("sourceSummarySha256") != _digest(wilson / dataset["summarySource"])
            or doc.get("sourceManifestSha256") != _digest(wilson / dataset["manifestSource"])
            or doc.get("csvSha256") != _digest(ledger)):
        raise ValueError("Derived discovery replay does not match the archived source.")
    if doc.get("automaticScopePolicy") != dataset.get("automaticScopePolicy"):
        raise ValueError("Derived replay policy does not match the archive.")
    if doc.get("researchExclusions") != dataset.get("researchExclusions"):
        raise ValueError("Derived replay research settings differ from archive.")
    counts = doc.get("verifiedCounts")
    saved = _summary_groups(dataset)
    if (not isinstance(counts, list) or len(counts) != len(saved)
            or not all(isinstance(row,dict) for row in counts)
            or {(row.get("repo"),row.get("mode")) for row in counts} != set(saved)
            or any(not {"repo","mode","sha","test_candidates","rq1_selected","total","test_functions"} <= row.keys()
                   or (row.get("repo"),row.get("mode")) not in saved
                   or any(saved[(row["repo"],row["mode"])].get(key) != value for key,value in row.items())
                   for row in counts)):
        raise ValueError("Derived replay verified counts differ from saved summary.")
    return ledger, proof, doc


def _read_derived(wilson, dataset):
    inputs = _derived_inputs(wilson, dataset)
    if inputs is None:
        return None
    path, _, doc = inputs
    rows = _discovery_csv(path, dataset["runId"])
    if len(rows) != doc["rowCount"]:
        raise ValueError("Derived replay ledger row count differs from provenance.")
    _validate_discovery(rows, dataset)
    return rows


def _recover_discovery(wilson, old, current, selected):
    """Only transfer verified discovery paths at identical pins and settings."""
    if current.get("automaticScopePolicy") != "airflow-breeze-v1" or old.get("automaticScopePolicy") is not None:
        raise ValueError("Historical discovery recovery has no supported scope derivation.")
    if selected is None:
        raise ValueError("Recovery requires original selected-file paths.")
    oldmeta = _json(wilson / old["manifestSource"])["metadata"]
    newmeta = _json(wilson / current["manifestSource"])["metadata"]
    oldr = {row["repo"]: row for row in oldmeta["repositories"]}
    newr = {row["repo"]: row for row in newmeta["repositories"]}
    if any(oldr.get(name) != value for name, value in newr.items()):
        raise ValueError("Recovery requires the identical pinned repository and detector settings.")
    for key in ("languages", "activeExcludeFolders", "manualExcludeFolders", "manualConfigured", "researchExclusions"):
        a, b = oldmeta.get(key), newmeta.get(key)
        if isinstance(a, dict) and isinstance(b, dict):
            if any(a.get(repo) != b.get(repo) for repo in newr):
                raise ValueError(f"Recovery scope differs in {key}.")
        elif a != b:
            raise ValueError(f"Recovery scope differs in {key}.")
    old_groups, new_groups = _summary_groups(old), _summary_groups(current)
    changed_rules = {}
    for key, row in new_groups.items():
        prior = old_groups.get(key)
        if not prior:
            raise ValueError("Recovery changed repository/mode.")
        before = prior["scope_rules"]; after = row["scope_rules"]
        if any(rule not in after for rule in before):
            raise ValueError("Previously recorded scope rules were removed.")
        added = [rule for rule in after if rule not in before]
        if added:
            if key != ("apache-airflow", "automatic"):
                raise ValueError("Unsupported historical scope change.")
            if any(rule.get("kind") != "folder" or not rule.get("reason","").startswith("Breeze INTEGRATION_")
                   or not rule.get("source","").startswith("dev/breeze/src/airflow_breeze/utils/run_tests.py:")
                   for rule in added):
                raise ValueError("Recovery does not have exact recorded Breeze exclusions.")
            changed_rules[key] = [
                {"path": _path(target["path"]), "kind":"folder", "reason":rule["reason"], "source":rule["source"]}
                for rule in added for target in rule["targets"] if target["eligible"] > 0
            ]
            if (prior["total"] - row["total"] != sum(
                    target["eligible"] for rule in added for target in rule["targets"])):
                raise ValueError("Recorded Breeze scope delta does not reconcile.")
        else:
            for field in ("total", "test_candidates", "rq1_selected", "test_functions", "both_detectors",
                          "tree_sitter_only", "pattern_only", "rq1_scope_excluded_files", "pytest_unit_items",
                          "pytest_non_unit_items", "pytest_unknown_items", "pytest_mixed_files"):
                if prior.get(field) != row.get(field):
                    raise ValueError("Recovery has non-Breeze discovery changes.")
    rows = _read_derived(wilson, old)
    if rows is None:
        raise ValueError("Missing verified historical discovery replay.")
    included = {(r["repo"], r["test_path"]): r for r in rows if r["mode"] == "included"}
    recovered = []
    for old_row in rows:
        key = old_row["repo"], old_row["mode"]
        if key not in new_groups:
            continue
        row = dict(old_row)
        row["source_run_id"] = current["runId"]
        applied = [rule for rule in changed_rules.get(key, []) if row["test_path"].startswith(rule["path"] + "/")]
        if applied and row["candidate_in_mode"]:
            evidence = included[row["repo"], row["test_path"]]
            for field in ("language", "discovery_source", "filename_pattern_match",
                          "detected_test_function_count", "detected_test_functions"):
                row[field] = evidence[field]
            row.update(candidate_in_mode=False, rq1_selected=False, evidence_mode="included",
                       scan_status="excluded_from_scan", pytest_item_scope=None, excluded_pytest_methods=None,
                       selection_exclusion_reason="scan_scope",
                       scan_exclusion_path=" | ".join(rule["path"] for rule in applied),
                       scan_exclusion_reason=" | ".join(rule["reason"] for rule in applied),
                       scan_exclusion_source=" | ".join(rule["source"] for rule in applied),
                       scan_exclusion_rules=applied)
        recovered.append(row)
    _validate_discovery(recovered, current, selected)
    return recovered


def _atomic_write(path, data):
    if path.parent.resolve() != path.parent or path.is_symlink():
        raise ValueError("Unsafe private audit destination.")
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with NamedTemporaryFile("wb", dir=path.parent, prefix=".audit-", delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(data)
        temporary.replace(path)
    finally:
        if temporary:
            temporary.unlink(missing_ok=True)


def _register_cached(dataset, adapter, proof, inputs, wilson):
    if not adapter.is_file() or not proof.is_file():
        return False
    try:
        doc = _json(proof)
        availability = doc.get("availability")
        provenance = doc.get("provenance")
        if (doc.get("schemaVersion") != AUDIT_SCHEMA or doc.get("inputs") != inputs
                or doc.get("runId") != dataset["runId"] or doc.get("sha256") != _digest(adapter)
                or not isinstance(availability, dict) or set(availability) != {"discovery", "pairs", "timing"}
                or not all(type(value) is bool for value in availability.values())
                or not isinstance(provenance, dict) or set(provenance) != {"discovery", "pairs"}
                or provenance["discovery"] not in {None, "run-exported", "derived-verified"}
                or provenance["pairs"] not in {None, "run-exported"}
                or availability["pairs"] != availability["timing"]
                or availability["pairs"] != bool(provenance["pairs"])
                or availability["discovery"] != bool(provenance["discovery"])):
            return False
        dataset["auditAvailability"] = availability
        dataset["auditProvenance"] = provenance
        if any(availability.values()):
            dataset["auditSource"] = adapter.relative_to(wilson).as_posix()
        return True
    except (ValueError, OSError, TypeError, KeyError):
        return False


def register_audits(wilson, datasets, *, warn=lambda text: None):
    """Attach safe private pointers to already-validated archive datasets."""
    wilson = Path(wilson).resolve()
    archives = [d for d in datasets if d.get("archive") and d.get("completedMethods") and _RUN_ID.fullmatch(d["runId"])]
    references = []
    for dataset in archives:
        try:
            derived = _derived_inputs(wilson, dataset)
            if derived is not None:
                references.append((dataset, derived))
        except (ValueError, OSError, TypeError, KeyError):
            pass
    for dataset in archives:
        run_id = dataset["runId"]
        base = wilson / "results/derived" / run_id
        adapter, proof = base / "audit_data.js", base / "audit_data_provenance.json"
        availability = {"discovery": False, "pairs": False, "timing": False}
        provenance = {"discovery": None, "pairs": None}
        dataset["auditAvailability"] = availability
        dataset["auditProvenance"] = provenance
        try:
            inputs = {"manifest": _digest(wilson / dataset["manifestSource"])}
            direct = next((value for d,value in references if d["runId"] == run_id), None)
            if direct:
                inputs["replay"] = [_digest(path) for path in direct[:2]]
            candidates = [(d, value) for d,value in references if d["runId"] != run_id
                          and d.get("automaticScopePolicy") is None and dataset.get("automaticScopePolicy") == "airflow-breeze-v1"]
            if candidates:
                inputs["historicalReplays"] = [{"runId": d["runId"], "manifest": _digest(wilson/d["manifestSource"]),
                                                "hashes": [_digest(path) for path in value[:2]]}
                                               for d,value in candidates]
            if _register_cached(dataset, adapter, proof, inputs, wilson):
                continue
            selected = None
            pairs = []
            if dataset.get("pairsSource"):
                try:
                    pairs_csv = wilson / dataset["pairsSource"]
                    pairs = _json(pairs_csv.with_name("pairs.json"))
                    if not isinstance(pairs, list) or pairs != _pairs_csv(pairs_csv):
                        raise ValueError("Saved typed pair JSON differs from the original CSV.")
                    selected = _validate_pairs(pairs, dataset)
                    availability["pairs"] = availability["timing"] = True
                    provenance["pairs"] = "run-exported"
                except (ValueError, OSError, TypeError, KeyError, AttributeError, csv.Error) as exc:
                    pairs = []
                    warn(f"{run_id}: detailed pair audit unavailable ({exc}).")
            discovery = []
            try:
                if dataset.get("testFilesSource"):
                    discovery = _discovery_csv(wilson/dataset["testFilesSource"], run_id)
                    _validate_discovery(discovery,dataset,selected)
                    provenance["discovery"] = "run-exported"
                elif direct:
                    discovery = _read_derived(wilson,dataset)
                    _validate_discovery(discovery,dataset,selected)
                    provenance["discovery"] = "derived-verified"
                else:
                    for earlier, _ in candidates:
                        try:
                            discovery = _recover_discovery(wilson,earlier,dataset,selected)
                            provenance["discovery"] = "derived-verified"
                            break
                        except (ValueError, OSError, TypeError, KeyError, AttributeError, csv.Error) as exc:
                            warn(f"{run_id}: discovery recovery from {earlier['runId']} unavailable ({exc}).")
            except (ValueError, OSError, TypeError, KeyError, AttributeError, csv.Error) as exc:
                discovery = []
                provenance["discovery"] = None
                warn(f"{run_id}: detailed discovery audit unavailable ({exc}).")
            availability["discovery"] = provenance["discovery"] is not None
            if not any(availability.values()):
                continue
            payload = {"runId":run_id,"discovery":discovery,"pairs":pairs,"provenance":provenance}
            text = ("window.RQ1_AUDIT_DATA = window.RQ1_AUDIT_DATA || {};\n"
                    f"window.RQ1_AUDIT_DATA[{json.dumps(run_id)}] = " +
                    json.dumps(payload,ensure_ascii=True,allow_nan=False,separators=(",",":"))+";\n").encode("utf-8")
            _atomic_write(adapter,text)
            metadata = {"schemaVersion":AUDIT_SCHEMA,"runId":run_id,"inputs":inputs,"availability":availability,
                        "provenance":provenance,"sha256":hashlib.sha256(text).hexdigest()}
            _atomic_write(proof,(json.dumps(metadata,ensure_ascii=True,indent=2)+"\n").encode("utf-8"))
            dataset["auditSource"] = adapter.relative_to(wilson).as_posix()
        except (ValueError, OSError, TypeError, KeyError, AttributeError) as exc:
            dataset["auditAvailability"] = {"discovery": False, "pairs": False, "timing": False}
            dataset["auditProvenance"] = {"discovery": None, "pairs": None}
            warn(f"{run_id}: local audit adapter unavailable ({exc}).")
