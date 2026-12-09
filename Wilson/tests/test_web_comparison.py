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
vm.runInThisContext(fs.readFileSync('Wilson/web/comparison_i18n.js','utf-8'));
vm.runInThisContext(fs.readFileSync('Wilson/web/comparison.js','utf-8'));
const {primaryView,baselineView,aggregate}=window.RQ1_METHOD_COMPARISON;
const baseline={
 schemaVersion:1,selected:10,linked:5,ambiguous:2,unmatched:2,unsupported:1,
 before:1,same:2,after:1,unclear:0,history_unresolved:1,
 rule_counts:{same_name:2,test_init:1,name_as_path:1,drop_last_word:1},
 pr:{before:0,same:1,after:0,unclear:0,unavailable:1}
};
const mk=(repo='apache-beam',mode='included')=>({
 repo,mode,sha:'bbbb',active:mode==='included',rq1_selected:10,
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
assert.doesNotMatch(targets.get('cmp-results').innerHTML,/<img\b/);
repoInputs[0].checked=false; repoInputs[0].change();
assert.match(targets.get('cmp-results').innerHTML,/n = 10 selected files/);
assert.doesNotMatch(targets.get('cmp-results').innerHTML,/data-cmp-chart-repo="apache-beam"/);
buttons[0].click();
assert.match(targets.get('cmp-results').innerHTML,/Count scale: 0–10/);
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
""")

    def test_paired_snapshot_selection_and_offline_export(self):
        self.run_js(r"""
const control=()=>({addEventListener(event,fn){this[event]=fn}});
const targets = new Map(['cmp-content','cmp-results','cmp-nav-title','cmp-primary-label','cmp-primary-desc','cmp-basis-note','cmp-selected-repos','cmp-download-json'].map(id=>[id,{...control(),innerHTML:'',textContent:'',querySelectorAll:()=>[]}]));
targets.set('cmp-run',control()); targets.set('cmp-mode',control());
const field={hidden:true,set innerHTML(html){
 this.markup=html;if(html)targets.set('cmp-basis',{...control(),value:'primary'});else targets.delete('cmp-basis');
},get innerHTML(){return this.markup}};
targets.set('cmp-basis-field',field);
const input={dataset:{cmpRepo:'apache-beam'},checked:true,...control()};
targets.get('cmp-content').querySelectorAll=sel=>sel==='[data-cmp-repo]'?[input]:[];
let blob, filename;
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
const validRun={id:'2026_12_09_v004',runId:'2026_12_09_v004',status:'complete',rq1Complete:true,targetBasis:'origin',languages:['python'],rows:[row,incompatible],source:'web/data/2026_12_09_v004/summary.csv',archive:true};
const data={configured:{ready:true,repositories:['apache-beam']},selectedId:validRun.id,datasets:[validRun]};
window.renderRQ1Comparison(data,'en');
assert.equal(field.hidden,false);
assert.match(field.innerHTML,/Snapshot/);
targets.get('cmp-basis').change({target:{value:'snapshot'}});
assert.equal(targets.get('cmp-primary-label').textContent,'Assertion · Snapshot');
assert.match(targets.get('cmp-results').innerHTML,/data-cmp-segment="single" data-cmp-value="3"/);
targets.get('cmp-download-json').click();
assert.match(filename,/method_comparison_2026_12_09_v004_included.json/);
assert.equal(blob.type,'application/json');
blob.text().then(raw=>{
 const d=JSON.parse(raw);
 assert.equal(d.kind,'derived-method-comparison');
 assert.equal(d.selection.assertionBasis,'snapshot');
 assert.equal(d.selection.assertionObservation,'pairedSnapshot');
 assert.equal(d.sourceRun.runId,validRun.runId);
 assert.equal(d.repositories[0].sha,'bbbb');
 assert.equal(d.aggregate.methods.primary.matching.single,3);
 assert.equal(d.aggregate.methods.primary.matchingShares.single,.3);
 assert.equal(d.aggregate.methods.baseline.timing.unresolved,6);
 assert.equal(d.aggregate.methods.baseline.ruleDenominator,5);
 assert.equal(d.aggregate.methods.baseline.prDenominator,2);
 assert.equal(d.aggregate.methods.baseline.prShares.unavailable,.5);
});
input.dataset.cmpRepo='apache-spark'; input.checked=true;input.change();
assert.equal(field.hidden,true);
assert.equal(targets.get('cmp-primary-label').textContent,'Assertion · Origin');
assert.match(targets.get('cmp-results').innerHTML,/data-cmp-segment="single" data-cmp-value="4"/);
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


if __name__ == "__main__":
    unittest.main()
