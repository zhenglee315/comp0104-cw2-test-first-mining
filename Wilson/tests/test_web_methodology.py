"""Check the independent Baseline methodology and source links in all locales."""

from pathlib import Path
import shutil
import subprocess
import unittest


ROOT = Path(__file__).resolve().parents[2]


@unittest.skipUnless(shutil.which("node"), "Node.js is required for methodology rendering tests.")
class WebMethodologyTest(unittest.TestCase):
    def test_baseline_rules_and_method_scope_are_localised(self):
        harness = r"""
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
global.window = {};
const mounts = {architecture:{}, steps:{}, rules:{}, limitations:{}};
global.document = {getElementById:id=>mounts[id.replace(/-content$/,'')]};
vm.runInThisContext(fs.readFileSync('Wilson/web/methodology.js','utf8'));
for (const [locale,title,breezeTitle,codeTitle] of [
  ['en','Four ordered name rules','Airflow · Breeze-aware Automatic scope','Static code fallback (3.2)'],
  ['th','กฎชื่อตามลำดับสี่ข้อ','Airflow · ขอบเขต Automatic ที่รองรับ Breeze','การอ่านโค้ดแบบสถิต (3.2)'],
  ['zh-CN','四条顺序命名规则','Airflow · 支持 Breeze 的自动范围','静态代码后备（3.2）']
]) {
  window.renderRQ1Methodology(locale);
  assert.ok(mounts.rules.innerHTML.includes(title));
  assert.ok(mounts.rules.innerHTML.includes(codeTitle));
  assert.ok(mounts.rules.innerHTML.includes({en:'Single (heuristic)',th:'เป้าหมายเดี่ยว (ฮิวริสติก)','zh-CN':'单一目标（启发式）'}[locale]));
  assert.ok(mounts.rules.innerHTML.includes({en:'Multiple targets: N/A',th:'หลายเป้าหมาย: ไม่เกี่ยวข้อง','zh-CN':'多个目标：N/A'}[locale]));
  for (const term of ['10%', '0.60', 'Tree-sitter', 'SequenceMatcher', 'pytest', 'most_called', 'schema']) {
    assert.ok(mounts.rules.innerHTML.includes(term), locale+' '+term);
  }
  assert.match(mounts.architecture.innerHTML,/schemaVersion 1/);
  assert.match(mounts.architecture.innerHTML,/schemaVersion 2/);
  for (const rule of ['same_name','test_init','name_as_path','drop_last_word']) {
    assert.ok(mounts.rules.innerHTML.includes(rule));
  }
  assert.match(mounts.architecture.innerHTML, /href="#method-comparison"/);
  assert.match(mounts.rules.innerHTML, /rq1_name_baseline/);
  assert.match(mounts.steps.innerHTML, /Iceberg Python/);
  assert.match(mounts.steps.innerHTML, /Libcloud/);
  assert.match(mounts.steps.innerHTML, /Burr/);
  for (const evidence of ['../data/apache-libcloud/ANALYSIS.md','../data/apache-burr/ANALYSIS.md','libcloud/test/benchmarks','integration/storage','tests/integrations/persisters','validate_examples.py']) {
    assert.ok(mounts.steps.innerHTML.includes(evidence), locale+' '+evidence);
  }
  assert.ok(mounts.steps.innerHTML.includes(breezeTitle));
  assert.match(mounts.steps.innerHTML, /dev\/breeze\/src\/airflow_breeze\/utils\/run_tests\.py/);
  assert.match(mounts.steps.innerHTML, /TEST_GROUP_TO_TEST_FOLDERS/);
  assert.match(mounts.steps.innerHTML, /2026_12_09_v004/);
  assert.match(mounts.rules.innerHTML, /scope_breeze\.py/);
  assert.match(mounts.architecture.innerHTML, /rq1_baseline\.py/);
  assert.equal((mounts.architecture.innerHTML.match(/class="layer-card"/g)||[]).length,8);
  assert.match(mounts.architecture.innerHTML,/data-pr-decision-flow/);
  assert.match(mounts.architecture.innerHTML,/refs\/pr\/N/);
  assert.match(mounts.architecture.innerHTML,/pr_mode=fetch/);
  assert.match(mounts.architecture.innerHTML,/flow_metrics\.json/);
  assert.match(mounts.architecture.innerHTML,/vic_discovery_replay\.json/);
  assert.match(mounts.architecture.innerHTML,/VIC_DISCOVERY_AUDIT\.md/);
  assert.match(mounts.architecture.innerHTML,/DISCOVERY_RATIONALE\.md/);
  assert.match(mounts.architecture.innerHTML,/RUNNER_SCOPE_V3\.md/);
  assert.match(mounts.steps.innerHTML,/2026_12_09_v007/);
  assert.match(mounts.rules.innerHTML,/--ignore-glob/);
  assert.match(mounts.rules.innerHTML,/tox/);
  assert.match(mounts.architecture.innerHTML,/href="#report"/);
  assert.match(mounts.architecture.innerHTML,/json_flow_metrics=True/);
  for(const layer of ['07','08'])assert.match(mounts.steps.innerHTML,new RegExp('step-number">'+layer+'<'));
  assert.match(mounts.steps.innerHTML,/pr_adjusted_timing/);
  assert.match(mounts.steps.innerHTML,/scripts\/flow_metrics\.py/);
  assert.match(mounts.steps.innerHTML,/id="hybrid-method-steps"/);
  assert.match(mounts.rules.innerHTML,/id="hybrid-timing-rules"/);
  assert.match(mounts.rules.innerHTML,/data-hybrid-priority-table/);
  const hybridTable=mounts.rules.innerHTML.split('data-hybrid-priority-table')[1].split('</table>')[0];
  assert.match(hybridTable,/<td>Same<\/td><td>Before<\/td><td>Before<\/td>/);
  assert.match(hybridTable,/<td>History unresolved<\/td><td>Before<\/td><td>Before<\/td>/);
  assert.match(hybridTable,/<td>After<\/td><td>[^<]+<\/td><td>After<\/td>/);
  assert.ok(mounts.rules.innerHTML.includes({en:'Wilson supplement',th:'Wilson เพิ่มเติม','zh-CN':'Wilson 补充'}[locale]));
  assert.match(mounts.rules.innerHTML,/hybrid_union_contract\.py/);
  assert.match(mounts.rules.innerHTML,/R12 · L7/);
  assert.match(mounts.rules.innerHTML,/href="#flow-explorer\/pr"/);
  for (const parameter of ['methods=["assertion"]','methods=["baseline"]','methods=["assertion","baseline"]']) {
    assert.ok(mounts.architecture.innerHTML.includes(parameter), parameter);
  }
  for (const [_, link] of Object.values(mounts).map(x=>x.innerHTML).join('\n').matchAll(/href="([^"#]+)"/g)) {
    assert.ok(fs.existsSync('Wilson/'+link), link);
  }
}
"""
        result = subprocess.run(["node", "-e", harness], cwd=ROOT,
                                capture_output=True, text=True, check=False)
        self.assertEqual(result.returncode, 0, result.stderr or result.stdout)


if __name__ == "__main__":
    unittest.main()
