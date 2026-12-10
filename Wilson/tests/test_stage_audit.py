"""Native stage CSV archive and private browser-adapter tests (no repository scans)."""
import csv
import json
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from Wilson.scripts import stage_outputs as writer
from Wilson.tests import test_audit_data, test_web_data, test_package_pages
from Wilson.web import export_stage_audit as stage, package_pages, update_data

RUN = test_audit_data.RUN
MODES = test_audit_data.MODES
PIN = test_audit_data.PIN


def seal(folder):
    import hashlib
    path = folder / "manifest.json"
    document = json.loads(path.read_text())
    document["artifacts"] = [
        {"path": artifact.relative_to(folder).as_posix(), "size": artifact.stat().st_size,
         "sha256": hashlib.sha256(artifact.read_bytes()).hexdigest()}
        for artifact in sorted(folder.rglob("*")) if artifact.is_file() and artifact != path
    ]
    path.write_text(json.dumps(document))


def pr_measurement(outcome):
    adjusted = outcome if outcome in ("before", "after") else "same"
    return {"schemaVersion": 1,
            "pair_counts": {**dict.fromkeys(writer._BASE_TIMING, 0), adjusted: 1},
            "same_pair_outcomes": {**dict.fromkeys(writer._PR_OUTCOMES, 0), outcome: 1},
            "file_counts": {**dict.fromkeys(writer._TIMING, 0), adjusted: 1}}


def pr_pair(mode, outcome, verification=None):
    row = dict(test_audit_data.pair_row(mode), target_basis="origin", candidate_paths=["service.py"], evidence=[])
    if outcome is not None:
        adjusted = (outcome if outcome in ("before", "after") else "same").title()
        for prefix in ("", "snapshot_"):
            row[prefix + "pr_adjusted_file_timing"] = adjusted
            row[prefix + "module_results"] = [dict(row[prefix + "module_results"][0], pr_adjusted_timing=adjusted,
                test_origin_path="old/tests/test_service.py", module_origin_path="old/service.py",
                pr={"timing": outcome, "status": "no_ref" if outcome == "unavailable" else "verified",
                    "reason": "Pinned PR evidence", "number": 101, "squash": PIN,
                    "head": "b" * 40 if outcome != "unavailable" else "", "base": "c" * 40 if outcome != "unavailable" else "",
                    "test_add_commit": "d" * 40 if outcome != "unavailable" else "",
                    "module_add_commit": ("d" if outcome == "same" else "e") * 40 if outcome != "unavailable" else "",
                    "commit_count": 2 if outcome != "unavailable" else None})]
            if verification:
                pr = row[prefix + "module_results"][0]["pr"]
                pr.update(verification=verification, squash_parent="c" * 40 if verification == "identical_tree" else "f" * 40)
    return row


def fixture(wilson, *, enabled=tuple(writer.STAGE_FILES), complete=True, outcome="before", verification=None):
    if outcome is None:
        enabled = tuple(stage for stage in enabled if stage != "pr_timing")
    source = wilson / "results/origin/summary.csv"
    if complete:
        source.parent.mkdir(parents=True, exist_ok=True)
        rows = [test_web_data.WebDataTests.row(mode) for mode in MODES]
        # The writer deliberately requires the saved comparator's own basis.
        for row in rows:
            nested = json.loads(row["rq1_snapshot_baseline"])
            nested["rq1_target_basis"] = "snapshot"
            if outcome is not None:
                row["rq1_pr_timing"] = pr_measurement(outcome)
                nested["rq1_pr_timing"] = pr_measurement(outcome)
            row["rq1_snapshot_baseline"] = json.dumps(nested)
        test_audit_data.write_csv(source, rows)
    folder = test_web_data.archive_fixture(wilson, RUN, summary=source if complete else None,
                                           complete=complete, requested_methods=["assertion"],
                                           completed_methods=["assertion"] if complete else [])
    run_path = folder / "run.json"
    run = json.loads(run_path.read_text())
    sources = {name: writer.STAGE_FILES[name] for name in enabled}
    if sources:
        run["stageCsvSources"] = sources
    if complete and outcome is not None:
        run["prTimingPolicy"] = {"schemaVersion": 1, "mode": "local"}
        index = wilson / "web/data/index.json"
        catalog = json.loads(index.read_text())
        catalog["runs"][0]["prTimingPolicy"] = run["prTimingPolicy"]
        index.write_text(json.dumps(catalog))
    run_path.write_text(json.dumps(run))
    manifest_path = folder / "manifest.json"
    manifest = json.loads(manifest_path.read_text())
    manifest["metadata"]["outputs"] = {
        **{"draw_" + figure: figure == "languages" for figure, *_ in update_data._FIGURES},
        "csv_summary": complete, "csv_pairs": False,
        **{("csv_method_summary" if name == "summary" else "csv_" + name): name in enabled
           for name in writer.STAGE_FILES}
    }
    if complete and outcome is not None:
        manifest["metadata"]["prTimingPolicy"] = run["prTimingPolicy"]
        manifest["catalog"]["prTimingPolicy"] = run["prTimingPolicy"]
    manifest_path.write_text(json.dumps(manifest))
    if complete:
        summaries = {row["mode"]: row for row in run["rows"]}
        rq1 = {"sample": summaries}
        pairs = [pr_pair(mode, outcome, verification) for mode in MODES]
        if "discovery" in sources:
            discovery = []
            for mode in MODES:
                row = test_audit_data.discovery_row(mode)
                row.update(run_id="", method="N/A", target_basis="N/A", evidence_provenance="run-exported",
                           selection_status="selected")
                discovery.append(row)
            writer._write("discovery", discovery, folder / sources["discovery"])
        if "pairing" in sources:
            writer.write_pairing_csv(pairs, rq1, folder / sources["pairing"], methods=["assertion"])
        if "timing" in sources:
            writer.write_timing_csv(pairs, rq1, folder / sources["timing"], methods=["assertion"])
        if "pr_timing" in sources:
            writer.write_pr_timing_csv(pairs, rq1, folder / sources["pr_timing"], methods=["assertion"])
        if "summary" in sources:
            summary_rows = []
            for mode, summary in summaries.items():
                for method, basis, view in writer._views(summary, ["assertion"]):
                    summary_rows.append(writer._summary_row("All selected repositories", f"sample: {PIN}",
                                                           mode, method, basis, 1, writer._aggregate([view])))
                    summary_rows.append(writer._summary_row("sample", PIN, mode, method, basis, 1, view))
            writer._write("summary", summary_rows, folder / sources["summary"])
    else:
        for name, filename in sources.items():
            writer._write(name, [], folder / filename)
    seal(folder)
    return folder


class StageAuditTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.wilson = Path(temporary.name).resolve() / "Wilson"
        (self.wilson / "scripts").mkdir(parents=True)
        (self.wilson / "scripts/main.py").write_text(
            'analysis = RepositoryAnalysis(repo=["sample"], target_basis="origin")\n'
            'raise AssertionError("No target project execution permitted")\n')

    def canonical(self):
        archives, partial, ignored, public = update_data._archives(self.wilson, strict=True)
        self.assertFalse(ignored)
        self.assertEqual(len(archives) + len(partial), 1)
        return (archives + partial)[0], public

    def register(self):
        dataset, _ = self.canonical()
        warnings = []
        stage.register_stage_audits(self.wilson, [dataset], warn=warnings.append)
        return dataset, warnings

    def test_native_complete_run_verified_preserves_types_and_original_bytes(self):
        folder = fixture(self.wilson)
        original = {path: path.read_bytes() for path in folder.rglob("*") if path.is_file()}
        dataset, warnings = self.register()
        self.assertFalse(warnings, warnings)
        self.assertEqual(dataset["stageAuditAvailability"], dict.fromkeys(writer.STAGE_FILES, True))
        adapter = self.wilson / dataset["stageAuditSource"]
        payload = json.loads(adapter.read_text().splitlines()[1].split(" = ", 1)[1][:-1])
        self.assertEqual(payload["runId"], RUN)
        rows = payload["stages"]
        self.assertEqual({len(value) for value in rows.values()}, {3, 6, 12})
        self.assertEqual(len(rows["discovery"]), 3)
        self.assertEqual(len(rows["pairing"]), 6)
        self.assertEqual(len(rows["timing"]), 6)
        self.assertEqual(len(rows["summary"]), 12)
        self.assertEqual(len(rows["pr_timing"]), 6)
        self.assertEqual(rows["pr_timing"][0]["pr_adjusted_timing"], "Before")
        self.assertEqual(rows["pr_timing"][0]["pair_timing"], "Same")
        self.assertEqual(rows["pr_timing"][0]["pr_number"], 101)
        self.assertEqual(rows["pr_timing"][0]["test_origin_path"], "old/tests/test_service.py")
        self.assertEqual(rows["pr_timing"][0]["module_origin_path"], "old/service.py")
        self.assertEqual(rows["summary"][0]["pr_adjusted_pair_before_percent"], 100.0)
        self.assertTrue(all(row["run_id"] == RUN for value in rows.values() for row in value))
        self.assertIs(rows["discovery"][0]["candidate_in_mode"], True)
        self.assertIs(rows["discovery"][0]["rq1_selected"], True)
        self.assertEqual(rows["pairing"][0]["pair_index"], 1)
        self.assertEqual(rows["summary"][0]["matching_single_percent"], 100.0)
        self.assertIsInstance(rows["summary"][0]["rq1_selected"], int)
        self.assertTrue(all(path.read_bytes() == data for path, data in original.items()))
        with patch.object(stage, "_read_stage", side_effect=AssertionError("cache must be used")):
            again, warnings = self.register()
            self.assertFalse(warnings)
            self.assertEqual(again["stageAuditAvailability"], dataset["stageAuditAvailability"])

    def test_independent_flags_and_partial_archive(self):
        fixture(self.wilson, enabled=("timing",), complete=False)
        dataset, public = self.canonical()
        self.assertEqual(dataset["stageCsvSources"], {"timing": f"web/data/{RUN}/timing.csv"})
        self.assertFalse(any(filename.endswith("/timing.csv") for filename in public))
        registered, warnings = self.register()
        self.assertFalse(warnings)
        self.assertEqual(registered["stageAuditAvailability"], dict.fromkeys(writer.STAGE_FILES, False))
        self.assertNotIn("stageAuditSource", registered)

    def test_flag_mismatch_and_sha_corruption_rejected(self):
        folder = fixture(self.wilson, enabled=("discovery",))
        manifest = folder / "manifest.json"
        original = manifest.read_bytes()
        info = json.loads(original)
        info["metadata"]["outputs"]["csv_discovery"] = False
        manifest.write_text(json.dumps(info))
        with self.assertRaisesRegex(ValueError, "native stage CSV output flags"):
            self.canonical()
        manifest.write_bytes(original)
        with (folder / "discovery.csv").open("ab") as stream:
            stream.write(b"\n")
        with self.assertRaisesRegex(ValueError, "Artifact|artifact"):
            self.canonical()

    def test_resealed_bad_timing_count_disables_only_timing(self):
        folder = fixture(self.wilson)
        # Keep the file manifest-bound but corrupt the recorded summary
        # partition, proving the adapter checks meaning not only integrity.
        path = folder / "timing.csv"
        with path.open(encoding="utf-8-sig", newline="") as stream:
            rows = list(csv.DictReader(stream))
        rows[0]["file_timing"] = "Before"
        writer._write("timing", rows, path)
        seal(folder)
        dataset, warnings = self.register()
        self.assertTrue(warnings)
        self.assertEqual(dataset["stageAuditAvailability"],
                         {"discovery": True, "pairing": True, "timing": False, "summary": True, "pr_timing": True})

    def test_pr_unavailable_preserves_same_and_explicit_reason(self):
        fixture(self.wilson, enabled=("pr_timing",), outcome="unavailable")
        dataset, warnings = self.register()
        self.assertFalse(warnings, warnings)
        self.assertTrue(dataset["stageAuditAvailability"]["pr_timing"])
        payload = json.loads((self.wilson / dataset["stageAuditSource"]).read_text().splitlines()[1].split(" = ", 1)[1][:-1])
        self.assertTrue(all(row["pair_timing"] == row["pr_adjusted_timing"] == "Same"
                            and row["pr_status"] == "no_ref" and row["pr_timing"] == "unavailable"
                            for row in payload["stages"]["pr_timing"]))

    def test_exact_delta_proof_columns_and_invalid_mode_rejected(self):
        folder = fixture(self.wilson, enabled=("pr_timing",), verification="exact_delta")
        dataset, warnings = self.register()
        self.assertFalse(warnings, warnings)
        self.assertTrue(dataset["stageAuditAvailability"]["pr_timing"])
        payload = json.loads((self.wilson / dataset["stageAuditSource"]).read_text().splitlines()[1].split(" = ", 1)[1][:-1])
        rows = payload["stages"]["pr_timing"]
        self.assertTrue(all(row["pr_squash_parent_sha"] == "f" * 40 and row["pr_base_sha"] == "c" * 40
                            and row["pr_verification"] == "exact_delta" for row in rows))
        # Make explicit fields and the JSON object agree, but claim an
        # identical-tree proof for a diverged merge base. Reject the semantics.
        path = folder / writer.STAGE_FILES["pr_timing"]
        with path.open(encoding="utf-8-sig", newline="") as stream:
            records = list(csv.DictReader(stream))
        pr = json.loads(records[0]["pr_evidence"])
        pr["verification"] = records[0]["pr_verification"] = "identical_tree"
        records[0]["pr_evidence"] = json.dumps(pr)
        writer._write("pr_timing", records, path)
        seal(folder)
        dataset, warnings = self.register()
        self.assertTrue(any("equivalence mode" in warning for warning in warnings), warnings)
        self.assertFalse(dataset["stageAuditAvailability"]["pr_timing"])

    def test_previous_pr_native_csv_headers_remain_accepted(self):
        folder = fixture(self.wilson)
        for stage_name in ("pairing", "pr_timing"):
            path = folder / writer.STAGE_FILES[stage_name]
            with path.open(encoding="utf-8-sig", newline="") as stream:
                rows = list(csv.DictReader(stream))
            fields = tuple(key for key in writer.STAGE_FIELDS[stage_name]
                           if key not in {"pr_verification", "pr_squash_parent_sha"})
            with path.open("w", encoding="utf-8-sig", newline="") as stream:
                prior = csv.DictWriter(stream, fieldnames=fields, extrasaction="ignore")
                prior.writeheader()
                prior.writerows(rows)
        seal(folder)
        dataset, warnings = self.register()
        self.assertFalse(warnings, warnings)
        self.assertTrue(all(dataset["stageAuditAvailability"].values()))

    def test_resealed_inconsistent_pr_columns_rejected(self):
        folder = fixture(self.wilson)
        path = folder / writer.STAGE_FILES["pr_timing"]
        with path.open(encoding="utf-8-sig", newline="") as stream:
            rows = list(csv.DictReader(stream))
        rows[0]["pr_head_sha"] = "f" * 40
        writer._write("pr_timing", rows, path)
        seal(folder)
        dataset, warnings = self.register()
        self.assertTrue(any("PR columns" in warning for warning in warnings), warnings)
        self.assertFalse(dataset["stageAuditAvailability"]["pr_timing"])
        self.assertTrue(dataset["stageAuditAvailability"]["pairing"])

    def test_legacy_native_csv_headers_preserved(self):
        folder = fixture(self.wilson, outcome=None)
        for stage_name in ("pairing", "timing", "summary"):
            path = folder / writer.STAGE_FILES[stage_name]
            with path.open(encoding="utf-8-sig", newline="") as stream:
                rows = list(csv.DictReader(stream))
            with path.open("w", encoding="utf-8-sig", newline="") as stream:
                legacy = csv.DictWriter(stream, fieldnames=writer.LEGACY_STAGE_FIELDS[stage_name], extrasaction="ignore")
                legacy.writeheader()
                legacy.writerows(rows)
        seal(folder)
        dataset, warnings = self.register()
        self.assertFalse(warnings, warnings)
        self.assertEqual(dataset["stageAuditAvailability"],
                         {"discovery": True, "pairing": True, "timing": True, "summary": True, "pr_timing": False})

    def test_resealed_summary_wrong_percent_rejected(self):
        folder = fixture(self.wilson, enabled=("summary",))
        path = folder / "method_summary.csv"
        with path.open(encoding="utf-8-sig", newline="") as stream:
            rows = list(csv.DictReader(stream))
        rows[0]["matching_single_percent"] = "99.9"
        writer._write("summary", rows, path)
        seal(folder)
        dataset, warnings = self.register()
        self.assertTrue(warnings)
        self.assertEqual(dataset["stageAuditAvailability"], dict.fromkeys(writer.STAGE_FILES, False))

    def test_complete_independent_summary_available_without_pair_or_discovery(self):
        fixture(self.wilson, enabled=("summary",))
        dataset, warnings = self.register()
        self.assertFalse(warnings)
        self.assertEqual(dataset["stageAuditAvailability"],
                         {"summary": True, "discovery": False, "pairing": False, "timing": False, "pr_timing": False})


