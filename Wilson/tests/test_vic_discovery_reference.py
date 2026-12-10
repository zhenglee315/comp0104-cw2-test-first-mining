"""Independent native Vic references and validated pinned discovery replays."""
import csv
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from Wilson.tests import test_package_pages
from Wilson.web import update_data


AIRFLOW_SHA = "3d1c11431dd33273b5971e257d51225fd2dbf4f2"
ICEBERG_SHA = "c7f78348921410028441d246b044198fc682c805"
NATIVE_COUNTS = {
    "apache-airflow": {"folderFiles": 4312, "nonPython": 235, "excludedPython": 1057,
                       "pythonKept": 3020, "nonTestName": 1033, "detectedTests": 1987},
    "apache-iceberg-python": {"folderFiles": 138, "nonPython": 14, "excludedPython": 29,
                              "pythonKept": 95, "nonTestName": 5, "detectedTests": 90},
}


def write_sources(root):
    """Minimal independent saved CSV fixture, using the source's real column names."""
    folder = root / "Vic/data"
    folder.mkdir(parents=True, exist_ok=True)
    stage = folder / "stage_counts.csv"
    with stage.open("w", encoding="utf-8-sig", newline="") as stream:
        csv.writer(stream).writerows([
            ["step", "stage", "flag", "PyIceberg", "Airflow"],
            ["1", "files in the test folders", "", 138, 4312],
            ["1", "left out", "", 43, 1292],
            ["1", "  not a Python file (test data)", "not_python", 14, 235],
            ["1", "  Python file in a folder the unit tests skip", "skipped_folder", 29, 1057],
            ["1", "Python files kept", "", 95, 3020],
            ["2", "left out: not named like a test", "", 5, 1033],
            ["2", "  __init__.py", "init_file", 0, 841],
            ["2", "  conftest.py", "conftest", 1, 143],
            ["2", "  other Python file (helpers, mocks, test DAGs ...)", "not_test_name", 4, 49],
            ["2", "test files", "", 90, 1987],
            ["3.1", "not part of the discovery reference", "", "ignore", "ignore"],
        ])
    (folder / "repo_info.csv").write_text(
        f"repo,head\nairflow,{AIRFLOW_SHA}\niceberg-python,{ICEBERG_SHA}\n")
    (folder / "summary_by_repo.csv").write_text(
        "repo,tests,pairs,other_internal_field\nAirflow,1987,1864,not_projected\nPyIceberg,90,77,not_projected\n")
    # Even if a private path ledger is present, it must not enter the projection.
    (folder / "airflow_core_links.csv").write_text("test_path\nprivate_test_file.py\n")
    return folder


REPLAY_SOURCE = "web/data/vic_discovery_replay.json"


def write_replay_source(wilson):
    """Build the known pinned aggregate fixture without any upstream clones."""
    from Wilson.scripts.vic_discovery_replay import make_payload, EXPECTED_COUNTS

    destination = wilson / REPLAY_SOURCE
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(json.dumps(make_payload(EXPECTED_COUNTS), indent=2) + "\n", encoding="utf-8")
    return destination


class VicDiscoveryReferenceTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.wilson = self.root / "Wilson"
        self.wilson.mkdir()
        self.source = write_sources(self.root)

    def test_validated_native_stage_counts_and_exact_pin(self):
        reference = update_data._load_vic_discovery_reference(self.wilson)
        self.assertEqual(reference["schemaVersion"], 1)
        self.assertEqual(reference["sourceKind"], "native-vic-aggregate")
        self.assertEqual({key: row["counts"] for key, row in reference["repositories"].items()}, NATIVE_COUNTS)
        self.assertEqual(reference["repositories"]["apache-airflow"]["sha"], AIRFLOW_SHA)
        self.assertEqual(reference["repositories"]["apache-iceberg-python"]["sha"], ICEBERG_SHA)
        self.assertEqual(len(reference["sources"]), 3)
        for source in reference["sources"]:
            content = (self.root / source["path"]).read_bytes()
            self.assertEqual(source["sha256"], hashlib.sha256(content).hexdigest())
            self.assertEqual(source["size"], len(content))
        self.assertNotIn("private_test_file.py", json.dumps(reference))
        self.assertNotIn("not_projected", json.dumps(reference))
        self.assertNotIn("not part of the discovery reference", json.dumps(reference))

    def test_missing_and_invalid_counts_are_unavailable_not_zero(self):
        fixtures = [
            ("stage_counts.csv", b"138,4312", b"138,4313"),
            ("stage_counts.csv", b"5,1033", b"5,1034"),
            ("summary_by_repo.csv", b"90,77", b"89,77"),
            ("repo_info.csv", AIRFLOW_SHA.encode(), b"a"),
            ("stage_counts.csv", b"90,1987", b"90,-1987"),
        ]
        for filename, old, new in fixtures:
            with self.subTest(filename=filename, old=old):
                path = self.source / filename
                original = path.read_bytes()
                self.assertIn(old, original)
                path.write_bytes(original.replace(old, new, 1))
                warnings = []
                self.assertIsNone(update_data._vic_discovery_reference(self.wilson, warn=warnings.append))
                self.assertTrue(warnings)
                path.write_bytes(original)
        (self.source / "repo_info.csv").unlink()
        self.assertIsNone(update_data._vic_discovery_reference(self.wilson))

    def test_duplicate_stage_rows_rejected(self):
        path = self.source / "stage_counts.csv"
        with path.open("ab") as stream:
            stream.write(b"2,test files,,90,1987\r\n")
        self.assertIsNone(update_data._vic_discovery_reference(self.wilson))


class VicDiscoveryPublicPackageTests(unittest.TestCase):
    def test_native_projection_is_public_but_never_source_csv_or_private_path(self):
        # Reuse the site's minimal independent package fixture; it creates no
        # repository clone and does not execute main.py.
        fixture = test_package_pages.PackagePagesTests(
            "test_exact_site_only_and_source_links_use_published_commit")
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        folder = write_sources(fixture.root)
        data = update_data.refresh_report(wilson_dir=fixture.wilson)
        self.assertEqual(data["vicDiscoveryReference"]["repositories"]["apache-airflow"]["counts"],
                         NATIVE_COUNTS["apache-airflow"])
        files = fixture.package()
        self.assertFalse(any(path.startswith("Vic/") for path in files))
        hosted = test_package_pages.package_pages._snapshot(fixture.output / "web/data.js", "RQ1_DATA")
        self.assertEqual(hosted["vicDiscoveryReference"], data["vicDiscoveryReference"])
        source = fixture.output / "web/data.js"
        self.assertNotIn("private_test_file.py", source.read_text())
        # A changed input must cause a fresh adapter even if stage values are
        # unchanged, just like the archived summary download's byte digest.
        summary = folder / "summary_by_repo.csv"
        summary.write_bytes(summary.read_bytes().replace(b"not_projected", b"reworded"))
        for path in sorted(fixture.output.rglob("*"), reverse=True):
            if path.is_file():
                path.unlink()
            elif path.is_dir():
                path.rmdir()
        with self.assertRaisesRegex(ValueError, "Native Vic discovery reference differs"):
            fixture.package()


class VicDiscoveryReplayTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.wilson = self.root / "Wilson"
        self.wilson.mkdir()

    def test_independent_replay_provenance_without_clones(self):
        native = write_sources(self.root)
        original_native = {path: path.read_bytes() for path in native.iterdir()}
        source = write_replay_source(self.wilson)
        replay = update_data._load_vic_discovery_replay(self.wilson)
        self.assertEqual(replay["schemaVersion"], 1)
        self.assertEqual(replay["sourceKind"], "vic-style-runner-replay")
        self.assertEqual(replay["source"], REPLAY_SOURCE)
        self.assertEqual(set(replay["repositories"]), {"apache-airflow", "apache-iceberg-python", "apache-libcloud",
                                                       "apache-burr", "apache-superset"})
        # A same-count replay at a different pin remains independent of the
        # original Vic reference's revision and provenance.
        self.assertNotEqual(replay["repositories"]["apache-iceberg-python"]["sha"], ICEBERG_SHA)
        self.assertEqual(replay["repositories"]["apache-libcloud"]["counts"], {
            "folderFiles": 2395, "nonPython": 2246, "excludedPython": 2,
            "pythonKept": 147, "nonTestName": 11, "detectedTests": 136})
        saved = source.read_bytes()
        self.assertEqual(replay["sources"], [{"path": "Wilson/" + REPLAY_SOURCE,
                                              "sha256": hashlib.sha256(saved).hexdigest(), "size": len(saved)}])
        self.assertEqual({key: row["counts"] for key, row in update_data._load_vic_discovery_reference(self.wilson)["repositories"].items()},
                         NATIVE_COUNTS)
        self.assertEqual({path: path.read_bytes() for path in native.iterdir()}, original_native)
        self.assertNotIn("private_test_file.py", json.dumps(replay))

    def test_missing_or_invalid_replay_unavailable_not_zero(self):
        warnings = []
        self.assertIsNone(update_data._vic_discovery_replay(self.wilson, warn=warnings.append))
        self.assertFalse(warnings)
        source = write_replay_source(self.wilson)
        saved = source.read_bytes()
        for variant in ("counts", "pin", "raw-paths"):
            with self.subTest(variant=variant):
                bad = json.loads(saved)
                libcloud = bad["repositories"]["apache-libcloud"]
                if variant == "counts":
                    libcloud["counts"]["detectedTests"] += 1
                elif variant == "pin":
                    libcloud["sha"] = "b" * 40
                else:
                    libcloud["testPaths"] = ["private_test_file.py"]
                source.write_text(json.dumps(bad), encoding="utf-8")
                warnings.clear()
                self.assertIsNone(update_data._vic_discovery_replay(self.wilson, warn=warnings.append))
                self.assertTrue(warnings)
        source.write_bytes(saved)
        link_target = source.with_name("source.json")
        source.rename(link_target)
        source.symlink_to(link_target)
        self.assertIsNone(update_data._vic_discovery_replay(self.wilson))


class VicDiscoveryReplayPublicPackageTests(unittest.TestCase):
    def setUp(self):
        self.site = test_package_pages.PackagePagesTests("test_exact_site_only_and_source_links_use_published_commit")
        self.site.setUp()
        self.addCleanup(self.site.doCleanups)
        self.native = write_sources(self.site.root)
        self.source = write_replay_source(self.site.wilson)
        self.data = update_data.refresh_report(wilson_dir=self.site.wilson)

    def test_pages_packages_only_exact_public_aggregate_replay(self):
        self.site.write("Wilson/results/vic-discovery/private_paths.csv", "path\nprivate_test_file.py\n")
        files = self.site.package()
        self.assertIn(REPLAY_SOURCE, files)
        self.assertFalse(any(path.startswith("Vic/") or path.endswith("private_paths.csv") for path in files))
        self.assertEqual((self.site.output / REPLAY_SOURCE).read_bytes(), self.source.read_bytes())
        hosted = test_package_pages.package_pages._snapshot(self.site.output / "web/data.js", "RQ1_DATA")
        self.assertEqual(hosted["vicDiscoveryReference"], self.data["vicDiscoveryReference"])
        self.assertEqual(hosted["vicDiscoveryReplay"], self.data["vicDiscoveryReplay"])
        self.assertNotIn("private_test_file.py", json.dumps(hosted))

    def test_replay_byte_change_or_missing_artifact_rejects_stale_adapter(self):
        saved = self.source.read_bytes()
        # Semantically identical bytes must still reconcile provenance.
        self.source.write_text(json.dumps(json.loads(saved), indent=4), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "Vic-style discovery replay differs from data.js"):
            self.site.package()
        self.assertFalse(self.site.output.exists())
        self.source.unlink()
        with self.assertRaisesRegex(ValueError, "Vic-style discovery replay differs from data.js"):
            self.site.package()
        refreshed = update_data.refresh_report(wilson_dir=self.site.wilson)
        self.assertIsNone(refreshed["vicDiscoveryReplay"])
        self.assertNotIn(REPLAY_SOURCE, self.site.package())

    def test_malformed_replay_rejected_even_after_local_refresh(self):
        self.source.write_text("not json", encoding="utf-8")
        refreshed = update_data.refresh_report(wilson_dir=self.site.wilson)
        self.assertIsNone(refreshed["vicDiscoveryReplay"])
        with self.assertRaisesRegex(ValueError, "Invalid Vic-style discovery replay"):
            self.site.package()
        self.assertFalse(self.site.output.exists())


if __name__ == "__main__":
    unittest.main()
