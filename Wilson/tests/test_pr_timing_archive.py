"""One research run measures both methods, both timing views and private evidence."""
import csv
from hashlib import sha256
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest

import matplotlib
matplotlib.use("Agg")
from matplotlib import pyplot as plt

from Wilson.scripts.repository_analysis import RepositoryAnalysis
from Wilson.tests.test_language_scope import commit, git
from Wilson.web import update_data


class PRTimingArchiveTest(unittest.TestCase):
    def tearDown(self):
        plt.close("all")

    def test_single_fetch_run_emits_both_methods_bases_and_figures(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            remote = root / "remote"
            remote.mkdir()
            git(remote, "init", "-q")
            git(remote, "checkout", "-qb", "main")
            base = commit(remote, {"README.md": "Fixture project\n"})
            git(remote, "checkout", "-qb", "feature")
            test = commit(remote, {"tests/test_alpha.py": "from alpha import run\ndef test_run():\n    assert run()\n"})
            head = commit(remote, {"alpha.py": "def run(): return True\n"})
            git(remote, "update-ref", "refs/pull/101/head", head)
            git(remote, "checkout", "main")
            git(remote, "merge", "--squash", "feature")
            git(remote, "commit", "-qm", "Add alpha (#101)")
            pin = git(remote, "rev-parse", "HEAD")
            git(remote, "branch", "-D", "feature")
            local = root / "local.git"
            subprocess.run(["git", "clone", "--bare", str(remote), str(local)], check=True, capture_output=True)
            self.assertFalse(git(local, "for-each-ref", "--format=%(refname)", "refs/pr", "refs/pull"))
            analysis = RepositoryAnalysis(
                repo={"sample": local}, revision=pin, languages=["python"], patterns=["test_*.py"],
                test_folders=["tests"], name_baseline_source_folders=["."], name_baseline_test_folders=["tests"],
                target_basis="origin", methods=["assertion", "baseline"], allow_fetch=False, pr_mode="fetch",
            )
            analysis.run(csv_summary=True, csv_RQ1=True, csv_pairs=True, csv_pr_timing=True,
                         json_flow_metrics=True,
                         csv_method_summary=True, draw_pair_git_timing=True, draw_pair_pr_adjusted_timing=True,
                         output_dir=root / "results", json_output_dir=root / "web/data")
            saved = analysis.last_run_archive
            run = json.loads((saved / "run.json").read_text())
            self.assertEqual(run["completedMethods"], ["assertion", "baseline"])
            self.assertEqual(run["prTimingPolicy"], {"schemaVersion": 1, "mode": "fetch"})
            self.assertEqual(git(local, "rev-parse", "HEAD"), pin)
            self.assertEqual(git(local, "rev-parse", "refs/pr/101"), head)
            for row in run["rows"]:
                with self.subTest(mode=row["mode"]):
                    for view in (row, row["rq1_snapshot_baseline"]):
                        self.assertEqual(view["rq1_pair_same"], 1)
                        self.assertEqual(view["rq1_pair_before"], 0)
                        self.assertEqual(view["rq1_pr_timing"]["pair_counts"]["before"], 1)
                        self.assertEqual(view["rq1_pr_timing"]["pair_counts"]["same"], 0)
                    baseline = row["rq1_name_baseline"]
                    self.assertEqual(baseline["same"], 1)
                    self.assertEqual(baseline["pr_timing"]["pair_counts"]["before"], 1)
            self.assertEqual({figure["id"] for figure in run["figures"]},
                             {"pair_git_timing", "pair_pr_adjusted_timing"})
            for figure in run["figures"]:
                self.assertEqual(figure["data"]["unit"], "pairs")
                self.assertEqual(len(figure["data"]["rows"]), 9)
                expected = "Same" if figure["id"] == "pair_git_timing" else "Before"
                self.assertTrue(all(row["total"] == 1 and row["values"][expected] == 1
                                    for row in figure["data"]["rows"]))
            self.assertEqual(run["stageCsvSources"]["pr_timing"], "pr_timing.csv")
            self.assertEqual(run["flowMetricsSource"], "flow_metrics.json")
            flow = json.loads((saved / "flow_metrics.json").read_text())
            self.assertEqual(flow["schemaVersion"], 1)
            self.assertEqual(len(flow["rows"]), 3)
            for frow in flow["rows"]:
                self.assertEqual(frow["sha"], pin)
                self.assertEqual(frow["discovery"]["selected"], 1)
                self.assertEqual(len(frow["methods"]), 3)
                for method in frow["methods"]:
                    self.assertEqual(method["pair_total"], 1)
                    self.assertEqual(method["git_timing"]["same"], 1)
                    self.assertEqual(method["adjusted_timing"]["before"], 1)
            self.assertEqual((saved / "flow_metrics.json").read_bytes(), (root / "results/flow_metrics.json").read_bytes())
            with (saved / "pr_timing.csv").open(encoding="utf-8-sig", newline="") as handle:
                details = list(csv.DictReader(handle))
            self.assertEqual(len(details), 9)
            self.assertTrue(all(row["pair_timing"] == "Same" and row["pr_adjusted_timing"] == "Before"
                                and row["pr_status"] == "verified" and row["pr_test_add_commit"] == test
                                and row["pr_module_add_commit"] == head and row["pr_squash_parent_sha"] == base
                                and row["pr_verification"] == "identical_tree" for row in details))
            self.assertEqual((saved / "pr_timing.csv").read_bytes(), (root / "results/pr_timing.csv").read_bytes())
            entry = json.loads((root / "web/data/index.json").read_text())["runs"][0]
            dataset, public = update_data._archive_run(root.resolve(), entry)
            self.assertEqual(dataset["rows"], run["rows"])
            self.assertEqual(dataset["flowMetrics"], flow)
            self.assertEqual(dataset["flowMetricsSourceKind"], "run-exported")
            self.assertTrue(any(p.endswith("/flow_metrics.json") for p in public))
            self.assertFalse(any(p.endswith("/pr_timing.csv") for p in public))
            self.assertTrue(any(p.endswith("/figure_9.json") for p in public))
            from Wilson.web.export_stage_audit import register_stage_audits
            register_stage_audits(root.resolve(), [dataset], warn=self.fail)
            self.assertTrue(dataset["stageAuditAvailability"]["pr_timing"])

            # Even a re-sealed native JSON cannot contradict measured same-run counts.
            altered = flow
            altered["rows"][0]["discovery"]["selected"] += 1
            file = saved / "flow_metrics.json"
            file.write_text(json.dumps(altered), encoding="utf-8")
            manifest_file = saved / "manifest.json"
            manifest = json.loads(manifest_file.read_text())
            artifact = next(a for a in manifest["artifacts"] if a["path"] == "flow_metrics.json")
            blob = file.read_bytes()
            artifact.update(size=len(blob), sha256=sha256(blob).hexdigest())
            manifest_file.write_text(json.dumps(manifest), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "flow metrics differ"):
                update_data._archive_run(root.resolve(), entry)

    def test_refinement_summary_reconciles_pair_partitions(self):
        git_counts = {"before": 1, "same": 3, "after": 1, "unclear": 1, "history_unresolved": 1}
        outcomes = {"before": 1, "same": 0, "after": 1, "unclear": 0, "unavailable": 1}
        adjusted = {"before": 2, "same": 1, "after": 2, "unclear": 1, "history_unresolved": 1}
        files = {"before": 2, "same": 1, "after": 2, "unclear": 1, "mixed": 0, "unresolved": 2}
        value = {"schemaVersion": 1, "pair_counts": adjusted, "same_pair_outcomes": outcomes, "file_counts": files}
        self.assertTrue(update_data._validate_pr_timing(value, git_counts, 8, baseline=True))
        self.assertFalse(update_data._validate_pr_timing({**value, "pair_counts": git_counts}, git_counts, 8))
        self.assertFalse(update_data._validate_pr_timing({**value, "same_pair_outcomes": {**outcomes, "unavailable": 0}}, git_counts, 8))
        self.assertTrue(update_data._validate_pr_timing(None, git_counts, 8))


if __name__ == "__main__":
    unittest.main()
