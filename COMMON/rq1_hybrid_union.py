"""Full hybrid: union discovery/pairing and asymmetric evidence combination."""
from collections import Counter
import csv
import json
from pathlib import Path
from types import SimpleNamespace

from .hybrid_union_contract import (POLICY, FILES, SOURCES, DECISIONS, PAIR_KEYS, FILE_KEYS, MATCH,
                                    choose_order, counts, key)
from .rq1_vic_hybrid import VicTiming
from .performance_metrics import span


def _edges(row):
    return {e["module_path"]:e for e in json.loads(row["module_results"])}


def combine_edge(module, wilson, vic, source, *, pr_enabled):
    order, decision = choose_order(vic["timing"],wilson["timing"])
    result={"module_path":module, "pair_source":source, "wilson":wilson, "vic":vic,
            "timing":order,"git_decision":decision}
    if pr_enabled:
        adjusted, pr_decision = choose_order(vic["pr_adjusted_timing"],wilson["pr_adjusted_timing"])
        result.update(pr_adjusted_timing=adjusted,pr_decision=pr_decision)
    return result


def _summarize(analysis, files, basis, timer):
    from .tools_repo import RepoTestAnalysis
    c=Counter()
    matrix={label:dict.fromkeys(RepoTestAnalysis.FILE_TIMINGS,0) for label in RepoTestAnalysis.MATCH_LABELS.values()}
    edges=[e for f in files for e in f["module_results"]]
    for f in files:
        c[MATCH[f["match_status"]]]+=1
        c["rq1_file_"+key(f["file_timing"])]+=1
        matrix[RepoTestAnalysis.MATCH_LABELS[f["match_status"]]][f["file_timing"]]+=1
        if f["match_status"]=="Matched":
            e=f["module_results"][0]
            c["rq1_"+key(e["timing"])]+=1
            chosen=e["wilson"] if e["git_decision"]=="wilson_before" else e["vic"]
            c["rq1_known_origins"]+=bool(chosen.get("test_add_commit") and chosen.get("module_add_commit"))
    for e in edges:
        c["rq1_pair_"+key(e["timing"])]+=1
    summary={field:c[field] for field in RepoTestAnalysis.SUMMARY_FIELDS if field!="rq1_snapshot_baseline"}
    summary.update(rq1_selected=len(files),rq1_cohort="wilson_vic_selected_union",rq1_target_basis=basis,
                   rq1_status="compared" if files else "no_tests_retained",rq1_timing_by_match=matrix,
                   schemaVersion=2,timingPolicy=POLICY,vicHistoryStatus=timer.history_status,vicHistoryFetch=timer.history_fetch,
                   discovery=counts((f["discovery_source"] for f in files),SOURCES),
                   pair_sources=counts((e["pair_source"] for e in edges),SOURCES),
                   git_decisions=counts((e["git_decision"] for e in edges),DECISIONS))
    if timer.pr_mode!="off":
        summary["pr_decisions"]=counts((e["pr_decision"] for e in edges),DECISIONS)
        # PR view applies the very same priority rule independently. A raw
        # Hybrid Before can therefore become After when Vic's PR finds After.
        transitions={k:counts((key(e["pr_adjusted_timing"]) for e in edges if key(e["timing"])==k),PAIR_KEYS) for k in PAIR_KEYS}
        def outcome(e):
            a=key(e["pr_adjusted_timing"])
            if a in ("before","after"):
                return a
            # Evidence coverage is distinct from retaining a raw Same.
            v=e["vic"].get("pr",{}).get("timing","unavailable")
            w=e["wilson"].get("pr",{}).get("timing","unavailable")
            return "same" if "same" in (v,w) else "unclear" if "unclear" in (v,w) else "unavailable"
        summary["rq1_pr_timing"]={"schemaVersion":2,
            "pair_counts":counts((key(e["pr_adjusted_timing"]) for e in edges),PAIR_KEYS),
            "file_counts":counts((key(f["pr_adjusted_file_timing"]) for f in files),FILE_KEYS),
            "same_pair_outcomes":counts((outcome(e) for e in edges if e["timing"]=="Same"),("before","same","after","unclear","unavailable")),
            "transitions":transitions}
    return summary


