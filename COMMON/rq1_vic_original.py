"""Pinned independent Vic standalone discovery/pairing and timing adapter.

Uses Vic's own name/code functions, with the four original Airflow command
groups and the original PyIceberg roots. The other three study repositories
use independently audited runner roots (not Wilson's discovery cohort).
No HEAD checkout, no mutation of Vic's standalone source or saved results.
"""
from collections import Counter
from fnmatch import fnmatchcase
from pathlib import PurePosixPath
import csv
import json
import os
import subprocess

from .git_remote import git_object_env
from .git_object_reader import git_object_reader
from .rq1_pr_timing import PRTimingSummary, PAIR_TIMINGS

from .vic_original_contract import POLICY, FILES, RULES, DISCOVERY_KEYS
PATTERNS = ("test_*.py", "*_test.py")

def _group(name, tests, src, *, exclude=(), patterns=PATTERNS, same_package=False):
    return dict(name=name, tests=list(tests), src=list(src), exclude=list(exclude),
                patterns=list(patterns), same_package=same_package)

# Original commands in Vic/README.md; preserved helper population per invocation.
SCOPES = {
    "apache-airflow": [
        _group("ctl", ["airflow-ctl/tests/airflow_ctl"], ["airflow-ctl/src/airflowctl"], patterns=["test_*.py"], same_package=True),
        _group("task_sdk", ["task-sdk/tests/task_sdk"], ["task-sdk/src/airflow/sdk"], patterns=["test_*.py"], same_package=True),
        _group("core", ["airflow-core/tests/unit"], ["airflow-core/src/airflow"], patterns=["test_*.py"], same_package=True,
               exclude=[f"airflow-core/tests/unit/{d}" for d in ("_internals","dags","dags_corrupted","dags_with_system_exit")]),
        _group("providers", ["providers/*/tests/unit","providers/*/*/tests/unit"],
               ["providers/*/src/airflow/providers","providers/*/*/src/airflow/providers"], patterns=["test_*.py"], same_package=True),
    ],
    "apache-iceberg-python": [_group("unit", ["tests"], ["pyiceberg"],
          exclude=["tests/integration","tests/benchmark","tests/notebooks"])],
    # Runner-audited extensions to Vic's algorithm; not historical Vic measurements.
    "apache-libcloud": [_group("unit", ["libcloud/test"], ["libcloud"],
          exclude=["libcloud/test/benchmarks","libcloud/test/benchmarks/test_list_objects_filtering_performance.py"])],
    "apache-burr": [_group("unit", ["tests"], ["burr"], exclude=["tests/integrations/persisters",
          "tests/integrations/test_bip0042_bedrock.py"])],
    "apache-superset": [_group("unit", ["tests","superset-core/tests","superset-extensions-cli/tests"],
          ["superset","superset-core/src/superset_core","superset-extensions-cli/src/superset_extensions_cli"],
          exclude=["tests/integration_tests","tests/testcontainers","tests/e2e_extensions","tests/example_data","tests/mypy_fixtures"],
          patterns=["test_*.py","*_test.py","*_tests.py"])],
}
ORIGINAL_REPOS = {"apache-airflow", "apache-iceberg-python"}


def _under(path, roots):
    return any(path == root or path.startswith(root.rstrip("/") + "/") for root in roots)


def _expand(patterns, paths):
    result = []
    for pattern in patterns:
        parts = pattern.split("/")
        roots = {"/".join(p.split("/")[:len(parts)]) for p in paths
                 if len(p.split("/")) > len(parts)
                 and all(fnmatchcase(a,b) for a,b in zip(p.split("/"),parts))}
        if not roots:
            raise ValueError(f"Vic original scope root missing at pin: {pattern}")
        result.extend(sorted(roots))
    return list(dict.fromkeys(result))


