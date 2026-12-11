/* Compare methods on the identical saved file cohort. Never impute missing measurements. */
(() => {
  "use strict";
  const MODES = ["included", "automatic", "manual", "active"];
  const METHODS = ["primary", "baseline", "vic_original", "hybrid"];
  const heuristic = method=>["baseline","vic_original"].includes(method);
  const activeThree = ()=>currentData?.configured?.requestedMethods?.includes("vic_original")===true;
  const fullHybrid=d=>d?.vicHybridPolicy?.schemaVersion===2;
  const ACTIVE_METHODS=["primary","vic_original","hybrid"];
  const MATCH_PRIMARY = { single: "rq1_matched", multiple: "rq1_multiple_modules", review: "rq1_review_required", ambiguous: "rq1_ambiguous", unmatched: "rq1_unmatched" };
  const MATCH_BASELINE = ["linked", "ambiguous", "unmatched", "unsupported"];
  const TIMING = ["before", "same", "after", "unclear", "mixed", "unresolved"];
  const BASE_TIMING = ["before", "same", "after", "unclear", "history_unresolved"];
  const NAME_RULES = ["same_name", "test_init", "name_as_path", "drop_last_word"];
  const RULES_V2 = [...NAME_RULES, "similar_name"];
  const PR_TIMING = ["before", "same", "after", "unclear", "unavailable"];
  const PAIR_TIMING = ["before", "same", "after", "unclear", "history_unresolved"];
  const COLORS = {
    single:"#9ac9b9", multiple:"#adc5e7", linked:"#c8b5e6", review:"#dfbfd4",
    ambiguous:"#f0d4a0", unmatched:"#bacbd5", unsupported:"#e2e7ec",
    before:"#98c9b4", same:"#aac8e8", after:"#eed0a3", unclear:"#bfcbd7",
    mixed:"#cfc1ed", unresolved:"#e2e7ec", history_unresolved:"#e2e7ec", unavailable:"#e2e7ec",
    same_name:"#9ac9b9", test_init:"#adc5e7", name_as_path:"#cfc1ed", drop_last_word:"#f0d4a0", similar_name:"#dfbfd4",
  };
  const state = { run: null, runPinned: false, mode: null, repos: null, assertionBasis: "primary", methods: new Set(METHODS), methodSelectionRun: null, availableMethods: METHODS, scale: "share" };
  let locale = "en", currentData = null, activeDataset = null;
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
  function pairViews(gitCounts, prRecord, pairTotal, fileTotal) {
    const pairGit = validPartition(gitCounts,pairTotal) ? gitCounts : null;
    const result = {pairGit, pairAdjusted:null, prEvidence:null, prEvidenceTotal:null};
    if (!pairGit || ![1,2].includes(prRecord?.schemaVersion)) return result;
    const adjusted=counts(prRecord.pair_counts,PAIR_TIMING);
    const evidence=counts(prRecord.same_pair_outcomes,PR_TIMING);
    if (!validPartition(adjusted,pairTotal) || !validPartition(evidence,pairGit.same)) return result;
    const expected={...pairGit,before:pairGit.before+evidence.before,
      after:pairGit.after+evidence.after,same:pairGit.same-evidence.before-evidence.after};
    if(prRecord.schemaVersion===2){
      const tr=prRecord.transitions;
      if(!tr||PAIR_TIMING.some(k=>!validPartition(counts(tr[k],PAIR_TIMING),pairGit[k])||
         sum(PAIR_TIMING.map(src=>number(tr[src]?.[k])))!==adjusted[k])||
         tr.same.before!==evidence.before||tr.same.after!==evidence.after)return result;
    }else if(PAIR_TIMING.some(k=>expected[k]!==adjusted[k]))return result;
    const adjustedFile=counts(prRecord.file_counts,TIMING);
    return {pairGit, pairAdjusted:adjusted, prEvidence:evidence, prEvidenceTotal:pairGit.same,
      adjustedFile:validPartition(adjustedFile,fileTotal)?adjustedFile:null};
  }
  function primaryView(row) {
    const total = number(row?.rq1_selected);
    const matching = Object.fromEntries(Object.entries(MATCH_PRIMARY).map(([key, field]) => [key, number(row?.[field])]));
    const timing = Object.fromEntries(TIMING.map(key => [key, number(row?.[`rq1_file_${key}`])]));
    const gitCounts=Object.fromEntries(PAIR_TIMING.map(key=>[key,number(row?.["rq1_pair_"+key])]));
    const pairTotal = sum(Object.values(gitCounts));
    return { total, matching: validPartition(matching,total) ? matching : null, timing: validPartition(timing,total) ? timing : null, pairTotal,
      ...pairViews(gitCounts,row?.rq1_pr_timing,pairTotal,total) };
  }
  function snapshotView(row) {
    const nested = row?.rq1_snapshot_baseline;
    if (!nested || nested.rq1_target_basis !== "snapshot") return null;
    const view = primaryView(nested);
    return view.total !== null && view.total === number(row.rq1_selected) && view.matching && view.timing ? view : null;
  }
  function hybridView(row,basis) {
    const primary = basis==="snapshot" && row?.rq1_target_basis==="origin" ? row.rq1_snapshot_baseline : row;
    const saved=primary?.rq1_vic_hybrid;
    if(saved?.schemaVersion===2 && saved.timingPolicy==="wilson-vic-union-before-v2"){
      const v=primaryView(saved), u=saved.discovery;
      if(!validPartition(u||{},v.total)||u.wilson_only+u.both!==primary.rq1_selected||u.vic_only+u.both!==row.rq1_vic_original?.selected||
          !validPartition(saved.pair_sources||{},v.pairTotal)||!validPartition(saved.git_decisions||{},v.pairTotal))return primaryView(null);
      return {...v,unionDiscovery:u,pairSources:saved.pair_sources,gitDecisions:saved.git_decisions,prDecisions:saved.pr_decisions||null,transitions:saved.rq1_pr_timing?.transitions||null};
    }
    if(!saved || saved.timingPolicy!=="wilson-pairing-vic-timing-v1") return primaryView(null);
    const original=primaryView(primary), result=primaryView(saved);
    if(result.total!==original.total || result.pairTotal!==original.pairTotal ||
       !result.matching || !original.matching || Object.keys(MATCH_PRIMARY).some(k=>result.matching[k]!==original.matching[k])) return primaryView(null);
    return result;
  }
  function originalView(row) {
    const saved=row?.rq1_vic_original;
    if(!saved || saved.policy!=="vic-standalone-pinned-v1" || saved.scope!=="standalone") return baselineView(null);
    const view=baselineView({rq1_selected:saved.selected,rq1_name_baseline:{...saved,schemaVersion:2}});
    return {...view,schemaVersion:null};
  }
  function baselineView(row) {
    const total = number(row?.rq1_selected);
    const base = row?.rq1_name_baseline;
    if (!base || ![1,2].includes(base.schemaVersion) || total === null || number(base.selected) !== total) return {total, matching:null, timing:null, rules:null, pr:null};
    const matching = counts(base, MATCH_BASELINE);
    if (!validPartition(matching, total)) return {total, matching:null, timing:null, rules:null, pr:null};
    const rawTiming = counts(base, BASE_TIMING);
    const timing = validPartition(rawTiming, matching.linked) ? {
      before:rawTiming.before, same:rawTiming.same, after:rawTiming.after, unclear:rawTiming.unclear, mixed:0,
      unresolved:sum([matching.ambiguous, matching.unmatched, matching.unsupported, rawTiming.history_unresolved]),
    } : null;
    const ruleKeys = base.schemaVersion === 2 ? RULES_V2 : NAME_RULES;
    const rules = counts(base.rule_counts, ruleKeys);
    const pr = counts(base.pr, PR_TIMING);
    return {
      total, schemaVersion:base.schemaVersion, matching, timing: timing && validPartition(timing,total) ? timing : null,
      pairTotal:matching.linked, rules:validPartition(rules,matching.linked) ? rules : null, ruleTotal:matching.linked,
      pr:validPartition(pr, rawTiming.same) && timing ? pr : null, prTotal:rawTiming.same,
      ...pairViews(rawTiming,base.pr_timing,matching.linked,total),
    };
  }
  function aggregate(views) {
    if (!views.length) return null;
    const result = { total:sum(views.map(v=>v.total)), pairTotal:sum(views.map(v=>v.pairTotal)) };
    const versions = new Set(views.map(v=>v.schemaVersion).filter(v=>v!==undefined));
    // Never pool two different Baseline policies, even in malformed input.
    if (versions.size > 1) return {...result,pairTotal:null,matching:null,timing:null,rules:null,pr:null,ruleTotal:null,prTotal:null,pairGit:null,pairAdjusted:null,prEvidence:null,prEvidenceTotal:null};
    if (versions.size === 1) result.schemaVersion = [...versions][0];
    const kinds=["matching","timing","rules","pr","pairGit","pairAdjusted","prEvidence","adjustedFile"];
    for (const key of kinds) {
      result[key] = views.every(v=>v[key]) ? Object.fromEntries(Object.keys(views[0][key]).map(cat=>[cat,sum(views.map(v=>v[key][cat]))])) : null;
    }
    for(const k of ["unionDiscovery","pairSources","gitDecisions","prDecisions"]){
      result[k]=views.every(v=>v[k])?Object.fromEntries(Object.keys(views[0][k]).map(cat=>[cat,sum(views.map(v=>v[k][cat]))])):null;
    }
    result.transitions=views.every(v=>v.transitions)?Object.fromEntries(PAIR_TIMING.map(src=>[src,
      Object.fromEntries(PAIR_TIMING.map(dest=>[dest,sum(views.map(v=>v.transitions[src][dest]))]))])):null;
    result.ruleTotal = result.rules ? sum(views.map(v=>v.ruleTotal)) : null;
    result.prTotal = result.pr ? sum(views.map(v=>v.prTotal)) : null;
    result.prEvidenceTotal = result.prEvidence ? sum(views.map(v=>v.prEvidenceTotal)) : null;
    for (const key of kinds) {
      const denominator = subtotal(result,key);
      if (result[key] && !validPartition(result[key],denominator)) result[key] = null;
    }
    return result;
  }
  const datasetId = d => d?.runId || d?.id;
  function baselineOnly(d) {
    return d?.status === "baseline-complete" && d?.completedMethods?.includes("baseline") &&
      !d.completedMethods.includes("assertion");
  }
  function completeRuns(data) {
    return [...(data?.datasets || []), ...(data?.partialRuns || [])]
      .filter(d=>Array.isArray(d.rows) && ((d.rq1Complete === true && d.status === "complete") || baselineOnly(d)))
      .sort((a,b)=>Number(datasetId(b)===data?.latestRunId)-Number(datasetId(a)===data?.latestRunId));
  }
  function hasBaseline(d) {
    return d.rows.some(row=>{ const view = baselineView(row); return view.matching !== null && view.timing !== null; });
  }
  function baselineVersion(d) {
    const versions = new Set((d?.rows || []).map(row=>row.rq1_name_baseline?.schemaVersion).filter(v=>[1,2].includes(v)));
    return versions.size===1 ? [...versions][0] : null;
  }
  function baselineMethodLabel(d) {
    const version=baselineVersion(d);
    return version===2 ? t("baselineV2") : version===1 ? t("baselineV1") : t("baseline");
  }
  function baselinePolicyNote(d) {
    const version=baselineVersion(d);
    return version===2 ? t("baselineV2Note") : version===1 ? t("baselineV1Note") : t("noBaseline");
  }
  function baselinePolicyId(d) {
    return baselineVersion(d)===2?"vic-name-code-v2":baselineVersion(d)===1?"vic-naming-adapted":null;
  }
  // A completed-method ledger is authoritative. Legacy data without one
  // retains the old explicit unavailable-view behavior for unrecorded counts.
  function methodAvailable(d,method) {
    if (baselineOnly(d)) return method === "baseline";
    if (method==="hybrid" || method==="vic_original") return d.completedMethods?.includes(method)===true;
    return !Array.isArray(d.completedMethods) || d.completedMethods.includes(method === "primary" ? "assertion" : "baseline");
  }
  function runLabel(d) {
    const basis = baselineOnly(d) || d.targetBasis === "snapshot" ? "Snapshot" : "Origin";
    const languages = d.languages?.length ? d.languages.map(s=>s==="python"?"Python":s).join(" + ") : t("allLanguages");
    const date = d.modifiedAt ? String(d.modifiedAt).slice(0,10) : "";
    const identifier = d.runId || d.id || t("legacy");
    const methodText=t(methodAvailable(d,"hybrid")?(fullHybrid(d)?"hybridUnionName":"hybridLegacyName"):baselineOnly(d)?"baselineOnlyRun":Array.isArray(d.completedMethods)&&!d.completedMethods.includes("baseline")?"assertionOnlyRun":hasBaseline(d)?"hasBaseline":"noBaseline");
    return `${identifier} · ${basis} · ${languages} · ${date ? date + " · " : ""}${methodText}${baselineVersion(d)? " · v"+baselineVersion(d):""}`;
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
      const configured = currentData.configured?.methodReady === true
        ? runs.find(d=>datasetId(d) === currentData.configured.methodRunId)
        : null;
      // A new standalone measured result is useful even while the full
      // configured run remains pending. Do not substitute it for Assertion
      // results, and preserve explicitly pinned selections.
      const latestMeasured = currentData.configured?.methodReady !== true &&
        currentData.latestRunCompletedMethods?.length
        ? runs.find(d=>datasetId(d) === currentData.latestRunId)
        : null;
      const preferred = configured || latestMeasured || (selected && hasBaseline(selected) ? selected : runs.find(hasBaseline) || selected || runs[0]);
      if (state.run !== datasetId(preferred)) {
        state.run = datasetId(preferred);
        state.repos = null;
        state.assertionBasis = "primary";
      }
      if (state.runPinned) state.runPinned = false;
    }
    const d = runs.find(d=>datasetId(d) === state.run);
    if (!d) return null;
    if (state.methodSelectionRun !== state.run) {
      const available = METHODS.filter(method=>methodAvailable(d,method));
      const retained = available.filter(method=>state.methods.has(method) || !state.availableMethods.includes(method));
      // A previous run that forced a single available method should not
      // suppress the newly available second method in a combined run.
      state.methods = new Set(state.availableMethods.length === 1 ? available : retained.length ? retained : available);
      if(activeThree() && available.includes("primary")) state.methods.delete("baseline");
      state.methodSelectionRun = state.run;
      state.availableMethods = available;
    } else state.methods = new Set([...state.methods].filter(method=>methodAvailable(d,method)));
    const modes = availableModes(d);
    if (!modes.includes(state.mode)) state.mode = d.rows.find(r=>r.active && modes.includes(r.mode))?.mode || modes[0];
    const names = repoNames(d);
    if (state.repos === null) {
      const configured = configuredRepoNames(currentData);
      const inCurrent = names.filter(name=>configured.has(name));
      state.repos = new Set(configured.size && inCurrent.length ? inCurrent : names);
    } else state.repos = new Set(names.filter(name=>state.repos.has(name)));
    return d;
  }
  function observationBasis(d) {
    return d.targetBasis === "snapshot" || state.assertionBasis === "snapshot" ? "snapshot" : "origin";
  }
  function methodLabel(method,d) {
    return method==="vic_original"?t("vicOriginal")+" \u00b7 "+t("vicStandalone"):method === "baseline" ? baselineMethodLabel(d) : method==="hybrid" ? t(fullHybrid(d)?"hybridUnionName":"hybridLegacyName")+" \u00b7 "+(observationBasis(d)==="origin"?"Origin":"Snapshot") : t(observationBasis(d));
  }
  function selectedRows(d) {
    return [...state.repos].sort().map(name=>{
      const matches = d.rows.filter(row=>row.repo === name && row.mode === state.mode);
      return {name,row:matches.length === 1 ? matches[0] : null};
    });
  }
  function pairedSnapshotAvailable(d) {
    const rows=selectedRows(d);
    return (state.methods.has("primary") || state.methods.has("hybrid")) && methodAvailable(d,"primary") && d.targetBasis === "origin" && rows.length>0 && rows.every(({row})=>snapshotView(row)!==null);
  }
  function reconcileBasis(d) {
    const available=pairedSnapshotAvailable(d);
    if(!available) state.assertionBasis="primary";
    return available;
  }
  function selectField(id,label,options,value) {
    return `<label class="field" for="${esc(id)}"><span>${esc(label)}</span><select id="${esc(id)}">${options.map(option=>`<option value="${esc(option.value)}"${option.value === value ? " selected" : ""}>${esc(option.label)}</option>`).join("")}</select></label>`;
  }
  function scaleControls(location) {
    return `<div class="btn-group cmp-scale" role="group" aria-label="${te("scale")}">${["count","share"].map(which=>`<button type="button" class="button button-secondary${state.scale === which ? " is-active" : ""}" data-cmp-scale="${which}" data-cmp-scale-location="${esc(location)}" aria-pressed="${state.scale === which}">${which==="share"?`<span class="cmp-scale-full">${te(which)}</span><span class="cmp-scale-short" aria-hidden="true">%</span>`:te(which)}</button>`).join("")}</div>`;
  }
  function runOptionLabel(d) {
    const methodText=t(methodAvailable(d,"hybrid")?(fullHybrid(d)?"hybridUnionName":"hybridLegacyName"):baselineOnly(d)?"baselineOnlyRun":Array.isArray(d.completedMethods)&&!d.completedMethods.includes("baseline")?"assertionOnlyRun":hasBaseline(d)?"hasBaseline":"noBaseline");
    return `${datasetId(d)} · ${methodText}${baselineVersion(d)? " · v"+baselineVersion(d):""}`;
  }
  function renderControls(d) {
    const runs = completeRuns(currentData);
    const names = repoNames(d);
    const configured = configuredRepoNames(currentData);
    const bothRun = runs.find(run=>methodAvailable(run,"primary") && methodAvailable(run,"baseline") && hasBaseline(run));
    const bothHint = !activeThree() && bothRun && (!methodAvailable(d,"primary") || !methodAvailable(d,"baseline") || !hasBaseline(d))
      ? ` ${te("bothMethodsRunHint",{runId:datasetId(bothRun)})}` : "";
    reconcileBasis(d);
    const controls=activeThree()?ACTIVE_METHODS:METHODS.filter(m=>m==="primary"||methodAvailable(d,m)||currentData?.configured?.requestedMethods?.includes(m)||m==="baseline"&&!d.completedMethods?.includes("vic_original"));
    const historical=activeThree()&&methodAvailable(d,"baseline")&&hasBaseline(d)?
      `<label class="cmp-history-method" data-cmp-historical-method><input type="checkbox" class="form-check-input" data-cmp-method="baseline"${state.methods.has("baseline")?" checked":""}> <strong>${te("historicalBaselineToggle")}</strong><small>${te("historicalBaselineOnly")}</small></label>`:"";
    return `<div class="cmp-toolbar">
      <div class="cmp-toolbar-title"><h2 id="cmp-filter-title">${te("globalFilters")}</h2><nav class="cmp-jump-links" aria-label="${te("jumpResults")}"><a href="#rq1-stage-1">${te("jumpDiscovery")}</a><a href="#rq1-stage-2">${te("jumpPairing")}</a><a href="#rq1-stage-3">${te("jumpTiming")}</a><a href="#rq1-stage-4">${te("jumpSummary")}</a></nav>
      <details class="cmp-filter-help"><summary>${te("methodNotes")}</summary><div class="cmp-filter-notes-content"><p>${te(activeThree()?"threeMethodFilterNote":"methodSwitchHelp")}${bothHint}</p>${historical}<p>${te("baselineDistinct")} ${te("baselineLatestLogic")} <a href="../COMMON/rq1_baseline.py">${te("implementation")} ↗</a></p><p>${esc(baselinePolicyNote(d))}</p><p id="cmp-basis-note">${te(activeThree()?"threeMethodFilterNote":baselineOnly(d)?"baselineOnlyDesc":!methodAvailable(d,"baseline")?"assertionOnlyDesc":observationBasis(d)==="snapshot"?"snapshotComparison":"originComparison")}</p></div></details></div>
      <div class="cmp-selects">${selectField("cmp-run",t("run"),runs.map(run=>({value:datasetId(run),label:runOptionLabel(run)})),state.run)}
      ${selectField("cmp-mode",t("mode"),availableModes(d).map(mode=>({value:mode,label:t(mode)})),state.mode)}
      <div id="cmp-basis-field" class="cmp-basis-field" hidden></div>
      <details class="cmp-repo-menu"><summary><span class="cmp-field-label">${te("repositories")}</span><span class="cmp-menu-toggle" id="cmp-selected-repos">${te("selectedRepos",{count:fmt(state.repos.size)})}</span></summary>
        <div class="cmp-repo-dropdown"><div class="cmp-repo-actions"><strong>${te("repositories")}</strong><div><button type="button" class="button button-secondary cmp-action" data-cmp-repos-action="all">${te("all")}</button> <button type="button" class="button button-secondary cmp-action" data-cmp-repos-action="none">${te("none")}</button></div></div>
          <div class="cmp-repositories">${names.map(name=>`<label class="cmp-repo-choice"><input class="form-check-input" type="checkbox" data-cmp-repo="${esc(name)}"${state.repos.has(name)?" checked":""}><span>${esc(name)}${configured.size && !configured.has(name)?`<small>${te("historical")}</small>`:""}</span></label>`).join("")}</div>
        </div>
      </details></div>
      <div class="cmp-toolbar-method-row"><fieldset class="cmp-fieldset">
        <legend>${te("methods")}</legend>
        <div class="cmp-methods">${controls.map(method=>`<label class="cmp-method-choice${methodAvailable(d,method)?"":" is-unavailable"}" data-cmp-method-card="${method}"><input class="form-check-input" type="checkbox" data-cmp-method="${method}"${state.methods.has(method)?" checked":""}${methodAvailable(d,method)?"":" disabled"}><span><strong><i class="cmp-method-dot ${method}"></i><span class="cmp-method-full"${method === "primary"?' id="cmp-primary-label"':method==="hybrid"?' id="cmp-hybrid-label"':""}>${esc(methodLabel(method,d))}</span><span class="cmp-method-short" aria-hidden="true">${te(method==="primary"?"compactAssertion":method==="hybrid"?(fullHybrid(d)?"compactHybridV2":methodAvailable(d,"hybrid")?"compactHybridV1":"compactHybrid"):method==="vic_original"?"vicOriginal":"compactVic")}</span></strong><small${method==="primary"?' id="cmp-primary-desc"':""}>${te(!methodAvailable(d,method)?(method==="hybrid"?"hybridUnionPending":method==="vic_original"?"vicOriginalPending":"methodNotRun"):method==="hybrid"?(fullHybrid(d)?"hybridUnionDesc":"hybridDesc"):method==="vic_original"?"vicOriginalDesc":method === "primary" ? observationBasis(d)==="snapshot"?"snapshotDesc":"primaryDesc":(baselineVersion(d)===2?"baselineV2Desc":"baselineDesc"))}</small></span></label>`).join("")}</div>
      </fieldset><div class="cmp-scale-field"><span class="cmp-field-label">${te("scale")}</span>${scaleControls("toolbar")}</div>
      </div>
    </div>`;
  }
  function groupViews(d) {
    const repoGroups = selectedRows(d).map(({name,row})=>{
      return {
        id:name, label:name, row,
        primary:state.assertionBasis==="snapshot"?snapshotView(row):primaryView(row),
        baseline:baselineView(row), vic_original:originalView(row), hybrid:hybridView(row,observationBasis(d)),
      };
    });
    const all = { id:"*", label:t("aggregate"), primary:aggregate(repoGroups.map(g=>g.primary)), baseline:aggregate(repoGroups.map(g=>g.baseline)), hybrid:aggregate(repoGroups.map(g=>g.hybrid)),vic_original:aggregate(repoGroups.map(g=>g.vic_original)) };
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
          renderResults(d); notifySelection();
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
    const hybridLabel=byId("cmp-hybrid-label");
    if(hybridLabel) hybridLabel.textContent=methodLabel("hybrid",d);
    const desc=byId("cmp-primary-desc");
    if(desc) desc.textContent=t(!methodAvailable(d,"primary")?"methodNotRun":basis==="snapshot"?"snapshotDesc":"primaryDesc");
    const note=byId("cmp-basis-note");
    if(note) note.textContent=t(activeThree()?"threeMethodFilterNote":baselineOnly(d)?"baselineOnlyDesc":!methodAvailable(d,"baseline")?"assertionOnlyDesc":basis==="snapshot"?"snapshotComparison":"originComparison");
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
    return subtotal(view,kind);
  }
  function subtotal(view,kind) {
    return kind === "rules" ? view?.ruleTotal : kind === "pr" ? view?.prTotal :
      kind === "prEvidence" ? view?.prEvidenceTotal :
      ["pairGit","pairAdjusted"].includes(kind) ? view?.pairTotal : view?.total;
  }
  function bar(view, method,d,kind,max) {
    const total = denominator(view,kind);
    const values = view?.[kind];
    const label = methodLabel(method,d);
    const denomLabel = kind === "rules" ? "linkedCount" : kind === "pr" ? "prCount" :
      kind === "prEvidence" ? "prPairCount" : ["pairGit","pairAdjusted"].includes(kind) ? "pairDenominator" : "selectedCount";
    // Keep small-category values in readable, color-keyed chips beside the
    // method and denominator. Bars retain their true widths and plain labels
    // only where the segment can accommodate one.
    const timingKind=["timing","pairGit","pairAdjusted"].includes(kind);
    const before = timingKind ? `<span class="cmp-before-readout cmp-value-chip" data-cmp-before="${number(values?.before) ?? ""}" style="--cmp-color:${COLORS.before}" title="${esc(t("before")+": "+pair(number(values?.before),total))}"><span class="cmp-value-swatch" aria-hidden="true"></span><span>${te("beforeMetric")}</span><strong>${number(values?.before) === null ? te("na") : esc(pair(values.before,total))}</strong></span>` : "";
    const chips=Object.entries(values || {}).filter(([key,n])=>n>0 && !(timingKind && key==="before")).map(([key,n])=>{
      const text=`${t(key)}: ${pair(n,total)}`;
      return `<span class="cmp-value-chip" data-cmp-chip-for="${esc(key)}" style="--cmp-color:${COLORS[key]}" title="${esc(text)}" aria-label="${esc(text)}"><span class="cmp-value-swatch" aria-hidden="true"></span><strong>${esc(state.scale==="share"?share(n,total):fmt(n))}</strong></span>`;
    }).join("");
    const links = kind==="matching" ? `<span class="cmp-pair-readout" data-cmp-pair-count="${number(view?.pairTotal) ?? ""}">${te(method==="hybrid"&&fullHybrid(d)?"hybridUnionPairCount":!heuristic(method)?"verifiedPairsCount":"heuristicPairsCount",{count:fmt(view?.pairTotal)})}</span>` : "";
    const prCoverage=kind==="pairAdjusted"&&view?.prEvidence&&!(method==="hybrid"&&fullHybrid(d))?`<span class="cmp-denominator" data-cmp-pr-coverage>${te(["hybrid","vic_original"].includes(method)?"hybridPrCoverage":"prCoverage",{eligible:fmt(view.prEvidenceTotal),verified:fmt(view.prEvidenceTotal-view.prEvidence.unavailable),unavailable:fmt(view.prEvidence.unavailable),changed:fmt(view.prEvidence.before+view.prEvidence.after)})}</span>`:"";
    const heading = `<div class="cmp-row-label">${methodBadge(method,d)}<span class="cmp-row-metrics">${links}${before}${chips}<span class="cmp-denominator">${te(denomLabel,{count:fmt(total)})}</span>${prCoverage}</span></div>`;
    if (!values || number(total) === null) return `<div class="cmp-row" data-cmp-chart-method="${method}">${heading}<div class="cmp-bar unavailable">${te(kind==="pairAdjusted"?"prNotMeasured":"noLedger")}</div></div>`;
    if (total === 0) return `<div class="cmp-row" data-cmp-chart-method="${method}">${heading}<div class="cmp-bar cmp-empty-bar">0 · ${te("na")}</div></div>`;
    const scaleMax = state.scale === "share" ? total : (max || total);
    const segments=Object.entries(values).filter(([,n])=>n>0).map(([key,n])=>{
      const width=100*n/scaleMax, text=`${t(key)}: ${pair(n,total)}`;
      const display=state.scale==="share"?share(n,total):fmt(n);
      return `<span class="${segmentClass(key)}" tabindex="0" role="img" aria-label="${esc(text)}" title="${esc(text)}" data-cmp-segment="${key}" data-cmp-value="${n}" style="--cmp-color:${COLORS[key]};width:${width.toFixed(8)}%">${width>=10?esc(display):""}</span>`;
    }).join("");
    return `<div class="cmp-row" data-cmp-chart-method="${method}">${heading}<div class="cmp-bar progress" role="group" aria-label="${esc(label)}">${segments}</div></div>`;
  }
  function maxDenominator(groups,methods,kind) {
    return Math.max(0,...groups.flatMap(g=>methods.map(m=>denominator(g[m],kind) || 0)));
  }
  function axisHint(max,kind) {
    const scaleLabel=kind==="rules"?"ruleShareScale":kind==="pr"?"prShareScale":kind==="prEvidence"?"prPairShareScale":
      ["pairGit","pairAdjusted"].includes(kind)?"pairShareScale":"shareScale";
    return `<div class="cmp-axis"><span>${state.scale==="share"?te(scaleLabel):te("countScale",{max:fmt(max)})}</span><span aria-hidden="true">0&nbsp; ────────── &nbsp;${state.scale==="share"?"100%":esc(fmt(max))}</span></div>`;
  }
  function exactTable(groups,methods,d,kind,keys) {
    const rows = groups.flatMap(g=>methods.map(m=>{
      const v = g[m];
      const total = denominator(v,kind);
      return `<tr><th scope="row">${esc(g.label)}</th><td>${esc(methodLabel(m,d))}</td><td>${esc(fmt(total))}</td>
      ${keys.map(key=>{
        const applicable = kind !== "matching" || (!heuristic(m) ? Object.hasOwn(MATCH_PRIMARY,key) : MATCH_BASELINE.includes(key));
        if (!applicable) return `<td data-cmp-not-applicable="${esc(key)}">${te("notApplicable")}</td>`;
        return `<td>${esc(v?.[kind] && Object.hasOwn(v[kind],key)?pair(v[kind][key],total):t("na"))}</td>`;
      }).join("")}</tr>`;
    })).join("");
    return `<details class="cmp-exact"><summary>${te("exact")}</summary><div class="table-scroll"><table class="data-table"><caption>${te("exact")}</caption><thead><tr><th scope="col">${te("repo")}</th><th scope="col">${te("method")}</th><th scope="col">n</th>${keys.map(key=>`<th scope="col">${te(key)}</th>`).join("")}</tr></thead><tbody>${rows}</tbody></table></div></details>`;
  }
  function chart(d, groups, methods, kind, keys, title, desc) {
    if(methods.includes("vic_original")) desc=({matching:"originalCoverageDesc",pairAdjusted:"originalPairAdjustedDesc",prEvidence:"originalPrEvidenceDesc"})[kind]||desc;
    if(fullHybrid(d)&&methods.includes("hybrid"))desc=({matching:"hybridUnionCoverage",pairAdjusted:"hybridUnionPRDesc",prEvidence:"hybridUnionSame"})[kind]||desc;
    const {all,repoGroups}=groups;
    const allMax=maxDenominator([all],methods,kind);
    const repoMax=maxDenominator(repoGroups,methods,kind);
    const section = (group,max)=>`<div class="cmp-chart-group" data-cmp-chart-repo="${esc(group.id)}"><h4>${esc(group.label)}</h4>${methods.map(method=>bar(group[method],method,d,kind,max)).join("")}</div>`;
    return `<article class="chart-card cmp-chart" data-cmp-kind="${kind}">
      <div class="cmp-chart-heading"><h3>${te(title)}</h3></div><p class="section-subtitle">${te(desc)}</p>${kind==="matching" && methods.some(heuristic) ? `<p class="note" data-cmp-single-target>${te(methods.includes("vic_original")?"vicOriginalSingleTarget":"baselineSingleTargetNote")}</p>` : ""}${legend(keys)}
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
    return window.RQ1_COMPARISON_I18N?.["scopeStatus_"+value]?.[index] || window.RQ1_RESULTS_I18N?.[value]?.[index] || value || t("na");
  }
  function provenance(d,groups) {
    return `<details class="panel cmp-provenance"><summary>${te("pins")}</summary><p><strong>${te("run")}:</strong> ${esc(runLabel(d))} · <strong>${te("mode")}:</strong> ${te(state.mode)} · ${sourceLink(d.source)}</p>
      <div class="table-scroll"><table class="data-table"><caption>${te("pins")}</caption><thead><tr><th scope="col">${te("repo")}</th><th scope="col">${te("sha")}</th><th scope="col">${te("candidates")}</th><th scope="col">${te("selected")}</th><th scope="col">${te("status")}</th></tr></thead><tbody>
      ${groups.repoGroups.map(g=>`<tr><th scope="row">${esc(g.id)}</th><td><code>${esc(g.row?.sha || t("na"))}</code></td><td>${esc(fmt(number(g.row?.test_candidates)))}</td><td>${esc(fmt(g.primary.total))}</td><td>${esc(scopeStatus(g.row?.scope_status))}</td></tr>`).join("")}
      </tbody></table></div></details>`;
  }
  // Scope settings are deliberately separate from measured rows. A planned
  // next-run configuration cannot alter a historical run or its denominator.
  const REASONS = new Set(["developer_tooling","performance_harness","fixture_only","integration_e2e","non_python_target","repository_policy","documentation","educational_example","ci_infrastructure"]);
  function reasonLabel(reason) { return REASONS.has(reason) ? t("reason_"+reason) : String(reason ?? t("na")); }
  // Human-reviewed rationale, not an implementation of upstream runners. A
  // group applies only to these paths/patterns at this exact pinned snapshot.
  // Counts and decisions below always come from the selected archived rows.
  const scopeGroup=(paths,key,...evidence)=>({paths,key,evidence});
  const SCOPE_AUDIT={
    "apache-airflow":{
      sha:"3d1c11431dd33273b5971e257d51225fd2dbf4f2",
      roots:[
        scopeGroup(["airflow-core/tests","providers","task-sdk/tests","airflow-ctl/tests"],"scopeWhyAirflowUnits",["dev/breeze/src/airflow_breeze/utils/run_tests.py",338,365]),
        scopeGroup(["chart/tests","clients/python"],"scopeWhyAirflowOtherSuites",["dev/breeze/src/airflow_breeze/utils/run_tests.py",357,365]),
        scopeGroup(["dev/breeze/tests"],"scopeWhyAirflowBreezeTests",["dev/breeze/pyproject.toml",100,121]),
        scopeGroup(["dev/registry/tests"],"scopeWhyAirflowRegistry",[".github/workflows/registry-tests.yml",72,73]),
        scopeGroup(["dev/mypy/tests"],"scopeWhyAirflowMypy",["dev/mypy/pyproject.toml",97,99]),
        scopeGroup(["devel-common/tests","shared","scripts"],"scopeWhyAirflowBroad"),
      ],
      patterns:[scopeGroup(["test_*.py"],"scopeWhyAirflowPattern",["pyproject.toml",1061,1064])],
      manual:[
        scopeGroup(["airflow-core/tests/system"],"scopeWhyAirflowSystem",["pyproject.toml",1021,1022]),
        scopeGroup(["dev/breeze/tests/integration_tests"],"scopeWhyAirflowBreezeIntegration",["dev/breeze/pyproject.toml",116,121]),
        scopeGroup(["airflow-e2e-tests/tests"],"scopeWhyAirflowE2E",[".github/workflows/airflow-e2e-tests.yml",207,208]),
        scopeGroup(["task-sdk-integration-tests/tests"],"scopeWhyAirflowSdkIntegration",[".github/workflows/additional-prod-image-tests.yml",292,294])
      ],
      vicRoots:[scopeGroup(["airflow-core/tests/unit","task-sdk/tests","airflow-ctl/tests","providers/*/tests","providers/*/*/tests"],"scopeWhyVicAirflow",["dev/breeze/src/airflow_breeze/utils/run_tests.py",338,365])],
    },
    "apache-libcloud":{
      sha:"7969fcb07ea2a0846157e55f6e5a68568de00fab",
      roots:[
        scopeGroup(["libcloud/test"],"scopeWhyLibcloudRoot",["pyproject.toml",203,210],["tox.ini",36,44]),
        scopeGroup(["integration/storage"],"scopeWhyLibcloudExtra",["tox.ini",310,331])
      ],
      patterns:[scopeGroup(["test_*.py","*_test.py"],"scopeWhyPytestDefaults",["pyproject.toml",203,210])],
      manual:[
        scopeGroup(["integration"],"scopeWhyLibcloudIntegration",["tox.ini",310,331]),
        scopeGroup(["libcloud/test/benchmarks"],"scopeWhyLibcloudBenchmark",["tox.ini",36,44],["tox.ini",395,399])
      ],
      direct:scopeGroup([],"scopeWhyLibcloudDirect",["tox.ini",36,44],["tox.ini",310,331]),
      vicRoots:[scopeGroup(["libcloud/test"],"scopeWhyVicLibcloud",["tox.ini",36,44],["pyproject.toml",203,210])]
    },
    "apache-iceberg-python":{
      sha:"9abf5b1919f5767b8bd70a8fc9135183a7026257",
      roots:[scopeGroup(["tests"],"scopeWhyIcebergRoot",["Makefile",110,111],["pyproject.toml",233,244])],
      patterns:[scopeGroup(["test_*.py","*_test.py"],"scopeWhyPytestDefaults",["pyproject.toml",233,244])],
      manual:[
        scopeGroup(["tests/integration"],"scopeWhyIcebergIntegration",["Makefile",110,111],["Makefile",122,123]),
        scopeGroup(["tests/benchmark","tests/notebooks"],"scopeWhyIcebergOther",["pyproject.toml",233,244]),
      ],
      vicRoots:[scopeGroup(["tests"],"scopeWhyIcebergRoot",["Makefile",110,111],["pyproject.toml",233,244])]
    },
    "apache-burr":{
      sha:"d55f80c52ed98a176a2ff77f610198687e801e4f",
      roots:[
        scopeGroup(["tests"],"scopeWhyBurrRoot",[".github/workflows/python-package.yml",74,76]),
        scopeGroup(["examples"],"scopeWhyBurrExamples",[".github/workflows/python-package.yml",124,142])
      ],
      patterns:[
        scopeGroup(["test_*.py","*_test.py"],"scopeWhyPytestDefaults",["tests/pytest.ini",18,19]),
        scopeGroup(["validate_examples.py"],"scopeWhyBurrExamplePattern",[".github/workflows/python-package.yml",124,142])
      ],
      manual:[
        scopeGroup(["examples"],"scopeWhyBurrManualExamples",[".github/workflows/python-package.yml",124,142]),
        scopeGroup(["tests/integration_tests"],"scopeWhyBurrWholeApp",["tests/integration_tests/test_app.py",56,83]),
        scopeGroup(["tests/integrations/persisters"],"scopeWhyBurrPersisters",[".github/workflows/python-package.yml",74,76],[".github/workflows/python-package.yml",144,186])
      ],
      direct:scopeGroup([],"scopeWhyBurrDirect",[".github/workflows/python-package.yml",74,76]),
      vicRoots:[scopeGroup(["tests"],"scopeWhyVicBurr",[".github/workflows/python-package.yml",74,76])]
    },
    "apache-superset":{
      sha:"0966aa6cf70451fb518c2f3fc636f1c65857195b",
      roots:[
        scopeGroup(["tests"],"scopeWhySupersetRoot",[".github/workflows/superset-python-unittest.yml",100,105],["scripts/python_tests.sh",34,36]),
        scopeGroup(["superset-core/tests"],"scopeWhySupersetCore",[".github/workflows/superset-python-unittest.yml",76,81]),
        scopeGroup(["superset-extensions-cli/tests"],"scopeWhySupersetCli",[".github/workflows/superset-extensions-cli.yml",30,32],[".github/workflows/superset-extensions-cli.yml",53,56]),
        scopeGroup(["superset-frontend/src","superset-frontend/spec","superset-frontend/plugins","superset-frontend/packages","superset-frontend/tools","superset-frontend/playwright"],"scopeWhySupersetFrontend",["superset-frontend/jest.config.js",34,39]),
        scopeGroup(["superset-embedded-sdk/src"],"scopeWhySupersetOtherFrontend",["superset-embedded-sdk/package.json",27,27]),
        scopeGroup(["superset-websocket/spec"],"scopeWhySupersetOtherFrontend",["superset-websocket/package.json",9,9])
      ],
      patterns:[
        scopeGroup(["test_*.py","*_test.py","*_tests.py"],"scopeWhySupersetPatterns",["pytest.ini",18,28],["superset-extensions-cli/pyproject.toml",86,90]),
        scopeGroup(["*.test.[jt]s","*.test.[jt]sx","*_spec.[jt]s","*_spec.[jt]sx"],"scopeWhySupersetFrontendPatterns",["superset-frontend/jest.config.js",34,39])
      ],
      manual:[
        scopeGroup(["tests/integration_tests"],"scopeWhySupersetIntegration",["scripts/python_tests.sh",34,36]),
        scopeGroup(["tests/testcontainers"],"scopeWhySupersetContainers",[".github/workflows/testcontainers.yml",193,195],["pytest.ini",18,28]),
        scopeGroup(["superset-frontend/playwright/tests"],"scopeWhySupersetPlaywright",["superset-frontend/playwright.config.ts",25,28])
      ],
      vicRoots:[
        scopeGroup(["tests"],"scopeWhyVicSuperset",[".github/workflows/superset-python-unittest.yml",100,105]),
        scopeGroup(["superset-core/tests"],"scopeWhySupersetCore",[".github/workflows/superset-python-unittest.yml",76,81]),
        scopeGroup(["superset-extensions-cli/tests"],"scopeWhySupersetCli",[".github/workflows/superset-extensions-cli.yml",53,56])
      ]
    }
  };
  function scopeAudit(repo,sha) {
    const a=Object.hasOwn(SCOPE_AUDIT,repo)?SCOPE_AUDIT[repo]:null;
    return a?.sha===sha?a:null;
  }
  function scopeAuditLinks(repo,sha,descriptor) {
    return descriptor?.evidence?.length?'<small class="cmp-audit-links">'+descriptor.evidence.map(([path,start,end])=>pinnedRunnerLink({id:repo},{view:{sha}},{path,start,end})).join(" · ")+'</small>':"";
  }
  function scopePathReason(repo,sha,paths,entries) {
    if (!Array.isArray(paths)||!paths.length) return pathList(paths);
    if (!entries) return pathList(paths)+`<p class="muted">${te("scopeAuditUnavailable")}</p>`;
    const rendered=new Set();
    const explanations=entries.flatMap(group=>{
      const matched=paths.filter(path=>group.paths.includes(path));
      if (!matched.length) return [];
      matched.forEach(path=>rendered.add(path));
      return [`<li><span>${matched.map(path=>`<code>${esc(path)}</code>`).join(" · ")}</span>
        <small>${te(group.key)}</small>${scopeAuditLinks(repo,sha,group)}</li>`];
    });
    const remaining=paths.filter(path=>!rendered.has(path));
    if (remaining.length) explanations.push(...remaining.map(path=>`<li><code>${esc(path)}</code><small>${te("scopeAuditUnavailable")}</small></li>`));
    return `<ul class="cmp-path-list cmp-audit-list">${explanations.join("")}</ul>`;
  }
  const RUNNER_SCOPE_POLICY="airflow-breeze-pytest-runner-v3";
  const BREEZE_SCOPE_POLICIES=new Set(["airflow-breeze-v1","airflow-breeze-pytest-v2",RUNNER_SCOPE_POLICY]);
  function scopePolicyName(policy) {
    return t(policy===RUNNER_SCOPE_POLICY?"v3Policy":policy==="airflow-breeze-pytest-v2"?"v2Policy":policy==="airflow-breeze-v1"?"v1Policy":"olderPolicy");
  }
  function scopeModeReason(repo,row,policy) {
    const mode=row?.mode,status=row?.scope_status,audit=scopeAudit(repo,row?.sha);
    let key=null,extra="";
    if (mode==="included") key="scopeWhyIncluded";
    else if (mode==="automatic") {
      key={applied:"scopeWhyAutomaticApplied",no_supported_rule:"scopeWhyAutomaticDirect",no_eligible_match:"scopeWhyNoEligible",unresolved_rule:"scopeWhyAutomaticUnresolved",incomplete_evidence:"scopeWhyAutomaticIncomplete"}[status]||"scopeWhyModeUnknown";
      // Same pin does not mean same parser: v3 supports the previously
      // unsupported ordinary tox/CI ignores. Never reuse the old explanation
      // for a v3 row, even if its saved result happens to retain all paths.
      if (status==="no_supported_rule"&&audit?.direct&&policy!==RUNNER_SCOPE_POLICY) extra=`<small>${te(audit.direct.key)}</small>${scopeAuditLinks(repo,row.sha,audit.direct)}`;
    } else if (mode==="manual") key={applied:"scopeWhyManual",partial_match:"scopeWhyManualPartial",no_eligible_match:"scopeWhyNoEligible",baseline:"scopeWhyManualUnset",disabled:"scopeWhyManualUnset",not_configured:"scopeWhyManualUnset",configured_empty:"scopeWhyManualUnset"}[status]||"scopeWhyModeUnknown";
    else key="scopeWhyModeUnknown";
    return `${te(key)}${extra}`;
  }
  function scopeModeOverview(repo,settings,row) {
    if (!row) return "";
    const rows=(settings?.rows||[]).filter(r=>r.repo===repo&&r.sha===row.sha&&["included","automatic","manual"].includes(r.mode));
    const byMode=new Map(rows.map(r=>[r.mode,r]));
    byMode.set(row.mode,row);
    return `<div class="cmp-scope-decisions"><h4>${te("scopeWhyModes")}</h4>
      ${["included","automatic","manual"].map(mode=>{
        const decision=byMode.get(mode);
        return `<div data-cmp-scope-decision="${esc(mode)}" data-cmp-scope-status="${esc(decision?.scope_status||"unavailable")}"${mode===state.mode?' class="is-current"':''}><strong>${te(mode)}</strong> · ${decision?esc(scopeStatus(decision.scope_status)):te("notRecorded")}
          ${decision?`<span class="cmp-rule-kind">${te("modeRemoved",{count:fmt(number(decision.excluded_files))})}</span><p>${scopeModeReason(repo,decision,settings?.automaticScopePolicy)}</p>`:""}</div>`;
      }).join("")}</div>`;
  }
  function repoSetting(settings,key,repo) {
    const value=settings?.[key];
    return Array.isArray(value) ? value : value && Object.hasOwn(value,repo) && Array.isArray(value[repo]) ? value[repo] : null;
  }
  function pathList(paths) {
    if (!Array.isArray(paths)) return `<span class="muted">${te("notRecorded")}</span>`;
    if (!paths.length) return `<span class="muted">${te("noPaths")}</span>`;
    return `<ul class="cmp-path-list">${paths.map(path=>`<li><code>${esc(path)}</code></li>`).join("")}</ul>`;
  }
  function manualList(paths,research,repo,sha,audit) {
    if (!Array.isArray(paths) || !paths.length) return pathList(paths);
    if (audit) return scopePathReason(repo,sha,paths,audit.manual);
    return `<ul class="cmp-path-list">${paths.map(path=>{
      // Only explain a specific rationale when the same path has an explicitly
      // recorded research rule; never invent a reason for an old manual list.
      const evidence=Array.isArray(research)?research.find(rule=>rule?.path===path):null;
      return `<li><code>${esc(path)}</code> · ${esc(evidence?reasonLabel(evidence.reason):t("manualReasonUnknown"))}</li>`;
    }).join("")}</ul>`;
  }
  function recordedScopeEvidence(repo,row,evidence) {
    const source=typeof evidence?.source==="string"?evidence.source:null;
    const match=row?.mode==="automatic"&&source?source.match(/^([^:]+):(\d+)(?:-(\d+))?$/):null;
    return source?`<small class="cmp-rule-source" lang="en">${esc(source)}</small>${match?`<small class="cmp-audit-links">${pinnedRunnerLink({id:repo},{view:{sha:row.sha}},{path:match[1],start:Number(match[2]),end:Number(match[3]||match[2])})}</small>`:""}`:"";
  }
  function recordedRunnerReason(reason) {
    if (typeof reason!=="string") return "";
    const key=reason.startsWith("Ordinary tox pytest")?"scopeEvidenceTox":reason.startsWith("Ordinary GitHub Actions pytest")?"scopeEvidenceCI":null;
    return key?`<small class="cmp-rule-kind">${te(key)}</small>`:"";
  }
  function scopeTable(rules,{measured=false,automatic=false,repo=null,row=null,audit=null}={}) {
    if (!Array.isArray(rules)) return `<p class="muted">${te("notRecorded")}</p>`;
    if (!rules.length) return `<p class="muted">${te("noRules")}</p>`;
    const rows=automatic ? rules.flatMap(rule=>(Array.isArray(rule?.targets)?rule.targets:[]).map(target=>({
      path:target?.path,kind:rule?.kind,reason:rule?.reason,source:rule?.source,excluded_files:target?.eligible,alsoSupportedBy:target?.also_supported_by
    }))) : rules;
    if (!rows.length) return `<p class="muted">${te("noRules")}</p>`;
    return `<div class="table-scroll cmp-scope-table"><table class="data-table"><thead><tr><th scope="col">${te("pathRule")}</th><th scope="col">${te("reason")}</th>${measured?`<th scope="col">${te(automatic?"eligibleRemoved":"candidateRemoved")}</th>`:""}</tr></thead><tbody>
      ${rows.map(rule=>{
        const manual=automatic&&row?.mode==="manual"?audit?.manual?.find(group=>group.paths.includes(rule.path)):null;
        const reason=manual?te(manual.key):esc(reasonLabel(rule.reason));
        const inspect= !automatic&&audit&&REASONS.has(rule.reason)?pinnedScopePath(repo,row?.sha,rule.path,rule.kind):"";
        return `<tr><td><code>${esc(rule.path ?? t("na"))}</code><small class="cmp-rule-kind">${te(rule.kind==="file"?"filePath":"folderPath")}</small></td><td>${reason}${manual?scopeAuditLinks(repo,row.sha,manual):""}
          ${automatic?recordedRunnerReason(rule.reason):""}${recordedScopeEvidence(repo,row,rule)}
          ${Array.isArray(rule.alsoSupportedBy)&&rule.alsoSupportedBy.length?`<small class="cmp-rule-kind">${te("scopeAlsoSupported")}</small>${rule.alsoSupportedBy.map(evidence=>`<small lang="en">${esc(evidence?.reason||"")}</small>${recordedScopeEvidence(repo,row,evidence)}`).join("")}`:""}
          ${inspect}${!automatic&&audit?'<small class="cmp-rule-kind">'+te("scopeResearchNotRunner")+'</small>':""}</td>${measured?`<td>${esc(fmt(number(rule.excluded_files)))}</td>`:""}</tr>`;
      }).join("")}</tbody></table></div>`;
  }
  function repoScopeCard(repo,settings,row,planned=false,single=false) {
    const folders=row?.test_folders ?? repoSetting(settings,"testFolders",repo);
    const patterns=row?.patterns ?? repoSetting(settings,"patterns",repo);
    const research=row?.research_scope_rules ?? repoSetting(settings,"researchExclusions",repo) ?? (settings?.researchExclusions && typeof settings.researchExclusions==="object" ? [] : null);
    const manual=repoSetting(settings,"manualExcludeFolders",repo);
    const actual=row?.scope_rules;
    const researchN=number(row?.research_scope_excluded_files);
    const scopeCount=number(row?.rq1_scope_excluded_files);
    const researchCount=researchN===null?t("na"):fmt(researchN);
    const modeCount=number(row?.excluded_files);
    const audit=scopeAudit(repo,row?.sha);
    return `<details class="cmp-repo-scope"${single?" open":""}><summary><strong>${esc(repo)}</strong>${row?`<span>${te("researchRemoved",{count:researchCount})} · ${te("modeRemoved",{count:fmt(modeCount)})}</span>`:""}</summary>
      ${row?.sha?`<p class="cmp-pin"><span>${te("sha")}</span> <code>${esc(row.sha)}</code></p>`:""}
      ${audit?`<p class="cmp-scope-audit-note">${te("scopeAuditAtPin")} <a href="../Wilson/DISCOVERY_RATIONALE.md">${te("scopeAuditDoc")} ↗</a></p>`:""}
      <div class="cmp-scope-lists"><div><h4>${te("testFolders")} · ${te("scopeWhyInclude")}</h4>${scopePathReason(repo,row?.sha,folders,audit?.roots)}</div><div><h4>${te("filenamePatterns")} · ${te("scopeWhyPatterns")}</h4>${scopePathReason(repo,row?.sha,patterns,audit?.patterns)}</div></div>
      ${scopeModeOverview(repo,settings,row)}
      <h4>${te("researchRules")}</h4>${row && researchN===null?`<p class="muted">${te("researchUnknown")}</p>`:""}
      <p class="muted">${te("scopeResearchWhy")}</p>
      ${scopeTable(research,{measured:Array.isArray(row?.research_scope_rules),repo,row,audit})}
      ${row?`<p class="muted">${te("retentionDifference",{count:fmt(scopeCount)})}</p><h4>${te("appliedModeRules",{mode:t(state.mode)})}</h4>${scopeTable(actual,{measured:true,automatic:true,repo,row,audit})}
        <p class="muted">${te("overlappingRules")}</p>${Array.isArray(row.scope_notes)&&row.scope_notes.length?`<details class="cmp-scope-notes"><summary>${te("scopeNotes")}</summary><ul>${row.scope_notes.map(note=>`<li>${esc(note)}</li>`).join("")}</ul></details>`:""}`:""}
      <h4>${te("manualFolderSettings")}</h4><p class="muted">${te("manualFolderNote")}</p>${manualList(manual,research,repo,row?.sha,audit)}
    </details>`;
  }
  function scopePanel(d, groups) {
    const configured=currentData?.configured || {};
    const plannedRepos=[...configuredRepoNames(currentData)].sort();
    const pending=(configured.methodReady ?? configured.ready)!==true;
    const revisionName=scopePolicyName(d.automaticScopePolicy);
    const runnerPolicyNotice=d.automaticScopePolicy===RUNNER_SCOPE_POLICY?te("scopeRunnerV3Saved"):configured.automaticScopePolicy===RUNNER_SCOPE_POLICY?te("scopeRunnerHistorical"):"";
    return `<article class="panel cmp-scope-panel"><header><div><span class="eyebrow">${te("scopeKicker")}</span><h3>${te("scopeTitle")}</h3></div><span class="badge badge-neutral">${esc(revisionName)}</span></header>
      <p class="section-subtitle">${te("testFolderExplanation")}</p><p class="section-subtitle">${te("scopeDistinction")}</p>
      ${runnerPolicyNotice?`<p class="note" data-cmp-scope-policy="${esc(d.automaticScopePolicy||"historical")}">${runnerPolicyNotice} <a href="../Wilson/RUNNER_SCOPE_V3.md">${te("scopeRunnerAuditLink")} ↗</a></p>`:""}
      <p class="section-subtitle">${te("scopeAuditBoundary")} <a href="../Wilson/DISCOVERY_RATIONALE.md">${te("scopeAuditDoc")} ↗</a></p>
      <h4 class="cmp-scope-heading">${te("savedScope",{run:datasetId(d)})}</h4>
      <div class="cmp-repo-scope-list">${groups.repoGroups.map(group=>repoScopeCard(group.id,d,group.row,false,groups.repoGroups.length===1)).join("") || `<p class="muted">${te("chooseRepos")}</p>`}</div>
      ${plannedRepos.length?`<details class="cmp-planned-scope"${pending?" open":""}><summary><strong>${te("nextConfig")}</strong><span class="badge ${pending?"badge-neutral":"badge-ready"}">${te(pending?"configPending":"configPresent")}</span></summary><p>${te("nextConfigNote")}</p>${configured.automaticScopePolicy===RUNNER_SCOPE_POLICY?`<p data-cmp-planned-policy="${RUNNER_SCOPE_POLICY}"><strong>${te("v3Policy")}</strong> · ${te("scopeRunnerV3Planned")}</p>`:""}<div class="cmp-repo-scope-list">${plannedRepos.map(repo=>repoScopeCard(repo,configured,null,true,plannedRepos.length===1)).join("")}</div></details>`:""}
    </article>`;
  }
  const DISCOVERY_COLORS={both_detectors:"#98c9b4",tree_sitter_only:"#b8d7cb",pattern_only:"#cee5df",test_candidates:"#98c9b4",other_parsed:"#bdcede",parse_errors:"#eed0a3",incomplete_artifacts:"#dfbfd4",retained_scope:"#98c9b4",excluded_scope:"#dfc8b2",
    native_selected:"#c8b5e6",native_non_test:"#bdcede",native_excluded:"#eed0a3",native_non_python:"#dfe5e8"};
  const DISCOVERY_KEYS=["total","test_candidates","other_parsed","parse_errors","incomplete_artifacts","both_detectors","tree_sitter_only","pattern_only","rq1_selected","rq1_scope_excluded_files","research_scope_excluded_files"];
  function discoveryView(row) {
    return Object.fromEntries(DISCOVERY_KEYS.map(key=>[key,number(row?.[key])]));
  }
  function discoveryPartition(view,overlap) {
    const detectorKeys=["both_detectors","tree_sitter_only","pattern_only"];
    if (overlap && sum(detectorKeys.map(key=>view[key]))!==view.test_candidates) return null;
    const keys=[...(overlap?detectorKeys:["test_candidates"]),"other_parsed","parse_errors","incomplete_artifacts"];
    const values=counts(view,keys);
    return validPartition(values,view.total)?values:null;
  }
  function discoveryBar(values,total,max,label) {
    if (!values || total===null) return `<div class="cmp-bar unavailable">${te("notRecorded")}</div>`;
    if (!total) return `<div class="cmp-bar cmp-empty-bar">0 · ${te("na")}</div>`;
    const scaleMax=state.scale==="share"?total:(max || total);
    return `<div class="cmp-bar progress" role="group" aria-label="${esc(label)}">${Object.entries(values).filter(([,n])=>n>0).map(([key,n])=>{
      const width=n*100/scaleMax;
      const text=`${t(key)}: ${pair(n,total)}`;
      return `<span class="progress-bar cmp-segment${["both_detectors","test_candidates","retained_scope","native_selected"].includes(key)?" progress-bar-striped progress-bar-animated":""}" tabindex="0" role="img" aria-label="${esc(text)}" title="${esc(text)}" data-cmp-discovery-segment="${key}" data-cmp-discovery-value="${n}" style="--cmp-color:${DISCOVERY_COLORS[key]};width:${width.toFixed(8)}%">${width>=10?esc(state.scale==="share"?share(n,total):fmt(n)):""}</span>`;
    }).join("")}</div>`;
  }
  function repositoryComposition(d) {
    // Figure 0 is the complete pinned regular-file census. Do not filter it
    // by the Python discovery language, method, or exclusion mode.
    const figure=(d.figures || []).find(item=>item.id==="languages");
    const chart=figure && window.RQ1_CHARTS?.render(figure,{
      locale, dataset:d, repos:[...state.repos], mode:null, basis:"primary",
      scale:state.scale, selectionLocked:true
    });
    return `<article class="chart-card cmp-chart cmp-composition-chart" data-cmp-kind="composition">
      <div class="title-row"><h3>${te("compositionTitle")}</h3><span class="badge badge-neutral">Figure 0</span></div>
      <p class="section-subtitle">${te("compositionDesc")}</p>
      ${chart || `<div class="empty-state">${te("compositionUnavailable")}</div>`}
    </article>`;
  }
  // The internal Baseline consumes Wilson's selected paths. Vic's independently
  // produced folder census is useful context, but has its own pin and units.
  function vicDiscoveryView(entry) {
    const values=counts(entry?.counts,["folderFiles","nonPython","excludedPython","pythonKept","nonTestName","detectedTests"]);
    if (!/^[0-9a-f]{40}$/.test(entry?.sha || "") ||
        !validPartition(counts(values,["nonPython","excludedPython","pythonKept"]),values.folderFiles) ||
        !validPartition(counts(values,["nonTestName","detectedTests"]),values.pythonKept)) return null;
    return {sha:entry.sha,counts:values,total:values.folderFiles,selected:values.detectedTests,scope:entry.scope,
      segments:{native_selected:values.detectedTests,native_non_test:values.nonTestName,
        native_excluded:values.excludedPython,native_non_python:values.nonPython}};
  }
  // Each registered independent discovery source can contribute one row per
  // selected repository. Additional methods need a validated source and a
  // projection, not new hard-coded bars or changes to the shared cohort.
  const VIC_NATIVE={id:"vic-standalone",method:"baseline",source:"vicDiscoveryReference",kind:"native-vic-aggregate",
    label:"nativeVicBar",sourceLabel:"nativeOriginalSource",selectedLabel:"nativeFilenameTests",missingLabel:"nativeUnavailable",
    denominator:"nativeFolderFiles",project:vicDiscoveryView};
  const VIC_REPLAY={...VIC_NATIVE,id:"vic-runner-replay",source:"vicDiscoveryReplay",kind:"vic-style-runner-replay",
    label:"replayVicBar",sourceLabel:"replayVicSource"};
  function vicSource(series,group) {
    const reference=currentData?.[series.source];
    const view=reference?.schemaVersion===1&&reference.sourceKind===series.kind
      ?series.project(reference.repositories?.[group.id]):null;
    return {...series,view,samePin:view?view.sha===group.row?.sha:null};
  }
  function vicReferenceChoice(group) {
    const native=vicSource(VIC_NATIVE,group), replay=vicSource(VIC_REPLAY,group);
    // Prefer original evidence at this exact pin; otherwise use an explicitly
    // labelled replay at this pin. A native result from another pin remains
    // historical evidence, never a newly measured observation. Do not use
    // a different-pin replay as a fallback.
    const chosen=native.samePin?native:replay.samePin?replay:native.view?native:{...VIC_REPLAY,view:null,samePin:null};
    const sameScopeCounts=native.samePin&&replay.samePin&&Object.keys(native.view.counts)
      .every(key=>native.view.counts[key]===replay.view.counts[key]);
    return {...chosen,
      scope:chosen.kind===VIC_REPLAY.kind?chosen.view?.scope:sameScopeCounts?replay.view.scope:null,
      historicalNative:chosen.kind===VIC_REPLAY.kind&&native.view?native.view:null,
      mismatchedReplay:replay.view&&!replay.samePin?replay.view:null};
  }
  function discoveryReferenceViews(d,group) {
    return state.methods.has("baseline")&&methodAvailable(d,"baseline")?[vicReferenceChoice(group)]:[];
  }
  function discoveryReferenceBar(series,maximum) {
    const {view,samePin}=series;
    if (!view) return `<div class="cmp-discovery-reference-row cmp-discovery-reference-missing" data-cmp-discovery-reference="${esc(series.id)}" data-cmp-reference-pin="unavailable"><span>${te("nativeReferenceLegend")} · ${te(series.missingLabel)}</span></div>`;
    const title=te(series.label);
    return `<div class="cmp-row cmp-discovery-reference-row" data-cmp-discovery-reference="${esc(series.id)}" data-cmp-reference-pin="${samePin?"same":"different"}" data-cmp-reference-selected="${view.selected}" data-cmp-reference-total="${view.total}" data-cmp-reference-source-kind="${esc(series.kind)}">
      <div class="cmp-row-label"><span class="cmp-native-reference-title"><i aria-hidden="true" class="cmp-method-dot ${esc(series.method)}"></i><strong>${title}</strong> <small class="cmp-native-pin-status ${samePin?"is-same":"is-different"}" title="${esc(view.sha)}">${te(samePin?"nativeSamePin":"nativeDifferentPin")}</small>${!samePin?`<span class="badge badge-neutral">${te("nativeHistoricalSource")}</span>`:""}</span>
        <span class="cmp-native-reference-values"><strong>${esc(pair(view.selected,view.total))}</strong> ${te(series.selectedLabel)} · <span class="cmp-denominator">n = ${esc(fmt(view.total))} · ${te(series.denominator)}</span></span></div>
      ${discoveryBar(view.segments,view.total,maximum,t(series.label))}
    </div>`;
  }
  const REPLAY_NOTES=new Set(["vic_airflow_original_scope","vic_pyiceberg_original_scope","libcloud_ordinary_unit_scope","burr_ordinary_ci_mixed_scope","superset_unit_ci_scope"]);
  const REPLAY_SKIP_REASONS=new Set(["system","integration","fixture","benchmark","notebook","runner-ignore","example"]);
  const VIC_UPSTREAM_REPOS={"apache-airflow":"apache/airflow","apache-iceberg-python":"apache/iceberg-python",
    "apache-burr":"apache/burr","apache-libcloud":"apache/libcloud","apache-superset":"apache/superset"};
  const REFERENCE_COUNT_FIELDS=[["folderFiles","nativeFolderFiles"],["nonPython","native_non_python"],["excludedPython","native_excluded"],
    ["pythonKept","nativePythonKept"],["nonTestName","native_non_test"],["detectedTests","nativeFilenameTests"]];
  function referenceCountsMarkup(view) {
    return `<dl class="cmp-reference-counts">${REFERENCE_COUNT_FIELDS.map(([key,label])=>`<div><dt>${te(label)}</dt><dd>${esc(fmt(view.counts[key]))}</dd></div>`).join("")}</dl>`;
  }
  function historicalReferenceMarkup(view) {
    return view?`<div class="cmp-reference-historical"><strong>${te("historicalVicRetained")}</strong><p>${te("historicalVicRetainedNote")}</p><code>${esc(view.sha)}</code>${referenceCountsMarkup(view)}</div>`:"";
  }
  function pinnedRunnerLink(group,series,item) {
    const label=`${item.path}:${item.start}–${item.end}`;
    const slug=Object.hasOwn(VIC_UPSTREAM_REPOS,group.id)?VIC_UPSTREAM_REPOS[group.id]:null;
    const pieces=typeof item.path==="string"?item.path.split("/"):[];
    if (!slug||!pieces.length||pieces.some(piece=>!piece||piece==="."||piece===".."||piece.includes("\\")||[...piece].some(ch=>ch.charCodeAt(0)<32))||
        !/^[0-9a-f]{40}$/.test(series.view.sha)||!Number.isSafeInteger(item.start)||!Number.isSafeInteger(item.end)||
        item.start<1||item.end<item.start) return `<code>${esc(label)}</code>`;
    const url=`https://github.com/${slug}/blob/${series.view.sha}/${pieces.map(encodeURIComponent).join("/")}#L${item.start}-L${item.end}`;
    return `<a href="${esc(url)}" target="_blank" rel="noopener noreferrer"><code>${esc(label)}</code> ↗</a>`;
  }
  function pinnedScopePath(repo,sha,path,kind) {
    const slug=Object.hasOwn(VIC_UPSTREAM_REPOS,repo)?VIC_UPSTREAM_REPOS[repo]:null;
    const pieces=typeof path==="string"?path.split("/"):[];
    if (!slug||!pieces.length||pieces.some(piece=>!piece||piece==="."||piece===".."||piece.includes("\\")||[...piece].some(ch=>ch.charCodeAt(0)<32))||
        !/^[0-9a-f]{40}$/.test(sha)||!["file","folder"].includes(kind)) return "";
    const url=`https://github.com/${slug}/${kind==="file"?"blob":"tree"}/${sha}/${pieces.map(encodeURIComponent).join("/")}`;
    return `<small class="cmp-audit-links"><a href="${esc(url)}" target="_blank" rel="noopener noreferrer">${te("scopeInspectPath")} ↗</a> · <a href="../Wilson/DISCOVERY_RATIONALE.md">${te("scopeAuditDoc")} ↗</a></small>`;
  }
  function referenceEvidence(group,series) {
    if (!series.view) return "";
    const scope=series.scope;
    const audit=scopeAudit(group.id,series.view.sha);
    const reason=key=>REPLAY_SKIP_REASONS.has(key)?t("replayReason_"+key):String(key??t("na"));
    const excluded=Array.isArray(scope?.exclusions)?scope.exclusions:[];
    const evidence=Array.isArray(scope?.evidence)?scope.evidence:[];
    const skipMarkup=excluded.length?`<ul class="cmp-path-list">${excluded.map(rule=>`<li><code>${esc(rule.path)}</code> · ${te(rule.kind==="file"?"filePath":"folderPath")} · ${esc(reason(rule.reason))}</li>`).join("")}</ul>`:`<p class="muted">${te("noRules")}</p>`;
    const evidenceMarkup=evidence.length?`<ul class="cmp-reference-evidence-paths">${evidence.map(item=>`<li>${pinnedRunnerLink(group,series,item)}<small lang="en">${esc(item.description)}</small></li>`).join("")}</ul>`:`<p class="muted">${te("notRecorded")}</p>`;
    const notes=REPLAY_NOTES.has(scope?.note)?`<p class="cmp-reference-audit-note">${te("replayNote_"+scope.note)}</p>`:"";
    return `<details class="cmp-reference-detail" data-cmp-reference-evidence="${esc(group.id)}"><summary><strong>${esc(group.label)}</strong> · ${te(series.sourceLabel)} · ${te("referenceEvidenceTitle")}</summary>
      <p>${te("nativePin")}: <code>${esc(series.view.sha)}</code> · ${te(series.samePin?"nativeSamePin":"nativeDifferentPin")}</p>
      ${referenceCountsMarkup(series.view)}
      ${scope?`
        ${series.kind===VIC_NATIVE.kind?`<p class="muted">${te("replayCorroboratedNative")}</p>`:""}
        ${notes}<div class="cmp-reference-scope-grid"><div><h5>${te("referenceRoots")} · ${te("scopeWhyInclude")}</h5>${scopePathReason(group.id,series.view.sha,scope.folders,audit?.vicRoots)}</div><div><h5>${te("filenamePatterns")} · ${te("scopeWhyPatterns")}</h5>${scopePathReason(group.id,series.view.sha,scope.patterns,audit?.patterns)}</div><div><h5>${te("referenceExclusions")}</h5><p class="muted">${te("scopeWhyVicExclusions")}</p>${skipMarkup}</div></div>
        <h5>${te("referenceRunnerEvidence")}</h5><p class="muted">${te("referenceEvidenceOriginalLanguage")}</p>${evidenceMarkup}
        <p class="muted">${te("replayScopeBoundary")} <a href="../Wilson/DISCOVERY_RATIONALE.md">${te("scopeAuditDoc")} ↗</a></p>`:
        `<p class="muted">${te("nativeScopeOriginalOnly")} <a href="../Vic/README.md">${te("nativeReferenceMethod")} ↗</a></p>`}
      ${historicalReferenceMarkup(series.historicalNative)}
    </details>`;
  }
  function nativeDiscoveryReference(d,groups) {
    if (!state.methods.has("baseline") || !methodAvailable(d,"baseline")) return "";
    const native=currentData?.vicDiscoveryReference,replay=currentData?.vicDiscoveryReplay;
    if (![native,replay].some(x=>x?.schemaVersion===1&&["native-vic-aggregate","vic-style-runner-replay"].includes(x.sourceKind)))
      return `<aside class="cmp-native-scope"><h4>${te("nativeDiscoveryTitle")}</h4><p class="muted">${te("nativeDiscoveryUnavailable")}</p></aside>`;
    const choices=groups.repoGroups.map(group=>[group,vicReferenceChoice(group)]);
    const rows=choices.map(([g,series])=>{
      const values=series.view?.counts;
      const valid=Boolean(series.view);
      const same=valid && series.samePin;
      const label=valid ? same?"nativeSamePin":"nativeDifferentPin" : "nativeUnavailable";
      const pin=valid?`<small class="cmp-native-pins" title="${esc(series.view.sha)}">${te("nativePin")}: <code>${esc(series.view.sha.slice(0,8))}</code></small>`:"";
      const savedPin=g.row?.sha?`<small class="cmp-native-pins" title="${esc(g.row.sha)}">${te("sharedPin")}: <code>${esc(g.row.sha.slice(0,8))}</code></small>`:"";
      return `<tr data-cmp-native-repo="${esc(g.id)}" data-cmp-native-pin="${same?"same":valid?"different":"unavailable"}" data-cmp-reference-source-kind="${valid?esc(series.kind):"unavailable"}">
        <th scope="row">${esc(g.label)}${valid?`<span class="cmp-reference-source-kind">${te(series.sourceLabel)}${!same?` · ${te("nativeHistoricalSource")}`:""}</span>`:""}<span class="cmp-native-pin-status ${same?"is-same":valid?"is-different":""}">${te(label)}</span>${savedPin}${pin}
          ${series.historicalNative?`<small class="cmp-native-pins">${te("historicalVicRetained")}: <code title="${esc(series.historicalNative.sha)}">${esc(series.historicalNative.sha.slice(0,8))}</code></small>`:""}
          ${!valid&&series.mismatchedReplay?`<small class="cmp-native-pins">${te("replayWrongPin")} · <code>${esc(series.mismatchedReplay.sha.slice(0,8))}</code></small>`:""}</th>
        <td>${esc(fmt(number(g.row?.total)))}</td><td>${esc(fmt(number(g.row?.rq1_selected)))}</td>
        ${["folderFiles","pythonKept","detectedTests"].map(key=>`<td class="cmp-native-vic" data-cmp-native-field="${key}">${esc(fmt(valid?values[key]:null))}</td>`).join("")}
        </tr>`;
    }).join("");
    const sourceList=source=>(Array.isArray(source?.sources)?source.sources:[]).filter(item=>typeof item?.path==="string").map(item=>`<code>${esc(item.path)}</code>`).join(" · ");
    const nativeSources=sourceList(native), replaySources=sourceList(replay);
    return `<aside class="cmp-native-scope" data-cmp-native-reference>
      <h4>${te("nativeDiscoveryTitle")}</h4><p>${te("nativeDiscoveryDesc")}</p>
      <div class="table-scroll"><table class="data-table cmp-native-table"><thead>
      <tr><th rowspan="2" scope="col">${te("repo")}</th><th colspan="2" scope="colgroup">${te("nativeSharedGroup")}</th><th colspan="3" scope="colgroup" class="cmp-native-vic">${te("nativeVicGroup")}</th></tr>
      <tr><th scope="col">${te("nativeSharedScanned")}</th><th scope="col">${te("selected")}</th><th scope="col" class="cmp-native-vic">${te("nativeFolderFiles")}</th><th scope="col" class="cmp-native-vic">${te("nativePythonKept")}</th><th scope="col" class="cmp-native-vic">${te("nativeFilenameTests")}</th></tr></thead>
      <tbody>${rows}</tbody></table></div>
      <div class="cmp-reference-details">${choices.map(([g,series])=>referenceEvidence(g,series)).join("")}</div>
      <small class="muted">${te("nativeDiscoveryBoundary")}${nativeSources?` · ${te("nativeReferenceSources")}: ${nativeSources}`:""}${replaySources?` · ${te("replayReferenceSources")}: ${replaySources}`:""} ${replay?.source==="web/data/vic_discovery_replay.json"?`<a href="web/data/vic_discovery_replay.json">${te("replayReferenceJson")} ↗</a> · `:""}<a href="../Wilson/VIC_DISCOVERY_AUDIT.md">${te("replayAuditMethod")} ↗</a> · <a href="../Vic/README.md">${te("nativeReferenceMethod")} ↗</a></small>
    </aside>`;
  }
  function discoveryChart(d,groups) {
    const list=groups.repoGroups.map(g=>({id:g.id,label:g.label,view:discoveryView(g.row),references:discoveryReferenceViews(d,g)}));
    const aggregateView=Object.fromEntries(DISCOVERY_KEYS.map(key=>[key,sum(list.map(g=>g.view[key]))]));
    const all={id:"*",label:t("aggregate"),view:aggregateView};
    const overlap=list.length>0 && list.every(g=>validPartition(counts(g.view,["both_detectors","tree_sitter_only","pattern_only"]),g.view.test_candidates));
    const keys=[...(overlap?["both_detectors","tree_sitter_only","pattern_only"]:["test_candidates"]),"other_parsed","parse_errors","incomplete_artifacts"];
    const referenceKeys=[...new Set(list.flatMap(g=>g.references.flatMap(series=>Object.keys(series.view?.segments || {}))))];
    const maxTotal=Math.max(0,...list.map(g=>g.view.total || 0),...list.flatMap(g=>g.references.map(series=>series.view?.total || 0)));
    const maxCands=Math.max(0,...list.map(g=>g.view.test_candidates || 0));
    const block=(group,maximum,maximumCands)=>{
      const v=group.view;
      const retention={retained_scope:v.rq1_selected,excluded_scope:v.rq1_scope_excluded_files};
      const validRetention=validPartition(retention,v.test_candidates)?retention:null;
      return `<div class="cmp-chart-group cmp-discovery-group" data-cmp-discovery-repo="${esc(group.id)}"><h4>${esc(group.label)}</h4>
        <div class="cmp-discovery-counts"><span><strong>${esc(fmt(v.total))}</strong> ${te("scannedFiles")}</span><span><strong>${esc(pair(v.test_candidates,v.total))}</strong> ${te("candidates")}</span><span><strong>${esc(pair(v.rq1_selected,v.test_candidates))}</strong> ${te("selectedOfCandidates")}</span></div>
        <div class="cmp-row"><div class="cmp-row-label"><span>${te("discoveryPartition")}</span><span class="cmp-denominator">n = ${esc(fmt(v.total))}</span></div>${discoveryBar(discoveryPartition(v,overlap),v.total,maximum,t("discoveryPartition"))}</div>
        <div class="cmp-row"><div class="cmp-row-label"><span>${te("retentionPartition")}</span><span class="cmp-denominator">n = ${esc(fmt(v.test_candidates))}</span></div>${discoveryBar(validRetention,v.test_candidates,maximumCands,t("retentionPartition"))}</div>
        ${v.research_scope_excluded_files!==null?`<p class="muted cmp-discovery-footnote">${te("researchRemoved",{count:fmt(v.research_scope_excluded_files)})}</p>`:""}
        ${(group.references || []).map(series=>discoveryReferenceBar(series,maximum)).join("")}
      </div>`;
    };
    return `<article class="chart-card cmp-chart cmp-discovery-chart" data-cmp-kind="discovery"><div class="title-row"><h3>${te("discoveryTitle")}</h3><span class="badge badge-neutral">${te("commonDiscoveryLabel")}</span></div><p class="section-subtitle">${te("commonDiscoveryDesc")} <a href="#rq1-stage-2">${te("jumpPairing")} →</a> · <a href="#rq1-stage-3">${te("jumpTiming")} →</a></p><p class="section-subtitle">${te("discoveryDesc")}</p>
      ${nativeDiscoveryReference(d,groups)}
      <div class="cmp-legend">${[...keys,"retained_scope","excluded_scope"].map(key=>`<span><i aria-hidden="true" style="--cmp-color:${DISCOVERY_COLORS[key]}"></i>${te(key)}</span>`).join("")}</div>
      ${referenceKeys.length?`<div class="cmp-legend cmp-reference-legend"><strong>${te("nativeReferenceLegend")}:</strong>${referenceKeys.map(key=>`<span><i aria-hidden="true" style="--cmp-color:${DISCOVERY_COLORS[key]}"></i>${te(key)}</span>`).join("")}</div>`:""}
      ${!overlap?`<p class="muted">${te("detectorUnknown")}</p>`:""}
      <div class="cmp-aggregate">${block(all,aggregateView.total,aggregateView.test_candidates)}</div>
      <div class="cmp-by-repo">${list.map(group=>block(group,maxTotal,maxCands)).join("")}</div>
    </article>`;
  }
  function vicOriginalDiscovery(d,groups,methods) {
    if(!methods.includes("vic_original")) return "";
    const keys=["folderFiles","nonPython","excludedPython","pythonKept","detectedTests"];
    const labels=["vicFolderFiles","vicNonPython","vicExcludedPython","vicPythonKept","selected"];
    const rows=groups.repoGroups.map(g=>{
      const v=g.row?.rq1_vic_original;
      if(!v)return "";
      const scope=v.groups.map(group=>`<div><strong>${esc(group.name)}</strong><p>${te("vicTestRoots")}: <code>${esc(group.tests.join(", "))}</code><br>${te("vicSourceRoots")}: <code>${esc(group.src.join(", "))}</code><br>${te("filenamePatterns")}: <code>${esc(group.patterns.join(", "))}</code><br>${te("modeExcluded")}: <code>${esc(group.exclude.join(", ")||"-")}</code></p></div>`).join("");
      return `<tr><th scope="row">${esc(g.id)}<br><small>${te(v.scopeKind==="original-config"?"vicScopeOriginal":"vicScopeExtension")}</small></th>${keys.map(k=>`<td>${fmt(v.discovery[k])}</td>`).join("")}</tr><tr><td colspan="6"><details><summary>${te("vicStandalone")}</summary>${scope}</details></td></tr>`;
    }).join("");
    const links=Object.entries({summary:"vicSummaryCsv",discovery:"vicDiscoveryCsv",pairs:"vicPairCsv",pr_timing:"vicPrCsv"}).map(([key,label])=>{
      const path=d.vicOriginalSources?.[key],names={summary:"vic_original_summary.csv",discovery:"vic_original_discovery.csv",pairs:"vic_original_pairs.csv",pr_timing:"vic_original_pr_timing.csv"};
      const expected=`web/data/${d.runId}/${names[key]}`;
      return path===expected&&/^\w+\/data\/\d{4}_\d{2}_\d{2}_v\d+\//.test(path)?`<a class="button button-secondary" href="${esc(path)}" download>${te(label)}</a>`:"";
    }).join("");
    const historyMissing=groups.repoGroups.filter(g=>g.row?.rq1_vic_original?.historyStatus==="unavailable").map(g=>g.id);
    return `<article class="chart-card cmp-chart" data-cmp-kind="vic-original-discovery"><h3>${te("vicDiscoveryTitle")}</h3><p>${te("vicOriginalNote")} <a href="../Wilson/VIC_ORIGINAL.md">${te("detailsLink")} &nearr;</a></p>${historyMissing.length?`<p class="note warning">${te("vicHistoryUnavailable",{repos:historyMissing.join(", ")})}</p>`:""}<div class="table-scroll"><table class="data-table"><thead><tr><th>${te("repo")}</th>${labels.map(k=>`<th>${te(k)}</th>`).join("")}</tr></thead><tbody>${rows}</tbody></table></div><h4>${te("vicOriginalDownloads")}</h4><div class="cmp-vic-downloads">${links}</div><p class="muted">${te("vicOriginalLocal")} ${te(fullHybrid(d)?"hybridUnionCsvNote":"vicOriginalSharedCsv")}</p></article>`;
  }
  function unionPanel(d,groups,methods){
    if(!fullHybrid(d)||!methods.includes("hybrid"))return "";
    const cats=["wilson_only","vic_only","both"], labels=["hybridSourceWilson","hybridSourceVic","hybridSourceBoth"];
    const cells=(obj)=>cats.map(k=>`<td>${fmt(obj?.[k])}</td>`).join("");
    const rows=[groups.all,...groups.repoGroups].map(g=>`<tr><th>${esc(g.label)}</th>${cells(g.hybrid?.unionDiscovery)}${cells(g.hybrid?.pairSources)}<td>${fmt(g.hybrid?.gitDecisions?.wilson_before)}</td><td>${fmt(g.hybrid?.prDecisions?.wilson_before)}</td></tr>`).join("");
    const files={discovery:"auditDiscovery",pairs:"auditPairs",timing:"auditTiming",pr_timing:"auditPrTiming",summary:"auditSummary"};
    const links=Object.entries(files).map(([k,label])=>{
      const path=d.hybridUnionSources?.[k];
      return path===`web/data/${d.runId}/hybrid_union_${k}.csv`?`<a class="button button-secondary" href="${esc(path)}" download>${te(label)} ↓</a>`:"";
    }).join("");
    return `<article class="chart-card cmp-chart" data-cmp-kind="hybrid-union"><h3>${te("hybridUnionTitle")}</h3><p>${te("hybridUnionNote")}</p><p>${te("hybridCrossRules")}</p><p>${te("hybridUnionPartition")}</p><div class="table-scroll"><table class="data-table"><thead><tr><th rowspan="2">${te("repo")}</th><th colspan="3">${te("selected")}</th><th colspan="3">${te("pairCount")}</th><th rowspan="2">${te("hybridGitSupplement")}</th><th rowspan="2">${te("hybridPrSupplement")}</th></tr><tr>${[...labels,...labels].map(k=>`<th>${te(k)}</th>`).join("")}</tr></thead><tbody>${rows}</tbody></table></div><h4>${te("hybridUnionDownloads")}</h4><div class="cmp-vic-downloads">${links}</div><p class="muted">${te("hybridUnionCsvNote")}</p></article>`;
  }
  function unionTransitions(d,groups,methods){
    if(!fullHybrid(d)||!methods.includes("hybrid")||!groups.all.hybrid?.transitions)return "";
    return `<article class="chart-card cmp-chart" data-cmp-kind="hybrid-transitions"><h3>${te("hybridTransitionTitle")}</h3><p>${te("hybridTransitionNote")}</p>${[groups.all,...groups.repoGroups].map(g=>`<details ${g.id==="*"?"open":""}><summary>${esc(g.label)}</summary><div class="table-scroll"><table class="data-table"><thead><tr><th>Git ↓ / PR →</th>${PAIR_TIMING.map(dest=>`<th>${te(dest)}</th>`).join("")}</tr></thead><tbody>${PAIR_TIMING.map(src=>`<tr><th>${te(src)}</th>${PAIR_TIMING.map(dest=>`<td class="${src!==dest&&g.hybrid.transitions?.[src]?.[dest]>0?"cmp-changed-cell":""}">${fmt(g.hybrid.transitions?.[src]?.[dest])}</td>`).join("")}</tr>`).join("")}</tbody></table></div></details>`).join("")}</article>`;
  }
  function summaryTable(groups,methods,d) {
    const allCandidates=sum(groups.repoGroups.map(g=>number(g.row?.test_candidates)));
    const matchingKeys=Object.keys(COLORS).filter(k=>methods.some(m=>!heuristic(m)?Object.hasOwn(MATCH_PRIMARY,k):MATCH_BASELINE.includes(k)));
    const matchingValue=(v,key)=>v?.matching && Object.hasOwn(v.matching,key)?pair(v.matching[key],v.total):t("na");
    const body=[groups.all,...groups.repoGroups].flatMap(g=>methods.map(method=>{
      const v=g[method], candidates=(method==="vic_original"||(method==="hybrid"&&fullHybrid(d)))?v?.total:g.id==="*"?allCandidates:number(g.row?.test_candidates);
      return `<tr data-cmp-summary-repo="${esc(g.id)}" data-cmp-summary-method="${method}"${g.id==="*"? ' class="cmp-summary-total"':""}><th scope="row">${esc(g.label)}</th><td>${esc(methodLabel(method,d))}</td><td>${esc(fmt(candidates))}</td><td>${esc(fmt(v?.total))}</td><td>${esc(fmt(v?.pairTotal))}</td>
       ${matchingKeys.map(key=>`<td>${esc(matchingValue(v,key))}</td>`).join("")}
       ${TIMING.map(key=>`<td>${esc(v?.timing ? pair(v.timing[key],v.total):t("na"))}</td>`).join("")}</tr>`;
    })).join("");
    const headers=["repo","method","candidates","selected","pairCount",...matchingKeys,...TIMING];
    return `<article class="chart-card cmp-chart" data-cmp-kind="summary"><h3>${te("summaryTitle")}</h3><p class="section-subtitle">${te("summaryDesc")}</p>
      <div class="table-scroll cmp-summary-scroll"><table class="data-table cmp-summary-table"><caption>${te("summaryTitle")} · ${esc(datasetId(d))} · ${te(state.mode)}</caption><thead><tr>${headers.map(k=>`<th scope="col">${te(k)}</th>`).join("")}</tr></thead><tbody>${body}</tbody></table></div>
      <p class="muted">${te("pairCountNote")}</p>
      <h4>${te("pairGitTitle")}</h4>${exactTable([groups.all,...groups.repoGroups],methods,d,"pairGit",PAIR_TIMING)}
      <h4>${te("pairAdjustedTitle")}</h4>${exactTable([groups.all,...groups.repoGroups],methods,d,"pairAdjusted",PAIR_TIMING)}</article>`;
  }
  function downloadActions(d) {
    const summary = window.RQ1_SUMMARY_CSV?.button(d,t("downloadSummary"),"button button-secondary cmp-download-button") || "";
    const id=d.runId;
    const expected=typeof id==="string" && /^\d{4}_\d{2}_\d{2}_v\d+$/.test(id) ? `web/data/${id}/pairs.csv` : null;
    const local=Boolean(expected && d.archive && d.pairsSource===expected && !d.pairsLocalOnly);
    const detail=local?`<a class="button button-secondary cmp-download-button" download="${esc(id)}_pairs.csv" href="${esc(expected)}" data-cmp-pairs-download>${te("downloadDetails")}</a>`:
      `<button class="button button-secondary cmp-download-button" type="button" disabled>${te("downloadDetails")}</button>`;
    return `<div class="cmp-downloads"><div>${summary || `<button class="button button-secondary cmp-download-button" disabled>${te("downloadSummary")}</button>`}<small>${te("originalCsvNote")}</small></div><div>${detail}<small>${te(local?"detailsCsvNote":d.pairsLocalOnly?"detailsPublicNote":"detailsMissingNote")}</small></div></div>`;
  }
  function summaryAuditRows(selection) {
    const groups=groupViews(selection.dataset);
    const allCandidates=sum(groups.repoGroups.map(g=>number(g.row?.test_candidates)));
    const matchingKeys=Object.keys(COLORS).filter(k=>selection.methods.some(m=>!heuristic(m)?Object.hasOwn(MATCH_PRIMARY,k):MATCH_BASELINE.includes(k)));
    return [groups.all,...groups.repoGroups].flatMap(g=>selection.methods.map(method=>{
      const v=g[method];
      const row={run_id:selection.runId,mode:selection.mode,repo:g.id==="*"?"All selected repositories":g.id,
        snapshot_sha:g.id==="*"?groups.repoGroups.map(x=>`${x.id}: ${x.row?.sha ?? "N/A"}`).join("\n"):(g.row?.sha ?? "N/A"),
        method:method==="vic_original"?"Vic Original":method==="hybrid"?(fullHybrid(selection.dataset)?"Hybrid Union v2":"Wilson pairing + Vic timing"):method==="primary"?"Assertion":"Vic Baseline",
        baseline_schema_version:method==="baseline"?baselineVersion(selection.dataset):null,
        baseline_policy:method==="baseline"?baselinePolicyId(selection.dataset):null,
        target_basis:heuristic(method)?"snapshot":observationBasis(selection.dataset),
        test_candidates:g.id==="*"?allCandidates:number(g.row?.test_candidates),rq1_selected:number(v?.total),
        pairs_or_links:number(v?.pairTotal)};
      for(const [prefix,keys,values,total] of [["matching",matchingKeys,v?.matching,v?.total],
        ["timing",TIMING,v?.timing,v?.total],["git_pair",PAIR_TIMING,v?.pairGit,v?.pairTotal],
        ["pr_adjusted_pair",PAIR_TIMING,v?.pairAdjusted,v?.pairTotal],
        ["pr_same",PR_TIMING,v?.prEvidence,v?.prEvidenceTotal],["pr_adjusted_file",TIMING,v?.adjustedFile,v?.total]]){
        for(const key of keys){
          const n=number(values?.[key]);
          row[`${prefix}_${key}_count`]=n;
          row[`${prefix}_${key}_percent`]=n!==null&&total>0&&n<=total?n*100/total:null;
        }
      }
      return row;
    }));
  }
  function stageDownload(d,n) {
    const exporter=window.RQ1_AUDIT_EXPORTS;
    const sharedSelected=[...state.methods].some(m=>m!=="vic_original"&&!(m==="hybrid"&&fullHybrid(d)));
    const available=sharedSelected && exporter?.available(d,n)===true;
    const native=exporter?.nativeAvailable(d,n)===true;
    const original=exporter?.nativeOriginal(d,n);
    const title=["","auditDiscovery","auditPairs","auditTiming","auditSummary","auditPrTiming"][n];
    const note=fullHybrid(d)?"hybridUnionCsvNote":!sharedSelected?"vicOriginalSharedCsv":native ? "auditNativeNote" : available ? n===1 ? d.auditProvenance?.discovery==="derived-verified" ? "auditDiscoveryDerived" : "auditDiscoveryNote" :
      n===2 ? "auditPairsNote" : n===3 ? "auditTimingNote" : n===5 ? "auditPrTimingNote" : "auditSummaryNote" :
      d.auditLocalOnly||d.pairsLocalOnly ? "auditPublic" : "auditUnavailable";
    return `<div class="cmp-stage-download"><div class="cmp-stage-download-actions"><button type="button" class="button button-secondary" data-cmp-audit-stage="${n}"${available?"":" disabled"}>${te(title)} ↓</button>${original?`<a class="button button-secondary" data-cmp-native-csv="${n}" href="${esc(original)}" download>${te("auditOriginal")} ↓</a>`:""}</div><small role="status" data-cmp-audit-status="${n}">${te(note)}</small></div>`;
  }
  function bindStageDownloads(target) {
    for(const button of target.querySelectorAll("[data-cmp-audit-stage]")){
      button.addEventListener("click",async()=>{
        const exporter=window.RQ1_AUDIT_EXPORTS;
        const n=Number(button.dataset.cmpAuditStage);
        const current=activeSelection();
        const selection={...current,methods:current.methods.filter(m=>!(m==="hybrid"&&fullHybrid(current.dataset)))};
        if(!exporter?.available(selection.dataset,n)) return;
        const key=s=>JSON.stringify([s.runId,s.mode,s.repos,s.methods,s.basis]);
        const status=target.querySelector?.(`[data-cmp-audit-status="${n}"]`);
        button.disabled=true;
        if(status)status.textContent=t("auditPreparing");
        try{
          const native=exporter.nativeAvailable(selection.dataset,n);
          const data=native?await exporter.loadNative(selection.dataset,n):n===4?null:await exporter.load(selection.dataset,n);
          if(key(selection)!==key({...activeSelection(),methods:activeSelection().methods.filter(m=>!(m==="hybrid"&&fullHybrid(activeSelection().dataset)))}))throw new Error("Selection changed");
          const rows=native?exporter.nativeRows(data,selection,n):n===1?exporter.discoveryRows(data,selection):n===2?exporter.pairingRows(data,selection):
            n===3?exporter.timingRows(data,selection):summaryAuditRows(selection);
          const suffix=["","test_files","pairs","timing","summary","pr_timing"][n];
          const tag=[selection.runId,selection.mode,n>1?selection.methods.join("-"):"",n>1?observationBasis(selection.dataset):"",suffix]
            .filter(Boolean).join("_").replace(/[^A-Za-z0-9_-]/g,"_");
          exporter.downloadCsv(rows,`${tag}_filtered.csv`,native?exporter.nativeColumns(n):exporter.columns[n]);
          if(status)status.textContent=t("auditDownloaded",{count:fmt(rows.length)});
        }catch(error){
          if(status)status.textContent=t("auditFailed");
        }finally{button.disabled=false;}
      });
    }
  }
  function prDetailsPanel(d) {
    const available=[...state.methods].some(m=>m!=="vic_original"&&!(m==="hybrid"&&fullHybrid(d)))&&window.RQ1_AUDIT_EXPORTS?.nativeAvailable(d,5)===true;
    return `<article class="chart-card cmp-chart" data-cmp-kind="prDetail"><div class="cmp-chart-heading"><h3>${te("prDetailTitle")}</h3></div>
      <p class="section-subtitle">${te("prDetailDesc")}</p>${stageDownload(d,5)}
      ${available?`<details data-cmp-pr-detail><summary>${te("prDetailPreview")}</summary>
        <div class="cmp-pr-controls"><label>${te("prDetailSearch")} <input type="search" data-cmp-pr-search placeholder="${te("prDetailSearchPlaceholder")}"></label>
        <label>${te("pairGitTitle")} <select data-cmp-pr-git><option value="">${te("prDetailAll")}</option>${PAIR_TIMING.map(k=>`<option value="${k}">${te(k)}</option>`).join("")}</select></label>
        <label>${te("pairAdjustedTitle")} <select data-cmp-pr-adjusted><option value="">${te("prDetailAll")}</option>${PAIR_TIMING.map(k=>`<option value="${k}">${te(k)}</option>`).join("")}</select></label></div>
        <p role="status" data-cmp-pr-detail-status></p><div data-cmp-pr-detail-table></div>
        <div class="cmp-pr-controls"><button type="button" class="button button-secondary" data-cmp-pr-prev>${te("prPrev")}</button><button type="button" class="button button-secondary" data-cmp-pr-next>${te("prNext")}</button><button type="button" class="button button-secondary" data-cmp-pr-search-download>${te("prDownloadSearch")}</button></div>
      </details>`:""}</article>`;
  }
  function bindPrDetails(target) {
    const panel=target.querySelector?.("[data-cmp-pr-detail]");
    if(!panel) return;
    let rows=null,matched=[],loading=false,page=0;
    const limit=30, get=selector=>panel.querySelector(selector);
    const search=get("[data-cmp-pr-search]"), git=get("[data-cmp-pr-git]"), adjusted=get("[data-cmp-pr-adjusted]");
    const status=get("[data-cmp-pr-detail-status]"), table=get("[data-cmp-pr-detail-table]"),
      prev=get("[data-cmp-pr-prev]"), next=get("[data-cmp-pr-next]"), download=get("[data-cmp-pr-search-download]");
    const slug=x=>String(x??"").toLowerCase().replaceAll(" ","_");
    const label=x=>PAIR_TIMING.includes(slug(x))||PR_TIMING.includes(slug(x))?t(slug(x)):x;
    function show() {
      if(!rows)return;
      const query=search.value.trim().toLowerCase();
      matched=rows.filter(row=>(!query||Object.values(row).some(value=>String(value??"").toLowerCase().includes(query)))&&
        (!git.value||slug(row.pair_timing)===git.value)&&(!adjusted.value||slug(row.pr_adjusted_timing)===adjusted.value));
      page=Math.max(0,Math.min(page,Math.ceil(matched.length/limit)-1));
      const start=page*limit;
      status.textContent=t("prDetailShowing",{start:fmt(matched.length?start+1:0),end:fmt(Math.min(start+limit,matched.length)),count:fmt(matched.length)});
      prev.disabled=page===0;next.disabled=start+limit>=matched.length;download.disabled=false;
      const keys=[["repo","repo"],["method","method"],["target_basis","basis"],["test_path","prTestPath"],["module_path","prModulePath"],
        ["pair_timing","prGitOrder"],["pr_adjusted_timing","prAdjustedOrder"],["pr_timing","prOrder"],["pr_status","prStatus"],
        ["pr_number","prNumber"],["pr_verification","prVerification"],["pr_reason","prReason"]];
      const commits=[["test_add_commit","prTestCommit"],["module_add_commit","prModuleCommit"],
        ["pr_test_add_commit","prInsideTestCommit"],["pr_module_add_commit","prInsideModuleCommit"],
        ["pr_squash_sha","prSquashCommit"],["pr_squash_parent_sha","prSquashParent"],["pr_head_sha","prHeadCommit"],["pr_base_sha","prBaseCommit"]];
      const evidence=row=>`<details><summary>${te("prCommits")}</summary>${commits.map(([key,name])=>`<p><strong>${te(name)}</strong> <code>${esc(row[key]??t("na"))}</code></p>`).join("")}</details>`;
      const cell=(row,key)=>key==="pr_verification"&&["identical_tree","exact_delta"].includes(row[key])?t(row[key]):
        ["pair_timing","pr_adjusted_timing","pr_timing"].includes(key)?label(row[key]??t("na")):row[key]??t("na");
      table.innerHTML=`<div class="table-scroll"><table class="data-table cmp-pr-detail-table"><thead><tr>${keys.map(([,name])=>`<th scope="col">${te(name)}</th>`).join("")}<th scope="col">${te("prCommits")}</th></tr></thead>
        <tbody>${matched.slice(start,start+limit).map(row=>`<tr>${keys.map(([key])=>`<td>${esc(cell(row,key))}</td>`).join("")}<td>${evidence(row)}</td></tr>`).join("")}</tbody></table></div>`;
    }
    for(const control of [search,git,adjusted])control.addEventListener("input",()=>{page=0;show()});
    prev.addEventListener("click",()=>{page--;show()}); next.addEventListener("click",()=>{page++;show()});
    download.disabled=true;
    download.addEventListener("click",()=>{
      if(!rows)return;
      const selection=activeSelection();
      const exporter=window.RQ1_AUDIT_EXPORTS;
      exporter.downloadCsv(matched,`${selection.runId}_${selection.mode}_pr_timing_search_filtered.csv`,exporter.nativeColumns(5));
    });
    panel.addEventListener("toggle",async()=>{
      if(!panel.open||loading||rows)return;
      const selection=activeSelection();
      loading=true;status.textContent=t("auditPreparing");
      try{
        const exporter=window.RQ1_AUDIT_EXPORTS;
        const data=await exporter.loadNative(selection.dataset,5);
        if(!panel.isConnected)return;
        rows=exporter.nativeRows(data,selection,5);show();
      }catch(error){status.textContent=t("auditFailed")}finally{loading=false}
    });
  }
  function stage(n,title,desc,content) {
    if(state.methods.has("hybrid")&&fullHybrid(activeDataset))desc=({1:"hybridUnionStageDiscovery",2:"hybridUnionStagePairing",3:"hybridUnionPRDesc",4:"hybridUnionStageSummary"})[n]||desc;
    else if(state.methods.has("vic_original")) desc=({1:"originalStageDiscoveryDesc",2:"originalStagePairingDesc",3:"originalStageTimingDesc",4:"originalStageSummaryDesc"})[n]||desc;
    return `<div class="cmp-stage" data-cmp-stage="${n}" id="rq1-stage-${n}"><div class="cmp-stage-heading"><span class="cmp-stage-number">0${n}</span><div class="cmp-stage-copy"><h3>${te(title)}</h3><p>${te(desc)}</p>${n===1?'<a class="cmp-measured-flow-link" href="#measured-flow">'+te("openMeasuredFlow")+' <span aria-hidden="true">↘</span></a>':""}</div>${stageDownload(activeDataset,n)}</div>${content}</div>`;
  }
  function renderResearchFlow(d) {
    const target=byId("research-flow-content");
    if(!target || !window.RQ1_RESEARCH_FLOW) return;
    window.RQ1_RESEARCH_FLOW.render(target,{dataset:d,runId:d?datasetId(d):null,mode:state.mode,
      repos:d?[...state.repos].sort():[],methods:d?METHODS.filter(m=>state.methods.has(m)&&methodAvailable(d,m)):[],
      basis:d?observationBasis(d):"origin",scale:state.scale,locale,
      methodLabels:d?{assertion:methodLabel("primary",d),baseline:methodLabel("baseline",d),vic_original:methodLabel("vic_original",d),hybrid:methodLabel("hybrid",d)}:{}});
  }
  function renderResults(d) {
    const target=byId("cmp-results");
    if (!target) { renderResearchFlow(d); return; }
    syncBasisControl(d);
    renderResearchFlow(d);
    const downloads=downloadActions(d);
    const groups=groupViews(d);
    const pending=(currentData?.configured?.methodReady ?? currentData?.configured?.ready)!==true;
    const pendingNote=(activeThree()&&!fullHybrid(d)&&methodAvailable(d,"hybrid")?`<p class="note warning">${te("hybridUnionPending")}</p>`:"")+(currentData?.configured?.requestedMethods?.includes("vic_original")&&!methodAvailable(d,"vic_original")?`<p class="note">${te("vicOriginalPending")}</p>`:"")+(pending?`<div class="note warning" role="status">${te("currentPending")}</div>`:"")+(currentData?.configured?.requestedMethods?.includes("hybrid")&&!methodAvailable(d,"hybrid")?`<p class="note">${te("hybridPending")}</p>`:"");
    if (!state.repos.size || !state.methods.size) {
      const discovery = state.repos.size
        ? stage(1,"stageDiscovery","stageDiscoveryDesc",repositoryComposition(d)+discoveryChart(d,groups)) : "";
      target.innerHTML=`${pendingNote}${downloads}${scopePanel(d,groups)}${discovery}<div class="empty-state">${te(state.repos.size?"chooseMethods":"chooseRepos")}</div>`;
      window.RQ1_SUMMARY_CSV?.bind(target,[d]);
      window.RQ1_CHARTS?.bind(target);
      bindStageDownloads(target);
      return;
    }
    const methods=METHODS.filter(m=>state.methods.has(m) && methodAvailable(d,m));
    const candidates=sum(groups.repoGroups.map(g=>number(g.row?.test_candidates)));
    const missing=groups.repoGroups.filter(g=>!g.baseline.matching || !g.baseline.timing).map(g=>g.id);
    const warning=methods.includes("baseline") && missing.length ? `<div class="note warning" role="status">${missing.length===groups.repoGroups.length?te("legacyPending"):te("partialData",{repos:missing.join(", ")})}</div>` : "";
    const breeze=state.mode==="automatic" && state.repos.has("apache-airflow")
      ? `<div class="note">${te(BREEZE_SCOPE_POLICIES.has(d.automaticScopePolicy) ? "breezeCurrentRun" : "breezeOlderRun")}</div>` : "";
    const matchKeys=Object.keys(COLORS).filter(k=>methods.some(m=>!heuristic(m)?Object.hasOwn(MATCH_PRIMARY,k):MATCH_BASELINE.includes(k)));
    const legacyPr=groups.repoGroups.some(g=>g.baseline.pr&&!g.baseline.prEvidence);
    const incompleteHybrid=groups.repoGroups.filter(g=>(observationBasis(d)==="snapshot" && d.targetBasis==="origin"?g.row?.rq1_snapshot_baseline:g.row)?.rq1_vic_hybrid?.vicHistoryStatus==="unavailable").map(g=>g.id);
    const hybridNote=(methods.includes("vic_original")?`<p class="note" data-cmp-vic-original-note>${te("vicOriginalNote")}</p>`:"")+(methods.includes("hybrid")?`<p class="note" data-cmp-hybrid-note>${te(fullHybrid(d)?"hybridUnionNote":"hybridNote")}</p>${incompleteHybrid.length?`<p class="note warning">${te(fullHybrid(d)?"hybridHistoryPartial":"hybridHistoryUnavailable",{repos:incompleteHybrid.join(", ")})}</p>`:""}`:"");
    const extras=methods.includes("baseline") && (groups.repoGroups.some(g=>g.baseline.rules)||legacyPr) ? `<details class="panel cmp-extra-panel"><summary>${te("supplementaryMethods")}</summary><div class="cmp-extra-grid">
      ${groups.repoGroups.some(g=>g.baseline.rules)?chart(d,groups,["baseline"],"rules",baselineVersion(d)===2?RULES_V2:NAME_RULES,"ruleTitle","ruleDesc"):""}
      ${legacyPr?chart(d,groups,["baseline"],"pr",PR_TIMING,"prTitle","prDesc"):""}</div></details>`:"";
    target.innerHTML=`${pendingNote}<div class="cmp-context"><div><span class="eyebrow">${te("scope")}</span><strong>${fullHybrid(d)&&methods.includes("hybrid")?"Wilson: "+fmt(groups.all.primary.total)+" / Vic: "+fmt(groups.all.vic_original.total)+" / Hybrid: "+fmt(groups.all.hybrid.total):methods.includes("vic_original")?te("vicWilsonShared")+": "+fmt(groups.all.primary.total)+" / "+te("vicOriginalBefore")+": "+fmt(groups.all.vic_original.total):te("selectedCount",{count:fmt(groups.all.primary.total)})}</strong><span>${te("candidateCount",{count:fmt(candidates)})}</span><span>${te("selectedRepos",{count:fmt(groups.repoGroups.length)})} · ${te(state.mode)} · ${esc(datasetId(d))}</span><span class="badge badge-neutral">${te(fullHybrid(d)&&methods.includes("hybrid")?"hybridUnionDiscovery":methods.includes("vic_original")?"vicIndependent":methods.length>1?"shared":"singleMethod")}</span></div>${downloads}</div>
      ${scopePanel(d,groups)}<p class="muted cmp-file-count-note">${te("fileCountsNote")}</p>${breeze}${warning}
      ${stage(1,"stageDiscovery","stageDiscoveryDesc",repositoryComposition(d)+discoveryChart(d,groups)+vicOriginalDiscovery(d,groups,methods)+unionPanel(d,groups,methods))}
      ${stage(2,"stagePairing","stagePairingDesc",(methods.includes("baseline")&&baselineVersion(d)?`<p class="chart-note"><strong>${esc(baselineMethodLabel(d))}</strong> · ${esc(baselinePolicyNote(d))}</p>`:"")+hybridNote+chart(d,groups,methods,"matching",matchKeys,"coverageTitle","coverageDesc")+`<div class="note">${te("coverageNote")}</div>`)}
      ${stage(3,"stageTiming","stageTimingDesc",(methods.includes("hybrid")?`<p class="chart-note">${te(fullHybrid(d)?"hybridUnionNote":"hybridNote")}</p>`:"")+chart(d,groups,methods,"timing",TIMING,"timingTitle","timingDesc")+
        chart(d,groups,methods,"pairGit",PAIR_TIMING,"pairGitTitle","pairGitDesc")+
        chart(d,groups,methods,"pairAdjusted",PAIR_TIMING,"pairAdjustedTitle","pairAdjustedDesc")+
        (groups.repoGroups.some(g=>methods.some(m=>g[m]?.prEvidence))?chart(d,groups,methods,"prEvidence",PR_TIMING,"prEvidenceTitle","prEvidenceDesc"):"")+
        unionTransitions(d,groups,methods)+prDetailsPanel(d))}
      ${stage(4,"stageSummary","stageSummaryDesc",summaryTable(groups,methods,d))}
      ${extras}${provenance(d,groups)}`;
    window.RQ1_SUMMARY_CSV?.bind(target,[d]);
    window.RQ1_CHARTS?.bind(target);
    bindStageDownloads(target);
    bindPrDetails(target);
  }
  function renderHeader() {
    const ids = { "cmp-nav-title":"nav", "cmp-kicker":"kicker", "comparison-title":"title", "cmp-description":"description", "cmp-chip":"chip", "cmp-gallery-toggle":"galleryToggle" };
    Object.entries(ids).forEach(([id,key])=>{ const node = byId(id); if(node) node.textContent=t(key); });
  }
  function bindControls(d) {
    byId("cmp-run")?.addEventListener("change", event=>{
      state.run=event.target.value; state.runPinned=true; state.repos=null; state.assertionBasis="primary";
      render(); window.enhanceRQ1Selects?.(); notifySelection();
    });
    byId("cmp-mode")?.addEventListener("change",event=>{
      state.mode=event.target.value; renderResults(d); notifySelection();
    });
    const toolbar=byId("cmp-content");
    for (const input of toolbar.querySelectorAll("[data-cmp-method]")) input.addEventListener("change",()=>{
      if(!methodAvailable(d,input.dataset.cmpMethod)) return;
      input.checked ? state.methods.add(input.dataset.cmpMethod) : state.methods.delete(input.dataset.cmpMethod);
      renderResults(d); notifySelection();
    });
    function updateRepoCount() {
      const node=byId("cmp-selected-repos");
      if(node) node.textContent=t("selectedRepos",{count:fmt(state.repos.size)});
    }
    for(const input of toolbar.querySelectorAll("[data-cmp-repo]")) input.addEventListener("change",()=>{
      input.checked ? state.repos.add(input.dataset.cmpRepo) : state.repos.delete(input.dataset.cmpRepo);
      updateRepoCount(); renderResults(d); notifySelection();
    });
    for(const button of toolbar.querySelectorAll("[data-cmp-repos-action]")) button.addEventListener("click",()=>{
      const all=button.dataset.cmpReposAction==="all";
      state.repos=new Set(all?repoNames(d):[]);
      for(const input of toolbar.querySelectorAll("[data-cmp-repo]")) input.checked=state.repos.has(input.dataset.cmpRepo);
      updateRepoCount(); renderResults(d); notifySelection();
    });
    bindScaleControls(toolbar,d);
  }
  function bindScaleControls(root,d) {
    for(const button of root.querySelectorAll("[data-cmp-scale]")) {
      if (button.dataset.cmpScaleBound === "true") continue;
      button.dataset.cmpScaleBound = "true";
      button.addEventListener("click",()=>{
        const next=button.dataset.cmpScale;
        if (next === state.scale || !["count","share"].includes(next)) return;
        const restoreFocus=document.activeElement===button;
        const location=button.dataset.cmpScaleLocation;
        state.scale=next;
        const container=byId("cmp-content");
        for(const control of container.querySelectorAll("[data-cmp-scale]")) {
          const active=control.dataset.cmpScale===state.scale;
          control.classList.toggle("is-active",active);
          control.setAttribute("aria-pressed",String(active));
        }
        renderResults(d); notifySelection();
        if(restoreFocus && location) {
          [...container.querySelectorAll("[data-cmp-scale]")].find(control=>
            control.dataset.cmpScaleLocation===location && control.dataset.cmpScale===next)?.focus({preventScroll:true});
        }
      });
    }
  }
  function activeSelection() {
    const d=activeDataset;
    return d ? {dataset:d,runId:datasetId(d),mode:state.mode,repos:[...state.repos].sort(),
      methods:METHODS.filter(method=>state.methods.has(method)&&methodAvailable(d,method)),
      basis:state.assertionBasis,scale:state.scale} : {dataset:null,runId:null,mode:null,repos:[],methods:[],basis:"primary",scale:state.scale};
  }
  function notifySelection() {
    if (typeof window.dispatchEvent==="function" && typeof CustomEvent==="function") {
      window.dispatchEvent(new CustomEvent("rq1-selection",{detail:activeSelection()}));
    }
  }
  function render() {
    renderHeader();
    const target=byId("cmp-content"), results=byId("cmp-results");
    if(!target) return;
    const dataset=selectDataset();
    activeDataset=dataset;
    if(!dataset) {
      target.innerHTML=`<div class="cmp-toolbar"><h2 id="cmp-filter-title">${te("globalFilters")}</h2><p class="muted">${te("emptyRun")}</p></div>`;
      if(results) results.innerHTML=`<div class="empty-state">${te("emptyRun")}</div>`;
      renderResearchFlow(null);
      return;
    }
    target.innerHTML=renderControls(dataset);
    renderResults(dataset);
    bindControls(dataset);
  }
  window.renderRQ1Comparison=(data,language="en")=>{currentData=data;locale=language;render();};
  window.RQ1_ACTIVE_SELECTION=activeSelection;
  // Data-only projections are useful for regression tests and independent reconciliation.
  window.RQ1_METHOD_COMPARISON=Object.freeze({primaryView,snapshotView,baselineView,originalView,hybridView,aggregate,baselineVersion,baselineMethodLabel,baselinePolicyId});
})();
