"""Hybrid reuses Wilson pairs; Vic timing is independent and auditable."""
import csv
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest

import matplotlib
matplotlib.use("Agg")
from matplotlib import pyplot as plt

from COMMON.rq1_vic_hybrid import VicTiming
from Vic.scripts.mine import first_adds, classify_pairs
from Wilson.scripts.repository_analysis import RepositoryAnalysis
from Wilson.tests.test_language_scope import commit, git
from Wilson.web import update_data
from Wilson.web.export_stage_audit import register_stage_audits


class HybridTest(unittest.TestCase):
    def tearDown(self):
        plt.close("all")

    def test_three_methods_same_run_pr_archive(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            remote = root / "remote"
            remote.mkdir()
            git(remote, "init", "-q")
            git(remote, "checkout", "-qb", "main")
            base = commit(remote, {"README.md": "Fixture project\n"})
            git(remote, "checkout", "-qb", "feature")
            test = commit(remote, {"tests/test_alpha.py": "from alpha import run\nfrom beta import other\ndef test_run():\n    assert run()\n    assert other()\n"})
            head = commit(remote, {"alpha.py": "def run(): return True\n", "beta.py": "def other(): return True\n"})
            git(remote, "update-ref", "refs/pull/101/head", head)
            git(remote, "checkout", "main")
            git(remote, "merge", "--squash", "feature")
            git(remote, "commit", "-qm", "Add alpha (#101)")
            pin = git(remote, "rev-parse", "HEAD")
            local = root / "local.git"
            subprocess.run(["git", "clone", "--bare", str(remote), str(local)], check=True, capture_output=True)
            analysis = RepositoryAnalysis(repo={"sample": local}, revision=pin, languages=["python"],
                patterns=["test_*.py"], test_folders=["tests"], target_basis="origin",
                methods=["assertion", "baseline", "hybrid"], allow_fetch=False, pr_mode="fetch")
            analysis.run(csv_summary=True, csv_RQ1=True, csv_pairs=True, csv_pr_timing=True,
                         csv_pairing=True, csv_timing=True, csv_method_summary=True, json_flow_metrics=True,
                         draw_languages=True, draw_rq1_matching=True, draw_rq1_timing=True,
                         draw_pair_git_timing=True, draw_pair_pr_adjusted_timing=True,
                         output_dir=root/"results", json_output_dir=root/"web/data")
            saved = analysis.last_run_archive
            run = json.loads((saved/"run.json").read_text())
            self.assertEqual(run["completedMethods"], ["assertion", "baseline", "hybrid"])
            for row in run["rows"]:
                for primary in (row, row["rq1_snapshot_baseline"]):
                    hybrid = primary["rq1_vic_hybrid"]
                    self.assertEqual(hybrid["rq1_multiple_modules"], primary["rq1_multiple_modules"])
                    self.assertEqual(hybrid["rq1_pair_same"], 2)
                    self.assertEqual(hybrid["rq1_pr_timing"]["pair_counts"]["before"], 2)
                    self.assertEqual(hybrid["vicHistoryStatus"], "complete")
            for pairs in (json.loads((saved/"pairs.json").read_text())):
                self.assertEqual(set(pairs["vic_hybrid"]), {"origin", "snapshot"})
                self.assertEqual([e["module_path"] for e in pairs["vic_hybrid"]["origin"]["module_results"]],
                                 pairs["module_paths"])
            entry=json.loads((root/"web/data/index.json").read_text())["runs"][0]
            dataset, public=update_data._archive_run(root.resolve(), entry)
            register_stage_audits(root.resolve(), [dataset], warn=self.fail)
            self.assertTrue(dataset["stageAuditAvailability"]["pr_timing"])
            with (saved/"pr_timing.csv").open(encoding="utf-8-sig", newline="") as f:
                hybrid=[r for r in csv.DictReader(f) if r["method"]=="Wilson pairing + Vic timing"]
            self.assertTrue(hybrid)
            self.assertTrue(all(r["pr_verification"]=="vic_pr_number" and r["pr_status"]=="vic_pr_order" for r in hybrid))

    def test_vic_readded_path_earliest_birth_and_rename_parity(self):
        with TemporaryDirectory() as tmp:
            repo=Path(tmp)
            git(repo,"init","-q")
            commit(repo,{"module.py":"x = 1\n","tests/test_module.py":"def test_a(): assert True\n"})
            git(repo,"rm","module.py")
            git(repo,"commit","-qm","delete")
            commit(repo,{"module.py":"x = 2\n"})
            git(repo,"mv","module.py","new_module.py")
            git(repo,"commit","-qm","rename")
            pin=git(repo,"rev-parse","HEAD")
            pairs=[("tests/test_module.py","new_module.py")]
            hybrid=VicTiming(repo,pin,repo_name="sample",remote=None,pr_mode="off")
            hybrid.prepare(pairs)
            vic=first_adds(str(repo),50)
            for path in pairs[0]:
                self.assertEqual(hybrid.births[path], (vic[path]["first_add_sha"],vic[path]["first_path"]))
            row=dict(test_path=pairs[0][0],module_path=pairs[0][1],link_status="linked",link_rule="assertion",module_kind="file")
            self.assertEqual(hybrid.edge(*pairs[0])["timing"].lower(), classify_pairs(str(repo),[row],vic)[0]["order"])

    def test_vic_pr_number_inference_not_wilson_tree_proof(self):
        from COMMON.rq1_pr_timing import PRTiming
        with TemporaryDirectory() as tmp:
            repo=Path(tmp)
            git(repo,"init","-q")
            git(repo,"checkout","-qb","main")
            commit(repo,{"README.md":"root\n"})
            git(repo,"checkout","-qb","feature")
            t=commit(repo,{"tests/test_a.py":"from a import x\ndef test_a(): assert x()\n"})
            m=commit(repo,{"a.py":"def x(): return True\n"})
            git(repo,"update-ref","refs/pr/101",m)
            git(repo,"checkout","main")
            git(repo,"merge","--squash","feature")
            (repo/"different.txt").write_text("not on PR head")
            git(repo,"add","different.txt")
            git(repo,"commit","-qm","Add a (#101)")
            pin=git(repo,"rev-parse","HEAD")
            pair=("tests/test_a.py","a.py")
            vic=VicTiming(repo,pin,repo_name="sample",remote=None,pr_mode="local")
            vic.prepare([pair])
            hybrid=vic.edge(*pair)
            self.assertEqual(hybrid["pr_adjusted_timing"],"Before")
            self.assertEqual(hybrid["pr"]["verification"],"vic_pr_number")
            wilson={k:hybrid[k] for k in ("test_add_commit","module_add_commit","timing","test_origin_path","module_origin_path")}
            PRTiming(repo,mode="local").annotate([wilson])
            self.assertEqual(wilson["pr"]["status"],"tree_mismatch")
            self.assertEqual(wilson["pr_adjusted_timing"],"Same")