class StageAuditPublicPackageTests(unittest.TestCase):
    def test_direct_package_cli_imports_without_mining_dependencies(self):
        script = Path(package_pages.__file__).resolve()
        with TemporaryDirectory() as cwd:
            process = subprocess.run([sys.executable, str(script), "--help"], cwd=cwd,
                                     text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.assertEqual(process.returncode, 0, process.stderr)
        self.assertIn("usage:", process.stdout)

    def test_package_strips_all_native_stage_detail_and_lazy_pointer(self):
        site = test_package_pages.PackagePagesTests("test_exact_site_only_and_source_links_use_published_commit")
        site.setUp()
        self.addCleanup(site.doCleanups)
        fixture(site.wilson)
        local = update_data.refresh_report(wilson_dir=site.wilson)["datasets"][0]
        self.assertTrue(all(local["stageAuditAvailability"].values()))
        files = site.package()
        self.assertFalse(any(path.endswith(tuple(writer.STAGE_FILES.values())) or "stage_audit_data" in path
                             for path in files))
        projected = package_pages._snapshot(site.output / "web/data.js", "RQ1_DATA")["datasets"][0]
        for name in ("stageCsvSources", "stageAuditSource", "stageAuditAvailability"):
            self.assertNotIn(name, projected)
        self.assertIn("summaryCsv", projected)
        local["stageAuditSource"] = "results/derived/wrong/stage_audit_data.js"
        with self.assertRaisesRegex(ValueError, "Invalid private native stage audit metadata"):
            package_pages._without_audit(local)


if __name__ == "__main__":
    unittest.main()
