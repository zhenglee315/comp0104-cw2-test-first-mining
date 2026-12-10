"""English report rationale follows saved scope, exact pins, and mode filters."""
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


@unittest.skipUnless(shutil.which("node"), "Node.js required for report rationale tests")
class DiscoveryRationaleTests(unittest.TestCase):
    def run_js(self, code):
        subprocess.run(["node", "-e", code], cwd=ROOT, check=True, capture_output=True, text=True)

    def test_scope_modes_path_rationale_and_independent_reference(self):
        self.run_js(r"""
const assert=require("node:assert/strict");
global.window={}; require("./Wilson/web/discovery_rationale.js");
const api=window.RQ1_DISCOVERY_RATIONALE;
const lib="apache-libcloud", burr="apache-burr", ice="apache-iceberg-python";
const pins={
  [lib]:"7969fcb07ea2a0846157e55f6e5a68568de00fab",
  [burr]:"d55f80c52ed98a176a2ff77f610198687e801e4f",
  [ice]:"9abf5b1919f5767b8bd70a8fc9135183a7026257"
};
const libRules=[{kind:"folder",path:"libcloud/test/benchmarks",reason:"performance_harness",excluded_files:2},
  {kind:"file",path:"libcloud/test/common/test_gandi.py",reason:"fixture_only",excluded_files:1}];
const row={repo:lib,sha:pins[lib],mode:"automatic",scope_status:"no_supported_rule",
   scope_rules:[],excluded_files:0,test_candidates:145,rq1_selected:142,
   rq1_scope_excluded_files:3,research_scope_excluded_files:3,research_scope_rules:libRules,
   test_folders:["libcloud/test","integration/storage"],patterns:["test_*.py","*_test.py"]};
const manual={...row,mode:"manual",scope_status:"applied",excluded_files:19,test_candidates:140,rq1_selected:139,
   rq1_scope_excluded_files:1,research_scope_excluded_files:1,
   research_scope_rules:[{...libRules[0],excluded_files:0},libRules[1]],
   scope_rules:[{source:"exclude_folders",reason:"Manual folder exclusion",targets:[{path:"integration",eligible:17},{path:"libcloud/test/benchmarks",eligible:2}]}]};
const included={...row,mode:"included",scope_status:"baseline"};
const iceRow={repo:ice,sha:pins[ice],mode:"automatic",scope_status:"applied",
   scope_rules:[{reason:"Explicit pytest --ignore in test target",source:"Makefile:111",targets:[{path:"tests/integration",eligible:21}]}],
   excluded_files:21,test_candidates:101,rq1_selected:93,rq1_scope_excluded_files:8,
   research_scope_excluded_files:0,research_scope_rules:[],test_folders:["tests"],patterns:["test_*.py","*_test.py"]};
const burrRow={repo:burr,sha:pins[burr],mode:"automatic",scope_status:"no_supported_rule",
   scope_rules:[],excluded_files:0,test_candidates:53,rq1_selected:35,rq1_scope_excluded_files:18,
   research_scope_excluded_files:18,research_scope_rules:[{path:"examples",reason:"educational_example",excluded_files:18}],
   test_folders:["tests","examples"],patterns:["test_*.py","*_test.py","validate_examples.py"]};
const dataset={manualExcludeFolders:{[lib]:["integration","libcloud/test/benchmarks"]}};
const counts={folderFiles:2395,nonPython:2246,excludedPython:2,pythonKept:147,nonTestName:11,detectedTests:136};
const data={configured:{patterns:{[lib]:["not-selected.py"]}},vicDiscoveryReplay:{schemaVersion:1,
   sourceKind:"vic-style-runner-replay",repositories:{[lib]:{sha:pins[lib],counts,
   scope:{folders:["libcloud/test"],patterns:["test_*.py","*_test.py"],exclusions:[{kind:"folder",path:"libcloud/test/benchmarks",reason:"benchmark"}]}}}}};
const automatic=api.report(data,dataset,[row,manual,included,iceRow,burrRow],"automatic");
assert.match(automatic,/libcloud\/test \(pytest's declared ordinary test root/);
assert.match(automatic,/0 removed; no_supported_rule/);
assert.match(automatic,/did not interpret these commands as supported folder rules/);
assert.match(automatic,/validate_examples\.py \(separate CI explicitly invokes this file/);
assert.match(automatic,/Makefile:111/);
assert.match(automatic,/8 candidate removals were outside the explicit research policy/);
assert.match(automatic,/https:\/\/github\.com\/apache\/iceberg-python\/blob\//);
assert.match(automatic,/Independent Vic-style discovery reference \(same-pin, separate denominator\)/);
assert.match(automatic,/2,395 all-type folder files, of which 147 Python were retained and 136 filenames matched/);
assert.doesNotMatch(automatic,/not-selected\.py|Manual started from/);
const text=api.report(data,dataset,[row,manual],"manual");
assert.match(text,/Manual started from the full eligible population/);
assert.match(text,/integration \(separate compute\/storage integration runs; 17 eligible source files matched\)/);
assert.match(text,/19 distinct eligible source files/);
assert.match(text,/140 candidates became 139 selected test files/);
assert.doesNotMatch(text,/145 candidates/);
assert.match(api.report(data,dataset,[included],"included"),/Included was deliberately the no-scan-exclusion comparison/);
assert.equal(api.report(data,dataset,[row],"manual"),"");
assert.equal(api.describe(data,dataset,row,"manual"),null);
assert.equal(api.describe(data,dataset,row,"automatic").researchCount,3);
""")

    def test_runner_v3_report_uses_saved_folder_and_exact_file_rules(self):
        self.run_js(r"""
const assert=require("node:assert/strict");
global.window={}; require("./Wilson/web/discovery_rationale.js");
const api=window.RQ1_DISCOVERY_RATIONALE;
const repo='apache-burr',sha='d55f80c52ed98a176a2ff77f610198687e801e4f';
const v2={automaticScopePolicy:'airflow-breeze-pytest-v2'},v3={automaticScopePolicy:'airflow-breeze-pytest-runner-v3'};
const row={repo,sha,mode:'automatic',scope_status:'no_supported_rule',scope_rules:[],excluded_files:0};
const file='tests/integrations/test_bip0042_bedrock.py',source='.github/workflows/python-package.yml:76';
const newRow={...row,scope_status:'applied',excluded_files:7,scope_rules:[
  {source,kind:'folder',reason:'Ordinary GitHub Actions pytest --ignore=tests/integrations/persisters',targets:[{path:'tests/integrations/persisters',eligible:6}]},
  {source,kind:'file',reason:'Ordinary GitHub Actions pytest --ignore='+file,targets:[{path:file,eligible:1}]}]};
const older=api.report({configured:v3},v2,[row],'automatic');
assert.match(older,/did not infer supported folder exclusions/);
assert.doesNotMatch(older,/saved v3 policy/);
const newer=api.report({},v3,[newRow],'automatic');
assert.match(newer,/saved v3 policy/);
assert.match(newer,/7 distinct eligible source paths removed/);
assert.match(newer,/test_bip0042_bedrock\.py \(exact file; 1 eligible source files\)/);
assert.match(newer,/persisters \(folder subtree; 6 eligible source files\)/);
assert.doesNotMatch(newer,/did not infer supported folder exclusions/);
assert.doesNotMatch(api.report({},v3,[row],'automatic'),/did not infer supported folder exclusions/);
""")

    def test_historical_missing_and_mismatched_pin_never_pretend_to_be_current(self):
        self.run_js(r"""
const assert=require("node:assert/strict");
global.window={}; require("./Wilson/web/discovery_rationale.js");
const api=window.RQ1_DISCOVERY_RATIONALE;
const repo="apache-iceberg-python", old="c7f78348921410028441d246b044198fc682c805", current="9abf5b1919f5767b8bd70a8fc9135183a7026257";
const counts={folderFiles:138,nonPython:14,excludedPython:29,pythonKept:95,nonTestName:5,detectedTests:90};
const data={configured:{testFolders:{[repo]:["should-not-leak"]}},vicDiscoveryReplay:{schemaVersion:1,sourceKind:"vic-style-runner-replay",
    repositories:{[repo]:{sha:current,counts,scope:{folders:["tests"],patterns:["test_*.py","*_test.py"],exclusions:[]}}}},
    vicDiscoveryReference:{sourceKind:"native-vic-aggregate",repositories:{[repo]:{sha:old,counts}}}};
const legacy={repo,sha:old,mode:"automatic",scope_status:"no_supported_rule",patterns:["legacy_test.py"]};
const historical=api.report(data,{},[legacy],"automatic");
assert.match(historical,/legacy_test\.py \(saved setting; a specific pin-matched rationale is not established\)/);
assert.match(historical,/not recorded/);
assert.doesNotMatch(historical,/9abf5b19|should-not-leak|90 filenames matched|https:\/\/github/);
const selected={...legacy,sha:current,patterns:["test_*.py"],research_scope_excluded_files:0,rq1_scope_excluded_files:0};
const report=api.report(data,{},[selected],"automatic");
assert.match(report,/90 filenames matched/);
assert.match(report,/original Vic CSV on c7f78348921410028441d246b044198fc682c805 remains historical/);
assert.match(report,/test_\*\.py \(standard pytest basename conventions/);
assert.equal(api.describe(data,{},legacy,"automatic").independentRunner,null);
const changed={...data,vicDiscoveryReplay:{...data.vicDiscoveryReplay,repositories:{[repo]:{...data.vicDiscoveryReplay.repositories[repo],counts:{...counts,detectedTests:91}}}}};
assert.doesNotMatch(api.report(changed,{},[selected],"automatic"),/Independent Vic-style discovery reference/);
""")


if __name__ == "__main__":
    unittest.main()
