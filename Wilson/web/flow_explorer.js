/* Interactive walkthrough of the actual static discovery rules at pinned repository files. */
(() => {
  "use strict";

  const STEPS = ["scope", "pattern", "syntax", "union", "assertions", "matching", "timing", "pr", "aggregate"];
  const MODES = ["included", "automatic", "manual", "active"];
  const MATCH_COUNTS = [
    ["single", "rq1_matched"], ["multiple", "rq1_multiple_modules"],
    ["ambiguous", "rq1_ambiguous"], ["unmatched", "rq1_unmatched"], ["review", "rq1_review_required"],
  ];
  const FILE_TIMINGS = ["Before", "Same", "After", "Mixed", "Unclear", "Unresolved"].map((key) => [key, `rq1_file_${key.toLowerCase()}`]);
  const STRICT_TIMINGS = [
    ["Before", "rq1_before"], ["Same", "rq1_same"], ["After", "rq1_after"],
    ["Unclear", "rq1_unclear"], ["HistoryUnresolved", "rq1_history_unresolved"],
  ];
  const numberFormat = new Intl.NumberFormat("en-GB");
  const state = { repo: null, sample: null, started: false, step: 0, dataset: null, mode: null };
  let snapshot = null;
  let flow = null;
  let locale = "en";

  function esc(value) {
    return String(value ?? "").replace(/[&<>"']/g, (character) => ({
      "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
    })[character]);
  }

  function t(key, values = {}) {
    const index = { en: 0, th: 1, "zh-CN": 2 }[locale] ?? 0;
    const valuesByLanguage = window.RQ1_FLOW_I18N?.[key];
    return String(valuesByLanguage?.[index] ?? valuesByLanguage?.[0] ?? key).replace(/\{(\w+)\}/g, (whole, name) => values[name] ?? whole);
  }

  function te(key, values = {}) {
    return esc(t(key, values));
  }

  function languagesLabel(languages) {
    if (!Array.isArray(languages) || !languages.length) return t("allLanguages");
    const display = { python: "Python", java: "Java", scala: "Scala", javascript: "JavaScript", typescript: "TypeScript", tsx: "TSX", cpp: "C++", go: "Go", rust: "Rust" };
    return languages.map((name) => display[name] || name).join(" + ");
  }

  function languageName(value) {
    return value ? languagesLabel([value]) : t("na");
  }

  function count(value) {
    if (typeof value === "string" && /^\d+$/.test(value.trim())) value = Number(value.trim());
    return typeof value === "number" && Number.isSafeInteger(value) && value >= 0 ? value : null;
  }

  function fmt(value) {
    const n = count(value);
    return n === null ? t("na") : numberFormat.format(n);
  }

  function sumValid(values) {
    return values.every((n) => n !== null) ? values.reduce((total, value) => total + value, 0) : null;
  }

  function ratio(value, total) {
    const n = count(value), d = count(total);
    return n !== null && d !== null && d > 0 && n <= d ? `${(100 * n / d).toFixed(1)}%` : t("na");
  }

  function repoLabel(repo) {
    if (!repo) return t("na");
    const selection = window.RQ1_ACTIVE_SELECTION?.();
    return isPlannedOnly(repo,selection) ? `${repo.name} · ${t("plannedSampleOnly")}` : repo.name;
  }

  function isPlannedOnly(repo,selection) {
    const configured = (snapshot?.configured?.repositories || []).map(value=>typeof value==="string"?value:value?.repo);
    return Boolean(selection?.dataset && configured.includes(repo.name) &&
      !(selection.dataset.rows || []).some(row=>row.repo===repo.name));
  }

  function status(value, kind = "pass") {
    if (value !== true && value !== false) return `<span class="flow-status neutral">${te("na")}</span>`;
    const labels = kind === "yes" ? ["yes", "no"] : ["passed", "failed"];
    return `<span class="flow-status ${value ? "pass" : "fail"}">${te(value ? labels[0] : labels[1])}</span>`;
  }

  function tokenList(values) {
    if (!Array.isArray(values) || !values.length) return `<small class="muted">${te("none")}</small>`;
    return `<div class="flow-token-list">${values.map((value) => `<code>${esc(value)}</code>`).join("")}</div>`;
  }

  function select(id, label, options, selected, disabled = false) {
    const entries = options.map(({ value, description }) => `<option value="${esc(value)}"${value === selected ? " selected" : ""}>${esc(description)}</option>`).join("");
    return `<label class="field" for="${esc(id)}"><span>${esc(label)}</span><select id="${esc(id)}"${disabled ? " disabled" : ""}>${entries}</select></label>`;
  }

  function info(title, value, description = "") {
    return `<article class="flow-data-card"><h4>${te(title)}</h4><div>${value}</div>${description ? `<p class="muted">${esc(description)}</p>` : ""}</article>`;
  }

  function note(key, variables, extraClass = "") {
    return `<aside class="note${extraClass ? ` ${extraClass}` : ""}"><p>${te(key, variables)}</p></aside>`;
  }

  function codeBlock(titleKey, excerpt, options = {}) {
    const title = t(titleKey);
    if (!excerpt || !Array.isArray(excerpt.lines) || !excerpt.lines.length) {
      return `<section class="flow-code-card"><h3>${esc(title)}</h3><p class="muted">${te("noCode")}</p></section>`;
    }
    const source = `${excerpt.path || ""}${excerpt.startLine ? ` · ${excerpt.startLine}` : ""}`;
    const lines = excerpt.lines.map((entry, index) => {
      const previous = excerpt.lines[index - 1];
      const gap = previous && entry.number > previous.number + 1 ? `<span class="code-line"><span class="code-number">…</span><span class="code-text">${te("omittedLines")}</span></span>` : "";
      return `${gap}<span class="code-line${entry.highlight ? " code-highlight" : ""}"><span class="code-number" aria-hidden="true">${esc(entry.number)}</span><span class="code-text">${esc(entry.text)}</span></span>`;
    }).join("");
    const content = `<p class="flow-path"><code>${esc(source)}</code></p><pre class="flow-code" aria-label="${esc(title)}"><code>${lines}</code></pre><p class="chart-note">${te("highlighted")}</p>`;
    return options.collapsible ? `<details class="flow-code-details"${options.open ? " open" : ""}><summary>${esc(title)}</summary>${content}</details>` : `<section class="flow-code-card"><h3>${esc(title)}</h3>${content}</section>`;
  }

  function sourceExcerpt(sample) {
    return codeBlock("sourceExample", sample?.excerpt);
  }

  function implementation(key, snippetKey, open = false) {
    return codeBlock(key, flow?.snippets?.[snippetKey], { collapsible: true, open });
  }

  function replayStatus(value) {
    const keys = { test_candidates: "candidate", other_parsed: "otherParsed", parse_errors: "parseError", incomplete_artifacts: "incomplete" };
    return typeof value === "string" && keys[value] ? t(keys[value]) : value || t("na");
  }

  function sourceName(value) {
    const keys = { both: "both", tree_sitter: "syntaxOnly", pattern: "patternOnly" };
    return typeof value === "string" && keys[value] ? t(keys[value]) : value || t("none");
  }

  function chooseView() {
    const selection = window.RQ1_ACTIVE_SELECTION?.();
    const repos = (Array.isArray(flow?.repos) ? flow.repos : []).filter(repo =>
      !selection?.dataset || selection.repos.includes(repo.name) || isPlannedOnly(repo,selection));
    const repo = repos.find((item) => item.name === state.repo) || repos.find((item) => item.samples?.length && item.name === "apache-iceberg-python") || repos.find((item) => item.samples?.length) || repos[0];
    if (!repo) return { repos, repo: null, sample: null };
    const changedRepo = state.repo !== repo.name;
    state.repo = repo.name;
    const samples = Array.isArray(repo.samples) ? repo.samples : [];
    const sample = !changedRepo && samples.find((item) => item.path === state.sample)
      || samples.find((item) => item.languageAllowed === true && item.fileStatus === "test_candidates")
      || samples[0] || null;
    state.sample = sample?.path ?? null;
    return { repos, repo, sample };
  }

  function renderToolbar(view) {
    const repoOptions = view.repos.map((repo) => ({ value: repo.name, description: repoLabel(repo) }));
    const samples = (view.repo?.samples || []).map((sample) => ({
      value: sample.path,
      description: `${sample.path} · ${languageName(sample.language)}${sample.languageAllowed === false ? ` · ${t("notSelected")}` : ""}`,
    }));
    return `<div class="flow-toolbar">${select("flow-repository", t("repository"), repoOptions, state.repo, !repoOptions.length)}${select("flow-sample", t("sample"), samples, state.sample, !samples.length)}<div class="flow-toolbar-action"><button type="button" class="button button-primary primary-button" id="flow-start"${!view.sample ? " disabled" : ""}>${te(state.started ? "restart" : "start")}</button></div></div>`;
  }

  function stepRail() {
    return `<ol class="flow-step-list">${STEPS.map((step, index) => `<li><button type="button" class="flow-step-btn${state.started && index < state.step ? " is-complete" : ""}" data-flow-step="${esc(step)}"${state.started && index === state.step ? ' aria-current="step"' : ""}><span class="flow-step-number">${String(index + 1).padStart(2, "0")}</span><span><strong>${te(`stage${index + 1}`)}</strong><small>${te(`stage${index + 1}Short`)}</small></span></button></li>`).join("")}</ol>`;
  }

  function scopeStage(view) {
    const { repo, sample } = view;
    const allowed = sample.languageAllowed;
    const breeze = repo.name === "apache-airflow" ? note("breezeAutomatic") + (flow?.snippets?.breeze ? implementation("breezeCode", "breeze") : "") : "";
    const runner=note("runnerAutomaticV3")+(flow?.snippets?.runner?implementation("runnerCode","runner"):"");
    return `<p>${te("stage1Desc")}</p><div class="flow-detail-grid">${info("repository", `<strong>${esc(repo.name)}</strong>`)}${info("pinned", `<code>${esc(repo.pin || t("na"))}</code>`)}${info("configured", `<strong>${esc(languagesLabel(flow.configuredLanguages))}</strong>`)}${info("languageGate", `${status(allowed)} <strong>${esc(languageName(sample.language))}</strong>`, t(allowed === false ? "excludedDesc" : allowed === true ? "allowedDesc" : "languageUnknown"))}</div><div class="flow-detail-grid">${info("patternSettings", tokenList(repo.patterns))}${info("roots", tokenList(repo.testFolders))}</div>${breeze}${runner}${note("researchScopeReplay")}${note("noExclusionsReplay")}${implementation("sourceCode", "language", true)}`;
  }

  function patternStage(view) {
    const { repo, sample } = view;
    const basename = sample.path.split("/").at(-1);
    return `<p>${te("patternDesc")}</p><p class="flow-path"><code>${esc(sample.path)}</code></p><div class="flow-detail-grid">${info("basename", `<code>${esc(basename)}</code>`)}${info("languageGate", status(sample.languageAllowed))}${info("patternSettings", tokenList(repo.patterns))}${info("matchedPatterns", `${status(Array.isArray(sample.matchedPatterns) ? sample.matchedPatterns.length > 0 : null)}${tokenList(sample.matchedPatterns)}`)}${info("roots", tokenList(repo.testFolders))}${info("matchedFolders", `${status(Array.isArray(sample.matchedFolders) ? sample.matchedFolders.length > 0 : null)}${tokenList(sample.matchedFolders)}`)}${info("patternSignal", status(sample.patternMatchWithoutLanguage))}${info("patternOutcome", status(sample.patternMatch))}</div>${sample.languageAllowed === false ? note("excludedDesc") : ""}${implementation("sourceCode", "pattern", true)}`;
  }

  function syntaxStage(view) {
    const { sample } = view;
    const context = sample.context || {};
    const parse = sample.parseError ? `<pre class="flow-error">${esc(sample.parseError)}</pre>` : `<span class="flow-status neutral">${te(sample.grammarSupported === false ? "noGrammar" : sample.available === false ? "na" : "parseOk")}</span>`;
    return `<p>${te("syntaxDesc")}</p><div class="flow-detail-grid">${info("grammarSupported", status(sample.grammarSupported, "yes"))}${info("syntaxContext", status(context.testContext, "yes"))}${info("syntaxFilename", status(context.matchedTestFilePattern, "yes"))}${info("syntaxDirs", tokenList(context.matchedTestDirs))}${info("syntaxResult", status(sample.treeSitterMatch))}${info("testFunctions", tokenList(sample.testFunctions))}${info("parseError", parse)}</div>${sample.languageAllowed === false ? note("excludedDesc") : ""}${sourceExcerpt(sample)}${implementation("syntaxContextCode", "syntaxContext")}${implementation("syntaxTestCode", "syntaxTest")}${implementation("syntaxAssertCode", "syntaxAssert")}`;
  }

  function storedScope(sample) {
    const membership = sample.context?.cachedModes || sample.scopeModes || null;
    if (!membership || !MODES.some((mode) => membership[mode])) return note("noStoredScope");
    const rows = MODES.filter((mode) => membership[mode]).map((mode) => `<tr><th scope="row">${te(mode)}</th><td>${status(membership[mode].present, "yes")}</td><td>${status(membership[mode].rq1Selected, "yes")}</td></tr>`).join("");
    return `<div class="table-scroll"><table class="data-table"><thead><tr><th scope="col">${te("scopeMode")}</th><th scope="col">${te("inventory")}</th><th scope="col">${te("selectedRq1")}</th></tr></thead><tbody>${rows}</tbody></table></div>`;
  }

  function unionStage(view) {
    const sample = view.sample;
    const source = sourceName(sample.discoverySource);
    const fileStatus = replayStatus(sample.fileStatus);
    const eligibility = sample.languageAllowed === false ? `<span class="flow-status fail">${te("notSelected")}</span>` : `<span class="flow-status ${sample.fileStatus === "test_candidates" ? "pass" : "neutral"}">${esc(fileStatus)}</span>`;
    return `<p>${te("unionDesc")}</p><div class="flow-detail-grid">${info("patternOutcome", status(sample.patternMatch))}${info("syntaxResult", status(sample.treeSitterMatch))}${info("discoverySource", `<strong>${esc(source)}</strong>`)}${info("fileStatus", `<strong>${esc(fileStatus)}</strong>`)}${info("languageGate", eligibility)}</div><p>${te("scopeDesc")}</p>${storedScope(sample)}${implementation("sourceCode", "union", true)}${implementation("scopeCode", "scope")}${note("sampleEvidenceBoundary")}`;
  }

  function assertionStage(view) {
    const sample = view.sample;
    const supported = ["python", "java", "scala", "javascript", "typescript", "tsx", "jsx"].includes(String(sample.language || "").toLowerCase());
    return `<p>${te("assertionDesc")}</p>${note("sampleEvidenceBoundary")}${!supported ? note("unsupportedMatcher") : ""}<div class="flow-detail-grid">${info("testFunctions", tokenList(sample.testFunctions))}${info("language", `<strong>${esc(languageName(sample.language))}</strong>`)}</div>${sourceExcerpt(sample)}${implementation("readAssertions", "readAssertions", true)}`;
  }

  function matchingStage() {
    const baselineSteps=[["baselineNamesTitle","baselineNamesBody"],["baselineFallbackTitle","baselineFallbackBody"],["baselineStatusTitle","baselineStatusBody"]];
    return `<p>${te("matchingDesc")}</p>${note("sampleEvidenceBoundary")}<p>${te("nameMethodBoundary")} <a href="#method-comparison">${te("methodComparisonLink")}</a></p><div class="flow-lab"><h3>${te("matchingLab")}</h3><p>${te("matchingLabDesc")}</p><div id="matching-decision-lab"></div></div>${implementation("matchCode", "matchDecision", true)}
      <section class="flow-data-card"><h3>${te("vicOriginal")}</h3><p>${te("vicOriginalInterpretation")}</p><p>${te("hybridUnionNote")}</p></section><section class="flow-data-card"><h3>${te("baselineMatchingFlow")}</h3><div class="flow-detail-grid">${baselineSteps.map(([title,body])=>info(title,`<p>${te(body)}</p>`)).join("")}</div></section>`;
  }

  function timingStage() {
    return `<p>${te("originDesc")}</p>${note("sampleEvidenceBoundary")}<div class="flow-detail-grid">${info("testCommit", '<code>T</code>')}${info("moduleCommit", '<code>M</code>')}</div><ul class="flow-rule-list">${["before", "same", "after", "unclear", "unresolved"].map((key) => `<li>${te(key)}</li>`).join("")}</ul><p>${te("timingDesc")}</p>${note("prTimingNext")}${note("vicOriginalInterpretation")}${note("hybridUnionNote")}${implementation("originCode", "origin", true)}${implementation("timingCode", "timing", true)}`;
  }

  function prStage() {
    const stages=["prEligible","prAcquire","prProof","prTrace"];
    return `<p>${te("prTimingDesc")}</p>${note("sampleEvidenceBoundary")}
      <div class="flow-detail-grid" data-flow-pr-steps>${stages.map(key=>info(key,`<p>${te(key+"Body")}</p>`)).join("")}</div>
      <section class="flow-data-card" data-flow-pr-example><h3>${te("prExampleTitle")}</h3>
        <div class="rule-flow-track"><div class="rule-flow-node"><b>S · Same</b><small>${te("prExampleMain")}</small></div>
          <span aria-hidden="true" class="rule-flow-arrow">→</span><div class="rule-flow-node"><b>A → B</b><small>${te("prExampleInside")}</small></div>
        </div><p><strong>${te("prExampleResult")}</strong></p></section>
      ${implementation("prAcquisitionCode", "prAcquisition", true)}
      ${implementation("prTimingCode", "prTiming", true)}
      ${implementation("prTraceCode", "prTrace")}
      <p><a href="#method-comparison">${te("methodComparisonLink")} →</a></p>`;
  }

  function sameLanguages(a, b) {
    const normalized = (value) => Array.isArray(value) ? [...new Set(value)].sort().join("\0") : "";
    return normalized(a) === normalized(b);
  }

  function datasetLabel(dataset) {
    const title = `${dataset.targetBasis ? t(dataset.targetBasis) : ""} · ${languagesLabel(dataset.languages)}`;
    return dataset.runId ? `${title} · ${dataset.runId}` : `${title} · ${t("legacy")}`;
  }

  function safePath(path) {
    if (typeof path !== "string" || !(path.startsWith("results/") || /^web\/data\/\d{4}_\d{2}_\d{2}_v\d+\//.test(path)) || path.includes("\\")) return null;
    const parts = path.split("/");
    if (parts.some((part) => part === ".." || part === "." || part === "" || /[\x00-\x1f]/.test(part))) return null;
    return parts.map(encodeURIComponent).join("/");
  }

  function aggregateTable(title, fields, row, denominatorKey) {
    const denominator = count(row[denominatorKey]);
    const values = fields.map((entry) => count(row[entry[1]]));
    const reconciled = denominator !== null && sumValid(values) === denominator;
    const lines = fields.map(([label, field], index) => `<tr><th scope="row">${te(label)}</th><td>${esc(fmt(values[index]))}</td><td>${esc(reconciled ? ratio(values[index], denominator) : t("na"))}</td></tr>`).join("");
    const totals = reconciled && denominator > 0 ? "100.0%" : t("na");
    return `<article class="flow-data-card"><h3>${te(title)}</h3><div class="table-scroll"><table class="data-table"><thead><tr><th scope="col">${te("status")}</th><th scope="col">${te("count")}</th><th scope="col">%</th></tr></thead><tbody>${lines}<tr class="total-row"><th scope="row">${te("total")}</th><td>${esc(fmt(denominator))}</td><td>${esc(totals)}</td></tr></tbody></table></div>${!reconciled ? `<p class="chart-note">${te("countsUnavailable")}</p>` : ""}</article>`;
  }

  function savedScopeNotice(dataset,mode) {
    if (mode!=="automatic") return "";
    if(dataset?.automaticScopePolicy==="airflow-breeze-pytest-runner-v3") return note("runnerSavedV3");
    return snapshot?.configured?.automaticScopePolicy==="airflow-breeze-pytest-runner-v3"?note("runnerHistorical"):"";
  }
  function selectedAggregate(view, selection) {
    const repo = view.repo, dataset=selection?.dataset;
    const intro = `<p>${te("aggregationDesc")}</p>${note("sharedFilterAggregate")}`;
    if (!dataset || !repo || !selection.repos.includes(repo.name)) return intro+note("noAggregate");
    const row=dataset.rows?.find(row=>row.repo===repo.name&&row.sha===repo.pin&&row.mode===selection.mode);
    if (!row) return intro+note("noAggregate");
    const p=window.RQ1_METHOD_COMPARISON;
    const methods=selection.methods.map(method=>{
      const value=method==="vic_original"?p?.originalView(row):method==="hybrid"?p?.hybridView(row,selection.basis==="snapshot"?"snapshot":dataset.targetBasis):method==="baseline"?p?.baselineView(row):selection.basis==="snapshot"?p?.snapshotView(row):p?.primaryView(row);
      const name=method==="vic_original"?t("vicOriginal"):method==="hybrid"?t(dataset.vicHybridPolicy?.schemaVersion===2?"hybridUnionName":"hybridLegacyName"):method==="baseline"?te(value?.schemaVersion===2?"baselineV2":value?.schemaVersion===1?"baselineV1":"baselineUnknown"):"Assertion · "+(selection.basis==="snapshot"?t("snapshot"):t(dataset.targetBasis));
      if (!value?.matching || !value?.timing) return `<article class="flow-data-card"><h3>${esc(name)}</h3>${note("countsUnavailable")}</article>`;
      const timing=Object.fromEntries(Object.entries(value.timing).map(([key,count])=>[key,count]));
      const label={before:"Before",same:"Same",after:"After",mixed:"Mixed",unclear:"Unclear",unresolved:"Unresolved"};
      const matchLabels={single:"single",multiple:"multiple",review:"review",ambiguous:"ambiguous",unmatched:"unmatched",linked:"nameLinked",unsupported:"nameUnsupported"};
      const pairLabels={before:"Before",same:"Same",after:"After",unclear:"Unclear",history_unresolved:"HistoryUnresolved"};
      const pairTable=(key, counts)=>counts?aggregateTable(key,Object.keys(pairLabels).map(k=>[pairLabels[k],k]),{...counts,total:value.pairTotal},"total"):
        `<article class="flow-data-card"><h3>${te(key)}</h3>${note("countsUnavailable")}</article>`;
      return `<section><h3>${esc(name)}</h3>${method==="vic_original"?note("vicOriginalInterpretation"):method==="hybrid"?note(dataset.vicHybridPolicy?.schemaVersion===2?"hybridUnionNote":"hybridInterpretation"):""}<div class="flow-detail-grid">${aggregateTable("matched",Object.keys(value.matching).map(key=>[matchLabels[key],key]),{...value.matching,total:value.total},"total")}${aggregateTable("fileTiming",Object.keys(timing).map(key=>[label[key],key]),{...timing,total:value.total},"total")}${pairTable("pairGitTiming",value.pairGit)}${pairTable("pairPrTiming",value.pairAdjusted)}</div></section>`;
    }).join("");
    return intro+`<article class="flow-data-card"><h3>${te("savedAggregate")}</h3><p class="flow-path">${esc(datasetLabel(dataset))} · ${esc(t(selection.mode))} · <code>${esc(repo.pin)}</code></p>${note("archivedSampleBoundary")}${savedScopeNotice(dataset,selection.mode)}<div class="flow-stat-grid"><article class="flow-stat"><span>${te("candidates")}</span><strong>${esc(fmt(row.test_candidates))}</strong></article><article class="flow-stat"><span>${te("selected")}</span><strong>${esc(fmt(row.rq1_selected))}</strong></article></div></article>${methods}`;
  }

  function aggregateStage(view) {
    const selection = window.RQ1_ACTIVE_SELECTION?.();
    if (selection?.dataset) return selectedAggregate(view,selection);
    const repo = view.repo;
    const eligible = (snapshot?.datasets || []).filter((dataset) => dataset.rows?.some((row) => row.repo === repo.name && row.sha === repo.pin));
    const dataset = eligible.find((item) => item.id === state.dataset) || eligible.find((item) => item.id === snapshot?.selectedId) || eligible[0];
    const methodNotice = snapshot?.configured?.baselineOnly ? `${note("baselineOnlyAggregate")}<p><a href="#method-comparison">${te("methodComparisonLink")} →</a></p>` : "";
    if (!dataset) return `<p>${te("aggregationDesc")}</p>${methodNotice}${note("noAggregate")}${implementation("aggregateCode", "aggregate", true)}`;
    state.dataset = dataset.id;
    const rows = dataset.rows.filter((row) => row.repo === repo.name && row.sha === repo.pin);
    const availableModes = MODES.filter((mode) => rows.some((row) => row.mode === mode));
    if (!availableModes.includes(state.mode)) state.mode = rows.find((row) => row.active === true)?.mode || (availableModes.includes("automatic") ? "automatic" : availableModes[0]);
    const row = rows.find((item) => item.mode === state.mode);
    const selector = `<div class="flow-toolbar">${select("flow-report", t("reportRun"), eligible.map((item) => ({ value: item.id, description: datasetLabel(item) })), state.dataset)}${select("flow-mode", t("exclusionMode"), availableModes.map((value) => ({value, description: t(value)})), state.mode)}</div>`;
    if (!row) return `<p>${te("aggregationDesc")}</p>${selector}${note("noAggregateMode")}${implementation("aggregateCode", "aggregate", true)}`;
    const matchingCohort = sameLanguages(dataset.languages, flow.configuredLanguages);
    const source = safePath(dataset.source);
    const breeze = repo.name === "apache-airflow" && state.mode === "automatic" ? note(["airflow-breeze-v1","airflow-breeze-pytest-v2","airflow-breeze-pytest-runner-v3"].includes(dataset.automaticScopePolicy) ? "breezeCurrentRun" : "breezeOlderRun") : "";
    const summary = `<div class="flow-stat-grid"><article class="flow-stat"><span>${te("candidates")}</span><strong>${esc(fmt(row.test_candidates))}</strong></article><article class="flow-stat"><span>${te("selected")}</span><strong>${esc(fmt(row.rq1_selected))}</strong></article><article class="flow-stat"><span>${te("strict")}</span><strong>${esc(fmt(row.rq1_matched))}</strong></article></div>`;
    return `<p>${te("aggregationDesc")}</p>${methodNotice}${selector}<article class="flow-data-card"><h3>${te("savedAggregate")}</h3><p class="flow-path"><strong>${esc(datasetLabel(dataset))}</strong> · <code>${esc(repo.pin)}</code></p>${note("archivedSampleBoundary")}${matchingCohort ? note("aggregateSameCohort") : note("differentCohort", { languages: languagesLabel(dataset.languages), configured: languagesLabel(flow.configuredLanguages) })}${breeze}${savedScopeNotice(dataset,state.mode)}${summary}${source ? `<p class="source-links"><a href="${esc(source)}" target="_blank" rel="noopener">${te("sourceCsv")}</a></p>` : ""}</article><div class="flow-detail-grid">${aggregateTable("matched", MATCH_COUNTS, row, "rq1_selected")}${aggregateTable("fileTiming", FILE_TIMINGS, row, "rq1_selected")}${aggregateTable("strict", STRICT_TIMINGS, row, "rq1_matched")}</div>${implementation("aggregateCode", "aggregate", true)}`;
  }

  const STAGE_RENDERERS = [scopeStage, patternStage, syntaxStage, unionStage, assertionStage, matchingStage, timingStage, prStage, aggregateStage];

  function stageInfo(view) {
    if (!view.sample) return `<div class="flow-empty"><h3>${te("noSamples")}</h3>${view.repo?.error ? `<p>${esc(view.repo.error)}</p>` : ""}</div>`;
    if (!state.started) return `<div class="flow-empty"><h3>${te("chooseAndStart")}</h3><p>${te("introReplay")}</p><p>${te("introLater")}</p><button type="button" class="button button-primary primary-button" data-flow-action="start">${te("start")}</button></div>`;
    const sourceKind = state.step < 4 ? "replay" : STEPS[state.step] === "aggregate" ? "aggregate" : "method";
    const title = t(`stage${state.step + 1}`);
    const previous = `<button type="button" class="button button-secondary secondary-button" data-flow-action="previous"${state.step === 0 ? " disabled" : ""}>← ${te("previous")}</button>`;
    const next = state.step === STEPS.length - 1 ? `<button type="button" class="button button-primary primary-button" data-flow-action="finish">${te("finish")}</button>` : `<button type="button" class="button button-primary primary-button" data-flow-action="next">${te("next")} →</button>`;
    return `<section class="flow-stage" id="flow-stage" aria-live="polite"><div class="flow-stage-header"><div><span class="eyebrow">${te("progress", {step: state.step + 1, total: STEPS.length})}</span><h2 id="flow-active-title" tabindex="-1">${esc(title)}</h2></div><span class="badge">${te(sourceKind)}</span></div>${STAGE_RENDERERS[state.step](view)}<div class="flow-pager">${previous}${next}</div></section>`;
  }

  function bind(root) {
    function selectChange(id, change) {
      const element = root.querySelector(`#${id}`);
      if (!element) return;
      element.addEventListener("change", (event) => {
        change(event.target.value);
        render();
        document.getElementById(id)?.focus({preventScroll: true});
      });
    }
    const reset = () => { state.started = false; state.step = 0; state.dataset = null; state.mode = null; };
    selectChange("flow-repository", (value) => { state.repo = value; state.sample = null; reset(); });
    selectChange("flow-sample", (value) => { state.sample = value; reset(); });
    selectChange("flow-report", (value) => { state.dataset = value; state.mode = null; });
    selectChange("flow-mode", (value) => { state.mode = value; });
    function navigate(step) {
      state.started = true;
      state.step = step;
      render();
      document.getElementById("flow-active-title")?.focus({preventScroll: true});
      document.getElementById("flow-stage")?.scrollIntoView({ behavior: "smooth", block: "start" });
    }
    root.querySelector("#flow-start")?.addEventListener("click", () => navigate(0));
    root.querySelectorAll("[data-flow-step]").forEach((button) => button.addEventListener("click", () => {
      const step = STEPS.indexOf(button.dataset.flowStep);
      if (step >= 0) navigate(step);
    }));
    const actions = { start: () => navigate(0), previous: () => navigate(Math.max(0, state.step - 1)), next: () => navigate(Math.min(STEPS.length - 1, state.step + 1)), finish: () => navigate(0) };
    root.querySelectorAll("[data-flow-action]").forEach((button) => button.addEventListener("click", () => actions[button.dataset.flowAction]?.()));
  }

  function render() {
    const root = document.getElementById("flow-explorer-content");
    if (!root) return;
    const view = chooseView();
    if (!view.repo) {
      root.innerHTML = `<div class="flow-empty"><h3>${te("unavailable")}</h3><p>${te("unavailableDesc")}</p></div>`;
      return;
    }
    root.innerHTML = `<div class="flow-explorer"><header class="flow-header"><h2>${te("title")}</h2><p>${te("intro")}</p></header>${renderToolbar(view)}${view.sample ? `<p class="flow-path"><code>${esc(view.sample.path)}</code> · ${status(view.sample.languageAllowed)} ${esc(languageName(view.sample.language))}</p>` : ""}<div class="flow-grid">${stepRail()}<div class="flow-main">${stageInfo(view)}</div></div></div>`;
    bind(root);
    // On narrow screens the step rail scrolls horizontally; keep the current
    // step visible without moving the document's vertical scroll position.
    const rail = root.querySelector(".flow-step-list");
    const active = rail?.querySelector('[aria-current="step"]');
    if (active && rail.scrollWidth > rail.clientWidth) {
      const left = active.getBoundingClientRect().left - rail.getBoundingClientRect().left;
      rail.scrollLeft += left - (rail.clientWidth - active.clientWidth) / 2;
    }
    if (state.started && STEPS[state.step] === "matching" && view.sample && typeof window.renderMatchingDecision === "function") window.renderMatchingDecision(locale);
  }

  window.renderRQ1Flow = function renderRQ1Flow(data, flowData, language = "en") {
    snapshot = data || null;
    flow = flowData || null;
    locale = ["en", "th", "zh-CN"].includes(language) ? language : "en";
    render();
  };

  window.setRQ1FlowStep = function setRQ1FlowStep(id) {
    const index = typeof id === "number" ? id : STEPS.indexOf(id);
    if (Number.isInteger(index) && index >= 0 && index < STEPS.length) {
      state.step = index;
      state.started = true;
      render();
    }
  };
})();
