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
for (const [locale,title] of [
  ['en','Four ordered name rules'],
  ['th','กฎชื่อตามลำดับสี่ข้อ'],
  ['zh-CN','四条顺序命名规则']
]) {
  window.renderRQ1Methodology(locale);
  assert.ok(mounts.rules.innerHTML.includes(title));
  for (const rule of ['same_name','test_init','name_as_path','drop_last_word']) {
    assert.ok(mounts.rules.innerHTML.includes(rule));
  }
  assert.match(mounts.architecture.innerHTML, /href="#method-comparison"/);
  assert.match(mounts.rules.innerHTML, /rq1_name_baseline/);
  assert.match(mounts.steps.innerHTML, /Iceberg Python/);
  assert.match(mounts.architecture.innerHTML, /rq1_baseline\.py/);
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
