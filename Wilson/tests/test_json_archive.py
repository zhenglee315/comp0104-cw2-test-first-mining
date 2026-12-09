"""Versioned run snapshots retain the exact generated artifacts and chart values."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import matplotlib
matplotlib.use("Agg")
from matplotlib import pyplot as plt

from COMMON.tools_json import JsonRunArchive, normalize_json
from Wilson.scripts.repository_analysis import RepositoryAnalysis
from Wilson.tests.test_language_scope import commit, git


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


class JsonRunArchiveTest(unittest.TestCase):
    def test_concurrent_version_allocation_and_index(self):
        stamp = datetime(2026, 12, 9, 10, tzinfo=timezone.utc)
        with TemporaryDirectory() as folder:
            root = Path(folder) / "archive"
            archive = JsonRunArchive(root)

            def publish(value):
                return archive.publish(
                    payload={"value": value}, documents={"summary.json": [value]},
                    catalog={"category": "research"}, created_at=stamp, completed_at=stamp,
                )

            with ThreadPoolExecutor(max_workers=2) as pool:
                paths = list(pool.map(publish, (1, 2)))
            self.assertEqual({path.name for path in paths}, {"2026_12_09_v001", "2026_12_09_v002"})
            index = read_json(root / "index.json")
            self.assertEqual(len(index["runs"]), 2)
            self.assertEqual(index["latestId"], index["runs"][0]["runId"])
            for run in index["runs"]:
                directory = root / run["runId"]
                manifest = read_json(directory / "manifest.json")
                self.assertEqual(manifest["runId"], run["runId"])
                for artifact in manifest["artifacts"]:
                    content = (directory / artifact["path"]).read_bytes()
                    self.assertEqual(artifact["size"], len(content))
                    self.assertEqual(artifact["sha256"], sha256(content).hexdigest())

    def test_rejected_archive_preserves_existing_index_and_contents(self):
        with TemporaryDirectory() as folder:
            archive = JsonRunArchive(folder)
            complete = archive.publish(payload={"value": 1})
            index = Path(folder) / "index.json"
            before = index.read_bytes()
            with self.assertRaises(ValueError):
                archive.publish(payload={"value": float("nan")})
            with self.assertRaises(ValueError):
                archive.publish(payload={}, documents={"../escape.json": {}})
            with self.assertRaises(FileNotFoundError):
                archive.publish(payload={}, files={"missing.csv": Path(folder) / "missing.csv"})
            self.assertEqual(index.read_bytes(), before)
            self.assertEqual(read_json(complete / "run.json")["value"], 1)
            self.assertEqual([path for path in Path(folder).glob(".run-*")], [])
            self.assertEqual(normalize_json({"ordered": (True, None, 0), "set": {2, 1}}),
                             {"ordered": [True, None, 0], "set": [1, 2]})


class RepositoryArchiveTest(unittest.TestCase):
    def tearDown(self):
        plt.close("all")

    def test_two_method_run_retains_primary_counts_and_archives_baseline(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            repo = root / "repo"
            repo.mkdir()
            git(repo, "init", "-q")
            commit(repo, {"src/reader.py": "def read(): return True\n"})
            pin = commit(repo, {
                "tests/test_reader.py": "from src.reader import read\ndef test_read(): assert read()\n",
                "tests/test_other.py": "def test_other(): assert True\n",
            })
            shared = dict(repo={"example": repo}, revision=pin, languages=["python"],
                          target_basis="origin", max_workers=1, patterns=["test_*.py"],
                          test_folders=["tests"])
            archive = root / "web/data"
            primary = RepositoryAnalysis(**shared)
            primary.run(csv_summary=True, csv_RQ1=True, output_dir=root / "results", json_output_dir=archive)
            old_rows = read_json(primary.last_run_archive / "summary.json")
            comparison = RepositoryAnalysis(**shared, name_baseline=True,
                                             name_baseline_source_folders=["src"])
            comparison.run(csv_summary=True, csv_RQ1=True, csv_pairs=True,
                           output_dir=root / "results", json_output_dir=archive)
            saved = comparison.last_run_archive
            new_rows = read_json(saved / "summary.json")
            for row, old in zip(new_rows, old_rows, strict=True):
                baseline = row["rq1_name_baseline"]
                self.assertEqual({k: v for k, v in row.items() if k != "rq1_name_baseline"}, old)
                self.assertEqual((baseline["selected"], baseline["linked"], baseline["unmatched"]), (2, 1, 1))
                self.assertEqual(baseline["after"], 1)
            pairs = read_json(saved / "pairs.json")
            self.assertTrue(all(isinstance(row["name_baseline"], dict) for row in pairs))
            self.assertTrue(read_json(saved / "manifest.json")["metadata"]["nameBaseline"]["enabled"])
            from Wilson.web.update_data import _archive_run
            entry = read_json(archive / "index.json")["runs"][0]
            validated, public_files = _archive_run(root.resolve(), entry)
            self.assertEqual(validated["rows"], new_rows)
            self.assertFalse(any(path.endswith(("pairs.csv", "pairs.json")) for path in public_files))

    def test_complete_run_captures_every_chart_and_csv_without_recomputing(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            repo = root / "repo"
            repo.mkdir()
            git(repo, "init", "-q")
            commit(repo, {
                "reader.py": "def read(): return True\n",
                "Main.java": "class Main {}\n",
                "README.md": "Test fixtures\n",
            })
            pin = commit(repo, {
                "tests/test_reader.py": "from reader import read\ndef test_read():\n    assert read()\n",
                "tests/integration/test_other.py": "def test_other():\n    assert True\n",
            })
            analysis = RepositoryAnalysis(
                repo_path=repo, revision=pin, languages=["python"], target_basis="snapshot",
                patterns=["test_*.py"], test_folders=["tests"], allow_fetch=False,
            )
            output = root / "results"
            history = root / "web" / "data"
            with (patch.object(analysis, "language_composition", wraps=analysis.language_composition) as composition,
                  patch.object(analysis, "_compare_rq1", wraps=analysis._compare_rq1) as rq1):
                result = analysis.run(
                    csv_summary=True, csv_RQ1=True, csv_pairs=True, output_dir=output,
                    draw_languages=True, draw_files=True, draw_exclusions=True, draw_test_exclusions=True,
                    draw_rq1_matching=True, draw_rq1_timing=True,
                    manual_exclude_folders=["tests/integration"], json_output_dir=history,
                )
                composition.assert_called_once()
                rq1.assert_called_once()
            self.assertTrue(result)
            folder = analysis.last_run_archive
            run = read_json(folder / "run.json")
            self.assertEqual(run["languages"], ["python"])
            self.assertEqual(run["repositories"], [{"repo": "repo", "sha": pin}])
            self.assertTrue(run["rq1Complete"])
            self.assertEqual(run["rows"], read_json(folder / "summary.json"))
            self.assertEqual((folder / "summary.csv").read_bytes(), (output / "summary.csv").read_bytes())
            self.assertEqual((folder / "pairs.csv").read_bytes(), (output / "pairs.csv").read_bytes())
            self.assertTrue(read_json(folder / "pairs.json"))
            self.assertTrue(all(isinstance(row["module_paths"], list) for row in read_json(folder / "pairs.json")))
            figures = {figure["id"]: figure for figure in run["figures"]}
            self.assertEqual(set(figures), {"languages", "files", "exclusions", "test_exclusions",
                                            "rq1_matching", "rq1_timing"})
            for figure in figures.values():
                self.assertEqual(figure["data"], read_json(folder / figure["dataSource"]))
                self.assertTrue((folder / figure["src"]).read_bytes().startswith(b"\x89PNG"))
            composition_data = figures["languages"]["data"]["rows"][0]
            self.assertEqual(composition_data["values"], {"python": 3, "java": 1, "other": 1})
            self.assertEqual(composition_data["total"], 5)
            summary = {row["mode"]: row for row in run["rows"]}
            for row in figures["rq1_matching"]["data"]["rows"]:
                self.assertEqual(row["total"], summary[row["mode"]]["rq1_selected"])
            for row in figures["rq1_timing"]["data"]["rows"]:
                self.assertEqual(row["values"], summary[row["mode"]]["rq1_timing_by_match"][row["matchStatus"]])
            from Wilson.web.update_data import _archive_run
            entry = read_json(history / "index.json")["runs"][0]
            validated, public_files = _archive_run(root.resolve(), entry)
            self.assertTrue(validated["rq1Complete"])
            self.assertEqual(validated["rows"], run["rows"])
            self.assertFalse(any(path.endswith(("pairs.csv", "pairs.json")) for path in public_files))
            first = (folder / "run.json").read_bytes()
            analysis.run(csv_summary=True, output_dir=output, json_output_dir=history)
            second = analysis.last_run_archive
            self.assertNotEqual(folder, second)
            self.assertEqual((folder / "run.json").read_bytes(), first)
            partial = read_json(second / "run.json")
            self.assertFalse(partial["rq1Complete"])
            self.assertEqual(partial["figures"], [])
            self.assertFalse((second / "pairs.csv").exists())

    def test_chart_only_run_keeps_chart_and_does_not_copy_stale_csv(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            analysis = RepositoryAnalysis(
                repo="example", contents=[("service.py", "def ready(): return True"),
                                          ("tests/test_service.py", "def test_ready():\n    assert True\n")],
                languages=["python"], exclude_folders=[],
            )
            output = root / "results"
            output.mkdir()
            (output / "summary.csv").write_text("stale report\n", encoding="utf-8")
            analysis.run(draw_files=True, output_dir=output, json_output_dir=root / "data")
            saved = analysis.last_run_archive
            run = read_json(saved / "run.json")
            self.assertFalse(run["rq1Complete"])
            self.assertIsNone(run["source"])
            self.assertEqual(run["rows"], [])
            self.assertFalse((saved / "summary.csv").exists())
            self.assertEqual([figure["id"] for figure in run["figures"]], ["files"])
            self.assertEqual(run["figures"][0]["data"]["rows"][0]["total"], 2)
            self.assertEqual((output / "summary.csv").read_text(), "stale report\n")


if __name__ == "__main__":
    unittest.main()
