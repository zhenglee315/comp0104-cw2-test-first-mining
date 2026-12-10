"""Performance diagnostics are native, exact-run, and distinct from science."""
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from Wilson.scripts.repository_analysis import RepositoryAnalysis
from Wilson.scripts.performance_outputs import PERFORMANCE_FILE
from Wilson.tests.test_language_scope import commit, git
from Wilson.web import update_data


class PerformanceAdapterTests(unittest.TestCase):
    def test_native_archived_performance_is_validated_and_public_aggregate_only(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            repo = root / "sample"
            repo.mkdir()
            git(repo, "init", "-q")
            commit(repo, {"logic.py": "def read(): return True\n"})
            pin = commit(repo, {"tests/test_logic.py": "from logic import read\ndef test_read(): assert read()\n"})
            wilson = root / "Wilson"
            archive = wilson / "web" / "data"
            analysis = RepositoryAnalysis(repo_path=repo, revision=pin, methods=["assertion"],
                                          target_basis="origin", patterns=["test_*.py"],
                                          test_folders=["tests"], allow_fetch=False, pr_mode="off")
            analysis.run(csv_summary=True, csv_RQ1=True, json_performance_metrics=True,
                         output_dir=root / "latest", json_output_dir=archive)
            datasets, partial, ignored, files = update_data._archives(wilson, strict=True)
            self.assertFalse(ignored)
            dataset, = datasets
            self.assertEqual(dataset["performanceMetricsSourceKind"], "run-exported")
            self.assertIn(dataset["performanceMetricsSource"], files)
            artifact = wilson / dataset["performanceMetricsSource"]
            self.assertEqual(dataset["performanceMetrics"], json.loads(artifact.read_text()))
            artifact.write_text("{}")
            with self.assertRaises(ValueError):
                update_data._archives(wilson, strict=True)


@unittest.skipUnless(shutil.which("node"), "Node.js required for web rendering")
class PerformanceWebTests(unittest.TestCase):
    def test_native_metrics_respect_repository_filter_and_do_not_invent_history(self):
        code = r"""
const assert=require('node:assert/strict');
global.window={};require('./Wilson/web/performance.js');
const render=window.RQ1_PERFORMANCE.render;
const stages={rq1_total:{calls:1,wallSeconds:12,cpuSeconds:3}};
const scan={phase:'initial',policy:'automatic',metrics:{stages:{scan_total:{calls:1,wallSeconds:2,cpuSeconds:1}},counters:{}}};
const metrics={schemaVersion:1,captureBoundary:'pre_archive_publish',wallSeconds:20,parentCpuSeconds:1,
 parent:{stages:{},counters:{}},repositories:[{repo:'alpha',sha:'a'.repeat(40),scans:[scan],rq1:[{stages,counters:{cache_hits:1,origin_cache_hits:7}}]},
 {repo:'beta',sha:'b'.repeat(40),scans:[],rq1:[]}]};
const d={id:'2026_12_09_v001',performanceMetrics:metrics,performanceMetricsSourceKind:'run-exported',performanceMetricsSource:'web/data/2026_12_09_v001/performance_metrics.json'};
for(const lang of ['en','th','zh-CN']){
 let html=render({dataset:d,repos:['alpha']},lang);
 assert.match(html,/data-perf-available="true"/);assert.match(html,/data-perf-repo="alpha"/);
 assert.doesNotMatch(html,/data-perf-repo="beta"/);assert.match(html,/rq1_total/);
 assert.match(html,/origin_cache_hits/);assert.match(html,/20 s/);assert.match(html,/performance_metrics.json/);
 html=render({dataset:{id:'historical'},repos:['alpha']},lang);
 assert.match(html,/data-perf-available="false"/);assert.doesNotMatch(html,/20 s|rq1_total/);
}
assert.match(render({dataset:{...d,performanceMetricsSourceKind:'summary-derived'},repos:['alpha']},'en'),/data-perf-available="false"/);
"""
        p = subprocess.run(["node", "-e", code], cwd=Path(__file__).resolve().parents[2],
                           capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stderr)


if __name__ == "__main__":
    unittest.main()
