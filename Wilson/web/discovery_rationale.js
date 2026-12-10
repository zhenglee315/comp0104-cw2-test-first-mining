/* Report-ready discovery rationale from the selected saved run, not main.py.
 * Repository-specific explanations are a reviewed pin-specific context, and
 * describe only paths/patterns present in the selected archive. Counts and
 * actually applied rules come exclusively from the saved row. The independent
 * runner evidence is not a claim that Wilson executes or interprets all runners.
 */
(function () {
  "use strict";
  const context = {
    "apache-airflow": {
      sha: "3d1c11431dd33273b5971e257d51225fd2dbf4f2", slug: "apache/airflow",
      roots: [
        [["airflow-core/tests", "providers", "task-sdk/tests", "airflow-ctl/tests"], "broad Core, Providers, Task SDK and CLI test roots, reflecting the separately addressed Breeze groups"],
        [["chart/tests"], "Helm/chart test evidence is retained in raw discovery; non-Python targets are removed by the explicit product-test policy"],
        [["dev/breeze/tests", "devel-common/tests", "scripts", "dev/registry/tests", "dev/mypy/tests"], "development and CI test locations are kept visible in the raw discovery ledger before research filtering"],
        [["shared", "clients/python"], "distributed shared/client test locations are broad discovery settings, not an assertion that all their contents are product unit tests"]
      ],
      patterns: [
        [["test_*.py"], "the ordinary Python test convention; the root pytest setting also allows example_*.py, but the filename detector deliberately does not add example DAGs solely because of their names"]
      ],
      manual: {
        "airflow-core/tests/system": "system tests outside the ordinary unit cohort",
        "dev/breeze/tests/integration_tests": "Breeze integration tests",
        "airflow-e2e-tests/tests": "dedicated end-to-end runner",
        "task-sdk-integration-tests/tests": "dedicated Task SDK integration runner"
      },
      evidence: [
        ["dev/breeze/src/airflow_breeze/utils/run_tests.py", 338, 366],
        ["dev/breeze/src/airflow_breeze/utils/run_tests.py", 609, 616],
        ["pyproject.toml", 1007, 1034],
        ["pyproject.toml", 1061, 1064],
        [".github/workflows/registry-tests.yml", 72, 73],
        ["dev/mypy/pyproject.toml", 97, 99],
        [".github/workflows/airflow-e2e-tests.yml", 207, 208],
        [".github/workflows/additional-prod-image-tests.yml", 292, 294]
      ]
    },
    "apache-libcloud": {
      sha: "7969fcb07ea2a0846157e55f6e5a68568de00fab", slug: "apache/libcloud",
      roots: [
        [["libcloud/test"], "pytest's declared ordinary test root, used by the serial and non-serial tox runs"],
        [["integration/storage"], "the separately executed storage integration suite is preserved as raw discovery evidence before product filtering"]
      ],
      patterns: [[["test_*.py", "*_test.py"], "standard pytest filename conventions (no custom python_files setting)"]],
      manual: {
        "integration": "separate compute/storage integration runs",
        "libcloud/test/benchmarks": "ignored by ordinary tox runs; micro-benchmarks run separately"
      },
      passThrough: "The ordinary runner's benchmark ignores and dedicated integration commands are in tox.ini; the recorded Automatic engine did not interpret these commands as supported folder rules.",
      retained: "The explicitly identified mock-base and reusable mixin files are removed by research policy; serial execution alone is not a reason to exclude a test.",
      evidence: [["pyproject.toml", 203, 210], ["tox.ini", 36, 44], ["tox.ini", 310, 331], [".github/workflows/main.yml", 386, 387]]
    },
    "apache-iceberg-python": {
      sha: "9abf5b1919f5767b8bd70a8fc9135183a7026257", slug: "apache/iceberg-python",
      roots: [[["tests"], "the Makefile unit command explicitly targets tests/ and pytest declares this test root"]],
      patterns: [[["test_*.py", "*_test.py"], "standard pytest basename conventions and the Vic PyIceberg filename rules"]],
      manual: {
        "tests/integration": "explicit --ignore in the Makefile unit command and separate integration marker target",
        "tests/benchmark": "benchmark suite excluded by the independent Vic discovery policy and Manual researcher choice",
        "tests/notebooks": "notebook suite excluded by the independent Vic discovery policy and Manual researcher choice"
      },
      evidence: [["Makefile", 110, 111], ["Makefile", 122, 123], ["pyproject.toml", 233, 244]]
    },
    "apache-burr": {
      sha: "d55f80c52ed98a176a2ff77f610198687e801e4f", slug: "apache/burr",
      roots: [
        [["tests"], "ordinary Python CI explicitly runs pytest tests"],
        [["examples"], "separate example-validation CI is retained in raw discovery so that its later exclusion is auditable"]
      ],
      patterns: [
        [["test_*.py", "*_test.py"], "standard pytest naming (tests/pytest.ini configures asyncio, not custom filenames)"],
        [["validate_examples.py"], "separate CI explicitly invokes this file; the default basename globs alone would miss its name"]
      ],
      manual: {
        "examples": "separately validated examples are outside product testing",
        "tests/integration_tests": "cross-component/end-to-end application tests",
        "tests/integrations/persisters": "ordinary CI explicitly ignores the full persister directory; Manual follows this broader directory boundary"
      },
      passThrough: "Ordinary Python CI explicitly has --ignore arguments for persisters and a Bedrock file, but the recorded Automatic engine did not infer supported folder exclusions from this workflow.",
      retained: "The research policy avoids a blanket exclusion of tests/integrations: mocked/static product checks and in-memory persister checks can remain under modes whose scan rules retain them. The entire persister subtree can be removed by Manual or by a recorded ordinary-CI ignore in Automatic v3.",
      evidence: [[".github/workflows/python-package.yml", 74, 76], ["tests/pytest.ini", 18, 19], [".github/workflows/python-package.yml", 124, 142], [".github/workflows/python-package.yml", 144, 186], ["tests/integration_tests/test_app.py", 56, 74]]
    },
    "apache-superset": {
      sha: "0966aa6cf70451fb518c2f3fc636f1c65857195b", slug: "apache/superset",
      roots: [
        [["tests", "superset-core/tests", "superset-extensions-cli/tests"], "ordinary root, SDK and CLI Python test trees established by dedicated CI jobs; the broad root also allows separate suites to be counted before exclusion"],
        [["superset-frontend/src", "superset-frontend/spec", "superset-frontend/plugins", "superset-frontend/packages", "superset-frontend/tools", "superset-frontend/playwright"], "frontend Jest test roots, retained as general filename configuration"],
        [["superset-embedded-sdk/src", "superset-websocket/spec"], "additional JavaScript/TypeScript test locations in the pinned tree, retained as general filename configuration"]
      ],
      patterns: [
        [["test_*.py", "*_test.py", "*_tests.py"], "the root pytest basename rules; the exceptional path-specific *viz/utils.py selector is not a configured basename pattern"],
        [["*.test.[jt]s", "*.test.[jt]sx", "*_spec.[jt]s", "*_spec.[jt]sx"], "frontend Jest naming convention for JavaScript/TypeScript; these globs do not admit JS/TS files under a Python-only discovery filter"]
      ],
      manual: {
        "tests/integration_tests": "dedicated integration suite separate from unit CI",
        "tests/testcontainers": "dedicated testcontainers service suite",
        "superset-frontend/playwright/tests": "browser E2E runner; JS/TS files are not eligible under a Python-only discovery filter"
      },
      evidence: [["pytest.ini", 17, 28], [".github/workflows/superset-python-unittest.yml", 76, 105], [".github/workflows/superset-extensions-cli.yml", 53, 56], ["scripts/python_tests.sh", 34, 36], [".github/workflows/testcontainers.yml", 193, 195], ["superset-frontend/jest.config.js", 35, 39], ["superset-frontend/playwright.config.ts", 25, 27]]
    }
  };
  const researchReasons = {
    developer_tooling: "developer tooling rather than product behavior",
    performance_harness: "benchmark/performance harnesses",
    fixture_only: "fixtures, support code or reusable test helpers",
    integration_e2e: "integration/end-to-end tests",
    non_python_target: "non-Python products or configuration targets",
    repository_policy: "repository/release policy checks",
    documentation: "documentation checks",
    educational_example: "educational examples/demo checks",
    ci_infrastructure: "CI infrastructure and automation checks"
  };
  const counts = value => Number.isInteger(value) && value >= 0 ? value : null;
  const number = value => counts(value) === null ? "not recorded" : value.toLocaleString("en-GB");
  const list = arr => Array.isArray(arr) ? arr.length ? arr.join(", ") : "none" : "not recorded";
  function setting(dataset, row, rowField, datasetField) {
    if (rowField && Array.isArray(row?.[rowField])) return row[rowField];
    const saved = dataset?.[datasetField];
    return Array.isArray(saved) ? saved : Array.isArray(saved?.[row?.repo]) ? saved[row.repo] : null;
  }
  function annotate(values, groups) {
    if (!Array.isArray(values)) return null;
    const known = new Set(), entries = [];
    for (const [paths, why] of groups || []) {
      const actual = values.filter(value => paths.includes(value));
      if (actual.length) {
        entries.push({paths: actual, why});
        actual.forEach(path=>known.add(path));
      }
    }
    const unknown = values.filter(value=>!known.has(value));
    if (unknown.length) entries.push({paths: unknown, why: "saved setting; a specific pin-matched rationale is not established"});
    return entries;
  }
  function evidenceLinks(pin, ctx) {
    if (!ctx || ctx.sha!==pin) return [];
    return ctx.evidence.map(([path, start, end]) => ({path,start,end,url:`https://github.com/${ctx.slug}/blob/${pin}/${path.split("/").map(encodeURIComponent).join("/")}#L${start}-L${end}`}));
  }
  function describe(data, dataset, row, mode) {
    if (!row || (mode && row.mode!==mode)) return null;
    const repo=row.repo, pin=row.sha, known=context[repo]?.sha===pin ? context[repo] : null;
    // A runner audit is scoped to its exact pin; never pick the configured next run.
    const replay=data?.vicDiscoveryReplay?.repositories?.[repo];
    const independentRunner=data?.vicDiscoveryReplay?.schemaVersion===1 && data.vicDiscoveryReplay.sourceKind==="vic-style-runner-replay" && replay?.sha===pin ? replay : null;
    const original=data?.vicDiscoveryReference?.sourceKind==="native-vic-aggregate" ? data.vicDiscoveryReference.repositories?.[repo] : null;
    const roots=setting(dataset,row,"test_folders","testFolders");
    const patterns=setting(dataset,row,"patterns","patterns");
    const manual=setting(dataset,row,null,"manualExcludeFolders");
    const modeRules=Array.isArray(row.scope_rules) ? row.scope_rules : null;
    const researchRules=Array.isArray(row.research_scope_rules) ? row.research_scope_rules : null;
    const manualEntries=Array.isArray(manual) ? manual.map(path=>({
      path, why: known?.manual[path] || "saved directory prefix; a specific pin-matched rationale is not established"
    })) : null;
    const researchGroups=researchRules===null?null:[...researchRules.reduce((groups,rule)=>{
      const key=rule.reason || "unknown";
      if (!groups.has(key)) groups.set(key,{key,why:researchReasons[key] || key,rules:[],count:0});
      const group=groups.get(key);group.rules.push(rule);
      const n=counts(rule.excluded_files);
      group.count=n===null||group.count===null?null:group.count+n;
      return groups;
    },new Map()).values()];
    const researchCount=counts(row.research_scope_excluded_files), scopeCount=counts(row.rq1_scope_excluded_files);
    const otherScopeCount=researchCount!==null && scopeCount!==null && scopeCount>=researchCount ? scopeCount-researchCount : null;
    return {
      repo,pin,mode:row.mode, roots,patterns,manual,
      automaticScopePolicy:dataset?.automaticScopePolicy || null,
      rootReasons: annotate(roots,known?.roots),
      patternReasons: annotate(patterns,known?.patterns),
      manualEntries, modeRules, researchRules,researchGroups,
      modeStatus:row.scope_status || null, modeNotes:Array.isArray(row.scope_notes)?row.scope_notes:null,
      omittedSourceFiles:counts(row.excluded_files), candidateCount:counts(row.test_candidates),
      selectedCount:counts(row.rq1_selected), researchCount, scopeCount, otherScopeCount,
      total:counts(row.total), languages:dataset?.languages, samePinReviewed:Boolean(known),
      // At the same pin the pre-v3 historical direct-retention explanation
      // is not automatically valid for the new static runner recognizer.
      passThroughReason:dataset?.automaticScopePolicy==="airflow-breeze-pytest-runner-v3"?null:known?.passThrough || null,
      retainedExplanation:researchRules?.length && known?.retained ? "Reviewed same-pin product-test rationale: "+known.retained : null,
      independentRunner,originalRunner:original, evidence:evidenceLinks(pin,known)
    };
  }
  function groupsText(entries) {
    if (entries===null) return "not recorded.";
    if (!entries.length) return "none.";
    return entries.map(entry=>`${list(entry.paths)} (${entry.why})`).join("; ")+".";
  }
  function scopeText(view) {
    const count=number(view.omittedSourceFiles);
    const policyV3=view.automaticScopePolicy==="airflow-breeze-pytest-runner-v3";
    const v3Intro="The saved v3 policy recognised supported literal ordinary tox/CI pytest ignores as static pinned test-tree evidence. Exact files and directory subtrees are distinct; unsupported, ambiguous or conflicting rules did not justify exclusion. No runner was executed. ";
    if (view.mode==="included" && view.modeStatus==="baseline") {
      return `Included was deliberately the no-scan-exclusion comparison: ${count} eligible source paths removed. This is not a claim that every discovered candidate is a unit test.`;
    }
    if (view.mode==="automatic" && view.modeStatus==="no_supported_rule") {
      return `Automatic passed the eligible source files through (${count} removed; no_supported_rule). ${policyV3?v3Intro:""}${view.passThroughReason || "No supported explicit folder/file exclusion was established in the saved scan."} Ambiguous or unsupported rules were not guessed; the later research exclusions remain separate.`;
    }
    if (view.mode==="manual") {
      const paths=Array.isArray(view.manualEntries)?view.manualEntries.map(({path,why})=>{
        const recordedTargets=(view.modeRules || []).flatMap(rule=>rule.targets||[]);
        const target=recordedTargets.find(x=>x.path===path);
        return `${path} (${why}${target?"; "+number(target.eligible)+" eligible source files matched":""})`;
      }).join("; ")||"none":"not recorded";
      return `Manual started from the full eligible population and applied its saved directory prefixes, not the Automatic result. Exclusions: ${paths}. Recorded status ${view.modeStatus || "not recorded"}; removed ${count} distinct eligible source files.`;
    }
    const reasons=(view.modeRules||[]).map(rule=>{
      const targets=Array.isArray(rule.targets)?rule.targets:[];
      const kind=rule.kind==="file"?"exact file":rule.kind==="folder"?"folder subtree":"recorded path";
      const direct=targets.length<=3 ? targets.map(x=>`${x.path} (${kind}; ${number(counts(x.eligible))} eligible source files)`).join(", ")||"none" : `${targets.length} concrete ${kind} targets (including ${targets.slice(0,2).map(x=>x.path).join(", ")})`;
      return `${rule.reason || "recorded rule"} — ${rule.source || "source not recorded"}; ${direct}`;
    });
    return `${view.mode==="automatic"?"Automatic":"Selected scope"}: ${count} distinct eligible source paths removed (status ${view.modeStatus || "not recorded"}). ${view.mode==="automatic"&&policyV3?v3Intro:""}${reasons.length? "Applied evidence: "+reasons.join("; ")+". Recorded targets can overlap; their effects count once in the measured total. ":"No applied rule details are recorded. "}Only supported evidence was applied; uncertain runner behavior was not inferred.`;
  }
  function researchText(view) {
    const detail=view.researchGroups===null?"Rule-level details unavailable.":!view.researchGroups.length?"No explicit research rules were recorded.":view.researchGroups.map(group=>{
      // Prefer examples that actually contributed removals in this mode; a
      // configured zero-count rule is not evidence that it removed this file.
      const sampleRules=[...group.rules].sort((a,b)=>(counts(b.excluded_files) || 0)-(counts(a.excluded_files) || 0));
      const sample=sampleRules.slice(0,2).map(rule=>rule.path).join(", ");
      const remainder=group.rules.length>2?` and ${group.rules.length-2} more recorded rules`:"";
      return `${group.why}: ${number(group.count)} (${sample}${remainder})`;
    }).join("; ")+".";
    const residual=view.otherScopeCount===null?"Additional item-policy removals cannot be separated from the saved counts.":`The remaining ${number(view.otherScopeCount)} candidate removals were outside the explicit research policy (e.g. supported item-level scope).`;
    return `At candidate selection, ${number(view.candidateCount)} candidates became ${number(view.selectedCount)} selected test files: ${number(view.scopeCount)} total scope removals, including ${number(view.researchCount)} explicit research removals. ${detail} ${residual}`;
  }
  const replayExclusionReasons={
    system:"separate system/E2E suite", integration:"separate integration/service suite",
    fixture:"fixture/support files rather than named unit tests", benchmark:"separate benchmark suite",
    notebook:"notebook suite outside Vic's test-folder policy", "runner-ignore":"explicit ordinary-runner ignore",
    example:"example data rather than the intended unit test roots"
  };
  const replayContext={
    "apache-airflow":"The four Breeze groups are counted under the original Vic test-folder and test_*.py naming policy, excluding system/integration and DAG fixture subtrees; example_*.py is not a Vic-style unit basename.",
    "apache-libcloud":"The tox ordinary unit commands use libcloud/test; the default pytest names include three mock-base filenames that Wilson's separate product policy does not retain.",
    "apache-iceberg-python":"The Makefile unit target and original Vic benchmark/notebook exclusions define this folder scope; default pytest basenames are used without executing marker collection.",
    "apache-burr":"The ordinary Python CI root and its two explicit ignores define this folder scope; unlike Wilson raw discovery it does not add validate_examples.py. This CI contains some mixed integration/E2E and example-related tests, not a guaranteed pure-unit suite.",
    "apache-superset":"The broader Python roots after these exclusions reproduce the explicit unit/CLI filename-selection set. Only the three Python basename patterns are used; the exceptional path-selector helper is not added."
  };
  function independentText(view) {
    const entry=view.independentRunner, original=view.originalRunner;
    const actual=entry?.counts, scope=entry?.scope;
    if (!actual || !Array.isArray(scope?.folders) || !Array.isArray(scope.patterns) || !Array.isArray(scope.exclusions) ||
        [actual.folderFiles,actual.pythonKept,actual.detectedTests,actual.nonPython,actual.excludedPython,actual.nonTestName].some(n=>counts(n)===null) ||
        actual.nonPython+actual.excludedPython+actual.pythonKept!==actual.folderFiles ||
        actual.nonTestName+actual.detectedTests!==actual.pythonKept) return "";
    const corroborates=original?.sha===view.pin && Object.keys(actual).every(key=>actual[key]===original.counts?.[key]);
    const provenance=corroborates?"The same-pin replay corroborates the original Vic CSV counts.":original?.sha && original.sha!==view.pin?`The original Vic CSV on ${original.sha} remains historical and is not substituted here.`:"This is a separately measured pinned runner replay, not original Vic CSV data.";
    const exclusions=scope.exclusions.map(rule=>`${rule.path} (${replayExclusionReasons[rule.reason] || rule.reason})`).join("; ") || "none";
    return `${view.repo}: ${list(scope.folders)}; filename patterns ${list(scope.patterns)}. ${replayContext[view.repo] || ""} Exclusions: ${exclusions}. ${number(actual.folderFiles)} all-type folder files, of which ${number(actual.pythonKept)} Python were retained and ${number(actual.detectedTests)} filenames matched. ${provenance}`;
  }
  function report(data,dataset,rows,mode) {
    if (!dataset || !Array.isArray(rows)) return "";
    const seen=new Set();
    const views=rows.map(row=>describe(data,dataset,row,mode)).filter(view=>view && !seen.has(view.repo) && seen.add(view.repo));
    if (!views.length) return "";
    const introduction="We compared alternative scan policies at fixed Git pins. Filename patterns are basename globs restricted to the listed roots; Tree-sitter supplies independent repository-wide syntax evidence within the eligible language/scope. Thus filename roots are not the entire discovery population. We counted unique candidate paths once. Included, Automatic and Manual are independent, overlapping scans, not successive exclusions. Explicit product-test rules act after discovery and before both matching methods; they remove test candidates, not the full production/history evidence. We report the selected scan mode below. Runner references explain design decisions but do not establish runtime pytest collection or execution.";
    const entries=views.map(view=>{
      const sources=view.evidence.length?view.evidence.map(e=>e.url).join("; "):"No reviewed repository-specific source citations at this pin; only saved settings and rule provenance are reported.";
      return `${view.repo} — ${view.pin || "Git pin not recorded"}. Filename roots: ${groupsText(view.rootReasons)} Filename patterns: ${groupsText(view.patternReasons)} ${scopeText(view)} ${researchText(view)} ${view.retainedExplanation||""}\nPinned runner evidence: ${sources}`;
    });
    const replay=views.map(independentText).filter(Boolean);
    return [introduction,...entries,...(replay.length?["Independent Vic-style discovery reference (same-pin, separate denominator). This static folder and filename replay explains the runner scope only; it does not establish runtime collection, full standalone matching or commit/PR timing, and does not enter the shared Wilson pipeline.",...replay]:[])].join("\n\n");
  }
  window.RQ1_DISCOVERY_RATIONALE={describe,report};
}());