def collect(analysis):
    from Vic.scripts import mine
    name, repo, pin = analysis.repo_name, str(analysis._control.repo_path), analysis.revision
    if name not in SCOPES:
        raise ValueError(f"No audited independent Vic scope for {name}.")
    raw = subprocess.run(["git","-C",repo,"ls-tree","-r","-z",pin], check=True,
                         capture_output=True, env=git_object_env(False)).stdout
    blobs = {}
    for entry in raw.split(b"\0"):
        if entry:
            meta,path=entry.split(b"\t",1); mode,kind,oid=meta.split()
            if kind == b"blob":
                blobs[os.fsdecode(path)] = oid.decode("ascii")
    paths=sorted(blobs)
    init_files={p for p in paths if PurePosixPath(p).name=="__init__.py"}
    discoveries, links, groups, seen = [], [], [], set()
    for configured in SCOPES[name]:
        test_dirs, src_dirs = _expand(configured["tests"], paths), _expand(configured["src"], paths)
        exclusions, patterns = configured["exclude"], configured["patterns"]
        # Vic.list_files uses the pinned test roots, Python suffix and filename rule;
        # production enumeration is independent of Wilson's eligible module index.
        folder = [p for p in paths if _under(p,test_dirs)]
        tests = [p for p in folder if p.endswith(".py") and mine.is_test_name(p,patterns)
                 and not mine.is_excluded(p,exclusions)]
        test_set=set(tests)
        if seen & set(folder):
            raise ValueError("Vic standalone groups overlap.")
        seen.update(folder)
        modules=[p for p in paths if _under(p,src_dirs) and p.endswith(".py") and p not in test_set
                 and not mine.is_excluded(p,exclusions)]
        if not modules:
            raise ValueError("Vic standalone source scope has no Python modules.")
        by_name={}
        for m in modules:
            by_name.setdefault(mine.import_name(m,init_files),m)
        facts, errors={},set()
        with git_object_reader(repo) as reader:
            for t in tests:
                imports,calls,has_error=mine.read_code(reader.read_blob(blobs[t],t))
                imported,names=mine.resolve_imports(t,imports,by_name,init_files)
                facts[t]={"imports":imported,"calls":mine.count_calls(calls,names)}
                if has_error: errors.add(t)
        helpers=mine.find_helpers(facts,0.10)
        rows=mine.link_all(tests,modules,patterns,test_dirs,src_dirs,facts,helpers,None,0.60,"unmatched",
                           same_package=configured["same_package"])
        group_counts=Counter()
        for p in folder:
            excluded=mine.is_excluded(p,exclusions)
            disposition=("nonPython" if not p.endswith(".py") else "excludedPython" if excluded else
                         "detectedTests" if p in test_set else "nonTestName")
            group_counts[disposition]+=1
            group_counts["folderFiles"]+=1
            discoveries.append(dict(group=configured["name"],path=p,disposition=disposition,
                                    exclusion=next((e for e in exclusions if mine.is_excluded(p,[e])),""),
                                    pattern=next((pat for pat in patterns if mine.is_test_name(p,[pat])),"") if p in test_set else ""))
        group_counts["pythonKept"]=group_counts["detectedTests"]+group_counts["nonTestName"]
        for row in rows:
            row.update(group=configured["name"],parse_has_error=row["test_path"] in errors)
        links.extend(rows)
        groups.append({**configured,"tests":test_dirs,"src":src_dirs,"discovery":{k:group_counts[k] for k in DISCOVERY_KEYS},
                       "modules":len(modules),"helpers":len(helpers),"parseErrors":len(errors)})
    return {"repo":name,"sha":pin,"groups":groups,"discovery":discoveries,"pairs":links}


def pair_set(detail):
    return {(r["test_path"],r["module_path"]) for r in detail["pairs"] if r["link_status"]=="linked"}


def finish(detail,timer):
    status,git,rules=Counter(),Counter(),Counter()
    pr=PRTimingSummary() if timer.pr_mode!="off" else None
    for row in detail["pairs"]:
        kind=row["link_status"];status[kind]+=1
        if kind=="linked":
            edge=timer.edge(row["test_path"],row["module_path"])
            row.update(edge);rules[row["link_rule"]]+=1
            key=edge["timing"].lower().replace(" ","_");git[key]+=1
            if pr:
                pr.add_pair(edge)
                pr.add_file(edge["pr_adjusted_timing"] if edge["pr_adjusted_timing"]!="History unresolved" else "Unresolved")
        elif pr:
            pr.add_file("Unresolved")
    counts={k:sum(g["discovery"][k] for g in detail["groups"]) for k in DISCOVERY_KEYS}
    summary={"schemaVersion":1,"policy":POLICY,"scopeKind":"original-config" if detail["repo"] in ORIGINAL_REPOS else "runner-audited-extension",
             "scope":"standalone","selected":len(detail["pairs"]),"discovery":counts,"groups":detail["groups"],
             "historyStatus":timer.history_status,"historyFetch":timer.history_fetch,
             **{k:status[k] for k in ("linked","ambiguous","unmatched","unsupported")},
             **{k:git[k] for k in PAIR_TIMINGS},"rule_counts":{k:rules[k] for k in RULES}}
    if pr:summary["pr_timing"]=pr.as_dict()
    detail["summary"]=summary
    return detail


