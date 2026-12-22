"""Automated validation of the mined pairs (an automated substitute for a manual spot check).

Two checks on a fixed random sample (seed below), so anyone can repeat them:

1. LINK check (20 random pairs per repository)
   Reads the test and its linked module at the frozen HEAD with Python's own `ast` parser
   (independent of the Tree-sitter code used for linking) and asks:
     - imports_module : does the test import the module (import a.b.c / from a.b import c / from a.b.c import x)?
     - names_used     : how many top-level classes/functions/constants defined in the module the test uses.
   verdict = supported   (imports the module and uses at least one of its names)
             partial     (only one of the two)
             unsupported (neither)
   This is evidence that the test exercises the module, not proof of what the developer intended.

2. LABEL check (20 random pairs per repository + every pair labelled 'before')
   Re-runs the Git steps for each pair separately from the mining's single bulk `git log` pass:
     - the recorded first commit of each file contains the file under its first name, and the
       commit's first parent does not (git cat-file -e), so that commit really created it;
     - before / same / after / unclear is recomputed with `git merge-base --is-ancestor`.
   label_agrees = both births confirmed and the recomputed label equals the recorded one.
   (`git log --follow` was tried as a second way to find first commits but was dropped: on Airflow
   it often jumped to unrelated files, e.g. small __init__.py files, so it is not a reliable reference.)

Output: data/validation_links.csv, data/validation_labels.csv, data/validation_summary.csv.
pairs.csv carries mine.py's surrogate ids, not real commit hashes or paths (see mine.py's docstring);
this script needs the real values to check the real repo, so for each project it loads the matching
data/<prefix>_ids.json sidecar (written by mine.py's --id-map-out, local only, never committed) to
translate surrogate ids back to real values for its own checks only. A project with no sidecar is
skipped, with a warning, rather than silently checking against values that cannot match anything.
The real values are then translated back to that run's surrogate ids before being written to
validation_links.csv/validation_labels.csv, so no author names, e-mails, messages, real commit
hashes or real paths are written (validation_summary.csv never had any identifiers in it).

Run from the project root:  python3 scripts/validate.py
"""
import ast
import csv
import glob
import json
import os
import random
import subprocess
import sys
from collections import Counter, defaultdict

SEED = 104                     # COMP0104
SAMPLE_PER_REPO = 20
RENAME_THRESHOLD = 50          # same -M value as the mining
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DATA = os.path.join(ROOT, "data")
REPOS = os.path.join(ROOT, "repo")

# pairs-file prefix -> (name used in the report, folder under repo/)
PROJECTS = {
    "pyiceberg": ("PyIceberg", "iceberg-python"),
    "airflow": ("Airflow", "airflow"),
    "superset": ("Superset", "superset"),
    "burr": ("Burr", "burr"),
    "libcloud": ("libcloud", "libcloud"),
}


def git(repo, *args):
    out = subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True)
    if out.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed: {out.stderr.strip()}")
    return out.stdout


def is_ancestor(repo, a, b):
    r = subprocess.run(["git", "-C", repo, "merge-base", "--is-ancestor", a, b], capture_output=True)
    if r.returncode not in (0, 1):
        raise RuntimeError(f"merge-base failed for {a} {b}")
    return r.returncode == 0


def load_pairs():
    """{repo name: [pair rows]} from every data/*_pairs.csv (Airflow and Superset have several files)."""
    pairs = defaultdict(list)
    for path in sorted(glob.glob(os.path.join(DATA, "*_pairs.csv"))):
        prefix = os.path.basename(path).split("_")[0]
        if prefix not in PROJECTS:
            continue
        with open(path, newline="") as f:
            pairs[prefix].extend(csv.DictReader(f))
    return pairs


