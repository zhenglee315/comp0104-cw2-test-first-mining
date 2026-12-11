/* Render the research dashboard from the immutable run archive adapter. */
(() => {
  "use strict";

  const MODES = {
    included: "No scan exclusions",
    automatic: "Automatic unit scope",
    manual: "Manual folder scope",
    active: "Active custom scope",
  };
  const MATCHING = [
    { key: "rq1_matched", label: "Single", color: "#9ac9b9" },
    { key: "rq1_multiple_modules", label: "Multiple", color: "#adc5e7" },
    { key: "rq1_ambiguous", label: "Ambiguous", color: "#f0d4a0" },
    { key: "rq1_unmatched", label: "Unmatched", color: "#bacbd5" },
    { key: "rq1_review_required", label: "Review required", color: "#dfbfd4" },
  ];
  const TIMING_LABELS = [
    { slug: "before", label: "Before", short: "Before", color: "#98c9b4" },
    { slug: "same", label: "Same", short: "Same", color: "#aac8e8" },
    { slug: "after", label: "After", short: "After", color: "#eed0a3" },
    { slug: "mixed", label: "Mixed", short: "Mixed", color: "#cfc1ed" },
    { slug: "unclear", label: "Unclear", short: "Unclear", color: "#bfcbd7" },
    { slug: "unresolved", label: "Unresolved", short: "Unresolved", color: "#e2e7ec" },
  ];
  const FILE_TIMING = TIMING_LABELS.map((item) => ({ ...item, key: `rq1_file_${item.slug}` }));
  const SINGLE_TIMING = TIMING_LABELS.filter((item) => item.slug !== "mixed").map((item) => ({
    ...item,
    key: item.slug === "unresolved" ? "rq1_history_unresolved" : `rq1_${item.slug}`,
    label: item.slug === "unresolved" ? "History unresolved" : item.label,
  }));
  const PAIR_TIMING = SINGLE_TIMING.map((item) => ({
    ...item,
    key: item.slug === "unresolved" ? "rq1_pair_history_unresolved" : `rq1_pair_${item.slug}`,
  }));
  const FIGURES = [
    {
      id: "languages", number: "0", title: "Repository language composition",
      report: "Figure 0 reports the full tracked regular-file composition of each pinned repository independently of the discovery language filter. It separately identifies and counts selected-language files before test-scope exclusions; hatching marks that subset.",
    },
    {
      id: "files", number: "1", title: "Test file discovery",
      report: "Figure 1 summarises the source-file population and statically discovered test candidates under the active scope, retaining parse errors and incomplete artifacts as explicit categories.",
    },
    {
      id: "exclusions", number: "2", title: "Scan exclusions",
      report: "Figure 2 compares source-file retention across the no-exclusion, configuration-derived (folder/file) and manually specified (folder) scan scopes.",
    },
    {
      id: "test_exclusions", number: "3", title: "Test discovery by scope",
      report: "Figure 3 presents the detected test-file population by exclusion mode and, where recorded, the overlap between the two discovery detectors.",
    },
    {
      id: "rq1_matching", number: "4", title: "Matching outcomes",
      report: "Figure 4 partitions the selected test files into five mutually exclusive matching outcomes, allowing coverage and uncertainty to be assessed alongside verified relationships.",
    },
    {
      id: "rq1_timing", number: "5", title: "Git timing by matching status",
      report: "Figure 5 decomposes each matching outcome into file-level Git timing categories, preserving incomplete and uncertain observations in the denominator.",
    },
    {
      id: "baseline_matching", number: "6", title: "Vic Baseline matching outcomes", optional: true,
      report: "Figure 6 partitions the pinned-snapshot cohort into Single (heuristic) (original Linked), Ambiguous, Unmatched and Unsupported. Baseline chooses at most one proposed module per test file, so Multiple targets is not applicable, not a measured zero. A heuristic link is not assertion verification.",
    },
    {
      id: "baseline_timing", number: "7", title: "Vic Baseline Git timing", optional: true,
      report: "Figure 7 compares Git introductions under the pinned-snapshot Vic Baseline, preserving unlinked files and unresolved history as Unresolved. Each bar uses all selected files as its denominator.",
    },
    {
      id: "pair_git_timing", number: "8", title: "Git-level test–module pair timing", optional: true,
      report: "Figure 8 compares the original Git introduction order of every recorded test–module pair. Assertion-verified pairs and Vic Baseline heuristic links have separate denominators, including unresolved histories.",
    },
    {
      id: "pair_pr_adjusted_timing", number: "9", title: "PR-adjusted test–module pair timing", optional: true,
      report: "Figure 9 uses the same measured pairs as Figure 8. Only verified within-PR Before or After evidence moves a Git-level Same pair; unknown, unclear or unavailable PR evidence retains Same. No change to the original Git outcome is implied.",
    },
    {id:"vic_original_matching",number:"10",title:"Vic Original matching",optional:true,report:"Standalone Vic filename/name-code outcomes on its own selected test-file cohort; no Wilson scope denominator."},
    {id:"vic_original_timing",number:"11",title:"Vic Original Git timing",optional:true,report:"Vic earliest-add, rename/readd and ancestry timing on its own heuristic links; unlinked and missing histories remain Unresolved."},
  ];
  const INTEGER_KEYS = [...new Set([
    "rq1_selected", "rq1_known_origins", "rq1_unsupported_language", "rq1_git_evidence_files",
    "rq1_git_incomplete_files", ...MATCHING.map((item) => item.key),
    ...FILE_TIMING.map((item) => item.key), ...SINGLE_TIMING.map((item) => item.key),
    ...PAIR_TIMING.map((item) => item.key),
  ])];
  const NUMBER_FORMAT = new Intl.NumberFormat("en-GB");
  const state = { datasetId: null, mode: null, repo: "*", basis: "primary", pinned: false, defaultId: null, partialId: null, partialDefaultId: null };
  let currentData = null;
  let locale = "en";
  const previewCharts = new Map();

  function t(key, values = {}, language = locale) {
    const index = { en: 0, th: 1, "zh-CN": 2 }[language] ?? 0;
    const translation = window.RQ1_RESULTS_I18N?.[key];
    return String(translation?.[index] ?? translation?.[0] ?? key).replace(/\{(\w+)\}/g, (whole, name) => values[name] ?? whole);
  }

  function te(key, values = {}) {
    return esc(t(key, values));
  }

  function esc(value) {
    return String(value ?? "").replace(/[&<>"']/g, (character) => ({
      "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
    })[character]);
  }

  function count(value) {
    if (typeof value === "string" && /^\d+$/.test(value.trim())) value = Number(value.trim());
    return typeof value === "number" && Number.isSafeInteger(value) && value >= 0 ? value : null;
  }

  function sumValues(values) {
    if (!values.length || values.some((value) => value === null)) return null;
    const result = values.reduce((total, value) => total + value, 0);
    return count(result);
  }

  function fmt(value) {
    return value === null || value === undefined ? "N/A" : NUMBER_FORMAT.format(value);
  }

  function percent(numerator, denominator) {
    if (numerator === null || denominator === null || denominator <= 0 || numerator > denominator) return "N/A";
    const value = 100 * numerator / denominator;
    return value > 0 && value < 0.05 ? "<0.1%" : `${value.toFixed(1)}%`;
  }

  function numberWithShare(value, total) {
    if (value === null || value === undefined) return "N/A";
    return `${fmt(value)} (${percent(value, total)})`;
  }

  function sumCounts(rows, key) {
    return sumValues(rows.map((row) => count(row?.[key])));
  }

  function languageLabel(languages, language = locale) {
    if (!Array.isArray(languages) || !languages.length) return t("allLanguages", {}, language);
    const names = { python: "Python", java: "Java", scala: "Scala", javascript: "JavaScript", typescript: "TypeScript", cpp: "C++", go: "Go", rust: "Rust" };
    return languages.map((name) => names[name] || name).join(" + ");
  }

  function basisLabel(value, language = locale) {
    return value === "origin" || value === "snapshot" ? t(value, {}, language) : value || t("unknownBasis", {}, language);
  }

  function modeLabel(value, language = locale) {
    return MODES[value] ? t(value, {}, language) : value;
  }

  function datasetTitle(dataset) {
    const title = `${dataset.status === "baseline-complete" ? t("baselineOnlyComplete") + " · " + basisLabel("snapshot") : basisLabel(dataset.targetBasis)} · ${languageLabel(dataset.languages)}`;
    if (dataset.runId) return `${title} · ${dataset.runId}`;
    return `${title} · ${t("legacy")}`;
  }

  function dateLabel(value) {
    if (!value) return t("dateUnavailable");
    const date = new Date(value);
    if (Number.isNaN(date.getTime())) return t("dateUnavailable");
    return `${date.toISOString().slice(0, 16).replace("T", " ")} UTC`;
  }

  function artifactUrl(value) {
    if (typeof value !== "string" || !(value.startsWith("results/") || /^web\/data\/\d{4}_\d{2}_\d{2}_v\d+\//.test(value) || value === "web/data/legacy_census.json") || value.includes("\\")) return null;
    const parts = value.split("/");
    if (parts.some((part) => part === ".." || part === "." || part === "" || /[\x00-\x1f]/.test(part))) return null;
    return parts.map(encodeURIComponent).join("/");
  }

  function link(path, label, className = "") {
    const url = artifactUrl(path);
    return url ? `<a class="${esc(className)}" href="${esc(url)}" target="_blank" rel="noopener">${esc(label)}</a>` : esc(label);
  }

  function downloadLink(path, label) {
    const url = artifactUrl(path);
    return url ? `<a class="button button-secondary figure-download" href="${esc(url)}" download>${esc(label)}</a>` : "";
  }

  // CSV is the downloadable original research artifact. The offline adapter
  // embeds the exact validated file bytes, not a reconstruction from JSON rows.
  function summaryCsvName(dataset) {
    const run = String(dataset?.runId || dataset?.id || "").replace(/[^a-zA-Z0-9_-]/g, "_");
    return run ? `${run}_summary.csv` : "summary.csv";
  }

  function csvEnvelope(dataset) {
    const csv = dataset?.summaryCsv;
    return csv?.encoding === "base64" && typeof csv.content === "string" && Number.isSafeInteger(csv.size) && csv.size > 0 ? csv : null;
  }

  function summaryCsvButton(dataset, label, className = "button button-secondary") {
    const key = dataset?.id || dataset?.runId;
    if (key && csvEnvelope(dataset)) return `<button type="button" class="${esc(className)}" data-summary-csv="${esc(key)}">${esc(label)}</button>`;
    // Compatibility with an older adapter: offer the saved CSV path only.
    const source = dataset?.source;
    const url = typeof source === "string" && source.endsWith(".csv") ? artifactUrl(source) : null;
    return url ? `<a class="${esc(className)}" href="${esc(url)}" download="${esc(summaryCsvName(dataset))}">${esc(label)}</a>` : "";
  }

  function downloadSummaryCsv(dataset) {
    const csv = csvEnvelope(dataset);
    if (!csv) return;
    let bytes;
    try { bytes = Uint8Array.from(atob(csv.content), character => character.charCodeAt(0)); }
    catch (_) { return; }
    if (bytes.byteLength !== csv.size) return;
    const href = URL.createObjectURL(new Blob([bytes], {type:"text/csv;charset=utf-8"}));
    const anchor = document.createElement("a");
    anchor.href = href;
    anchor.download = summaryCsvName(dataset);
    document.body.append(anchor);
    anchor.click();
    anchor.remove();
    setTimeout(() => URL.revokeObjectURL(href), 1000);
  }

  function bindSummaryCsv(root, datasets) {
    if (!root) return;
    for (const button of root.querySelectorAll("[data-summary-csv]")) {
      const dataset = datasets.find(run => (run.id || run.runId) === button.dataset.summaryCsv);
      if (!dataset || button.dataset.summaryCsvBound === "true") continue;
      button.dataset.summaryCsvBound = "true";
      button.addEventListener("click", () => downloadSummaryCsv(dataset));
    }
  }

  window.RQ1_SUMMARY_CSV = Object.freeze({button: summaryCsvButton, bind: bindSummaryCsv});

  function rowsFor(dataset, mode, repo) {
    return (dataset?.rows || []).filter((row) => row.mode === mode && (repo === "*" || row.repo === repo));
  }

  function baselineAvailable(rows) {
    return rows.length > 0 && rows.every((row) => row.rq1_snapshot_baseline && count(row.rq1_snapshot_baseline.rq1_selected) !== null);
  }

  function measuredRows(rows, basis) {
    return basis === "baseline" ? rows.map((row) => row.rq1_snapshot_baseline || {}) : rows;
  }

  function aggregate(rows, basis) {
    const measured = measuredRows(rows, basis);
    const summary = Object.fromEntries(INTEGER_KEYS.map((key) => [key, sumCounts(measured, key)]));
    for (const key of ["total", "test_candidates", "excluded_files", "rq1_scope_excluded_files", "parse_errors", "incomplete_artifacts", "other_parsed", "tree_sitter_only", "pattern_only", "both_detectors"]) {
      summary[key] = sumCounts(rows, key);
    }
    summary.definite = sumValues([summary.rq1_file_before, summary.rq1_file_same, summary.rq1_file_after]);
    summary.singleDefinite = sumValues([summary.rq1_before, summary.rq1_same, summary.rq1_after]);
    summary.pairs = sumValues(PAIR_TIMING.map((item) => summary[item.key]));
    return summary;
  }

  function breakdown(summary, categories, total) {
    const values = categories.map((item) => summary[item.key]);
    return { values, total, valid: total !== null && sumValues(values) === total };
  }

  function renderSummaryTable(headers, rows, caption, options = {}) {
    const header = headers.map((item) => `<th scope="col"${item.title ? ` title="${esc(item.title)}"` : ""}>${esc(item.label || item)}</th>`).join("");
    const body = rows.map((row, index) => {
      const total = options.total && index === rows.length - 1;
      return `<tr${total ? ' class="total-row"' : ""}><th scope="row">${esc(row[0])}</th>${row.slice(1).map((value) => `<td>${esc(value)}</td>`).join("")}</tr>`;
    }).join("");
    return `<div class="table-scroll"><table class="data-table"><caption>${esc(caption)}</caption><thead><tr>${header}</tr></thead><tbody>${body}</tbody></table></div>`;
  }

  function reportBlock(title, content, id) {
    return `<article class="report-block"><div class="title-row"><h3>${esc(title)}</h3><button type="button" class="copy-report" data-copy="${esc(id)}" aria-label="${te("copyAria", { title })}">${te("copy")}</button></div><p class="report-text" id="${esc(id)}" lang="en">${esc(content)}</p></article>`;
  }

  function metricCard(label, value, detail, accent = "") {
    return `<article class="metric-card${accent ? ` metric-${esc(accent)}` : ""}"><span class="metric-label">${esc(label)}</span><strong class="metric-value">${esc(value)}</strong><span class="metric-detail">${esc(detail)}</span></article>`;
  }

  function selectField(id, label, options, value) {
    const optionsHtml = options.map((option) => `<option value="${esc(option.value)}"${option.value === value ? " selected" : ""}>${esc(option.label)}</option>`).join("");
    return `<label class="field" for="${esc(id)}"><span>${esc(label)}</span><select id="${esc(id)}">${optionsHtml}</select></label>`;
  }

  function chartLegend(categories, group) {
    return `<div class="chart-legend">${categories.map((item, index) => `<div class="legend-item"><span class="legend-swatch" style="background-color:${item.color}" aria-hidden="true"></span><span>${te(item.label)}</span><strong>${esc(group.valid ? numberWithShare(group.values[index], group.total) : fmt(group.values[index]))}</strong></div>`).join("")}</div>`;
  }

  function chartBar(label, categories, group) {
    if (!group.valid) return `<div class="chart-row"><span class="chart-row-label">${esc(label)}</span><span class="muted">${te("invalidCounts")}</span><span class="chart-row-value">${esc(fmt(group.total))}</span></div>`;
    const descriptions = categories.map((item, index) => `${t(item.label)}: ${fmt(group.values[index])} (${percent(group.values[index], group.total)})`);
    const segments = group.total > 0 ? categories.map((item, index) => {
      const value = group.values[index];
      const width = 100 * value / group.total;
      const emphasis = item.key === "rq1_matched" || item.slug === "before";
      return value > 0 ? `<span class="stacked-segment${emphasis ? " rq1-emphasis-stripes progress-bar-striped progress-bar-animated" : ""}" title="${esc(descriptions[index])}" style="background-color:${item.color};flex:0 0 ${width.toFixed(8)}%;width:${width.toFixed(8)}%"></span>` : "";
    }).join("") : "";
    return `<div class="chart-row"><span class="chart-row-label">${esc(label)}</span><div class="stacked-bar${group.total === 0 ? " empty-bar" : ""}" role="img" aria-label="${esc(group.total ? descriptions.join(" · ") : t("noObservations"))}">${segments}</div><span class="chart-row-value">${esc(fmt(group.total))}</span></div>`;
  }

  function chartCard(title, subtitle, rows, basis, categories, denominatorKey, summary, provenance = "") {
    const totals = breakdown(summary, categories, summary[denominatorKey]);
    const chartRows = rows.map((row) => {
      const individual = aggregate([row], basis);
      return chartBar(row.repo, categories, breakdown(individual, categories, individual[denominatorKey]));
    });
    if (rows.length > 1 || !rows.length) chartRows.push(chartBar(t("total"), categories, totals));
    const note = t(totals.total === 0 ? "chartZero" : !totals.valid ? "chartInvalid" : "chartDenom");
    return `<article class="chart-card"><h3>${esc(title)}</h3><p class="section-subtitle">${esc(subtitle)}</p>${provenance}<div class="chart-bars">${chartRows.join("")}</div>${chartLegend(categories, totals)}<p class="chart-note">${esc(note)}</p></article>`;
  }

  function activeMode(dataset) {
    const active = [...new Set((dataset.rows || []).filter((row) => row.active === true).map((row) => row.mode))];
    const modes = [...new Set((dataset.rows || []).map((row) => row.mode))];
    if (active.length === 1) return active[0];
    return modes.includes("automatic") ? "automatic" : modes[0] || null;
  }

  function orderedModes(dataset) {
    const modes = [...new Set((dataset.rows || []).map((row) => row.mode))];
    const order = Object.keys(MODES);
    return modes.sort((a, b) => (order.indexOf(a) < 0 ? 99 : order.indexOf(a)) - (order.indexOf(b) < 0 ? 99 : order.indexOf(b)));
  }

  function prepareView(data) {
    const datasets = (data?.datasets || []).filter((dataset) => Array.isArray(dataset.rows) && dataset.rows.length);
    if (!datasets.length) return null;
    const selected = datasets.find((dataset) => dataset.id === state.datasetId) || datasets.find((dataset) => dataset.id === data.selectedId) || datasets[0];
    state.datasetId = selected.id;
    const modes = orderedModes(selected);
    if (!modes.includes(state.mode)) state.mode = activeMode(selected);
    const repoNames = [...new Set(rowsFor(selected, state.mode, "*").map((row) => row.repo))].sort();
    if (state.repo !== "*" && !repoNames.includes(state.repo)) state.repo = "*";
    const rows = rowsFor(selected, state.mode, state.repo).sort((a, b) => a.repo.localeCompare(b.repo));
    const hasBaseline = selected.targetBasis === "origin" && baselineAvailable(rows);
    if (!hasBaseline) state.basis = "primary";
    const basis = state.basis === "baseline" ? "snapshot" : selected.targetBasis;
    return { data, datasets, dataset: selected, modes, repoNames, rows, hasBaseline, basis, summary: aggregate(rows, state.basis) };
  }

  function renderBanner(view, data) {
    const configured = data?.configured || {};
    const pending = configured.ready !== true;
    const configuredText = `${basisLabel(configured.targetBasis)} · ${languageLabel(configured.languages)}`;
    const baselineOnly = configured.baselineOnly === true;
    const methodReady = configured.methodReady === true;
    const configBadge = `<span class="badge status-badge ${(baselineOnly ? !methodReady : pending) ? "warning" : "ready"}">${te(baselineOnly ? methodReady ? "baselineOnlyComplete" : "baselineOnlyPending" : pending ? "pendingCsv" : "configuredAvailable")}</span>`;
    const selected = view?.dataset;
    const refreshed = data?.generatedAt ? `<span class="muted">${te("refreshed", {date: dateLabel(data.generatedAt)})}</span>` : "";
    const source = selected ? `<div class="data-banner-run"><span class="badge">${te(baselineOnly ? "assertionFallback" : "showingResults")}</span><strong>${esc(datasetTitle(selected))}</strong><span>${esc(dateLabel(selected.modifiedAt))}</span>${summaryCsvButton(selected, t("downloadOriginalCsv"))}</div>` : `<p class="muted">${te(baselineOnly ? "noAssertionSummary" : "noSummary")}</p>`;
    const status = !data ? te("awaitingData") : baselineOnly ? `${te(methodReady ? "baselineOnlyReadyStatus" : "baselineOnlyPendingStatus")} <a href="#method-comparison">${te("methodComparisonLink")} →</a>` : te(pending ? "pendingStatus" : "configuredStatus", { configuration: configuredText });
    const baselineRun = baselineOnly && methodReady && (data.partialRuns || []).find(run => run.id === configured.methodRunId);
    const baselineDownload = baselineRun ? `<div class="data-banner-run"><strong>${esc(datasetTitle(baselineRun))}</strong>${summaryCsvButton(baselineRun,t("downloadOriginalCsv"))}</div>` : "";
    const expected = data && (baselineOnly ? !methodReady : pending) && configured.expectedSummary ? `<br><code>${esc(configured.expectedSummary)}</code>` : "";
    const partial = data?.latestRunId && data.latestRunComplete === false && !data.latestRunCompletedMethods?.length ? `<p class="muted"><span class="badge badge-warning">${te("partialRun")}</span> ${te("latestPartialNotice", {runId:data.latestRunId})} <a href="#figures">${te("seeFigures")} →</a></p>` : "";
    const latestBaseline = !baselineOnly && data?.latestRunId && data.latestRunCompletedMethods?.includes("baseline") &&
      !data.latestRunCompletedMethods.includes("assertion")
      ? `<p class="muted">${te("latestBaselineOnlyNotice",{runId:data.latestRunId})} <a href="#method-comparison">${te("methodComparisonLink")} →</a></p>` : "";
    return `<div class="data-banner-config">${configBadge}<div><p>${status}${expected}</p>${baselineDownload}${refreshed}${partial}${latestBaseline}</div></div>${source}`;
  }

  function contextText(view) {
    return `${basisLabel(view.basis)} · ${modeLabel(state.mode)} · ${state.repo === "*" ? t("repoCount", {count: view.rows.length}) : state.repo} · ${languageLabel(view.dataset.languages)}${view.dataset.runId ? ` · ${view.dataset.runId}` : ""}`;
  }

  function breezeNotice(view, scope = state.mode) {
    if (scope !== "automatic" || !view?.rows?.some(row => row.repo === "apache-airflow")) return "";
    return `<p class="note">${te(["airflow-breeze-v1","airflow-breeze-pytest-v2","airflow-breeze-pytest-runner-v3"].includes(view.dataset.automaticScopePolicy) ? "breezeCurrentRun" : "breezeOlderRun")}</p>`;
  }

  function renderToolbar(view) {
    const fields = [
      selectField("rq1-dataset", t("reportRun"), view.datasets.map((dataset) => ({ value: dataset.id, label: `${datasetTitle(dataset)} (${dateLabel(dataset.modifiedAt)})` })), state.datasetId),
      selectField("rq1-mode", t("exclusionMode"), view.modes.map((mode) => ({ value: mode, label: modeLabel(mode) })), state.mode),
      selectField("rq1-repo", t("repository"), [{ value: "*", label: t("allRepositories") }, ...view.repoNames.map((repo) => ({ value: repo, label: repo }))], state.repo),
      selectField("rq1-basis", t("observationBasis"), [
        { value: "primary", label: t("publishedBasis", {basis: basisLabel(view.dataset.targetBasis)}) },
        ...(view.hasBaseline ? [{ value: "baseline", label: t("comparator") }] : []),
      ], state.basis),
    ];
    const archiveCount = view.datasets.filter(dataset => dataset.archive === true).length;
    const archiveNotice = archiveCount ? te("versionedRunCount", {count: archiveCount}) : te("legacyRunNotice");
    return `<div class="run-history-strip"><div><span class="badge">${te("runHistory")}</span><strong>${archiveNotice}</strong></div><div class="run-history-actions">${state.pinned ? `<button type="button" id="rq1-latest" class="button button-secondary">${te("returnLatest")}</button>` : `<span class="badge status-badge success">${te("followingLatest")}</span>`}${summaryCsvButton(view.dataset,t("downloadOriginalCsv"))}</div></div><p class="muted">${te("originalCsvNote")}</p><div class="toolbar" aria-label="${te("resultFilters")}">${fields.join("")}</div><p class="selection-context">${esc(contextText(view))}</p>${breezeNotice(view)}`;
  }

  function renderMetrics(summary) {
    const totalsMatch = breakdown(summary, MATCHING, summary.rq1_selected);
    const totalsTiming = breakdown(summary, FILE_TIMING, summary.rq1_selected);
    return `<div class="metric-grid">${[
      metricCard(t("discoveredCandidates"), fmt(summary.test_candidates), t("sourceScanned", {count: fmt(summary.total)}), "blue"),
      metricCard(t("selected"), fmt(summary.rq1_selected), t("scopeRemoved", {count: fmt(summary.rq1_scope_excluded_files)}), "teal"),
      metricCard(t("singleMatch"), fmt(summary.rq1_matched), t("ofSelected", {percent: totalsMatch.valid ? percent(summary.rq1_matched, summary.rq1_selected) : "N/A"}), "teal"),
      metricCard(t("definiteTiming"), fmt(summary.definite), t("definiteDetail", {percent: totalsTiming.valid ? percent(summary.definite, summary.rq1_selected) : "N/A"}), "orange"),
      metricCard(t("unresolvedTiming"), fmt(summary.rq1_file_unresolved), t("ofSelected", {percent: totalsTiming.valid ? percent(summary.rq1_file_unresolved, summary.rq1_selected) : "N/A"}), "muted"),
      metricCard(t("verifiedPairs"), fmt(summary.pairs), t("pairDetail"), "purple"),
    ].join("")}</div><p class="muted">${te("fileCountsNote")}</p>`;
  }

  function renderSensitivity(view) {
    const totals = view.modes.map((mode) => {
      const rows = rowsFor(view.dataset, mode, state.repo);
      const basis = state.basis;
      if (basis === "baseline" && !baselineAvailable(rows)) return [modeLabel(mode), "N/A", "N/A", "N/A", "N/A", "N/A", "N/A"];
      const summary = aggregate(rows, basis);
      const matchOk = breakdown(summary, MATCHING, summary.rq1_selected).valid;
      const timeOk = breakdown(summary, FILE_TIMING, summary.rq1_selected).valid;
      return [modeLabel(mode), fmt(summary.excluded_files), fmt(summary.test_candidates), fmt(summary.rq1_selected), matchOk ? numberWithShare(summary.rq1_matched, summary.rq1_selected) : fmt(summary.rq1_matched), timeOk ? numberWithShare(summary.definite, summary.rq1_selected) : fmt(summary.definite), timeOk ? numberWithShare(summary.rq1_file_unresolved, summary.rq1_selected) : fmt(summary.rq1_file_unresolved)];
    });
    return `<article class="chart-card"><h3>${te("scopeSensitivity")}</h3><p class="section-subtitle">${te("scopeSensitivityDesc")}</p>${renderSummaryTable(["scope", "excludedSource", "testCandidates", "selected", "singleShare", "definiteShare", "unresolvedShare"].map((key) => t(key)), totals, t("scopeComparison"))}<p class="chart-note">${te("scopeNote")}</p></article>`;
  }

  function renderBasisComparison(view) {
    if (view.dataset.targetBasis !== "origin" || !view.hasBaseline) return "";
    const origin = aggregate(view.rows, "primary");
    const snapshot = aggregate(view.rows, "baseline");
    // The embedded snapshot result is paired with the same test-file cohort in the origin CSV.
    const aligned = view.rows.every((row) => count(row.rq1_selected) !== null && count(row.rq1_selected) === count(row.rq1_snapshot_baseline?.rq1_selected));
    if (!aligned) return `<article class="chart-card"><h3>${te("originComparison")}</h3><p class="note">${te("baselineMismatch")}</p></article>`;
    const fields = [
      ["selected", "rq1_selected"], ["Single", "rq1_matched"], ["Multiple", "rq1_multiple_modules"], ["Review required", "rq1_review_required"],
      ["fileBefore", "rq1_file_before"], ["strictBefore", "rq1_before"], ["definiteTiming", "definite"], ["fileUnresolved", "rq1_file_unresolved"], ["verifiedPairs", "pairs"], ["pairBefore", "rq1_pair_before"],
    ];
    const rows = fields.map(([label, key]) => {
      const a = origin[key], b = snapshot[key];
      const delta = a === null || b === null ? "N/A" : `${a > b ? "+" : ""}${fmt(a - b)}`;
      return [t(label), fmt(a), fmt(b), delta];
    });
    return `<article class="chart-card"><h3>${te("originComparison")}</h3><p class="section-subtitle">${te("originComparisonDesc")}</p>${renderSummaryTable(["metric", "origin", "embeddedSnapshot", "originDifference"].map((key) => t(key)), rows, t("sameCohort"))}<p class="chart-note">${te("originComparisonNote")}</p></article>`;
  }

  function renderDiscovery(view) {
    const s = view.summary;
    const parse = sumValues([s.other_parsed, s.test_candidates, s.parse_errors, s.incomplete_artifacts]);
    const detectors = sumValues([s.tree_sitter_only, s.pattern_only, s.both_detectors]);
    const selected = sumValues([s.rq1_selected, s.rq1_scope_excluded_files]);
    const equal = (total, value) => total !== null && value !== null && total === value;
    const checks = [
      ["sourcePartition", parse, s.total],
      ["detectorUnion", detectors, s.test_candidates],
      ["candidateCohort", selected, s.test_candidates],
      ["matchingPartition", sumValues(MATCHING.map((item) => s[item.key])), s.rq1_selected],
      ["filePartition", sumValues(FILE_TIMING.map((item) => s[item.key])), s.rq1_selected],
      ["singlePartition", sumValues(SINGLE_TIMING.map((item) => s[item.key])), s.rq1_matched],
    ];
    const rows = checks.map(([label, a, b]) => [t(label), fmt(a), fmt(b), a === null || b === null ? "N/A" : equal(a, b) ? t("reconciled") : t("checkSource")]);
    const detectorMissing = detectors === null ? t("detectorMissing") : t("detectorCounts", {tree: fmt(s.tree_sitter_only), pattern: fmt(s.pattern_only), both: fmt(s.both_detectors)});
    const warning = rows.some((row) => row[3] === t("checkSource")) ? `<p class="note">${te("reconcileWarning")}</p>` : "";
    return `<article class="chart-card"><h3>${te("dataReconciliation")}</h3><p class="section-subtitle">${te("dataReconciliationDesc")}</p><p>${esc(detectorMissing)}</p>${renderSummaryTable(["check", "categoryTotal", "expectedTotal", "status"].map((key) => t(key)), rows, t("partitionChecks"))}${warning}</article>`;
  }

  function renderTimingMatrix(view) {
    const measured = measuredRows(view.rows, state.basis);
    const rows = MATCHING.map((status) => {
      const counts = FILE_TIMING.map((timing) => sumValues(measured.map((row) => count(row.rq1_timing_by_match?.[status.label]?.[timing.label]))));
      return { status, counts, total: sumValues(counts) };
    });
    if (rows.every((row) => row.counts.every((value) => value === null))) return "";
    const columns = FILE_TIMING.map((_, index) => sumValues(rows.map((row) => row.counts[index])));
    const aligned = rows.every((row) => row.total !== null && row.total === view.summary[row.status.key]) && columns.every((value, index) => value !== null && value === view.summary[FILE_TIMING[index].key]);
    const matrix = rows.map((row) => [t(row.status.label), ...row.counts.map(fmt), fmt(row.total)]);
    matrix.push([t("total"), ...columns.map(fmt), fmt(sumValues(columns))]);
    return `<article class="chart-card"><h3>${te("matrixTitle")}</h3><p class="section-subtitle">${te("matrixDesc")}</p>${renderSummaryTable([t("matchStatus"), ...FILE_TIMING.map((item) => t(item.label)), t("rowTotal")], matrix, t("matrixCaption"), { total: true })}<p class="chart-note">${te(aligned ? "matrixValid" : "matrixInvalid")}</p></article>`;
  }

  function renderPins(view) {
    const rows = view.rows.map((row) => [row.repo, row.sha || "N/A", row.scope_status ? t(row.scope_status) : "N/A"]);
    return `<details class="chart-card reproducibility"><summary>${te("reproducibility")}</summary><p>${te("reproducibilityDesc")}</p>${renderSummaryTable(["repository", "pinnedSha", "scopeStatus"].map((key) => t(key)), rows, t("reproduceCohort"))}<div class="source-links">${link(view.dataset.source, t("sourceSummary"))} ${view.dataset.pairsSource ? link(view.dataset.pairsSource, t("detailPairs")) : `<span class="muted">${te(view.dataset.pairsLocalOnly ? "pairsPrivate" : "noPairs")}</span>`}</div></details>`;
  }

  function renderResults(view) {
    const s = view.summary;
    const chartSource = te("assertionChartSource", {basis:basisLabel(view.basis),runId:view.dataset.runId || view.dataset.id,mode:modeLabel(state.mode)});
    const oldScope = state.mode === "automatic" && view.rows.some(row => row.repo === "apache-airflow") &&
      !["airflow-breeze-v1","airflow-breeze-pytest-v2","airflow-breeze-pytest-runner-v3"].includes(view.dataset.automaticScopePolicy) ? `<br>${te("assertionChartOlderScope")}` : "";
    const latestBaseline = view.data.latestRunId && view.data.latestRunCompletedMethods?.includes("baseline") &&
      !view.data.latestRunCompletedMethods.includes("assertion")
      ? `<br>${te("latestBaselineChartLink", {runId:view.data.latestRunId})}` : "";
    const provenance = `<p class="chart-note"><strong>${chartSource}</strong>${oldScope}${latestBaseline}</p><p><a class="button button-secondary" href="#method-comparison">${te("switchCompareMethods")} →</a></p>`;
    return `${renderToolbar(view)}${renderMetrics(s)}
      <div class="chart-grid">${chartCard(t("matchingCoverage"), t("matchingCoverageDesc"), view.rows, state.basis, MATCHING, "rq1_selected", s, provenance)}
      ${chartCard(t("fileTimingTitle"), t("fileTimingDesc"), view.rows, state.basis, FILE_TIMING, "rq1_selected", s, provenance)}
      ${chartCard(t("strictTimingTitle"), t("strictTimingDesc"), view.rows, state.basis, SINGLE_TIMING, "rq1_matched", s)}
      ${chartCard(t("pairsTitle"), t("pairsDesc"), view.rows, state.basis, PAIR_TIMING, "pairs", s)}</div>
      ${renderTimingMatrix(view)}<div class="comparison-grid">${renderSensitivity(view)}${renderBasisComparison(view)}</div>${renderDiscovery(view)}${renderPins(view)}`;
  }

  function tableFor(view, fields, title) {
    const tableRows = view.rows.map((row) => {
      const summary = aggregate([row], state.basis);
      return [row.repo, ...fields.map((item) => fmt(summary[item.key]))];
    });
    if (view.rows.length > 1) tableRows.push([t("total"), ...fields.map((item) => fmt(view.summary[item.key]))]);
    return renderSummaryTable([t("repository"), ...fields.map((item) => ({ label: t(item.label), title: item.title ? t(item.title) : "" }))], tableRows, title, { total: view.rows.length > 1 });
  }

  function findings(view) {
    const s = view.summary;
    const matching = breakdown(s, MATCHING, s.rq1_selected);
    const fileTiming = breakdown(s, FILE_TIMING, s.rq1_selected);
    const strictTiming = breakdown(s, SINGLE_TIMING, s.rq1_matched);
    const notes = [];
    if (matching.valid && s.rq1_selected > 0) notes.push(t("findingMatch", {selected: fmt(s.rq1_selected), single: numberWithShare(s.rq1_matched, s.rq1_selected), review: numberWithShare(s.rq1_review_required, s.rq1_selected)}));
    if (strictTiming.valid && s.rq1_matched > 0) {
      notes.push(t("findingSingle", { before: numberWithShare(s.rq1_before, s.rq1_matched), same: numberWithShare(s.rq1_same, s.rq1_matched), after: numberWithShare(s.rq1_after, s.rq1_matched), unresolved: fmt(s.rq1_history_unresolved), unclear: fmt(s.rq1_unclear)}));
      if (s.rq1_before === 0) notes.push(t("findingZero"));
    }
    if (fileTiming.valid && s.rq1_selected > 0) notes.push(t("findingFile", {unresolved: numberWithShare(s.rq1_file_unresolved, s.rq1_selected), mixed: numberWithShare(s.rq1_file_mixed, s.rq1_selected), definite: numberWithShare(s.definite, s.rq1_selected)}));
    if (s.pairs !== null && s.pairs > 0) notes.push(t("findingPairs", {pairs: fmt(s.pairs), before: numberWithShare(s.rq1_pair_before, s.pairs), same: numberWithShare(s.rq1_pair_same, s.pairs), after: numberWithShare(s.rq1_pair_after, s.pairs)}));
    if (!notes.length) notes.push(t("findingEmpty"));
    return notes;
  }

  function renderConclusion(view) {
    return `<p class="selection-context">${esc(contextText(view))}</p><div class="findings-list"><h3>${te("currentSummary")}</h3><ul>${findings(view).map((note) => `<li>${esc(note)}</li>`).join("")}</ul></div>
      <article class="chart-card"><h3>${te("matchingRepo")}</h3>${tableFor(view, [{ key: "rq1_selected", label: "selected" }, ...MATCHING], t("matchTableCaption"))}</article>
      <article class="chart-card"><h3>${te("fileRepo")}</h3>${tableFor(view, [{ key: "rq1_selected", label: "selected" }, ...FILE_TIMING], t("fileTableCaption"))}</article>
      <article class="chart-card"><h3>${te("primaryCohort")}</h3>${tableFor(view, [{ key: "rq1_matched", label: "singleFiles" }, ...SINGLE_TIMING, { key: "rq1_known_origins", label: "exactShas", title: "exactShasTitle" }], t("strictTableCaption"))}<p class="chart-note">${te("exactShasNote")}</p></article>
      <article class="chart-card"><h3>${te("pairOutcomes")}</h3>${tableFor(view, [{ key: "pairs", label: "pairs" }, ...PAIR_TIMING], t("pairTableCaption"))}</article>
      <aside class="note"><strong>${te("interpretationLimits")}</strong><p>${te("limitsText")}</p></aside>`;
  }

  function methodologyReport(view) {
    const basis = view.basis === "origin" ? "the earliest identifiable introduction of each selected test file" : "the pinned snapshot";
    const languages = languageLabel(view.dataset.languages, "en");
    const scope = state.mode === "automatic" ? "a configuration-derived unit scope" : state.mode === "manual" ? "the manually specified folder scope" : state.mode === "included" ? "the no-scan-exclusion scope" : "the active custom scope";
    const scopeStatement = Array.isArray(view.dataset.languages) && view.dataset.languages.length ? `The discovery cohort was restricted to ${languages}. Repository-wide build and history evidence remained available during matching.` : "We used the unrestricted source-language discovery configuration for this run.";
    const breezeStatement = state.mode === "automatic" && view.rows.some(row => row.repo === "apache-airflow")
      ? (["airflow-breeze-v1","airflow-breeze-pytest-v2","airflow-breeze-pytest-runner-v3"].includes(view.dataset.automaticScopePolicy)
        ? " The run recorded the Breeze-aware Automatic scope policy for Airflow, which uses statically verified Core and Provider Integration folder exclusions when supported by the pinned runner."
        : " The saved Airflow Automatic results do not record the revised Breeze-aware policy, so integration tests may remain in their cohort.")
      : "";
    const runnerStatement=state.mode==="automatic"&&view.dataset.automaticScopePolicy==="airflow-breeze-pytest-runner-v3"?" The saved v3 policy derives literal ordinary tox and CI pytest ignores from the pinned test tree: exact-file and directory rules stay distinct, and uncertain or conflicting paths are retained without executing runners.":"";
    return `We pinned ${view.rows.length} ${view.rows.length === 1 ? "repository" : "repositories"} to recorded Git commits and analysed ${scope}. ${scopeStatement}${breezeStatement}${runnerStatement} Test candidates were statically discovered, and retained test files were matched to production modules using assertion and declaration evidence at ${basis}. We then compared test and module introduction commits using the reachable Git ancestry. We report one mutually exclusive matching and file-timing status per selected test file, with complete single-module matches as the primary RQ1 cohort and verified pairs as supplementary observations.`;
  }

  function resultsReport(view) {
    const s = view.summary;
    const timing = breakdown(s, FILE_TIMING, s.rq1_selected);
    const strict = breakdown(s, SINGLE_TIMING, s.rq1_matched);
    const matching = breakdown(s, MATCHING, s.rq1_selected);
    const parts = [];
    const counts = sumValues([s.rq1_selected, s.rq1_scope_excluded_files]);
    if (counts === s.test_candidates && s.rq1_selected !== null) {
      parts.push(`Under ${modeLabel(state.mode, "en").toLowerCase()}, ${fmt(s.test_candidates)} candidate test files were discovered across ${view.rows.length} ${view.rows.length === 1 ? "repository" : "repositories"}, of which ${fmt(s.rq1_selected)} were retained for RQ1.`);
    } else if (s.rq1_selected !== null) {
      parts.push(`The ${modeLabel(state.mode, "en").toLowerCase()} cohort contained ${fmt(s.rq1_selected)} selected test files.`);
    }
    if (matching.valid && s.rq1_selected > 0) {
      parts.push(`The matching outcomes comprised ${numberWithShare(s.rq1_matched, s.rq1_selected)} complete single-module files, ${numberWithShare(s.rq1_multiple_modules, s.rq1_selected)} multiple-module files, ${fmt(s.rq1_ambiguous)} ambiguous files, ${fmt(s.rq1_unmatched)} unmatched files and ${numberWithShare(s.rq1_review_required, s.rq1_selected)} files requiring review.`);
    }
    if (strict.valid && s.rq1_matched > 0) {
      parts.push(`Within the primary cohort of ${fmt(s.rq1_matched)} complete single-module matches, ${numberWithShare(s.rq1_before, s.rq1_matched)} were Before, ${numberWithShare(s.rq1_same, s.rq1_matched)} Same and ${numberWithShare(s.rq1_after, s.rq1_matched)} After, with ${fmt(s.rq1_unclear)} unclear and ${fmt(s.rq1_history_unresolved)} history-unresolved ${s.rq1_history_unresolved === 1 ? "case" : "cases"}.`);
      if (s.singleDefinite > 0 && s.singleDefinite !== s.rq1_matched) {
        parts.push(`Among the ${fmt(s.singleDefinite)} single-module cases with definite order, the corresponding Before, Same and After proportions were ${percent(s.rq1_before, s.singleDefinite)}, ${percent(s.rq1_same, s.singleDefinite)} and ${percent(s.rq1_after, s.singleDefinite)}.`);
      }
    }
    if (s.rq1_selected === 0) parts.push("This configuration retained no test files, so a timing rate cannot be estimated.");
    if (timing.valid && s.rq1_selected > 0) {
      parts.push(`Across all selected test files, ${numberWithShare(s.definite, s.rq1_selected)} had a definite introduction order, ${numberWithShare(s.rq1_file_mixed, s.rq1_selected)} had Mixed ordering and ${numberWithShare(s.rq1_file_unresolved, s.rq1_selected)} remained Unresolved, with ${fmt(s.rq1_file_unclear)} Unclear files.`);
    }
    if (!parts.length) parts.push("The selected summary currently lacks the complete counts required for reporting an RQ1 timing distribution.");
    return parts.join(" ");
  }

  function discussionReport(view) {
    const s = view.summary;
    const parts = [];
    if (breakdown(s, SINGLE_TIMING, s.rq1_matched).valid && s.rq1_matched > 0) {
      if (s.rq1_before === 0) parts.push("We observed zero Before cases within the complete single-module cohort under this configuration.");
      else parts.push(`We observed ${numberWithShare(s.rq1_before, s.rq1_matched)} Before cases among complete single-module matches under this configuration.`);
    }
    if (s.pairs !== null && s.pairs > 0) parts.push(`The supplementary pair analysis contained ${fmt(s.pairs)} verified test–module relationships, of which ${numberWithShare(s.rq1_pair_before, s.pairs)} were Before.`);
    if (breakdown(s, FILE_TIMING, s.rq1_selected).valid && s.rq1_selected > 0) parts.push(`The ${percent(s.rq1_file_unresolved, s.rq1_selected)} unresolved share limits inference about the full test-file population.`);
    parts.push("The findings describe observable Git file-introduction order. A Same classification indicates co-introduction within a commit whose edit order is unobserved. Uncertain relationships and unavailable histories remain explicit in the analysis. Accordingly, the results provide bounded repository-level evidence about test-first development, with developer intent, execution order and the prevalence of test-driven development remaining open empirical questions.");
    return parts.join(" ");
  }

  function renderReport(view) {
    const pending = view.data.configured?.ready === false;
    const cohortNote = view.data.configured?.baselineOnly ? `<p class="note">${te("baselineReportFallback")}</p>` : pending ? `<p class="note">${te("reportPending", {configured: languageLabel(view.data.configured.languages), selected: languageLabel(view.dataset.languages)})}</p>` : "";
    const snapshots = view.hasBaseline ? (() => {
      const origin = aggregate(view.rows, "primary"), snapshot = aggregate(view.rows, "baseline");
      const complete = [origin.rq1_selected, origin.rq1_before, snapshot.rq1_before, origin.rq1_pair_before, snapshot.rq1_pair_before].every((value) => value !== null);
      const aligned = complete && view.rows.every((row) => count(row.rq1_selected) !== null && count(row.rq1_selected) === count(row.rq1_snapshot_baseline?.rq1_selected));
      return aligned ? reportBlock(t("reportBasis"), `For the same ${fmt(origin.rq1_selected)} selected test files, the origin analysis yielded ${fmt(origin.rq1_before)} Before cases in the strict single-module group and ${fmt(origin.rq1_pair_before)} Before pairs, compared with ${fmt(snapshot.rq1_before)} and ${fmt(snapshot.rq1_pair_before)} respectively in the embedded snapshot analysis. This comparison assesses how the chosen observation point affects target matching and apparent file-introduction order.`, "rq1-report-basis") : "";
    })() : "";
    const scopeSummary = view.modes.flatMap((mode) => {
      const rows = rowsFor(view.dataset, mode, state.repo);
      if (state.basis === "baseline" && !baselineAvailable(rows)) return [];
      const s = aggregate(rows, state.basis);
      return s.rq1_selected === null || s.rq1_file_unresolved === null ? [] : [`${modeLabel(mode, "en").toLowerCase()} retained ${fmt(s.rq1_selected)} files with ${numberWithShare(s.rq1_file_unresolved, s.rq1_selected)} unresolved`];
    });
    const scopeReport = scopeSummary.length > 1 ? reportBlock(t("reportScope"), `We compared alternative test scopes using the same pinned repository selection and observation basis. The ${scopeSummary.join(". The ")}. These alternative scopes overlap, so we report their denominators and uncertainty separately.`, "rq1-report-scope") : "";
    return `<p class="selection-context">${esc(contextText(view))}</p>${cohortNote}${reportBlock(t("reportMethod"), methodologyReport(view), "rq1-report-method")}${reportBlock(t("reportResults"), resultsReport(view), "rq1-report-results")}${scopeReport}${snapshots}${reportBlock(t("reportDiscussion"), discussionReport(view), "rq1-report-discussion")}<p class="muted">${te("reportNote")}</p>`;
  }

  function figureCard(definition, figure, selected, chartOptions = {}) {
    const context = t(chartOptions.dataset?.status === "baseline-complete" ? "baselineOnlyComplete" : chartOptions.dataset?.status === "partial" ? "partialRun" : selected ? "configuredObservation" : "publishedRun");
    const version=definition.id.startsWith("baseline_")?window.RQ1_METHOD_COMPARISON?.baselineVersion(chartOptions.dataset):null;
    const title = t(`${definition.id}.title`) + (version?" · v"+version:"");
    const previewTitle = `${t("figure", {number: definition.number})} · ${title}`;
    const chart = figure && window.RQ1_CHARTS?.render(figure, {locale, ...chartOptions});
    const previewKey = `figure-${previewCharts.size}`;
    if (chart) previewCharts.set(previewKey, {figure, options: chartOptions, title: previewTitle});
    const chartAttrs = `data-figure-preview-key="${esc(previewKey)}" aria-haspopup="dialog" aria-label="${te("previewFigure", {title: previewTitle})}"`;
    const media = chart ? `<div class="figure-visualization" data-figure-interactive="${esc(previewKey)}">${chart}</div>` : `<div class="figure-placeholder"><strong>${te("figureUnavailable")}</strong><p>${te(figure?.available ? "figureJsonMissing" : figure?.stale ? "figureStale" : "figureNotSaved")}</p></div>`;
    const provenance = chart ? (figure.sourceKind === "summary-derived" ? te("chartSummaryDerived") : figure.sourceKind === "pinned-tree-derived" ? te("chartPinnedTree") : te("chartArchived")) : te("chartDataUnavailable");
    // Figure-specific exact counts remain in the chart table. The original
    // whole-run summary CSV is offered by the gallery header, not mislabeled
    // as an export of the current figure or its selected basis.
    return `<article class="figure-card" data-figure-id="${esc(definition.id)}"><div class="figure-card-body"><div class="title-row"><span class="badge">${te("figure", {number: definition.number})}</span><span class="muted">${esc(context)}</span></div><h3>${esc(title)}</h3><div class="figure-provenance"><span class="badge ${chart ? "badge-success" : "badge-neutral"}">${provenance}</span>${chart ? `<button type="button" class="button button-secondary figure-expand" ${chartAttrs}>${te("openInteractive")} ↗</button>` : ""}</div>${media}<p>${te(definition.id==="pair_pr_adjusted_timing" && figure?.data?.rows?.some(row=>["hybrid","vic_original"].includes(row.method))?(figure.data.rows.some(row=>row.hybridPolicyVersion===2)?"hybridUnionPRDesc":"hybridPrCaption"):`${definition.id}.caption`)}</p><details class="figure-report"><summary>${te("figureReport")}</summary><p lang="en">${esc(definition.id==="pair_pr_adjusted_timing" && figure?.data?.rows?.some(row=>["hybrid","vic_original"].includes(row.method))?(figure.data.rows.some(row=>row.hybridPolicyVersion===2)?"Full Hybrid applies Vic priority and Wilson Before supplement to both independently adjusted orders. Changes are not limited to raw Hybrid Same.":"Assertion and Vic Baseline use verified PR correspondence; the historical Hybrid uses Vic PR-number ancestry. All retain Same when unresolved."):definition.report)}</p></details><div class="figure-actions">${downloadLink(figure?.available ? figure.src : null, t("downloadPng"))}</div></div></article>`;
  }

  function partialFigures(data) {
    const hasEvidence = figure => figure.data || figure.available;
    const runs = (data?.partialRuns || []).filter(run => run.figures?.some(hasEvidence));
    if (!runs.length) return "";
    const preferred = runs.find(run => run.id === data?.configured?.methodRunId) ||
      runs.find(run => run.id === data?.configured?.partialRunId) || runs[0];
    if (state.partialDefaultId !== preferred.id) {
      state.partialId = preferred.id;
      state.partialDefaultId = preferred.id;
    }
    const selected = runs.find(run => run.id === state.partialId) || preferred;
    state.partialId = selected.id;
    const fig = selected.figures.filter(hasEvidence).map(f => FIGURES.find(def => def.id === f.id)).filter(Boolean);
    const baselineOnly=selected.status==="baseline-complete";
    const csv = summaryCsvButton(selected,t("downloadOriginalCsv"));
    const header = `<aside class="partial-run-card"><div><span class="badge ${baselineOnly?"badge-success":"badge-warning"}">${te(baselineOnly?"baselineOnlyComplete":"partialRun")}</span><h3>${te(baselineOnly?"baselineOnlyFiguresTitle":"partialRunsTitle")}</h3><p>${te(baselineOnly?"baselineOnlyFiguresDesc":"partialRunsDesc")}</p>${baselineOnly?`<a href="#method-comparison">${te("methodComparisonLink")} →</a>`:""}</div>${selectField("rq1-partial-run", t("reportRun"), runs.map(run => ({value:run.id,label:`${datasetTitle(run)} (${dateLabel(run.modifiedAt || run.completedAt)})`})), selected.id)}<div class="run-history-actions">${csv}<span class="muted">${te(csv?"originalCsvNote":"noSavedRunCsv")}</span></div></aside>`;
    return header + `<div class="figure-grid partial-figure-grid">${fig.map(definition => figureCard(definition, selected.figures.find(f => f.id === definition.id), true, {dataset:selected,repo:"*",mode:null,basis:"primary"})).join("")}</div>`;
  }

  function renderFigures(view) {
    const dataset = view.dataset;
    const explanation = t(state.basis === "baseline" ? "figuresComparator" : "figuresPrimary");
    const options = {dataset,repo:state.repo,mode:state.mode,basis:state.basis};
    const cards = FIGURES.flatMap(definition => {
      const figure=(dataset.figures || []).find(item=>item.id===definition.id);
      return definition.optional && !(figure?.data || figure?.available) ? [] : [figureCard(definition,figure,false,options)];
    });
    const configured = view.data.configured || {};
    const pending = configured.ready === false && !configured.partialRunId ? (configured.figures || []).find((figure) => figure.id === "languages" && (figure.data || figure.available)) : null;
    const pendingFigure = pending ? `<aside class="note"><strong>${te("pendingFigureTitle")}</strong><p>${te("pendingFigureDesc", {scope: `${basisLabel(configured.targetBasis)} · ${languageLabel(configured.languages)}`})}</p></aside><div class="figure-grid pending-figure">${figureCard(FIGURES[0], pending, true)}</div>` : "";
    return `<p class="section-subtitle">${esc(explanation)}</p><div class="data-banner-run"><span class="badge">${te(configured.baselineOnly ? "assertionFallback" : "publishedFigures")}</span><strong>${esc(datasetTitle(dataset))}</strong><span>${esc(dateLabel(dataset.modifiedAt))}</span>${summaryCsvButton(dataset,t("downloadOriginalCsv"))}</div><div class="figure-grid interactive-figure-grid">${cards.join("")}</div>${pendingFigure}${partialFigures(view.data)}`;
  }

  function setContent(id, html) {
    const target = document.getElementById(id);
    if (target) target.innerHTML = html;
  }

  async function copyText(button) {
    const target = document.getElementById(button.dataset.copy);
    if (!target) return;
    const text = target.textContent;
    const original = button.textContent;
    try {
      if (!navigator.clipboard?.writeText) throw new Error("Clipboard API unavailable");
      await navigator.clipboard.writeText(text);
      button.textContent = t("copied");
    } catch (_) {
      const textarea = document.createElement("textarea");
      textarea.value = text;
      textarea.style.position = "fixed";
      textarea.style.left = "-9999px";
      textarea.setAttribute("readonly", "");
      document.body.appendChild(textarea);
      textarea.select();
      let copied = false;
      try { copied = document.execCommand("copy"); } catch (_) { /* file:// permissions vary */ }
      textarea.remove();
      if (copied) button.textContent = t("copied");
      else {
        const range = document.createRange();
        range.selectNodeContents(target);
        const selection = window.getSelection();
        selection.removeAllRanges();
        selection.addRange(range);
        button.textContent = t("textSelected");
      }
    }
    setTimeout(() => { if (button.isConnected) button.textContent = original; }, 1800);
  }

  function bind(view) {
    const handlers = {
      "rq1-dataset": (value) => { state.datasetId = value; state.mode = null; state.repo = "*"; state.basis = "primary"; state.pinned = value !== currentData.selectedId; },
      "rq1-mode": (value) => { state.mode = value; },
      "rq1-repo": (value) => { state.repo = value; },
      "rq1-basis": (value) => { state.basis = value; },
      "rq1-partial-run": (value) => { state.partialId = value; },
    };
    for (const [id, change] of Object.entries(handlers)) {
      const element = document.getElementById(id);
      if (!element) continue;
      element.addEventListener("change", (event) => {
        change(event.target.value);
        render(currentData);
        window.enhanceRQ1Selects?.();
        document.getElementById(id)?.focus({ preventScroll: true });
      });
    }
    document.querySelectorAll("#report-content .copy-report").forEach((button) => button.addEventListener("click", () => copyText(button)));
    document.getElementById("rq1-latest")?.addEventListener("click", () => {
      state.pinned = false; state.datasetId = currentData?.selectedId; state.mode = null; state.repo = "*"; state.basis = "primary";
      render(currentData); window.enhanceRQ1Selects?.();
    });
    window.RQ1_CHARTS?.bind(document.getElementById("figure-content"));
    const datasets = [...(currentData?.datasets || []), ...(currentData?.partialRuns || [])];
    for (const id of ["data-banner", "results-content", "figure-content"]) bindSummaryCsv(document.getElementById(id), datasets);
  }

  // The application shell's shared filter is the only source of result
  // selection. Keep the older standalone renderer for isolated tests/embeds,
  // but never fall back to another saved run in the notebook.
  function unifiedLabel(selection) {
    const dataset = selection.dataset;
    const methods = selection.methods.map(method => method==="vic_original"?t("vicOriginalMethod"):method === "baseline" ? (window.RQ1_METHOD_COMPARISON?.baselineMethodLabel(dataset) || "Vic Baseline") :
      (method==="hybrid"?t(dataset.vicHybridPolicy?.schemaVersion===2?"hybridUnionName":"hybridLegacyName"):"Assertion")+" · " + basisLabel(selection.basis === "snapshot" ? "snapshot" : dataset.targetBasis));
    return [dataset.runId || dataset.id, languageLabel(dataset.languages), modeLabel(selection.mode),
      selection.repos.join(", "), methods.join(" + ")].filter(Boolean).join(" · ");
  }

  function unifiedMethodRows(selection) {
    const projections = window.RQ1_METHOD_COMPARISON;
    const rows = (selection.dataset.rows || []).filter(row =>
      row.mode === selection.mode && selection.repos.includes(row.repo));
    const observations = selection.methods.map(method => {
      const project = method==="vic_original"?projections?.originalView:method === "hybrid" ? row=>projections.hybridView(row,selection.basis==="snapshot"?"snapshot":selection.dataset.targetBasis) : method === "baseline" ? projections?.baselineView :
        selection.basis === "snapshot" ? projections?.snapshotView : projections?.primaryView;
      if (!project || !projections?.aggregate) return {method, values:null};
      const views = rows.map(project);
      return {method, values: views.length && views.every(Boolean) ? projections.aggregate(views) : null};
    });
    return {rows, observations};
  }

  function unifiedConclusion(selection, rows, observations) {
    const selected = sumCounts(rows, "rq1_selected");
    const candidates = sumCounts(rows, "test_candidates");
    const methods = observations.map(({method, values}) => {
      const name = method==="vic_original"?t("vicOriginalMethod"):method === "baseline" ? (window.RQ1_METHOD_COMPARISON?.baselineMethodLabel(selection.dataset) || "Vic Baseline") : (method==="hybrid"?t(selection.dataset.vicHybridPolicy?.schemaVersion===2?"hybridUnionName":"hybridLegacyName"):"Assertion")+" · " +
        basisLabel(selection.basis === "snapshot" ? "snapshot" : selection.dataset.targetBasis);
      const timing = values?.timing;
      if (!timing) return `<article class="panel"><h3>${esc(name)}</h3><p>${te("unifiedUnavailable")}</p></article>`;
      const fields = ["before", "same", "after", "unclear", "mixed", "unresolved"];
      const labels = {before:"Before",same:"Same",after:"After",unclear:"Unclear",mixed:"Mixed",unresolved:"Unresolved"};
      const body = fields.map(key => `<li><strong>${te(labels[key])}</strong> · ${esc(numberWithShare(timing[key], values.total))}</li>`).join("");
      const pairFields=["before","same","after","unclear","history_unresolved"], pairLabels={...labels,history_unresolved:"History unresolved"};
      const pairSummary=(title,record)=>`<h4>${te(title)}</h4>${record?`<p>${te("unifiedPairCounts",{count:fmt(values.pairTotal)})}</p><ul class="finding-list">${pairFields.map(k=>`<li><strong>${te(pairLabels[k])}</strong> · ${esc(numberWithShare(record[k],values.pairTotal))}</li>`).join("")}</ul>`:`<p>${te("unifiedUnavailable")}</p>`}`;
      return `<article class="panel"><h3>${esc(name)}</h3>${method==="vic_original"?`<p>${te("vicOriginalSelected",{n:fmt(values.total)})}</p>`:""}<ul class="finding-list">${body}</ul>
        <p class="chart-note">${te(method==="vic_original"?"vicOriginalInterpretation":method === "hybrid" ? (selection.dataset.vicHybridPolicy?.schemaVersion===2?"hybridUnionNote":"hybridInterpretation") : method === "baseline" ? "unifiedHeuristic" : "unifiedAssertion")}</p>
        ${pairSummary("pair_git_timing.title",values.pairGit)}
        ${pairSummary("pair_pr_adjusted_timing.title",values.pairAdjusted)}
        ${values.prEvidence&&!(method==="hybrid"&&selection.dataset.vicHybridPolicy?.schemaVersion===2)?`<p>${te(["hybrid","vic_original"].includes(method)?"unifiedHybridPrCoverage":"unifiedPrCoverage",{same:fmt(values.prEvidenceTotal),unavailable:fmt(values.prEvidence.unavailable),changed:fmt(values.prEvidence.before+values.prEvidence.after)})}</p>`:""}</article>`;
    }).join("");
    return `<p class="selection-context">${esc(unifiedLabel(selection))}</p><div class="findings-list"><h3>${te("currentSummary")}</h3>
      <p>${te("unifiedCohortCounts", {candidates:fmt(candidates),selected:fmt(selected)})}</p>${selection.methods.includes("vic_original")?`<p>${te("vicIndependentConclusion")}</p>`:""}</div>
      <div class="chart-grid">${methods}</div><aside class="note"><strong>${te("interpretationLimits")}</strong><p>${te("limitsText")}</p></aside>`;
  }

  function unifiedReport(selection, rows, observations) {
    const dataset = selection.dataset;
    const selected = sumCounts(rows, "rq1_selected"), candidates = sumCounts(rows, "test_candidates");
    const studyScope = dataset.researchExclusions
      ? "The archived run records explicit researcher-defined product-test exclusions in addition to its selected scan policy."
      : "This saved run does not record the revised explicit research-scope exclusion policy.";
    const runnerScope = selection.mode === "automatic" && dataset.automaticScopePolicy === "airflow-breeze-pytest-runner-v3" ? " The saved v3 scan policy interprets supported literal ordinary tox/CI pytest ignores statically against the pinned test tree, keeping exact files distinct from directory subtrees and retaining uncertain or conflicting paths. No runner is executed." : "";
    const methodDescriptions = [];
    if (selection.methods.includes("primary")) {
      methodDescriptions.push(`The Assertion method used static assertions and declarations at ${selection.basis === "snapshot" || dataset.targetBasis === "snapshot" ? "the pinned snapshot" : "the earliest identifiable test-file introduction"} to verify production targets; multiple verified targets and incomplete evidence were retained as distinct outcomes.`);
    }
    if (selection.methods.includes("baseline")) {
      const version=window.RQ1_METHOD_COMPARISON?.baselineVersion(dataset);
      if (version===2) {
        methodDescriptions.push("Vic Baseline v2 proposed at most one Python module at the pinned snapshot. It tried four ordered name rules before a static Tree-sitter import/call fallback for unresolved names. Frequently imported helpers (strictly above 10% of the selected Python-file union) were excluded from the fallback; the most similar imported candidate was selected at a rounded name-similarity ratio of at least 0.60, breaking ties by call count then path. Recognized physical subprojects were kept separate. Dynamic coverage and standalone most-called fallback were not used. These links are heuristic and not assertion-verified.");
      } else if (version===1) {
        methodDescriptions.push("The historical Vic naming Baseline v1 proposed at most one Python module at the pinned snapshot using four ordered naming rules only; these links are heuristic and not assertion-verified.");
      } else {
        methodDescriptions.push("No versioned Vic Baseline measurement is established for this saved run.");
      }
    }
    if(selection.methods.includes("vic_original")) methodDescriptions.push("Vic Original used independent pinned test/source roots, filename discovery and Vic's standalone single-target name/code implementation. Its own earliest-add and PR-number temporal rules, not Wilson exclusions or pairing, supplied the order. Airflow/PyIceberg use the original documented commands; the other repositories use runner-audited extensions.");
    if(selection.methods.includes("hybrid")) methodDescriptions.push(dataset.vicHybridPolicy?.schemaVersion===2?"Full Hybrid used the deduplicated union of selected files and test–module links, cross-matching missing native cohorts. Vic Before and After are retained; Wilson Before supplements Vic Same or History unresolved. The priority is applied independently to Git and PR-adjusted timing. Heuristic links are not assertion-verified.":"The hybrid retained exactly the Wilson assertion pairs at the selected observation point, then independently applied Vic chronological first-add / rename / readd ancestry and PR-number-based local births. PR correspondence was heuristic, not verified squash equivalence.");
    const anyPr=observations.some(({values})=>values?.pairAdjusted);
    const report = `We examined ${rows.length} pinned ${rows.length === 1 ? "repository" : "repositories"} (${rows.map(row=>row.repo).join(", ")}) in saved run ${dataset.runId || dataset.id}, using ${languageLabel(dataset.languages,"en")} discovery and ${modeLabel(selection.mode,"en").toLowerCase()}. ${studyScope}${runnerScope} ${methodDescriptions.join(" ")} We compared identifiable Git introductions and retained unresolved observations in file-level denominators. ${anyPr?(dataset.vicHybridPolicy?.schemaVersion===2&&selection.methods.includes("hybrid")?"Both engines refine their own Same observations, then Hybrid applies priority independently to adjusted labels. Raw Git outcomes remain saved.":"Where PR history was measured and verified, we separately refined Same pairs using within-PR commit ancestry; absent or inconclusive evidence retained Same, and the original Git outcomes were unchanged."):"No PR-adjusted measurement is established for all selected method observations."}`;
    const results = [`The selected scan contained ${fmt(candidates)} discovered candidate test files, of which ${fmt(selected)} were retained for RQ1.`];
    for (const {method,values} of observations) {
      const name = method==="vic_original"?"Vic Original":method === "baseline" ? "Vic Baseline"+(values?.schemaVersion?" v"+values.schemaVersion:"") : method==="hybrid"?(dataset.vicHybridPolicy?.schemaVersion===2?"Hybrid Union v2":"Historical Hybrid v1"):"Assertion";
      if (!values?.matching || !values?.timing) {
        results.push(`${name} measurements for the selected files are unavailable in this saved run.`); continue;
      }
      const matching = values.matching, timing = values.timing, total = values.total;
      if (method === "baseline" || method==="vic_original") {
        results.push(`${name} proposed one heuristic module per linked file (${numberWithShare(matching.linked,total)} files; original Linked category; Multiple is not applicable); ${fmt(matching.ambiguous)} files were ambiguous, ${fmt(matching.unmatched)} unmatched and ${fmt(matching.unsupported)} unsupported.`);
        if (values.schemaVersion===2 && values.rules) results.push(`Of the ${fmt(matching.linked)} links, ${fmt(values.rules.similar_name)} came from the static code fallback; the rest came from the four name rules.`);
      } else {
        results.push(`${name} matching produced ${numberWithShare(matching.single,total)} Single, ${numberWithShare(matching.multiple,total)} Multiple, ${fmt(matching.review)} Review required, ${fmt(matching.ambiguous)} Ambiguous and ${fmt(matching.unmatched)} Unmatched files.`);
      }
      if(values.unionDiscovery)results.push(`Hybrid discovery: Wilson only ${fmt(values.unionDiscovery.wilson_only)}, Vic only ${fmt(values.unionDiscovery.vic_only)}, both ${fmt(values.unionDiscovery.both)}. Pair sources: Wilson only ${fmt(values.pairSources.wilson_only)}, Vic only ${fmt(values.pairSources.vic_only)}, both ${fmt(values.pairSources.both)}. Wilson supplied ${fmt(values.gitDecisions.wilson_before)} additional Git Before and ${fmt(values.prDecisions?.wilson_before)} PR-adjusted Before pairs.`);
      results.push(`${name} file timing across all ${fmt(total)} selected files was Before ${numberWithShare(timing.before,total)}, Same ${numberWithShare(timing.same,total)}, After ${numberWithShare(timing.after,total)}, Mixed ${numberWithShare(timing.mixed,total)}, Unclear ${numberWithShare(timing.unclear,total)} and Unresolved ${numberWithShare(timing.unresolved,total)}.`);
      const pairOrder=(record)=>["before","same","after","unclear","history_unresolved"].map(k=>`${k.replaceAll("_"," ")} ${numberWithShare(record[k],values.pairTotal)}`).join(", ");
      if(values.pairGit)results.push(`${name} Git-level timing over ${fmt(values.pairTotal)} measured pairs: ${pairOrder(values.pairGit)}.`);
      if(values.pairAdjusted)results.push(`${name} PR-adjusted timing over the same ${fmt(values.pairTotal)} pairs: ${pairOrder(values.pairAdjusted)}. Of ${fmt(values.prEvidenceTotal)} original Same pairs, ${fmt(values.prEvidence.unavailable)} lacked usable PR-order evidence and ${fmt(values.prEvidence.before+values.prEvidence.after)} were reclassified.`);
      else results.push(`${name} PR-adjusted timing is unavailable in the selected saved run.`);
    }
    const limits = (dataset.vicHybridPolicy?.schemaVersion===2?"Hybrid uses the union of Wilson and Vic Original selected paths. ":"Historical Hybrid v1 shares Wilson selected paths. ")+"Vic Original uses an independent selected-file denominator (if measured). Legacy Baseline shares Wilson discovery. Pair-level outcomes count distinct relationships, and each method keeps its own pair denominator before and after PR refinement. Coverage differences are not an accuracy estimate: assertion-verified targets and heuristic links are different evidence. Same indicates one commit with unobserved internal edit order. Deleted files and unavailable history can limit inference; commit introduction order alone, including within PRs, does not establish TDD intent or test execution order.";
    const discoveryRationale = window.RQ1_DISCOVERY_RATIONALE?.report(currentData,dataset,rows,selection.mode);
    return `<p class="selection-context">${esc(unifiedLabel(selection))}</p>
      ${reportBlock(t("reportMethod"),report,"rq1-report-method")}
      ${discoveryRationale ? `<p class="muted">${te("reportDiscoveryRationaleDesc")} <a href="../Wilson/DISCOVERY_RATIONALE.md">${te("reportDiscoveryAuditLink")} ↗</a></p>${reportBlock(t("reportDiscoveryRationale"),discoveryRationale,"rq1-report-discovery-rationale")}` : ""}
      ${reportBlock(t("reportResults"),results.join(" "),"rq1-report-results")}
      ${reportBlock(t("reportDiscussion"),limits,"rq1-report-discussion")}
      <p class="muted">${te("reportNote")}</p>`;
  }

  function unifiedFigures(selection, rows) {
    const dataset=selection.dataset;
    const methodIds = new Set(selection.methods.flatMap(method => method==="vic_original"?["vic_original_matching","vic_original_timing"]:method === "baseline" ? ["baseline_matching","baseline_timing"] : method==="hybrid"?[]:["rq1_matching","rq1_timing"]));
    methodIds.add("pair_git_timing");methodIds.add("pair_pr_adjusted_timing");
    const shared = new Set(["languages","exclusions","test_exclusions"]);
    // Figure 1 was captured for the active scan only; never relabel it as a
    // different mode. Figure 3 already contains each selected mode.
    if (rows.length && rows.every(row => row.active === true)) shared.add("files");
    const options = {dataset, repos: selection.repos, mode:selection.mode,
      basis:selection.basis === "snapshot" && dataset.targetBasis === "origin" ? "baseline" : "primary",
      scale:selection.scale, selectionLocked:true, methods:selection.methods};
    const cards = FIGURES.filter(def => shared.has(def.id) || methodIds.has(def.id)).map(definition =>
      figureCard(definition,(dataset.figures || []).find(item=>item.id===definition.id),false,options));
    return `<p class="selection-context">${esc(unifiedLabel(selection))}</p><p class="section-subtitle">${te("unifiedGalleryNote")}</p>
      <div class="data-banner-run">${summaryCsvButton(dataset,t("downloadOriginalCsv"))}</div><div class="figure-grid interactive-figure-grid">${cards.join("")}</div>`;
  }

  function renderUnified(data, selection) {
    previewCharts.clear();
    if (window.RQ1_PERFORMANCE) setContent("performance-content", window.RQ1_PERFORMANCE.render(selection, locale));
    // The dashboard has one measured-run context and pending notice; hide the
    // former independent results banner rather than duplicate its controls.
    const legacyBanner = document.getElementById("data-banner");
    if (legacyBanner) { legacyBanner.hidden = true; legacyBanner.innerHTML = ""; }
    const empty='<div class="empty-state">'+te("unifiedChoose")+'</div>';
    if (!selection?.dataset || !selection.repos?.length || !selection.methods?.length) {
      for (const id of ["results-content","conclusion-content","report-content","figure-content"]) setContent(id,empty);
      bind(null);
      return;
    }
    const {rows,observations}=unifiedMethodRows(selection);
    if (!rows.length) {
      for (const id of ["conclusion-content","report-content","figure-content"]) setContent(id,empty);
      bind(null); return;
    }
    setContent("conclusion-content",unifiedConclusion(selection,rows,observations));
    setContent("report-content",unifiedReport(selection,rows,observations));
    setContent("figure-content",unifiedFigures(selection,rows));
    bind(null);
  }

  function render(data) {
    previewCharts.clear();
    const view = prepareView(data);
    setContent("data-banner", renderBanner(view, data));
    if (!view) {
      const baselineOnly=data?.configured?.baselineOnly === true;
      const empty = `<div class="empty-state"><h3>${te(baselineOnly?"noAssertionSummary":"awaitingOutput")}</h3><p>${te(baselineOnly?"baselineOnlyEmpty":"awaitingOutputDesc")}</p>${baselineOnly?`<a href="#method-comparison">${te("methodComparisonLink")} →</a>`:""}</div>`;
      for (const id of ["results-content", "conclusion-content", "report-content"]) setContent(id, empty);
      const figure = !data?.configured?.partialRunId && (data?.configured?.figures || []).find((item) => item.id === "languages" && (item.data || item.available));
      const partial = partialFigures(data);
      setContent("figure-content", (figure ? `<div class="figure-grid">${figureCard(FIGURES[0], figure, true)}</div>` : partial ? "" : empty) + partial);
      bind(null);
      return;
    }
    setContent("results-content", renderResults(view));
    setContent("conclusion-content", renderConclusion(view));
    setContent("report-content", renderReport(view));
    setContent("figure-content", renderFigures(view));
    bind(view);
  }

  window.renderRQ1Results = function renderRQ1Results(data, language = "en") {
    locale = Object.hasOwn({ en: true, th: true, "zh-CN": true }, language) ? language : "en";
    currentData = data || null;
    if (typeof window.RQ1_ACTIVE_SELECTION === "function") { renderUnified(currentData, window.RQ1_ACTIVE_SELECTION()); return; }
    const nextDefault = currentData?.selectedId || null;
    if (!state.pinned && nextDefault && state.defaultId !== nextDefault) {
      state.datasetId = nextDefault;
      state.mode = null;
      state.repo = "*";
      state.basis = "primary";
    }
    state.defaultId = nextDefault;
    render(currentData);
  };
  window.getRQ1FigurePreview = (key) => previewCharts.get(key) || null;
})();
