"""Offline method-comparison rendering and reconciliation regressions."""
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


@unittest.skipUnless(shutil.which("node"), "Node.js needed for JavaScript rendering regressions")
class WebMethodComparisonTests(unittest.TestCase):
    def run_js(self, body):
        harness = r"""
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
global.window = {};
vm.runInThisContext(fs.readFileSync('Wilson/web/results.js','utf-8'));
vm.runInThisContext(fs.readFileSync('Wilson/web/comparison_i18n.js','utf-8'));
vm.runInThisContext(fs.readFileSync('Wilson/web/comparison.js','utf-8'));
const {primaryView,baselineView,aggregate}=window.RQ1_METHOD_COMPARISON;
const csvEnvelope = bytes=>({encoding:'base64',content:bytes.toString('base64'),size:bytes.length});
function captureCsvButton(target) {
  let button;
  target.querySelectorAll=selector=>{
    if(selector!=='[data-summary-csv]') return [];
    const key=target.innerHTML.match(/data-summary-csv="([^"]+)"/)?.[1];
    if(!key) return [];
    button={dataset:{summaryCsv:key},addEventListener(event,fn){this[event]=fn}};
    return [button];
  };
  return ()=>button;
}
const baseline={
 schemaVersion:1,selected:10,linked:5,ambiguous:2,unmatched:2,unsupported:1,
 before:1,same:2,after:1,unclear:0,history_unresolved:1,
 rule_counts:{same_name:2,test_init:1,name_as_path:1,drop_last_word:1},
 pr:{before:0,same:1,after:0,unclear:0,unavailable:1}
};
const mk=(repo='apache-beam',mode='included')=>({
 repo,mode,sha:'bbbb',active:mode==='included',test_candidates:12,rq1_selected:10,
 rq1_matched:2,rq1_multiple_modules:1,rq1_ambiguous:2,rq1_unmatched:2,rq1_review_required:3,
 rq1_file_before:1,rq1_file_same:1,rq1_file_after:1,rq1_file_unclear:0,rq1_file_mixed:1,rq1_file_unresolved:6,
 rq1_name_baseline:structuredClone(baseline)
});
"""
        result = subprocess.run(["node", "-e", harness+body], cwd=ROOT, text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr or result.stdout)

    def test_all_selected_file_partition_and_rule_denominator(self):
        self.run_js(r"""
const row=mk();
const v=baselineView(row);
assert.deepEqual(v.matching,{linked:5,ambiguous:2,unmatched:2,unsupported:1});
assert.deepEqual(v.timing,{before:1,same:2,after:1,unclear:0,mixed:0,unresolved:6});
assert.equal(v.ruleTotal,5);
assert.equal(v.prTotal,2);
assert.equal(v.pr.unavailable,1);
const s=aggregate([v,v,v]);
assert.equal(s.total,30);
assert.equal(s.matching.linked,15);
assert.equal(s.timing.unresolved,18);
assert.equal(s.ruleTotal,15);
assert.equal(s.rules.same_name,6);
assert.equal(s.prTotal,6);
assert.equal(s.pr.unavailable,3);
const p=primaryView(row);
assert.equal(p.matching.single,2);
assert.equal(p.matching.multiple,1);
assert.equal(p.timing.mixed,1);
assert.equal(aggregate([p,p]).timing.mixed,2);
""")

    def test_matching_distinguishes_single_heuristic_and_structural_not_applicable(self):
        self.run_js(r"""
const targets=new Map(['cmp-content','cmp-results'].map(id=>[id,{innerHTML:'',querySelectorAll:()=>[]}]));
global.document={getElementById:id=>targets.get(id)||null};
const row=mk();
const both={id:'v1',runId:'v1',status:'complete',rq1Complete:true,completedMethods:['assertion','baseline'],
  targetBasis:'origin',languages:['python'],rows:[row]};
const render=(run,locale)=>{
  window.renderRQ1Comparison({datasets:[run],selectedId:run.id,configured:{ready:true}},locale);
  return targets.get('cmp-results').innerHTML.split('data-cmp-kind="matching"')[1].split('</article>')[0];
};
const words=window.RQ1_COMPARISON_I18N;
for (const [locale,index] of [['en',0],['th',1],['zh-CN',2]]) {
  const html=render(both,locale);
  assert.ok(html.includes(words.linked[index]));
  assert.ok(html.includes(words.heuristicPairsCount[index].replace("{count}","5")));
  assert.ok(html.includes(words.baselineSingleTargetNote[index]));
  assert.ok(html.includes(`data-cmp-not-applicable="multiple">${words.notApplicable[index]}</td>`));
  assert.match(html,/data-cmp-segment="linked" data-cmp-value="5"/);
  assert.match(html,/data-cmp-segment="multiple" data-cmp-value="1"/);
  assert.doesNotMatch(html,/data-cmp-segment="multiple" data-cmp-value="0"/);
}
assert.deepEqual(baselineView(row).matching,{linked:5,ambiguous:2,unmatched:2,unsupported:1});
const assertion={...both,id:'v2',runId:'v2',completedMethods:['assertion'],rows:[{...row,rq1_name_baseline:null}]};
assert.doesNotMatch(render(assertion,'en'),/data-cmp-single-target|data-cmp-not-applicable="multiple"/);
""")

    def test_hybrid_third_method_uses_same_matching_but_independent_timing(self):
        self.run_js(r"""
const row=mk();
Object.assign(row,{rq1_target_basis:'origin',rq1_pair_before:1,rq1_pair_same:1,rq1_pair_after:2,rq1_pair_unclear:0,rq1_pair_history_unresolved:0});
row.rq1_vic_hybrid={...row,timingPolicy:'wilson-pairing-vic-timing-v1',schemaVersion:1,vicHistoryStatus:'complete',
  rq1_pair_before:3,rq1_pair_same:1,rq1_pair_after:0,rq1_file_before:3,rq1_file_after:0,rq1_file_unresolved:5};
const d={id:'three',runId:'three',status:'complete',rq1Complete:true,completedMethods:['assertion','baseline','hybrid'],
  targetBasis:'origin',languages:['python'],rows:[row]};
const targets=new Map(['cmp-content','cmp-results'].map(id=>[id,{innerHTML:'',querySelectorAll:()=>[]}]));
global.document={getElementById:id=>targets.get(id)||null};
const {hybridView}=window.RQ1_METHOD_COMPARISON;
assert.deepEqual(hybridView(row,'origin').matching,primaryView(row).matching);
assert.equal(hybridView(row,'origin').pairGit.before,3);
for(const [locale,index] of [['en',0],['th',1],['zh-CN',2]]) {
  window.renderRQ1Comparison({datasets:[d],selectedId:d.id,configured:{ready:true,requestedMethods:d.completedMethods}},locale);
  const html=targets.get('cmp-results').innerHTML;
  assert.match(html,/data-cmp-chart-method="hybrid"/);
  assert.ok(html.includes(window.RQ1_COMPARISON_I18N.hybridNote[index]));
  assert.match(html,/data-cmp-segment="before" data-cmp-value="3"/);
}
const bad=structuredClone(row);bad.rq1_vic_hybrid.rq1_pair_before=4;
assert.equal(hybridView(bad,'origin').matching,null);
""")

    def test_vic_original_uses_independent_denominator_and_historical_baseline_is_distinct(self):
        self.run_js(r"""
const row=mk();
row.rq1_vic_original={...row.rq1_name_baseline,schemaVersion:1,policy:'vic-standalone-pinned-v1',scope:'standalone',
  scopeKind:'runner-audited-extension',selected:8,linked:5,ambiguous:2,unmatched:1,unsupported:0,
  discovery:{folderFiles:10,nonPython:1,excludedPython:1,pythonKept:8,nonTestName:0,detectedTests:8},
  groups:[{name:'unit',tests:['tests'],src:['src'],patterns:['test_*.py'],exclude:[]}]};
const data={id:'new',runId:'2026_12_10_v999',status:'complete',rq1Complete:true,completedMethods:['assertion','vic_original'],
  targetBasis:'origin',languages:['python'],rows:[row]};
const targets=new Map(['cmp-content','cmp-results'].map(id=>[id,{innerHTML:'',querySelectorAll:()=>[]}]));
global.document={getElementById:id=>targets.get(id)||null};
const {originalView}=window.RQ1_METHOD_COMPARISON;
assert.equal(originalView(row).total,8);assert.equal(primaryView(row).total,10);
for(const [locale,index] of [['en',0],['th',1],['zh-CN',2]]) {
  window.renderRQ1Comparison({datasets:[data],selectedId:data.runId,configured:{ready:true,requestedMethods:data.completedMethods}},locale);
  const html=targets.get('cmp-results').innerHTML;
  assert.match(html,/data-cmp-chart-method="vic_original"/);
  assert.doesNotMatch(html,/data-cmp-chart-method="baseline"/);
  assert.match(html,/data-cmp-kind="vic-original-discovery"/);
  assert.ok(html.includes(window.RQ1_COMPARISON_I18N.vicOriginalNote[index].replaceAll("'","&#39;")));
}
""")

    def test_pending_original_and_hybrid_do_not_create_four_historical_method_controls(self):
        self.run_js(r"""
const row=mk();
const legacy={id:'old',runId:'old',status:'complete',rq1Complete:true,completedMethods:['assertion','baseline'],
  targetBasis:'origin',languages:['python'],rows:[row]};
const requested=['assertion','vic_original','hybrid'];
const targets=new Map(['cmp-content','cmp-results'].map(id=>[id,{innerHTML:'',querySelectorAll:()=>[]}]));
global.document={getElementById:id=>targets.get(id)||null};
for(const locale of ['en','th','zh-CN']) {
  window.renderRQ1Comparison({datasets:[legacy],selectedId:legacy.id,configured:{ready:false,requestedMethods:requested}},locale);
  const markup=targets.get('cmp-content').innerHTML;
  assert.match(markup,/data-cmp-method="primary" checked/);
  const main=markup.split('class="cmp-methods"')[1].split('</fieldset>')[0];
  assert.match(main,/data-cmp-method="primary" checked/);
  assert.match(main,/data-cmp-method="vic_original" disabled/);
  assert.match(main,/data-cmp-method="hybrid" disabled/);
  assert.doesNotMatch(main,/data-cmp-method="baseline"/);
  assert.match(markup,/data-cmp-historical-method/);
  assert.doesNotMatch(markup,/data-cmp-method="baseline" checked/);
}
""")

    def test_missing_and_inconsistent_counts_are_not_zero_or_pooled(self):
        self.run_js(r"""
const measured=baselineView(mk());
let row=mk(); delete row.rq1_name_baseline;
assert.equal(baselineView(row).matching,null);
const mixed=aggregate([measured,baselineView(row)]);
assert.equal(mixed.total,20);
assert.equal(mixed.matching,null);
assert.equal(mixed.timing,null);
assert.equal(mixed.rules,null);
assert.equal(mixed.pr,null);
row=mk(); row.rq1_name_baseline.selected=9;
assert.equal(baselineView(row).matching,null);
row=mk(); row.rq1_name_baseline.before=3;
assert.equal(baselineView(row).matching.linked,5);
assert.equal(baselineView(row).timing,null);
row=mk(); row.rq1_name_baseline.pr.unavailable=0;
assert.equal(baselineView(row).pr,null);
row=mk(); row.rq1_file_before=null;
assert.equal(primaryView(row).timing,null);
""")

    def test_v2_rule_yield_and_version_labels_without_relabeling_legacy(self):
        self.run_js(r"""
const old=mk(), revised=mk('apache-iceberg-python');
revised.rq1_name_baseline.schemaVersion=2;
revised.rq1_name_baseline.rule_counts={same_name:1,test_init:1,name_as_path:1,drop_last_word:1,similar_name:1};
const v1=baselineView(old),v2=baselineView(revised);
assert.equal(v1.schemaVersion,1);
assert.equal(Object.hasOwn(v1.rules,'similar_name'),false);
assert.equal(v2.schemaVersion,2);
assert.equal(aggregate([v2,v2]).rules.similar_name,2);
assert.equal(aggregate([v1,v2]).matching,null);
const bad=structuredClone(revised); delete bad.rq1_name_baseline.rule_counts.similar_name;
assert.equal(baselineView(bad).rules,null);
const targets=new Map(['cmp-content','cmp-results'].map(id=>[id,{innerHTML:'',querySelectorAll:()=>[]}]));
global.document={getElementById:id=>targets.get(id)||null};
const build=(id,row)=>({id,runId:id,status:'complete',rq1Complete:true,targetBasis:'origin',languages:['python'],rows:[row]});
const first=build('v2',revised),legacy=build('v1',old);
for(const [locale,index] of [['en',0],['th',1],['zh-CN',2]]){
  window.renderRQ1Comparison({datasets:[first,legacy],latestRunId:'v2',latestRunCompletedMethods:['baseline'],configured:{methodReady:false}},locale);
  const html=targets.get('cmp-results').innerHTML;
  assert.ok(html.includes(window.RQ1_COMPARISON_I18N.baselineV2Note[index]));
  assert.match(html,/data-cmp-segment="similar_name" data-cmp-value="1"/);
  assert.ok(html.includes(window.RQ1_COMPARISON_I18N.similar_name[index]));
  window.renderRQ1Comparison({datasets:[legacy],selectedId:'v1',configured:{ready:true}},locale);
  const oldHtml=targets.get('cmp-results').innerHTML;
  assert.ok(oldHtml.includes(window.RQ1_COMPARISON_I18N.baselineV1Note[index]));
  assert.doesNotMatch(oldHtml,/data-cmp-segment="similar_name"/);
}
""")

    def test_repository_composition_is_visible_in_discovery_and_uses_full_pinned_inventory(self):
        self.run_js(r"""
vm.runInThisContext(fs.readFileSync('Wilson/web/results_i18n.js','utf8'));
vm.runInThisContext(fs.readFileSync('Wilson/web/charts.js','utf8'));
const targets=new Map(['cmp-content','cmp-results'].map(id=>[id,{innerHTML:'',querySelectorAll:()=>[]}]));
const methods=['primary','baseline'].map(method=>({dataset:{cmpMethod:method},checked:true,addEventListener(event,fn){this.change=fn}}));
const repos=['apache-beam','apache-iceberg-python'].map(repo=>({dataset:{cmpRepo:repo},checked:true,addEventListener(event,fn){this.change=fn}}));
targets.get('cmp-content').querySelectorAll=s=>s==='[data-cmp-method]'?methods:s==='[data-cmp-repo]'?repos:[];
targets.set('cmp-mode',{addEventListener(event,fn){this.change=fn}});
global.document={getElementById:id=>targets.get(id)||null};
const run={id:'2026_12_09_v001',runId:'2026_12_09_v001',status:'complete',rq1Complete:true,
  targetBasis:'origin',languages:['python'],rows:[mk('apache-beam'),mk('apache-iceberg-python'),mk('apache-beam','manual'),mk('apache-iceberg-python','manual')],
  figures:[{id:'languages',data:{schemaVersion:1,id:'languages',kind:'stacked',unit:'files',
  categories:['python','java','other'],selectedLanguages:['python'],rows:[
    {repo:'apache-beam',available:true,total:100,values:{python:30,java:60,other:10}},
    {repo:'apache-iceberg-python',available:true,total:50,values:{python:25,java:5,other:20}}
  ]}}]};
window.renderRQ1Comparison({datasets:[run],selectedId:run.id,configured:{ready:true}},'en');
const comp=()=>targets.get('cmp-results').innerHTML.split('data-cmp-kind="composition"')[1].split('data-cmp-kind="discovery"')[0];
assert.match(comp(),/Repository language composition/);
assert.match(comp(),/data-viz-segment="java"/);
assert.match(comp(),/apache-beam/);
assert.match(comp(),/apache-iceberg-python/);
assert.match(comp(),/100/);
repos[1].checked=false;repos[1].change();
assert.doesNotMatch(comp(),/apache-iceberg-python/);
targets.get('cmp-mode').change({target:{value:'manual'}});
assert.match(comp(),/100/);
methods.forEach(m=>{m.checked=false;m.change()});
assert.match(comp(),/data-viz-segment="java"/);
assert.doesNotMatch(targets.get('cmp-results').innerHTML,/data-cmp-kind="matching"/);
run.figures=[];
window.renderRQ1Comparison({datasets:[run],selectedId:run.id,configured:{ready:true}},'en');
assert.match(comp(),/No verified complete-repository composition data/);
""")

    def test_shared_discovery_and_independent_vic_reference_respect_filters_and_pins(self):
        self.run_js(r"""
const targets=new Map(['cmp-content','cmp-results'].map(id=>[id,{innerHTML:'',querySelectorAll:()=>[]}]));
const methods=['primary','baseline'].map(method=>({dataset:{cmpMethod:method},checked:true,addEventListener(event,fn){this.change=fn}}));
const repoIds=['apache-airflow','apache-iceberg-python','apache-superset'];
const repos=repoIds.map(repo=>({dataset:{cmpRepo:repo},checked:true,addEventListener(event,fn){this.change=fn}}));
const scales=['count','share'].map(scale=>({dataset:{cmpScale:scale},classList:{toggle(){}},setAttribute(){},addEventListener(event,fn){this.click=fn}}));
targets.get('cmp-content').querySelectorAll=s=>s==='[data-cmp-method]'?methods:s==='[data-cmp-repo]'?repos:s==='[data-cmp-scale]'?scales:[];
targets.set('cmp-mode',{addEventListener(event,fn){this.change=fn}});
global.document={getElementById:id=>targets.get(id)||null};
const make=(repo,mode,total,sha)=>({...mk(repo,mode),total,sha});
const airflow='3d1c11431dd33273b5971e257d51225fd2dbf4f2';
const iceberg='9abf5b1919f5767b8bd70a8fc9135183a7026257';
const nativeIceberg='c7f78348921410028441d246b044198fc682c805';
const ref={schemaVersion:1,sourceKind:'native-vic-aggregate',sources:[{path:'Vic/data/stage_counts.csv'}],
 repositories:{'apache-airflow':{sha:airflow,counts:{folderFiles:4312,nonPython:235,excludedPython:1057,pythonKept:3020,nonTestName:1033,detectedTests:1987}},
 'apache-iceberg-python':{sha:nativeIceberg,counts:{folderFiles:138,nonPython:14,excludedPython:29,pythonKept:95,nonTestName:5,detectedTests:90}}}};
const run={id:'run',runId:'run',status:'complete',rq1Complete:true,targetBasis:'origin',languages:['python'],
 rows:[make(repoIds[0],'included',8842,airflow),make(repoIds[1],'included',325,iceberg),make(repoIds[2],'included',12000,'a'.repeat(40)),
       make(repoIds[0],'automatic',7834,airflow),make(repoIds[1],'automatic',320,iceberg),make(repoIds[2],'automatic',11000,'a'.repeat(40))]};
const data={datasets:[run],selectedId:'run',configured:{ready:true},vicDiscoveryReference:ref};
const html=()=>targets.get('cmp-results').innerHTML;
const native=()=>html().split('data-cmp-native-reference')[1]?.split('</aside>')[0]||'';
const block=id=>html().split('data-cmp-discovery-repo="'+id+'"')[1]?.split('data-cmp-discovery-repo=')[0]||'';
for(const [locale,index] of [['en',0],['th',1],['zh-CN',2]]){
 window.renderRQ1Comparison(data,locale);
 assert.ok(html().includes(window.RQ1_COMPARISON_I18N.commonDiscoveryDesc[index]));
 assert.ok(html().includes(window.RQ1_COMPARISON_I18N.nativeDiscoveryBoundary[index].replaceAll("'","&#39;")));
 assert.match(native(),/data-cmp-native-repo="apache-airflow" data-cmp-native-pin="same"/);
 assert.match(native(),/data-cmp-native-repo="apache-iceberg-python" data-cmp-native-pin="different"/);
 assert.match(native(),/data-cmp-native-repo="apache-superset" data-cmp-native-pin="unavailable"/);
 assert.match(native(),/data-cmp-native-field="folderFiles">4,312</);
 assert.match(native(),/data-cmp-native-field="detectedTests">1,987</);
 assert.match(native(),/8,842/);
 assert.match(block('apache-airflow'),/data-cmp-discovery-reference="vic-standalone" data-cmp-reference-pin="same" data-cmp-reference-selected="1987" data-cmp-reference-total="4312"/);
 assert.match(block('apache-airflow'),/data-cmp-discovery-segment="native_selected" data-cmp-discovery-value="1987"[^>]*>46\.1%<\/span>/);
 assert.match(block('apache-airflow'),/1,987 · 46\.1%/);
 assert.match(block('apache-iceberg-python'),/data-cmp-reference-pin="different" data-cmp-reference-selected="90"/);
 assert.match(block('apache-superset'),/data-cmp-reference-pin="unavailable"/);
 assert.doesNotMatch(block('apache-superset'),/data-cmp-discovery-segment="native_selected"/);
 assert.doesNotMatch(block('*'),/data-cmp-discovery-reference=/);
}
targets.get('cmp-mode').change({target:{value:'automatic'}});
assert.match(native(),/7,834/); assert.match(native(),/data-cmp-native-field="folderFiles">4,312</);
scales[0].click();
assert.match(block('apache-airflow'),/data-cmp-discovery-segment="native_selected" data-cmp-discovery-value="1987"[^>]*>1,987<\/span>/);
scales[1].click();
repos[1].checked=false; repos[1].change();
assert.doesNotMatch(native(),/apache-iceberg-python/);
methods[1].checked=false; methods[1].change();
assert.equal(native(),'');
assert.match(html(),/data-cmp-kind="discovery"/);
assert.doesNotMatch(html(),/data-cmp-discovery-reference=/);
methods[1].checked=true; methods[1].change();
assert.match(native(),/1,987/);
// Bad source partitions are unavailable rather than silently showing counts.
ref.repositories['apache-airflow'].counts.detectedTests=0;
window.renderRQ1Comparison(data,'en');
assert.match(native(),/data-cmp-native-repo="apache-airflow" data-cmp-native-pin="unavailable"/);
assert.doesNotMatch(native(),/data-cmp-native-field="detectedTests">0</);
assert.match(block('apache-airflow'),/data-cmp-reference-pin="unavailable"/);
assert.doesNotMatch(block('apache-airflow'),/data-cmp-discovery-segment="native_selected"/);
""")

    def test_runner_replay_prefers_same_pin_native_then_replay_and_keeps_provenance(self):
        self.run_js(r"""
const targets=new Map(['cmp-content','cmp-results'].map(id=>[id,{innerHTML:'',querySelectorAll:()=>[]}]));
const repoIds=['apache-airflow','apache-iceberg-python','apache-burr','apache-libcloud','apache-superset'];
const pins=Object.fromEntries(repoIds.map((r,i)=>[r,String(i+1).repeat(40)]));
const nativeIceberg='a'.repeat(40);
const counts=(all,np,skip,kept,other,tests)=>({folderFiles:all,nonPython:np,excludedPython:skip,pythonKept:kept,nonTestName:other,detectedTests:tests});
const air=counts(4312,235,1057,3020,1033,1987), ice=counts(138,14,29,95,5,90);
const entries={
 'apache-airflow':[air,'vic_airflow_original_scope','dev/breeze/src/airflow_breeze/utils/run_tests.py'],
 'apache-iceberg-python':[ice,'vic_pyiceberg_original_scope','Makefile'],
 'apache-burr':[counts(52,1,7,44,2,42),'burr_ordinary_ci_mixed_scope','.github/workflows/python-package.yml'],
 'apache-libcloud':[counts(2395,2246,2,147,11,136),'libcloud_ordinary_unit_scope','tox.ini'],
 'apache-superset':[counts(1653,12,325,1316,191,1125),'superset_unit_ci_scope','pytest.ini']};
const scope=(note,path)=>({folders:['tests'],exclusions:[{kind:'folder',path:'tests/integration',reason:'integration'}],patterns:['test_*.py'],
  evidence:[{path,start:18,end:32,description:'Pinned runner evidence <original>'}],note});
const replay={schemaVersion:1,sourceKind:'vic-style-runner-replay',source:'web/data/vic_discovery_replay.json',
 sources:[{path:'Wilson/web/data/vic_discovery_replay.json'}],
 repositories:Object.fromEntries(repoIds.map(r=>[r,{sha:pins[r],counts:entries[r][0],scope:scope(entries[r][1],entries[r][2])}]))};
const ref={schemaVersion:1,sourceKind:'native-vic-aggregate',sources:[{path:'Vic/data/stage_counts.csv'}],
 repositories:{'apache-airflow':{sha:pins['apache-airflow'],counts:air},'apache-iceberg-python':{sha:nativeIceberg,counts:ice}}};
const run={id:'run',runId:'run',status:'complete',rq1Complete:true,targetBasis:'origin',languages:['python'],
 rows:repoIds.map(r=>({...mk(r,'automatic'),total:1500,sha:pins[r]}))};
const data={datasets:[run],selectedId:'run',configured:{ready:true},vicDiscoveryReference:ref,vicDiscoveryReplay:replay};
global.document={getElementById:id=>targets.get(id)||null};
const html=()=>targets.get('cmp-results').innerHTML;
const row=repo=>html().split('data-cmp-native-repo="'+repo+'"')[1]?.split('</tr>')[0]||'';
const block=repo=>html().split('data-cmp-discovery-repo="'+repo+'"')[1]?.split('data-cmp-discovery-repo=')[0]||'';
const detail=repo=>html().split('data-cmp-reference-evidence="'+repo+'"')[1]?.split('</details>')[0]||'';
for(const [locale,index] of [['en',0],['th',1],['zh-CN',2]]){
 window.renderRQ1Comparison(data,locale);
 for(const repo of repoIds){
   const kind=repo==='apache-airflow'?'native-vic-aggregate':'vic-style-runner-replay';
   assert.match(row(repo),new RegExp('data-cmp-native-pin="same" data-cmp-reference-source-kind="'+kind+'"'));
   assert.match(block(repo),new RegExp('data-cmp-reference-source-kind="'+kind+'"'));
   assert.equal((block(repo).match(/data-cmp-discovery-reference=/g)||[]).length,1);
   assert.match(detail(repo),/test_\*\.py/);
   assert.match(detail(repo),/tests\/integration/);
   assert.match(detail(repo),/lang="en">Pinned runner evidence &lt;original&gt;/);
   assert.ok(detail(repo).includes(window.RQ1_COMPARISON_I18N['replayNote_'+entries[repo][1]][index].replaceAll('’','’').replaceAll("'","&#39;")));
 }
 assert.match(detail('apache-airflow'),/https:\/\/github\.com\/apache\/airflow\/blob\/[0-9a-f]{40}\/dev\/breeze\/src\/airflow_breeze\/utils\/run_tests\.py#L18-L32/);
 assert.ok(detail('apache-airflow').includes(window.RQ1_COMPARISON_I18N.replayCorroboratedNative[index]));
 assert.ok(detail('apache-iceberg-python').includes(window.RQ1_COMPARISON_I18N.historicalVicRetained[index]));
 assert.match(detail('apache-iceberg-python'),new RegExp(nativeIceberg));
 assert.match(row('apache-burr'),/data-cmp-native-field="detectedTests">42</);
 assert.match(row('apache-libcloud'),/data-cmp-native-field="detectedTests">136</);
 assert.match(row('apache-superset'),/data-cmp-native-field="detectedTests">1,125</);
 assert.match(html(),/href="web\/data\/vic_discovery_replay\.json"/);
}
// A replay from another pin is not silently substituted; preserve historical
// native provenance only where an original result is actually available.
replay.repositories['apache-iceberg-python'].sha='b'.repeat(40);
replay.repositories['apache-burr'].sha='c'.repeat(40);
window.renderRQ1Comparison(data,'en');
assert.match(row('apache-iceberg-python'),/data-cmp-native-pin="different" data-cmp-reference-source-kind="native-vic-aggregate"/);
assert.match(block('apache-iceberg-python'),/data-cmp-reference-pin="different" data-cmp-reference-selected="90"/);
assert.match(row('apache-burr'),/data-cmp-native-pin="unavailable"/);
assert.doesNotMatch(block('apache-burr'),/data-cmp-discovery-segment="native_selected"/);
// Native priority remains even if a same-pin replay disagrees on scope counts;
// do not attach mismatched runner evidence to the original result.
replay.repositories['apache-airflow'].counts=counts(10,2,1,7,3,4);
window.renderRQ1Comparison(data,'en');
assert.match(row('apache-airflow'),/data-cmp-native-field="detectedTests">1,987</);
assert.doesNotMatch(detail('apache-airflow'),/test_\*\.py/);
""")

    def test_pinned_discovery_scope_explains_inclusion_patterns_exclusions_and_passthrough(self):
        self.run_js(r"""
const targets=new Map(['cmp-content','cmp-results'].map(id=>[id,{innerHTML:'',querySelectorAll:()=>[]}]));
global.document={getElementById:id=>targets.get(id)||null};
const configs={
 'apache-airflow':['3d1c11431dd33273b5971e257d51225fd2dbf4f2',['providers'],['test_*.py'],['airflow-core/tests/system'],'applied','scopeWhyAirflowUnits','scopeWhyAirflowPattern','scopeWhyAirflowSystem'],
 'apache-iceberg-python':['9abf5b1919f5767b8bd70a8fc9135183a7026257',['tests'],['test_*.py','*_test.py'],['tests/integration','tests/benchmark','tests/notebooks'],'applied','scopeWhyIcebergRoot','scopeWhyPytestDefaults','scopeWhyIcebergOther'],
 'apache-libcloud':['7969fcb07ea2a0846157e55f6e5a68568de00fab',['libcloud/test','integration/storage'],['test_*.py','*_test.py'],['libcloud/test/benchmarks'],'no_supported_rule','scopeWhyLibcloudRoot','scopeWhyPytestDefaults','scopeWhyLibcloudBenchmark'],
 'apache-burr':['d55f80c52ed98a176a2ff77f610198687e801e4f',['tests','examples'],['test_*.py','*_test.py','validate_examples.py'],['tests/integrations/persisters'],'no_supported_rule','scopeWhyBurrRoot','scopeWhyBurrExamplePattern','scopeWhyBurrPersisters'],
 'apache-superset':['0966aa6cf70451fb518c2f3fc636f1c65857195b',['superset-core/tests','superset-frontend/src'],['test_*.py','*_tests.py','*.test.[jt]s'],['superset-frontend/playwright/tests'],'applied','scopeWhySupersetCore','scopeWhySupersetPatterns','scopeWhySupersetPlaywright']
};
const repos=Object.keys(configs);
const run={id:'2026_12_09_v007',runId:'2026_12_09_v007',status:'complete',rq1Complete:true,targetBasis:'origin',languages:['python'],
  manualExcludeFolders:Object.fromEntries(repos.map(r=>[r,configs[r][3]])),
  rows:repos.flatMap(r=>['included','automatic','manual'].map(mode=>{
    const [sha,test_folders,patterns,manual,status]=configs[r];
    const scope_status=mode==='included'?'baseline':mode==='automatic'?status:r==='apache-superset'?'partial_match':'applied';
    return {...mk(r,mode),sha,test_folders,patterns,scope_status,total:100,excluded_files:mode==='included'||scope_status==='no_supported_rule'?0:2,
      research_scope_rules:r==='apache-libcloud'?[{path:'libcloud/test/common/test_gandi.py',kind:'file',reason:'fixture_only',excluded_files:1}]:[],
      scope_rules:mode==='manual'?[{source:'exclude_folders',reason:'Manual folder exclusion',kind:'folder',targets:manual.map(path=>({path,eligible:2}))}]:[]};
  }))};
const planned={ready:true,repositories:repos,testFolders:{'apache-burr':['planned_dir']},patterns:{'apache-burr':['new_*.py']}};
const data={datasets:[run],selectedId:run.id,configured:planned};
const markup=()=>targets.get('cmp-results').innerHTML;
const safe=s=>s.replaceAll('&','&amp;').replaceAll("'",'&#39;').replaceAll('<','&lt;').replaceAll('>','&gt;').replaceAll('"','&quot;');
const has=(key,i)=>assert.ok(markup().includes(safe(window.RQ1_COMPARISON_I18N[key][i])),key+' missing at '+i);
for(const [locale,i] of [['en',0],['th',1],['zh-CN',2]]){
  window.renderRQ1Comparison(data,locale);
  for(const config of Object.values(configs)) config.slice(5).forEach(k=>has(k,i));
  ['scopeWhyIncluded','scopeWhyAutomaticApplied','scopeWhyAutomaticDirect','scopeWhyLibcloudDirect','scopeWhyBurrDirect',
  'scopeWhyManualPartial','scopeResearchNotRunner','scopeWhySupersetFrontendPatterns','scopeAuditUnavailable'].forEach(k=>has(k,i));
  assert.match(markup(),/data-cmp-scope-decision="automatic" data-cmp-scope-status="no_supported_rule"/);
  assert.match(markup(),/data-cmp-scope-decision="manual" data-cmp-scope-status="partial_match"/);
  assert.match(markup(),/https:\/\/github\.com\/apache\/libcloud\/blob\/7969fcb07ea2a0846157e55f6e5a68568de00fab\/tox\.ini#L36-L44/);
  assert.match(markup(),/https:\/\/github\.com\/apache\/libcloud\/blob\/7969fcb07ea2a0846157e55f6e5a68568de00fab\/libcloud\/test\/common\/test_gandi\.py/);
  assert.match(markup(),/href="\.\.\/Wilson\/DISCOVERY_RATIONALE\.md"/);
}
// Another pin and planned settings cannot inherit the reviewed scope wording;
// a saved no_supported_rule still has its general conservative interpretation.
run.rows=run.rows.map(r=>({...r,sha:'f'.repeat(40)}));
window.renderRQ1Comparison(data,'en');
has('scopeAuditUnavailable',0);has('scopeWhyAutomaticDirect',0);
for(const key of ['scopeWhyAirflowPattern','scopeWhyLibcloudDirect','scopeWhyBurrDirect','scopeWhyBurrExamplePattern']){
  assert.ok(!markup().includes(safe(window.RQ1_COMPARISON_I18N[key][0])),key+' wrongly inherited');
}
assert.match(markup(),/planned_dir/);
assert.doesNotMatch(markup(),/github\.com\/apache\/libcloud\/blob\/7969fcb0/);
""")

    def test_rendering_filter_handlers_and_all_three_locales(self):
        self.run_js(r"""
const targets=new Map(['cmp-content','cmp-results','cmp-nav-title','cmp-kicker','cmp-description','cmp-chip','comparison-title','cmp-selected-repos'].map(id=>[id,{innerHTML:'',textContent:'', querySelectorAll:()=>[]}]));
const methods=['primary','baseline'].map(method=>({dataset:{cmpMethod:method},checked:true,addEventListener(event,fn){this.change=fn}}));
const repoInputs=['apache-beam','apache-iceberg-python','apache-iceberg'].map(repo=>({dataset:{cmpRepo:repo},checked:true,addEventListener(event,fn){this.change=fn}}));
const buttons=['count','share'].map(scale=>({dataset:{cmpScale:scale},classList:{toggle(){}},setAttribute(){},addEventListener(event,fn){this.click=fn}}));
targets.get('cmp-content').querySelectorAll=(selector)=>selector==='[data-cmp-method]'?methods:selector==='[data-cmp-repo]'?repoInputs:selector==='[data-cmp-scale]'?buttons:[];
const runControl={addEventListener(event,fn){this.change=fn}}; targets.set('cmp-run',runControl);
const modeControl={addEventListener(event,fn){this.change=fn}}; targets.set('cmp-mode',modeControl);
global.document={getElementById:id=>targets.get(id)||null};
const archive={id:'2026_12_09_v002',runId:'2026_12_09_v002',status:'complete',rq1Complete:true,targetBasis:'origin',languages:['python'], rows:[
 mk('apache-beam'),mk('apache-iceberg-python'),mk('apache-beam','automatic'),mk('apache-iceberg-python','automatic')
]};
archive.rows[0].rq1_file_before=0;
archive.rows[0].rq1_file_unresolved=7;
const old={id:'origin',rq1Complete:true,status:'complete',targetBasis:'origin',languages:null,rows:[mk('apache-beam'),mk('apache-iceberg-python'),mk('apache-iceberg')]};
old.rows.forEach(row=>delete row.rq1_name_baseline);
const data={selectedId:archive.id,configured:{ready:true,repositories:['apache-beam','apache-iceberg-python']},datasets:[archive,old]};
window.renderRQ1Comparison(data,'en');
assert.match(targets.get('cmp-content').innerHTML,/Name Baseline \(Vic\)/);
assert.match(targets.get('cmp-results').innerHTML,/n = 20 selected files/);
assert.match(targets.get('cmp-results').innerHTML,/data-cmp-kind="pr"/);
assert.match(targets.get('cmp-results').innerHTML,/Share of heuristic links: 0–100%/);
assert.match(targets.get('cmp-results').innerHTML,/Share of Git-level Same links: 0–100%/);
assert.match(targets.get('cmp-results').innerHTML,/data-cmp-segment="unresolved" data-cmp-value="12"/);
assert.match(targets.get('cmp-results').innerHTML,/progress-bar-striped progress-bar-animated/);
assert.match(targets.get('cmp-results').innerHTML,/data-cmp-before="0"[^>]*>[^]*?<strong>0 · 0\.0%<\/strong>/);
assert.match(targets.get('cmp-results').innerHTML,/data-cmp-before="1"[^>]*>[^]*?<strong>1 · 10\.0%<\/strong>/);
assert.match(targets.get('cmp-content').innerHTML,/data-cmp-scale="count" data-cmp-scale-location="toolbar"/);
assert.doesNotMatch(targets.get('cmp-results').innerHTML,/data-cmp-scale=/);
assert.match(targets.get('cmp-results').innerHTML,/data-cmp-before="1"[^>]*>[^]*?<strong>1 · 10\.0%<\/strong>/);
assert.match(targets.get('cmp-results').innerHTML,/data-cmp-chip-for="single"[^>]*>[^]*?<strong>20\.0%<\/strong>/);
assert.doesNotMatch(targets.get('cmp-results').innerHTML,/cmp-bar-labels|cmp-bar-value/);
assert.doesNotMatch(targets.get('cmp-results').innerHTML,/<img\b/);
repoInputs[0].checked=false; repoInputs[0].change();
assert.match(targets.get('cmp-results').innerHTML,/n = 10 selected files/);
assert.doesNotMatch(targets.get('cmp-results').innerHTML,/data-cmp-chart-repo="apache-beam"/);
buttons[0].click();
assert.match(targets.get('cmp-results').innerHTML,/Count scale: 0–10/);
assert.equal(window.RQ1_ACTIVE_SELECTION().scale,'count');
assert.match(targets.get('cmp-results').innerHTML,/data-cmp-before="1"[^>]*>[^]*?<strong>1 · 10\.0%<\/strong>/);
assert.match(targets.get('cmp-results').innerHTML,/data-cmp-chip-for="single"[^>]*>[^]*?<strong>2<\/strong>/);
buttons[1].click();
assert.match(targets.get('cmp-results').innerHTML,/Share of selected files: 0–100%/);
methods[0].checked=false; methods[0].change();
assert.doesNotMatch(targets.get('cmp-results').innerHTML,/data-cmp-chart-method="primary"/);
for(const [language,index] of [['th',1],['zh-CN',2]]) {
  window.renderRQ1Comparison(data,language);
  assert.equal(targets.get('comparison-title').textContent,window.RQ1_COMPARISON_I18N.title[index]);
  assert.doesNotMatch(targets.get('cmp-results').innerHTML,/data-cmp-chart-method="primary"/);
  assert.doesNotMatch(targets.get('cmp-results').innerHTML,/data-cmp-chart-repo="apache-beam"/);
}
runControl.change({target:{value:'origin'}});
let markup=targets.get('cmp-content').innerHTML;
assert.match(markup,/data-cmp-repo="apache-iceberg">/); // historical only, not checked
assert.match(markup,/data-cmp-repo="apache-iceberg-python" checked/);
assert.match(targets.get('cmp-results').innerHTML,/不可用不等于零/);
assert.doesNotMatch(targets.get('cmp-results').innerHTML,/data-cmp-segment=/);
assert.match(targets.get('cmp-results').innerHTML,/data-cmp-before=""[^>]*>[^]*?<strong>不可用<\/strong>/);
""")

    def test_paired_snapshot_selection_and_byte_exact_original_csv(self):
        self.run_js(r"""
const control=()=>({addEventListener(event,fn){this[event]=fn}});
const targets = new Map(['cmp-content','cmp-results','cmp-nav-title','cmp-primary-label','cmp-primary-desc','cmp-basis-note','cmp-selected-repos'].map(id=>[id,{...control(),innerHTML:'',textContent:'',querySelectorAll:()=>[]}]));
targets.set('cmp-run',control()); targets.set('cmp-mode',control());
const field={hidden:true,set innerHTML(html){
 this.markup=html;if(html)targets.set('cmp-basis',{...control(),value:'primary'});else targets.delete('cmp-basis');
},get innerHTML(){return this.markup}};
targets.set('cmp-basis-field',field);
const input={dataset:{cmpRepo:'apache-beam'},checked:true,...control()};
targets.get('cmp-content').querySelectorAll=sel=>sel==='[data-cmp-repo]'?[input]:[];
let blob, filename;
const getCsvButton=captureCsvButton(targets.get('cmp-results'));
global.document={getElementById:id=>targets.get(id)||null,createElement:()=>({click(){filename=this.download},remove(){}}),body:{append(){}}};
URL.createObjectURL=b=>{blob=b;return 'blob:comparison'};
URL.revokeObjectURL=()=>{};
global.setTimeout=fn=>fn();
const row=mk();
row.rq1_snapshot_baseline={...mk(),rq1_target_basis:'snapshot',rq1_matched:3,rq1_review_required:2};
const snapshot=window.RQ1_METHOD_COMPARISON.snapshotView(row);
assert.equal(snapshot.matching.single,3);
const incompatible=mk('apache-spark');
incompatible.rq1_snapshot_baseline={...mk(),rq1_target_basis:'snapshot',rq1_selected:11};
assert.equal(window.RQ1_METHOD_COMPARISON.snapshotView(incompatible),null);
const original=Buffer.from('\ufeffrepo,test_candidates,rq1_selected,notes\r\napache-beam,12,10,"測試"\r\napache-spark,12,10,"other repo"\r\n','utf8');
const validRun={summaryCsv:csvEnvelope(original),id:'2026_12_09_v004',runId:'2026_12_09_v004',status:'complete',rq1Complete:true,targetBasis:'origin',languages:['python'],rows:[row,incompatible],source:'web/data/2026_12_09_v004/summary.csv',archive:true};
const data={configured:{ready:true,repositories:['apache-beam']},selectedId:validRun.id,datasets:[validRun]};
window.renderRQ1Comparison(data,'en');
assert.equal(field.hidden,false);
assert.match(field.innerHTML,/Snapshot/);
targets.get('cmp-basis').change({target:{value:'snapshot'}});
assert.equal(targets.get('cmp-primary-label').textContent,'Assertion · Snapshot');
assert.match(targets.get('cmp-results').innerHTML,/data-cmp-segment="single" data-cmp-value="3"/);
assert.match(targets.get('cmp-results').innerHTML,/12 discovered test files/);
assert.match(targets.get('cmp-results').innerHTML,/Download original summary CSV/);
assert.match(targets.get('cmp-results').innerHTML,/data-summary-csv="2026_12_09_v004"/);
getCsvButton().click();
assert.equal(filename,'2026_12_09_v004_summary.csv');
assert.match(blob.type,/^text\/csv/);
blob.arrayBuffer().then(raw=>assert.deepEqual(Buffer.from(raw),original));
input.dataset.cmpRepo='apache-spark'; input.checked=true;input.change();
assert.equal(field.hidden,true);
assert.equal(targets.get('cmp-primary-label').textContent,'Assertion · Origin');
assert.match(targets.get('cmp-results').innerHTML,/data-cmp-segment="single" data-cmp-value="4"/);
""")

    def test_explicit_single_method_archives_and_combined_run_are_selectable_in_all_locales(self):
        self.run_js(r"""
const control=()=>({addEventListener(event,fn){this[event]=fn}});
const targets=new Map(['cmp-content','cmp-results'].map(id=>[
  id,{...control(),innerHTML:'',querySelectorAll:()=>[]}
]));
targets.set('cmp-run',control()); targets.set('cmp-mode',control());
let blob, filename;
const getCsvButton=captureCsvButton(targets.get('cmp-results'));
global.document={getElementById:id=>targets.get(id)||null,
  createElement:()=>({click(){filename=this.download},remove(){}}),body:{append(){}}};
URL.createObjectURL=b=>{blob=b;return 'blob:comparison'};
URL.revokeObjectURL=()=>{};
global.setTimeout=fn=>fn();
const common={targetBasis:'origin',languages:['python'],archive:true};
const original=Buffer.from('repo,test_candidates,rq1_selected,rq1_name_baseline\r\napache-beam,12,10,"{}"\r\n');
const baselineOnly={
 ...common,summaryCsv:csvEnvelope(original),id:'2026_12_09_v007',runId:'2026_12_09_v007',status:'baseline-complete',
 rq1Complete:false,requestedMethods:['baseline'],completedMethods:['baseline'],
 // No assertion measurement fields are available in a baseline-only result.
 rows:[{repo:'apache-beam',mode:'included',active:true,test_candidates:12,rq1_selected:10,rq1_name_baseline:baseline}]
};
const both={
 ...common,id:'2026_12_09_v006',runId:'2026_12_09_v006',status:'complete',
 rq1Complete:true,requestedMethods:['assertion','baseline'],completedMethods:['assertion','baseline'],
 rows:[mk()]
};
const assertionOnly={
 ...common,id:'2026_12_09_v005',runId:'2026_12_09_v005',status:'complete',
 rq1Complete:true,requestedMethods:['assertion'],completedMethods:['assertion'],
 rows:[mk()]
};
delete assertionOnly.rows[0].rq1_name_baseline;
const data={selectedId:both.id,datasets:[both,assertionOnly],partialRuns:[baselineOnly],
 configured:{ready:false,baselineOnly:true,methodReady:true,methodRunId:baselineOnly.id,repositories:['apache-beam']}};
for (const [locale,index] of [['en',0],['th',1],['zh-CN',2]]) {
  window.renderRQ1Comparison(data,locale);
  const markup=targets.get('cmp-content').innerHTML, charts=targets.get('cmp-results').innerHTML;
  assert.match(markup,/value="2026_12_09_v007" selected/);
  assert.match(markup,/data-cmp-method="primary" disabled/);
  assert.match(markup,/data-cmp-method="baseline" checked/);
  assert.ok(markup.includes(window.RQ1_COMPARISON_I18N.baselineOnlyRun[index]));
  assert.ok(markup.includes(window.RQ1_COMPARISON_I18N.methodNotRun[index]));
  assert.ok(markup.includes(window.RQ1_COMPARISON_I18N.baselineOnlyDesc[index]));
  assert.doesNotMatch(charts,/data-cmp-chart-method="primary"/);
  assert.match(charts,/data-cmp-chart-method="baseline"/);
  assert.match(charts,/data-cmp-segment="linked" data-cmp-value="5"/);
  assert.match(charts,/data-cmp-segment="unresolved" data-cmp-value="6"/);
  assert.match(charts,/data-cmp-before="1"/);
}
getCsvButton().click();
assert.equal(filename,'2026_12_09_v007_summary.csv');
assert.match(blob.type,/^text\/csv/);
blob.arrayBuffer().then(raw=>assert.deepEqual(Buffer.from(raw),original));
// Moving from a method-constrained run to the combined run activates both.
targets.get('cmp-run').change({target:{value:both.id}});
assert.match(targets.get('cmp-content').innerHTML,/data-cmp-method="primary" checked/);
assert.match(targets.get('cmp-content').innerHTML,/data-cmp-method="baseline" checked/);
assert.match(targets.get('cmp-results').innerHTML,/data-cmp-chart-method="primary"/);
assert.match(targets.get('cmp-results').innerHTML,/data-cmp-chart-method="baseline"/);
targets.get('cmp-run').change({target:{value:assertionOnly.id}});
assert.match(targets.get('cmp-content').innerHTML,/data-cmp-method="baseline" disabled/);
assert.match(targets.get('cmp-content').innerHTML,/data-cmp-method="primary" checked/);
assert.doesNotMatch(targets.get('cmp-results').innerHTML,/data-cmp-chart-method="baseline"/);
assert.match(targets.get('cmp-results').innerHTML,/data-cmp-chart-method="primary"/);
""")

    def test_zero_denominator_is_not_a_percentage(self):
        self.run_js(r"""
const row=mk();
const zero=object=>Object.fromEntries(Object.keys(object).map(key=>[key,0]));
row.rq1_selected=0;
row.rq1_name_baseline={...zero(baseline),schemaVersion:1,rule_counts:zero(baseline.rule_counts),pr:zero(baseline.pr)};
const v=baselineView(row);
assert.equal(v.total,0);
assert.deepEqual(v.timing,{before:0,same:0,after:0,unclear:0,mixed:0,unresolved:0});
assert.equal(aggregate([v]).total,0);
""")

    def test_latest_measured_breeze_run_and_historical_policy_notice(self):
        self.run_js(r"""
const control=()=>({addEventListener(event,fn){this[event]=fn}});
const targets=new Map(['cmp-content','cmp-results'].map(id=>[
  id,{...control(),innerHTML:'',querySelectorAll:()=>[]}
]));
targets.set('cmp-run',control());targets.set('cmp-mode',control());
global.document={getElementById:id=>targets.get(id)||null};
const old={
  id:'2026_12_09_v004',runId:'2026_12_09_v004',status:'complete',rq1Complete:true,
  completedMethods:['assertion','baseline'],targetBasis:'origin',languages:['python'],
  rows:[mk('apache-airflow','included'),mk('apache-airflow','automatic')]
};
const latest={
  id:'2026_12_09_v005',runId:'2026_12_09_v005',status:'baseline-complete',rq1Complete:false,
  completedMethods:['baseline'],automaticScopePolicy:'airflow-breeze-v1',
  targetBasis:'origin',languages:['python'],
  rows:[{repo:'apache-airflow',mode:'automatic',active:true,test_candidates:10,rq1_selected:10,rq1_name_baseline:baseline}]
};
const data={
  selectedId:old.id,datasets:[old],partialRuns:[latest],latestRunId:latest.id,
  latestRunCompletedMethods:['baseline'],latestRunComplete:false,
  configured:{ready:false,methodReady:false,requestedMethods:['assertion','baseline'],repositories:['apache-airflow'],automaticScopePolicy:'airflow-breeze-v1'}
};
const view=()=>targets.get('cmp-results').innerHTML;
window.renderRQ1Comparison(data,'en');
assert.match(targets.get('cmp-content').innerHTML,/id="cmp-run"><option value="2026_12_09_v005" selected/);
assert.match(view(),/data-cmp-chart-method="baseline"/);
assert.doesNotMatch(view(),/data-cmp-chart-method="primary"/);
assert.ok(view().includes(window.RQ1_COMPARISON_I18N.breezeCurrentRun[0]));
assert.ok(targets.get('cmp-content').innerHTML.includes(window.RQ1_COMPARISON_I18N.bothMethodsRunHint[0].replace('{runId}',old.id)));
targets.get('cmp-run').change({target:{value:old.id}});
targets.get('cmp-mode').change({target:{value:'automatic'}});
for (const [locale,index] of [['en',0],['th',1],['zh-CN',2]]) {
  window.renderRQ1Comparison(data,locale);
  assert.match(targets.get('cmp-content').innerHTML,/value="2026_12_09_v004" selected/);
  assert.ok(view().includes(window.RQ1_COMPARISON_I18N.breezeOlderRun[index]));
  assert.ok(!view().includes(window.RQ1_COMPARISON_I18N.breezeCurrentRun[index]));
  assert.ok(targets.get('cmp-content').innerHTML.includes(window.RQ1_COMPARISON_I18N.methodSwitchHelp[index]));
  assert.match(view(),/data-cmp-chart-method="primary"/);
}
targets.get('cmp-mode').change({target:{value:'included'}});
assert.ok(!view().includes(window.RQ1_COMPARISON_I18N.breezeOlderRun[2]));
""")

    def test_each_stage_download_and_selected_summary_csv(self):
        self.run_js(r"""
vm.runInThisContext(fs.readFileSync('Wilson/web/audit_downloads.js','utf8'));
const downloads=[];
window.RQ1_AUDIT_EXPORTS={...window.RQ1_AUDIT_EXPORTS,
  downloadCsv(rows,file,columns){downloads.push({rows,file,columns})}};
const control=()=>({addEventListener(event,fn){this[event]=fn}});
const targets=new Map(['cmp-content','cmp-results'].map(id=>[id,{...control(),innerHTML:'',querySelectorAll:()=>[]}]));
targets.set('cmp-mode',control());
const controls=[1,2,3,4].map(stage=>({dataset:{cmpAuditStage:String(stage)},...control()}));
const target=targets.get('cmp-results');
target.querySelectorAll=selector=>selector==='[data-cmp-audit-stage]'?controls:[];
global.document={getElementById:id=>targets.get(id)||null};
const run={id:'2026_12_09_v005',runId:'2026_12_09_v005',status:'baseline-complete',rq1Complete:false,
 completedMethods:['baseline'],targetBasis:'snapshot',archive:true,
 auditSource:'results/derived/2026_12_09_v005/audit_data.js',
 auditAvailability:{discovery:true,pairs:true,timing:true},
 auditProvenance:{discovery:'derived-verified',pairs:'run-exported'},
 rows:[{repo:'apache-airflow',mode:'automatic',active:true,sha:'aaaa',test_candidates:12,rq1_selected:10,rq1_name_baseline:baseline},
 {repo:'apache-airflow',mode:'manual',active:false,sha:'aaaa',test_candidates:12,rq1_selected:10,rq1_name_baseline:baseline}]};
const data={datasets:[],partialRuns:[run],latestRunId:run.id,latestRunCompletedMethods:['baseline'],configured:{repositories:['apache-airflow']}};
(async()=>{
  for(const [locale,index] of [['en',0],['th',1],['zh-CN',2]]) {
    window.renderRQ1Comparison(data,locale);
    for(const [n,key] of [[1,'auditDiscovery'],[2,'auditPairs'],[3,'auditTiming'],[4,'auditSummary']]) {
      assert.match(target.innerHTML,new RegExp('data-cmp-audit-stage="'+n+'"'));
      assert.ok(target.innerHTML.includes(window.RQ1_COMPARISON_I18N[key][index]));
    }
    assert.ok(target.innerHTML.includes(window.RQ1_COMPARISON_I18N.auditDiscoveryDerived[index]));
  }
  await controls[3].click();
  let result=downloads[0];
  assert.equal(result.rows.length,2); // aggregate and single repo
  assert.match(result.file,/2026_12_09_v005_automatic_baseline_snapshot_summary_filtered.csv/);
  assert.equal(result.rows[0].repo,'All selected repositories');
  assert.equal(result.rows[1].repo,'apache-airflow');
  assert.equal(result.rows[1].rq1_selected,10);
  assert.equal(result.rows[1].pairs_or_links,5);
  assert.equal(result.rows[1].matching_linked_count,5);
  assert.equal(result.rows[1].matching_linked_percent,50);
  assert.equal(result.rows[1].timing_before_count,1);
  assert.equal(result.rows[1].timing_before_percent,10);
  assert.equal(result.rows[1].timing_unresolved_count,6);
  targets.get('cmp-mode').change({target:{value:'manual'}});
  await controls[3].click();
  assert.equal(downloads[1].rows[1].mode,'manual');
  run.auditLocalOnly=true;
  run.auditAvailability={discovery:false,pairs:false,timing:false};
  window.renderRQ1Comparison(data,'en');
  for(const n of [1,2,3])assert.match(target.innerHTML,new RegExp('data-cmp-audit-stage="'+n+'" disabled'));
  assert.doesNotMatch(target.innerHTML,/data-cmp-audit-stage="4" disabled/);
  assert.ok(target.innerHTML.includes(window.RQ1_COMPARISON_I18N.auditPublic[0]));
})().catch(error=>{console.error(error);process.exitCode=1});
""")

    def test_native_stage_download_prefers_python_csv_and_offers_original(self):
        self.run_js(r"""
vm.runInThisContext(fs.readFileSync('Wilson/web/audit_downloads.js','utf8'));
const downloads=[];
window.RQ1_AUDIT_EXPORTS={...window.RQ1_AUDIT_EXPORTS,
  downloadCsv(rows,file,columns){downloads.push({rows,file,columns})}};
const control=()=>({addEventListener(event,fn){this[event]=fn}});
const targets=new Map(['cmp-content','cmp-results'].map(id=>[id,{...control(),innerHTML:'',querySelectorAll:()=>[]}]));
const controls=[1,2,3,4].map(stage=>({dataset:{cmpAuditStage:String(stage)},...control()}));
const target=targets.get('cmp-results');
target.querySelectorAll=selector=>selector==='[data-cmp-audit-stage]'?controls:[];
global.document={getElementById:id=>targets.get(id)||null};
const id='2026_12_09_v005';
const run={id,runId:id,status:'baseline-complete',rq1Complete:false,
 completedMethods:['baseline'],targetBasis:'snapshot',archive:true,
 stageAuditSource:`results/derived/${id}/stage_audit_data.js`,
 stageAuditAvailability:{discovery:true,pairing:true,timing:true,summary:true},
 stageCsvSources:{discovery:`web/data/${id}/discovery.csv`,pairing:`web/data/${id}/pairing.csv`,
 timing:`web/data/${id}/timing.csv`,summary:`web/data/${id}/method_summary.csv`},
 rows:[{repo:'apache-airflow',mode:'automatic',active:true,sha:'aaaa',test_candidates:12,rq1_selected:10,rq1_name_baseline:baseline}]};
const data={datasets:[],partialRuns:[run],latestRunId:id,latestRunCompletedMethods:['baseline'],configured:{repositories:['apache-airflow']}};
const record={run_id:id,repo:'apache-airflow',snapshot_sha:'aaaa',mode:'automatic',method:'Vic Baseline',
 target_basis:'snapshot',test_candidates:12,rq1_selected:10,pairs_or_links:5,matching_linked_count:5,
 timing_before_count:1,matching_linked_percent:50,timing_before_percent:10,baseline_schema_version:1,baseline_policy:'vic-naming-adapted'};
window.RQ1_STAGE_AUDIT_DATA={[id]:{runId:id,stages:{summary:[record]}}};
(async()=>{
 for(const [locale,index] of [['en',0],['th',1],['zh-CN',2]]){
  window.renderRQ1Comparison(data,locale);
  for(const n of [1,2,3,4]) assert.match(target.innerHTML,new RegExp('data-cmp-native-csv="'+n+'"'));
  assert.ok(target.innerHTML.includes(window.RQ1_COMPARISON_I18N.auditNativeNote[index]));
  assert.ok(target.innerHTML.includes(window.RQ1_COMPARISON_I18N.auditOriginal[index]));
 }
 await controls[3].click();
 assert.equal(downloads.length,1);
 assert.equal(downloads[0].rows[1].baseline_policy,'vic-naming-adapted');
 assert.equal(downloads[0].rows[0].pairs_or_links,5);
 assert.ok(downloads[0].columns.includes('matching_single_count'));
 assert.match(target.innerHTML,/href="web\/data\/2026_12_09_v005\/method_summary.csv"/);
 run.auditLocalOnly=true;
 window.renderRQ1Comparison(data,'en');
 assert.doesNotMatch(target.innerHTML,/data-cmp-native-csv=/);
})().catch(error=>{console.error(error);process.exitCode=1});
""")

    def test_global_summary_and_local_details_downloads(self):
        self.run_js(r"""
const control=()=>({addEventListener(event,fn){this[event]=fn}});
const targets=new Map(['cmp-content','cmp-results'].map(id=>[
  id,{...control(),innerHTML:'',querySelectorAll:()=>[]}
]));
targets.set('cmp-run',control());targets.set('cmp-mode',control());
const target=targets.get('cmp-results');
let buttons, blob, filename;
target.querySelectorAll=selector=>{
  if(selector!=='[data-summary-csv]') return [];
  buttons=[...target.innerHTML.matchAll(/<button[^>]+data-summary-csv="([^"]+)"/g)].map(m=>({dataset:{summaryCsv:m[1]},...control()}));
  return buttons;
};
global.document={getElementById:id=>targets.get(id)||null,
  createElement:()=>({click(){filename=this.download},remove(){}}),body:{append(){}}};
URL.createObjectURL=b=>{blob=b;return 'blob:chart-original'};
URL.revokeObjectURL=()=>{};
global.setTimeout=fn=>fn();
const original=Buffer.from('\ufeffrepo,test_candidates,rq1_selected,notes\r\napache-airflow,12,10,"測試"\r\n','utf8');
const run={id:'2026_12_09_v005',runId:'2026_12_09_v005',
 status:'baseline-complete',rq1Complete:false,completedMethods:['baseline'],
 automaticScopePolicy:'airflow-breeze-v1',summaryCsv:csvEnvelope(original),archive:true,pairsSource:'web/data/2026_12_09_v005/pairs.csv',
 rows:[{repo:'apache-airflow',mode:'automatic',active:true,test_candidates:12,rq1_selected:10,rq1_name_baseline:baseline}]};
const data={datasets:[],partialRuns:[run],latestRunId:run.id,latestRunCompletedMethods:['baseline'],
 configured:{methodReady:false,repositories:['apache-airflow']}};
for (const [locale,index] of [['en',0],['th',1],['zh-CN',2]]) {
  window.renderRQ1Comparison(data,locale);
  assert.equal(buttons.length,1); // one primary original summary download
  assert.ok(target.innerHTML.includes(window.RQ1_COMPARISON_I18N.downloadSummary[index]));
  assert.ok(target.innerHTML.includes(window.RQ1_COMPARISON_I18N.downloadDetails[index]));
  assert.match(target.innerHTML,/href="web\/data\/2026_12_09_v005\/pairs\.csv" data-cmp-pairs-download/);
  buttons[0].click();
  assert.equal(filename,run.id+'_summary.csv');
  assert.match(blob.type,/^text\/csv/);
  blob.arrayBuffer().then(raw=>assert.deepEqual(Buffer.from(raw),original));
}
run.pairsLocalOnly=true; delete run.pairsSource;
window.renderRQ1Comparison(data,'en');
assert.doesNotMatch(target.innerHTML,/data-cmp-pairs-download/);
assert.ok(target.innerHTML.includes(window.RQ1_COMPARISON_I18N.detailsPublicNote[0]));
run.pairsLocalOnly=false; run.pairsSource='../private/pairs.csv';
window.renderRQ1Comparison(data,'en');
assert.doesNotMatch(target.innerHTML,/data-cmp-pairs-download/);
assert.ok(target.innerHTML.includes(window.RQ1_COMPARISON_I18N.detailsMissingNote[0]));
""")

    def test_runner_v3_policy_historical_and_exact_file_evidence(self):
        self.run_js(r"""
const targets=new Map(['cmp-content','cmp-results'].map(id=>[id,{innerHTML:'',querySelectorAll:()=>[]}]));
global.document={getElementById:id=>targets.get(id)||null};
const repo='apache-burr',sha='d55f80c52ed98a176a2ff77f610198687e801e4f';
const policy='airflow-breeze-pytest-runner-v3';
const row={...mk(repo,'automatic'),sha,scope_status:'no_supported_rule',excluded_files:0,scope_rules:[]};
const old={id:'old',runId:'old',rq1Complete:true,status:'complete',targetBasis:'origin',rows:[row],automaticScopePolicy:'airflow-breeze-pytest-v2'};
const configured={methodReady:false,ready:false,repositories:[repo],automaticScopePolicy:policy};
const markup=()=>targets.get('cmp-results').innerHTML;
const has=(key,index)=>assert.ok(markup().includes(window.RQ1_COMPARISON_I18N[key][index]),key+' missing');
for(const [locale,index] of [['en',0],['th',1],['zh-CN',2]]) {
  window.renderRQ1Comparison({datasets:[old],selectedId:old.id,configured},locale);
  for(const key of ['v2Policy','v3Policy','scopeRunnerHistorical','scopeRunnerV3Planned','scopeWhyBurrDirect']) has(key,index);
  assert.match(markup(),/data-cmp-scope-decision="automatic" data-cmp-scope-status="no_supported_rule"/);
  assert.doesNotMatch(markup(),/data-cmp-scope-policy="airflow-breeze-pytest-runner-v3"/);
}
const file='tests/integrations/test_bip0042_bedrock.py',source='.github/workflows/python-package.yml:76';
const rules=[{source,kind:'folder',reason:'Ordinary GitHub Actions pytest --ignore=tests/integrations/persisters',targets:[{path:'tests/integrations/persisters',eligible:6}]},
  {source,kind:'file',reason:'Ordinary GitHub Actions pytest --ignore='+file,targets:[{path:file,eligible:1,also_supported_by:[{source:'.github/workflows/python-package.yml:74-76',reason:'Additional evidence'}]}]}];
const revised={...old,id:'new',runId:'new',automaticScopePolicy:policy,rows:[{...row,scope_status:'applied',excluded_files:7,scope_rules:rules}]};
for(const [locale,index] of [['en',0],['th',1],['zh-CN',2]]) {
  window.renderRQ1Comparison({datasets:[revised],selectedId:revised.id,configured:{...configured,ready:true,methodReady:true,methodRunId:'new'}},locale);
  for(const key of ['v3Policy','scopeRunnerV3Saved','scopeEvidenceCI','scopeAlsoSupported']) has(key,index);
  assert.match(markup(),/data-cmp-scope-policy="airflow-breeze-pytest-runner-v3"/);
  assert.match(markup(),/test_bip0042_bedrock\.py<\/code><small class="cmp-rule-kind">/);
  assert.match(markup(),new RegExp('<code>'+file+'<\\/code><small class="cmp-rule-kind">'+window.RQ1_COMPARISON_I18N.filePath[index]));
  assert.match(markup(),/https:\/\/github\.com\/apache\/burr\/blob\/d55f80c52ed98a176a2ff77f610198687e801e4f\/\.github\/workflows\/python-package\.yml#L76-L76/);
  assert.ok(!markup().includes(window.RQ1_COMPARISON_I18N.scopeWhyBurrDirect[index]));
}
const unresolved={...revised,id:'unresolved',runId:'unresolved',rows:[row]};
window.renderRQ1Comparison({datasets:[unresolved],selectedId:unresolved.id,configured},'en');
has('scopeWhyAutomaticDirect',0);
assert.ok(!markup().includes(window.RQ1_COMPARISON_I18N.scopeWhyBurrDirect[0]));
""")

    def test_global_filter_discovery_summary_and_saved_vs_planned_scope(self):
        self.run_js(r"""
const control=()=>({addEventListener(event,fn){this[event]=fn}});
const targets=new Map(['cmp-content','cmp-results'].map(id=>[id,{...control(),innerHTML:'',querySelectorAll:()=>[]}]));
targets.set('cmp-run',control()); targets.set('cmp-mode',control());
const repoInputs=['apache-airflow','apache-beam'].map(repo=>({dataset:{cmpRepo:repo},checked:true,...control()}));
const methods=['primary','baseline'].map(method=>({dataset:{cmpMethod:method},checked:true,...control()}));
targets.get('cmp-content').querySelectorAll=sel=>sel==='[data-cmp-repo]'?repoInputs:sel==='[data-cmp-method]'?methods:[];
global.document={getElementById:id=>targets.get(id)||null};
let events=[];
window.dispatchEvent=event=>events.push(event.detail);
global.CustomEvent=class {constructor(type,options){this.type=type;this.detail=options.detail}};
const row=mk('apache-airflow','automatic');
Object.assign(row,{total:20,other_parsed:8,parse_errors:0,incomplete_artifacts:0,both_detectors:5,tree_sitter_only:3,pattern_only:4,rq1_scope_excluded_files:2,research_scope_excluded_files:2,
  test_folders:['saved/tests'],patterns:['test_*.py'],research_scope_rules:[{path:'saved/fixtures',kind:'folder',reason:'fixture_only',excluded_files:2}],
  scope_rules:[{source:'pyproject.toml',reason:'Explicit pytest norecursedirs',kind:'folder',targets:[{path:'saved/ignored',eligible:3}]}],
  rq1_pair_before:1,rq1_pair_same:2,rq1_pair_after:1,rq1_pair_unclear:0,rq1_pair_history_unresolved:1});
const other={...row,repo:'apache-beam',test_folders:['beam/tests']};
const run={id:'2026_12_09_v006',runId:'2026_12_09_v006',rq1Complete:true,status:'complete',targetBasis:'origin',completedMethods:['assertion','baseline'],rows:[row,other],automaticScopePolicy:'airflow-breeze-pytest-v2'};
const data={datasets:[run],selectedId:run.id,configured:{methodReady:false,repositories:['apache-airflow'],testFolders:{'apache-airflow':['planned/tests']},researchExclusions:{'apache-airflow':[{path:'planned/dev',kind:'folder',reason:'developer_tooling'}]}}};
for (const [locale,index] of [['en',0],['th',1],['zh-CN',2]]) {
  window.renderRQ1Comparison(data,locale);
  const active=window.RQ1_ACTIVE_SELECTION();
  assert.equal(active.runId,run.id); assert.deepEqual(active.repos,['apache-airflow']); assert.deepEqual(active.methods,['primary','baseline']);
  const html=targets.get('cmp-results').innerHTML;
  assert.match(html,/data-cmp-stage="1"[^]*data-cmp-stage="2"[^]*data-cmp-stage="3"[^]*data-cmp-stage="4"/);
  assert.match(html,/data-cmp-discovery-segment="both_detectors" data-cmp-discovery-value="5"/);
  assert.match(html,/data-cmp-discovery-segment="retained_scope" data-cmp-discovery-value="10"/);
  assert.match(html,/data-cmp-pair-count="5"/);
  assert.match(html,/data-cmp-summary-repo="apache-airflow" data-cmp-summary-method="primary"/);
  assert.ok(html.includes('saved/tests')); assert.ok(html.includes('saved/ignored'));
  assert.ok(html.includes(window.RQ1_COMPARISON_I18N.reason_fixture_only[index]));
  assert.match(html,/class="cmp-planned-scope" open/);
  assert.ok(html.includes('planned/dev')); assert.ok(html.includes('planned/tests'));
  assert.ok(html.includes(window.RQ1_COMPARISON_I18N.nextConfigNote[index]));
  assert.doesNotMatch(html,/data-cmp-summary-repo="apache-beam"/);
}
repoInputs[1].checked=true; repoInputs[1].change();
assert.deepEqual(events.at(-1).repos,['apache-airflow','apache-beam']);
assert.match(targets.get('cmp-results').innerHTML,/data-cmp-summary-repo="apache-beam"/);
methods[0].checked=false; methods[0].change();
assert.deepEqual(events.at(-1).methods,['baseline']);
assert.doesNotMatch(targets.get('cmp-results').innerHTML,/data-cmp-summary-method="primary"/);
""")


if __name__ == "__main__":
    unittest.main()