def load_id_map(prefix):
    """Reverse map (surrogate id -> real value) from the local-only data/<prefix>_ids.json mine.py
    can write with --id-map-out. None if that sidecar is not present for this project."""
    path = os.path.join(DATA, f"{prefix}_ids.json")
    if not os.path.exists(path):
        return None
    with open(path) as f:
        ids = json.load(f)
    return {"paths": {v: k for k, v in ids["paths"].items()},
            "shas": {v: k for k, v in ids["shas"].items()}}


def deanonymise(row, id_map):
    """pairs.csv's test_sha/module_sha/*_path columns are this run's surrogate ids; translate them
    back to real values so the checks below can look the real repo up. The row returned here is
    used only to run those checks -- validation_links.csv/validation_labels.csv keep the original
    surrogate ids from `row`, never these real values."""
    row = dict(row)
    for col in ("test_path", "module_path", "test_first_path", "module_first_path"):
        row[col] = id_map["paths"].get(row.get(col), row.get(col))
    for col in ("test_sha", "module_sha"):
        row[col] = id_map["shas"].get(row.get(col), row.get(col))
    return row


# ---------------------------------------------------------------- 1. link check

def dotted_suffixes(module_path):
    """'a/src/x/y/z.py' -> {'z', 'y.z', 'x.y.z', ...}; a package's __init__.py stands for the package."""
    parts = module_path[:-3].split("/")
    if parts[-1] == "__init__":
        parts = parts[:-1]
    return {".".join(parts[i:]) for i in range(len(parts))}


def read_source(repo, path):
    try:
        with open(os.path.join(repo, path), encoding="utf-8", errors="replace") as f:
            return ast.parse(f.read())
    except (OSError, SyntaxError, ValueError):
        return None


def defined_names(tree):
    """Public top-level classes, functions and assigned constants of a module."""
    names = set()
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(node.name)
        elif isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            names.update(t.id for t in targets if isinstance(t, ast.Name))
    return {n for n in names if not n.startswith("_")}


def check_link(repo, row):
    test, module = read_source(repo, row["test_path"]), read_source(repo, row["module_path"])
    if test is None or module is None:
        return {"imports_module": "", "names_used": "", "verdict": "parse_error"}
    # a match must cover at least the last two parts (x.y.z matches y.z), so a bare 'utils' does not count
    suffixes = {s for s in dotted_suffixes(row["module_path"]) if "." in s} or dotted_suffixes(row["module_path"])
    imports, imported_names = False, set()
    for node in ast.walk(test):
        if isinstance(node, ast.Import):
            for a in node.names:
                if any(a.name == s or a.name.endswith("." + s) for s in suffixes):
                    imports = True
        elif isinstance(node, ast.ImportFrom) and node.module:
            base = node.module
            if any(base == s or base.endswith("." + s) for s in suffixes):
                imports = True                                   # from a.b.module import thing
                imported_names.update(a.name for a in node.names)
            for a in node.names:                                 # from a.b import module
                full = f"{base}.{a.name}"
                if any(full == s or full.endswith("." + s) for s in suffixes):
                    imports = True
    used = {n.id for n in ast.walk(test) if isinstance(n, ast.Name)}
    used |= {n.attr for n in ast.walk(test) if isinstance(n, ast.Attribute)}
    used |= imported_names
    names_used = len(defined_names(module) & used)
    verdict = "supported" if imports and names_used else "partial" if imports or names_used else "unsupported"
    return {"imports_module": "yes" if imports else "no", "names_used": names_used, "verdict": verdict}


# ---------------------------------------------------------------- 2. label check

def exists(repo, commit, path):
    return subprocess.run(["git", "-C", repo, "cat-file", "-e", f"{commit}:{path}"],
                          capture_output=True).returncode == 0


def birth_confirmed(repo, sha, first_path):
    """The recorded first commit really creates the file: it is present there but not in the parent."""
    if not sha or not first_path or not exists(repo, sha, first_path):
        return False
    parents = git(repo, "rev-list", "--parents", "-n", "1", sha).split()[1:]
    return not parents or not exists(repo, parents[0], first_path)


