/* Compare methods on the identical saved file cohort. Never impute missing measurements. */
(() => {
  "use strict";
  const MODES = ["included", "automatic", "manual", "active"];
  const METHODS = ["primary", "baseline"];
  const MATCH_PRIMARY = { single: "rq1_matched", multiple: "rq1_multiple_modules", review: "rq1_review_required", ambiguous: "rq1_ambiguous", unmatched: "rq1_unmatched" };
  const MATCH_BASELINE = ["linked", "ambiguous", "unmatched", "unsupported"];
  const TIMING = ["before", "same", "after", "unclear", "mixed", "unresolved"];
  const BASE_TIMING = ["before", "same", "after", "unclear", "history_unresolved"];
  const RULES = ["same_name", "test_init", "name_as_path", "drop_last_word"];
  const PR_TIMING = ["before", "same", "after", "unclear", "unavailable"];
  const COLORS = {
    single:"#9ac9b9", multiple:"#adc5e7", linked:"#c8b5e6", review:"#dfbfd4",
    ambiguous:"#f0d4a0", unmatched:"#bacbd5", unsupported:"#e2e7ec",
    before:"#98c9b4", same:"#aac8e8", after:"#eed0a3", unclear:"#bfcbd7",
    mixed:"#cfc1ed", unresolved:"#e2e7ec", unavailable:"#e2e7ec",
    same_name:"#9ac9b9", test_init:"#adc5e7", name_as_path:"#cfc1ed", drop_last_word:"#f0d4a0",
  };
  const state = { run: null, runPinned: false, mode: null, repos: null, assertionBasis: "primary", methods: new Set(METHODS), scale: "share" };
  let locale = "en", currentData = null;
  const byId = id => document.getElementById(id);
  const esc = value => String(value ?? "").replace(/[&<>"']/g, ch => ({ "&":"&amp;", "<":"&lt;", ">":"&gt;", '"':"&quot;", "'":"&#39;" })[ch]);
  function t(key, values = {}) {
    const index = {en:0, th:1, "zh-CN":2}[locale] ?? 0;
    const label = window.RQ1_COMPARISON_I18N?.[key];
    return String(label?.[index] ?? label?.[0] ?? key).replace(/\{(\w+)\}/g, (match, name) => values[name] ?? match);
  }
  const te = (key, values) => esc(t(key, values));
  const number = value => typeof value === "number" && Number.isSafeInteger(value) && value >= 0 ? value : null;
  function sum(values) {
    if (values.some(v => number(v) === null)) return null;
    return number(values.reduce((a,b) => a + b, 0));
  }
  function counts(object, keys) {
    return Object.fromEntries(keys.map(k => [k, number(object?.[k])]));
  }
  function validPartition(values, total) {
    return number(total) !== null && sum(Object.values(values)) === total;
  }
  function fmt(n) { return number(n) === null ? t("na") : new Intl.NumberFormat(locale).format(n); }
  function share(n, total) {
    if (number(n) === null || number(total) === null || total === 0 || n > total) return t("na");
    const value = n * 100 / total;
    return value > 0 && value < .05 ? "<0.1%" : value.toFixed(1) + "%";
  }
  function pair(n,total) { return `${fmt(n)} · ${share(n,total)}`; }

  // The adapter already validates archived summaries. Reconcile again before
  // computing graphs, so absent/null counts or a cohort mismatch stay unavailable.
  function primaryView(row) {
    const total = number(row?.rq1_selected);
    const matching = Object.fromEntries(Object.entries(MATCH_PRIMARY).map(([key, field]) => [key, number(row?.[field])]));
    const timing = Object.fromEntries(TIMING.map(key => [key, number(row?.[`rq1_file_${key}`])]));
    return { total, matching: validPartition(matching,total) ? matching : null, timing: validPartition(timing,total) ? timing : null };
  }
  function snapshotView(row) {
    const nested = row?.rq1_snapshot_baseline;
    if (!nested || nested.rq1_target_basis !== "snapshot") return null;
    const view = primaryView(nested);
    return view.total !== null && view.total === number(row.rq1_selected) && view.matching && view.timing ? view : null;
  }
  function baselineView(row) {
    const total = number(row?.rq1_selected);
    const base = row?.rq1_name_baseline;
    if (!base || base.schemaVersion !== 1 || total === null || number(base.selected) !== total) return {total, matching:null, timing:null, rules:null, pr:null};
    const matching = counts(base, MATCH_BASELINE);
    if (!validPartition(matching, total)) return {total, matching:null, timing:null, rules:null, pr:null};
    const rawTiming = counts(base, BASE_TIMING);
    const timing = validPartition(rawTiming, matching.linked) ? {
      before:rawTiming.before, same:rawTiming.same, after:rawTiming.after, unclear:rawTiming.unclear, mixed:0,
      unresolved:sum([matching.ambiguous, matching.unmatched, matching.unsupported, rawTiming.history_unresolved]),
    } : null;
    const rules = counts(base.rule_counts, RULES);
    const pr = counts(base.pr, PR_TIMING);
    return {
      total, matching, timing: timing && validPartition(timing,total) ? timing : null,
      rules:validPartition(rules,matching.linked) ? rules : null, ruleTotal:matching.linked,
      pr:validPartition(pr, rawTiming.same) && timing ? pr : null, prTotal:rawTiming.same,
    };
  }
  function aggregate(views) {
    if (!views.length) return null;
    const result = { total:sum(views.map(v=>v.total)) };
    for (const key of ["matching","timing","rules","pr"]) {
      result[key] = views.every(v=>v[key]) ? Object.fromEntries(Object.keys(views[0][key]).map(cat=>[cat,sum(views.map(v=>v[key][cat]))])) : null;
    }
    result.ruleTotal = result.rules ? sum(views.map(v=>v.ruleTotal)) : null;
    result.prTotal = result.pr ? sum(views.map(v=>v.prTotal)) : null;
    for (const key of ["matching","timing","rules","pr"]) {
      const denominator = key === "pr" ? result.prTotal : key === "rules" ? result.ruleTotal : result.total;
      if (result[key] && !validPartition(result[key],denominator)) result[key] = null;
    }
    return result;
  }
  const datasetId = d => d?.runId || d?.id;
  function completeRuns(data) {
    return (data?.datasets || []).filter(d=>d.rq1Complete === true && d.status === "complete" && Array.isArray(d.rows));
  }
  function hasBaseline(d) {
    return d.rows.some(row=>{ const view = baselineView(row); return view.matching !== null && view.timing !== null; });
  }
  function runLabel(d) {
    const basis = d.targetBasis === "snapshot" ? "Snapshot" : "Origin";
    const languages = d.languages?.length ? d.languages.map(s=>s==="python"?"Python":s).join(" + ") : t("allLanguages");
    const date = d.modifiedAt ? String(d.modifiedAt).slice(0,10) : "";
    const identifier = d.runId || d.id || t("legacy");
    return `${identifier} · ${basis} · ${languages} · ${date ? date + " · " : ""}${t(hasBaseline(d) ? "hasBaseline" : "noBaseline")}`;
  }
  const repoNames = d => [...new Set(d.rows.map(row=>row.repo).filter(Boolean))].sort();
  function configuredRepoNames(data) {
    return new Set((data?.configured?.repositories || []).map(repo=>typeof repo === "string" ? repo : repo?.repo).filter(Boolean));
  }
  function availableModes(d) {
    return MODES.filter(mode=>d.rows.some(row=>row.mode === mode));
  }
  function selectDataset() {
    const runs = completeRuns(currentData);
    if (!runs.length) return null;
    if (!state.runPinned || !runs.some(d=>datasetId(d) === state.run)) {
      const selected = runs.find(d=>datasetId(d) === currentData.selectedId);
      const preferred = selected && hasBaseline(selected) ? selected : runs.find(hasBaseline) || selected || runs[0];
      if (state.run !== datasetId(preferred)) {
        state.run = datasetId(preferred);
        state.repos = null;
        state.assertionBasis = "primary";
      }
      if (state.runPinned) state.runPinned = false;
    }
    const d = runs.find(d=>datasetId(d) === state.run);
    if (!d) return null;
    const modes = availableModes(d);
    if (!modes.includes(state.mode)) state.mode = d.rows.find(r=>r.active && modes.includes(r.mode))?.mode || modes[0];
    const names = repoNames(d);
    if (state.repos === null) {
      const configured = configuredRepoNames(currentData);
      const inCurrent = names.filter(name=>configured.has(name));
      state.repos = new Set(configured.size ? inCurrent : names);
    } else state.repos = new Set(names.filter(name=>state.repos.has(name)));
    return d;
  }
  function observationBasis(d) {
    return d.targetBasis === "snapshot" || state.assertionBasis === "snapshot" ? "snapshot" : "origin";
  }
  function methodLabel(method,d) {
    return t(method === "baseline" ? "baseline" : observationBasis(d));
  }
  function selectedRows(d) {
    return [...state.repos].sort().map(name=>{
      const matches = d.rows.filter(row=>row.repo === name && row.mode === state.mode);
      return {name,row:matches.length === 1 ? matches[0] : null};
    });
  }
  function pairedSnapshotAvailable(d) {
    const rows=selectedRows(d);
    return d.targetBasis === "origin" && rows.length>0 && rows.every(({row})=>snapshotView(row)!==null);
  }
  function reconcileBasis(d) {
    const available=pairedSnapshotAvailable(d);
    if(!available) state.assertionBasis="primary";
    return available;
  }
  function selectField(id,label,options,value) {
    return `<label class="field" for="${esc(id)}"><span>${esc(label)}</span><select id="${esc(id)}">${options.map(option=>`<option value="${esc(option.value)}"${option.value === value ? " selected" : ""}>${esc(option.label)}</option>`).join("")}</select></label>`;
  }
  function renderControls(d) {
    const runs = completeRuns(currentData);
    const names = repoNames(d);
    const configured = configuredRepoNames(currentData);
    reconcileBasis(d);
    return `<article class="panel cmp-toolbar">
      <div class="cmp-selects">${selectField("cmp-run",t("run"),runs.map(run=>({value:datasetId(run),label:runLabel(run)})),state.run)}
      ${selectField("cmp-mode",t("mode"),availableModes(d).map(mode=>({value:mode,label:t(mode)})),state.mode)}</div>
      <div id="cmp-basis-field" class="cmp-basis-field" hidden></div>
      <fieldset class="cmp-fieldset">
        <legend>${te("methods")}</legend>
        <div class="cmp-methods">${METHODS.map(method=>`<label class="cmp-method-choice" data-cmp-method-card="${method}"><input class="form-check-input" type="checkbox" data-cmp-method="${method}"${state.methods.has(method)?" checked":""}><span><strong><i class="cmp-method-dot ${method}"></i><span${method === "primary"?' id="cmp-primary-label"':""}>${esc(methodLabel(method,d))}</span></strong><small${method==="primary"?' id="cmp-primary-desc"':""}>${te(method === "primary" ? observationBasis(d)==="snapshot"?"snapshotDesc":"primaryDesc":"baselineDesc")}</small></span></label>`).join("")}</div>
      </fieldset>
      <fieldset class="cmp-fieldset">
        <legend>${te("repositories")}</legend>
        <div class="cmp-repo-actions"><span class="muted" id="cmp-selected-repos">${te("selectedRepos",{count:fmt(state.repos.size)})}</span><div><button type="button" class="button button-secondary cmp-action" data-cmp-repos-action="all">${te("all")}</button> <button type="button" class="button button-secondary cmp-action" data-cmp-repos-action="none">${te("none")}</button></div></div>
        <div class="cmp-repositories">${names.map(name=>`<label class="cmp-repo-choice"><input class="form-check-input" type="checkbox" data-cmp-repo="${esc(name)}"${state.repos.has(name)?" checked":""}><span>${esc(name)}${configured.size && !configured.has(name)?`<small>${te("historical")}</small>`:""}</span></label>`).join("")}</div>
      </fieldset>
      <div class="cmp-toolbar-foot"><p>${te("baselineDistinct")} <a href="../COMMON/rq1_baseline.py">${te("implementation")} ↗</a><br><span id="cmp-basis-note">${te(observationBasis(d)==="snapshot"?"snapshotComparison":"originComparison")}</span></p>
        <div class="btn-group cmp-scale" role="group" aria-label="${te("scale")}">${["count","share"].map(which=>`<button type="button" class="button button-secondary${state.scale === which ? " is-active" : ""}" data-cmp-scale="${which}" aria-pressed="${state.scale === which}">${te(which)}</button>`).join("")}</div>
      </div>
    </article>`;
  }
  function groupViews(d) {
    const repoGroups = selectedRows(d).map(({name,row})=>{
      return {
        id:name, label:name, row,
        primary:state.assertionBasis==="snapshot"?snapshotView(row):primaryView(row),
        baseline:baselineView(row),
      };
    });
    const all = { id:"*", label:t("aggregate"), primary:aggregate(repoGroups.map(g=>g.primary)), baseline:aggregate(repoGroups.map(g=>g.baseline)) };
    return {all, repoGroups};
  }
  function syncBasisControl(d) {
    const available=reconcileBasis(d);
    const field=byId("cmp-basis-field");
    if (field) {
      field.hidden=!available;
      if (available && !byId("cmp-basis")) {
        field.innerHTML=selectField("cmp-basis",t("assertionBasis"),[
          {value:"primary",label:t("primaryOrigin")},
          {value:"snapshot",label:t("pairedSnapshot")},
        ],state.assertionBasis);
        byId("cmp-basis").addEventListener("change",event=>{
          state.assertionBasis=event.target.value;
          renderResults(d);
        });
        window.enhanceRQ1Selects?.();
      } else if(!available) field.innerHTML="";
      const control=byId("cmp-basis");
      if(control && control.value!==state.assertionBasis) {
        control.value=state.assertionBasis;
        window.enhanceRQ1Selects?.();
      }
    }
    const basis=observationBasis(d);
    const label=byId("cmp-primary-label");
    if(label) label.textContent=methodLabel("primary",d);
    const desc=byId("cmp-primary-desc");
    if(desc) desc.textContent=t(basis==="snapshot"?"snapshotDesc":"primaryDesc");
    const note=byId("cmp-basis-note");
    if(note) note.textContent=t(basis==="snapshot"?"snapshotComparison":"originComparison");
  }
  function methodBadge(method,d) {
    return `<span class="cmp-method-label"><i class="cmp-method-dot ${method}"></i>${esc(methodLabel(method,d))}</span>`;
  }
  function legend(keys) {
    return `<div class="cmp-legend">${keys.map(key=>`<span><i aria-hidden="true" style="--cmp-color:${COLORS[key]}"></i>${te(key)}</span>`).join("")}</div>`;
  }
  function segmentClass(key) {
    const emphasis = ["before","single","linked","same_name"].includes(key);
    return "progress-bar cmp-segment" + (emphasis ? " progress-bar-striped progress-bar-animated" : "");
  }
  function denominator(view, kind) {
    return kind === "rules" ? view?.ruleTotal : kind === "pr" ? view?.prTotal : view?.total;
  }
  function bar(view, method,d,kind,max) {
    const total = denominator(view,kind);
    const values = view?.[kind];
    const label = methodLabel(method,d);
    const denomLabel = kind === "rules" ? "linkedCount" : kind === "pr" ? "prCount" : "selectedCount";
    const heading = `<div class="cmp-row-label">${methodBadge(method,d)}<span class="cmp-denominator">${te(denomLabel,{count:fmt(total)})}</span></div>`;
    if (!values || number(total) === null) return `<div class="cmp-row" data-cmp-chart-method="${method}">${heading}<div class="cmp-bar unavailable">${te("noLedger")}</div></div>`;
    if (total === 0) return `<div class="cmp-row" data-cmp-chart-method="${method}">${heading}<div class="cmp-bar cmp-empty-bar">0 · ${te("na")}</div></div>`;
    const scaleMax = state.scale === "share" ? total : (max || total);
    const segments = Object.entries(values).filter(([,n])=>n>0).map(([key,n])=>{
      const text = `${t(key)}: ${pair(n,total)}`;
      const width = (100 * n / scaleMax).toFixed(8);
      return `<span class="${segmentClass(key)}" tabindex="0" role="img" aria-label="${esc(text)}" title="${esc(text)}" data-cmp-segment="${key}" data-cmp-value="${n}" style="--cmp-color:${COLORS[key]};width:${width}%">${Number(width)>=10 ? esc(state.scale === "share"?share(n,total):fmt(n)) : ""}</span>`;
    }).join("");
    return `<div class="cmp-row" data-cmp-chart-method="${method}">${heading}<div class="cmp-bar progress" role="group" aria-label="${esc(label)}">${segments}</div></div>`;
  }
  function maxDenominator(groups,methods,kind) {
    return Math.max(0,...groups.flatMap(g=>methods.map(m=>denominator(g[m],kind) || 0)));
  }
  function axisHint(max,kind) {
    const scaleLabel=kind==="rules"?"ruleShareScale":kind==="pr"?"prShareScale":"shareScale";
    return `<div class="cmp-axis"><span>${state.scale==="share"?te(scaleLabel):te("countScale",{max:fmt(max)})}</span><span aria-hidden="true">0&nbsp; ────────── &nbsp;${state.scale==="share"?"100%":esc(fmt(max))}</span></div>`;
  }
  function exactTable(groups,methods,d,kind,keys) {
    const rows = groups.flatMap(g=>methods.map(m=>{
      const v = g[m];
      const total = denominator(v,kind);
      return `<tr><th scope="row">${esc(g.label)}</th><td>${esc(methodLabel(m,d))}</td><td>${esc(fmt(total))}</td>
      ${keys.map(key=>`<td>${esc(v?.[kind] && Object.hasOwn(v[kind],key)?pair(v[kind][key],total):t("na"))}</td>`).join("")}</tr>`;
    })).join("");
    return `<details class="cmp-exact"><summary>${te("exact")}</summary><div class="table-scroll"><table class="data-table"><caption>${te("exact")}</caption><thead><tr><th scope="col">${te("repo")}</th><th scope="col">${te("method")}</th><th scope="col">n</th>${keys.map(key=>`<th scope="col">${te(key)}</th>`).join("")}</tr></thead><tbody>${rows}</tbody></table></div></details>`;
  }
  function chart(d, groups, methods, kind, keys, title, desc) {
    const {all,repoGroups}=groups;
    const allMax=maxDenominator([all],methods,kind);
    const repoMax=maxDenominator(repoGroups,methods,kind);
    const section = (group,max)=>`<div class="cmp-chart-group" data-cmp-chart-repo="${esc(group.id)}"><h4>${esc(group.label)}</h4>${methods.map(method=>bar(group[method],method,d,kind,max)).join("")}</div>`;
    return `<article class="chart-card cmp-chart" data-cmp-kind="${kind}">
      <h3>${te(title)}</h3><p class="section-subtitle">${te(desc)}</p>${legend(keys)}
      <div class="cmp-aggregate">${axisHint(allMax,kind)}${section(all,allMax)}</div>
      <div class="cmp-by-repo">${axisHint(repoMax,kind)}${repoGroups.map(g=>section(g,repoMax)).join("")}</div>
      ${exactTable([all,...repoGroups],methods,d,kind,keys)}
    </article>`;
  }
  function sourceLink(path) {
    if (typeof path !== "string" || !/^(?:results\/|web\/data\/\d{4}_\d{2}_\d{2}_v\d+\/)/.test(path) || path.includes("\\") || /[\x00-\x1f]/.test(path)) return "";
    const parts = path.split("/");
    if (parts.some(p=>!p || p==="." || p==="..")) return "";
    return `<a href="${esc(parts.map(encodeURIComponent).join("/"))}" target="_blank" rel="noopener">${te("source")}</a>`;
  }
  function scopeStatus(value) {
    const index={en:0,th:1,"zh-CN":2}[locale]??0;
    return window.RQ1_RESULTS_I18N?.[value]?.[index] || value || t("na");
  }
  function provenance(d,groups) {
    return `<details class="panel cmp-provenance"><summary>${te("pins")}</summary><p><strong>${te("run")}:</strong> ${esc(runLabel(d))} · <strong>${te("mode")}:</strong> ${te(state.mode)} · ${sourceLink(d.source)}</p>
      <div class="table-scroll"><table class="data-table"><caption>${te("pins")}</caption><thead><tr><th scope="col">${te("repo")}</th><th scope="col">${te("sha")}</th><th scope="col">${te("selected")}</th><th scope="col">${te("status")}</th></tr></thead><tbody>
      ${groups.repoGroups.map(g=>`<tr><th scope="row">${esc(g.id)}</th><td><code>${esc(g.row?.sha || t("na"))}</code></td><td>${esc(fmt(g.primary.total))}</td><td>${esc(scopeStatus(g.row?.scope_status))}</td></tr>`).join("")}
      </tbody></table></div></details>`;
  }
  function exportProjection(d,groups,methods) {
    const fractions = (values,total)=> values && number(total)!==null && total>0
      ? Object.fromEntries(Object.entries(values).map(([key,n])=>[key,n/total])) : null;
    const project = view => ({
      selected:number(view?.total), matching:view?.matching ?? null,
      matchingAvailable:!!view?.matching, matchingShares:fractions(view?.matching,view?.total),
      timing:view?.timing ?? null, timingAvailable:!!view?.timing,
      timingShares:fractions(view?.timing,view?.total),
    });
    const methodData=group=>Object.fromEntries(methods.map(method=>{
      const view=group[method];
      const value=project(view);
      if(method==="baseline") {
        value.ruleCounts=view?.rules ?? null;
        value.ruleDenominator=view?.rules?number(view.ruleTotal):null;
        value.ruleShares=fractions(view?.rules,view?.ruleTotal);
        value.supplementaryPr=view?.pr ?? null;
        value.prDenominator=view?.pr?number(view.prTotal):null;
        value.prShares=fractions(view?.pr,view?.prTotal);
      }
      return [method,value];
    }));
    return {
      schemaVersion:1, kind:"derived-method-comparison", unit:"selected-test-file", shareUnit:"fraction",
      sourceRun:{id:datasetId(d),runId:d.runId??null,archive:!!d.archive,source:d.source??null,
        savedAt:d.modifiedAt??null,languages:d.languages??null,targetBasis:d.targetBasis},
      selection:{mode:state.mode,repositories:groups.repoGroups.map(g=>g.id),methods,
        assertionBasis:observationBasis(d),assertionObservation:state.assertionBasis==="snapshot"?"pairedSnapshot":"primary",
        nameBaselineBasis:"snapshot",scale:state.scale},
      aggregate:{selected:number(groups.all.primary?.total),methods:methodData(groups.all)},
      repositories:groups.repoGroups.map(g=>({repo:g.id,sha:g.row?.sha??null,scopeStatus:g.row?.scope_status??null,
        selected:number(g.primary?.total), methods:methodData(g)})),
    };
  }
  function downloadComparison(d,groups,methods) {
    const value=exportProjection(d,groups,methods);
    const handle=URL.createObjectURL(new Blob([JSON.stringify(value,null,2)+"\n"],{type:"application/json"}));
    const a=document.createElement("a");
    a.href=handle;
    a.download=`method_comparison_${String(datasetId(d)).replace(/[^a-zA-Z0-9_-]/g,"_")}_${state.mode}.json`;
    document.body.append(a); a.click(); a.remove();
    setTimeout(()=>URL.revokeObjectURL(handle),1000);
  }
  function renderResults(d) {
    const target=byId("cmp-results");
    if (!target) return;
    syncBasisControl(d);
    if (!state.repos.size || !state.methods.size) {
      target.innerHTML=`<div class="empty-state">${te(state.repos.size?"chooseMethods":"chooseRepos")}</div>`;
      return;
    }
    const methods=METHODS.filter(m=>state.methods.has(m));
    const groups=groupViews(d);
    const missing=groups.repoGroups.filter(g=>!g.baseline.matching || !g.baseline.timing).map(g=>g.id);
    const warning=methods.includes("baseline") && missing.length ? `<div class="note warning" role="status">${missing.length===groups.repoGroups.length?te("legacyPending"):te("partialData",{repos:missing.join(", ")})}</div>` : "";
    const matchKeys=Object.keys(COLORS).filter(k=>methods.some(m=>m==="primary"?Object.hasOwn(MATCH_PRIMARY,k):MATCH_BASELINE.includes(k)));
    const extras=methods.includes("baseline") && groups.repoGroups.some(g=>g.baseline.rules || g.baseline.pr) ? `<div class="cmp-extra-grid">
      ${groups.repoGroups.some(g=>g.baseline.rules)?chart(d,groups,["baseline"],"rules",RULES,"ruleTitle","ruleDesc"):""}
      ${groups.repoGroups.some(g=>g.baseline.pr)?chart(d,groups,["baseline"],"pr",PR_TIMING,"prTitle","prDesc"):""}</div>`:"";
    target.innerHTML=`<div class="cmp-context"><div><span class="eyebrow">${te("scope")}</span><strong>${te("selectedCount",{count:fmt(groups.all.primary.total)})}</strong><span>${te("selectedRepos",{count:fmt(groups.repoGroups.length)})} · ${te(state.mode)}</span></div><div class="cmp-context-actions"><span class="badge badge-neutral">${te("shared")}</span><button type="button" class="button button-secondary cmp-action" id="cmp-download-json">${te("downloadJson")}</button><small>${te("derivedDownload")}</small></div></div>
      ${warning}
      <div class="cmp-compare-grid">
      ${chart(d,groups,methods,"matching",matchKeys,"coverageTitle","coverageDesc")}
      ${chart(d,groups,methods,"timing",TIMING,"timingTitle","timingDesc")}
      </div>
      <div class="note">${te("coverageNote")}</div>${extras}${provenance(d,groups)}`;
    byId("cmp-download-json")?.addEventListener("click",()=>downloadComparison(d,groups,methods));
  }
  function renderHeader() {
    const ids = { "cmp-nav-title":"nav", "cmp-kicker":"kicker", "comparison-title":"title", "cmp-description":"description", "cmp-chip":"chip" };
    Object.entries(ids).forEach(([id,key])=>{ const node = byId(id); if(node) node.textContent=t(key); });
  }
  function bindControls(d) {
    byId("cmp-run")?.addEventListener("change", event=>{
      state.run=event.target.value; state.runPinned=true; state.repos=null; state.assertionBasis="primary";
      render(); window.enhanceRQ1Selects?.();
    });
    byId("cmp-mode")?.addEventListener("change",event=>{
      state.mode=event.target.value; renderResults(d);
    });
    const toolbar=byId("cmp-content");
    for (const input of toolbar.querySelectorAll("[data-cmp-method]")) input.addEventListener("change",()=>{
      input.checked ? state.methods.add(input.dataset.cmpMethod) : state.methods.delete(input.dataset.cmpMethod);
      renderResults(d);
    });
    function updateRepoCount() {
      const node=byId("cmp-selected-repos");
      if(node) node.textContent=t("selectedRepos",{count:fmt(state.repos.size)});
    }
    for(const input of toolbar.querySelectorAll("[data-cmp-repo]")) input.addEventListener("change",()=>{
      input.checked ? state.repos.add(input.dataset.cmpRepo) : state.repos.delete(input.dataset.cmpRepo);
      updateRepoCount(); renderResults(d);
    });
    for(const button of toolbar.querySelectorAll("[data-cmp-repos-action]")) button.addEventListener("click",()=>{
      const all=button.dataset.cmpReposAction==="all";
      state.repos=new Set(all?repoNames(d):[]);
      for(const input of toolbar.querySelectorAll("[data-cmp-repo]")) input.checked=state.repos.has(input.dataset.cmpRepo);
      updateRepoCount(); renderResults(d);
    });
    for(const button of toolbar.querySelectorAll("[data-cmp-scale]")) button.addEventListener("click",()=>{
      state.scale=button.dataset.cmpScale;
      for(const control of toolbar.querySelectorAll("[data-cmp-scale]")) {
        const active=control.dataset.cmpScale===state.scale;
        control.classList.toggle("is-active",active);
        control.setAttribute("aria-pressed",String(active));
      }
      renderResults(d);
    });
  }
  function render() {
    renderHeader();
    const target=byId("cmp-content");
    if(!target) return;
    const dataset=selectDataset();
    if(!dataset) { target.innerHTML=`<div class="empty-state">${te("emptyRun")}</div>`; return; }
    const pending=currentData?.configured?.ready!==true ? `<div class="note warning">${te("currentPending")}</div>`:"";
    target.innerHTML=`${pending}${renderControls(dataset)}<div id="cmp-results" aria-live="polite"></div>`;
    renderResults(dataset);
    bindControls(dataset);
  }
  window.renderRQ1Comparison=(data,language="en")=>{currentData=data;locale=language;render();};
  // Data-only projections are useful for regression tests and independent reconciliation.
  window.RQ1_METHOD_COMPARISON=Object.freeze({primaryView,snapshotView,baselineView,aggregate});
})();
