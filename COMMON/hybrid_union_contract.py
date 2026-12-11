"""Versioned, stdlib-only contract for the full union hybrid."""
from collections import Counter

POLICY = "wilson-vic-union-before-v2"
LEGACY_POLICY = "wilson-pairing-vic-timing-v1"
FILES = {k: f"hybrid_union_{k}.csv" for k in ("discovery", "pairs", "timing", "pr_timing", "summary")}
FILES["audit"] = "hybrid_union_audit.json"
ORDERS = ("Before", "Same", "After", "Unclear", "History unresolved")
PAIR_KEYS = tuple(k.lower().replace(" ", "_") for k in ORDERS)
FILE_KEYS = ("before", "same", "after", "unclear", "mixed", "unresolved")
SOURCES = ("wilson_only", "vic_only", "both")
DECISIONS = ("vic", "wilson_before")
MATCH = {"Matched":"rq1_matched", "Multiple modules":"rq1_multiple_modules", "Review required":"rq1_review_required",
         "Ambiguous":"rq1_ambiguous", "Unmatched":"rq1_unmatched"}

def key(label):
    return label.lower().replace(" ", "_")

def choose_order(vic, wilson):
    """Vic After/Before preserved; Wilson Before fills only Same/unresolved."""
    if vic not in ORDERS or wilson not in ORDERS:
        raise ValueError("Unrecognized hybrid timing label.")
    if vic in ("Same", "History unresolved") and wilson == "Before":
        return "Before", "wilson_before"
    return vic, "vic"

def counts(values, keys):
    n = Counter(values)
    if set(n) - set(keys):
        raise ValueError("Unexpected hybrid partition value.")
    return {k:n[k] for k in keys}

def partition(value, keys, total):
    return (isinstance(value, dict) and set(value) == set(keys)
            and all(type(n) is int and n >= 0 for n in value.values()) and sum(value.values()) == total)

def valid_pr(value, git, selected):
    """Independent Git and PR decisions may move even non-Same raw pairs."""
    if not isinstance(value,dict) or value.get("schemaVersion") != 2:
        return False
    transitions = value.get("transitions")
    pairs = value.get("pair_counts")
    same = value.get("same_pair_outcomes")
    if not (partition(pairs,PAIR_KEYS,sum(git.values()))
            and partition(value.get("file_counts"),FILE_KEYS,selected)
            and partition(same,("before","same","after","unclear","unavailable"),git["same"])
            and isinstance(transitions,dict) and set(transitions)==set(PAIR_KEYS)
            and all(partition(transitions[k],PAIR_KEYS,git[k]) for k in PAIR_KEYS)):
        return False
    return (all(sum(transitions[k][dest] for k in PAIR_KEYS)==pairs[dest] for dest in PAIR_KEYS)
            and same["before"]==transitions["same"]["before"]
            and same["after"]==transitions["same"]["after"])

def validate_summary(value, wilson_selected, vic_selected):
    if value.get("schemaVersion") != 2 or value.get("timingPolicy") != POLICY:
        raise ValueError("Unrecorded full Hybrid policy.")
    total = value["rq1_selected"]
    pairs = sum(value["rq1_pair_"+k] for k in PAIR_KEYS)
    discovery = value.get("discovery")
    links = value.get("pair_sources")
    if not partition(discovery,SOURCES,total) or not partition(links,SOURCES,pairs):
        raise ValueError("Hybrid union source partitions do not reconcile.")
    if discovery["wilson_only"]+discovery["both"] != wilson_selected or discovery["vic_only"]+discovery["both"] != vic_selected:
        raise ValueError("Hybrid discovery union differs from native cohorts.")
    if not partition(value.get("git_decisions"),DECISIONS,pairs):
        raise ValueError("Hybrid Git policy decisions do not reconcile.")
    if value["git_decisions"]["wilson_before"] > value["rq1_pair_before"]:
        raise ValueError("Git supplements exceed Before.")
    pr = value.get("rq1_pr_timing")
    if pr is not None:
        if not valid_pr(pr,{k:value["rq1_pair_"+k] for k in PAIR_KEYS},total) or not partition(value.get("pr_decisions"),DECISIONS,pairs):
            raise ValueError("Hybrid PR policy decisions do not reconcile.")
        if value["pr_decisions"]["wilson_before"] > pr["pair_counts"]["before"]:
            raise ValueError("PR supplements exceed Before.")
    elif value.get("pr_decisions") is not None:
        raise ValueError("Unmeasured PR supplement.")
    return True