def write_audit(details,directory):
    """Independent audit files, never append these rows to Wilson's cohort."""
    from pathlib import Path
    target=Path(directory);target.mkdir(parents=True,exist_ok=True)
    def csv_file(name, rows):
        columns=list(dict.fromkeys(k for row in rows for k in row))
        if not columns:columns=["repo","sha"]
        with (target/FILES[name]).open("w",encoding="utf-8-sig",newline="") as f:
            writer=csv.DictWriter(f,columns);writer.writeheader()
            for row in rows:
                writer.writerow({k:json.dumps(v,ensure_ascii=False) if isinstance(v,(dict,list)) else
                    "'"+v if isinstance(v,str) and v.lstrip().startswith(("=","+","-","@")) else v for k,v in row.items()})
    ordered=[details[k] for k in sorted(details)]
    (target/FILES["audit"]).write_text(json.dumps(ordered,ensure_ascii=False),encoding="utf-8")
    def rows(key):
        return [{"repo":d["repo"],"sha":d["sha"],"scope":"standalone",**r} for d in ordered for r in d[key]]
    csv_file("discovery",rows("discovery"))
    pairs=rows("pairs")
    for row in pairs:
        pr=row.get("pr") or {}
        row.update(git_order=row.get("timing"),pr_order=pr.get("timing"),pr_number=pr.get("number"),
                   pr_status=pr.get("status"),pr_head_sha=pr.get("head"),pr_commits=pr.get("commit_count"),
                   pr_inside_test_commit=pr.get("test_add_commit"),pr_inside_module_commit=pr.get("module_add_commit"),
                   pr_reason=pr.get("reason"))
    csv_file("pairs",pairs)
    csv_file("pr_timing",[r for r in pairs if r.get("link_status")=="linked"])
    csv_file("summary",[{"repo":d["repo"],"sha":d["sha"],**d["summary"]} for d in ordered])


def cross_match(analysis, detail, extra_tests):
    """Apply Vic's original matcher to Wilson-only files, keeping native links fixed.

    Out-of-root tests are allowed as Hybrid inputs, not new Vic discoveries.
    Use the deepest matching native test root, then the same physical package
    (Airflow), otherwise the audited production roots combined. Keep the helper
    denominator of the corresponding native group; do not alter Vic Original.
    """
    from Vic.scripts import mine
    extra_tests = sorted(set(extra_tests) - {r["test_path"] for r in detail["pairs"]})
    if not extra_tests:
        return {}
    blobs = dict(analysis._control._tree_blobs(regular_only=True))
    paths = sorted(blobs)
    init_files = {p for p in paths if PurePosixPath(p).name == "__init__.py"}
    groups = detail["groups"]
    assignments = {}
    for test in extra_tests:
        if not test.endswith(".py") or test not in blobs:
            continue
        matching = [(len(root.split("/")),i) for i,g in enumerate(groups) for root in g["tests"] if _under(test,[root])]
        if matching:
            index = max(matching)[1]
        else:
            package=mine.package_of(test)
            same=[i for i,g in enumerate(groups) if package and any(mine.package_of(root+"/dummy.py")==package for root in g["src"])]
            index=same[0] if len(same)==1 else len(groups) if len(groups)>1 else 0
        assignments.setdefault(index,[]).append(test)
    result = {}
    native_paths={r["test_path"] for r in detail["pairs"]}
    for i, tests in assignments.items():
        group=groups[i] if i < len(groups) else {
            "name":"hybrid-cross-scope", "tests":[r for g in groups for r in g["tests"]],
            "src":[r for g in groups for r in g["src"]], "exclude":[r for g in groups for r in g["exclude"]],
            "patterns":list(dict.fromkeys(p for g in groups for p in g["patterns"])),
            "same_package":any(g["same_package"] for g in groups)}
        originals=[r["test_path"] for r in detail["pairs"] if r["group"]==group["name"] or i==len(groups)]
        modules=[p for p in paths if _under(p,group["src"]) and p.endswith(".py")
                 and p not in native_paths and p not in extra_tests and not mine.is_excluded(p,group["exclude"])]
        by_name={}
        for m in modules:
            by_name.setdefault(mine.import_name(m,init_files),m)
        facts, errors = {}, set()
        with git_object_reader(analysis._control.repo_path) as reader:
            for t in sorted(set(originals)|set(tests)):
                imports,calls,has_error=mine.read_code(reader.read_blob(blobs[t],t))
                imported,names=mine.resolve_imports(t,imports,by_name,init_files)
                facts[t]={"imports":imported,"calls":mine.count_calls(calls,names)}
                if has_error: errors.add(t)
        helpers=mine.find_helpers({t:facts[t] for t in originals},0.10)
        # The union may include Tree-sitter-detected nonconventional names.
        # Vic.strip_test_name has no name for these; use the entire Python
        # stem as a final Hybrid-only pattern, never change Vic discovery.
        patterns=[*group["patterns"],"*.py"]
        for row in mine.link_all(tests,modules,patterns,group["tests"],group["src"],facts,helpers,None,.60,"unmatched",
                                 same_package=group["same_package"]):
            row.update(group=group["name"],parse_has_error=row["test_path"] in errors,hybrid_cross_scope=True,
                       hybrid_name_pattern=next(p for p in patterns if mine.is_test_name(row["test_path"],[p])))
            result[row["test_path"]]=row
    return result
