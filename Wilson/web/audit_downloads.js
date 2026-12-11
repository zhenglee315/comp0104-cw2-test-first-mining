/* Stage-specific CSV projections of validated same-run local audit records.
   This script contains no private evidence; private data are loaded only on
   demand from the selected run's verified local adapter. */
(() => {
  "use strict";
  const NA = "N/A";
  const RUN = /^\d{4}_\d{2}_\d{2}_v\d+$/;
  const own = (object, key) => Object.hasOwn(object || {}, key);
  const array = value => Array.isArray(value) ? value : null;
  const present = value => value === null || value === undefined || value === "" ? NA : value;
  const list = value => Array.isArray(value) ? value.map(present).join("\n") : NA;
  const detail = value => value === null || value === undefined ? NA :
    typeof value === "object" ? JSON.stringify(value) : present(value);
  const matchingLabel = status => ({Matched:"Single", "Multiple modules":"Multiple",
    linked:"Heuristic link", ambiguous:"Ambiguous", unmatched:"Unmatched",
    unsupported:"Unsupported"})[status] || present(status);
  const statusByStage = {1:"discovery",2:"pairs",3:"timing"};
  const pending = new Map();

  function privateSource(dataset, stage) {
    if (!dataset?.archive || dataset.auditLocalOnly || dataset.pairsLocalOnly) return null;
    const id=dataset.runId;
    const key=statusByStage[stage];
    if (!key || typeof id!=="string" || !RUN.test(id) || dataset.auditAvailability?.[key]!==true) return null;
    const source=`results/derived/${id}/audit_data.js`;
    return dataset.auditSource===source ? source : null;
  }
  const stageKeys=Object.freeze({1:"discovery",2:"pairing",3:"timing",4:"summary",5:"pr_timing"});
  const stageFiles=Object.freeze({1:"discovery.csv",2:"pairing.csv",3:"timing.csv",4:"method_summary.csv",5:"pr_timing.csv"});
  const nativePending=new Map();
  function nativeSource(dataset,stage) {
    if (!dataset?.archive || dataset.auditLocalOnly || dataset.pairsLocalOnly ||
        typeof dataset.runId!=="string" || !RUN.test(dataset.runId) ||
        dataset.stageAuditAvailability?.[stageKeys[stage]]!==true) return null;
    const source=`results/derived/${dataset.runId}/stage_audit_data.js`;
    return dataset.stageAuditSource===source ? source : null;
  }
  function nativeAvailable(dataset,stage) { return !!nativeSource(dataset,stage); }
  function nativeOriginal(dataset,stage) {
    if (!nativeAvailable(dataset,stage)) return null;
    const path=`web/data/${dataset.runId}/${stageFiles[stage]}`;
    return dataset.stageCsvSources?.[stageKeys[stage]]===path ? path : null;
  }
  function available(dataset,stage) {
    // A requested but invalid native export is unavailable, not silently
    // replaced by the historical projection. Older archives keep that path.
    if (own(dataset?.stageCsvSources,stageKeys[stage])) return nativeAvailable(dataset,stage);
    return nativeAvailable(dataset,stage) || (stage===4 ? !!dataset : !!privateSource(dataset,stage));
  }
  function loadNative(dataset,stage) {
    const source=nativeSource(dataset,stage), id=dataset?.runId;
    if (!source) return Promise.reject(new Error("Native stage audit unavailable"));
    const cached=window.RQ1_STAGE_AUDIT_DATA?.[id];
    if (cached?.runId===id) return Promise.resolve(cached);
    if (nativePending.has(id)) return nativePending.get(id);
    const promise=new Promise((resolve,reject)=>{
      const script=document.createElement("script");
      script.async=true;
      script.src=source;
      script.onload=()=>{
        script.remove();
        const loaded=window.RQ1_STAGE_AUDIT_DATA?.[id];
        if (loaded?.runId===id) resolve(loaded);
        else reject(new Error("Native stage run ID did not match the selected run"));
      };
      script.onerror=()=>{script.remove();reject(new Error("Could not load native stage audit"));};
      document.head.appendChild(script);
    }).finally(()=>nativePending.delete(id));
    nativePending.set(id,promise);
    return promise;
  }
  function load(dataset,stage) {
    const source=privateSource(dataset,stage), id=dataset?.runId;
    if (!source) return Promise.reject(new Error("Local audit unavailable"));
    const cached=window.RQ1_AUDIT_DATA?.[id];
    if (cached?.runId===id) return Promise.resolve(cached);
    if (pending.has(id)) return pending.get(id);
    const promise=new Promise((resolve,reject)=>{
      const script=document.createElement("script");
      script.async=true;
      script.src=source;
      const finish=()=>{
        script.remove();
        const loaded=window.RQ1_AUDIT_DATA?.[id];
        if (loaded?.runId===id) resolve(loaded);
        else reject(new Error("Local audit run ID did not match the selected run"));
      };
      script.onload=finish;
      script.onerror=()=>{script.remove();reject(new Error("Could not load local audit"));};
      document.head.appendChild(script);
    }).finally(()=>pending.delete(id));
    pending.set(id,promise);
    return promise;
  }
  function filtered(records,selection) {
    if (!Array.isArray(records)) throw new Error("Audit rows unavailable");
    const repos=new Set(selection.repos || []);
    const rows=records.filter(r=>r && r.mode===selection.mode && repos.has(r.repo));
    const keys=new Set();
    for (const r of rows) {
      if (typeof r.test_path!=="string" || !r.test_path) throw new Error("Invalid test path");
      const measured=selection.dataset.rows.find(x=>x.repo===r.repo && x.mode===r.mode);
      if (!measured || r.snapshot_sha!==measured.sha) throw new Error("Audit source pin differs from selected summary");
      const key=`${r.repo}\0${r.mode}\0${r.test_path}`;
      if (keys.has(key)) throw new Error("Duplicate audit file");
      keys.add(key);
    }
    return rows;
  }
  function validateTotals(rows,selection,stage) {
    for (const repo of selection.repos || []) {
      const selected=rows.filter(r=>r.repo===repo);
      const measured=selection.dataset.rows.find(r=>r.repo===repo && r.mode===selection.mode);
      const expected=measured?.rq1_selected;
      if (!Number.isSafeInteger(expected)) throw new Error("Selected-file count unavailable");
      const actual=stage===1 ? selected.filter(r=>r.rq1_selected===true).length : selected.length;
      if (expected!==actual) throw new Error("Audit selected-file count differs from saved summary");
      if (stage===1 && measured?.test_candidates!==selected.filter(r=>r.candidate_in_mode===true).length)
        throw new Error("Audit candidate count differs from saved summary");
    }
  }
  function base(row, selection, method=NA, basis=NA, provenance="run-exported") {
    return {run_id:selection.runId,repo:row.repo,snapshot_sha:row.snapshot_sha,mode:row.mode,
      method,target_basis:basis,evidence_provenance:provenance,test_path:row.test_path};
  }
  function discoveryReason(row,selection) {
    const evidence=selection.dataset.rows.find(r=>r.repo===row.repo && r.mode===row.mode);
    // An excluded candidate may not have a record for the current scan. Only
    // report exact recorded file/prefix rules, not a guessed exclusion cause.
    const rules=row.candidate_in_mode===false ? (evidence?.scope_rules || []).flatMap(group=>
      (group.targets || []).filter(target=>target.path===row.test_path ||
        (group.kind==="folder" && row.test_path.startsWith(target.path+"/")))
      .map(target=>({path:target.path,reason:group.reason,source:group.source}))) : [];
    if (row.rq1_selected===true) return {status:"selected",rules:[]};
    if (row.candidate_in_mode===false) return {status:"not a candidate in selected mode",rules};
    return {status:"detected but not retained for matching",rules:[]};
  }
  function discoveryRows(data,selection) {
    const rows=filtered(data.discovery,selection);
    validateTotals(rows,selection,1);
    const provenance=selection.dataset.auditProvenance?.discovery;
    return rows.map(row=>{
      const excluded=discoveryReason(row,selection);
      return {...base(row,selection,NA,NA,provenance),language:present(row.language),
        scan_status:present(row.scan_status),candidate_in_mode:present(row.candidate_in_mode),
        rq1_selected:present(row.rq1_selected),selection_status:excluded.status,
        evidence_mode:present(row.evidence_mode),discovery_source:present(row.discovery_source),
        filename_pattern_match:present(row.filename_pattern_match),
        detected_test_function_count:present(row.detected_test_function_count),
        detected_test_functions:detail(row.detected_test_functions),
        pytest_item_scope:detail(row.pytest_item_scope),excluded_pytest_methods:detail(row.excluded_pytest_methods),
        research_exclusion_path:present(row.research_exclusion_path),
        research_exclusion_reason:present(row.research_exclusion_reason),
        selection_exclusion_reason:present(row.selection_exclusion_reason),
        scan_exclusion_path:present(row.scan_exclusion_path ?? (excluded.rules.length===1 ? excluded.rules[0].path : null)),
        scan_exclusion_reason:present(row.scan_exclusion_reason ?? (excluded.rules.length===1 ? excluded.rules[0].reason : null)),
        scan_exclusion_source:present(row.scan_exclusion_source ?? (excluded.rules.length===1 ? excluded.rules[0].source : null)),
        scan_exclusion_rules:row.scan_exclusion_rules!=null?detail(row.scan_exclusion_rules):
          excluded.rules.length?detail(excluded.rules):NA};
    });
  }

  function methodRecord(row,selection,method) {
    if (method==="baseline") {
      const saved=row.name_baseline || {};
      const measured=selection.dataset.rows.find(r=>r.repo===row.repo && r.mode===row.mode)?.rq1_name_baseline;
      const version=[1,2].includes(measured?.schemaVersion)?measured.schemaVersion:null;
      // This is exactly the chart's projection: unlinked files and linked
      // files whose history is unresolved enter the file-level Unresolved
      // partition. Preserve the original link timing separately.
      const status=present(saved.link_status);
      const linked=status==="linked";
      const knownAbsent=["ambiguous","unmatched","unsupported"].includes(status);
      const paths=linked && saved.module_path ? [saved.module_path] : knownAbsent ? [] : null;
      const edges=linked && saved.module_path ? [saved] : knownAbsent ? [] : null;
      const fileTiming=knownAbsent ? "Unresolved" : saved.timing==="History unresolved" ? "Unresolved" : present(saved.timing);
      return {name:"Vic Baseline",basis:"snapshot",status,reason:present(saved.reason),rule:present(saved.link_rule),
        complete:NA,paths,edges,candidates:array(saved.candidate_paths),fileTiming,
        fileTimingReason:knownAbsent ? "No heuristic link; Unresolved in the file-level chart" :
          saved.timing==="History unresolved" ? "Linked; history unresolved in the file-level chart" : NA,
        history:present(saved.history_note),evidence:null,originPath:NA,originCommit:NA,
        adjustedFileTiming:present(saved.pr_adjusted_file_timing),
        baselineSchema:version,baselinePolicy:version===2?"vic-name-code-v2":version===1?"vic-naming-adapted":null,
        baselineEvidence:version===2?saved:null};
    }
    if(method==="hybrid") {
      const base=methodRecord(row,selection,"primary"), saved=row.vic_hybrid?.[base.basis];
      if(!saved) throw new Error("Missing hybrid pairing/timing record");
      return {...base,name:"Wilson pairing + Vic timing",status:saved.match_status,complete:saved.target_evidence_complete,edges:saved.module_results,fileTiming:saved.file_timing,fileTimingReason:saved.file_timing_reason,adjustedFileTiming:present(saved.pr_adjusted_file_timing),rule:"wilson-assertion-pairing-vic-timing",evidence:null};
    }
    const primaryBasis=present(row.target_basis || selection.dataset.targetBasis);
    const basis=selection.basis==="snapshot"?"snapshot":primaryBasis;
    const comparator=selection.basis==="snapshot" && primaryBasis==="origin";
    const prefix=comparator?"snapshot_":"";
    return {name:"Assertion",basis,status:present(row[prefix+"match_status"]),
      reason:comparator?NA:present(row.match_reason),rule:NA,
      complete:comparator?NA:present(row.target_evidence_complete),
      paths:array(row[prefix+"module_paths"]),edges:array(row[prefix+"module_results"]),
      candidates:comparator?null:array(row.candidate_paths),
      fileTiming:present(row[prefix+"file_timing"]),fileTimingReason:comparator?NA:present(row.file_timing_reason),
      adjustedFileTiming:present(row[prefix+"pr_adjusted_file_timing"]),
      history:comparator?NA:present(row.history_note),evidence:comparator?null:row.evidence,
      originPath:comparator||basis!=="origin"?NA:present(row.origin_test_path),
      originCommit:comparator||basis!=="origin"?NA:present(row.origin_test_commit)};
  }
  function methodBase(row,selection,view) {
    const baseline=view.baselineEvidence || {};
    return {...base(row,selection,view.name,view.basis),discovery_source:present(row.discovery_source),
      recorded_match_status:view.status,chart_matching_status:matchingLabel(view.status),
      link_rule:view.rule,match_reason:view.reason,target_evidence_complete:view.complete,
      origin_test_path:view.originPath,origin_test_commit:view.originCommit,
      verified_or_heuristic_module_paths:list(view.paths),candidate_paths:list(view.candidates),
      file_timing:view.fileTiming,file_timing_reason:view.fileTimingReason,
      pr_adjusted_file_timing:view.adjustedFileTiming,
      baseline_schema_version:present(view.baselineSchema),baseline_policy:present(view.baselinePolicy),
      baseline_imports_module:present(baseline.imports_module),baseline_parse_has_error:present(baseline.parse_has_error),
      baseline_former_name_status:present(baseline.former_name_status),baseline_former_name_rule:present(baseline.former_name_rule),
      baseline_former_name_reason:present(baseline.former_name_reason),baseline_former_name_candidates:list(baseline.former_name_candidates),
      baseline_code_candidates:detail(baseline.candidates),baseline_excluded_helper_paths:list(baseline.excluded_helper_paths)};
  }
  function pairType(method,view,edge) {
    if (edge?.module_path) return method!=="baseline"?"verified_pair":"heuristic_link";
    return view.edges?.length===0?"no_link":"pair_record_unavailable";
  }
  function linkEdge(edge) {
    return {module_path:present(edge?.module_path),test_add_commit:present(edge?.test_add_commit),
      module_add_commit:present(edge?.module_add_commit),pair_timing:present(edge?.timing),
      history_note:present(edge?.history_note),order_witness:detail(edge?.order_witness),
      reference_commits:list(edge?.reference_commits),
      first_verified_reference_commit:present(edge?.first_verified_reference_commit)};
  }
  function prEdge(edge) {
    const pr=edge?.pr;
    return {test_origin_path:present(edge?.test_origin_path),module_origin_path:present(edge?.module_origin_path),
      pr_adjusted_timing:present(edge?.pr_adjusted_timing),pr_timing:present(pr?.timing),
      pr_status:present(pr?.status),pr_reason:present(pr?.reason),pr_number:present(pr?.number),
      pr_squash_sha:present(pr?.squash),pr_head_sha:present(pr?.head),pr_base_sha:present(pr?.base),
      pr_commit_count:present(pr?.commit_count),pr_test_add_commit:present(pr?.test_add_commit),
      pr_module_add_commit:present(pr?.module_add_commit),pr_squash_parent_sha:present(pr?.squash_parent),
      pr_verification:present(pr?.verification)};
  }
  function selectedPairs(data,selection) {
    const rows=filtered(data.pairs,selection);
    validateTotals(rows,selection,2);
    return rows;
  }
  function pairingRows(data,selection) {
    return selectedPairs(data,selection).flatMap(row=>(selection.methods || []).filter(method=>method!=="vic_original"&&!(method==="hybrid"&&selection.dataset?.vicHybridPolicy?.schemaVersion===2)).flatMap(method=>{
      const view=methodRecord(row,selection,method);
      const edges=view.edges?.length ? view.edges : [null];
      return edges.map((edge,index)=>({...methodBase(row,selection,view),
        pair_kind:pairType(method,view,edge),pair_index:edge?index+1:NA,
        pair_count:Array.isArray(view.edges)?view.edges.length:NA,...linkEdge(edge),
        assertion_evidence:detail(view.evidence),pr_evidence:detail(edge?.pr),...prEdge(edge)}));
    }));
  }
  function timingRows(data,selection) {
    return selectedPairs(data,selection).flatMap(row=>(selection.methods || []).filter(method=>method!=="vic_original"&&!(method==="hybrid"&&selection.dataset?.vicHybridPolicy?.schemaVersion===2)).map(method=>{
      const view=methodRecord(row,selection,method);
      const edges=view.edges;
      const values=key=>Array.isArray(edges) && edges.length? list(edges.map(edge=>present(edge[key]))) : NA;
      return {...methodBase(row,selection,view),
        pair_count:Array.isArray(edges)?edges.length:NA,
        // One row per test/method, with ordered parallel lists of module
        // paths and commits; retain exact edge records as additional evidence.
        module_paths:values("module_path"),test_add_commits:values("test_add_commit"),
        module_add_commits:values("module_add_commit"),pair_timings:values("timing"),
        history_notes:values("history_note"),order_witnesses:detail(edges?.map(edge=>edge.order_witness ?? null)),
        first_verified_reference_commits:values("first_verified_reference_commit"),
        module_results:detail(edges),history_note:view.history,
        pr_adjusted_pair_timings:values("pr_adjusted_timing"),pr_evidence:detail(edges?.map(edge=>edge.pr ?? null))};
    }));
  }
  function quote(value) {
    let text=value===null || value===undefined ? NA : typeof value==="object"?JSON.stringify(value):String(value);
    // Preserve potential spreadsheet formulas as inert text. Numeric values
    // remain numeric, and normal path strings are unchanged.
    if (typeof value!=="number" && /^(?:\s*[=+\-@]|[\t\r\n])/.test(text)) text="'"+text;
    return '"'+text.replace(/"/g,'""')+'"';
  }
  function toCsv(rows,headers) {
    const columns=headers || Object.keys(rows[0] || {});
    if (!columns.length) throw new Error("No audit columns");
    return "\ufeff"+[columns.map(quote).join(","),...rows.map(row=>columns.map(key=>quote(own(row,key)?row[key]:NA)).join(","))].join("\r\n")+"\r\n";
  }
  function downloadCsv(rows,filename,headers) {
    const blob=new Blob([toCsv(rows,headers)],{type:"text/csv;charset=utf-8"});
    const url=URL.createObjectURL(blob);
    const a=document.createElement("a");a.href=url;a.download=filename;a.style.display="none";
    document.body.appendChild(a);a.click();a.remove();
    setTimeout(()=>URL.revokeObjectURL(url),1000);
  }
  const commonColumns=["run_id","repo","snapshot_sha","mode","method","target_basis","evidence_provenance","test_path"];
  const methodColumns=[...commonColumns,"discovery_source","recorded_match_status","chart_matching_status","link_rule","match_reason",
    "target_evidence_complete","origin_test_path","origin_test_commit","verified_or_heuristic_module_paths","candidate_paths","file_timing","file_timing_reason",
    "baseline_schema_version","baseline_policy","baseline_imports_module","baseline_parse_has_error",
    "baseline_former_name_status","baseline_former_name_rule","baseline_former_name_reason","baseline_former_name_candidates",
    "baseline_code_candidates","baseline_excluded_helper_paths"];
  const prEdgeColumns=["test_origin_path","module_origin_path","pr_adjusted_timing","pr_timing","pr_status","pr_reason","pr_number","pr_squash_sha",
    "pr_head_sha","pr_base_sha","pr_commit_count","pr_test_add_commit","pr_module_add_commit",
    "pr_squash_parent_sha","pr_verification"];
  const columns=Object.freeze({
    1:[...commonColumns,"language","scan_status","candidate_in_mode","rq1_selected","selection_status","evidence_mode","discovery_source",
      "filename_pattern_match","detected_test_function_count","detected_test_functions","pytest_item_scope","excluded_pytest_methods",
      "research_exclusion_path","research_exclusion_reason","selection_exclusion_reason","scan_exclusion_path","scan_exclusion_reason","scan_exclusion_source","scan_exclusion_rules"],
    2:[...methodColumns,"pair_kind","pair_index","pair_count","module_path","test_add_commit","module_add_commit","pair_timing",
      "history_note","order_witness","reference_commits","first_verified_reference_commit","assertion_evidence","pr_evidence",
      "pr_adjusted_file_timing",...prEdgeColumns],
    3:[...methodColumns,"pair_count","module_paths","test_add_commits","module_add_commits","pair_timings","history_notes",
      "order_witnesses","first_verified_reference_commits","module_results","history_note",
      "pr_adjusted_file_timing","pr_adjusted_pair_timings","pr_evidence"],
    5:[...methodColumns,"pair_kind","pair_index","pair_count","module_path","test_add_commit","module_add_commit","pair_timing",
      "history_note","order_witness","reference_commits","first_verified_reference_commit","pr_adjusted_file_timing",...prEdgeColumns,"pr_evidence"]
  });
  const summaryPartitions=Object.freeze({
    matching:["single","multiple","linked","review","ambiguous","unmatched","unsupported"],
    timing:["before","same","after","unclear","mixed","unresolved"]
  });
  const pairLabels=["before","same","after","unclear","history_unresolved"];
  const prSummaryPartitions=Object.freeze({git_pair:pairLabels,pr_adjusted_pair:pairLabels,
    pr_same:["before","same","after","unclear","unavailable"],pr_adjusted_file:summaryPartitions.timing});
  const summaryColumns=["run_id","mode","repo","snapshot_sha","method","baseline_schema_version","baseline_policy","target_basis",
    "test_candidates","rq1_selected","pairs_or_links",
    ...Object.entries(summaryPartitions).flatMap(([prefix,keys])=>keys.flatMap(key=>[`${prefix}_${key}_count`,`${prefix}_${key}_percent`])),
    "pr_timing_schema_version",
    ...Object.entries(prSummaryPartitions).flatMap(([prefix,keys])=>keys.flatMap(key=>[`${prefix}_${key}_count`,`${prefix}_${key}_percent`]))];
  function nativeColumns(stage) { return stage===4?summaryColumns:columns[stage]; }
  function matchingBasis(selection,method) {
    return method==="baseline"?"snapshot":
      selection.basis==="snapshot" || selection.dataset.targetBasis==="snapshot"?"snapshot":"origin";
  }
  function checkedSum(rows,key) {
    const values=rows.map(r=>r[key]);
    return values.length && values.every(n=>Number.isSafeInteger(n)&&n>=0) ? values.reduce((a,b)=>a+b,0):null;
  }
  function aggregateNativeSummary(rows) {
    if (!rows.length) throw new Error("Native summary cohort unavailable");
    const first=rows[0];
    if (rows.some(r=>r.baseline_schema_version!==first.baseline_schema_version||r.baseline_policy!==first.baseline_policy))
      throw new Error("Native summary method policy differs across repositories");
    const result={...first,repo:"All selected repositories",
      snapshot_sha:rows.map(r=>`${r.repo}: ${r.snapshot_sha}`).join("\n")};
    for(const key of ["test_candidates","rq1_selected","pairs_or_links"]) result[key]=checkedSum(rows,key);
    for(const [prefix,keys] of Object.entries(summaryPartitions)) {
      for(const key of keys) {
        const countKey=`${prefix}_${key}_count`, n=checkedSum(rows,countKey), total=result.rq1_selected;
        result[countKey]=n;
        result[`${prefix}_${key}_percent`]=n!==null&&total>0&&n<=total?n*100/total:null;
      }
    }
    const prMeasured=rows.every(row=>row.pr_timing_schema_version===1);
    result.pr_timing_schema_version=prMeasured?1:null;
    // Pair counts, PR Same outcomes and file counts each have their own denominator.
    for(const [prefix,keys] of Object.entries(prSummaryPartitions)) {
      for(const key of keys) {
        const countKey=`${prefix}_${key}_count`;
        const n=prefix==="git_pair"||prMeasured?checkedSum(rows,countKey):null;
        const total=prefix==="pr_adjusted_file"?result.rq1_selected:
          prefix==="pr_same"?result.git_pair_same_count:result.pairs_or_links;
        result[countKey]=n;
        result[`${prefix}_${key}_percent`]=n!==null&&total>0&&n<=total?n*100/total:null;
      }
    }
    return result;
  }
  function nativeRows(data,selection,stage) {
    if (!nativeAvailable(selection.dataset,stage)||data?.runId!==selection.runId) throw new Error("Native stage run mismatch");
    const source=data.stages?.[stageKeys[stage]];
    if (!Array.isArray(source)) throw new Error("Native stage rows unavailable");
    const repos=new Set(selection.repos||[]);
    const rows=source.filter(r=>r && r.mode===selection.mode && repos.has(r.repo));
    for (const r of rows) {
      const measured=selection.dataset.rows.find(x=>x.repo===r.repo && x.mode===r.mode);
      if (!measured||r.snapshot_sha!==measured.sha||r.run_id!==selection.runId) throw new Error("Native stage pin or run differs from selection");
    }
    if (stage===1) {
      const checked=filtered(rows,selection);
      validateTotals(checked,selection,1);
      return checked;
    }
    const byMethod=[];
    for (const method of (selection.methods||[]).filter(m=>m!=="vic_original"&&!(m==="hybrid"&&selection.dataset?.vicHybridPolicy?.schemaVersion===2))) {
      const label=method==="hybrid"?"Wilson pairing + Vic timing":method==="baseline"?"Vic Baseline":"Assertion", basis=matchingBasis(selection,method);
      const selected=rows.filter(r=>r.method===label&&r.target_basis===basis);
      for (const repo of repos) {
        const group=selected.filter(r=>r.repo===repo);
        const measured=selection.dataset.rows.find(r=>r.repo===repo&&r.mode===selection.mode);
        if (!Number.isSafeInteger(measured?.rq1_selected)) throw new Error("Selected-file count unavailable");
        if (stage===4) {
          if (group.length!==1||group[0].rq1_selected!==measured.rq1_selected||group[0].test_candidates!==measured.test_candidates)
            throw new Error("Native summary count differs from selected cohort");
        } else if (stage===5) {
          let stats=method==="baseline"?measured.rq1_name_baseline:
            basis==="snapshot"&&selection.dataset.targetBasis==="origin"?measured.rq1_snapshot_baseline:measured;
          if(method==="hybrid") stats=stats?.rq1_vic_hybrid;
          const pr=method==="baseline"?stats?.pr_timing:stats?.rq1_pr_timing;
          if (!pr) {
            if(group.length) throw new Error("Unmeasured PR timing rows");
            continue;
          }
          const counts=pr.pair_counts, keys=new Set(), labels={};
          const expected=Object.values(counts||{}).reduce((a,b)=>a+b,0);
          for(const row of group) {
            const identity=`${row.test_path}\0${row.module_path}`;
            const adjusted=String(row.pr_adjusted_timing).toLowerCase().replace(/ /g,"_");
            if(!row.test_path||!row.module_path||keys.has(identity)||!pairLabels.includes(adjusted))
              throw new Error("Invalid native PR pair record");
            keys.add(identity);labels[adjusted]=(labels[adjusted]||0)+1;
          }
          if(group.length!==expected||pairLabels.some(label=>(labels[label]||0)!==counts?.[label]))
            throw new Error("Native PR pair count differs from measured summary");
        } else {
          const paths=new Set(group.map(r=>r.test_path));
          if (group.some(r=>typeof r.test_path!=="string"||!r.test_path)||
              paths.size!==measured.rq1_selected||(stage===3&&group.length!==paths.size))
            throw new Error("Native audit selected-file count differs from saved summary");
        }
      }
      if (stage===4 && repos.size) byMethod.push({aggregate:aggregateNativeSummary(selected),rows:selected});
      else byMethod.push({rows:selected});
    }
    if (stage===4) return [...byMethod.map(group=>group.aggregate).filter(Boolean),
      ...[...repos].flatMap(repo=>byMethod.flatMap(group=>group.rows.filter(r=>r.repo===repo)))];
    return byMethod.flatMap(group=>group.rows);
  }
  window.RQ1_AUDIT_EXPORTS=Object.freeze({available,load,discoveryRows,pairingRows,timingRows,toCsv,downloadCsv,columns,
    nativeAvailable,nativeOriginal,loadNative,nativeRows,nativeColumns});
})();
