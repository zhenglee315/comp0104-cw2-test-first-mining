"""Offline dynamic repository-flow diagram and shared-filter regressions."""
import shutil
import subprocess
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]


@unittest.skipUnless(shutil.which("node"), "Node.js needed for research flow rendering")
class ResearchFlowTests(unittest.TestCase):
    def run_js(self, body):
        harness = r"""
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
global.window={};
const load=path=>vm.runInThisContext(fs.readFileSync(path,'utf8'));
load('Wilson/web/comparison_i18n.js');
load('Wilson/web/research_flow.js');
const flow=window.RQ1_RESEARCH_FLOW;
const pair=(before,same,after,unclear,history_unresolved)=>({before,same,after,unclear,history_unresolved});
const pr=(before,same,after,unclear,unavailable)=>({before,same,after,unclear,unavailable});
const file=(before,same,after,unclear,mixed,unresolved)=>({before,same,after,unclear,mixed,unresolved});
const first={repo:'apache-airflow',mode:'automatic',sha:'a'.repeat(40),discovery:{
  eligible_total:150,total:120,excluded_files:30,test_candidates:40,other_parsed:75,parse_errors:5,incomplete_artifacts:0,
  selected:30,scope_excluded:10,research_scope_excluded:4,both_detectors:20,tree_sitter_only:10,pattern_only:10,test_functions:61},methods:[
    {method:'assertion',basis:'origin',matching:{single:10,multiple:5,review:6,ambiguous:4,unmatched:5},pair_total:28,
      git_timing:pair(3,20,4,1,0),pr_outcomes:pr(5,8,4,1,2),adjusted_timing:pair(8,11,8,1,0),
      file_timing:file(2,9,3,0,6,10),adjusted_file_timing:file(4,6,5,0,5,10),pr_source:'refinement'},
    {method:'assertion',basis:'snapshot',matching:{single:10,multiple:5,review:6,ambiguous:4,unmatched:5},pair_total:20,
      git_timing:pair(4,10,5,1,0),file_timing:file(3,5,4,0,7,11),pr_source:null},
    {method:'baseline',basis:'snapshot',matching:{linked:20,ambiguous:2,unmatched:6,unsupported:2},pair_total:20,
      git_timing:pair(2,10,6,1,1),pr_outcomes:pr(1,5,2,0,2),adjusted_timing:pair(3,7,8,1,1),
      file_timing:file(2,10,6,1,0,11),adjusted_file_timing:file(3,7,8,1,0,11),
      baseline_schema_version:2,rule_yield:{same_name:12,test_init:2,name_as_path:3,drop_last_word:2,similar_name:1},
      pr_source:'refinement'}]};
const second={...structuredClone(first),repo:'apache-burr',sha:'b'.repeat(40),discovery:{...first.discovery,total:80,eligible_total:100,
  excluded_files:20,test_candidates:30,other_parsed:50,parse_errors:0,incomplete_artifacts:0,selected:0,scope_excluded:30,
  both_detectors:null,tree_sitter_only:null,pattern_only:null},methods:[]};
const dataset={runId:'2026_12_09_v007',status:'complete',rq1Complete:true,targetBasis:'origin',completedMethods:['assertion','baseline'],
  rows:[first,second].map(({repo,sha,mode})=>({repo,sha,mode})),flowMetrics:{schemaVersion:1,rows:[first,second]},
  repositories:[first,second].map(({repo,sha})=>({repo,sha})),languages:['python'],
  figures:[{id:'languages',sourceKind:'run-exported',available:true,data:{schemaVersion:1,id:'languages',kind:'stacked',unit:'files',
    categories:['python','javascript','other'],selectedLanguages:['python'],rows:[
      {repo:first.repo,available:true,total:240,values:{python:150,javascript:30,other:60}},
      {repo:second.repo,available:true,total:160,values:{python:100,javascript:20,other:40}}]}}],
  flowMetricsSourceKind:'run-exported',flowMetricsSource:'web/data/2026_12_09_v007/flow_metrics.json',prTimingPolicy:{mode:'local'}};
const options={dataset,runId:dataset.runId,mode:'automatic',repos:['apache-airflow','apache-burr'],methods:['primary','baseline'],
  basis:'origin',locale:'en',scale:'share'};
const lane=(html,method)=>html.split(`data-rf-method="${method}"`)[1]?.split('</article>')[0] || '';
"""
        result = subprocess.run(["node", "-e", harness + body], cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)

    def test_exact_discovery_pair_pr_partitions_and_explicit_denominators(self):
        self.run_js(r"""
const html=flow.html(options,'apache-airflow');
assert.match(html,/00 · Full pinned inventory/);
assert.match(html,/data-rf-partition="inventory" data-rf-total="240" data-rf-available="true"/);
assert.match(html,/data-rf-value-key="selected_language_files" data-rf-value="150"/);
assert.match(html,/data-rf-value-key="outside_language_files" data-rf-value="90"/);
assert.match(html,/150 selected-language files = 150 eligible discovery files \(stage 01\)/);
assert.match(html,/Selected research language\(s\): Python/);
assert.match(html,/data-rf-partition="eligible" data-rf-total="150" data-rf-available="true"/);
assert.match(html,/data-rf-partition="detection" data-rf-total="120" data-rf-available="true"/);
assert.match(html,/data-rf-partition="detectors" data-rf-total="40" data-rf-available="true"/);
assert.match(html,/61 detected test functions \/ methods \(item count, not a file denominator\)/);
assert.match(html,/data-rf-partition="retention" data-rf-total="40" data-rf-available="true"/);
assert.match(html,/4 excluded candidates are recorded as research-scope exclusions/);
assert.match(html,/Same 30 selected files/);
const assertion=lane(html,'assertion'),baseline=lane(html,'baseline');
assert.match(assertion,/data-rf-basis="origin"/);
assert.match(assertion,/data-rf-partition="matching" data-rf-total="30" data-rf-available="true"/);
assert.match(assertion,/Selected test files[\s\S]*<strong>28<\/strong>/);
assert.match(assertion,/Different denominators/);
assert.match(assertion,/data-rf-partition="git" data-rf-total="28" data-rf-available="true"/);
assert.match(assertion,/data-rf-partition="pr" data-rf-total="20" data-rf-available="true"/);
assert.match(assertion,/18 verified · 90.0%/);
assert.match(assertion,/9 reclassified to Before or After/);
assert.match(assertion,/8 non-Same pairs retain/);
assert.match(assertion,/data-rf-partition="adjusted" data-rf-total="28" data-rf-available="true"/);
assert.match(assertion,/data-rf-value-key="same" data-rf-value="11"/);
assert.match(baseline,/Single \(heuristic\)/);
assert.match(baseline,/Multiple targets: N\/A \(not applicable\)/);
assert.doesNotMatch(baseline,/data-rf-value-key="multiple"/);
assert.match(baseline,/data-rf-partition="rules" data-rf-total="20" data-rf-available="true"/);
assert.match(baseline,/data-rf-partition="git" data-rf-total="20" data-rf-available="true"/);
assert.match(baseline,/data-rf-partition="pr" data-rf-total="10" data-rf-available="true"/);
assert.match(baseline,/data-rf-partition="adjusted" data-rf-total="20" data-rf-available="true"/);
assert.match(html,/Original run export/);
assert.match(html,/href="web\/data\/2026_12_09_v007\/flow_metrics.json"/);
""")

    def test_three_method_lanes_preserve_hybrid_pr_policy(self):
        self.run_js(r"""
const value=structuredClone(options);
const measured=value.dataset.flowMetrics.rows[0];
const primary=measured.methods.find(m=>m.method==='assertion' && m.basis==='origin');
measured.methods.push({...primary,method:'hybrid',pr_source:'vic-heuristic'});
value.methods.push('hybrid');
const html=flow.html(value,'apache-airflow');
assert.match(html,/data-rf-method-count="3"/);
assert.match(html,/data-rf-lanes="3"/);
assert.match(html,/rf-branch-centre-end/);
const hybrid=lane(html,'hybrid');
assert.match(hybrid,/data-rf-partition="matching" data-rf-total="30" data-rf-available="true"/);
assert.match(hybrid,/data-rf-partition="adjusted" data-rf-total="28" data-rf-available="true"/);
assert.match(hybrid,/Vic PR-local order/);
assert.match(hybrid,/does not verify squash tree equivalence/);
""")

    def test_inventory_reconciles_same_run_language_scope_and_discloses_measured_gap(self):
        self.run_js(r"""
const measured=flow.inventoryView(dataset,first);
assert.deepEqual(measured,{total:240,selected:150,outside:90,eligible:150,gap:0,languages:['Python'],sourceKind:'run-exported'});
const unrestricted=structuredClone(options);unrestricted.dataset.languages=null;
const census=unrestricted.dataset.figures[0];census.data.selectedLanguages=null;
census.sourceKind='pinned-tree-derived';census.available=false; // exact census exists even without old PNG
const html=flow.html(unrestricted,'apache-airflow');
assert.match(html,/No research language filter was applied/);
assert.match(html,/Figure 0 census reconstructed at the exact saved Git pin/);
assert.match(html,/data-rf-value-key="selected_language_files" data-rf-value="240"/);
assert.match(html,/data-rf-value-key="outside_language_files" data-rf-value="0"/);
assert.match(html,/data-rf-partition="eligibility" data-rf-total="240" data-rf-available="true"/);
assert.match(html,/data-rf-value-key="eligible_discovery_files" data-rf-value="150"/);
assert.match(html,/data-rf-value-key="outside_eligibility" data-rf-value="90"/);
assert.match(html,/measured gap is 90 files before folder\/file scan exclusions/);
const mismatch=structuredClone(options);mismatch.dataset.figures[0].data.selectedLanguages=['javascript'];
assert.match(flow.html(mismatch,'apache-airflow'),/cannot be reconciled/);
assert.doesNotMatch(flow.html(mismatch,'apache-airflow'),/data-rf-partition="inventory"/);
assert.match(flow.html(mismatch,'apache-airflow'),/data-rf-partition="eligible" data-rf-total="150"/);
const tooSmall=structuredClone(options);const r=tooSmall.dataset.figures[0].data.rows[0];r.values.python=100;r.values.other=110;
assert.match(flow.html(tooSmall,'apache-airflow'),/cannot be reconciled/);
assert.doesNotMatch(flow.html(tooSmall,'apache-airflow'),/data-rf-partition="inventory"/);
const invalid=structuredClone(options);invalid.dataset.figures[0].data.rows[0].values.other=61;
assert.equal(flow.inventoryView(invalid.dataset,first),null);
const missing=structuredClone(options);missing.dataset.figures=[];
assert.match(flow.html(missing,'apache-airflow'),/No upstream counts are substituted/);
""")

    def test_legacy_pr_missing_data_and_basis_changes_do_not_impute_counts(self):
        self.run_js(r"""
const legacy=structuredClone(options); legacy.dataset.flowMetricsSourceKind='summary-derived';
delete legacy.dataset.flowMetricsSource; delete legacy.dataset.prTimingPolicy;
const base=legacy.dataset.flowMetrics.rows[0].methods[2];
base.pr_source='legacy-supplement';base.adjusted_timing=null;base.adjusted_file_timing=null;
base.baseline_schema_version=1;delete base.rule_yield.similar_name;base.rule_yield.same_name++;
legacy.basis='snapshot';
const html=flow.html(legacy,'apache-airflow');
assert.match(html,/Projection of validated saved summary/);
assert.doesNotMatch(html,/flow_metrics\.json/);
assert.match(lane(html,'assertion'),/data-rf-basis="snapshot"/);
assert.match(lane(html,'assertion'),/data-rf-partition="git" data-rf-total="20" data-rf-available="true"/);
assert.match(lane(html,'assertion'),/data-rf-partition="pr" data-rf-total="10" data-rf-available="false"/);
assert.match(lane(html,'baseline'),/data-rf-partition="pr" data-rf-total="10" data-rf-available="true"/);
assert.match(lane(html,'baseline'),/Historical supplemental PR outcomes only/);
assert.doesNotMatch(lane(html,'baseline'),/reclassified to Before or After/);
assert.match(lane(html,'baseline'),/data-rf-partition="adjusted" data-rf-total="20" data-rf-available="false"/);
assert.doesNotMatch(lane(html,'baseline'),/data-rf-value-key="similar_name"/);
legacy.dataset.prTimingPolicy={mode:'off'};
const off=flow.html(legacy,'apache-airflow');
assert.match(lane(off,'baseline'),/PR evidence analysis was disabled/);
assert.match(lane(off,'baseline'),/data-rf-partition="pr" data-rf-total="10" data-rf-available="false"/);
const bad=structuredClone(options);bad.dataset.flowMetrics.rows[0].methods[0].adjusted_timing=pair(7,12,8,1,0);
assert.match(lane(flow.html(bad,'apache-airflow'),'assertion'),/data-rf-partition="adjusted" data-rf-total="28" data-rf-available="false"/);
const wrong=structuredClone(options);wrong.dataset.flowMetrics.rows[0].sha='c'.repeat(40);
assert.match(flow.html(wrong,'apache-airflow'),/No other run is substituted/);
assert.doesNotMatch(flow.html(wrong,'apache-airflow'),/data-rf-stage="eligible"/);
""")

    def test_repository_selector_respects_shared_selection_and_three_locales(self):
        self.run_js(r"""
const selector={addEventListener(name,handler){this[name]=handler;}};
const body={innerHTML:''},status={textContent:''};
const fake={innerHTML:'',querySelector(key){return ({'[data-rf-repo]':selector,'[data-rf-body]':body,'[data-rf-announce]':status})[key]}};
flow.render(fake,options);
assert.match(fake.innerHTML,/value="apache-airflow" selected/);
selector.change({target:{value:'apache-burr'}});
assert.match(body.innerHTML,/data-rf-partition="eligible" data-rf-total="100" data-rf-available="true"/);
assert.match(body.innerHTML,/data-rf-partition="retention" data-rf-total="30" data-rf-available="true"/);
assert.match(body.innerHTML,/data-rf-value-key="selected" data-rf-value="0"/);
assert.match(body.innerHTML,/data-rf-partition="detectors" data-rf-total="30" data-rf-available="false"/);
assert.match(status.textContent,/apache-burr/);
for(const [locale,title] of [['en','Measured repository flow'],['th','ผังข้อมูลจริงรายคลังโค้ด'],['zh-CN','仓库实测数据流']]){
  flow.render(fake,{...options,locale});
  assert.ok(fake.innerHTML.includes(title));
  assert.match(fake.innerHTML,/value="apache-burr" selected/);
  assert.match(fake.innerHTML,/data-rf-partition="eligible" data-rf-total="100"/);
}
flow.render(fake,{...options,repos:['apache-airflow'],methods:['baseline'],scale:'count',locale:'zh-CN'});
assert.match(fake.innerHTML,/value="apache-airflow" selected/);
assert.doesNotMatch(fake.innerHTML,/value="apache-burr"/);
assert.doesNotMatch(fake.innerHTML,/data-rf-method="assertion"/);
assert.match(fake.innerHTML,/data-rf-method="baseline"/);
assert.match(fake.innerHTML,/data-rf-scale="count"/);
const reversed=structuredClone(options);reversed.dataset.repositories.reverse();
flow.render(fake,reversed);
assert.ok(fake.innerHTML.indexOf('value="apache-burr"')<fake.innerHTML.indexOf('value="apache-airflow"'));
flow.render(fake,{...options,repos:[]});
assert.match(fake.innerHTML,/Select at least one repository/);
flow.render(fake,{...options,methods:[]});
assert.match(fake.innerHTML,/Select a matching method/);
assert.match(fake.innerHTML,/data-rf-stage="selection"/);
""")

    def test_directional_connectors_fork_and_stage_shortcuts_follow_methods(self):
        self.run_js(r"""
const html=flow.html(options,'apache-airflow');
assert.match(html,/data-rf-motion="animated"/);
assert.match(html,/data-rf-motion-toggle aria-pressed="false"/);
assert.match(html,/Moving dashes show the direction of each step, not measured throughput/);
assert.ok(html.indexOf('data-rf-stage="inventory"')<html.indexOf('rf-elbow-entry'));
assert.ok(html.indexOf('rf-elbow-entry')<html.indexOf('data-rf-stage="eligible"'));
assert.ok(html.indexOf('data-rf-stage="selection"')<html.indexOf('rf-elbow-exit'));
assert.ok(html.indexOf('rf-elbow-exit')<html.indexOf('rf-fork-label'));
assert.match(html,/rf-branch-left-end rf-tip-down/);
assert.match(html,/rf-branch-right-end rf-tip-down/);
assert.equal((html.match(/class="rf-lane-inlet"/g)||[]).length,2);
assert.match(html,/data-rf-jump="adjusted"/);
const single=flow.html({...options,methods:['baseline']},'apache-airflow');
assert.doesNotMatch(single,/class="rf-branch"/);
assert.match(single,/data-rf-method-count="1"/);
assert.match(single,/data-rf-lanes="1"/);
const none=flow.html({...options,methods:[]},'apache-airflow');
assert.doesNotMatch(none,/data-rf-jump="matching"|class="rf-branch"/);
assert.match(none,/data-rf-jump="inventory"/);
for(const [locale,playLabel] of [['en','Pause flow animation'],['th','หยุดภาพเคลื่อนไหวของผัง'],['zh-CN','暂停流动动画']]){
 assert.ok(flow.html({...options,locale},'apache-airflow').includes(playLabel));
}
""")

    def test_flow_controls_pause_and_move_to_stage_without_changing_filters(self):
        self.run_js(r"""
const label={textContent:''},status={textContent:''};
const motionButton={hasAttribute(key){return key==='data-rf-motion-toggle';},getAttribute(){},setAttribute(key,v){this[key]=v;},querySelector(){return label;}};
const matching={focus(options){this.focused=options;},scrollIntoView(options){this.scrolled=options;}};
const panel={setAttribute(k,v){this[k]=v;}};
const selector={addEventListener(name,handler){this[name]=handler;}};
const body={innerHTML:'',addEventListener(name,handler){this[name]=handler;}};
const fake={innerHTML:'',querySelector(key){return ({'[data-rf-repo]':selector,'[data-rf-body]':body,'[data-rf-announce]':status,'.rf-panel':panel,'[data-rf-stage="matching"]':matching})[key]}};
flow.render(fake,options);
body.click({target:{closest:()=>motionButton}});
assert.equal(motionButton['aria-pressed'],'true');
assert.equal(panel['data-rf-motion'],'paused');
assert.equal(label.textContent,'Resume flow animation');
body.click({target:{closest:()=>({hasAttribute:()=>false,getAttribute:()=> 'matching'})}});
assert.deepEqual(matching.focused,{preventScroll:true});
assert.deepEqual(matching.scrolled,{block:'start',behavior:'auto'});
flow.render(fake,{...options,locale:'zh-CN'});
assert.match(fake.innerHTML,/data-rf-motion="paused"/);
assert.match(fake.innerHTML,/继续流动动画/);
body.click({target:{closest:()=>motionButton}});
assert.equal(panel['data-rf-motion'],'animated');
assert.equal(label.textContent,'暂停流动动画');
window.matchMedia=()=>({matches:true});
body.click({target:{closest:()=>({hasAttribute:()=>false,getAttribute:()=> 'matching'})}});
assert.deepEqual(matching.scrolled,{block:'start',behavior:'auto'});
""")

    def test_comparison_renders_independent_evidence_target(self):
        self.run_js(r"""
load('Wilson/web/comparison.js');
const targets=new Map(['cmp-content','cmp-results','research-flow-content'].map(id=>[id,{innerHTML:'',querySelectorAll:()=>[],querySelector:()=>null}]));
global.document={getElementById:id=>targets.get(id)||null};
// The measured diagram is a separate evidence panel, not a duplicate of
// the main results stages. A minimal summary is sufficient for selection.
window.renderRQ1Comparison({datasets:[dataset],selectedId:dataset.runId,configured:{methodReady:true,methodRunId:dataset.runId}},'en');
assert.match(targets.get('research-flow-content').innerHTML,/Measured repository flow/);
assert.match(targets.get('research-flow-content').innerHTML,/data-rf-partition="git" data-rf-total="28"/);
assert.doesNotMatch(targets.get('cmp-results').innerHTML,/Measured repository flow/);
window.renderRQ1Comparison({datasets:[dataset],selectedId:dataset.runId,configured:{methodReady:true,methodRunId:dataset.runId}},'zh-CN');
assert.match(targets.get('research-flow-content').innerHTML,/仓库实测数据流/);
window.renderRQ1Comparison({datasets:[]},'en');
assert.match(targets.get('research-flow-content').innerHTML,/Select a completed research run/);
""")
