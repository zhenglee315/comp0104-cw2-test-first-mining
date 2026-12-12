(() => {
  "use strict";

  const model = window.RQ1_HYBRID_FLOW_DATA;
  const dictionaries = window.RQ1_HYBRID_FLOW_I18N;
  const dataset = model.latest(window.RQ1_DATA);
  const byId = id => document.getElementById(`flow-${id}`);
  const motion = window.matchMedia("(prefers-reduced-motion: reduce)");
  const stacked = window.matchMedia("(max-width: 930px)");
  const languageKey = "wilson-rq1-locale";
  const headlineTimings = ["before", "same", "after"];
  const timings = [...headlineTimings, "unclear", "history_unresolved"];
  const provenance = ["assertionOnly", "heuristicOnly", "both"];
  const methodKeys = ["assertion", "heuristic", "hybrid"];
  const workflows = {
    ...window.RQ1_FLOW_METHODS,
    hybrid: {
      stageNodes: { discover: "mergePaths", pair: "mergePairs", time: "decision" },
      stages: {
        pin: "discover", discoverSyntax: "discover", discoverPaths: "discover", mergePaths: "discover",
        assertionPair: "pair", namePair: "pair", mergePairs: "pair", lineageTime: "time",
        primaryTime: "time", decision: "time", useBefore: "time", keepPrimary: "time", pairTiming: "time"
      }
    }
  };
  let locale = "en";
  let method = "hybrid";
  let selectedNode = "mergePaths";
  let timingView = "git";
  let measurement = null;
  let playback = "idle";
  let followPlayback = false;
  let preferredScope;
  let preferredBasis;
  const example = window.RQ1_FLOW_EXAMPLE_PLAYER.create({
    motion,
    onComplete: advancePlayback,
    onManual: interruptPlayback
  });

  try {
    const saved = localStorage.getItem(languageKey);
    if (Object.hasOwn(dictionaries, saved)) locale = saved;
  } catch (_) { /* Some file:// contexts restrict storage. */ }

  const copy = () => dictionaries[locale];
  const activeFlow = () => workflows[method];
  const nodeText = key => activeFlow().nodes?.[locale][key] ?? copy().nodes[key];
  const nodeOrder = () => Object.keys(activeFlow().stages);
  const currentStage = () => activeFlow().stages[selectedNode];
  const escape = value => String(value).replace(/[&<>"']/g, char => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
  })[char]);
  const number = value => value == null ? "—" : new Intl.NumberFormat(locale).format(value);
  const percentage = value => new Intl.NumberFormat(locale, { style: "percent", maximumFractionDigits: 1 }).format(value);
  const scopeLabel = value => copy()[{ included: "scopeIncluded", automatic: "scopeAutomatic", manual: "scopeManual" }[value]];
  const basisLabel = value => copy()[value === "origin" ? "basisOrigin" : "basisSnapshot"];
  const selectedResult = () => measurement?.comparison[method];
  const changedPairs = transitions => timings.reduce((sum, source) => sum + timings.reduce(
    (subtotal, destination) => subtotal + (source === destination ? 0 : transitions[source][destination]), 0
  ), 0);

  function fillOptions(control, values, current, label) {
    control.replaceChildren(...values.map(value => new Option(label(value), value)));
    control.disabled = values.length === 0;
    if (values.includes(current)) control.value = current;
  }

  function refreshSelectors() {
    const repoField = byId("repo");
    const scopeField = byId("scope");
    const basisField = byId("basis");
    fillOptions(repoField, model.repos(dataset), repoField.value, value => value);
    const modes = model.modes(dataset, repoField.value);
    const active = dataset?.rows.find(row => row?.repo === repoField.value && row.active)?.mode;
    const scope = modes.includes(preferredScope) ? preferredScope : modes.includes(active) ? active : modes[0];
    const bases = model.bases(dataset, repoField.value, scope);
    const basis = bases.includes(preferredBasis) ? preferredBasis :
      bases.includes(dataset?.targetBasis) ? dataset.targetBasis : bases[0];
    measurement = model.read(dataset, repoField.value, scope, basis);

    const methodField = byId("method");
    fillOptions(methodField, methodKeys, method, key => copy()[key]);
    for (const option of methodField.options) {
      const result = measurement?.comparison[option.value];
      if (result?.git && result.tests !== null && result.pairs !== null) continue;
      if (measurement) {
        option.disabled = true;
        option.textContent += ` · ${copy().methodPending}`;
      }
    }
    if (methodField.selectedOptions[0]?.disabled) {
      switchMethod("hybrid");
      methodField.value = method;
    }

    const standalone = method === "heuristic";
    fillOptions(scopeField, standalone ? ["standalone"] : modes, standalone ? "standalone" : scope,
      value => standalone ? copy().standaloneScope : scopeLabel(value) ?? value);
    fillOptions(basisField, standalone ? ["snapshot"] : bases, standalone ? "snapshot" : basis,
      value => standalone ? copy().pinnedBasis : basisLabel(value));
    if (standalone) {
      scopeField.disabled = true;
      basisField.disabled = true;
    }
    if (!selectedResult()?.pr) timingView = "git";
  }

  function renderArchive() {
    const archive = byId("archive");
    archive.replaceChildren();
    if (dataset) {
      const run = document.createElement("strong");
      run.textContent = dataset.runId;
      const date = document.createElement("time");
      date.dateTime = dataset.completedAt;
      date.textContent = new Intl.DateTimeFormat(locale, { dateStyle: "medium", timeZone: "UTC" }).format(new Date(dataset.completedAt));
      archive.append(copy().archive, run, date);
    }
    const archiveLink = byId("archive-link");
    const summary = dataset?.summarySource;
    const validSource = typeof summary === "string" && /^web\/data\/\d{4}_\d{2}_\d{2}_v\d{3,}\/summary\.json$/.test(summary);
    archiveLink.hidden = !validSource;
    if (validSource) archiveLink.href = summary;
    const pin = byId("pin");
    pin.replaceChildren();
    if (measurement) {
      const code = document.createElement("code");
      code.textContent = measurement.sha.slice(0, 12);
      code.title = measurement.sha;
      pin.append(copy().pinnedCommit, code);
    }
    const notice = byId("notice");
    notice.hidden = Boolean(measurement);
    notice.textContent = dataset ? copy().missingData : copy().missingRun;
  }

  function card(key, className = "") {
    const node = nodeText(key);
    const diamond = key === "decision" ? '<svg viewBox="0 0 380 120" preserveAspectRatio="none" aria-hidden="true"><polygon points="190,1 378,60 190,119 2,60"/></svg>' : "";
    const hint = node.hint ? `<span>${escape(node.hint)}</span>` : "";
    return `<button type="button" class="hf-node ${className}" data-node="${key}" aria-controls="flow-node-detail flow-node-example" aria-pressed="${key === selectedNode}">${diamond}<strong>${escape(node.label)}</strong>${hint}</button>`;
  }

  function route(kind, destinations, branches = false) {
    const paths = {
      split: ["M500 0 V13 H250 V32", "M500 0 V13 H750 V32"],
      merge: ["M250 0 V19 H500 V32", "M750 0 V19 H500 V32"],
      straight: ["M500 0 V32"]
    };
    const routing = paths[kind].map((path, index) => {
      const target = destinations[index] ?? destinations[0];
      return `<path class="hf-trail" data-to="${target}" d="${path}"/><path class="hf-pulse" data-to="${target}" d="${path}" pathLength="100"/>`;
    }).join("");
    const labels = branches ? `<span class="hf-branch-label">${escape(copy().yes)}</span><span class="hf-branch-label">${escape(copy().no)}</span>` : "";
    return `<div class="hf-route hf-route-${kind}" aria-hidden="true"><svg viewBox="0 0 1000 32" preserveAspectRatio="none">${routing}</svg>${labels}</div>`;
  }

  function stageSection(stage, step, content) {
    return `<section class="hf-stage" aria-labelledby="flow-stage-${stage}">
      <h3 class="hf-stage-label" id="flow-stage-${stage}"><span>${step} · ${escape(copy()[stage])}</span><small data-stage-count="${stage}"></small></h3>
      ${content}</section>`;
  }

  function splitStage(stage, step, lhs, rhs, join, tail = "") {
    return stageSection(stage, step, `${route("split", [lhs, rhs])}
      <div class="hf-lanes">${card(lhs)}${card(rhs)}</div>
      ${route("merge", [join])}${card(join, join === "decision" ? "hf-decision" : "hf-center")}${tail}`);
  }

  function divider(targets) {
    return `<div class="hf-divider">${route("straight", targets)}</div>`;
  }

  function renderDiagram() {
    const { stageNodes, stages } = activeFlow();
    const stageEntries = Object.entries(stageNodes);
    const ordered = nodeOrder();
    let diagram = card("pin", "hf-center");
    if (method === "hybrid") {
      diagram += splitStage("discover", "01", "discoverSyntax", "discoverPaths", "mergePaths") + divider(["assertionPair namePair"]) +
        splitStage("pair", "02", "assertionPair", "namePair", "mergePairs") + divider(["lineageTime primaryTime"]) +
        splitStage("time", "03", "lineageTime", "primaryTime", "decision", route("split", ["useBefore", "keepPrimary"], true) +
          `<div class="hf-lanes">${card("useBefore")}${card("keepPrimary")}</div>` + route("merge", ["pairTiming"]) + card("pairTiming", "hf-center"));
    } else {
      diagram += stageEntries.map(([stage], index) => {
        const nodes = ordered.filter(key => key !== "pin" && stages[key] === stage);
        const cards = nodes.map(key => route("straight", [key]) + card(key, "hf-center")).join("");
        return (index ? divider([nodes[0]]) : "") + stageSection(stage, `0${index + 1}`, cards);
      }).join("");
    }
    byId("diagram").innerHTML = diagram;
    byId("stage-nav").innerHTML = Object.entries(stageNodes).map(([stage, key]) =>
      `<button type="button" class="hf-stage-jump" data-stage-node="${key}" aria-controls="flow-node-detail flow-node-example">
        <span>${escape(copy()[stage])}</span>
        <span class="hf-stage-track" aria-hidden="true"><span></span></span>
      </button>`).join("");
  }

  function entries(keys, values, colored = false) {
    return keys.map(key => measure(copy()[key], values?.[key], colored ? key : "")).join("");
  }

  function measure(label, value, color = "") {
    const key = color ? `<span class="hf-key" aria-hidden="true" style="background:var(--hf-${color})"></span>` : "";
    return `<div class="hf-measure"><dt>${key}${escape(label)}</dt><dd>${escape(number(value))}</dd></div>`;
  }

  function updateDetail({ animate = false } = {}) {
    const words = copy();
    const node = nodeText(selectedNode);
    const result = selectedResult();
    let values = "";
    if (measurement && method === "hybrid") {
      if (selectedNode === "mergePaths") values = entries(provenance, measurement.discovery, true) + measure(words.testFiles, measurement.discovery.total);
      if (selectedNode === "mergePairs") values = entries(provenance, measurement.pairing, true) + measure(words.pairs, measurement.pairing.total) + measure(words.unlinked, measurement.pairing.unlinkedTests);
      if (["decision", "pairTiming", "useBefore", "keepPrimary"].includes(selectedNode)) {
        values = measure(words.supplement, measurement[timingView].supplement) + measure(words.pairs, result.pairs);
        if (timingView === "pr") values += measure(words.changedPairs, changedPairs(measurement.pr.transitions));
      }
    } else if (result) {
      if (["discoverSyntax", "discoverPaths"].includes(selectedNode)) values = measure(words.testFiles, result.tests);
      if (["verifiedPairs", "heuristicPair"].includes(selectedNode)) values = measure(words.pairs, result.pairs);
      if (["lineageOrder", "primaryOrder"].includes(selectedNode)) values = entries(timings, result[timingView], true);
    }
    byId("node-detail").innerHTML = `<h3 tabindex="-1">${escape(node.label)}</h3><p>${escape(node.detail)}</p>`;
    const counts = byId("node-values");
    counts.hidden = !values;
    counts.innerHTML = values ? `<dl>${values}</dl>` : "";
    example.show({
      method,
      key: selectedNode,
      title: node.label,
      language: locale,
      basis: byId("basis").value,
      timing: timingView,
      autoplay: animate || playback === "playing",
      restart: animate
    });
    const diagram = byId("diagram");
    for (const button of diagram.querySelectorAll("[data-node]")) {
      button.setAttribute("aria-pressed", String(button.dataset.node === selectedNode));
    }
    for (const path of diagram.querySelectorAll("[data-to]")) {
      path.classList.toggle("hf-route-active", path.dataset.to.split(" ").includes(selectedNode));
    }
    const order = nodeOrder();
    const position = order.indexOf(selectedNode);
    const { stages } = activeFlow();
    for (const button of byId("stage-nav").querySelectorAll("[data-stage-node]")) {
      const stage = stages[button.dataset.stageNode];
      const steps = order.filter(key => stages[key] === stage);
      const shown = steps.filter(key => order.indexOf(key) <= position).length;
      button.setAttribute("aria-pressed", String(stage === currentStage()));
      button.style.setProperty("--hf-stage-progress", shown / steps.length);
    }
    updatePlaybackControls();
  }

  function share(count, total) {
    if (count == null || !total) return "—";
    const part = count / total;
    return `<span class="hf-share" title="${escape(copy().beforeTooltip)}"><span class="hf-share-track" aria-hidden="true"><span class="hf-share-fill" style="width:${100 * part}%"></span></span><span>${escape(number(count))} / ${escape(number(total))} · ${escape(percentage(part))}</span></span>`;
  }

  function partition(title, keys, counts, extra = "") {
    const total = keys.reduce((sum, key) => sum + counts[key], 0);
    const segments = total ? keys.filter(key => counts[key] > 0).map(key =>
      `<span class="hf-segment" style="width:${100 * counts[key] / total}%;background:var(--hf-${key})"></span>`).join("") : "";
    return `<article><h3>${escape(title)}</h3><div class="hf-segments" aria-hidden="true">${segments}</div><dl>${entries(keys, counts, true)}${extra}</dl></article>`;
  }

  function updateNumber(element, value) {
    const next = number(value);
    if (element.textContent === next) return;
    const wasVisible = element.textContent !== "";
    element.textContent = next;
    if (wasVisible && !motion.matches) {
      element.animate([{ opacity: .55, transform: "translateY(3px)" }, { opacity: 1, transform: "none" }], {
        duration: 230, easing: "ease-out"
      });
    }
  }

  function renderOverview(result, timing) {
    byId("totals").hidden = !result;
    const timingLink = byId("timing-link");
    timingLink.hidden = !result;
    timingLink.textContent = copy()[timingView];
    if (!result) return;
    updateNumber(byId("total-tests"), result.tests);
    updateNumber(byId("total-pairs"), result.pairs);
    const counts = byId("timing-counts");
    if (!counts.childElementCount) {
      counts.innerHTML = headlineTimings.map(key => `<div class="hf-timing-metric" data-outcome="${key}">
        <dt></dt>
        <dd><strong></strong> <span class="hf-timing-share"></span>
          <span class="hf-timing-meter" aria-hidden="true"><span></span></span>
        </dd>
      </div>`).join("");
    }
    for (const metric of counts.children) {
      const key = metric.dataset.outcome;
      const value = timing?.[key];
      const share = value == null || !result.pairs ? null : value / result.pairs;
      metric.querySelector("dt").textContent = copy()[key];
      updateNumber(metric.querySelector("strong"), value);
      const label = metric.querySelector(".hf-timing-share");
      label.textContent = share == null ? "" : percentage(share);
      label.title = copy().pairShare;
      metric.querySelector(".hf-timing-meter").hidden = share == null;
      metric.style.setProperty("--hf-timing-share", share ?? 0);
    }
  }

  function renderEvidence() {
    const words = copy();
    const result = selectedResult();
    const switcher = byId("timing-switch");
    for (const button of switcher.querySelectorAll("[data-timing]")) {
      button.disabled = !result?.[button.dataset.timing];
      button.setAttribute("aria-pressed", button.dataset.timing === timingView);
      button.title = button.dataset.timing === "pr" && !result?.pr ? words.noPR : "";
    }
    const timing = result?.[timingView];
    renderOverview(result, timing);
    const stageCounts = result ? { discover: `${number(result.tests)} ${words.testFiles}`,
      pair: `${number(result.pairs)} ${words.pairs}`, time: `${number(timing?.before)} ${words.before}` } : {};
    for (const element of byId("diagram").querySelectorAll("[data-stage-count]")) element.textContent = stageCounts[element.dataset.stageCount] ?? "";

    if (!measurement) {
      byId("comparison").innerHTML = `<p class="hf-comparison-note">${escape(words.missingData)}</p>`;
      byId("breakdown").replaceChildren();
      return;
    }
    const headers = [words.method, words.testFiles, words.pairs, words.beforeShare];
    const rows = methodKeys.map(key => {
      const row = measurement.comparison[key];
      return `<tr${key === method ? ' class="hf-method-current"' : ""}><th scope="row"${key === method ? ' aria-current="true"' : ""}>${escape(words[key])}</th><td>${number(row.tests)}</td><td>${number(row.pairs)}</td><td>${share(row[timingView]?.before, row.pairs)}</td></tr>`;
    }).join("");
    const context = method === "heuristic" ? words.standaloneComparison
      .replace("{scope}", scopeLabel(measurement.mode)).replace("{basis}", basisLabel(measurement.basis)) : "";
    const notes = [context, result.pr ? "" : words.noPR, result.pairs === 0 ? words.noLinks : ""]
      .filter(Boolean).map(note => `<p class="hf-comparison-note">${escape(note)}</p>`).join("");
    byId("comparison").innerHTML = `<div class="hf-comparison-scroll"><table class="hf-comparison-table" aria-labelledby="flow-compare-title">
      <thead><tr>${headers.map(header => `<th scope="col">${escape(header)}</th>`).join("")}</tr></thead><tbody>${rows}</tbody></table></div>${notes}`;
    let methodCards = "";
    let timingNotes = "";
    if (method === "hybrid") {
      const { discovery, pairing } = measurement;
      methodCards = partition(words.discoverySources, provenance, discovery) +
        partition(words.pairSources, provenance, pairing, measure(words.unlinked, pairing.unlinkedTests));
      timingNotes = measure(words.supplement, measurement[timingView].supplement);
      if (timingView === "pr") timingNotes += measure(words.changedPairs, changedPairs(measurement.pr.transitions));
    }
    byId("breakdown").innerHTML = timing ? `<div class="hf-breakdown${methodCards ? "" : " hf-breakdown-single"}">
      ${methodCards}${partition(words.timingBreakdown, timings, timing, timingNotes)}</div>` : "";
  }

  function updateFilterToggle() {
    const hidden = byId("filters").hidden;
    byId("filter-toggle").setAttribute("aria-expanded", String(!hidden));
    byId("filter-toggle-label").textContent = copy()[hidden ? "showFilters" : "hideFilters"];
    const context = byId("filter-context");
    context.hidden = !hidden || !measurement;
    context.textContent = measurement ? `${measurement.repo} · ${copy()[method]}` : "";
  }

  function localize() {
    document.documentElement.lang = locale;
    const methodLabel = copy()[method];
    document.title = copy().pageTitle.replace("{method}", methodLabel);
    byId("language").value = locale;
    for (const element of document.querySelectorAll("[data-flow-text]")) {
      element.textContent = copy()[element.dataset.flowText].replace("{method}", methodLabel);
    }
    for (const link of document.querySelectorAll("[data-method-source]")) link.hidden = link.dataset.methodSource !== method;
    updateFilterToggle();
  }

  function render({ animate = false } = {}) {
    refreshSelectors();
    localize();
    renderArchive();
    renderDiagram();
    renderEvidence();
    updateDetail({ animate });
  }

  function updatePlaybackControls() {
    const labels = example.ui[locale];
    const playbackNodes = nodeOrder();
    const index = playbackNodes.indexOf(selectedNode);
    const [previous, play, next] = ["prev", "play", "next"].map(byId);
    previous.disabled = index === 0;
    next.disabled = index === playbackNodes.length - 1;
    for (const [button, key, label] of [[previous, "prev", labels.previous], [next, "next", labels.next]]) {
      byId(`${key}-label`).textContent = label;
      button.title = label;
      button.setAttribute("aria-label", label);
    }
    play.disabled = motion.matches;
    play.title = motion.matches ? copy().motionReduce : "";
    const playing = playback === "playing";
    byId("play-icon").textContent = playing ? "Ⅱ" : playback === "ended" ? "↻" : "▶";
    byId("play-label").textContent = playback === "paused" ? labels.resume :
      copy()[playing ? "pause" : playback === "ended" ? "replay" : "play"];
    const progress = `${number(index + 1)} / ${number(playbackNodes.length)}`;
    if (byId("progress").textContent !== progress) byId("progress").textContent = progress;
    document.body.dataset.motion = playback;
  }

  function interruptPlayback() {
    if (playback === "playing" || playback === "paused") {
      playback = "manual";
      updatePlaybackControls();
    }
  }

  function advancePlayback() {
    if (playback !== "playing") return;
    const playbackNodes = nodeOrder();
    const next = playbackNodes[playbackNodes.indexOf(selectedNode) + 1];
    if (next) {
      selectedNode = next;
      updateDetail({ animate: true });
      if (followPlayback && !stacked.matches) revealActiveNode();
    } else {
      playback = "ended";
      updatePlaybackControls();
    }
  }

  function togglePlayback() {
    if (motion.matches) return;
    if (playback === "playing") {
      playback = "paused";
      example.pause();
      updatePlaybackControls();
      return;
    }
    const startOver = playback === "idle" || playback === "ended";
    playback = "playing";
    followPlayback = true;
    if (startOver) {
      selectedNode = nodeOrder()[0];
      updateDetail({ animate: true });
    } else {
      example.play();
      updatePlaybackControls();
    }
    revealActiveNode();
  }

  function selectNode(key) {
    if (!Object.hasOwn(activeFlow().stages, key)) return;
    playback = "manual";
    selectedNode = key;
    updateDetail({ animate: true });
  }

  function switchMethod(next) {
    const stage = currentStage();
    method = next;
    selectedNode = activeFlow().stageNodes[stage];
    playback = "idle";
  }

  function revealInspector(focus = false) {
    if (!stacked.matches) return;
    const detail = byId("node-detail");
    const demo = byId("node-example");
    const offset = Number.parseFloat(getComputedStyle(detail).scrollMarginTop);
    const detailFits = demo.getBoundingClientRect().bottom - detail.getBoundingClientRect().top + offset <= innerHeight;
    const anchor = detailFits ? detail : demo;
    if (focus) anchor.querySelector("[tabindex='-1']").focus({ preventScroll: true });
    anchor.scrollIntoView({ block: "start", behavior: motion.matches ? "auto" : "smooth" });
  }

  function revealActiveNode() {
    if (stacked.matches) {
      revealInspector();
      return;
    }
    const node = byId("diagram").querySelector('[aria-pressed="true"]');
    const bounds = node.getBoundingClientRect();
    const visibleTop = Math.max(diagramHeading.getBoundingClientRect().bottom, toolbar.offsetHeight);
    if (bounds.top < visibleTop || bounds.bottom > innerHeight - 12) {
      node.scrollIntoView({ block: "center", behavior: motion.matches ? "auto" : "smooth" });
    }
  }

  function step(offset) {
    const focused = document.activeElement;
    const playbackNodes = nodeOrder();
    selectNode(playbackNodes[playbackNodes.indexOf(selectedNode) + offset]);
    if (focused?.disabled) byId(offset < 0 ? "next" : "prev").focus({ preventScroll: true });
    revealActiveNode();
  }

  byId("language").addEventListener("change", event => {
    if (!Object.hasOwn(dictionaries, event.target.value)) return;
    locale = event.target.value;
    try { localStorage.setItem(languageKey, locale); } catch (_) { /* See storage read above. */ }
    render();
  });
  byId("method").addEventListener("change", event => {
    const next = event.target.value;
    if (!methodKeys.includes(next) || next === method || event.target.selectedOptions[0]?.disabled) return;
    switchMethod(next);
    render({ animate: true });
  });
  byId("repo").addEventListener("change", () => render());
  byId("scope").addEventListener("change", event => {
    preferredScope = event.target.value;
    render();
  });
  byId("basis").addEventListener("change", event => {
    preferredBasis = event.target.value;
    render();
  });
  byId("filter-toggle").addEventListener("click", () => {
    const filters = byId("filters");
    filters.hidden = !filters.hidden;
    updateFilterToggle();
    if (!filters.hidden && toolbar.getBoundingClientRect().top < 0) {
      toolbar.scrollIntoView({ block: "start" });
    }
  });
  byId("diagram").addEventListener("click", event => {
    const node = event.target.closest("[data-node]");
    if (!node) return;
    selectNode(node.dataset.node);
    revealInspector(true);
  });
  byId("stage-nav").addEventListener("click", event => {
    const stage = event.target.closest("[data-stage-node]");
    if (!stage) return;
    selectNode(stage.dataset.stageNode);
    revealActiveNode();
  });
  byId("timing-switch").addEventListener("click", event => {
    const target = event.target.closest("[data-timing]")?.dataset.timing;
    if (!selectedResult()?.[target]) return;
    timingView = target;
    renderEvidence();
    updateDetail();
  });
  byId("prev").addEventListener("click", () => step(-1));
  byId("next").addEventListener("click", () => step(1));
  byId("play").addEventListener("click", togglePlayback);
  function stopFollowing() { followPlayback = false; }
  window.addEventListener("wheel", stopFollowing, { passive: true });
  window.addEventListener("touchmove", stopFollowing, { passive: true });
  motion.addEventListener("change", event => {
    if (event.matches) interruptPlayback();
    updatePlaybackControls();
  });
  const toolbar = document.querySelector(".hf-toolbar");
  const diagramHeading = document.querySelector(".hf-diagram-heading");
  const panel = document.querySelector(".hf-flow-panel");
  const inspector = document.querySelector(".hf-inspector");
  function orderInspector() {
    if (stacked.matches === (inspector.parentElement === panel)) return;
    const focused = document.activeElement;
    if (stacked.matches) byId("diagram").before(inspector);
    else panel.after(inspector);
    if (inspector.contains(focused)) focused.focus({ preventScroll: true });
  }
  stacked.addEventListener("change", orderInspector);
  orderInspector();
  const layoutObserver = new ResizeObserver(() => {
    document.body.style.setProperty("--hf-toolbar-height", `${toolbar.offsetHeight}px`);
    document.body.style.setProperty("--hf-transport-height", `${diagramHeading.offsetHeight}px`);
  });
  layoutObserver.observe(toolbar);
  layoutObserver.observe(diagramHeading);
  render();
})();