def validate_audit(details, rows):
    """Reconcile each exact repo/mode/basis ledger against its typed summary."""
    expected = {(r["repo"],r["mode"],m["rq1_target_basis"]):(r,m["rq1_vic_hybrid"])
                for r in rows for m in (r,r.get("rq1_snapshot_baseline") or {})
                if m.get("rq1_vic_hybrid",{}).get("schemaVersion")==2}
    seen = set()
    cohorts = {}
    for detail in details:
        identity = detail["repo"], detail["mode"], detail["basis"]
        if identity in seen or identity not in expected:
            raise ValueError("Unexpected hybrid audit identity.")
        seen.add(identity)
        row, summary = expected[identity]
        files=detail["files"]
        if detail["sha"] != row["sha"] or len(files)!=summary["rq1_selected"] or len({f["test_path"] for f in files})!=len(files):
            raise ValueError("Hybrid file audit does not reconcile.")
        paths={f["test_path"]:f["discovery_source"] for f in files}
        old=cohorts.setdefault(identity[:2],paths)
        if old!=paths:
            raise ValueError("Hybrid observation points have different discoveries.")
        if counts(paths.values(),SOURCES)!=summary["discovery"]:
            raise ValueError("Hybrid source counts mismatch.")
        edges=[e for f in files for e in f["module_results"]]
        if any(len({e["module_path"] for e in f["module_results"]})!=len(f["module_results"]) for f in files):
            raise ValueError("Duplicate Hybrid pairing.")
        for f in files:
            targets={e["module_path"] for e in f["module_results"]}
            w=set(f["wilson_targets"]); v=set(f["vic_targets"])
            if targets!=w|v:
                raise ValueError("Hybrid pairing not a union.")
            for e in f["module_results"]:
                module=e["module_path"]
                source="both" if module in w and module in v else "wilson_only" if module in w else "vic_only"
                if e["pair_source"]!=source or choose_order(e["vic"]["timing"],e["wilson"]["timing"])!=(e["timing"],e["git_decision"]):
                    raise ValueError("Hybrid Git decision contradicts evidence.")
                if summary.get("rq1_pr_timing") is not None and choose_order(e["vic"]["pr_adjusted_timing"],e["wilson"]["pr_adjusted_timing"])!=(e["pr_adjusted_timing"],e["pr_decision"]):
                    raise ValueError("Hybrid PR decision contradicts evidence.")
        if counts((e["pair_source"] for e in edges),SOURCES)!=summary["pair_sources"] or counts((e["git_decision"] for e in edges),DECISIONS)!=summary["git_decisions"]:
            raise ValueError("Hybrid pair source/decision counts mismatch.")
        for field,values in ((MATCH, (f["match_status"] for f in files)),
                             ({o:"rq1_pair_"+key(o) for o in ORDERS},(e["timing"] for e in edges)),
                             ({k:"rq1_file_"+k for k in FILE_KEYS},(key(f["file_timing"]) for f in files))):
            if any(summary[name]!=n for label,n in counts(values,field).items() for name in (field[label],)):
                raise ValueError("Hybrid audit counts mismatch.")
        pr=summary.get("rq1_pr_timing")
        if pr:
            if counts((e["pr_decision"] for e in edges),DECISIONS)!=summary["pr_decisions"] or counts((key(e["pr_adjusted_timing"]) for e in edges),PAIR_KEYS)!=pr["pair_counts"] or counts((key(f["pr_adjusted_file_timing"]) for f in files),FILE_KEYS)!=pr["file_counts"]:
                raise ValueError("Hybrid PR audit counts mismatch.")
            transitions={k:counts((key(e["pr_adjusted_timing"]) for e in edges if key(e["timing"])==k),PAIR_KEYS) for k in PAIR_KEYS}
            if transitions!=pr["transitions"]:
                raise ValueError("Hybrid PR transition counts mismatch.")
    if seen!=set(expected):
        raise ValueError("Incomplete Hybrid union audit.")
    return True
