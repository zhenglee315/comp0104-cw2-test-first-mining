/* Local application shell: navigation, multilingual context, copy tools and data refresh. */
(() => {
  "use strict";
  const locales = new Set(["en", "th", "zh-CN"]);
  const words = {
    en: { all: "All languages", cohort: (language) => `${language} discovery cohort`, reading: "Reading saved data…", synced: "Data synced", updated: "Results updated", noData: "No saved analysis data", reloadFailed: "Could not reload generated data; retaining the previous snapshot.", refreshing: "Refreshing…", copy: "Copy English", copied: "Copied", copyFailed: "Select and copy", openNav: "Open navigation", closeNav: "Close navigation", noTimestamp: "Date unavailable" },
    th: { all: "ทุกภาษา", cohort: (language) => `กลุ่มการค้นพบการทดสอบ: ${language}`, reading: "กำลังอ่านข้อมูลที่บันทึก…", synced: "ซิงก์ข้อมูลแล้ว", updated: "อัปเดตผลลัพธ์แล้ว", noData: "ไม่มีข้อมูลการวิเคราะห์ที่บันทึกไว้", reloadFailed: "โหลดข้อมูลที่สร้างใหม่ไม่ได้ จึงแสดงข้อมูลเดิม", refreshing: "กำลังรีเฟรช…", copy: "คัดลอกภาษาอังกฤษ", copied: "คัดลอกแล้ว", copyFailed: "เลือกข้อความและคัดลอก", openNav: "เปิดเมนูนำทาง", closeNav: "ปิดเมนูนำทาง", noTimestamp: "ไม่ทราบวันที่" },
    "zh-CN": { all: "全部语言", cohort: (language) => `${language} 发现队列`, reading: "正在读取已保存数据…", synced: "数据已同步", updated: "结果已更新", noData: "尚无已保存的分析数据", reloadFailed: "无法重新读取生成的数据，保留上次快照。", refreshing: "正在刷新…", copy: "复制英文", copied: "已复制", copyFailed: "请选择并复制", openNav: "打开导航", closeNav: "关闭导航", noTimestamp: "日期不可用" },
  };
  const languageNames = { python: "Python", java: "Java", scala: "Scala", javascript: "JavaScript", typescript: "TypeScript", go: "Go", c: "C", cpp: "C++", rust: "Rust", dart: "Dart", kotlin: "Kotlin", r: "R" };
  let locale = "en";
  try { const saved = localStorage.getItem("wilson-rq1-locale"); if (locales.has(saved)) locale = saved; } catch (_) { /* file:// storage may be unavailable. */ }
  let displayed = null;
  let refreshInProgress = false;
  let flowDisplayed = window.RQ1_FLOW_DATA || null;
  let flowRefreshInProgress = false;
  let showingFlow = false;
  let previewOpener = null;
  let previewSelection = null;
  const byId = (id) => document.getElementById(id);

  function languageLabel(languages) {
    return Array.isArray(languages) && languages.length ? languages.map((x) => languageNames[x] || x).join(" + ") : words[locale].all;
  }

  function syncNote(data, updated = false) {
    const note = byId("refresh-note");
    if (!note) return;
    if (!data) { note.textContent = words[locale].noData; return; }
    const timestamp = new Date(data.generatedAt);
    let text;
    try {
      text = Number.isNaN(timestamp.getTime()) ? words[locale].noTimestamp : new Intl.DateTimeFormat(locale, { dateStyle: "short", timeStyle: "short", timeZone: "UTC" }).format(timestamp) + " UTC";
    } catch (_) { text = data.generatedAt || words[locale].noTimestamp; }
    const status = updated ? words[locale].updated : words[locale].synced;
    note.title = `${status} · ${text}`;
    // Full timestamp remains in the tooltip; the compact tools use the time
    // only, rather than allowing a full date to widen the research header.
    let shortTime = text;
    try {
      if (!Number.isNaN(timestamp.getTime())) shortTime = new Intl.DateTimeFormat(locale, {
        hour: "2-digit", minute: "2-digit", hour12: false, timeZone: "UTC"
      }).format(timestamp) + " UTC";
    } catch (_) { /* use the full fallback label */ }
    note.textContent = `${status} · ${shortTime}`;
  }

  function reportText(block) {
    const explicit = [...block.querySelectorAll("[data-report-text]")];
    const paragraphs = explicit.length ? explicit : [...block.querySelectorAll("p[lang='en'], p.report-text, p")];
    return paragraphs.map((element) => element.textContent.trim()).filter(Boolean).join("\n\n");
  }

  function enhanceReportBlocks() {
    document.querySelectorAll(".report-block").forEach((block) => {
      const button = block.querySelector(".copy-button, .copy-report");
      if (button) {
        if (button.classList.contains("copy-button") && !button.classList.contains("copied") &&
            button.textContent !== words[locale].copy && !button.dataset.copying) button.textContent = words[locale].copy;
        return;
      }
      if (!reportText(block)) return;
      const control = document.createElement("button");
      control.type = "button";
      control.className = "copy-button";
      control.textContent = words[locale].copy;
      block.append(control);
    });
  }

  async function copyReport(button) {
    const value = reportText(button.closest(".report-block"));
    let success = false;
    try {
      if (navigator.clipboard && window.isSecureContext) { await navigator.clipboard.writeText(value); success = true; }
    } catch (_) { /* fallback below */ }
    if (!success) {
      const area = document.createElement("textarea");
      area.value = value; area.style.position = "fixed"; area.style.top = "0"; area.style.left = "0"; area.style.opacity = "0";
      document.body.append(area); area.focus(); area.select();
      try { success = document.execCommand("copy"); } catch (_) { success = false; }
      area.remove(); button.focus({ preventScroll: true });
    }
    button.textContent = success ? words[locale].copied : words[locale].copyFailed;
    button.dataset.copying = "1";
    button.classList.toggle("copied", success);
    if (!success) { const p = button.closest(".report-block")?.querySelector("p"); if (p) { const range = document.createRange(); range.selectNodeContents(p); const selection = getSelection(); selection.removeAllRanges(); selection.addRange(range); } }
    setTimeout(() => { if (button.isConnected) { delete button.dataset.copying; button.textContent = words[locale].copy; button.classList.remove("copied"); } }, 1800);
  }

  function renderData(data, { updated = false } = {}) {
    displayed = data || null;
    const scope = byId("overview-config");
    if (scope) scope.textContent = words[locale].cohort(languageLabel(data?.configured?.languages));
    if (typeof window.renderRQ1Comparison === "function") window.renderRQ1Comparison(data, locale);
    if (typeof window.renderRQ1Results === "function") window.renderRQ1Results(data, locale);
    renderFlow();
    syncNote(data, updated);
    enhanceReportBlocks();
    window.enhanceRQ1Selects?.();
  }

  // Only the global research filter owns result selection; updating it must
  // refresh the report, conclusion and figure preview without resetting controls.
  window.addEventListener("rq1-selection", () => {
    const dialog = byId("figure-preview");
    if (dialog?.open) dialog.close();
    window.renderRQ1Results?.(displayed || window.RQ1_DATA || null, locale);
    renderFlow();
    enhanceReportBlocks();
    window.enhanceRQ1Selects?.();
  });

  function renderFlow() {
    if (showingFlow && typeof window.renderRQ1Flow === "function") {
      window.renderRQ1Flow(displayed || window.RQ1_DATA || null, flowDisplayed, locale);
      enhanceReportBlocks();
      window.enhanceRQ1Selects?.();
    }
  }

  function updateViewBreadcrumb() {
    const breadcrumb = byId("view-breadcrumb");
    const labels = { en: ["RQ1 research notebook", "Flow Explorer"], th: ["สมุดบันทึกการวิจัย RQ1", "สำรวจขั้นตอน"], "zh-CN": ["RQ1 研究笔记", "流程探索器"] };
    if (breadcrumb) breadcrumb.textContent = labels[locale][showingFlow ? 1 : 0];
  }

  function routeView() {
    const match = location.hash.match(/^#flow-explorer(?:\/([a-z-]+))?$/);
    const wasFlow = showingFlow;
    showingFlow = !!match;
    byId("main-content").hidden = showingFlow;
    byId("flow-explorer").hidden = !showingFlow;
    document.body.classList.toggle("flow-view-active", showingFlow);
    const skip = document.querySelector(".skip-link");
    if (skip) skip.href = showingFlow ? "#flow-explorer" : "#main-content";
    updateViewBreadcrumb();
    if (showingFlow) {
      activate("flow-explorer");
      renderFlow();
      if (match[1]) window.setRQ1FlowStep?.(match[1]);
      window.enhanceRQ1Selects?.();
      window.scrollTo({ top: 0, left: 0, behavior: "instant" });
    } else if (wasFlow) {
      const anchor = byId(location.hash.slice(1)) || byId("results");
      requestAnimationFrame(() => { anchor?.scrollIntoView({ block: "start", behavior: "instant" }); scrollSpy(); });
    } else scrollSpy();
  }

  function refreshFlowEvidence() {
    if (flowRefreshInProgress) return;
    flowRefreshInProgress = true;
    const script = document.createElement("script");
    const previous = flowDisplayed;
    script.src = `web/flow_data.js?refresh=${Date.now()}`;
    const finish = () => { script.remove(); flowRefreshInProgress = false; };
    script.onload = () => {
      const data = window.RQ1_FLOW_DATA;
      if (data && Array.isArray(data.repos)) {
        flowDisplayed = data;
        if (!previous || (data.digest || data.generatedAt) !== (previous.digest || previous.generatedAt)) renderFlow();
      }
      finish();
    };
    script.onerror = finish;
    document.head.append(script);
  }

  function displayPreview() {
    if (!previewSelection) return;
    const chart = byId("figure-preview-chart");
    const {figure,options} = previewSelection;
    const markup = window.RQ1_CHARTS?.render(figure, {locale, ...options, large:true});
    chart.hidden = !markup;
    chart.innerHTML = markup || "";
    if (markup) window.RQ1_CHARTS?.bind(chart);
    byId("figure-preview-error").hidden = !!markup;
    byId("figure-preview-scroll").scrollTo({ top: 0, left: 0, behavior: "instant" });
  }

  function openFigurePreview(trigger) {
    const dialog = byId("figure-preview");
    const selection = window.getRQ1FigurePreview?.(trigger.dataset.figurePreviewKey || trigger.dataset.figureInteractive);
    if (!dialog || !selection?.figure) return;
    previewOpener = trigger;
    byId("figure-preview-title").textContent = selection.title;
    previewSelection = selection;
    if (!dialog.open) dialog.showModal();
    displayPreview();
    document.body.classList.add("figure-preview-open");
    byId("figure-preview-close").focus({ preventScroll: true });
  }

  function bindFigurePreview() {
    const dialog = byId("figure-preview");
    if (!dialog) return;
    // Delegation also covers previews rebuilt after a run, filter or locale changes.
    document.addEventListener("click", (event) => {
      const trigger = event.target.closest?.("[data-figure-preview-key]") ||
        (!event.target.closest?.("button,a,input,select,summary,[role='button'],[tabindex]") && event.target.closest?.("[data-figure-interactive]"));
      if (trigger) { event.preventDefault(); openFigurePreview(trigger); }
    });
    byId("figure-preview-close").addEventListener("click", () => dialog.close());
    dialog.addEventListener("click", (event) => { if (event.target === dialog) dialog.close(); });
    dialog.addEventListener("close", () => {
      document.body.classList.remove("figure-preview-open");
      byId("figure-preview-chart").hidden = true;
      byId("figure-preview-chart").replaceChildren();
      previewSelection = null;
      if (previewOpener?.isConnected) previewOpener.focus({ preventScroll: true });
      previewOpener = null;
    });
  }

  function setLocale(next) {
    if (!locales.has(next)) return;
    locale = next;
    document.documentElement.lang = locale;
    try { localStorage.setItem("wilson-rq1-locale", locale); } catch (_) { /* no storage */ }
    if (typeof window.renderRQ1Shell === "function") window.renderRQ1Shell(locale);
    if (previewSelection && byId("figure-preview").open) displayPreview();
    const select = byId("language-select");
    if (select) select.value = locale;
    if (typeof window.renderRQ1Methodology === "function") window.renderRQ1Methodology(locale);
    renderData(displayed || window.RQ1_DATA || null);
    updateNavigationLabel();
    updateViewBreadcrumb();
    window.enhanceRQ1Selects?.();
  }

  /* Reload data.js via script so the site also works when opened directly with file://. */
  function refreshData(manual = false) {
    refreshFlowEvidence();
    if (refreshInProgress) return;
    refreshInProgress = true;
    const control = byId("refresh-button");
    const note = byId("refresh-note");
    if (manual && control) control.disabled = true;
    if (manual && note) note.textContent = words[locale].refreshing;
    const script = document.createElement("script");
    const previous = displayed;
    script.src = `web/data.js?refresh=${Date.now()}`;
    const finish = () => { script.remove(); refreshInProgress = false; if (control) control.disabled = false; };
    script.onload = () => {
      const data = window.RQ1_DATA;
      if (data && Array.isArray(data.datasets)) {
        if (!previous || (data.digest || data.generatedAt) !== (previous.digest || previous.generatedAt)) renderData(data, { updated: true });
        else { displayed = data; syncNote(data); }
      } else if (manual && note) { note.textContent = words[locale].reloadFailed; window.RQ1_DATA = previous; }
      finish();
    };
    script.onerror = () => { window.RQ1_DATA = previous; if (manual && note) note.textContent = words[locale].reloadFailed; finish(); };
    document.head.append(script);
  }

  const menu = byId("menu-toggle");
  const backdrop = byId("mobile-backdrop");
  function updateNavigationLabel() {
    if (!menu) return;
    const open = document.body.classList.contains("nav-open");
    menu.setAttribute("aria-expanded", String(open));
    menu.setAttribute("aria-label", open ? words[locale].closeNav : words[locale].openNav);
  }
  function setNav(open) { document.body.classList.toggle("nav-open", open); if (backdrop) backdrop.hidden = !open; updateNavigationLabel(); }
  const navLinks = [...document.querySelectorAll(".nav-links a[href^='#']")];
  // Scroll tracking follows the actual document, not a second copy of the
  // sidebar order. Flow Explorer has its own view and is not a scroll target.
  const sections = [...document.querySelectorAll("#main-content > section[id]")]
    .filter((section) => navLinks.some((link) => link.hash === `#${section.id}`));
  function activate(id) {
    navLinks.forEach((link) => {
      const active = link.hash === `#${id}`;
      link.classList.toggle("active", active);
      if (active) link.setAttribute("aria-current", "location"); else link.removeAttribute("aria-current");
    });
  }
  let scrollScheduled = false;
  function stickyHeaderOffset() {
    const header = document.querySelector(".research-header");
    return header && getComputedStyle(header).position === "sticky"
      ? Math.ceil(header.getBoundingClientRect().height) + 12 : 12;
  }
  function updateHeaderOffset() {
    document.documentElement.style.setProperty("--rq1-header-height", stickyHeaderOffset()+"px");
  }
  function updateMobileNavPosition() {
    const header = document.querySelector(".research-header");
    const floating = window.innerWidth <= 790 && header &&
      header.getBoundingClientRect().top < -5;
    document.body.classList.toggle("nav-trigger-floating", Boolean(floating));
  }
  function scrollSpy() {
    if (scrollScheduled) return;
    scrollScheduled = true;
    requestAnimationFrame(() => {
      scrollScheduled = false;
      updateMobileNavPosition();
      if (showingFlow) { activate("flow-explorer"); return; }
      let current = sections[0];
      for (const section of sections) if (section.getBoundingClientRect().top <= stickyHeaderOffset()+28) current = section; else break;
      // The final section may be too short to reach the sticky header.
      const page = document.scrollingElement;
      if (page && page.scrollHeight > page.clientHeight &&
          page.scrollHeight - page.clientHeight - page.scrollTop <= 2) current = sections.at(-1);
      if (current) activate(current.id);
    });
  }

  function start() {
    const researchHeader = document.querySelector(".research-header");
    if (researchHeader && typeof ResizeObserver === "function") {
      new ResizeObserver(updateHeaderOffset).observe(researchHeader);
    }
    addEventListener("resize",updateHeaderOffset);
    updateHeaderOffset();
    byId("language-select")?.addEventListener("change", (event) => setLocale(event.target.value));
    byId("refresh-button")?.addEventListener("click", () => refreshData(true));
    bindFigurePreview();
    menu?.addEventListener("click", () => setNav(!document.body.classList.contains("nav-open")));
    backdrop?.addEventListener("click", () => setNav(false));
    navLinks.forEach((link) => link.addEventListener("click", () => { activate(link.hash.slice(1)); setNav(false); }));
    window.addEventListener("scroll", scrollSpy, { passive: true });
    window.addEventListener("resize", () => { if (window.innerWidth > 790) setNav(false); scrollSpy(); });
    document.addEventListener("keydown", (event) => { if (event.key === "Escape") setNav(false); });
    document.addEventListener("click", (event) => { const button = event.target.closest?.(".copy-button"); if (button && button.closest(".report-block")) copyReport(button); });
    const observer = new MutationObserver(enhanceReportBlocks);
    for (const id of ["conclusion-content", "report-content", "figure-content", "flow-explorer-content"]) { const node = byId(id); if (node) observer.observe(node, { childList: true, subtree: true }); }
    setLocale(locale);
    window.addEventListener("hashchange", routeView);
    routeView();
    // Rendering saved data creates the stage anchors and changes chapter
    // heights. Re-align an initial deep link after the page has fully loaded
    // instead of relying on the browser's pre-render anchor position.
    const initialHash = location.hash;
    const initialAnchor = byId(initialHash.slice(1));
    if (initialAnchor && (sections.includes(initialAnchor) ||
        initialAnchor.id === "method-comparison" || /^rq1-stage-[1-4]$/.test(initialAnchor.id))) {
      const align = () => requestAnimationFrame(() => {
        if (!showingFlow && location.hash === initialHash) {
          updateHeaderOffset();
          byId(initialHash.slice(1))?.scrollIntoView({ block: "start", behavior: "instant" });
          scrollSpy();
        }
      });
      if (document.readyState === "complete") align();
      else window.addEventListener("load", align, { once: true });
    }
    scrollSpy();
    window.setInterval(() => { if (!document.hidden) refreshData(false); }, 30000);
    document.addEventListener("visibilitychange", () => { if (!document.hidden) refreshData(false); });
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start, { once: true }); else start();
})();
