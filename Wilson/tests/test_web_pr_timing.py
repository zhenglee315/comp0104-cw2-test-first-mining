"""Pair-level report charts and local PR detail UI share saved cohort evidence."""
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from Wilson.scripts.analysis_outputs import pair_timing_chart_data, plot_pair_timing_comparison

ROOT = Path(__file__).resolve().parents[2]


def fixture():
    counts = {"before": 1, "same": 5, "after": 2, "unclear": 0, "history_unresolved": 1}
    evidence = {"before": 1, "same": 1, "after": 1, "unclear": 1, "unavailable": 1}
    adjusted = {**counts, "before": 2, "same": 3, "after": 3}
    pr = {"schemaVersion": 1, "pair_counts": adjusted, "same_pair_outcomes": evidence,
          "file_counts": {"before": 1, "same": 1, "after": 1, "unclear": 0, "mixed": 1, "unresolved": 6}}
    return {"rq1_target_basis": "origin", **{"rq1_pair_" + k: v for k, v in counts.items()},
            "rq1_pr_timing": pr,
            "rq1_snapshot_baseline": {"rq1_target_basis": "snapshot", **{"rq1_pair_" + k: v for k, v in counts.items()}},
            "rq1_name_baseline": {"linked": 9, **counts, "pr_timing": pr}}


class PairTimingFigureTest(unittest.TestCase):
    def test_plot_matches_pair_partitions_and_snapshot_missing(self):
        from matplotlib import pyplot as plt
        rq1 = {"apache-fixture": {"automatic": fixture()}}
        charts = {}
        with tempfile.TemporaryDirectory() as directory:
            for adjusted in (False, True):
                path = Path(directory) / f"adjusted_{adjusted}.png"
                figure = plot_pair_timing_comparison({}, rq1, path, adjusted=adjusted, charts=charts)
                plt.close(figure)
                self.assertTrue(path.stat().st_size > 0)
        git = charts["pair_git_timing"]
        adjusted = charts["pair_pr_adjusted_timing"]
        self.assertEqual(git["unit"], "pairs")
        self.assertEqual([r["total"] for r in git["rows"]], [9, 9, 9])
        self.assertEqual([r["total"] for r in adjusted["rows"]], [9, None, 9])
        self.assertEqual(adjusted["rows"][0]["values"], {"Before": 2, "Same": 3, "After": 3, "Unclear": 0, "History unresolved": 1})
        self.assertEqual(adjusted["rows"][1]["targetBasis"], "snapshot")
        self.assertFalse(adjusted["rows"][1]["available"])
        bad = fixture()
        bad["rq1_pr_timing"]["pair_counts"]["same"] = 5
        with self.assertRaisesRegex(ValueError, "reconcile"):
            pair_timing_chart_data({"fixture": {"automatic": bad}}, adjusted=True)


