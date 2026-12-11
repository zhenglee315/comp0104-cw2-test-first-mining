"""Independent Vic Original in the same run, with different denominator and timing."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import matplotlib
matplotlib.use("Agg")
from matplotlib import pyplot as plt
from Wilson.tests.test_language_scope import git,commit
from Wilson.scripts.repository_analysis import RepositoryAnalysis
from Wilson.web.update_data import _archive_run
from Wilson.web.export_stage_audit import register_stage_audits
from Vic.scripts import mine

class VicOriginalTest(unittest.TestCase):
    def tearDown(self):
        plt.close("all")
    def test_original_cohort_and_hybrid_union_preserve_native_results(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp);repo=root/"repo";repo.mkdir()
            git(repo,"init","-q");git(repo,"checkout","-qb","main")
            commit(repo,{"README.md":"root\n","burr/__init__.py":""})
            git(repo,"checkout","-qb","feature")
            t=commit(repo,{"tests/test_alpha.py":"from burr.alpha import run\nfrom burr.beta import other\ndef test_run():\n    assert run()\n    assert other()\n","tests/test_helper.py":"# filename only\n",
                           "other/test_outside.py":"from burr.alpha import run\ndef test_outside(): assert run()\n",
                           "other/test_second.py":"from burr.beta import other\ndef test_second(): assert other()\n"})
            m=commit(repo,{"burr/alpha.py":"def run(): return True\n","burr/beta.py":"def other(): return True\n"})
            git(repo,"update-ref","refs/pr/101",m)
            git(repo,"checkout","main");git(repo,"merge","--squash","feature");git(repo,"commit","-qm","Add alpha (#101)")
            pin=git(repo,"rev-parse","HEAD")
            analysis=RepositoryAnalysis(repo={"apache-burr":repo},revision=pin,languages=["python"],
                patterns=["test_*.py"],test_folders=["other"],target_basis="origin",
                methods=["assertion","vic_original","hybrid"],allow_fetch=False,pr_mode="local")
            analysis.run(csv_summary=True,csv_RQ1=True,csv_pairs=True,csv_pairing=True,csv_timing=True,
                         csv_method_summary=True,csv_pr_timing=True,json_flow_metrics=True,
                         draw_languages=True,draw_rq1_matching=True,draw_rq1_timing=True,
                         draw_pair_git_timing=True,draw_pair_pr_adjusted_timing=True,
                         output_dir=root/"results",json_output_dir=root/"web/data")
            saved=analysis.last_run_archive;run=json.loads((saved/"run.json").read_text())
            self.assertEqual(run["completedMethods"],["assertion","vic_original","hybrid"])
            expected_tests,modules=mine.list_files(str(repo),["burr"],["tests"],["test_*.py","*_test.py"],[])
            facts,_=mine.read_tests(str(repo),expected_tests,modules)
            expected=mine.link_all(expected_tests,modules,["test_*.py","*_test.py"],["tests"],["burr"],facts,mine.find_helpers(facts,.10),None,.6,"unmatched")
            audit=json.loads((saved/"vic_original_audit.json").read_text())[0]
            self.assertEqual([(x["test_path"],x["module_path"],x["link_status"]) for x in audit["pairs"]],
                             [(x["test_path"],x["module_path"],x["link_status"]) for x in expected])
            self.assertEqual(set(expected_tests),{"tests/test_alpha.py","tests/test_helper.py"})
            standalone=mine.classify_pairs(str(repo),expected,mine.first_adds(str(repo),50))
            mine.pr_order(str(repo),standalone,[{"sha":pin,"message":"Add alpha (#101)"}],"origin",50)
            for pair in standalone:
                actual=next(x for x in audit["pairs"] if x["test_path"]==pair["test_path"])
                self.assertEqual(actual["timing"].lower(),pair["order"])
                self.assertEqual(actual["pr"]["timing"],pair["pr_order"])

            for row in run["rows"]:
                self.assertEqual(row["rq1_vic_original"],audit["summary"])
                self.assertEqual(row["rq1_vic_original"]["selected"],2)
                self.assertNotEqual(row["rq1_selected"],2)
                hybrid=row["rq1_vic_hybrid"]
                self.assertEqual(hybrid["schemaVersion"],2)
                self.assertEqual(hybrid["rq1_selected"],4)
                self.assertEqual(hybrid["discovery"],{"wilson_only":2,"vic_only":1,"both":1})
                self.assertEqual(hybrid["rq1_pair_same"],4)
                self.assertEqual(hybrid["rq1_pr_timing"]["pair_counts"]["before"],4)
                self.assertGreaterEqual(hybrid["pair_sources"]["both"],1)
            hybrid_audit=json.loads((saved/"hybrid_union_audit.json").read_text())
            self.assertEqual(len(hybrid_audit),2*len(run["rows"]))
            self.assertTrue(all(len(d["files"])==4 for d in hybrid_audit))
            self.assertTrue(any(r["test_path"]=="other/test_outside.py" for r in json.loads((saved/"pairs.json").read_text())))
            self.assertFalse(any(r["test_path"]=="other/test_outside.py" for r in audit["pairs"]))
            for f in run["figures"]:
                if f["id"] in ("pair_git_timing","pair_pr_adjusted_timing"):
                    vic=[r for r in f["data"]["rows"] if r["method"]=="vic_original"]
                    self.assertEqual(len(vic),1)
                    self.assertEqual(vic[0]["mode"],"standalone")
            entry=json.loads((root/"web/data/index.json").read_text())["runs"][0]
            d,public=_archive_run(root.resolve(),entry)
            self.assertTrue(any(path.endswith("vic_original_summary.csv") for path in public))
            self.assertFalse(any(path.endswith("vic_original_pairs.csv") for path in public))
            self.assertTrue(any(path.endswith("hybrid_union_summary.csv") for path in public))
            self.assertFalse(any(path.endswith("hybrid_union_pairs.csv") for path in public))
            register_stage_audits(root.resolve(),[d],warn=self.fail)
            from Wilson.web.package_pages import _public_data_projection
            projected={"datasets":[d],"partialRuns":[]}
            _public_data_projection(projected)
            self.assertEqual(set(d["vicOriginalSources"]),{"summary"})
