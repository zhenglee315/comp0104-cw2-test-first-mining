"""Reconstruct a local, path-level discovery ledger from a verified archived run.

This replays only test-file discovery and exclusion policies at the archived
Git pins. It does not rerun matching, infer per-file timing from aggregate
counts, modify the immutable archive, or publish detail on the website.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import re
import sys
from tempfile import TemporaryDirectory

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from COMMON.tools_match import MatchTreeSitter
from COMMON.research_scope import research_rule_counts
from Wilson.scripts.discovery_outputs import discovery_modes, discovery_rows, write_discovery_rows
from Wilson.scripts.repository_analysis import RepositoryAnalysis, _rq1_paths
from Wilson.web.update_data import AUTOMATIC_SCOPE_POLICY, _archive_run, _json, _run_id

WILSON_DIR = Path(__file__).resolve().parents[1]



def _digest(path):
    return sha256(path.read_bytes()).hexdigest()


def _settings(dataset, metadata, wilson):
    """Require the archived discovery inputs rather than guess current defaults."""
    if dataset.get("automaticScopePolicy") != AUTOMATIC_SCOPE_POLICY:
        raise ValueError("Archive uses an earlier discovery policy; replay requires its original implementation. "
                         "Existing original/derived evidence remains unchanged.")
    if "researchExclusions" not in metadata:
        raise ValueError("Missing archived research exclusion settings.")
    specs = metadata.get("repositories")
    if not isinstance(specs, list) or not all(isinstance(spec, dict) for spec in specs):
        raise ValueError("Missing archived discovery configuration.")
    names = [spec.get("repo") for spec in specs]
    if (any(not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9_-][A-Za-z0-9_.-]*", name)
            for name in names) or len(set(names)) != len(names)):
        raise ValueError("Invalid archived repository names.")
    pins = {spec["repo"]: spec.get("sha") for spec in specs}
    if pins != {row["repo"]: row["sha"] for row in dataset["repositories"]}:
        raise ValueError("Archived discovery settings differ from repository pins.")
    for spec in specs:
        if not all(isinstance(spec.get(key), list)
                   and all(isinstance(value, str) for value in spec[key])
                   for key in ("patterns", "testFolders")):
            raise ValueError(f"Missing archived filename patterns/test folders for {spec['repo']}.")
    if metadata.get("languages") != dataset["languages"]:
        raise ValueError("Missing or inconsistent archived language setting.")
    if any(key not in metadata for key in ("activeExcludeFolders", "manualExcludeFolders", "manualConfigured")):
        raise ValueError("Missing archived exclusion settings.")
    repos = {name: wilson.parent / "data" / name / "upstream.git" for name in names}
    for name, path in repos.items():
        if not path.is_dir():
            raise ValueError(f"Missing local repository for pinned replay: {name}.")
    return dict(repo=repos, revision=pins, batch=True, include_imports=False,
                allow_fetch=False, exclude_folders=metadata["activeExcludeFolders"],
                languages=dataset["languages"],
                research_exclusions=metadata["researchExclusions"],
                patterns={spec["repo"]: spec["patterns"] for spec in specs},
                test_folders={spec["repo"]: spec["testFolders"] for spec in specs})


def _verify_scan(run_row, result, included_count, selected):
    files = result.statistics["files"]
    measured = {
        **files, "total": sum(files.values()), "test_functions": result.statistics["test_functions"],
        "excluded_files": included_count - sum(files.values()), "rq1_selected": len(selected),
        "rq1_scope_excluded_files": files["test_candidates"] - len(selected),
    }
    if run_row.get("both_detectors") is not None:
        measured.update(MatchTreeSitter.discovery_counts(result.records))
    rules = research_rule_counts(
        (record["path"] for record in result.records if MatchTreeSitter.discovery_source(record)),
        result.research_exclusions,
    )
    measured.update(research_scope_rules=rules,
                    research_scope_excluded_files=sum(rule["excluded_files"] for rule in rules))
    if result.revision != run_row["sha"]:
        raise ValueError(f"Replay changed pin: {result.repo}.")
    for key, value in measured.items():
        if run_row.get(key) != value:
            raise ValueError(f"Replay differs from saved {result.repo}/{run_row['mode']}/{key}: "
                             f"saved {run_row.get(key)!r}, replay {value!r}. No detail exported.")
    return measured


def export_test_files(run_id, *, wilson_dir=WILSON_DIR):
    """Export one row per included-cohort candidate and mode, including excluded candidates."""
    wilson = Path(wilson_dir).resolve()
    run_id = _run_id(run_id)
    index = _json(wilson / "web/data/index.json")
    if not isinstance(index, dict) or index.get("schemaVersion") != 1 or not isinstance(index.get("runs"), list):
        raise ValueError("Invalid archive index.")
    entries = [entry for entry in index["runs"]
               if isinstance(entry, dict) and entry.get("runId") == run_id]
    if len(entries) != 1:
        raise ValueError(f"Run {run_id} is missing or duplicated in the archive index.")
    dataset, _ = _archive_run(wilson, entries[0])
    if not dataset["completedMethods"] or not dataset.get("summarySource"):
        raise ValueError(f"Run {run_id} has no complete measured summary.")
    manifest = _json(wilson / dataset["manifestSource"])
    metadata = manifest["metadata"]
    settings = _settings(dataset, metadata, wilson)

    destination = wilson / "results/derived" / run_id
    if destination.resolve() != destination:
        raise ValueError("Derived detail output cannot be a redirected path.")
    targets = [destination / name for name in ("test_files.csv", "test_files_provenance.json")]
    if any(target.exists() or target.is_symlink() for target in targets):
        raise FileExistsError(f"Derived detail already exists: {destination}.")

    analysis = RepositoryAnalysis(**settings)
    active = analysis._collect_results()
    comparison = analysis.compare_exclusions(manual_exclude_folders=metadata["manualExcludeFolders"])
    if analysis.manual_configured != metadata["manualConfigured"]:
        raise ValueError("Replay differs from archived manual policy coverage.")
    saved_rows = {(row["repo"], row["mode"]): row for row in dataset["rows"]}
    verified, details = [], []
    for repo, mode, result, included in discovery_modes(active, comparison):
        saved = saved_rows.pop((repo, mode), None)
        if saved is None:
            raise ValueError(f"Unexpected replay mode: {repo}/{mode}.")
        selected = _rq1_paths(result)
        included_count = sum(included.statistics["files"].values())
        measured = _verify_scan(saved, result, included_count, selected)
        verified.append({"repo": repo, "sha": result.revision, "mode": mode, **measured})
        details.extend(discovery_rows(repo, mode, result, included, selected, source_run_id=run_id))
    if saved_rows:
        raise ValueError("Replay omitted archived repository/mode rows.")

    destination.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".test-file-export-", dir=destination) as stage:
        csv_path = Path(stage) / targets[0].name
        write_discovery_rows(csv_path, details)
        provenance = {
            "schemaVersion": 1, "kind": "derived-discovery-replay",
            "sourceRunId": run_id, "sourceRunCompletedAt": dataset["completedAt"],
            "sourceSummary": dataset["summarySource"],
            "sourceSummarySha256": _digest(wilson / dataset["summarySource"]),
            "sourceManifest": dataset["manifestSource"],
            "sourceManifestSha256": _digest(wilson / dataset["manifestSource"]),
            "generatedAt": datetime.now(timezone.utc).isoformat(),
            "repositories": dataset["repositories"], "languages": dataset["languages"],
            "automaticScopePolicy": dataset["automaticScopePolicy"],
            "researchExclusions": dataset["researchExclusions"],
            "verifiedCounts": verified, "rowCount": len(details),
            "csvSha256": _digest(csv_path),
            "note": (
                "Replayed current discovery code against the archive's exact pins and "
                "saved policies. Every mode's discovery and selected totals reconcile "
                "with the measured summary. This does not prove that every original "
                "candidate path was identical, and is not original per-file evidence. "
                "Each row is a candidate in the included cohort, repeated across modes "
                "including excluded candidates. No matching or timing was recomputed. "
                "Evidence for absent mode candidates comes only from the included cohort."
            ),
        }
        provenance_path = Path(stage) / targets[1].name
        provenance_path.write_text(json.dumps(provenance, ensure_ascii=False, indent=2) + "\n",
                                   encoding="utf-8")
        for source, target in ((csv_path, targets[0]), (provenance_path, targets[1])):
            source.rename(target)
    return targets[0]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_id", help="Archived version ID, e.g. 2026_12_09_v004")
    args = parser.parse_args()
    try:
        output = export_test_files(args.run_id)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    print(f"[Wilson] Local derived discovery ledger exported: {output}")


if __name__ == "__main__":
    main()
