"""Browser CSV audit projections from saved same-run detail records."""
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


@unittest.skipUnless(shutil.which("node"), "Node.js needed for JavaScript rendering regressions")
class WebAuditDownloadsTests(unittest.TestCase):
    def run_js(self, body):
        harness = r"""
const assert=require('node:assert/strict'), fs=require('node:fs'), vm=require('node:vm');
global.window={};
vm.runInThisContext(fs.readFileSync('Wilson/web/audit_downloads.js','utf8'));
const exports=window.RQ1_AUDIT_EXPORTS;
const d={archive:true,runId:'2026_12_09_v005',targetBasis:'origin',
 auditSource:'results/derived/2026_12_09_v005/audit_data.js',
 auditAvailability:{discovery:true,pairs:true,timing:true},
 auditProvenance:{discovery:'derived-verified',pairs:'run-exported'},
 rows:[{repo:'A',mode:'automatic',sha:'123',rq1_selected:2,test_candidates:3,
 scope_rules:[{kind:'folder',reason:'Unit workflow excludes integration',source:'CI',targets:[{path:'integration'}]}]},
 {repo:'B',mode:'automatic',sha:'456',rq1_selected:1,test_candidates:1}]};
const selection={dataset:d,runId:d.runId,repos:['A'],mode:'automatic',methods:['primary','baseline'],basis:'primary'};
const rec=(path,selected=true,candidate=true,extras={})=>({repo:'A',mode:'automatic',snapshot_sha:'123',
 test_path:path,rq1_selected:selected,candidate_in_mode:candidate,language:'python',...extras});
"""
        r = subprocess.run(["node", "-e", harness + body], cwd=ROOT, text=True, capture_output=True)
        self.assertEqual(r.returncode, 0, r.stderr or r.stdout)

    def test_discovery_list_includes_removed_candidates_and_scope_evidence(self):
        self.run_js(r"""
const data={discovery:[
 rec('tests/a.py',true,true,{detected_test_functions:['test_one'],filename_pattern_match:true}),
 rec('tests/b.py'), rec('tests/excluded.py',false,true,{research_exclusion_reason:'fixture_only',selection_exclusion_reason:'research scope'}),
 rec('integration/test.py',false,false,{evidence_mode:'included'}),
 rec('manual.py',true,true,{mode:'manual'}),rec('other.py',true,true,{repo:'B',snapshot_sha:'456'})
]};
const rows=exports.discoveryRows(data,selection);
assert.equal(rows.length,4);
assert.equal(rows.filter(r=>r.candidate_in_mode).length,3);
assert.equal(rows.filter(r=>r.rq1_selected).length,2);
assert.equal(rows[0].evidence_provenance,'derived-verified');
assert.equal(rows[0].detected_test_functions,'["test_one"]');
assert.equal(rows[2].research_exclusion_reason,'fixture_only');
assert.equal(rows[2].selection_exclusion_reason,'research scope');
assert.equal(rows[3].scan_exclusion_path,'integration');
assert.equal(rows[3].scan_exclusion_reason,'Unit workflow excludes integration');
assert.equal(rows[3].scan_exclusion_source,'CI');
assert.throws(()=>exports.discoveryRows({discovery:data.discovery.slice(0,2)},selection),/candidate count/);
""")

    def test_v2_csv_retains_code_fallback_evidence_and_v1_does_not_invent_it(self):
        self.run_js(r"""
const saved={link_status:'linked',link_rule:'similar_name',module_path:'src/target.py',
 candidate_paths:['src/target.py'],timing:'Same',imports_module:true,parse_has_error:false,
 candidates:[{module_path:'src/target.py',calls:2,name_similarity:.8}],
 former_name_status:'ambiguous',former_name_rule:'same_name',former_name_reason:'Several candidates',
 former_name_candidates:['src/a.py','src/b.py'],excluded_helper_paths:['src/helpers.py']};
const records={pairs:[rec('tests/test_target.py',true,true,{name_baseline:saved}),
 rec('tests/test_unknown.py',true,true,{name_baseline:{link_status:'unmatched',candidate_paths:[]}})]};
const only={...selection,methods:['baseline']};
d.rows[0].rq1_name_baseline={schemaVersion:2};
const p=exports.pairingRows(records,only)[0], t=exports.timingRows(records,only)[0];
for(const row of [p,t]){
 assert.equal(row.baseline_schema_version,2);
 assert.equal(row.baseline_policy,'vic-name-code-v2');
 assert.equal(row.baseline_imports_module,true);
 assert.equal(row.baseline_parse_has_error,false);
 assert.equal(row.baseline_former_name_status,'ambiguous');
 assert.equal(row.baseline_excluded_helper_paths,'src/helpers.py');
 assert.deepEqual(JSON.parse(row.baseline_code_candidates),saved.candidates);
}
assert.ok(exports.columns[2].includes('baseline_code_candidates'));
assert.ok(exports.columns[3].includes('baseline_schema_version'));
d.rows[0].rq1_name_baseline={schemaVersion:1};
const historic=exports.pairingRows(records,only)[0];
assert.equal(historic.baseline_schema_version,1);
assert.equal(historic.baseline_code_candidates,'N/A');
""")

    def test_pairs_and_timing_use_correct_file_denominators_and_snapshot_evidence(self):
        self.run_js(r"""
const edge=(name,timing,test,module)=>({module_path:name,timing,test_add_commit:test,module_add_commit:module,history_note:'saved '+timing});
const pair1=rec('tests/a.py',true,true,{
 target_basis:'origin',origin_test_path:'old/a.py',origin_test_commit:'origin-test',
 match_status:'Multiple modules',match_reason:'saved origin reason',target_evidence_complete:true,
 module_paths:['old/x.py','old/y.py'],module_results:[edge('old/x.py','Before','t1','m1'),edge('old/y.py','After','t1','m2')],
 candidate_paths:['old/x.py','old/y.py'],file_timing:'Mixed',file_timing_reason:'Different orderings',
 snapshot_match_status:'Matched',snapshot_module_paths:['new/x.py'],snapshot_module_results:[edge('new/x.py','Same','t2','m3')],
 snapshot_file_timing:'Same',
 name_baseline:{link_status:'linked',link_rule:'same_name',candidate_paths:['name/x.py'],module_path:'name/x.py',timing:'History unresolved',
   test_add_commit:'t3',module_add_commit:null,history_note:'Missing commit'}
});
const pair2=rec('tests/b.py',true,true,{
 target_basis:'origin',match_status:'Unmatched',module_paths:[],module_results:[],candidate_paths:[],
 match_reason:'No verified target',file_timing:'Unresolved',snapshot_match_status:'Unmatched',snapshot_module_paths:[],snapshot_module_results:[],
 snapshot_file_timing:'Unresolved',name_baseline:{link_status:'unmatched',module_path:null,candidate_paths:[],reason:'No ordered filename match'}
});
const data={pairs:[pair1,pair2,rec('oth.py',true,true,{repo:'B',snapshot_sha:'456'}),rec('manual.py',true,true,{mode:'manual'})]};
const pairs=exports.pairingRows(data,selection);
assert.equal(pairs.length,5);
assert.equal(pairs.filter(x=>x.pair_kind==='verified_pair').length,2);
assert.equal(pairs.filter(x=>x.pair_kind==='heuristic_link').length,1);
assert.equal(pairs.filter(x=>x.pair_kind==='no_link').length,2);
assert.equal(pairs[0].chart_matching_status,'Multiple');
assert.equal(pairs[0].module_path,'old/x.py');
assert.equal(pairs[0].file_timing,'Mixed');
assert.equal(pairs[0].origin_test_path,'old/a.py');
assert.equal(pairs[2].pair_timing,'History unresolved');
assert.equal(pairs[2].file_timing,'Unresolved');
const timing=exports.timingRows(data,selection);
assert.equal(timing.length,4);
assert.equal(timing[0].module_paths,'old/x.py\nold/y.py');
assert.equal(timing[0].test_add_commits,'t1\nt1');
assert.equal(timing[0].module_add_commits,'m1\nm2');
assert.equal(timing[0].pair_timings,'Before\nAfter');
assert.equal(timing[0].file_timing,'Mixed');
assert.equal(timing[1].file_timing,'Unresolved');
assert.equal(timing[1].module_add_commits,'N/A');
assert.equal(timing[3].file_timing,'Unresolved');
assert.match(timing[3].file_timing_reason,/No heuristic link/);
const snapshot={...selection,methods:['primary'],basis:'snapshot'};
const sp=exports.pairingRows(data,snapshot);
assert.equal(sp.length,2);
assert.equal(sp[0].module_path,'new/x.py');
assert.equal(sp[0].test_add_commit,'t2');
assert.equal(sp[0].module_add_commit,'m3');
assert.equal(sp[0].file_timing,'Same');
assert.equal(sp[0].origin_test_path,'N/A');
assert.equal(sp[0].match_reason,'N/A');
assert.equal(sp[0].file_timing_reason,'N/A');
assert.equal(sp[0].candidate_paths,'N/A');
// Missing snapshot edge detail must not use origin edge evidence.
pair1.snapshot_module_results=null;
const missing=exports.pairingRows(data,snapshot);
assert.equal(missing[0].pair_kind,'pair_record_unavailable');
assert.equal(missing[0].test_add_commit,'N/A');
assert.equal(missing[0].candidate_paths,'N/A');
assert.equal(missing[0].file_timing,'Same');
""")

    def test_private_adapter_allowlist_public_missing_and_formula_quoting(self):
        self.run_js(r"""
assert.equal(exports.available(d,1),true);
assert.equal(exports.available(d,2),true);
assert.equal(exports.available(d,3),true);
assert.equal(exports.available(d,4),true);
const publicRun={...d,auditLocalOnly:true,auditAvailability:{discovery:false,pairs:false,timing:false}};
assert.equal(exports.available(publicRun,1),false);
assert.equal(exports.available(publicRun,2),false);
assert.equal(exports.available(publicRun,3),false);
assert.equal(exports.available(publicRun,4),true);
assert.equal(exports.available({...d,auditSource:'https://evil.example/audit.js'},1),false);
assert.equal(exports.available({...d,auditSource:'results/derived/../audit_data.js'},1),false);
assert.equal(exports.available({...d,runId:'2026_12_09_v004'},1),false);
const text=exports.toCsv([{test:'=1+1',quote:'"text"',count:3,absent:null,
 path:'tests/a,b.py',list:'a.py\nb.py'}],['test','quote','count','absent','path','list']);
assert.ok(text.startsWith('\ufeff'));
assert.match(text,/"'=1\+1"/);
assert.ok(text.includes(String.fromCharCode(34).repeat(3)+"text"+String.fromCharCode(34).repeat(3)));
assert.match(text,/"3","N\/A","tests\/a,b.py","a.py\nb.py"/);
const empty=exports.toCsv([],exports.columns[1]);
assert.match(empty,/"test_path"/);
assert.equal(empty.trim().split('\r\n').length,1);
""")

    def test_native_pr_timing_filters_actual_pairs_and_rejects_wrong_denominators(self):
        self.run_js(r"""
Object.assign(d,{stageAuditSource:'results/derived/2026_12_09_v005/stage_audit_data.js',
 stageAuditAvailability:{pr_timing:true},stageCsvSources:{pr_timing:'web/data/2026_12_09_v005/pr_timing.csv'}});
const stats=(before,same,after)=>({schemaVersion:1,pair_counts:{before,same,after,unclear:0,history_unresolved:0}});
d.rows[0].rq1_pr_timing=stats(1,1,0);
d.rows[0].rq1_snapshot_baseline={rq1_pr_timing:stats(0,0,1)};
d.rows[0].rq1_name_baseline={pr_timing:stats(0,1,0)};
const pair=(test,module,method,basis,adjusted,extra={})=>rec(test,true,true,{
 run_id:d.runId,module_path:module,method,target_basis:basis,pair_timing:'Same',pr_adjusted_timing:adjusted,...extra});
const rows=[pair('tests/test_a.py','a.py','Assertion','origin','Before',{pr_timing:'before',pr_number:42}),
 pair('tests/test_a.py','b.py','Assertion','origin','Same',{pr_timing:'unavailable',pr_status:'no_ref'}),
 pair('tests/test_a.py','a.py','Assertion','snapshot','After'),
 pair('tests/test_b.py','b.py','Vic Baseline','snapshot','Same')];
const data={runId:d.runId,stages:{pr_timing:rows}};
// Two assertion pairs may share one test; the selected file with no pair is not a fabricated ledger row.
const origin=exports.nativeRows(data,selection,5);
assert.equal(origin.length,3);
assert.equal(origin[0].pr_number,42);
assert.equal(origin[1].pr_status,'no_ref');
assert.equal(exports.nativeRows(data,{...selection,basis:'snapshot',methods:['primary']},5)[0].pr_adjusted_timing,'After');
assert.equal(exports.nativeOriginal(d,5),'web/data/2026_12_09_v005/pr_timing.csv');
assert.ok(exports.nativeColumns(5).includes('pr_squash_sha'));
assert.ok(exports.nativeColumns(5).includes('pr_squash_parent_sha'));
assert.ok(exports.nativeColumns(5).includes('pr_verification'));
assert.equal(exports.available({...d,auditLocalOnly:true},5),false);
assert.equal(exports.available({...d,stageCsvSources:{},stageAuditAvailability:{}},5),false);
assert.throws(()=>exports.nativeRows({...data,stages:{pr_timing:rows.slice(1)}},selection,5),/count differs/);
assert.throws(()=>exports.nativeRows({...data,stages:{pr_timing:[...rows,rows[0]]}},selection,5),/Invalid native PR pair/);
""")

    def test_native_stages_filter_saved_rows_keep_exact_evidence_and_aggregate_counts(self):
        self.run_js(r"""
Object.assign(d,{stageAuditSource:'results/derived/2026_12_09_v005/stage_audit_data.js',
  stageAuditAvailability:{discovery:true,pairing:true,timing:true,summary:true},
  stageCsvSources:{discovery:'web/data/2026_12_09_v005/discovery.csv',
  pairing:'web/data/2026_12_09_v005/pairing.csv',timing:'web/data/2026_12_09_v005/timing.csv',
  summary:'web/data/2026_12_09_v005/method_summary.csv'}});
const file=(path,extra={})=>rec(path,true,true,{run_id:d.runId,...extra});
const discovery=[file('a'),file('b'),file('excluded',{rq1_selected:false}),
 file('outside',{rq1_selected:false,candidate_in_mode:false}),
 file('manual',{mode:'manual'}),file('other',{repo:'B',snapshot_sha:'456'})];
const both=['Assertion','Vic Baseline'].flatMap(method=>
 (method==='Assertion'?['origin','snapshot']:['snapshot']).flatMap(target_basis=>
 ['a','b'].map(test_path=>file(test_path,{method,target_basis,exact_evidence:method+target_basis}))));
const pairRows=[...both.map(r=>({...r,pair_kind:r.test_path==='a'?'verified_pair':'no_link'})),
 {...both[0],module_path:'another.py'}];
const summary=(method,target_basis,repo,sha,n,selected,linked)=>({
 run_id:d.runId,repo,snapshot_sha:sha,mode:'automatic',method,target_basis,
 rq1_selected:selected,test_candidates:n,pairs_or_links:linked,matching_linked_count:linked,
 timing_before_count:linked,matching_linked_percent:linked*100/selected});
const summaries=[summary('Assertion','origin','A','123',3,2,0),
 summary('Assertion','snapshot','A','123',3,2,1),
 summary('Vic Baseline','snapshot','A','123',3,2,1),
 summary('Vic Baseline','snapshot','B','456',1,1,1),
 {...summary('Vic Baseline','snapshot','All selected repositories','fake',129,100,99)}];
const data={runId:d.runId,stages:{discovery,pairing:pairRows,timing:both,summary:summaries}};
assert.equal(exports.nativeRows(data,selection,1).length,4);
const origin=exports.nativeRows(data,selection,2);
assert.equal(origin.length,5);
assert.ok(origin.some(r=>r.exact_evidence==='Assertionorigin'));
assert.ok(origin.some(r=>r.pair_kind==='no_link'));
assert.equal(exports.nativeRows(data,{...selection,basis:'snapshot'},3).length,4);
assert.ok(exports.nativeRows(data,{...selection,basis:'snapshot',methods:['primary']},3).every(r=>r.exact_evidence==='Assertionsnapshot'));
const only={...selection,methods:['baseline'],repos:['A','B']};
const summaryRows=exports.nativeRows(data,only,4);
assert.equal(summaryRows.length,3);
assert.equal(summaryRows[0].repo,'All selected repositories');
assert.equal(summaryRows[0].rq1_selected,3);
assert.equal(summaryRows[0].test_candidates,4);
assert.equal(summaryRows[0].pairs_or_links,2);
assert.equal(summaryRows[0].matching_linked_percent,2*100/3);
assert.equal(summaryRows[0].matching_single_count,null);
assert.equal(summaryRows[0].snapshot_sha,'A: 123\nB: 456');
assert.ok(exports.nativeColumns(4).includes('timing_unresolved_percent'));
assert.equal(exports.nativeOriginal(d,4),'web/data/2026_12_09_v005/method_summary.csv');
assert.equal(exports.nativeOriginal({...d,stageCsvSources:{summary:'https://example.org/summary.csv'}},4),null);
assert.equal(exports.nativeAvailable({...d,stageAuditSource:'https://example.org/audit.js'},1),false);
assert.equal(exports.nativeAvailable({...d,auditLocalOnly:true},1),false);
assert.equal(exports.available({...d,stageAuditAvailability:{...d.stageAuditAvailability,timing:false}},3),false);
assert.throws(()=>exports.nativeRows({...data,runId:'other'},selection,1),/run mismatch/);
assert.throws(()=>exports.nativeRows({...data,stages:{...data.stages,discovery:discovery.slice(0,1)}},selection,1),/count differs/);
assert.throws(()=>exports.nativeRows({...data,stages:{...data.stages,timing:both.slice(0,1)}},selection,3),/count differs/);
""")