def attach_union(analysis, observations, selections, original, *, history_fetch, pr_mode, pr_timing, rq1_cache_dir):
    """Reuse native matches; run each missing cross-cohort matcher only once."""
    from . import rq1_vic_original
    from .tools_repo import RepoTestAnalysis
    vic_native={r["test_path"]:r for r in original["pairs"]}
    wilson_all={t for s in selections.values() for t in s}
    with span("hybrid_cross_pairing"):
        vic_extra=rq1_vic_original.cross_match(analysis,original,wilson_all)
        vic_rows={**vic_extra,**vic_native}
        missing={mode:{t:() for t in vic_native if t not in chosen} for mode,chosen in selections.items()}
        extra={}
        if any(missing.values()):
            # Only the cross-cohort Wilson work uses this extended index.
            # Native Wilson rows and scope are never recomputed or replaced.
            cross=RepoTestAnalysis(analysis.repo_name,analysis._control.repo_path,analysis.revision,
                test_paths=set(analysis.tests)|set(vic_native),remote=analysis._control.remote,
                allow_fetch=analysis._control.allow_fetch,production_include_folders=analysis.production_include_folders,
                auto_detect_production_modules=analysis.auto_detect_production_modules)
            cross._control=analysis._control
            target=observations[0][0][next(iter(selections))]["rq1_target_basis"]
            _, extra_rows=cross.compare(missing,include_pairs=True,target_basis=target,methods=["assertion"],
                                       pr_mode=pr_mode,rq1_cache_dir=rq1_cache_dir)
            for r in extra_rows:
                extra[r["mode"],r["test_path"],r["target_basis"]]=r
                if target=="origin":
                    extra[r["mode"],r["test_path"],"snapshot"]={**r,"target_basis":"snapshot",
                        "match_status":r["snapshot_match_status"],"module_results":r["snapshot_module_results"]}
    # Pairing union, with signed source provenance. On Origin, Vic's heuristic
    # is still pinned-snapshot matching; any additional Wilson timing is a
    # strict file-lineage observation, not a synthetic historical assertion.
    print(f"[Hybrid union] {analysis.repo_name}: Wilson selected union {len(wilson_all):,}; "
          f"Vic selected {len(vic_native):,}; cross-matched {len(vic_extra):,} Wilson-only and "
          f"{len({t for chosen in missing.values() for t in chosen}):,} Vic-selected files", flush=True)
    plans=[]
    all_pairs=rq1_vic_original.pair_set(original)
    extra_history=set()
    for summaries,rows in observations:
        lookup={(r["mode"],r["test_path"]):r for r in rows}
        for mode,primary in summaries.items():
            basis=primary["rq1_target_basis"]
            items=[]
            for t in sorted(set(selections[mode])|set(vic_native)):
                w=lookup.get((mode,t)) or extra[mode,t,basis]
                v=vic_rows.get(t) or {"link_status":"unsupported","module_path":None,"link_note":"Outside supported Vic Python input."}
                we=_edges(w)
                vt={v["module_path"]} if v["link_status"]=="linked" else set()
                targets=set(we)|vt
                all_pairs.update((t,m) for m in targets)
                for m in targets-we.keys():
                    extra_history.update((t,m))
                source="both" if t in selections[mode] and t in vic_native else "wilson_only" if t in selections[mode] else "vic_only"
                items.append((t,w,v,we,vt,source))
            plans.append((primary,mode,basis,items))
    strict=analysis._control.trace_files(sorted(extra_history)) if extra_history else {}
    strict_edges={}
    for _,_,_,items in plans:
        for t,w,v,we,vt,_ in items:
            for m in vt-we.keys():
                if (t,m) not in strict_edges:
                    strict_edges[t,m]=analysis._module_timing(strict[t],strict[m],t,m)
    if pr_timing is not None:
        pr_timing.annotate(strict_edges.values())
    timer=VicTiming(analysis._control.repo_path,analysis.revision,repo_name=analysis.repo_name,
                    remote=analysis._control.remote,history_fetch=history_fetch,pr_mode=pr_mode)
    timer.prepare(all_pairs)
    audit=[]
    for primary,mode,basis,items in plans:
        files=[]
        for t,w,v,we,vt,source in items:
            targets=sorted(set(we)|vt)
            modules=[combine_edge(m,we[m] if m in we else strict_edges[t,m],timer.edge(t,m),
                                  "both" if m in we and m in vt else "wilson_only" if m in we else "vic_only",
                                  pr_enabled=pr_mode!="off") for m in targets]
            # Pair-count matching is not assertion completeness. A Vic link
            # can supplement a Wilson review, but provenance remains heuristic.
            status=("Multiple modules" if len(targets)>1 else "Matched" if targets else
                    "Review required" if w["match_status"]=="Review required" else
                    "Ambiguous" if w["match_status"]=="Ambiguous" or v["link_status"]=="ambiguous" else "Unmatched")
            match=SimpleNamespace(status=status,targets=targets,complete=bool(targets),reason="No recorded Wilson or Vic link.")
            timing,reason=RepoTestAnalysis._file_timing(match,modules)
            f={"test_path":t,"discovery_source":source,"wilson_match_status":w["match_status"],
               "vic_match":v,"wilson_targets":sorted(we),"vic_targets":sorted(vt),
               "match_status":status,"module_results":modules,"file_timing":timing,"file_timing_reason":reason}
            if pr_mode!="off":
                f["pr_adjusted_file_timing"]=RepoTestAnalysis._file_timing(match,[{**e,"timing":e["pr_adjusted_timing"]} for e in modules])[0]
            files.append(f)
        primary["rq1_vic_hybrid"]=_summarize(analysis,files,basis,timer)
        audit.append({"repo":analysis.repo_name,"sha":analysis.revision,"mode":mode,"basis":basis,"files":files})
    return timer,audit


