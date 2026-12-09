/* Render the research dashboard from the immutable run archive adapter. */
(() => {
  "use strict";

  const MODES = {
    included: "No folder exclusions",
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
      report: "Figure 0 reports the file-extension composition of each pinned repository and identifies the languages selected for test discovery using hatching.",
    },
    {
      id: "files", number: "1", title: "Test file discovery",
      report: "Figure 1 summarises the source-file population and statically discovered test candidates under the active scope, retaining parse errors and incomplete artifacts as explicit categories.",
    },
    {
      id: "exclusions", number: "2", title: "Folder exclusions",
      report: "Figure 2 compares source-file retention across the no-exclusion, configuration-derived and manually specified scopes.",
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
  ];
  const INTEGER_KEYS = [...new Set([
    "rq1_selected", "rq1_known_origins", "rq1_unsupported_language", "rq1_git_evidence_files",
    "rq1_git_incomplete_files", ...MATCHING.map((item) => item.key),
    ...FILE_TIMING.map((item) => item.key), ...SINGLE_TIMING.map((item) => item.key),
    ...PAIR_TIMING.map((item) => item.key),
  ])];
  const NUMBER_FORMAT = new Intl.NumberFormat("en-GB");
  const state = { datasetId: null, mode: null, repo: "*", basis: "primary", pinned: false, defaultId: null, partialId: null };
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
    const title = `${basisLabel(dataset.targetBasis)} · ${languageLabel(dataset.languages)}`;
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

  function chartCard(title, subtitle, rows, basis, categories, denominatorKey, summary) {
    const totals = breakdown(summary, categories, summary[denominatorKey]);
    const chartRows = rows.map((row) => {
      const individual = aggregate([row], basis);
      return chartBar(row.repo, categories, breakdown(individual, categories, individual[denominatorKey]));
    });
    if (rows.length > 1 || !rows.length) chartRows.push(chartBar(t("total"), categories, totals));
    const note = t(totals.total === 0 ? "chartZero" : !totals.valid ? "chartInvalid" : "chartDenom");
    return `<article class="chart-card"><h3>${esc(title)}</h3><p class="section-subtitle">${esc(subtitle)}</p><div class="chart-bars">${chartRows.join("")}</div>${chartLegend(categories, totals)}<p class="chart-note">${esc(note)}</p></article>`;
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
    const configBadge = `<span class="badge status-badge ${pending ? "warning" : "ready"}">${te(pending ? "pendingCsv" : "configuredAvailable")}</span>`;
    const selected = view?.dataset;
    const refreshed = data?.generatedAt ? `<span class="muted">${te("refreshed", {date: dateLabel(data.generatedAt)})}</span>` : "";
    const source = selected ? `<div class="data-banner-run"><span class="badge">${te("showingResults")}</span><strong>${esc(datasetTitle(selected))}</strong><span>${esc(dateLabel(selected.modifiedAt))}</span>${link(selected.source, t("openCsv"))}</div>` : `<p class="muted">${te("noSummary")}</p>`;
    const status = !data ? te("awaitingData") : te(pending ? "pendingStatus" : "configuredStatus", { configuration: configuredText });
    const expected = data && pending && configured.expectedSummary ? `<br><code>${esc(configured.expectedSummary)}</code>` : "";
    const partial = data?.latestRunId && data.latestRunComplete === false ? `<p class="muted"><span class="badge badge-warning">${te("partialRun")}</span> ${te("latestPartialNotice", {runId:data.latestRunId})} <a href="#figures">${te("seeFigures")} →</a></p>` : "";
    return `<div class="data-banner-config">${configBadge}<div><p>${status}${expected}</p>${refreshed}${partial}</div></div>${source}`;
  }

  function contextText(view) {
    return `${basisLabel(view.basis)} · ${modeLabel(state.mode)} · ${state.repo === "*" ? t("repoCount", {count: view.rows.length}) : state.repo} · ${languageLabel(view.dataset.languages)}${view.dataset.runId ? ` · ${view.dataset.runId}` : ""}`;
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
    return `<div class="run-history-strip"><div><span class="badge">${te("runHistory")}</span><strong>${archiveNotice}</strong></div><div class="run-history-actions">${state.pinned ? `<button type="button" id="rq1-latest" class="button button-secondary">${te("returnLatest")}</button>` : `<span class="badge status-badge success">${te("followingLatest")}</span>`}${downloadLink(view.dataset.runSource || (view.dataset.runId ? `web/data/${view.dataset.runId}/run.json` : null), t("downloadRun"))}${downloadLink(view.dataset.manifestSource || (view.dataset.runId ? `web/data/${view.dataset.runId}/manifest.json` : null), t("downloadManifest"))}${downloadLink(view.dataset.source, t("downloadSummaryCsv"))}${downloadLink(view.dataset.runId && view.dataset.source ? `web/data/${view.dataset.runId}/summary.json` : null, t("downloadSummaryJson"))}</div></div><div class="toolbar" aria-label="${te("resultFilters")}">${fields.join("")}</div><p class="selection-context">${esc(contextText(view))}</p>`;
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
    ].join("")}</div>`;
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
    return `${renderToolbar(view)}${renderMetrics(s)}
      <div class="chart-grid">${chartCard(t("matchingCoverage"), t("matchingCoverageDesc"), view.rows, state.basis, MATCHING, "rq1_selected", s)}
      ${chartCard(t("fileTimingTitle"), t("fileTimingDesc"), view.rows, state.basis, FILE_TIMING, "rq1_selected", s)}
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
    const scope = state.mode === "automatic" ? "a configuration-derived unit scope" : state.mode === "manual" ? "the manually specified folder scope" : state.mode === "included" ? "the no-folder-exclusion scope" : "the active custom scope";
    const scopeStatement = Array.isArray(view.dataset.languages) && view.dataset.languages.length ? `The discovery cohort was restricted to ${languages}. Repository-wide build and history evidence remained available during matching.` : "We used the unrestricted source-language discovery configuration for this run.";
    return `We pinned ${view.rows.length} ${view.rows.length === 1 ? "repository" : "repositories"} to recorded Git commits and analysed ${scope}. ${scopeStatement} Test candidates were statically discovered, and retained test files were matched to production modules using assertion and declaration evidence at ${basis}. We then compared test and module introduction commits using the reachable Git ancestry. We report one mutually exclusive matching and file-timing status per selected test file, with complete single-module matches as the primary RQ1 cohort and verified pairs as supplementary observations.`;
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
    const cohortNote = pending ? `<p class="note">${te("reportPending", {configured: languageLabel(view.data.configured.languages), selected: languageLabel(view.dataset.languages)})}</p>` : "";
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
    const context = t(chartOptions.dataset?.status === "partial" ? "partialRun" : selected ? "configuredObservation" : "publishedRun");
    const title = t(`${definition.id}.title`);
    const previewTitle = `${t("figure", {number: definition.number})} · ${title}`;
    const chart = figure && window.RQ1_CHARTS?.render(figure, {locale, ...chartOptions});
    const previewKey = `figure-${previewCharts.size}`;
    if (chart) previewCharts.set(previewKey, {figure, options: chartOptions, title: previewTitle});
    const chartAttrs = `data-figure-preview-key="${esc(previewKey)}" aria-haspopup="dialog" aria-label="${te("previewFigure", {title: previewTitle})}"`;
    const media = chart ? `<div class="figure-visualization" data-figure-interactive="${esc(previewKey)}">${chart}</div>` : `<div class="figure-placeholder"><strong>${te("figureUnavailable")}</strong><p>${te(figure?.available ? "figureJsonMissing" : figure?.stale ? "figureStale" : "figureNotSaved")}</p></div>`;
    const provenance = chart ? (figure.sourceKind === "summary-derived" ? te("chartSummaryDerived") : figure.sourceKind === "pinned-tree-derived" ? te("chartPinnedTree") : te("chartArchived")) : te("chartDataUnavailable");
    // Some browsers ignore local-file download attributes. The already
    // validated offline adapter provides the same chart values as a Blob.
    const directJson = figure?.sourceKind === "run-exported" && globalThis.location?.protocol !== "file:";
    const jsonDownload = chart ? (directJson && downloadLink(figure.dataSource || figure.dataSrc, t("downloadChartData")) || `<button type="button" class="button button-secondary figure-download" data-figure-json-key="${esc(previewKey)}">${te("downloadChartData")}</button>`) : "";
    return `<article class="figure-card" data-figure-id="${esc(definition.id)}"><div class="figure-card-body"><div class="title-row"><span class="badge">${te("figure", {number: definition.number})}</span><span class="muted">${esc(context)}</span></div><h3>${esc(title)}</h3><div class="figure-provenance"><span class="badge ${chart ? "badge-success" : "badge-neutral"}">${provenance}</span>${chart ? `<button type="button" class="button button-secondary figure-expand" ${chartAttrs}>${te("openInteractive")} ↗</button>` : ""}</div>${media}<p>${te(`${definition.id}.caption`)}</p><details class="figure-report"><summary>${te("figureReport")}</summary><p lang="en">${esc(definition.report)}</p></details><div class="figure-actions">${jsonDownload}${downloadLink(figure?.available ? figure.src : null, t("downloadPng"))}</div></div></article>`;
  }

  function downloadChartJson(key) {
    // Legacy charts have verified, derived data embedded in the offline adapter
    // rather than a separate archive member. Export that payload, not a claim
    // of an original run artifact and not a conversion of PNG pixels.
    const selection = previewCharts.get(key);
    const figure = selection?.figure;
    if (!figure?.data) return;
    const archived = figure.sourceKind === "run-exported";
    const payload = archived ? figure.data : {...figure.data, sourceKind: figure.sourceKind || figure.data.sourceKind};
    const blob = new Blob([JSON.stringify(payload, null, 2) + "\n"], {type: "application/json"});
    const href = URL.createObjectURL(blob);
    const anchor = document.createElement("a");
    anchor.href = href;
    const run = selection.options?.dataset?.id;
    anchor.download = archived ? (figure.dataSource || figure.dataSrc || `${figure.id}.json`).split("/").at(-1) :
      `${run ? run + "_" : ""}${figure.id}_${payload.sourceKind || "chart"}.json`;
    document.body.append(anchor);
    anchor.click();
    anchor.remove();
    setTimeout(() => URL.revokeObjectURL(href), 1000);
  }

  function partialFigures(data) {
    const hasEvidence = figure => figure.data || figure.available;
    const runs = (data?.partialRuns || []).filter(run => run.figures?.some(hasEvidence));
    if (!runs.length) return "";
    const selected = runs.find(run => run.id === state.partialId) || runs[0];
    state.partialId = selected.id;
    const fig = selected.figures.filter(hasEvidence).map(f => FIGURES.find(def => def.id === f.id)).filter(Boolean);
    const header = `<aside class="partial-run-card"><div><span class="badge badge-warning">${te("partialRun")}</span><h3>${te("partialRunsTitle")}</h3><p>${te("partialRunsDesc")}</p></div>${selectField("rq1-partial-run", t("reportRun"), runs.map(run => ({value:run.id,label:`${datasetTitle(run)} (${dateLabel(run.modifiedAt || run.completedAt)})`})), selected.id)}<div class="run-history-actions">${downloadLink(selected.runSource || (selected.runId ? `web/data/${selected.runId}/run.json` : null), t("downloadRun"))}${downloadLink(selected.source, t("openCsv"))}</div></aside>`;
    return header + `<div class="figure-grid partial-figure-grid">${fig.map(definition => figureCard(definition, selected.figures.find(f => f.id === definition.id), true, {dataset:selected,repo:"*",mode:null,basis:"primary"})).join("")}</div>`;
  }

  function renderFigures(view) {
    const dataset = view.dataset;
    const explanation = t(state.basis === "baseline" ? "figuresComparator" : "figuresPrimary");
    const options = {dataset,repo:state.repo,mode:state.mode,basis:state.basis};
    const cards = FIGURES.map((definition) => figureCard(definition, (dataset.figures || []).find((figure) => figure.id === definition.id), false, options));
    const configured = view.data.configured || {};
    const pending = configured.ready === false && !configured.partialRunId ? (configured.figures || []).find((figure) => figure.id === "languages" && (figure.data || figure.available)) : null;
    const pendingFigure = pending ? `<aside class="note"><strong>${te("pendingFigureTitle")}</strong><p>${te("pendingFigureDesc", {scope: `${basisLabel(configured.targetBasis)} · ${languageLabel(configured.languages)}`})}</p></aside><div class="figure-grid pending-figure">${figureCard(FIGURES[0], pending, true)}</div>` : "";
    return `<p class="section-subtitle">${esc(explanation)}</p><div class="data-banner-run"><span class="badge">${te("publishedFigures")}</span><strong>${esc(datasetTitle(dataset))}</strong><span>${esc(dateLabel(dataset.modifiedAt))}</span></div><div class="figure-grid interactive-figure-grid">${cards.join("")}</div>${pendingFigure}${partialFigures(view.data)}`;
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
    document.querySelectorAll("#figure-content [data-figure-json-key]").forEach(button => button.addEventListener("click", () => downloadChartJson(button.dataset.figureJsonKey)));
  }

  function render(data) {
    previewCharts.clear();
    const view = prepareView(data);
    setContent("data-banner", renderBanner(view, data));
    if (!view) {
      const empty = `<div class="empty-state"><h3>${te("awaitingOutput")}</h3><p>${te("awaitingOutputDesc")}</p></div>`;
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
