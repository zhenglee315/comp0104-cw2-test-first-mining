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
  assert.match(html,/data-figure-json-key=/);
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
assert.match(html,/href="web\/data\/2026_12_09_v001\/figures\/figure_0.json" download/);
assert.doesNotMatch(html,/<img\b|data-figure-src=/);
// Offline archives use the already loaded validated chart rather than an
// unreliable file:// download link. Keep the original artifact filename.
global.location = {protocol:'file:'};
let download, blob, listener;
document.querySelectorAll = selector => selector.includes('data-figure-json-key') ?
  [{dataset:{figureJsonKey:targets.get('figure-content').innerHTML.match(/data-figure-json-key="([^"]+)"/)?.[1]},
    addEventListener:(event,fn)=>{listener=fn}}] : [];
document.createElement = () => ({click(){download=this.download},remove(){}});
document.body = {append(){}};
URL.createObjectURL = value => {blob=value;return 'blob:chart'};
URL.revokeObjectURL = () => {};
global.setTimeout = callback => callback();
window.renderRQ1Results({datasets:[],configured:{...configured,partialRunId:partial.runId},partialRuns:[partial]},'en');
assert.match(targets.get('figure-content').innerHTML,/data-figure-json-key=/);
listener();
assert.equal(download,'figure_0.json');
assert.equal(blob.type,'application/json');
blob.text().then(value=>assert.deepEqual(JSON.parse(value),partial.figures[0].data));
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


if __name__ == "__main__":
    unittest.main()
