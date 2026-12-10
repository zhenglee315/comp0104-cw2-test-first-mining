"""Validate interactive archived chart rendering without changing research results."""
from pathlib import Path
import shutil
import subprocess
import unittest


ROOT = Path(__file__).resolve().parents[2]


@unittest.skipUnless(shutil.which("node"), "Node.js is required for chart rendering tests.")
class WebChartTest(unittest.TestCase):
    def run_js(self, body):
        harness = """
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
global.window = {};
vm.runInThisContext(fs.readFileSync('Wilson/web/results_i18n.js', 'utf8'));
vm.runInThisContext(fs.readFileSync('Wilson/web/charts.js', 'utf8'));
const { render } = window.RQ1_CHARTS;
const make = (id, categories, rows, options = {}) => ({
  id, available: true, data: { id, schemaVersion: 1, kind: 'stacked',
    unit:'files', categories, rows, ...options }
});
const row = (repo, values, total, extra = {}) => ({repo, values, total, available:true, ...extra});
"""
        result = subprocess.run(
            ["node", "-e", harness + body],
            cwd=ROOT, capture_output=True, text=True, check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr or result.stdout)

    def test_language_chart_keeps_full_counts_and_hatches_selected_language(self):
        self.run_js(r"""
const figure = make('languages', ['python','java','other'], [
  row('repo-A', {python:50, java:20, other:30},100),
  row('<script>alert(1)</script>', {python:20,java:1,other:9},30)
], {selectedLanguages:['python']});
let html = render(figure, {locale:'zh-CN'});
assert.match(html, /全部 Git 跟踪普通文件/);
assert.match(html, /全部跟踪文件/);
assert.match(html, /选定语言文件 · Python/);
assert.match(html, /data-viz-full-file-total="100"/);
assert.match(html, /data-viz-selected-language-count="50"/);
assert.match(html, /图 0 不受此筛选限制/);
assert.match(html, /is-hatched/);
assert.match(html, /data-viz-segment="python"/);
assert.match(html, /data-viz-count="50\.00000000"/);
assert.match(html, /data-viz-segment="python"\s+class="[^"\n]*is-hatched progress-bar-striped progress-bar-animated/);
assert.doesNotMatch(html, /data-viz-segment="java"\s+class="[^"\n]*progress-bar-animated/);
assert.doesNotMatch(html, /rq1-viz-swatch[^"\n]*progress-bar-animated/);
assert.match(html, /&lt;script&gt;alert\(1\)&lt;\/script&gt;/);
assert.doesNotMatch(html, /<script>/);
html = render(figure, {repo:'repo-A'});
assert.doesNotMatch(html, /alert/);
assert.strictEqual(render({id:'languages',available:true}), null);
// Both count and share retain exact absolute labels for every locale and
// do not change the full-tree percentage denominator.
for(const locale of ['en','th','zh-CN']) for(const scale of ['count','share']){
  html=render(figure,{locale,scale,repo:'repo-A',dataset:{languages:['java']}});
  assert.match(html,/data-viz-full-file-total="100"/);
  assert.match(html,/data-viz-selected-language-count="50"/);
  assert.match(html,/data-viz-share="50\.00000000"/);
  assert.match(html,/Python/);
}
const multiple=make('languages',['python','java','other'],[row('repo-A',{python:50,java:20,other:30},100)],{selectedLanguages:['python','java']});
assert.match(render(multiple),/data-viz-selected-language-count="70"/);
assert.match(render(multiple),/Python \+ Java/);
const unrestricted=make('languages',['python','java','other'],[row('repo-A',{python:50,java:20,other:30},100)],{selectedLanguages:null});
assert.match(render(unrestricted),/data-viz-selected-language-count="100"/);
assert.match(render(unrestricted),/All languages \(unrestricted\)/);
assert.doesNotMatch(render(unrestricted),/is-hatched/);
const missing=make('languages',['python','other'],[row('repo-A',{python:50,other:50},100)],{selectedLanguages:['ruby']});
assert.match(render(missing),/data-viz-selected-language-count=""/);
const bad=make('languages',['python','other'],[row('repo-A',{python:50,other:49},100)],{selectedLanguages:['python']});
assert.match(render(bad),/data-viz-selected-language-count=""/);
assert.match(render(bad),/data-viz-full-file-total=""/);
""")

    def test_discovery_and_exclusions_preserve_categories_and_missingness(self):
        self.run_js(r"""
const categories = ['other_parsed','both_detectors','tree_sitter_only','pattern_only','parse_errors','incomplete_artifacts'];
const measured = {other_parsed:30,both_detectors:10,tree_sitter_only:5,pattern_only:4,parse_errors:1,incomplete_artifacts:0};
const rows = [
 row('repo',measured,50,{mode:'included'}),
 row('repo', {...measured, pattern_only:null},50,{mode:'automatic'}),
];
for (const id of ['files','test_exclusions']) {
 let html = render(make(id,categories,rows), {locale:'th', mode:'included'});
 assert.match(html, /rq1-viz-unavailable/);
 assert.match(html, /ไม่มีข้อมูล/);
 assert.match(html, /data-viz-segment="both_detectors"/);
 assert.match(html, /progress-bar-animated/);
 assert.strictEqual((html.match(/data-viz-segment="pattern_only"/g)||[]).length,1);
}
let html = render(make('exclusions',['retained'], [
 row('repo',{retained:50},50,{mode:'included'}),
 row('repo',{retained:31},31,{mode:'automatic'}),
 row('repo',{retained:50},50,{mode:'manual',manualConfigured:false})
], {kind:'grouped'}), {mode:'automatic'});
assert.match(html,/Manual scope unset/);
assert.match(html,/data-viz-segment="manual"/);
assert.match(html,/data-viz-segment="manual"\s+class="[^"\n]*is-hatched progress-bar-striped progress-bar-animated/);
assert.match(html,/data-mode="automatic"/);
assert.doesNotMatch(html,/data-viz-scale="share"/);
""")

    def test_matching_and_timing_use_only_reconciled_snapshot_comparator(self):
        self.run_js(r"""
const matching = ['Single','Multiple','Ambiguous','Unmatched','Review required'];
const timing = ['After','Same','Before','Unclear','Mixed','Unresolved'];
const primary = {'Single':4,'Multiple':2,'Ambiguous':1,'Unmatched':2,'Review required':1};
const measured = {'Single':5,'Multiple':1,'Ambiguous':1,'Unmatched':1,'Review required':2};
const matrix = Object.fromEntries(matching.map(key => [key,Object.fromEntries(timing.map(t => [t,0]))]));
matrix.Single.Before=3; matrix.Single.Same=2; matrix.Multiple.Mixed=1;
matrix.Ambiguous.Unresolved=1; matrix.Unmatched.Unresolved=1; matrix['Review required'].Unresolved=2;
const base = {rq1_selected:10,rq1_matched:5,rq1_multiple_modules:1,
 rq1_ambiguous:1,rq1_unmatched:1,rq1_review_required:2,
 rq1_file_after:0,rq1_file_same:2,rq1_file_before:3,rq1_file_unclear:0,rq1_file_mixed:1,rq1_file_unresolved:4,
 rq1_timing_by_match:matrix};
const dataset = {rows:[{repo:'repo',mode:'automatic',rq1_selected:10,rq1_snapshot_baseline:base}]};
const matchingFigure = make('rq1_matching',matching,[row('repo',primary,10,{mode:'automatic'})]);
let html = render(matchingFigure,{basis:'baseline',dataset,locale:'en',mode:'automatic'});
assert.match(html, /paired Snapshot comparator/);
assert.match(html, /Single: 5 \(50\.0%\)/);
assert.doesNotMatch(html, /Single: 4 /);
const timingFigure = make('rq1_timing',timing,matching.map(status =>
 row('repo', Object.fromEntries(timing.map(t => [t,t==='Unresolved'?primary[status]:0])),
     primary[status],{mode:'automatic',matchStatus:status})), {kind:'matrix'});
html = render(timingFigure,{basis:'baseline',dataset,locale:'zh-CN',mode:'automatic'});
assert.match(html, /同组 Snapshot 对照/);
assert.match(html, /测试先于模块（Before）: 3 \(60\.0%\)/);
assert.match(html, /progress-bar-animated/);
base.rq1_file_unresolved=3; // Invalid timing cross-tab. Do not draw the bars.
html = render(timingFigure,{basis:'baseline',dataset});
assert.match(html, /does not contain sufficient verified counts/);
assert.doesNotMatch(html,/data-viz-segment="Before"/);
const aggregate = make('rq1_timing',['After','Same','Before','Unclear'],[
 row('repo',{After:2,Same:1,Before:0,Unclear:1},4,{mode:'included'})
], {kind:'aggregate',timingScope:'single'});
assert.match(render(aggregate),/Single-module timing outcomes actually reported/);
""")

    def test_gallery_and_dialog_never_render_pngs_or_unproduced_partial_figures(self):
        self.run_js(r"""
const targets = new Map(['data-banner','results-content','conclusion-content','report-content','figure-content']
    .map(id => [id,{innerHTML:'',querySelectorAll:()=>[]}]));
global.document = {getElementById:id=>targets.get(id)||null,querySelectorAll:()=>[]};
vm.runInThisContext(fs.readFileSync('Wilson/web/results.js', 'utf8'));
const pngOnly = {id:'languages',available:true,src:'results/origin/python/repository_language_composition.png'};
const jsonChart = {...make('languages',['python','other'],[row('repo',{python:3,other:2},5)], {selectedLanguages:['python']}),
    available:false,sourceKind:'pinned-tree-derived'};
const unused = {id:'files',available:false};
const partial = {id:'2026_12_09_v001',runId:'2026_12_09_v001',status:'partial',targetBasis:'origin',languages:['python'],
    figures:[jsonChart,unused]};
const configured = {ready:false,targetBasis:'origin',languages:['python'],figures:[pngOnly]};
for (const [locale,index] of [['en',0],['th',1],['zh-CN',2]]) {
  window.renderRQ1Results({datasets:[],configured,partialRuns:[partial]},locale);
  const html = targets.get('figure-content').innerHTML;
  assert.strictEqual((html.match(/data-figure-id=/g)||[]).length,2);
  assert.strictEqual((html.match(/data-rq1-viz=/g)||[]).length,1);
  assert.match(html,/class="figure-placeholder"/);
  assert.ok(html.includes(window.RQ1_RESULTS_I18N.figureJsonMissing[index]));
  assert.match(html,/href="results\/origin\/python\/repository_language_composition.png" download/);
  assert.doesNotMatch(html,/data-figure-json-key=|data-summary-csv=/);
  assert.doesNotMatch(html,/<img\b|data-figure-src=|data-figure-id="files"/);
  const key = html.match(/data-figure-preview-key="([^"]+)"/)[1];
  assert.deepEqual(window.getRQ1FigurePreview(key).figure.data,jsonChart.data);
  assert.equal(window.getRQ1FigurePreview(key).src,undefined);
}
// The archived partial figure is the configured observation, not a second copy.
partial.figures[0] = {...jsonChart,available:true,sourceKind:'run-exported',
    dataSource:'web/data/2026_12_09_v001/figures/figure_0.json',src:'web/data/2026_12_09_v001/figures/figure_0.png'};
window.renderRQ1Results({datasets:[],configured:{...configured,partialRunId:partial.runId},partialRuns:[partial]},'en');
const html = targets.get('figure-content').innerHTML;
assert.strictEqual((html.match(/data-figure-id=/g)||[]).length,1);
assert.doesNotMatch(html,/\.json"(?: download|[^>]*download)/);
assert.doesNotMatch(html,/<img\b|data-figure-src=/);
// The gallery never labels a JSON-only chart as an original CSV. A run-level
// CSV only appears if a saved summary source exists, and preserves exact bytes.
global.location = {protocol:'file:'};
let download, blob, listener;
const original=Buffer.from('\ufeffrepo,test_candidates,rq1_selected,notes\r\napache-beam,12,10,"測試"\r\n','utf8');
partial.source='web/data/2026_12_09_v001/summary.csv';
partial.summaryCsv={encoding:'base64',content:original.toString('base64'),size:original.length};
targets.get('figure-content').querySelectorAll = selector => selector === '[data-summary-csv]' ?
  [{dataset:{summaryCsv:targets.get('figure-content').innerHTML.match(/data-summary-csv="([^"]+)"/)?.[1]},
    addEventListener:(event,fn)=>{listener=fn}}] : [];
document.createElement = () => ({click(){download=this.download},remove(){}});
document.body = {append(){}};
URL.createObjectURL = value => {blob=value;return 'blob:summary'};
URL.revokeObjectURL = () => {};
global.setTimeout = callback => callback();
window.renderRQ1Results({datasets:[],configured:{...configured,partialRunId:partial.runId},partialRuns:[partial]},'en');
assert.match(targets.get('figure-content').innerHTML,/data-summary-csv="2026_12_09_v001"/);
assert.match(targets.get('figure-content').innerHTML,/Download original CSV/);
listener();
assert.equal(download,'2026_12_09_v001_summary.csv');
assert.match(blob.type,/^text\/csv/);
blob.arrayBuffer().then(value=>assert.deepEqual(Buffer.from(value),original));
const page = fs.readFileSync('Wilson/index.html','utf8');
const shell = fs.readFileSync('Wilson/web/app.js','utf8');
assert.doesNotMatch(page,/figure-preview-(image|switch|zoom)/);
assert.doesNotMatch(shell,/figure-preview-(image|switch|zoom)|data-figure-src/);
""")

    def test_stripe_tiles_match_bootstrap_motion_and_respect_reduced_motion(self):
        self.run_js(r"""
const css = fs.readFileSync('Wilson/web/charts.css','utf8');
const stackedCss = fs.readFileSync('Wilson/web/styles.css','utf8');
const bootstrap = fs.readFileSync('Wilson/web/vendor/bootstrap/bootstrap.min.css','utf8');
assert.match(bootstrap,/\.progress-bar-animated\{animation:1s linear infinite progress-bar-stripes\}/);
assert.match(bootstrap,/@keyframes progress-bar-stripes\{0%\{background-position-x:var\(--bs-progress-height\)/);
assert.match(css,/\.rq1-viz-segment\.progress-bar-striped\s*\{[^}]*--bs-progress-height:\s*1rem;[^}]*background-size:\s*var\(--bs-progress-height\) var\(--bs-progress-height\)/s);
assert.match(css,/@media\(prefers-reduced-motion: reduce\)\s*\{[^}]*\.rq1-viz \*[^}]*animation: none !important/s);
assert.doesNotMatch(css,/animation: progress-bar-stripes 4s/);
assert.match(stackedCss,/\.rq1-emphasis-stripes \{[^}]*--bs-progress-height:1rem;[^}]*background-size:var\(--bs-progress-height\) var\(--bs-progress-height\)/);
""")

    def test_independent_method_figures_and_baseline_only_archive_in_three_locales(self):
        self.run_js(r"""
const targets=new Map(['data-banner','results-content','conclusion-content','report-content','figure-content']
  .map(id=>[id,{innerHTML:'',querySelectorAll:()=>[]}]));
global.document={getElementById:id=>targets.get(id)||null,querySelectorAll:()=>[]};
vm.runInThisContext(fs.readFileSync('Wilson/web/results.js','utf8'));
const baselineMatch=make('baseline_matching',['Linked','Ambiguous','Unmatched','Unsupported'],[
 row('repo',{Linked:5,Ambiguous:2,Unmatched:2,Unsupported:1},10,{mode:'included'})
],{targetBasis:'snapshot'});
const baselineTiming=make('baseline_timing',['Before','Same','After','Unclear','Unresolved'],[
 row('repo',{Before:1,Same:2,After:1,Unclear:0,Unresolved:6},10,{mode:'included'})
],{targetBasis:'snapshot'});
const primaryMatch=make('rq1_matching',['Single','Multiple','Ambiguous','Unmatched','Review required'],[
 row('repo',{Single:2,Multiple:1,Ambiguous:2,Unmatched:2,'Review required':3},10,{mode:'included'})
]);
const primaryTiming=make('rq1_timing',['Before','Same','After','Unclear','Mixed','Unresolved'],[
 row('repo',{Before:1,Same:1,After:1,Unclear:0,Mixed:1,Unresolved:6},10,{mode:'included'})
],{kind:'aggregate',timingScope:'file'});
const bytes=Buffer.from('repo,test_candidates,rq1_selected\r\nrepo,12,10\r\n');
const summaryCsv={encoding:'base64',content:bytes.toString('base64'),size:bytes.length};
const baselineOnly={summaryCsv,id:'2026_12_09_v008',runId:'2026_12_09_v008',status:'baseline-complete',
 completedMethods:['baseline'],rq1Complete:false, targetBasis:'origin',languages:['python'],archive:true,
 rows:[{repo:'repo',mode:'included',rq1_selected:10}], figures:[
  {...baselineMatch, sourceKind:'run-exported'}, {...baselineTiming, sourceKind:'run-exported'},
  {id:'rq1_matching',available:false},{id:'rq1_timing',available:false}
 ]};
const config={ready:false, baselineOnly:true, methodReady:true, methodRunId:baselineOnly.id,
 requestedMethods:['baseline'],partialRunId:baselineOnly.id,targetBasis:'origin',languages:['python']};
for(const [locale,index] of [['en',0],['th',1],['zh-CN',2]]) {
  window.renderRQ1Results({datasets:[],configured:config,partialRuns:[baselineOnly], latestRunComplete:false,
  latestRunCompletedMethods:['baseline'],latestRunId:baselineOnly.id},locale);
  const html=targets.get('figure-content').innerHTML;
  const banner=targets.get('data-banner').innerHTML;
  assert.match(html,/data-figure-id="baseline_matching"/);
  assert.match(html,/data-figure-id="baseline_timing"/);
  assert.match(html,/data-viz-segment="Linked"/);
  assert.ok(html.includes(window.RQ1_RESULTS_I18N.Linked[index]));
  assert.ok(html.includes(window.RQ1_RESULTS_I18N["baseline_matching.caption"][index]));
  assert.doesNotMatch(html,/data-viz-segment="Multiple"/);
  assert.match(html,/data-viz-segment="Before"/);
  assert.doesNotMatch(html,/data-figure-id="rq1_matching"|data-figure-id="rq1_timing"|<img\b/);
  assert.ok(banner.includes(window.RQ1_RESULTS_I18N.baselineOnlyComplete[index]));
  assert.ok(banner.includes(window.RQ1_RESULTS_I18N.downloadOriginalCsv[index]));
  assert.match(banner,/data-summary-csv="2026_12_09_v008"/);
  assert.match(html,/data-summary-csv="2026_12_09_v008"/);
  assert.doesNotMatch(html,/data-figure-json-key=|\.json"[^>]*download/);
  assert.ok(!banner.includes(window.RQ1_RESULTS_I18N.partialRun[index]));
  assert.ok(html.includes(window.RQ1_RESULTS_I18N.baselineOnlyFiguresTitle[index]));
  assert.ok(html.includes(window.RQ1_RESULTS_I18N['baseline_matching.title'][index]));
  assert.ok(html.includes(window.RQ1_RESULTS_I18N['baseline_timing.title'][index]));
  assert.ok(targets.get('results-content').innerHTML.includes(window.RQ1_RESULTS_I18N.noAssertionSummary[index]));
  // Baseline figures remain their own values when changing the assertion observation basis.
  for(const figure of [baselineMatch, baselineTiming]) {
    assert.equal(render(figure,{locale,basis:'primary'}),render(figure,{locale,basis:'baseline'}));
  }
}
const both={summaryCsv,id:'2026_12_09_v009',runId:'2026_12_09_v009',status:'complete',rq1Complete:true,
 completedMethods:['assertion','baseline'],targetBasis:'origin',languages:['python'],
 rows:[{repo:'repo',mode:'included',rq1_selected:10,rq1_matched:2,rq1_multiple_modules:1,
 rq1_ambiguous:2,rq1_unmatched:2,rq1_review_required:3,rq1_file_before:1,rq1_file_same:1,
 rq1_file_after:1,rq1_file_unclear:0,rq1_file_mixed:1,rq1_file_unresolved:6}],
 figures:[baselineMatch,baselineTiming,primaryMatch,primaryTiming]};
for(const [locale,index] of [['en',0],['th',1],['zh-CN',2]]) {
  window.renderRQ1Results({datasets:[both],selectedId:both.id,configured:{ready:true,methodReady:true}},locale);
  const html=targets.get('figure-content').innerHTML;
  for (const id of ['rq1_matching','rq1_timing','baseline_matching','baseline_timing']) {
    assert.ok(html.includes('data-figure-id="'+id+'"'));
    assert.ok(html.includes(window.RQ1_RESULTS_I18N[id+'.title'][index]));
  }
  assert.match(html,/data-viz-segment="Single"/);
  assert.match(html,/data-summary-csv="2026_12_09_v009"/);
  assert.match(targets.get('results-content').innerHTML,/data-summary-csv="2026_12_09_v009"/);
  assert.ok(targets.get('results-content').innerHTML.includes(window.RQ1_RESULTS_I18N.fileCountsNote[index]));
  assert.ok(targets.get('results-content').innerHTML.includes(window.RQ1_RESULTS_I18N.downloadOriginalCsv[index]));
  assert.doesNotMatch(html,/data-figure-json-key=|\.json"[^>]*download/);
  assert.match(html,/data-viz-segment="Linked"/);
}
// Older or assertion-only runs without baseline measurements must not invent charts 6/7.
both.figures=both.figures.filter(f=>!f.id.startsWith('baseline_'));
window.renderRQ1Results({datasets:[both],selectedId:both.id,configured:{ready:true,methodReady:true}},'en');
assert.doesNotMatch(targets.get('figure-content').innerHTML,/data-figure-id="baseline_/);
""")

    def test_global_filter_controls_report_and_archive_preview_without_fallback(self):
        self.run_js(r"""
const targets = new Map(['data-banner','conclusion-content','report-content','figure-content'].map(id=>[id,{innerHTML:'',querySelectorAll:()=>[]}]));
global.document = {getElementById:id=>targets.get(id)||null,querySelectorAll:()=>[]};
vm.runInThisContext(fs.readFileSync('Wilson/web/results.js','utf8'));
vm.runInThisContext(fs.readFileSync('Wilson/web/comparison.js','utf8'));
const makeRow=(repo, mode, selected, before)=>({repo,mode,active:mode==='automatic',
 test_candidates:selected+1,rq1_selected:selected,rq1_status:'baseline_compared',
 rq1_name_baseline:{schemaVersion:1,selected,linked:selected,ambiguous:0,unmatched:0,unsupported:0,
 before,same:selected-before,after:0,unclear:0,history_unresolved:0}});
const repoA=makeRow('repo-A','automatic',10,2),repoB=makeRow('repo-B','automatic',20,5);
const first={id:'run-new',runId:'run-new',archive:true,status:'baseline-complete',completedMethods:['baseline'],
 targetBasis:'snapshot',languages:['python'],rows:[repoA,repoB,makeRow('repo-A','manual',13,1)],
 figures:[make('baseline_timing',['Before','Same','After','Unclear','Unresolved'],[
 row('repo-A',{Before:2,Same:8,After:0,Unclear:0,Unresolved:0},10,{mode:'automatic'}),
 row('repo-B',{Before:5,Same:15,After:0,Unclear:0,Unresolved:0},20,{mode:'automatic'}),
 row('repo-A',{Before:1,Same:12,After:0,Unclear:0,Unresolved:0},13,{mode:'manual'})
 ])]};
const old={id:'run-old',runId:'run-old',rows:[{repo:'unused-repo',mode:'automatic',rq1_selected:999}],figures:[]};
let selection={dataset:first,runId:'run-new',repos:['repo-A'],mode:'automatic',methods:['baseline'],basis:'primary',scale:'share'};
window.RQ1_ACTIVE_SELECTION=()=>selection;
const data={datasets:[old],partialRuns:[first],configured:{ready:false,methodReady:false}};
for(const lang of ['en','th','zh-CN']){
 window.renderRQ1Results(data,lang);
 const report=targets.get('report-content').innerHTML;
 const conclusion=targets.get('conclusion-content').innerHTML;
 const chart=targets.get('figure-content').innerHTML;
 assert.match(report,/run-new/); assert.match(report,/Before 2 \(20\.0%\)/);
 assert.match(report,/historical Vic naming Baseline v1/); assert.doesNotMatch(report,/static Tree-sitter import\/call fallback/);
 assert.doesNotMatch(report,/run-old|unused-repo|repo-B|Assertion matching produced/);
 assert.match(conclusion,/run-new/); assert.doesNotMatch(conclusion,/run-old|repo-B/);
 assert.match(chart,/data-figure-id="baseline_timing"/);
 assert.match(chart,/data-viz-initial-scale="share"/);
 assert.doesNotMatch(chart,/repo-B|data-figure-id="rq1_timing"|data-viz-scale="share"/);
}
first.rows.forEach(r=>r.rq1_name_baseline.schemaVersion=2);
repoA.rq1_name_baseline.rule_counts={same_name:8,test_init:0,name_as_path:0,drop_last_word:0,similar_name:2};
window.renderRQ1Results(data,'en');
assert.match(targets.get('report-content').innerHTML,/Vic Baseline v2/);
assert.match(targets.get('report-content').innerHTML,/static Tree-sitter import\/call fallback/);
assert.match(targets.get('report-content').innerHTML,/2 came from the static code fallback/);
first.rows.forEach(r=>r.rq1_name_baseline.schemaVersion=1);
delete repoA.rq1_name_baseline.rule_counts;
selection={...selection,mode:'manual',scale:'count'};
window.renderRQ1Results(data,'en');
assert.match(targets.get('report-content').innerHTML,/Before 1 \(7\.7%\)/);
assert.match(targets.get('figure-content').innerHTML,/data-viz-initial-scale="count"/);
selection={...selection,repos:[]};window.renderRQ1Results(data,'en');
assert.match(targets.get('report-content').innerHTML,/Select a saved run/);
assert.doesNotMatch(targets.get('report-content').innerHTML,/run-old|999/);
""")

    def test_new_baseline_only_run_keeps_older_assertion_report_distinct(self):
        self.run_js(r"""
const targets=new Map(['data-banner','results-content','conclusion-content','report-content','figure-content']
  .map(id=>[id,{innerHTML:'',querySelectorAll:()=>[]}]));
global.document={getElementById:id=>targets.get(id)||null,querySelectorAll:()=>[]};
vm.runInThisContext(fs.readFileSync('Wilson/web/results.js','utf8'));
const old={
  id:'2026_12_09_v004',runId:'2026_12_09_v004',targetBasis:'origin',languages:['python'],
  archive:true,status:'complete',rq1Complete:true,completedMethods:['assertion','baseline'],
  rows:[{repo:'apache-airflow',mode:'automatic',active:true,rq1_selected:10,
    rq1_matched:2,rq1_multiple_modules:1,rq1_ambiguous:2,rq1_unmatched:2,rq1_review_required:3,
    rq1_file_before:1,rq1_file_same:1,rq1_file_after:1,rq1_file_unclear:0,rq1_file_mixed:1,rq1_file_unresolved:6}],
  figures:[]
};
const latest={id:'2026_12_09_v005',runId:'2026_12_09_v005',status:'baseline-complete',
  completedMethods:['baseline'],automaticScopePolicy:'airflow-breeze-v1',targetBasis:'origin',
  languages:['python'],rows:[],figures:[]};
const data={datasets:[old],selectedId:old.id,partialRuns:[latest],latestRunId:latest.id,
  latestRunComplete:false,latestRunCompletedMethods:['baseline'],
  configured:{ready:false,methodReady:false,automaticScopePolicy:'airflow-breeze-v1'}};
for(const [locale,index] of [['en',0],['th',1],['zh-CN',2]]) {
  window.renderRQ1Results(data,locale);
  const banner=targets.get('data-banner').innerHTML;
  const results=targets.get('results-content').innerHTML;
  assert.ok(banner.includes(window.RQ1_RESULTS_I18N.latestBaselineOnlyNotice[index].replace('{runId}',latest.id)));
  assert.match(banner,/2026_12_09_v004/);
  assert.match(banner,/href="#method-comparison"/);
  assert.ok(results.includes(window.RQ1_RESULTS_I18N.breezeOlderRun[index]));
  assert.ok(results.includes(window.RQ1_RESULTS_I18N.assertionChartOlderScope[index]));
  assert.ok(results.includes(window.RQ1_RESULTS_I18N.latestBaselineChartLink[index].replace('{runId}',latest.id)));
  assert.ok(results.includes(window.RQ1_RESULTS_I18N.switchCompareMethods[index]));
  assert.match(results,/<a class="button button-secondary" href="#method-comparison">/);
  assert.match(results,/<h3>[^<]+<\/h3><p class="section-subtitle">[^<]+<\/p><p class="chart-note"><strong>[^<]*2026_12_09_v004/);
  assert.doesNotMatch(targets.get('report-content').innerHTML,/recorded the Breeze-aware Automatic scope policy/);
  assert.match(targets.get('report-content').innerHTML,/integration tests may remain/);
}
old.automaticScopePolicy='airflow-breeze-v1';
window.renderRQ1Results(data,'en');
assert.ok(targets.get('results-content').innerHTML.includes(window.RQ1_RESULTS_I18N.breezeCurrentRun[0]));
assert.ok(!targets.get('results-content').innerHTML.includes(window.RQ1_RESULTS_I18N.assertionChartOlderScope[0]));
assert.match(targets.get('report-content').innerHTML,/recorded the Breeze-aware Automatic scope policy/);
""")


if __name__ == "__main__":
    unittest.main()
