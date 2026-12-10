"""Small real-Git regression fixtures for bounded offline Flow Explorer replays."""

import json
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from COMMON.tools_match import MatchTreeSitter
from COMMON.tools_pattern import MatchPattern
from Wilson.scripts.repository_analysis import RepositoryResult
from Wilson.web import update_flow_data


class FlowDataTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.wilson = self.root / "Wilson"
        (self.wilson / "scripts").mkdir(parents=True)
        self.repo = self.root / "sample"
        self.repo.mkdir()
        self.git("init", "-q")
        self.git("config", "user.name", "Fixture")
        self.git("config", "user.email", "fixture@example.invalid")
        self.git("config", "commit.gpgsign", "false")

    def git(self, *args):
        return subprocess.check_output(["git", "-C", str(self.repo), *args], text=True).strip()

    def commit(self, files):
        for name, content in files.items():
            path = self.repo / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8")
        self.git("add", "-A")
        self.git("commit", "-qm", "Fixture")
        return self.git("rev-parse", "HEAD")

    def configure(self, revision="HEAD", patterns=None):
        (self.wilson / "scripts/main.py").write_text(
            f"analysis = RepositoryAnalysis(repo={{'sample': {str(self.repo)!r}}}, revision={revision!r}, "
            f"languages=['python'], patterns={patterns or ['test_*.py']!r}, test_folders=['tests'])\n"
            "raise AssertionError('Never execute main.py for a sample replay')\n", encoding="utf-8")

    def archive(self, hints, pin="f" * 40):
        path = self.wilson / "results/origin/test_discovery_files.html"
        path.parent.mkdir(parents=True)
        data = {"pins": {"sample": pin}, "files": [{"repo": "sample", "path": p,
                "modes": {"included": {"source": category}}} for p, category in hints.items()]}
        path.write_text(f'<script type="application/json">{json.dumps(data)}</script>', encoding="utf-8")

    def refresh(self, analysis=None):
        result = update_flow_data.refresh_flow_data(analysis=analysis, wilson_dir=self.wilson)
        text = (self.wilson / "web/flow_data.js").read_text(encoding="utf-8")
        self.assertEqual(json.loads(text.removeprefix("window.RQ1_FLOW_DATA = ").rstrip(";\n")), result)
        return result

    def test_archive_hints_only_actual_pinned_source_and_detector_results(self):
        files = {"tests/test_both.py": "# comment\ndef test_add():\n    assert 1 + 1 == 2\n",
                 "tests/test_pattern.py": "def test_no_assert():\n    consume()\n",
                 "qa/test_tree.py": "def test_something():\n    assert True\n",
                 "src/production.py": "def add(a, b): return a + b\n"}
        pin = self.commit(files)
        self.configure(pin)
        # Deliberately stale classifications: use them as nominations, not output.
        self.archive({"tests/test_both.py": "pattern", "tests/test_pattern.py": "both", "qa/test_tree.py": "tree_sitter"})
        self.commit({"tests/test_both.py": "def test_add(): pass\n"})
        data = self.refresh()
        self.assertEqual(data["configuredLanguages"], ["python"])
        repo, = data["repos"]
        self.assertEqual(repo["pin"], pin)
        samples = {s["path"]: s for s in repo["samples"]}
        self.assertEqual(set(samples), set(files))
        self.assertEqual(samples["tests/test_both.py"]["discoverySource"], "both")
        self.assertEqual(samples["tests/test_pattern.py"]["discoverySource"], "pattern")
        self.assertEqual(samples["qa/test_tree.py"]["discoverySource"], "tree_sitter")
        self.assertIsNone(samples["src/production.py"]["discoverySource"])
        self.assertTrue(samples["qa/test_tree.py"]["context"]["testContext"])
        self.assertFalse(samples["qa/test_tree.py"]["patternMatch"])
        self.assertFalse(samples["tests/test_pattern.py"]["treeSitterMatch"])
        for sample in samples.values():
            self.assertTrue(sample["available"])
            for line in sample["excerpt"]["lines"]:
                self.assertEqual(line["text"], files[sample["path"]].splitlines()[line["number"]-1])
        self.assertEqual([l["number"] for l in samples["tests/test_both.py"]["excerpt"]["lines"] if l["highlight"]], [2, 3])

    def test_java_counterfactual_is_outside_configured_python_scope(self):
        pin = self.commit({"tests/TestMath.java": "class TestMath { @Test void check() { assertEquals(2, 1+1); } }",
                           "src/setup.py": "x = 1\n"})
        self.configure(pin, ["Test*.java"])
        self.archive({"tests/TestMath.java": "both"})
        repo, = self.refresh()["repos"]
        sample = next(s for s in repo["samples"] if s["path"].endswith(".java"))
        self.assertTrue(sample["available"] and sample["treeSitterMatch"] and sample["patternMatchWithoutLanguage"])
        self.assertFalse(sample["languageAllowed"] or sample["patternMatch"])
        self.assertEqual(sample["matchedPatterns"], ["Test*.java"])
        self.assertEqual(sample["matchedFolders"], ["tests"])

    def test_cached_records_nominate_and_supply_scope_membership(self):
        files = {"tests/test_yes.py": "def test_one():\n    assert True\n", "src/unit.py": "value = 1\n"}
        pin = self.commit(files)
        scanner = MatchTreeSitter(contents=list(files.items()))
        matcher = MatchPattern(repo_path=self.repo, patterns=["test_*.py"], test_folders=["tests"], allow_fetch=False)
        records = list(scanner.scan_files(include_imports=False, match_pattern=matcher.matches_name))
        result = RepositoryResult("sample", str(self.repo), pin, records, scanner.summarize_records(records),
                                  patterns=matcher.patterns, test_folders=matcher.test_folders, languages=("python",))
        empty = RepositoryResult("sample", str(self.repo), pin, [], scanner.summarize_records([]),
                                 patterns=matcher.patterns, test_folders=matcher.test_folders, languages=("python",))
        cached = SimpleNamespace(languages=("python",), repository_results={"sample": result},
                                 exclusion_comparison_results={"sample": {"included": result, "automatic": result, "manual": empty}})
        with patch.object(update_flow_data, "_archive_hints", side_effect=AssertionError("Do not read archive")):
            repo, = self.refresh(cached)["repos"]
        sample = next(s for s in repo["samples"] if s["path"] == "tests/test_yes.py")
        self.assertEqual(repo["sampleSource"], "cached-scan")
        self.assertEqual(sample["scopeModes"]["included"], {"present": True, "rq1Selected": True})
        self.assertEqual(sample["scopeModes"]["manual"], {"present": False, "rq1Selected": False})

    def test_snippets_are_real_source_lines(self):
        root = Path(__file__).resolve().parents[2]
        snippets = update_flow_data._snippets(root)
        self.assertEqual(set(snippets), {"language", "pattern", "syntaxContext", "syntaxTest", "syntaxAssert", "union",
                                         "scope", "breeze", "runner", "readAssertions", "matchDecision", "origin", "timing", "prTiming",
                                         "prAcquisition", "prTrace", "aggregate"})
        for name, excerpt in snippets.items():
            self.assertTrue(excerpt["available"], name)
            lines = (root / excerpt["path"]).read_text(encoding="utf-8").splitlines()
            self.assertTrue(any(line["highlight"] for line in excerpt["lines"]), name)
            for line in excerpt["lines"]:
                self.assertEqual(line["text"], lines[line["number"] - 1])

    @unittest.skipUnless(shutil.which("node"), "Node.js required for Flow Explorer rendering.")
    def test_planned_repositories_offer_samples_without_saved_aggregates(self):
        harness = r"""
const assert=require('node:assert/strict'), fs=require('node:fs'), vm=require('node:vm');
const repoControl={addEventListener(event,handler){this.change=handler}};
const root={innerHTML:'',querySelector:s=>s==='#flow-repository'?repoControl:null,querySelectorAll:()=>[]};
global.document={getElementById:id=>id==='flow-explorer-content'?root:null};
const dataset={id:'old',rows:[{repo:'measured-A'},{repo:'measured-B'}]};
global.window={RQ1_ACTIVE_SELECTION:()=>({dataset,repos:['measured-A'],mode:'automatic',methods:['primary','baseline']})};
vm.runInThisContext(fs.readFileSync('Wilson/web/flow_i18n.js','utf8'));
vm.runInThisContext(fs.readFileSync('Wilson/web/flow_explorer.js','utf8'));
const data={configured:{repositories:['measured-A','measured-B','new-plan']}};
const flow={configuredLanguages:['python'],repos:['measured-A','measured-B','new-plan'].map(name=>({name,pin:'a'.repeat(40),patterns:['test_*.py'],testFolders:['tests'],samples:[{path:'tests/test_example.py',language:'python',languageAllowed:true,fileStatus:'test_candidates'}]}))};
for(const [language,index] of [['en',0],['th',1],['zh-CN',2]]) {
  window.renderRQ1Flow(data,flow,language);
  assert.ok(root.innerHTML.includes(window.RQ1_FLOW_I18N.plannedSampleOnly[index]));
  assert.match(root.innerHTML,/value="new-plan"/);
  assert.doesNotMatch(root.innerHTML,/value="measured-B"/);
  repoControl.change({target:{value:'new-plan'}});
  window.setRQ1FlowStep(0);
  assert.ok(root.innerHTML.includes(window.RQ1_FLOW_I18N.runnerAutomaticV3[index]));
  assert.ok(root.innerHTML.includes(window.RQ1_FLOW_I18N.noExclusionsReplay[index]));
  window.setRQ1FlowStep('pr');
  assert.equal((root.innerHTML.match(/data-flow-step="/g)||[]).length,9);
  assert.match(root.innerHTML,/data-flow-pr-steps/);
  assert.match(root.innerHTML,/data-flow-pr-example/);
  for(const key of ['stage8','prEligibleBody','prAcquireBody','prProofBody','prTraceBody','prExampleTitle','prExampleResult','prAcquisitionCode','prTraceCode']) {
    assert.ok(root.innerHTML.includes(window.RQ1_FLOW_I18N[key][index].replaceAll('&','&amp;')),language+' '+key);
  }
  assert.doesNotMatch(root.innerHTML,/class="flow-stat-grid"/);
  window.setRQ1FlowStep('aggregate');
  assert.ok(root.innerHTML.includes(window.RQ1_FLOW_I18N.stage9[index].replaceAll('&','&amp;')));
  assert.ok(root.innerHTML.includes(window.RQ1_FLOW_I18N.noAggregate[index]));
  assert.doesNotMatch(root.innerHTML,/class="flow-stat-grid"/);
}
"""
        result = subprocess.run(["node", "-e", harness], cwd=Path(__file__).resolve().parents[2],
                                capture_output=True, text=True, check=False)
        self.assertEqual(result.returncode, 0, result.stderr or result.stdout)


if __name__ == "__main__":
    unittest.main()
