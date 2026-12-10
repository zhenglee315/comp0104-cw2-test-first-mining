"""Check the local discovery replay without reusing or changing archived evidence."""
import csv
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from COMMON.tools_match import MatchTreeSitter
from COMMON.tools_repo import RepoTestAnalysis
from Wilson.scripts.repository_analysis import RepositoryAnalysis
from Wilson.tests.test_language_scope import commit, git
from Wilson.web.export_test_files import _settings, export_test_files


class TestFileExportTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.wilson = self.root / "Wilson"
        self.repo = self.root / "data/example/upstream.git"
        self.repo.mkdir(parents=True)
        git(self.repo, "init", "-q")
        self.pin = commit(self.repo, {
            "service.py": "def ready(): return True\n",
            "Makefile": "test:\n\tpytest tests/ -m unit --ignore=tests/integration\n",
            "tests/conftest.py": (
                "import pytest\n"
                "EXTERNAL = {'integration'}\n"
                "def pytest_collection_modifyitems(items):\n"
                "    for item in items:\n"
                "        if not any(mark.name in EXTERNAL for mark in item.iter_markers()):\n"
                "            item.add_marker('unit')\n"
            ),
            "tests/test_service.py": "from service import ready\ndef test_read(): assert ready()\n",
            "tests/test_external.py": (
                "import pytest\n@pytest.mark.integration\ndef test_external():\n    assert True\n"
            ),
            "tests/integration/test_io.py": "def test_io(): assert True\n",
        })
        analysis = RepositoryAnalysis(repo={"example": self.repo}, revision={"example": self.pin},
                                      languages=["python"], methods=["baseline"], allow_fetch=False,
                                      patterns={"example": ["test_*.py"]}, test_folders={"example": ["tests"]},
                                      research_exclusions={"example": [{"path": "tests/test_external.py",
                                                                       "kind": "file", "reason": "integration_e2e"}]})
        analysis.run(csv_summary=True, csv_RQ1=True, output_dir=self.root / "results",
                     json_output_dir=self.wilson / "web/data",
                     manual_exclude_folders={"example": ["tests/integration"]})
        self.archive = analysis.last_run_archive
        self.run_id = self.archive.name
        self.destination = self.wilson / "results/derived" / self.run_id
        # A replay must use the original pin, not any newly available test.
        commit(self.repo, {"tests/test_new.py": "def test_new(): assert True\n"})
        self.before = self.archive_digests()

    def archive_digests(self):
        archive_root = self.wilson / "web/data"
        return {path.relative_to(archive_root): sha256(path.read_bytes()).hexdigest()
                for path in archive_root.rglob("*") if path.is_file()}

    def test_verified_replay_has_one_candidate_row_per_mode_and_preserves_archive(self):
        # Do not run any matching or timing again.
        with patch.object(RepoTestAnalysis, "compare_modes", side_effect=AssertionError("matching rerun")):
            output = export_test_files(self.run_id, wilson_dir=self.wilson)
        with output.open(encoding="utf-8-sig", newline="") as stream:
            records = list(csv.DictReader(stream))
        self.assertEqual(len(records), 9)
        self.assertEqual({r["snapshot_sha"] for r in records}, {self.pin})
        self.assertNotIn("tests/test_new.py", {r["test_path"] for r in records})
        self.assertNotIn("match_status", records[0])
        self.assertNotIn("file_timing", records[0])

        rows = {(r["mode"], r["test_path"]): r for r in records}
        ordinary = rows["automatic", "tests/test_service.py"]
        self.assertEqual(ordinary["candidate_in_mode"], "True")
        self.assertEqual(ordinary["rq1_selected"], "True")
        self.assertEqual(ordinary["discovery_source"], "both")
        self.assertEqual(json.loads(ordinary["detected_test_functions"]), ["test_read"])

        marked = rows["automatic", "tests/test_external.py"]
        self.assertEqual(marked["candidate_in_mode"], "True")
        self.assertEqual(marked["rq1_selected"], "False")
        self.assertEqual(json.loads(marked["pytest_item_scope"]), {"test_external": "non_unit"})
        self.assertEqual(marked["research_exclusion_reason"], "integration_e2e")
        self.assertEqual(marked["research_exclusion_path"], "tests/test_external.py")
        self.assertEqual(marked["selection_exclusion_reason"], "research_scope")
        self.assertEqual(rows["included", "tests/test_external.py"]["rq1_selected"], "False")
        excluded = rows["automatic", "tests/integration/test_io.py"]
        self.assertEqual(excluded["scan_status"], "excluded_from_scan")
        self.assertEqual(excluded["candidate_in_mode"], "False")
        self.assertEqual(excluded["rq1_selected"], "False")
        self.assertEqual(excluded["evidence_mode"], "included")
        self.assertEqual(excluded["pytest_item_scope"], "")
        self.assertEqual(excluded["selection_exclusion_reason"], "scan_scope")
        self.assertEqual(excluded["scan_exclusion_path"], "tests/integration")
        self.assertTrue(excluded["scan_exclusion_reason"])
        self.assertTrue(excluded["scan_exclusion_source"])
        self.assertEqual(rows["manual", "tests/integration/test_io.py"]["candidate_in_mode"], "False")

        provenance = json.loads((self.destination / "test_files_provenance.json").read_text())
        self.assertEqual(provenance["kind"], "derived-discovery-replay")
        self.assertEqual(provenance["rowCount"], len(records))
        self.assertEqual(provenance["csvSha256"], sha256(output.read_bytes()).hexdigest())
        archived = {r["mode"]: r for r in json.loads((self.archive / "summary.json").read_text())}
        for counts in provenance["verifiedCounts"]:
            for key in ("test_candidates", "rq1_selected", "both_detectors", "tree_sitter_only", "pattern_only",
                        "research_scope_excluded_files", "research_scope_rules"):
                self.assertEqual(counts[key], archived[counts["mode"]][key])
        self.assertEqual(self.archive_digests(), self.before)

        data_before = output.read_bytes()
        with self.assertRaisesRegex(FileExistsError, "already exists"):
            export_test_files(self.run_id, wilson_dir=self.wilson)
        self.assertEqual(output.read_bytes(), data_before)
        self.assertEqual(self.archive_digests(), self.before)

    def test_replay_count_mismatch_refuses_to_publish(self):
        original = MatchTreeSitter.discovery_counts

        def mismatched(records):
            values = original(records)
            values["pattern_only"] += 1
            return values

        with patch.object(MatchTreeSitter, "discovery_counts", side_effect=mismatched):
            with self.assertRaisesRegex(ValueError, "Replay differs from saved .*pattern_only"):
                export_test_files(self.run_id, wilson_dir=self.wilson)
        self.assertFalse((self.destination / "test_files.csv").exists())
        self.assertFalse((self.destination / "test_files_provenance.json").exists())
        self.assertEqual(self.archive_digests(), self.before)

    def test_older_policy_replay_requires_original_implementation(self):
        with self.assertRaisesRegex(ValueError, "earlier discovery policy"):
            _settings({"automaticScopePolicy": "airflow-breeze-v1"}, {}, self.wilson)
        self.assertEqual(self.archive_digests(), self.before)


if __name__ == "__main__":
    unittest.main()
