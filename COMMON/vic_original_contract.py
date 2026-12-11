"""Stdlib-only shared archive contract for the independent Vic measurement."""
from collections import Counter

POLICY = "vic-standalone-pinned-v1"
FILES = {"discovery":"vic_original_discovery.csv","pairs":"vic_original_pairs.csv",
         "summary":"vic_original_summary.csv","pr_timing":"vic_original_pr_timing.csv","audit":"vic_original_audit.json"}
DISCOVERY_KEYS=("folderFiles","nonPython","excludedPython","pythonKept","nonTestName","detectedTests")
MATCH=("linked","ambiguous","unmatched","unsupported")
PAIR=("before","same","after","unclear","history_unresolved")
RULES=("same_name","test_init","name_as_path","drop_last_word","similar_name")
OUTCOMES=("before","same","after","unclear","unavailable")
FILE=("before","same","after","unclear","mixed","unresolved")


def _counts(value,keys):
    return isinstance(value,dict) and all(type(value.get(k)) is int and value[k]>=0 for k in keys)


def _discovery(d):
    return (_counts(d,DISCOVERY_KEYS) and d["folderFiles"]==d["nonPython"]+d["excludedPython"]+d["pythonKept"]
            and d["pythonKept"]==d["nonTestName"]+d["detectedTests"])


def validate_summary(s):
    if (not isinstance(s,dict) or s.get("schemaVersion")!=1 or s.get("policy")!=POLICY
            or s.get("scope")!="standalone" or s.get("scopeKind") not in {"original-config","runner-audited-extension"}
            or s.get("historyStatus") not in {"complete","unavailable","not_needed"} or type(s.get("historyFetch")) is not bool
            or not _counts(s,("selected",*MATCH,*PAIR)) or not _discovery(s.get("discovery"))
            or s["selected"]!=s["discovery"]["detectedTests"] or sum(s[k] for k in MATCH)!=s["selected"]
            or sum(s[k] for k in PAIR)!=s["linked"] or not _counts(s.get("rule_counts"),RULES)
            or sum(s["rule_counts"].values())!=s["linked"]):
        raise ValueError("Invalid independent Vic summary.")
    groups=s.get("groups")
    if not isinstance(groups,list) or not groups or not all(isinstance(g,dict) and _discovery(g.get("discovery")) for g in groups):
        raise ValueError("Missing standalone scope groups.")
    if {k:sum(g["discovery"][k] for g in groups) for k in DISCOVERY_KEYS}!=s["discovery"]:
        raise ValueError("Standalone discovery group totals differ.")
    if s.get("pr_timing") is not None:
        p=s["pr_timing"]
        if (not isinstance(p,dict) or p.get("schemaVersion")!=1 or not _counts(p.get("pair_counts"),PAIR)
                or not _counts(p.get("same_pair_outcomes"),OUTCOMES) or not _counts(p.get("file_counts"),FILE)):
            raise ValueError("Invalid standalone Vic PR counts.")
        o=p["same_pair_outcomes"];a=p["pair_counts"]
        expected={k:s[k] for k in PAIR};expected["before"]+=o["before"];expected["after"]+=o["after"];expected["same"]-=o["before"]+o["after"]
        f={k:a[k] for k in ("before","same","after","unclear")};f.update(mixed=0,unresolved=s["selected"]-sum(f.values()))
        if sum(o.values())!=s["same"] or a!=expected or p["file_counts"]!=f:
            raise ValueError("Standalone PR partitions differ.")
    return s


def validate_audit(details,rows):
    if not isinstance(details,list):raise ValueError("Invalid Vic standalone audit.")
    expected={}
    for row in rows:
        key=(row["repo"],row["sha"])
        summary=validate_summary(row["rq1_vic_original"])
        if key in expected and expected[key]!=summary:
            raise ValueError("Vic Original must not change with Wilson exclusion modes.")
        expected[key]=summary
    observed={}
    for d in details:
        key=(d["repo"],d["sha"])
        if key in observed or key not in expected or d["summary"]!=expected[key] or d["groups"]!=d["summary"]["groups"]:
            raise ValueError("Vic standalone audit pin or summary mismatch.")
        s=d["summary"]; discoveries=d["discovery"];pairs=d["pairs"]
        if len({r["path"] for r in discoveries})!=len(discoveries) or len({r["test_path"] for r in pairs})!=len(pairs):
            raise ValueError("Duplicate independent discovery/pair path.")
        selected={r["path"] for r in discoveries if r["disposition"]=="detectedTests"}
        if selected!={r["test_path"] for r in pairs}:
            raise ValueError("Vic Original selected paths differ from pairing.")
        dc=Counter(r["disposition"] for r in discoveries);dc["folderFiles"]=len(discoveries);dc["pythonKept"]=dc["detectedTests"]+dc["nonTestName"]
        if any(dc[k]!=s["discovery"][k] for k in DISCOVERY_KEYS):
            raise ValueError("Vic Original discovery audit counters mismatch.")
        status=Counter(r["link_status"] for r in pairs)
        linked=[r for r in pairs if r["link_status"]=="linked"]
        if any(not r.get("module_path") for r in linked) or any(r.get("module_path") for r in pairs if r["link_status"]!="linked"):
            raise ValueError("Vic Original single-target contract violated.")
        git=Counter(r["timing"].lower().replace(" ","_") for r in linked)
        rules=Counter(r["link_rule"] for r in linked)
        if any(status[k]!=s[k] for k in MATCH) or any(git[k]!=s[k] for k in PAIR) or any(rules[k]!=s["rule_counts"][k] for k in RULES):
            raise ValueError("Vic Original audit counts mismatch.")
        if (p:=s.get("pr_timing")) is not None:
            adjusted=Counter(r["pr_adjusted_timing"].lower().replace(" ","_") for r in linked)
            outcomes=Counter()
            for r in linked:
                original=r["timing"]
                if original=="Same":
                    pr=r.get("pr") or {}
                    if pr.get("verification")!="vic_pr_number" or pr.get("timing") not in OUTCOMES:
                        raise ValueError("Vic Original PR evidence policy mismatch.")
                    outcomes[pr["timing"]]+=1
                    if r["pr_adjusted_timing"]!=(pr["timing"].title() if pr["timing"] in {"before","after"} else "Same"):
                        raise ValueError("Invalid Vic Original adjusted order.")
                elif original!=r["pr_adjusted_timing"] or r.get("pr") is not None:
                    raise ValueError("Vic Original changed a non-Same pair.")
            if any(adjusted[k]!=p["pair_counts"][k] for k in PAIR) or any(outcomes[k]!=p["same_pair_outcomes"][k] for k in OUTCOMES):
                raise ValueError("Vic Original PR audit counters mismatch.")
        observed[key]=s
    if set(observed)!=set(expected):raise ValueError("Incomplete Vic Original audit coverage.")
    return details