@unittest.skipUnless(shutil.which("node"), "Node.js required for web UI tests")
class WebPrTimingTest(unittest.TestCase):
    def test_pair_coverage_two_charts_gallery_filters_and_local_download_in_all_locales(self):
        harness = r"""
const assert=require('node:assert/strict'), fs=require('node:fs'), vm=require('node:vm');
global.window={};
for(const name of ['comparison_i18n','results_i18n','comparison','charts','audit_downloads'])
 vm.runInThisContext(fs.readFileSync('Wilson/web/'+name+'.js','utf8'));
const {primaryView,baselineView,aggregate}=window.RQ1_METHOD_COMPARISON;
const raw={before:1,same:4,after:1,unclear:0,history_unresolved:1};
const outcomes={before:1,same:1,after:1,unclear:0,unavailable:1};
const refined={before:2,same:2,after:2,unclear:0,history_unresolved:1};
const timing={before:1,same:1,after:1,unclear:0,mixed:1,unresolved:6};
const pr={schemaVersion:1,pair_counts:refined,same_pair_outcomes:outcomes,file_counts:timing};
const row={repo:'apache-fixture',mode:'automatic',sha:'abc',active:true,test_candidates:12,rq1_selected:10,
 rq1_matched:5,rq1_multiple_modules:1,rq1_review_required:1,rq1_ambiguous:1,rq1_unmatched:2,rq1_target_basis:'origin',
 ...Object.fromEntries(Object.entries(timing).map(([k,v])=>['rq1_file_'+k,v])),
 ...Object.fromEntries(Object.entries(raw).map(([k,v])=>['rq1_pair_'+k,v])),rq1_pr_timing:pr,
 rq1_name_baseline:{schemaVersion:2,selected:10,linked:7,unmatched:2,ambiguous:1,unsupported:0,...raw,
  rule_counts:{same_name:7,test_init:0,name_as_path:0,drop_last_word:0,similar_name:0},pr_timing:pr,pr:outcomes}};
row.rq1_snapshot_baseline={...row,rq1_target_basis:'snapshot'};
delete row.rq1_snapshot_baseline.rq1_pr_timing;
const a=primaryView(row), b=baselineView(row);
assert.deepEqual(a.pairGit,raw);assert.deepEqual(a.pairAdjusted,refined);assert.equal(a.pairTotal,7);
assert.equal(a.prEvidenceTotal,4);assert.deepEqual(b.pairAdjusted,refined);
assert.equal(aggregate([a,a]).pairAdjusted.same,4);assert.equal(aggregate([a,a]).pairTotal,14);
const historical=structuredClone(row);delete historical.rq1_pr_timing;delete historical.rq1_name_baseline.pr_timing;
assert.equal(primaryView(historical).pairAdjusted,null);assert.equal(baselineView(historical).pairAdjusted,null);
const bad=structuredClone(row);bad.rq1_pr_timing.pair_counts.after=3;assert.equal(primaryView(bad).pairAdjusted,null);
const target={innerHTML:'',querySelectorAll:()=>[],querySelector:()=>null};
global.document={getElementById:id=>['cmp-content','cmp-results'].includes(id)?target:null};
const id='2026_12_10_v001';
const run={id,runId:id,status:'complete',rq1Complete:true,targetBasis:'origin',languages:['python'],rows:[row],archive:true,
 stageAuditAvailability:{pr_timing:true},stageAuditSource:`results/derived/${id}/stage_audit_data.js`,
 stageCsvSources:{pr_timing:`web/data/${id}/pr_timing.csv`}};
for(const [locale,index] of [['en',0],['th',1],['zh-CN',2]]){
 window.renderRQ1Comparison({datasets:[run],latestRunId:id,configured:{ready:true}},locale);
 for(const key of ['pairGitTitle','pairAdjustedTitle','prEvidenceTitle','prDetailTitle','auditPrTiming'])
  assert.ok(target.innerHTML.includes(window.RQ1_COMPARISON_I18N[key][index]),locale+' '+key);
 assert.match(target.innerHTML,/data-cmp-kind="pairGit"/);assert.match(target.innerHTML,/data-cmp-kind="pairAdjusted"/);
 assert.match(target.innerHTML,/data-cmp-pr-coverage/);assert.match(target.innerHTML,/data-cmp-native-csv="5"/);
 assert.match(target.innerHTML,/data-cmp-pr-detail/);
}
const cats=['Before','Same','After','Unclear','History unresolved'];
const payload={id:'pair_git_timing',data:{schemaVersion:1,id:'pair_git_timing',unit:'pairs',kind:'stacked',categories:cats,
 rows:[['assertion','origin'],['assertion','snapshot'],['baseline','snapshot']].map(([method,targetBasis])=>({repo:row.repo,mode:row.mode,method,targetBasis,available:true,total:7,values:Object.fromEntries(cats.map((k,i)=>[k,Object.values(raw)[i]]))}))}};
let html=window.RQ1_CHARTS.render(payload,{dataset:run,methods:['primary'],basis:'primary',selectionLocked:true,mode:'automatic'});
assert.match(html,/data-method="assertion" data-target-basis="origin"/);assert.doesNotMatch(html,/data-target-basis="snapshot"/);
html=window.RQ1_CHARTS.render(payload,{dataset:run,methods:['primary','baseline'],basis:'baseline',selectionLocked:true,mode:'automatic',locale:'zh-CN'});
assert.match(html,/data-method="assertion" data-target-basis="snapshot"/);assert.match(html,/data-method="baseline" data-target-basis="snapshot"/);
assert.doesNotMatch(html,/data-target-basis="origin"/);assert.match(html,/配对数量/);
run.rows=[historical]; run.stageAuditAvailability={};run.stageCsvSources={};
window.renderRQ1Comparison({datasets:[run],latestRunId:id,configured:{ready:true}},'en');
assert.match(target.innerHTML,/PR-adjusted timing was not recorded in this run/);
assert.match(target.innerHTML,/data-cmp-audit-stage="5" disabled/);
// Open the private ledger lazily, then filter evidence and download all matching rows.
const control=()=>({value:'',addEventListener(event,fn){this[event]=fn}});
const controls=Object.fromEntries(['search','git','adjusted','detail-status','detail-table','prev','next','search-download'].map(k=>['[data-cmp-pr-'+k+']',control()]));
const panel={open:true,isConnected:true,querySelector:key=>controls[key],...control()};
target.querySelector=selector=>selector==='[data-cmp-pr-detail]'?panel:null;
run.rows=[row];run.stageAuditAvailability={pr_timing:true};run.stageCsvSources={pr_timing:`web/data/${id}/pr_timing.csv`};
const samples=[
 {repo:row.repo,method:'Assertion',target_basis:'origin',test_path:'tests/a.py',module_path:'src/a.py',pair_timing:'Same',pr_adjusted_timing:'Before',pr_timing:'before',pr_verification:'exact_delta',pr_reason:'<tag>',pr_base_sha:'abcdef'},
 {repo:row.repo,method:'Assertion',target_basis:'origin',test_path:'tests/b.py',module_path:'src/b.py',pair_timing:'After',pr_adjusted_timing:'After'}];
let downloaded=null;
window.RQ1_AUDIT_EXPORTS={...window.RQ1_AUDIT_EXPORTS,loadNative:async()=>({}),nativeRows:()=>samples,
 downloadCsv(rows,name,columns){downloaded={rows,name,columns}}};
(async()=>{
 window.renderRQ1Comparison({datasets:[run],latestRunId:id,configured:{ready:true}},'en');
 await panel.toggle();
 const table=controls['[data-cmp-pr-detail-table]'];
 assert.match(table.innerHTML,/tests\/a.py/);assert.match(table.innerHTML,/tests\/b.py/);
 assert.match(table.innerHTML,/&lt;tag&gt;/);assert.match(table.innerHTML,/Exact delta from unique merge base/);
 assert.match(table.innerHTML,/abcdef/);
 controls['[data-cmp-pr-adjusted]'].value='before'; controls['[data-cmp-pr-adjusted]'].input();
 assert.match(table.innerHTML,/tests\/a.py/);assert.doesNotMatch(table.innerHTML,/tests\/b.py/);
 controls['[data-cmp-pr-search-download]'].click();
 assert.equal(downloaded.rows.length,1);assert.equal(downloaded.rows[0].test_path,'tests/a.py');
 assert.match(downloaded.name,/pr_timing_search_filtered.csv/);
 assert.ok(downloaded.columns.includes('pr_verification'));
})().catch(error=>{console.error(error);process.exitCode=1});
"""
        result = subprocess.run(["node", "-e", harness], cwd=ROOT, text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr or result.stdout)
