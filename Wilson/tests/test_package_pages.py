"""The Pages build publishes only the explicit static dependencies of a saved run."""
import csv
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from Wilson.tests import test_web_data
from Wilson.web import package_pages, update_data


class PackagePagesTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.wilson = self.root / "Wilson"
        self.output = self.root / "artifact"
        self.write("Wilson/index.html", '<link rel="stylesheet" href="web/styles.css">'
                   '<script src="web/data.js"></script><script src="web/flow_data.js"></script>'
                   '<script src="web/methodology.js"></script>'
                   '<a href="scripts/main.py">Source</a><a href=".agent">Instructions</a>')
        self.write("Wilson/.agent", "Not part of the artifact")
        self.write("Wilson/scripts/main.py", 'analysis = RepositoryAnalysis(repo=["sample"], target_basis="origin")\n')
        self.write("COMMON/tools_repo.py", "Source is not copied")
        self.write("Wilson/web/styles.css", "body { color: black; }")
        self.write("Wilson/web/methodology.js", 'links([["../COMMON/tools_repo.py", "Source"]]);'
                   'const evidence = [["tests/upstream_test.py", 12, 18]];')
        self.write("Wilson/web/flow_data.js", 'window.RQ1_FLOW_DATA = {"repos":[]};\n')
        for path in package_pages._BOOTSTRAP_NOTICES:
            self.write(f"Wilson/{path}", "Vendor notice")
        source = self.wilson / "results/origin/summary.csv"
        source.parent.mkdir(parents=True)
        rows = [test_web_data.WebDataTests.row(mode) for mode in ("included", "automatic", "manual")]
        with source.open("w", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=rows[0].keys())
            writer.writeheader()
            writer.writerows(rows)
        self.write("Wilson/results/origin/test_file_counts.png", "Chart")
        self.write("Wilson/results/origin/test_discovery_files.html", "Raw scan must not be published")
        self.write("Wilson/results/unused.txt", "Unrelated report")
        self.write("Wilson/web/update_data.py", "Generator must not be published")
        self.write("data/sample/upstream.git/config", "Never published")
        update_data.refresh_report(wilson_dir=self.wilson)

    def write(self, relative, text):
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def package(self):
        return package_pages.package_pages(self.output, repository="example/project", revision="a" * 40,
                                          wilson_dir=self.wilson)

    def test_exact_site_only_and_source_links_use_published_commit(self):
        files = self.package()
        self.assertEqual(set(files), {".nojekyll", "index.html", "web/styles.css", "web/data.js", "web/flow_data.js",
                                     "web/methodology.js", *package_pages._BOOTSTRAP_NOTICES,
                                     "results/origin/summary.csv", "results/origin/test_file_counts.png"})
        self.assertEqual(set(files), {path.relative_to(self.output).as_posix()
                                     for path in self.output.rglob("*") if path.is_file()})
        repo_url = f"https://github.com/example/project/blob/{'a' * 40}"
        html = (self.output / "index.html").read_text(encoding="utf-8")
        self.assertIn(f'{repo_url}/Wilson/scripts/main.py', html)
        self.assertIn(f'{repo_url}/Wilson/.agent', html)
        self.assertIn(f'{repo_url}/COMMON/tools_repo.py',
                      (self.output / "web/methodology.js").read_text(encoding="utf-8"))
        self.assertIn('["tests/upstream_test.py", 12, 18]',
                      (self.output / "web/methodology.js").read_text(encoding="utf-8"))
        self.assertEqual((self.output / "web/data.js").read_bytes(), (self.wilson / "web/data.js").read_bytes())

    def test_replaced_summary_requires_regenerated_data(self):
        path = self.wilson / "results/origin/summary.csv"
        path.write_text(path.read_text(encoding="utf-8").replace("sample,", "changed,"), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "differs from data.js"):
            self.package()
        self.assertFalse(self.output.exists())

    def test_byte_changed_csv_download_rejects_even_equivalent_rows(self):
        source = self.wilson / "results/origin/summary.csv"
        original = source.read_bytes()
        self.assertIn(b"\r\n", original)
        source.write_bytes(original.replace(b"\r\n", b"\n"))
        with self.assertRaisesRegex(ValueError, "Original CSV download"):
            self.package()

    def test_replaced_available_figure_requires_regenerated_data(self):
        self.write("Wilson/results/origin/test_file_counts.png", "Different chart")
        with self.assertRaisesRegex(ValueError, "differs from data.js"):
            self.package()
        self.assertFalse(self.output.exists())

    def test_missing_referenced_asset_fails_instead_of_broken_website(self):
        (self.wilson / "web/styles.css").unlink()
        with self.assertRaisesRegex(ValueError, "Missing or symlinked website dependency"):
            self.package()

    def test_manifest_path_cannot_escape_website(self):
        data = self.wilson / "web/data.js"
        data.write_text(data.read_text(encoding="utf-8").replace(
            "results/origin/summary.csv", "results/../../private.csv"), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "Unsafe or unexpected artifact path"):
            self.package()

    def test_archived_site_copy_includes_versioned_data_but_not_private_pair_details(self):
        source = self.wilson / "results/origin/summary.csv"
        archived = test_web_data.archive_fixture(self.wilson, "2026_12_09_v001", summary=source,
                                                pairs=True)
        partial = test_web_data.archive_fixture(self.wilson, "2026_12_09_v002", complete=False)
        self.write("Wilson/web/data/unrelated.txt", "Never copied")
        self.write("Wilson/web/data/2026_12_09_v001/internal.txt", "Never copied")
        local = update_data.refresh_report(wilson_dir=self.wilson)
        self.assertTrue(local["datasets"][0].get("pairsSource"))
        files = set(self.package())
        self.assertIn("web/data/index.json", files)
        for directory in (archived, partial):
            for name in ("manifest.json", "run.json", "figures/figure_0.json", "figures/figure_0.png"):
                relative = (directory / name).relative_to(self.wilson).as_posix()
                self.assertIn(relative, files)
                self.assertEqual((self.output / relative).read_bytes(), (directory / name).read_bytes())
        self.assertIn("web/data/2026_12_09_v001/summary.csv", files)
        self.assertIn("web/data/2026_12_09_v001/summary.json", files)
        self.assertFalse(any(path.endswith(("pairs.csv", "pairs.json", "internal.txt", "unrelated.txt")) for path in files))
        self.assertNotIn("results/origin/summary.csv", files)  # Duplicate of the archived version.
        hosted = package_pages._snapshot(self.output / "web/data.js", "RQ1_DATA")
        self.assertNotIn("pairsSource", hosted["datasets"][0])
        self.assertTrue(hosted["datasets"][0]["pairsLocalOnly"])
        self.assertIn("pairsSource", local["datasets"][0])  # Private source is unchanged.
        self.assertEqual(hosted["datasets"][0]["rows"], local["datasets"][0]["rows"])

    def test_baseline_only_archive_is_shareable_without_private_pair_details(self):
        source = self.wilson / "results/baseline/python/summary.csv"
        source.parent.mkdir(parents=True)
        rows = [test_web_data.WebDataTests.row(mode, basis="snapshot", languages=["python"])
                for mode in ("included", "automatic", "manual")]
        test_web_data.WebDataTests.baseline_only_rows(rows)
        with source.open("w", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=rows[0].keys())
            writer.writeheader()
            writer.writerows(rows)
        archived = test_web_data.archive_fixture(
            self.wilson, "2026_12_09_v001", summary=source, basis="snapshot", languages=["python"],
            complete=False, requested_methods=["baseline"], completed_methods=["baseline"], pairs=True)
        local = update_data.refresh_report(wilson_dir=self.wilson)
        self.assertEqual(local["partialRuns"][0]["status"], "baseline-complete")
        files = self.package()
        prefix = archived.relative_to(self.wilson).as_posix()
        self.assertIn(f"{prefix}/summary.json", files)
        self.assertNotIn("results/baseline/python/summary.csv", files)
        self.assertFalse(any(path.endswith(("pairs.csv","pairs.json")) for path in files))
        hosted = package_pages._snapshot(self.output / "web/data.js", "RQ1_DATA")
        self.assertEqual(hosted["partialRuns"][0]["completedMethods"], ["baseline"])
        self.assertTrue(hosted["partialRuns"][0]["pairsLocalOnly"])

    def test_changed_archive_index_requires_a_new_adapter(self):
        source = self.wilson / "results/origin/summary.csv"
        test_web_data.archive_fixture(self.wilson, "2026_12_09_v001", summary=source)
        update_data.refresh_report(wilson_dir=self.wilson)
        test_web_data.archive_fixture(self.wilson, "2026_12_09_v002", summary=source)
        with self.assertRaisesRegex(ValueError, "Archive index differs from data.js"):
            self.package()

    def test_uploaded_immutable_run_does_not_require_duplicate_conventional_copy(self):
        source = self.wilson / "results/origin/summary.csv"
        test_web_data.archive_fixture(self.wilson, "2026_12_09_v001", summary=source)
        update_data.refresh_report(wilson_dir=self.wilson)
        # Simulate a Git checkout containing only the immutable version and
        # generated adapter; users need not upload the conventional duplicate.
        source.unlink()
        files = self.package()
        self.assertIn("web/data/2026_12_09_v001/summary.csv", files)
        self.assertNotIn("results/origin/summary.csv", files)

    def test_uploaded_immutable_run_ignores_stale_conventional_checkout_copy(self):
        source = self.wilson / "results/origin/summary.csv"
        test_web_data.archive_fixture(self.wilson, "2026_12_09_v001", summary=source)
        update_data.refresh_report(wilson_dir=self.wilson)
        # The previous tracked convenience copy may remain unchanged remotely
        # while the new immutable archive and browser adapter are uploaded.
        source.write_text("old,unrelated,summary\n1,2,3\n", encoding="utf-8")
        files = self.package()
        self.assertIn("web/data/2026_12_09_v001/summary.csv", files)
        self.assertNotIn("results/origin/summary.csv", files)

    def test_corrupt_archive_manifest_rejected_even_when_adapter_is_stale(self):
        source = self.wilson / "results/origin/summary.csv"
        directory = test_web_data.archive_fixture(self.wilson, "2026_12_09_v001", summary=source)
        update_data.refresh_report(wilson_dir=self.wilson)
        manifest = directory / "manifest.json"
        payload = json.loads(manifest.read_text())
        payload["artifacts"][0]["path"] = "../../internal.json"
        manifest.write_text(json.dumps(payload), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "Unsafe or invalid archive artifact"):
            self.package()


if __name__ == "__main__":
    unittest.main()
