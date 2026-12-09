"""The Pages build publishes only the explicit static dependencies of a saved run."""
import csv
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
        self.write("Wilson/web/methodology.js", 'links([["../COMMON/tools_repo.py", "Source"]])')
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
        self.assertEqual((self.output / "web/data.js").read_bytes(), (self.wilson / "web/data.js").read_bytes())

    def test_replaced_summary_requires_regenerated_data(self):
        path = self.wilson / "results/origin/summary.csv"
        path.write_text(path.read_text(encoding="utf-8").replace("sample,", "changed,"), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "differs from data.js"):
            self.package()
        self.assertFalse(self.output.exists())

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


if __name__ == "__main__":
    unittest.main()
