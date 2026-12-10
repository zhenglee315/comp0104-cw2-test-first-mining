"""Versioned run snapshots retain the exact generated artifacts and chart values."""
import csv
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
from COMMON.tools_repo import RepoTestAnalysis
from Wilson.scripts.repository_analysis import RepositoryAnalysis
from Wilson.web.update_data import AUTOMATIC_SCOPE_POLICY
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

    def test_independent_stage_csv_flags_and_exact_partial_archives(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            repo = root / "repo"
            repo.mkdir()
            git(repo, "init", "-q")
            commit(repo, {"reader.py": "def read(): return True\n"})
            pin = commit(repo, {"tests/test_reader.py": "from reader import read\ndef test_read(): assert read()\n",
                                "tests/test_other.py": "def test_other(): assert True\n"})
            analysis = RepositoryAnalysis(repo_path=repo, revision=pin, languages=["python"],
                                          target_basis="origin", methods=["assertion", "baseline"],
                                          patterns=["test_*.py"], test_folders=["tests"], allow_fetch=False)
            history = root / "web/data"
            flags = {"discovery": "csv_discovery", "pairing": "csv_pairing", "timing": "csv_timing",
                     "summary": "csv_method_summary"}
            filenames = {"discovery": "discovery.csv", "pairing": "pairing.csv", "timing": "timing.csv",
                         "summary": "method_summary.csv"}
            for stage, flag in flags.items():
                with self.subTest(stage=stage):
                    output = root / stage
                    with patch.object(analysis, "_compare_rq1", wraps=analysis._compare_rq1) as compare:
                        analysis.run(**{flag: True}, output_dir=output, json_output_dir=history)
                        if stage == "discovery":
                            compare.assert_not_called()
                        else:
                            compare.assert_called_once()
                            self.assertEqual(compare.call_args.args[2], stage in ("pairing", "timing"))
                    saved = analysis.last_run_archive
                    filename = filenames[stage]
                    self.assertEqual({p.name for p in output.iterdir()}, {filename})
                    self.assertEqual({p.name for p in saved.iterdir()}, {filename, "run.json", "manifest.json"})
                    run = read_json(saved / "run.json")
                    self.assertEqual(run["stageCsvSources"], {stage: filename})
                    self.assertFalse(run["rq1Complete"])
                    self.assertEqual(run["requestedMethods"], ["assertion", "baseline"])
                    self.assertEqual(run["completedMethods"], [])
                    self.assertIsNone(run["source"])
                    self.assertEqual(run["rows"], [])
                    self.assertNotIn("pairsSource", run)
                    self.assertNotIn("testFilesSource", run)
                    original = (saved / filename).read_bytes()
                    self.assertEqual(original, (output / filename).read_bytes())
                    manifest = read_json(saved / "manifest.json")
                    metadata = manifest["metadata"]
                    self.assertFalse(metadata["outputs"]["csv_pairs"])
                    self.assertFalse(metadata["outputs"]["csv_test_files"])
                    for key, state in flags.items():
                        self.assertEqual(metadata["outputs"][state], key == stage)
                    artifact = next(item for item in manifest["artifacts"] if item["path"] == filename)
                    self.assertEqual(artifact["size"], len(original))
                    self.assertEqual(artifact["sha256"], sha256(original).hexdigest())
                    from Wilson.web.update_data import _archive_run
                    entry = read_json(history / "index.json")["runs"][0]
                    dataset, public = _archive_run(root.resolve(), entry)
                    self.assertEqual(dataset["stageCsvSources"], {stage: f"web/data/{saved.name}/{filename}"})
                    self.assertFalse(dataset["rq1Complete"])
                    self.assertFalse(any(path.endswith("/" + filename) for path in public))
                    with (saved / filename).open(encoding="utf-8-sig", newline="") as stream:
                        rows = list(csv.DictReader(stream))
                    self.assertGreater(len(rows), 0)
                    pins = {row["snapshot_sha"] for row in rows}
                    expected_pins = {pin, f"repo: {pin}"} if stage == "summary" else {pin}
                    self.assertEqual(pins, expected_pins)
                    self.assertEqual({row["mode"] for row in rows}, {"included", "automatic", "manual"})
                    self.assertEqual({row["run_id"] for row in rows}, {""})

    def test_separate_method_figures_and_baseline_only_archive(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            repo = root / "repo"
            repo.mkdir()
            git(repo, "init", "-q")
            commit(repo, {"tests/test_reader.py": "def test_read(): assert True\n"})
            pin = commit(repo, {"reader.py": "def read(): return True\n"})
            history = root / "web/data"
            common = dict(repo_path=repo, revision=pin, languages=["python"], target_basis="origin",
                          patterns=["test_*.py"], test_folders=["tests"], allow_fetch=False)
            for methods, expected in [
                (["baseline"], {"baseline_matching", "baseline_timing"}),
                (["assertion"], {"rq1_matching", "rq1_timing"}),
                (["assertion", "baseline"], {"rq1_matching", "rq1_timing", "baseline_matching",
                                            "baseline_timing"}),
            ]:
                with self.subTest(methods=methods):
                    analysis = RepositoryAnalysis(**common, methods=methods)
                    output = root / "-".join(methods)
                    analysis.run(csv_summary=True, csv_RQ1=True, csv_pairs=True,
                                 output_dir=output, json_output_dir=history,
                                 draw_rq1_matching=True, draw_rq1_timing=True)
                    saved = analysis.last_run_archive
                    run = read_json(saved / "run.json")
                    self.assertEqual(run["requestedMethods"], methods)
                    self.assertEqual(run["completedMethods"], methods)
                    self.assertEqual(run["rq1Complete"], "assertion" in methods)
                    self.assertEqual(run["targetBasis"], "origin" if "assertion" in methods else "snapshot")
                    expected_basis = {("baseline",): "baseline", ("assertion",): "assertion/origin",
                                      ("assertion", "baseline"): "origin"}[tuple(methods)]
                    self.assertEqual(analysis.output_basis, expected_basis)
                    self.assertEqual({fig["id"] for fig in run["figures"]}, expected)
                    for fig in run["figures"]:
                        self.assertEqual(fig["data"], read_json(saved / fig["dataSource"]))
                        self.assertTrue((saved / fig["src"]).read_bytes().startswith(b"\x89PNG"))
                    self.assertEqual(len(list(output.glob("*.png"))), len(expected))
                    metadata = read_json(saved / "manifest.json")["metadata"]
                    self.assertEqual(metadata["requestedMethods"], methods)
                    self.assertEqual(metadata["completedMethods"], methods)
                    self.assertEqual(metadata["automaticScopePolicy"], AUTOMATIC_SCOPE_POLICY)
                    self.assertEqual(run["automaticScopePolicy"], AUTOMATIC_SCOPE_POLICY)
                    for fig_id in ("rq1_matching", "rq1_timing", "baseline_matching", "baseline_timing"):
                        self.assertEqual(metadata["outputs"]["draw_" + fig_id], fig_id in expected)
                    from Wilson.web.update_data import _archive_run
                    entry = read_json(history / "index.json")["runs"][0]
                    self.assertEqual(entry["completedMethods"], methods)
                    self.assertEqual(entry["automaticScopePolicy"], AUTOMATIC_SCOPE_POLICY)
                    validate, public = _archive_run(root.resolve(), entry)
                    self.assertEqual(validate["rows"], run["rows"])
                    self.assertEqual(validate["automaticScopePolicy"], AUTOMATIC_SCOPE_POLICY)
                    self.assertFalse(any(path.endswith(("pairs.csv", "pairs.json", "test_files.csv")) for path in public))
                    from Wilson.web.export_audit_data import register_audits
                    register_audits(root.resolve(), [validate], warn=self.fail)
                    self.assertEqual(validate["auditAvailability"],
                                     {"discovery": True, "pairs": True, "timing": True})
                    if "baseline" in methods:
                        self.assertEqual(metadata["nameBaseline"]["schemaVersion"], 2)
                        self.assertEqual(metadata["nameBaseline"]["method"], "vic-name-code-v2")
                        self.assertEqual(validate["nameBaselineSchemaVersion"], 2)
                        self.assertEqual(validate["nameBaselinePolicy"], "vic-name-code-v2")
                        for row in run["rows"]:
                            self.assertEqual(set(row["rq1_name_baseline"]["rule_counts"]),
                                             {"same_name", "test_init", "name_as_path", "drop_last_word", "similar_name"})
                        for row in read_json(saved / "pairs.json"):
                            self.assertIn("former_name_status", row["name_baseline"])
                            self.assertIn("candidates", row["name_baseline"])
                    else:
                        self.assertNotIn("nameBaselineSchemaVersion", validate)
                    if methods == ["baseline"]:
                        for row in run["rows"]:
                            self.assertEqual(row["rq1_status"], "baseline_compared")
                            self.assertTrue(all(row.get(field) is None for field in RepoTestAnalysis.TIMING_FIELDS))
                        for row in read_json(saved / "pairs.json"):
                            self.assertIsNone(row["match_status"])
                            self.assertIsInstance(row["name_baseline"], dict)
                    if "baseline" not in methods:
                        self.assertTrue(all("rq1_name_baseline" not in row for row in run["rows"]))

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
            self.assertFalse(any(path.endswith(("pairs.csv", "pairs.json", "test_files.csv")) for path in public_files))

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
                    csv_discovery=True, csv_pairing=True, csv_timing=True, csv_method_summary=True,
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
            stage_sources = {"discovery": "discovery.csv", "pairing": "pairing.csv", "timing": "timing.csv",
                             "summary": "method_summary.csv"}
            self.assertEqual(run["stageCsvSources"], stage_sources)
            for filename in stage_sources.values():
                self.assertEqual((folder / filename).read_bytes(), (output / filename).read_bytes())
            self.assertEqual(run["testFilesSource"], "test_files.csv")
            self.assertTrue(read_json(folder / "manifest.json")["metadata"]["outputs"]["csv_test_files"])
            self.assertEqual((folder / "test_files.csv").read_bytes(),
                             (output / "test_files.csv").read_bytes())
            with (folder / "test_files.csv").open(encoding="utf-8-sig", newline="") as stream:
                discovery = list(csv.DictReader(stream))
            self.assertEqual(len(discovery), 6)
            self.assertEqual({row["source_run_id"] for row in discovery}, {""})
            self.assertEqual({row["snapshot_sha"] for row in discovery}, {pin})
            by_mode_path = {(row["mode"], row["test_path"]): row for row in discovery}
            excluded = by_mode_path["manual", "tests/integration/test_other.py"]
            self.assertEqual(excluded["candidate_in_mode"], "False")
            self.assertEqual(excluded["rq1_selected"], "False")
            self.assertEqual(excluded["evidence_mode"], "included")
            self.assertEqual(excluded["selection_exclusion_reason"], "scan_scope")
            self.assertEqual(excluded["scan_exclusion_path"], "tests/integration")
            self.assertTrue(excluded["scan_exclusion_reason"])
            selected = by_mode_path["manual", "tests/test_reader.py"]
            self.assertEqual(selected["rq1_selected"], "True")
            self.assertEqual(selected["selection_exclusion_reason"], "")
            ledger = next(item for item in read_json(folder / "manifest.json")["artifacts"]
                          if item["path"] == "test_files.csv")
            self.assertEqual(ledger["sha256"], sha256((folder / "test_files.csv").read_bytes()).hexdigest())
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
            self.assertFalse(any(path.endswith(("pairs.csv", "pairs.json", "test_files.csv")) for path in public_files))
            self.assertEqual(validated["stageCsvSources"],
                             {stage: f"web/data/{folder.name}/{filename}" for stage, filename in stage_sources.items()})
            self.assertFalse(any(path.endswith(tuple(stage_sources.values())) for path in public_files))
            first = (folder / "run.json").read_bytes()
            analysis.run(csv_summary=True, output_dir=output, json_output_dir=history)
            second = analysis.last_run_archive
            self.assertNotEqual(folder, second)
            self.assertEqual((folder / "run.json").read_bytes(), first)
            partial = read_json(second / "run.json")
            self.assertFalse(partial["rq1Complete"])
            self.assertEqual(partial["figures"], [])
            self.assertFalse((second / "pairs.csv").exists())
            self.assertFalse((second / "test_files.csv").exists())
            self.assertNotIn("testFilesSource", partial)
            self.assertNotIn("stageCsvSources", partial)
            self.assertTrue(all(not (second / filename).exists() for filename in stage_sources.values()))
            self.assertFalse(read_json(second / "manifest.json")["metadata"]["outputs"]["csv_test_files"])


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

    def test_baseline_matching_figure_alone_does_not_claim_completed_method(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            repo = root / "repo"
            repo.mkdir()
            git(repo, "init", "-q")
            pin = commit(repo, {"service.py": "def ready(): return True\n",
                                "tests/test_service.py": "def test_ready(): assert True\n"})
            analysis = RepositoryAnalysis(
                repo_path=repo, revision=pin, methods=["baseline"], languages=["python"],
                patterns=["test_*.py"], test_folders=["tests"], allow_fetch=False)
            archive = root / "web/data"
            analysis.run(draw_rq1_matching=True, output_dir=root / "results",
                         json_output_dir=archive)
            run = read_json(analysis.last_run_archive / "run.json")
            self.assertEqual(run["requestedMethods"], ["baseline"])
            self.assertEqual(run["completedMethods"], [])
            self.assertFalse(run["rq1Complete"])
            self.assertEqual(run["rows"], [])
            self.assertEqual([fig["id"] for fig in run["figures"]], ["baseline_matching"])
            from Wilson.web.update_data import _archive_run
            entry = read_json(archive / "index.json")["runs"][0]
            data, _ = _archive_run(root.resolve(), entry)
            self.assertFalse(data["rq1Complete"])
            self.assertEqual(data["completedMethods"], [])


if __name__ == "__main__":
    unittest.main()