def write_audit(details,directory,rq1):
    """Independent method-specific CSVs and exact detailed JSON (local only)."""
    target=Path(directory)
    ordered=[d for repo in sorted(details) for d in details[repo]]
    (target/FILES["audit"]).write_text(json.dumps(ordered,ensure_ascii=False),encoding="utf-8")
    def write(kind,rows):
        columns=list(dict.fromkeys(k for r in rows for k in r)) or ["repo","sha","mode","basis"]
        with (target/FILES[kind]).open("w",encoding="utf-8-sig",newline="") as f:
            writer=csv.DictWriter(f,columns);writer.writeheader()
            for r in rows:
                writer.writerow({k:json.dumps(v,ensure_ascii=False) if isinstance(v,(dict,list)) else
                    "'"+v if isinstance(v,str) and v.lstrip().startswith(("=","+","-","@")) else v for k,v in r.items()})
    discovery=[];pairing=[];timings=[];pr=[];summaries=[]
    for d in ordered:
        base={k:d[k] for k in ("repo","sha","mode","basis")}
        s=rq1[d["repo"]][d["mode"]]
        if s["rq1_target_basis"]!=d["basis"]: s=s["rq1_snapshot_baseline"]
        summary=s["rq1_vic_hybrid"]
        summaries.append({**base,**summary,
            **{f"discovery_{k}_count":n for k,n in summary["discovery"].items()},
            **{f"pair_{k}_count":n for k,n in summary["pair_sources"].items()},
            "git_wilson_before_supplement_count":summary["git_decisions"]["wilson_before"],
            "pr_wilson_before_supplement_count":(summary.get("pr_decisions") or {}).get("wilson_before"),
            **{f"pr_adjusted_pair_{k}_count":n for k,n in (summary.get("rq1_pr_timing") or {}).get("pair_counts",{}).items()},
            **{f"pr_adjusted_file_{k}_count":n for k,n in (summary.get("rq1_pr_timing") or {}).get("file_counts",{}).items()}})
        for f in d["files"]:
            row={**base,**{k:v for k,v in f.items() if k!="module_results"}}
            discovery.append({**base,"test_path":f["test_path"],"discovery_source":f["discovery_source"]})
            timings.append({**row,"module_results":f["module_results"]})
            for e in f["module_results"] or [None]:
                record={**row,**(e or {})}
                if e:
                    for method in ("wilson","vic"):
                        evidence=e[method]
                        record.update({f"{method}_{k}":evidence.get(k) for k in (
                            "test_add_commit","module_add_commit","test_origin_path","module_origin_path","history_note")})
                        record.update({f"{method}_pr_{k}":(evidence.get("pr") or {}).get(k) for k in (
                            "timing","status","verification","number","head","squash","test_add_commit","module_add_commit","reason")})
                    record.update(wilson_git_order=e["wilson"]["timing"],vic_git_order=e["vic"]["timing"],
                                  wilson_pr_order=e["wilson"].get("pr_adjusted_timing"),vic_pr_order=e["vic"].get("pr_adjusted_timing"))
                pairing.append(record)
                if e and "pr_decision" in e: pr.append(record)
    for kind,rows in (("discovery",discovery),("pairs",pairing),("timing",timings),("pr_timing",pr),("summary",summaries)):
        write(kind,rows)
