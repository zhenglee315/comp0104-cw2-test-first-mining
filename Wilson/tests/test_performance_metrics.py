"""Same-execution performance spans must not alter scientific data."""
import copy
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from COMMON.performance_metrics import record_metrics, span, counter
from Wilson.scripts.performance_outputs import PERFORMANCE_FILE, validate_performance_metrics
from Wilson.scripts.repository_analysis import RepositoryAnalysis
from Wilson.tests.test_language_scope import commit, git


class PerformanceMetricsTest(unittest.TestCase):
    def test_context_isolation_and_aggregate_spans(self):
        with record_metrics() as parent:
            with span("parent"):
                counter("calls", 2)
                with record_metrics() as worker:
                    for _ in range(2):
                        with span("worker"):
                            counter("jobs")
                with record_metrics(False):
                    counter("calls", 100)
                counter("calls")
        self.assertEqual(parent.snapshot()["counters"], {"calls": 3})
        self.assertEqual(set(parent.snapshot()["stages"]), {"parent"})
        self.assertEqual(worker.snapshot()["counters"], {"jobs": 2})
        self.assertEqual(worker.snapshot()["stages"]["worker"]["calls"], 2)

    def test_invalid_performance_document_rejected(self):
        repositories = [{"repo": "test", "sha": "a" * 40}]
        doc = {"schemaVersion": 1, "captureBoundary": "pre_archive_publish",
               "wallSeconds": 1.0, "parentCpuSeconds": .2, "parent": {
                   "stages": {"csv_exports": {"calls": 1, "wallSeconds": .1, "cpuSeconds": .1}},
                   "counters": {}}, "repositories": [{"repo": "test", "sha": "a" * 40,
                                                         "scans": [], "rq1": []}]}
        self.assertEqual(validate_performance_metrics(doc, repositories), doc)
        invalid_docs = []
        for field, value in (("wallSeconds", -1), ("wallSeconds", float("nan")),
                             ("wallSeconds", True), ("captureBoundary", "publish_complete")):
            invalid = copy.deepcopy(doc)
            invalid[field] = value
            invalid_docs.append(invalid)
        bad_pin = copy.deepcopy(doc)
        bad_pin["repositories"][0]["sha"] = "b" * 40
        invalid_docs.append(bad_pin)
        bad_stage = copy.deepcopy(doc)
        bad_stage["parent"]["stages"]["csv_exports"]["calls"] = 0
        invalid_docs.append(bad_stage)
        for value in invalid_docs:
            with self.assertRaises(ValueError):
                validate_performance_metrics(value, repositories)

    def test_archive_is_exact_and_does_not_replay_scan_metrics(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            repo = root / "repo"
            repo.mkdir()
            git(repo, "init", "-q")
            commit(repo, {"logic.py": "def read(): return True\n"})
            pin = commit(repo, {"tests/test_logic.py": "from logic import read\ndef test_read(): assert read()\n"})
            analysis = RepositoryAnalysis(repo_path=repo, revision=pin, methods=["assertion", "baseline"],
                                          target_basis="origin", patterns=["test_*.py"],
                                          test_folders=["tests"], allow_fetch=False, pr_mode="local")
            out, archive = root / "out", root / "web/data"
            kwargs = dict(csv_summary=True, csv_RQ1=True, csv_pairs=True, output_dir=out,
                          json_output_dir=archive)
            first = analysis.run(**kwargs)
            old = analysis.last_run_archive
            self.assertFalse((old / PERFORMANCE_FILE).exists())
            summary = (old / "summary.json").read_bytes()
            pairs = (old / "pairs.csv").read_bytes()
            # The same instance already holds scan results; no fabricated costs
            # may be imported from these reused scans into the measured run.
            second = analysis.run(**kwargs, json_performance_metrics=True)
            saved = analysis.last_run_archive
            self.assertEqual(second, first)
            self.assertEqual((saved / "summary.json").read_bytes(), summary)
            self.assertEqual((saved / "pairs.csv").read_bytes(), pairs)
            run = json.loads((saved / "run.json").read_text())
            manifest = json.loads((saved / "manifest.json").read_text())
            self.assertEqual(run["performanceMetricsSource"], PERFORMANCE_FILE)
            self.assertTrue(manifest["metadata"]["outputs"]["json_performance_metrics"])
            content = (saved / PERFORMANCE_FILE).read_bytes()
            self.assertEqual(content, (out / PERFORMANCE_FILE).read_bytes())
            artifact = next(item for item in manifest["artifacts"] if item["path"] == PERFORMANCE_FILE)
            self.assertEqual(artifact["sha256"], hashlib.sha256(content).hexdigest())
            doc = json.loads(content)
            validate_performance_metrics(doc, run["repositories"])
            self.assertEqual(doc["repositories"][0]["scans"], [])
            rq1 = doc["repositories"][0]["rq1"][0]
            for stage in ("rq1_total", "snapshot_index", "snapshot_assertions",
                          "snapshot_enrich", "git_history", "origin_replay", "baseline", "pr_annotations"):
                self.assertIn(stage, rq1["stages"])
            self.assertIn("archive_prepare", doc["parent"]["stages"])
            self.assertEqual(doc["captureBoundary"], "pre_archive_publish")
            # Now force real source scans in a separate execution.
            analysis.clear_cache()
            analysis.run(csv_summary=True, output_dir=out, json_performance_metrics=True)
            doc = json.loads((out / PERFORMANCE_FILE).read_text())
            self.assertEqual(doc["captureBoundary"], "finished_without_archive")
            self.assertTrue(doc["repositories"][0]["scans"])
            self.assertTrue(all("scan_total" in row["metrics"]["stages"]
                                for row in doc["repositories"][0]["scans"]))
            self.assertEqual(doc["repositories"][0]["rq1"], [])

    def test_process_worker_telemetry_is_returned_per_repository(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            repos = {}
            pins = {}
            for name in ("first", "second"):
                repo = root / name
                repo.mkdir()
                git(repo, "init", "-q")
                commit(repo, {"logic.py": "def read(): return True\n"})
                pins[name] = commit(repo, {"tests/test_logic.py":
                                          "from logic import read\ndef test_read(): assert read()\n"})
                repos[name] = repo
            analysis = RepositoryAnalysis(repo=repos, revision=pins, methods=["baseline"],
                                          patterns=["test_*.py"], test_folders=["tests"],
                                          allow_fetch=False, max_workers=2, pr_mode="off")
            out = root / "out"
            analysis.run(csv_summary=True, csv_RQ1=True, output_dir=out, json_performance_metrics=True)
            doc = json.loads((out / PERFORMANCE_FILE).read_text())
            self.assertEqual({row["repo"]: row["sha"] for row in doc["repositories"]}, pins)
            for row in doc["repositories"]:
                self.assertEqual(len(row["scans"]), 2)
                self.assertTrue(all("scan_total" in scan["metrics"]["stages"]
                                    for scan in row["scans"]))
                stages = row["rq1"][0]["stages"]
                self.assertIn("rq1_total", stages)
                self.assertIn("baseline", stages)
                self.assertNotIn("origin_replay", stages)
                self.assertNotIn("pr_annotations", stages)
            parent = doc["parent"]["stages"]
            self.assertIn("rq1_workers_wait", parent)
            self.assertNotIn("baseline", parent)