def order_of(repo, t, m):
    if not t or not m:
        return "missing"
    if t == m:
        return "same"
    if is_ancestor(repo, t, m):
        return "before"
    if is_ancestor(repo, m, t):
        return "after"
    return "unclear"


def check_label(repo, row):
    """Re-run the Git steps for one pair, one command at a time, and compare with the recorded label."""
    t, m = row["test_sha"], row["module_sha"]
    t_ok = birth_confirmed(repo, t, row["test_first_path"])
    m_ok = birth_confirmed(repo, m, row["module_first_path"])
    order = order_of(repo, t, m)
    return {"test_birth_confirmed": "yes" if t_ok else "no", "module_birth_confirmed": "yes" if m_ok else "no",
            "recheck_order": order,
            "label_agrees": "yes" if t_ok and m_ok and order == row["order"] else "no"}


# ---------------------------------------------------------------- main

def save(rows, name):
    if not rows:
        print(f"nothing to write for {name} (every project skipped, see warnings above)", file=sys.stderr)
        return
    path = os.path.join(DATA, name)
    with open(path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    print("wrote", os.path.relpath(path, ROOT))


def main():
    rng = random.Random(SEED)
    pairs = load_pairs()
    link_rows, label_rows = [], []
    for prefix, (name, folder) in PROJECTS.items():
        repo = os.path.join(REPOS, folder)
        rows = pairs[prefix]
        id_map = load_id_map(prefix)
        if rows and id_map is None:
            print(f"  {name}: skipping, no data/{prefix}_ids.json -- re-run mine.py with --id-map-out "
                  "to get real identifiers back for validation", file=sys.stderr)
            continue
        sample = rng.sample(rows, min(SAMPLE_PER_REPO, len(rows)))
        for r in sample:
            link_rows.append({"repo": name, "test_path": r["test_path"], "module_path": r["module_path"],
                              "link_rule": r["link_rule"], **check_link(repo, deanonymise(r, id_map))})
        # label sample: the same random pairs plus every 'before' pair (no duplicates)
        chosen = {(r["test_path"], r["module_path"]): ("random", r) for r in sample}
        for r in rows:
            if r["order"] == "before":
                key = (r["test_path"], r["module_path"])
                chosen[key] = ("random+before" if key in chosen else "before", r)
        for i, (why, r) in enumerate(chosen.values(), 1):
            print(f"\r{name}: label {i}/{len(chosen)}", end="", file=sys.stderr)
            label_rows.append({"repo": name, "sampled_as": why, "test_path": r["test_path"],
                               "module_path": r["module_path"], "order": r["order"],
                               "test_sha": r["test_sha"], "module_sha": r["module_sha"],
                               "moved_code_hint": r.get("module_lines_hint", ""),
                               **check_label(repo, deanonymise(r, id_map))})
        print(file=sys.stderr)
    save(link_rows, "validation_links.csv")
    save(label_rows, "validation_labels.csv")

    summary = []
    for name in [n for n, _ in PROJECTS.values()]:
        links = [r for r in link_rows if r["repo"] == name]
        labels = [r for r in label_rows if r["repo"] == name]
        rand = [r for r in labels if r["sampled_as"] != "before"]
        before = [r for r in labels if r["order"] == "before"]
        v = Counter(r["verdict"] for r in links)
        summary.append({"repo": name, "links_checked": len(links), "links_supported": v["supported"],
                        "links_partial": v["partial"], "links_unsupported": v["unsupported"],
                        "links_parse_error": v["parse_error"],
                        "labels_random_checked": len(rand),
                        "labels_random_agree": sum(r["label_agrees"] == "yes" for r in rand),
                        "before_checked": len(before),
                        "before_agree": sum(r["label_agrees"] == "yes" for r in before)})
    save(summary, "validation_summary.csv")
    for s in summary:
        print(s)


if __name__ == "__main__":
    main()
