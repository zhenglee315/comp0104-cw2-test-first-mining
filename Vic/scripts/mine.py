"""
mine.py - find when each Python test file was created compared with the module it tests (RQ1).

Group design -> mine.py:
  1 find the test folders (build files, own test tool, pytest settings, CI, scripts)  -> by hand: --src --tests --exclude
                                                                                         (and --pattern from pytest settings)
  2 list the test files                                     -> step 1
  3 match each test to ONE module (3.1 by name, 3.2 by code) -> step 2 (2a by name, 2b by code)
  4 first commit of each file                               -> steps 3-4
  5 compare the two first commits; 'same' -> inside the PR  -> steps 5-7

Built one step at a time. Steps done so far:
  Step 1  LIST   test files and module files that exist at HEAD (git ls-tree; works in normal and bare clones)
                 tests = files in the test folders named like --pattern (default = pytest's: test_*.py, *_test.py)
                 modules = all other .py files in the source folders
  Step 2  LINK   each test file -> ONE module, saved to --links-out (one row per test)
                 2a by name: same_name, test_init, name_as_path, drop_last_word (only if the test imports the module)
                 2b by code, for the tests 2a cannot link: Tree-sitter lists imports and calls -> remove helpers ->
                    candidates -> pytest coverage (optional) -> most similar name -> most called (optional) or unmatched
                 --same-package: a test links only to modules of its own package (monorepos: one Airflow provider)
  Step 3  BORN   commit where each linked file was first added, following renames (one git log -M pass)
                 saved to --history-out (one row per file: birth commit, dates, first name, rename chain)
  Step 4  DETAILS  each birth commit read with PyDriller (size, Python files, merge, keyword/PR hints
                 derived from the first message line; the line itself is never kept)
                 saved to --commits-out (one row per birth commit)
  Step 5  ORDER  each linked pair: same / before / after / unclear, by commit ancestry (git merge-base --is-ancestor)
                 saved to --pairs-out (one row per pair: both birth commits, author dates, renames, order)
  Step 6  FLAGS  per pair: gap_days, dates_agree, transplant (--copied-until), size of both birth commits,
                 moved-code hints for the manual check (keyword in message / lines lost in another file), per side
                 added as extra columns to --pairs-out
  Step 7  PR ORDER  (optional, --pr-order) for 'same' pairs outside copied history: fetch the GitHub copy of the
                 squashed PR (refs/pull/<N>/head) and order the two files inside the PR; pr_* columns in --pairs-out
                 (the step-5 'order' column is never changed)

Example (PyIceberg):
  python3 scripts/mine.py --repo repo/iceberg-python --src pyiceberg --tests tests \
      --exclude tests/integration tests/benchmark tests/notebooks

Needs: Tree-sitter for step 2 (python3 -m pip install tree-sitter tree-sitter-python), PyDriller for step 4.
Reads only the repo's history and file contents. Collects no author names or emails. Commit messages are
read only to derive a move-keyword flag and a PR number at step 4; the raw message text is never stored,
written to a CSV, or printed. Timestamps are kept at day precision in outputs; only the day-gap used to
derive gap_days/dates_agree is computed from full commit timestamps, which are not themselves exported.

Every CSV written out replaces real commit hashes, file paths and PR numbers with per-run surrogate ids
(F0001.../C0001.../PR0001...), each assigned the first time its real value is seen so that rows can still
be joined within this run's own files. The real values are still used internally, e.g. for the git
ancestry checks and the GitHub PR fetches; they are simply never written to a CSV. This anonymising is
scoped to the exported files, not the console log, which stays in real git terms for manual review while
the repo is cloned locally. --id-map-out writes this run's id -> real value mapping to a separate JSON
file, so validate.py can translate the committed CSVs back to real git terms to re-run its own checks;
that file is the one place the real values are written down, so it must never be committed or submitted.
"""

import argparse
import csv
import difflib
import fnmatch
import json
import re
import subprocess
from collections import Counter


# ---------------------------------------------------------------------------
# Helper: run a git command inside the repo and return its output as text
# ---------------------------------------------------------------------------
def git(repo, *args):
    # "git -C <repo> ..." = run git as if we were inside that folder
    result = subprocess.run(["git", "-C", repo, *args],
                            capture_output=True, text=True, check=True)
    return result.stdout


# ---------------------------------------------------------------------------
# Step 1: list test files and module files at HEAD
# ---------------------------------------------------------------------------
def is_test_name(path, patterns):
    """True if the file name (last part of the path) matches one of the test patterns."""
    filename = path.split("/")[-1]
    return any(fnmatch.fnmatch(filename, p) for p in patterns)


def is_excluded(path, exclude_dirs):
    """True if the path is inside one of the excluded folders."""
    return any(path == d or path.startswith(d.rstrip("/") + "/") for d in exclude_dirs)


def list_files(repo, src_dirs, test_dirs, patterns, exclude_dirs):
    """
    Return (tests, modules): two sorted lists of paths that exist at HEAD.
      tests   = .py files under the test folders whose name matches a test pattern,
                minus excluded folders
      modules = the other .py files under the source folders, minus excluded folders
                (a test that sits next to the code, as in Beam, is a test, not a module;
                 a source file that only LOOKS like a test, e.g. Airflow's models/connection_test.py, stays a module)
    """
    # git ls-tree -r --name-only HEAD = every file in the HEAD commit's snapshot.
    # (Not git ls-files: that reads the checked-out folder's index, which a bare clone such as
    #  data/<project>/upstream.git does not have -> it would silently list 0 files.)
    tests = []
    for path in git(repo, "ls-tree", "-r", "--name-only", "HEAD", "--", *test_dirs).splitlines():
        if path.endswith(".py") and is_test_name(path, patterns) and not is_excluded(path, exclude_dirs):
            tests.append(path)

    test_set = set(tests)
    # a test folder INSIDE a source folder (libcloud: libcloud/test in libcloud) holds test helpers, not modules;
    # a test folder that is also a source folder (Beam: tests next to the code) keeps its modules
    helper_dirs = [t for t in test_dirs if not any(is_excluded(s, [t]) for s in src_dirs)]
    modules = []
    for path in git(repo, "ls-tree", "-r", "--name-only", "HEAD", "--", *src_dirs).splitlines():
        if (path.endswith(".py") and path not in test_set and not is_excluded(path, exclude_dirs)
                and not is_excluded(path, helper_dirs)):
            modules.append(path)

    return sorted(tests), sorted(modules)


# ---------------------------------------------------------------------------
# Step 2: link each test file to ONE module (several tests may share a module; a test never gets two)
#
#   2a  by file NAMES. Rules, tried in this order (the first that finds something wins):
#   same_name       test_X.py / X_test.py -> X.py (a file) or X/__init__.py (a package = folder X)
#                   several found -> keep the one in the same sub-folder (tests/table <-> pyiceberg/table)
#   test_init       test_init.py -> __init__.py of the sub-folder the test sits in
#   name_as_path    read "_" as a folder step: test_rest_auth -> rest/auth.py
#                   (split test files named after folder + file)
#   drop_last_word  nothing found -> drop the last "_word" and do the same_name lookup again
#                   test_glue_profile -> glue_profile? no -> glue? yes (catalog/glue.py)
#                   kept ONLY IF the test imports that module (a shorter name is a weaker hint)
#   A rule that finds several modules and cannot choose stops 2a for that test (no later rule is tried).
#
#   2b  by reading the CODE, only for the tests 2a could not link (see "Step 2b" below)
#
#   Result per test: link_status    = linked / unmatched / ambiguous (several modules fit, 2b could not choose)
#                    link_rule      = same_name / test_init / name_as_path / drop_last_word   (2a)
#                                     pytest_coverage / similar_name / most_called             (2b)
#                    module_kind    = file (X.py) / package (X/__init__.py)
#                    imports_module = does the test import its linked module? (for the manual check)
#                    candidates     = 2b only: the modules it chose from (calls, name similarity, lines run)
#                    link_note      = why 2a could not link the test (and why 2b could not either)
# ---------------------------------------------------------------------------
def strip_test_name(path, patterns):
    """'tests/table/test_inspect.py' -> 'inspect'  (works for 'test_*.py' and '*_test.py' patterns)."""
    filename = path.split("/")[-1]
    for p in patterns:
        before, after = p.split("*")          # 'test_*.py' -> ('test_', '.py')
        if filename.startswith(before) and filename.endswith(after):
            return filename[len(before):len(filename) - len(after)]
    return None


def relative_folder(path, roots):
    """Folder of the file, relative to its root: ('tests/table/test_x.py', ['tests']) -> 'table'."""
    folder = "/".join(path.split("/")[:-1])
    for root in roots:
        root = root.rstrip("/")
        if folder == root:
            return ""
        if folder.startswith(root + "/"):
            return folder[len(root) + 1:]
    return folder


def index_modules(modules, src_dirs):
    """
    Map each module NAME to its paths and the sub-folder(s) where its test would sit:
      pyiceberg/table/inspect.py         -> name 'inspect', places {'table'}
      pyiceberg/io/__init__.py           -> name 'io',      places {'', 'io'}   (a package: its test can sit
                                                                               next to it or inside its folder)
    """
    index = {}
    for m in modules:
        parts = m.split("/")
        if parts[-1] == "__init__.py":
            name = parts[-2]                                   # package name = folder name
            parent = relative_folder("/".join(parts[:-1]), src_dirs)
            places = {parent, "/".join(p for p in [parent, name] if p)}
        else:
            name = parts[-1][:-3]                              # drop ".py"
            places = {relative_folder(m, src_dirs)}
        index.setdefault(name, []).append((m, places))
    return index


def find_by_name(name, test_place, index):
    """Look up one name. Returns (status, module): linked / ambiguous / unmatched."""
    candidates = index.get(name, [])
    if len(candidates) == 1:
        return "linked", candidates[0][0]
    if len(candidates) > 1:
        same_place = [m for m, places in candidates if test_place in places]
        if len(same_place) == 1:
            return "linked", same_place[0]
        return "ambiguous", None
    return "unmatched", None


def find_as_path(name, test_place, modules, src_dirs):
    """
    Read '_' as a folder step. 'rest_auth' -> look for a module ending in 'rest/auth.py' (or 'rest/auth/__init__.py').
    Longer names try every split: 'a_b_c' -> 'a/b_c', 'a_b/c'. Returns (status, module) like find_by_name.
    """
    words = name.split("_")
    endings = []
    for i in range(1, len(words)):
        folder, file = "/".join(words[:i]), "_".join(words[i:])
        endings += [f"/{folder}/{file}.py", f"/{folder}/{file}/__init__.py"]
    candidates = sorted({m for m in modules if any(m.endswith(e) for e in endings)})
    if len(candidates) == 1:
        return "linked", candidates[0]
    if len(candidates) > 1:
        # several: keep the one under the test's own sub-folder (tests/catalog -> pyiceberg/catalog/...)
        same_place = [m for m in candidates
                      if any(m.startswith("/".join(p for p in [src.rstrip("/"), test_place] if p) + "/") for src in src_dirs)]
        if len(same_place) == 1:
            return "linked", same_place[0]
        return "ambiguous", None
    return "unmatched", None


def link_by_name(test, patterns, test_dirs, src_dirs, modules, index, imported):
    """Step 2a for one test: same_name -> test_init -> name_as_path -> drop_last_word.
    imported = the module files the test imports (from step 2b's reading), used by drop_last_word.
    Returns a dict for the CSV row; when not linked, link_note says why."""
    name = strip_test_name(test, patterns)
    place = relative_folder(test, test_dirs)

    def linked(module, rule):
        return {"module_path": module, "link_status": "linked", "link_rule": rule}

    def several(rule, what):
        return {"module_path": None, "link_status": "ambiguous", "link_rule": None,
                "link_note": f"{rule}: several modules fit '{what}'"}

    # rule same_name
    status, module = find_by_name(name, place, index)
    if status == "linked":
        return linked(module, "same_name")
    if status == "ambiguous":
        return several("same_name", name)

    # rule test_init: test_init.py -> __init__.py of the same sub-folder
    if name == "init":
        for src in src_dirs:
            candidate = "/".join(p for p in [src.rstrip("/"), place, "__init__.py"] if p)
            if candidate in modules:
                return linked(candidate, "test_init")

    # rule name_as_path: 'rest_auth' -> rest/auth.py
    if "_" in name:
        status, module = find_as_path(name, place, modules, src_dirs)
        if status == "linked":
            return linked(module, "name_as_path")
        if status == "ambiguous":
            return several("name_as_path", name)

    # rule drop_last_word: drop the last "_word" until a module name matches,
    # then keep the link only if the test imports that module
    shorter = name
    while "_" in shorter:
        shorter = shorter.rsplit("_", 1)[0]                    # 'glue_profile' -> 'glue'
        status, module = find_by_name(shorter, place, index)
        if status == "linked" and module in imported:
            return linked(module, "drop_last_word")
        if status == "linked":
            return {"module_path": None, "link_status": "unmatched", "link_rule": None,
                    "link_note": f"drop_last_word: found {module}, but the test does not import it"}
        if status == "ambiguous":
            return several("drop_last_word", shorter)

    return {"module_path": None, "link_status": "unmatched", "link_rule": None, "link_note": "no name rule fits"}


# ---------------------------------------------------------------------------
# Step 2b: link by reading the CODE (only for the tests step 2a could not link)
#
#   1. Tree-sitter reads the test file: which of OUR module files it imports, and how often it calls into each
#   2. remove helpers = modules imported by more than --helper-share of ALL test files (e.g. types.py):
#      they are imported almost everywhere, so they do not tell which module this test is for
#   3. the modules left are the candidates. Choose one, in this order:
#        pytest_coverage  (only with --coverage) the candidate whose lines this test file runs most
#        similar_name     the candidate whose name is most like the test's name, if alike enough
#                         (difflib ratio >= --name-cutoff; 'upsert' vs 'upsert_util' = 0.71)
#        most_called      (only with --fallback most_called) the candidate the test calls most
#      none -> not linked; the candidates are still saved for the manual check
# ---------------------------------------------------------------------------
PARSER = None


def parse_python(source):
    """Tree-sitter syntax tree of one Python file (source as bytes)."""
    global PARSER
    if PARSER is None:                                    # set up once
        try:
            import tree_sitter_python
            from tree_sitter import Language, Parser
        except ImportError:
            raise SystemExit("Step 2 needs Tree-sitter: python3 -m pip install tree-sitter tree-sitter-python")
        PARSER = Parser(Language(tree_sitter_python.language()))
    return PARSER.parse(source)


def read_code(source):
    """
    Walk the syntax tree of one Python file. Returns (imports, calls, has_error).
      imports: one (module, name, local, dots) per imported name
                 import a.b.c            -> ('a.b.c', None, 'a.b.c', 0)    later used as a.b.c.f()
                 import a.b.c as x       -> ('a.b.c', None, 'x', 0)
                 from a.b import c as d  -> ('a.b', 'c', 'd', 0)
                 from a.b import *       -> ('a.b', '*', None, 0)
                 from ..m import c       -> ('m', 'c', 'c', 2)             relative import, 2 dots
      calls:   what each call calls, as a dotted name: 'Schema', 'upsert_util.get_rows_to_update'
      has_error: Tree-sitter met code it could not read (it still reads the rest)
    """
    tree = parse_python(source)

    def text(node):                                       # the source code of one tree node, without spaces
        return "".join(source[node.start_byte:node.end_byte].decode("utf-8", "replace").split())

    def called(node):                                     # 'a.b.f' for a.b.f(...); None for e.g. x[0].f(...)
        parts = []
        while node.type == "attribute":
            parts.append(text(node.child_by_field_name("attribute")))
            node = node.child_by_field_name("object")
        return ".".join([text(node)] + parts[::-1]) if node.type == "identifier" else None

    imports, calls = [], []
    stack = [tree.root_node]
    while stack:
        node = stack.pop()
        if node.type == "import_statement":                         # import a.b.c [as x], d
            for item in node.children_by_field_name("name"):
                if item.type == "aliased_import":
                    imports.append((text(item.child_by_field_name("name")), None,
                                    text(item.child_by_field_name("alias")), 0))
                else:
                    imports.append((text(item), None, text(item), 0))
            continue
        if node.type == "import_from_statement":                    # from a.b import c [as d], e
            module = text(node.child_by_field_name("module_name"))  # 'a.b', or '..m' for a relative import
            dots = len(module) - len(module.lstrip("."))
            module = module.lstrip(".")
            for item in node.children_by_field_name("name"):
                if item.type == "aliased_import":
                    imports.append((module, text(item.child_by_field_name("name")),
                                    text(item.child_by_field_name("alias")), dots))
                else:
                    imports.append((module, text(item), text(item), dots))
            if any(child.type == "wildcard_import" for child in node.children):
                imports.append((module, "*", None, dots))
            continue
        if node.type == "call":
            name = called(node.child_by_field_name("function"))
            if name:
                calls.append(name)
        stack.extend(node.children)
    return imports, calls, tree.root_node.has_error


def import_name(path, init_files):
    """
    The name Python imports a file by (Python finds modules by folder):
      pyiceberg/table/upsert_util.py           -> pyiceberg.table.upsert_util
      pyiceberg/table/__init__.py              -> pyiceberg.table   (a package)
      airflow-core/src/airflow/models/dag.py   -> airflow.models.dag   (src layout: the name starts after 'src/')
    Without a 'src' folder the name starts at the highest folder that still has an __init__.py.
    """
    folders = path.split("/")[:-1]
    parts = path[:-3].split("/")                                    # drop '.py'
    if parts[-1] == "__init__":
        parts = parts[:-1]
    if "src" in folders:
        start = folders.index("src") + 1
    else:
        start = len(folders)
        while start > 0 and "/".join(folders[:start]) + "/__init__.py" in init_files:
            start -= 1
    return ".".join(parts[start:])


def resolve_imports(test, imports, by_name, init_files):
    """
    Turn one test's import statements into our module files.
    Returns (imported, names): imported = set of module files;
                               names = {name as used in the test's code: module file}, for counting calls.
    Imports of anything that is not one of our modules (pytest, pyarrow, test helpers) are skipped.
    """
    package = import_name(test, init_files).split(".")[:-1]       # the test's own package, for relative imports
    imported, names = set(), {}
    for module, name, local, dots in imports:
        if dots:                                                    # from ..m import c: go up (dots - 1) packages
            if dots - 1 > len(package):
                continue
            module = ".".join(package[:len(package) - dots + 1] + ([module] if module else []))
        if name is None or name == "*":                             # import a.b [as x] / from a.b import *
            path = by_name.get(module)
        else:                                                       # from a.b import c: c is a module, or a name in a.b
            path = by_name.get(f"{module}.{name}" if module else name) or by_name.get(module)
        if path:
            imported.add(path)
            if local:
                names[local] = path
    return imported, names


def count_calls(calls, names):
    """Calls per module file: 'upsert_util.get_rows_to_update' counts for the file 'upsert_util' was imported from.
    Longest known name first: 'a.b.c.f' -> 'a.b.c.f', 'a.b.c', 'a.b', 'a'."""
    counts = Counter()
    for call in calls:
        parts = call.split(".")
        for i in range(len(parts), 0, -1):
            path = names.get(".".join(parts[:i]))
            if path:
                counts[path] += 1
                break
    return counts


def read_tests(repo, tests, modules):
    """
    Read every test file at HEAD with Tree-sitter.
    Returns (facts, errors): facts[test] = {"imports": set of our module files, "calls": Counter per module file};
                             errors = test files with code Tree-sitter could not read.
    """
    init_files = {p for p in git(repo, "ls-tree", "-r", "--name-only", "HEAD").splitlines()
                  if p.split("/")[-1] == "__init__.py"}
    by_name = {}                                                    # 'pyiceberg.table' -> 'pyiceberg/table/__init__.py'
    for m in modules:
        by_name.setdefault(import_name(m, init_files), m)
    facts, errors = {}, []
    for t in tests:
        source = subprocess.run(["git", "-C", repo, "show", f"HEAD:{t}"], capture_output=True, check=True).stdout
        imports, calls, has_error = read_code(source)
        imported, names = resolve_imports(t, imports, by_name, init_files)
        facts[t] = {"imports": imported, "calls": count_calls(calls, names)}
        if has_error:
            errors.append(t)
    return facts, errors


def find_helpers(facts, share):
    """Modules imported by more than `share` of all test files. Returns {module file: number of test files}."""
    imported_by = Counter(m for f in facts.values() for m in f["imports"])
    return {m: n for m, n in imported_by.most_common() if n > share * len(facts)}


# Step 2b, optional (--coverage): which module files each test file RUNS, measured with pytest + coverage.
#   Made by running the project's own unit tests ONCE, with one coverage "context" per test
#   (needs the project's test environment, run inside the repo folder):
#     COVERAGE_FILE=<tmp>/.coverage python3 -m pytest <test folders> -p no:cacheprovider --cov=<src> --cov-context=test
#     COVERAGE_FILE=<tmp>/.coverage python3 -m coverage json --show-contexts -o <file.json>
#   The JSON lists, for every line of every source file, the tests that ran it: 'tests/x/test_y.py::test_z|run'.
def match_path(path, known):
    """Our path for a path written by another tool (absolute, or relative to a sub-folder). None if not 1 match."""
    path = path.replace("\\", "/")
    hits = [k for k in known if k == path or path.endswith("/" + k) or k.endswith("/" + path)]
    return hits[0] if len(hits) == 1 else None


def read_coverage(path, tests, modules):
    """{test file: {module file: number of its lines run by that test file}} from a coverage JSON report."""
    with open(path) as f:
        report = json.load(f)
    if not any("contexts" in info for info in report["files"].values()):
        raise SystemExit(f"{path} has no per-test contexts: use pytest --cov-context=test and coverage json --show-contexts")
    test_of, module_of, lines = {}, {}, {}
    for file, info in report["files"].items():
        if file not in module_of:
            module_of[file] = match_path(file, modules)
        module = module_of[file]
        if not module:
            continue
        for line, contexts in info.get("contexts", {}).items():
            for context in contexts:
                node_id, _, phase = context.rpartition("|")         # 'tests/x/test_y.py::test_z', 'run'
                if phase != "run":                                  # skip setup / teardown (fixtures)
                    continue
                test_file = node_id.split("::")[0]
                if test_file not in test_of:
                    test_of[test_file] = match_path(test_file, tests)
                test = test_of[test_file]
                if test:
                    lines.setdefault(test, {}).setdefault(module, set()).add(line)
    return {t: {m: len(ls) for m, ls in per_module.items()} for t, per_module in lines.items()}


def name_similarity(test_name, module_path):
    """How alike two names are, 0..1 (difflib ratio): test 'upsert' vs module 'upsert_util' -> 0.71.
    The module's name is the file name, or the folder name for a package (__init__.py)."""
    parts = module_path.split("/")
    module_name = parts[-2] if parts[-1] == "__init__.py" else parts[-1][:-3]
    return round(difflib.SequenceMatcher(None, test_name, module_name).ratio(), 2)


def link_by_code(test, name, facts, helpers, coverage, name_cutoff, fallback):
    """Step 2b for one test. Returns {module_path, link_rule, candidates, note}; module_path None = not linked."""
    calls = facts["calls"]
    candidates = sorted(m for m in facts["imports"] if m not in helpers)
    if not candidates:
        n = len(facts["imports"])
        note = (f"no candidate: the {n} imported modules are all helpers" if n
                else "no candidate: imports none of the modules it can link to")
        return {"module_path": None, "link_rule": None, "candidates": "", "note": note}

    run = (coverage or {}).get(test, {})                            # lines run per module, from pytest
    similar = {m: name_similarity(name, m) for m in candidates}
    shown = "; ".join(f"{m} (calls {calls[m]}, name {similar[m]}"
                      + (f", lines run {run.get(m, 0)})" if coverage is not None else ")")
                      for m in sorted(candidates, key=lambda m: -calls[m]))

    def linked(module, rule):
        return {"module_path": module, "link_rule": rule, "candidates": shown, "note": ""}

    if run and max(run.get(m, 0) for m in candidates) > 0:          # 1. pytest: the candidate it runs most
        return linked(max(candidates, key=lambda m: run.get(m, 0)), "pytest_coverage")
    best = max(candidates, key=lambda m: (similar[m], calls[m]))    # 2. most similar name (tie: more calls)
    if similar[best] >= name_cutoff:
        return linked(best, "similar_name")
    most = max(candidates, key=lambda m: calls[m])                  # 3. most called (ties: first by path)
    if fallback == "most_called" and calls[most] > 0:
        return linked(most, "most_called")
    return {"module_path": None, "link_rule": None, "candidates": shown,
            "note": f"no similar name (best {best} {similar[best]}); most called {most} ({calls[most]} calls)"}


def package_of(path):
    """
    The package a file belongs to in a monorepo = the folders above its first 'src' or 'tests' folder:
      providers/amazon/src/airflow/providers/amazon/aws/hooks/s3.py  -> providers/amazon
      providers/amazon/tests/unit/amazon/aws/hooks/test_s3.py        -> providers/amazon
    '' when there is no such folder (one-package repos such as PyIceberg: pyiceberg/..., tests/...).
    """
    parts = path.split("/")
    for i, part in enumerate(parts[:-1]):
        if part in ("src", "tests"):
            return "/".join(parts[:i])
    return ""


def link_all(tests, modules, patterns, test_dirs, src_dirs, facts, helpers, coverage, name_cutoff, fallback,
             same_package=False):
    """Step 2 for every test: 2a by name, then 2b by code for the tests 2a could not link. One dict per test.
    same_package: a test may only link to modules of its own package (e.g. one Airflow provider)."""
    scopes = {}                                                     # package -> (name index, module set)

    def scope(test):
        key = package_of(test) if same_package else None
        if key not in scopes:
            allowed = [m for m in modules if not same_package or package_of(m) == key]
            scopes[key] = (index_modules(allowed, src_dirs), set(allowed))
        return scopes[key]

    rows = []
    for t in tests:
        index, module_set = scope(t)
        imported = facts[t]["imports"]
        row = {"test_path": t}
        row.update(link_by_name(t, patterns, test_dirs, src_dirs, module_set, index, imported))
        if row["link_status"] != "linked":
            own = {"imports": imported & module_set, "calls": facts[t]["calls"]}
            found = link_by_code(t, strip_test_name(t, patterns), own, helpers, coverage, name_cutoff, fallback)
            row["candidates"] = found["candidates"]
            if found["module_path"]:
                row.update(module_path=found["module_path"], link_status="linked", link_rule=found["link_rule"])
            else:
                row["link_note"] += "; " + found["note"]            # status stays unmatched / ambiguous
        m = row["module_path"]
        row["module_kind"] = None if m is None else ("package" if m.endswith("/__init__.py") else "file")
        row["imports_module"] = None if m is None else (m in imported)
        rows.append(row)
    return rows


# ---------------------------------------------------------------------------
# Step 3: find the commit where each file was BORN (first added), following renames
#
#   Git stores snapshots, not renames. "git log -M" compares each commit with its parent and reports
#     A  path           file added
#     R058 old new      file renamed/moved (58% of the content kept; counted as a rename if >= the threshold)
#     D  path           file deleted
#   We read the WHOLE history once, oldest commit first, and keep a notebook:
#     current name -> {birth commit, first name, all names so far, ...}
#   A  -> new entry (born here)
#   R  -> move the entry from the old name to the new name (birth commit stays the same)
#   D  -> put the entry aside; if the same path is added again later we keep the EARLIEST birth and flag it
# ---------------------------------------------------------------------------
def first_adds(repo, rename_threshold):
    """Return {path at HEAD: info} for every file, with info = birth commit, dates, first name, rename chain."""
    log = git(repo, "log", "--reverse", f"-M{rename_threshold}%", "--name-status",
              "--format=@%H|%as|%cs")
    current, deleted = {}, {}
    sha = author_date = commit_date = None
    for line in log.splitlines():
        if line.startswith("@"):                                   # a new commit starts
            sha, author_date, commit_date = line[1:].split("|")
            continue
        if not line.strip():
            continue
        parts = line.split("\t")
        status = parts[0]
        if status == "A":
            path = parts[1]
            if path in deleted:                                    # added again after a delete
                info = deleted.pop(path)
                info["readded"] = True
            else:
                info = {"first_add_sha": sha, "first_add_author_date": author_date,
                        "first_add_commit_date": commit_date, "first_path": path,
                        "names": [path], "renames": 0, "readded": False}
            current[path] = info
        elif status.startswith("R"):
            old, new = parts[1], parts[2]
            info = current.pop(old, None)
            if info is None:                                       # should not happen; treat as born here
                info = {"first_add_sha": sha, "first_add_author_date": author_date,
                        "first_add_commit_date": commit_date, "first_path": old,
                        "names": [old], "renames": 0, "readded": False}
            info = dict(info, names=info["names"] + [new], renames=info["renames"] + 1)
            current[new] = info
        elif status == "D":
            path = parts[1]
            if path in current:
                deleted[path] = current.pop(path)
    return current


def history_rows(rows, births):
    """One row per linked file (test or module) with its birth commit and rename chain, for the step-3 CSV."""
    out, seen = [], set()
    for r in rows:
        if r["link_status"] != "linked":
            continue
        for role, path in (("test", r["test_path"]), ("module", r["module_path"])):
            if path in seen:
                continue
            seen.add(path)
            b = births.get(path, {})
            out.append({"path": path, "role": role,
                        "first_add_sha": b.get("first_add_sha"),
                        "first_add_author_date": b.get("first_add_author_date"),
                        "first_add_commit_date": b.get("first_add_commit_date"),
                        "first_path": b.get("first_path"),
                        "renames": b.get("renames"),
                        "rename_chain": " -> ".join(b.get("names", [])),
                        "readded": b.get("readded")})
    return out


# ---------------------------------------------------------------------------
# Step 4: details of each BIRTH commit, read with PyDriller
#
#   Step 3 tells us WHERE each file was born. Step 4 looks inside that commit to see WHAT KIND of commit it was:
#   how big (files / lines), how many Python files, merge or not.
#   Several files share one birth commit, so we read each birth commit only once.
#   The first line of the message is read ONLY to derive two flags on the spot (a move-keyword hit, and a
#   PR number from a trailing "(#N)"). The message text itself is discarded immediately afterwards: it is
#   never stored on the returned row, never written to a CSV, and never printed. Author name / email are
#   never read into the output. author_date / commit_date keep full precision here only so that step 6 can
#   derive a day-level gap_days/dates_agree; they are not themselves written to --commits-out.
# ---------------------------------------------------------------------------
def commit_details(repo, hist):
    """One row per birth commit: dates, size, merge, message-derived flags, and which files were born there."""
    from pydriller import Repository          # imported here so steps 1-3 also run without PyDriller
    from datetime import timezone              # dates saved in UTC: comparable, and no author time zone kept

    born = {}                                  # sha -> {"tests": n, "modules": n}
    for h in hist:
        if h["first_add_sha"]:
            b = born.setdefault(h["first_add_sha"], {"tests": 0, "modules": 0})
            b["tests" if h["role"] == "test" else "modules"] += 1

    out = []
    for c in Repository(repo, only_commits=list(born)).traverse_commits():
        changes = [{"type": f.change_type.name, "path": f.new_path or f.old_path, "old_path": f.old_path,
                    "added": f.added_lines, "deleted": f.deleted_lines} for f in c.modified_files]
        py_files = sum(1 for f in changes if (f["path"] or "").endswith(".py"))
        subject = c.msg.splitlines()[0] if c.msg else ""     # read transiently; never stored below
        pr_found = PR_NUMBER.search(subject)
        out.append({"sha": c.hash,
                    "author_date": c.author_date.astimezone(timezone.utc).isoformat(),
                    "commit_date": c.committer_date.astimezone(timezone.utc).isoformat(),
                    "files_changed": c.files,
                    "py_files_changed": py_files,
                    "lines_added": c.insertions,
                    "lines_deleted": c.deletions,
                    "merge": c.merge,
                    "parents": len(c.parents),
                    "keyword_hint": bool(MOVE_WORDS.search(subject)),
                    "pr_number_in_message": pr_found and pr_found.group(1),
                    "tests_born": born[c.hash]["tests"],
                    "modules_born": born[c.hash]["modules"],
                    "_changes": changes})           # per-file changes, used by step 6 hints (not saved to CSV)
    out.sort(key=lambda r: r["commit_date"])
    return out


# ---------------------------------------------------------------------------
# Step 5: CLASSIFY each pair by commit ancestry (not by dates)
#
#   For each linked pair take the two birth commits from step 3:
#     same hash                              -> same    (test and module born in one commit)
#     test commit is an ancestor of module   -> before  (test born first)
#     module commit is an ancestor of test   -> after   (module born first)
#     neither                                -> unclear (born on parallel branches; needs merges, so never in PyIceberg)
#   "A is an ancestor of B" = walking B's parent links back from B reaches A (git merge-base --is-ancestor A B).
# ---------------------------------------------------------------------------
def is_ancestor(repo, a, b):
    """True if commit a is in the history of commit b (exit code 0 = yes, 1 = no)."""
    result = subprocess.run(["git", "-C", repo, "merge-base", "--is-ancestor", a, b], capture_output=True)
    if result.returncode not in (0, 1):
        raise RuntimeError(f"git merge-base failed for {a} {b}: {result.stderr.decode()}")
    return result.returncode == 0


def classify_pairs(repo, rows, births):
    """One row per linked pair: both birth commits, their author dates, rename counts and the order label."""
    out = []
    for r in rows:
        if r["link_status"] != "linked":
            continue
        t, m = births.get(r["test_path"]), births.get(r["module_path"])
        if not t or not m:
            order = "missing"                  # a file without a birth commit (should not happen)
        elif t["first_add_sha"] == m["first_add_sha"]:
            order = "same"
        elif is_ancestor(repo, t["first_add_sha"], m["first_add_sha"]):
            order = "before"
        elif is_ancestor(repo, m["first_add_sha"], t["first_add_sha"]):
            order = "after"
        else:
            order = "unclear"
        out.append({"test_path": r["test_path"], "module_path": r["module_path"],
                     "link_rule": r["link_rule"], "module_kind": r["module_kind"],
                     "test_sha": t and t["first_add_sha"], "module_sha": m and m["first_add_sha"],
                     "test_author_date": t and t["first_add_author_date"],
                     "module_author_date": m and m["first_add_author_date"],
                     "test_renames": t and t["renames"], "module_renames": m and m["renames"],
                     "test_first_path": t and t["first_path"], "module_first_path": m and m["first_path"],
                     "order": order})
    return out


# ---------------------------------------------------------------------------
# Step 6: FLAGS - extra facts per pair that help to interpret the order label (they never change it)
#
#   gap_days       test birth minus module birth, in days, from full author timestamps (UTC, step 4).
#                  > 0 = test written later; 0 = same commit. Author date = when the change was written,
#                  which survives copying (the commit date of copied history is the copy day).
#   dates_agree    do the author dates give the same order as the ancestry label?  yes / no / tie
#                  (the brief: ancestry and timestamps do not necessarily give the same order)
#   transplant     is either birth commit in the copied history? = the commit is --copied-until or older
#                  (ancestry check). Empty when --copied-until is not given (repos without copied history).
#   test_commit_files / module_commit_files   size of each birth commit (files changed, step 4)
# ---------------------------------------------------------------------------
MOVE_WORDS = re.compile(r"\b(move|moving|split|extract|refactor|break(s|ing)? down|rename|consolidat)", re.IGNORECASE)


def moved_lines_from(changes, born_path, roots, min_share=0.3, min_lines=10):
    """Other .py files under roots that LOST many lines in the commit where born_path was added.

    'Many' = at least min_share of the new file's added lines, and at least min_lines.
    A sign that code (or tests) was moved into the new file rather than written new.
    Returns e.g. "tests/catalog/test_base.py -577; tests/catalog/test_sql.py -1505" (empty if none).
    """
    added = next((c["added"] for c in changes if c["type"] == "ADD" and c["path"] == born_path), 0)
    need = max(min_lines, min_share * added)
    donors = [c for c in changes
              if c["path"] != born_path and c["type"] in ("MODIFY", "DELETE", "RENAME")
              and (c["old_path"] or c["path"] or "").endswith(".py")
              and any((c["old_path"] or c["path"]).startswith(r.rstrip("/") + "/") for r in roots)
              and c["deleted"] >= need]
    return "; ".join(f"{c['old_path'] or c['path']} -{c['deleted']}" for c in donors)


def add_flags(repo, pairs, commits, copied_until, src_dirs=(), test_dirs=()):
    """Add gap_days, dates_agree, transplant and commit sizes to each pair (in place)."""
    from datetime import datetime
    info = {c["sha"]: c for c in commits}
    copied = {}                                             # sha -> True/False, each commit checked once

    def is_copied(sha):
        if sha not in copied:
            copied[sha] = is_ancestor(repo, sha, copied_until)
        return copied[sha]

    for p in pairs:
        t, m = info.get(p["test_sha"]), info.get(p["module_sha"])
        if not t or not m:
            continue
        t_time = datetime.fromisoformat(t["author_date"])
        m_time = datetime.fromisoformat(m["author_date"])
        p["gap_days"] = round((t_time - m_time).total_seconds() / 86400, 2)
        if p["order"] == "same":
            p["dates_agree"] = "yes"                        # one commit = one date
        elif t_time == m_time:
            p["dates_agree"] = "tie"
        else:
            dates_say = "before" if t_time < m_time else "after"
            p["dates_agree"] = "yes" if dates_say == p["order"] else "no"
        p["transplant"] = (is_copied(p["test_sha"]) or is_copied(p["module_sha"])) if copied_until else None
        p["test_commit_files"] = t["files_changed"]
        p["module_commit_files"] = m["files_changed"]
        # hints for the manual check (they never change the order label); keyword_hint was derived from the
        # commit message at step 4 and the message itself was discarded there, so it is never read here.
        p["module_keyword_hint"] = m["keyword_hint"]
        p["module_lines_from"] = moved_lines_from(m["_changes"], p["module_first_path"], src_dirs)
        p["module_lines_hint"] = bool(p["module_lines_from"])
        p["test_keyword_hint"] = t["keyword_hint"]
        p["test_lines_from"] = moved_lines_from(t["_changes"], p["test_first_path"], test_dirs)
        p["test_lines_hint"] = bool(p["test_lines_from"])
    return pairs


# ---------------------------------------------------------------------------
# Step 7 (optional, --pr-order): look INSIDE the pull request of each 'same' pair
#
#   Squash merge turns all commits of a PR into ONE commit on main, so step 5 can only say 'same'.
#   GitHub keeps a copy of each PR's own commits in the same repo as refs/pull/<N>/head.
#     1. PR number = the "(#N)" at the end of the birth commit's message (GitHub adds it on squash merge);
#        this was already extracted at step 4, which read the message only transiently and never kept it
#     2. fetch refs/pull/<N>/head into our clone as refs/pr/<N>   (main and HEAD do not move)
#     3. the PR's own commits = on refs/pr/<N> but not on main before the squash  (refs/pr/<N> ^<squash>^)
#     4. walk them oldest first, like step 3: first commit that ADDS the test file / the module file
#     5. compare the two by ancestry, like step 5
#   pr_order:  before / same / after  (inside the PR; same meaning as 'order')
#              a PR with only 1 commit (squashed by the developer before pushing) gives 'same'; pr_commits = 1 shows it
#              no_pr       no "(#N)" in the message (pushed straight to main)
#              no_ref      the PR copy could not be fetched
#              not_found   a file is not added in the PR's commits (check by hand)
#              empty       not looked at: order is not 'same', or the pair is in copied history (transplant):
#                          copied commits carry PR numbers of the OLD repo, so refs/pull/<N> here is another PR.
# ---------------------------------------------------------------------------
PR_NUMBER = re.compile(r"\(#(\d+)\)\s*$")


def has_ref(repo, ref):
    return subprocess.run(["git", "-C", repo, "rev-parse", "--verify", "--quiet", ref + "^{commit}"],
                          capture_output=True).returncode == 0


def fetch_prs(repo, remote, numbers):
    """Fetch refs/pull/<N>/head as refs/pr/<N> for PRs not fetched yet. Returns the numbers that are available."""
    missing = [n for n in numbers if not has_ref(repo, f"refs/pr/{n}")]
    if missing:
        try:                                                # one fetch for all PRs
            git(repo, "fetch", "--no-tags", remote, *[f"refs/pull/{n}/head:refs/pr/{n}" for n in missing])
        except subprocess.CalledProcessError:              # one failed -> fetch one by one, skip the failures
            for n in missing:
                try:
                    git(repo, "fetch", "--no-tags", remote, f"refs/pull/{n}/head:refs/pr/{n}")
                except subprocess.CalledProcessError:
                    print(f"  could not fetch PR #{n}")
    return {n for n in numbers if has_ref(repo, f"refs/pr/{n}")}


def pr_births(repo, ref, squash_sha, rename_threshold):
    """Commit where each file was first added INSIDE the PR (oldest first, following renames, like step 3)."""
    log = git(repo, "log", "--reverse", "--topo-order", f"-M{rename_threshold}%", "--name-status", "--format=@%H",
              ref, f"^{squash_sha}^")
    born, sha = {}, None
    for line in log.splitlines():
        if line.startswith("@"):
            sha = line[1:]
            continue
        parts = line.split("\t")
        if parts[0] == "A" and parts[1] not in born:
            born[parts[1]] = sha
        elif parts[0].startswith("R") and parts[1] in born and parts[2] not in born:
            born[parts[2]] = born[parts[1]]                 # renamed inside the PR: keep the birth
    return born


def pr_order(repo, pairs, commits, remote, rename_threshold):
    """Add pr_number, pr_commits, pr_test_sha, pr_module_sha, pr_order to the 'same' pairs (in place).

    The PR number was already extracted from the birth commit's message at step 4 (commit_details), which
    discarded the message itself; this step only reads that derived pr_number_in_message field.
    """
    pr_number = {c["sha"]: c["pr_number_in_message"] for c in commits}
    todo = [p for p in pairs if p["order"] == "same" and p.get("transplant") is not True]
    for p in todo:
        p["pr_number"] = pr_number.get(p["test_sha"])
        if not p["pr_number"]:
            p["pr_order"] = "no_pr"
    fetched = fetch_prs(repo, remote, sorted({p["pr_number"] for p in todo if p["pr_number"]}, key=int))
    for p in todo:
        n = p["pr_number"]
        if not n:
            continue
        if n not in fetched:
            p["pr_order"] = "no_ref"
            continue
        ref, squash = f"refs/pr/{n}", p["test_sha"]
        p["pr_commits"] = int(git(repo, "rev-list", "--count", ref, f"^{squash}^").strip())
        born = pr_births(repo, ref, squash, rename_threshold)
        t, m = born.get(p["test_first_path"]), born.get(p["module_first_path"])
        p["pr_test_sha"], p["pr_module_sha"] = t, m
        if not t or not m:
            p["pr_order"] = "not_found"
        elif t == m:
            p["pr_order"] = "same"
        elif is_ancestor(repo, t, m):
            p["pr_order"] = "before"
        elif is_ancestor(repo, m, t):
            p["pr_order"] = "after"
        else:
            p["pr_order"] = "unclear"
    return todo


# ---------------------------------------------------------------------------
# Anonymising the export boundary: real commit hashes, file paths and PR numbers are needed
# internally (git ancestry, PR fetches) but must not reach a CSV, since each one can be used to
# look up a public commit/PR and its author. Every real value gets a surrogate id THE FIRST TIME
# IT IS SEEN and keeps that same id after, so pairs/history/commits rows can still be joined on it.
# ---------------------------------------------------------------------------
class SurrogateIds:
    def __init__(self, prefix):
        self.prefix = prefix
        self.ids = {}

    def __call__(self, value):
        if not value:
            return value
        if value not in self.ids:
            self.ids[value] = f"{self.prefix}{len(self.ids) + 1:04d}"
        return self.ids[value]


def scrub_known_paths(text, path_id):
    """Replace any already-registered real path found inside a free-text field (candidates,
    link_note) with its surrogate id. Only safe where every path that can appear is already
    registered before this runs (true for links.csv: see the pre-registration in main())."""
    if not text:
        return text
    for real, surrogate in path_id.ids.items():
        if real in text:
            text = text.replace(real, surrogate)
    return text


def anon_lines_from(text, path_id):
    """module_lines_from / test_lines_from look like 'a/b.py -120; c/d.py -40': anonymise the
    real donor paths the same way as every other path column (registering them if new)."""
    if not text:
        return text
    parts = []
    for item in text.split("; "):
        path, _, n = item.rpartition(" -")
        parts.append(f"{path_id(path)} -{n}")
    return "; ".join(parts)


# ---------------------------------------------------------------------------
# Helper: save a list of dicts as a CSV file (empty cell for None)
# ---------------------------------------------------------------------------
def save_csv(rows, path, columns):
    with open(path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=columns)
        w.writeheader()
        for r in rows:
            w.writerow({c: ("" if r.get(c) is None else r[c]) for c in columns})


# ---------------------------------------------------------------------------
# Command line
# ---------------------------------------------------------------------------
def main():
    ap = argparse.ArgumentParser(description="Mine test-first hints from a Git repo (RQ1).")
    ap.add_argument("--repo", required=True, help="path to the cloned repo")
    ap.add_argument("--src", nargs="+", required=True, help="source folder(s), e.g. pyiceberg")
    ap.add_argument("--tests", nargs="+", required=True, help="test folder(s), e.g. tests")
    ap.add_argument("--pattern", nargs="+", default=["test_*.py", "*_test.py"],
                    help="test file name pattern(s), default = pytest's default 'test_*.py' '*_test.py'; "
                         "use the project's own python_files setting if it has one (Airflow: 'test_*.py')")
    ap.add_argument("--exclude", nargs="*", default=[], help="folders to leave out")
    ap.add_argument("--helper-share", type=float, default=0.10,
                    help="step 2b: a module imported by more than this share of all test files is a helper, default 0.10")
    ap.add_argument("--name-cutoff", type=float, default=0.6,
                    help="step 2b: how alike (0-1, difflib ratio) a candidate's name must be to the test's name, "
                         "default 0.6 (difflib's own default)")
    ap.add_argument("--fallback", choices=["unmatched", "most_called"], default="unmatched",
                    help="step 2b, last choice: leave the test unmatched (default) or link the most-called candidate")
    ap.add_argument("--coverage",
                    help="step 2b, optional: coverage JSON report with per-test contexts "
                         "(pytest --cov-context=test, then coverage json --show-contexts)")
    ap.add_argument("--same-package", action="store_true",
                    help="step 2: link a test only to modules of its own package (the folder above its src/ and "
                         "tests/ folders), e.g. one Airflow provider; for runs over several packages")
    ap.add_argument("--links-out", help="CSV file to save the step-2 links, e.g. data/pyiceberg_links.csv")
    ap.add_argument("--rename-threshold", type=int, default=50,
                    help="min %% of content kept to count as a rename (git -M), default 50")
    ap.add_argument("--history-out", help="CSV file to save the step-3 birth commits, e.g. data/pyiceberg_history.csv")
    ap.add_argument("--commits-out", help="CSV file to save the step-4 commit details, e.g. data/pyiceberg_commits.csv")
    ap.add_argument("--pairs-out", help="CSV file to save the step-5 pair order, e.g. data/pyiceberg_pairs.csv")
    ap.add_argument("--copied-until", help="last commit of copied (transplanted) history, e.g. b44b00a9 for PyIceberg")
    ap.add_argument("--pr-order", action="store_true",
                    help="step 7: for 'same' pairs, fetch the GitHub PR copy (refs/pull/<N>/head) and order the files inside the PR")
    ap.add_argument("--pr-remote", default="origin",
                    help="where to fetch PR copies from: remote name or URL, default origin")
    ap.add_argument("--id-map-out",
                    help="local-only JSON file with this run's surrogate id -> real sha/path/PR number map, "
                         "for validate.py's own re-verification against the real repo. Never commit or submit "
                         "this file: it is the one place the real values this run anonymised are written down.")
    args = ap.parse_args()

    head = git(args.repo, "rev-parse", "HEAD").strip()
    print(f"HEAD: {head}")

    # exported CSVs get this run's surrogate ids instead of real hashes/paths/PR numbers (see module docstring)
    path_id, sha_id, pr_id = SurrogateIds("F"), SurrogateIds("C"), SurrogateIds("PR")

    # Step 1
    tests, modules = list_files(args.repo, args.src, args.tests, args.pattern, args.exclude)
    for p in tests + modules:                   # register every path up front: covers candidates/link_note text too
        path_id(p)
    print(f"Step 1: {len(tests)} test files, {len(modules)} module files")
    print("  first 3 tests:  ", tests[:3])
    print("  first 3 modules:", modules[:3])

    # Step 2
    facts, parse_errors = read_tests(args.repo, tests, modules)
    helpers = find_helpers(facts, args.helper_share)
    coverage = read_coverage(args.coverage, tests, modules) if args.coverage else None
    rows = link_all(tests, modules, args.pattern, args.tests, args.src, facts, helpers, coverage,
                    args.name_cutoff, args.fallback, args.same_package)
    print("\nStep 2: links (2a by name, 2b by code)")
    if args.same_package:
        print(f"  same package only: {len({package_of(t) for t in tests})} packages with tests; "
              "a test links only to modules of its own package")
    print(f"  Tree-sitter read {len(tests)} test files ({len(parse_errors)} with code it could not read)")
    print(f"  helpers = imported by more than {args.helper_share:.0%} of the {len(tests)} test files: {len(helpers)}")
    for m, n in helpers.items():
        print(f"    {n:4} tests  {m}")
    if coverage is not None:
        print(f"  pytest coverage: {len(coverage)} of {len(tests)} test files found in {args.coverage}")
    counts = {}
    for r in rows:
        key = (r["link_status"], r["link_rule"], r["module_kind"])
        counts[key] = counts.get(key, 0) + 1
    print(f"\n  {'status':9} {'link_rule':15} {'module_kind':11} tests")
    for (status, rule, kind), n in sorted(counts.items(), key=lambda kv: -kv[1]):
        print(f"  {status:9} {rule or '-':15} {kind or '-':11} {n}")

    print("\n  Links made by a rule other than same_name -> check each by hand:")
    for r in rows:
        if r["link_rule"] not in (None, "same_name"):
            print(f"    [{r['link_rule']}, {r['module_kind']}] {r['test_path']}  ->  {r['module_path']}")

    print("\n  Not linked (unmatched / ambiguous):")
    for r in rows:
        if r["link_status"] != "linked":
            print(f"    [{r['link_status']}] {r['test_path']}: {r['link_note']}")
    print(f"\n  Linked tests that do not import their module: {sum(1 for r in rows if r['imports_module'] is False)}"
          " (column imports_module)")

    if args.links_out:
        anon = [dict(r, test_path=path_id(r["test_path"]), module_path=path_id(r["module_path"]),
                     candidates=scrub_known_paths(r.get("candidates"), path_id),
                     link_note=scrub_known_paths(r.get("link_note"), path_id))
                for r in rows]
        save_csv(anon, args.links_out, ["test_path", "module_path", "link_status", "link_rule", "module_kind",
                                        "imports_module", "candidates", "link_note"])
        print(f"\n  Saved {len(rows)} rows to {args.links_out}")

    # Step 3
    births = first_adds(args.repo, args.rename_threshold)
    hist = history_rows(rows, births)
    tests_h = [h for h in hist if h["role"] == "test"]
    mods_h = [h for h in hist if h["role"] == "module"]
    print(f"\nStep 3: birth commits (rename threshold {args.rename_threshold}%)")
    print(f"  tests:   {len(tests_h)} files, {sum(1 for h in tests_h if h['renames'])} renamed at least once")
    print(f"  modules: {len(mods_h)} files, {sum(1 for h in mods_h if h['renames'])} renamed at least once")
    print(f"  added again after a delete: {sum(1 for h in hist if h['readded'])}")
    print(f"  not found in history: {sum(1 for h in hist if not h['first_add_sha'])}")
    print("  most renamed:")
    for h in sorted(hist, key=lambda h: -(h["renames"] or 0))[:3]:
        print(f"    {h['renames']}x  {h['rename_chain']}  (born {h['first_add_sha'][:8]} {h['first_add_author_date']})")
    if args.history_out:
        anon = [dict(h, path=path_id(h["path"]), first_add_sha=sha_id(h["first_add_sha"]),
                     first_path=path_id(h["first_path"]),
                     rename_chain=" -> ".join(path_id(n) for n in h["rename_chain"].split(" -> ") if n))
                for h in hist]
        save_csv(anon, args.history_out, ["path", "role", "first_add_sha", "first_add_author_date",
                                          "first_add_commit_date", "first_path", "renames", "rename_chain", "readded"])
        print(f"\n  Saved {len(hist)} rows to {args.history_out}")

    # Step 4
    commits = commit_details(args.repo, hist)
    sizes = sorted(c["files_changed"] for c in commits)
    print(f"\nStep 4: details of {len(commits)} birth commits (PyDriller)")
    print(f"  files changed per commit: min {sizes[0]}, median {sizes[len(sizes) // 2]}, max {sizes[-1]}")
    print(f"  merge commits: {sum(1 for c in commits if c['merge'])}")
    print("  biggest:")
    for c in sorted(commits, key=lambda c: -c["files_changed"])[:3]:
        print(f"    {c['files_changed']:4} files  {c['sha'][:8]} {c['author_date'][:10]}")
    if args.commits_out:
        # author_date/commit_date (full UTC timestamps) and the raw message are kept only in memory, for
        # step 6's gap_days/dates_agree and keyword/PR derivation; neither is written out here. sha and
        # pr_number_in_message are real git/GitHub identifiers, so the export gets this run's surrogate
        # ids instead (shared with history.csv/pairs.csv, so rows still join across the three files).
        anon = [dict(c, sha=sha_id(c["sha"]), pr_number_in_message=pr_id(c["pr_number_in_message"]))
                for c in commits]
        save_csv(anon, args.commits_out, ["sha", "files_changed", "py_files_changed",
                                             "lines_added", "lines_deleted", "merge", "parents",
                                             "keyword_hint", "pr_number_in_message",
                                             "tests_born", "modules_born"])
        print(f"\n  Saved {len(commits)} rows to {args.commits_out}")

    # Step 5
    pairs = classify_pairs(args.repo, rows, births)
    print(f"\nStep 5: order of {len(pairs)} pairs (by commit ancestry)")
    for label in ["before", "same", "after", "unclear", "missing"]:
        n = sum(1 for p in pairs if p["order"] == label)
        if n or label in ("before", "same", "after"):
            print(f"  {label:8} {n:3}  ({100 * n / len(pairs):.0f}%)")
    print("  'before' pairs (check each by hand, e.g. for code split out of another file):")
    for p in pairs:
        if p["order"] == "before":
            print(f"    {p['test_path']}  ->  {p['module_path']}   test {p['test_sha'][:8]} {p['test_author_date']}"
                  f"  module {p['module_sha'][:8]} {p['module_author_date']}")

    # Step 6
    add_flags(args.repo, pairs, commits, args.copied_until, args.src, args.tests)
    print("\nStep 6: flags")
    if args.copied_until:
        native = [p for p in pairs if p.get("transplant") is False]
        print(f"  transplant (copied history, up to {args.copied_until}): {len(pairs) - len(native)} of {len(pairs)} pairs")
        print("  order without transplant pairs: " +
              ", ".join(f"{o} {sum(1 for p in native if p['order'] == o)}" for o in ["before", "same", "after"]))
    gaps = sorted(p["gap_days"] for p in pairs if p["order"] == "after" and "gap_days" in p)
    if gaps:
        print(f"  gap for 'after' pairs (days): min {gaps[0]}, median {gaps[len(gaps) // 2]}, max {gaps[-1]}")
    print("  dates vs ancestry: " +
          ", ".join(f"{v} {sum(1 for p in pairs if p.get('dates_agree') == v)}" for v in ["yes", "no", "tie"]))
    same = [p for p in pairs if p["order"] == "same" and "test_commit_files" in p]
    print(f"  'same' pairs by commit size: <=5 files {sum(1 for p in same if p['test_commit_files'] <= 5)}, "
          f"6-15 {sum(1 for p in same if 5 < p['test_commit_files'] <= 15)}, "
          f">15 {sum(1 for p in same if p['test_commit_files'] > 15)}")
    hint_cols = ["module_keyword_hint", "module_lines_hint", "test_keyword_hint", "test_lines_hint"]
    print("  moved-code hints (for the manual check): " +
          ", ".join(f"{h} {sum(1 for p in pairs if p.get(h))}" for h in hint_cols))
    print("  pairs with any hint:")
    for p in pairs:
        hits = [h.replace("_hint", "") for h in hint_cols if p.get(h)]
        if hits:
            print(f"    {p['order']:7} {p['test_path'].split('/')[-1]:32} {', '.join(hits)}")

    # Step 7 (optional)
    if args.pr_order:
        looked = pr_order(args.repo, pairs, commits, args.pr_remote, args.rename_threshold)
        print(f"\nStep 7: order inside the PR for {len(looked)} 'same' pairs (not transplant), PR copies from {args.pr_remote}")
        for label in ["before", "same", "after", "unclear", "not_found", "no_pr", "no_ref"]:
            n = sum(1 for p in looked if p.get("pr_order") == label)
            if n or label in ("before", "same", "after"):
                print(f"  {label:10} {n:3}")
        for p in sorted(looked, key=lambda p: str(p.get("pr_order"))):
            print(f"    {str(p.get('pr_order')):10} PR #{str(p.get('pr_number')):5} {str(p.get('pr_commits') or ''):>3} commits  "
                  f"{p['test_path'].split('/')[-1]}")

    if args.pairs_out:
        # test_sha/module_sha/pr_test_sha/pr_module_sha, the *_path columns and pr_number are all real
        # git/GitHub identifiers; anonymise them with the same surrogate ids used in history.csv/commits.csv
        anon = [dict(p, test_path=path_id(p["test_path"]), module_path=path_id(p["module_path"]),
                     test_sha=sha_id(p["test_sha"]), module_sha=sha_id(p["module_sha"]),
                     test_first_path=path_id(p["test_first_path"]), module_first_path=path_id(p["module_first_path"]),
                     module_lines_from=anon_lines_from(p.get("module_lines_from"), path_id),
                     test_lines_from=anon_lines_from(p.get("test_lines_from"), path_id),
                     pr_number=pr_id(p.get("pr_number")),
                     pr_test_sha=sha_id(p.get("pr_test_sha")), pr_module_sha=sha_id(p.get("pr_module_sha")))
                for p in pairs]
        save_csv(anon, args.pairs_out, ["test_path", "module_path", "link_rule", "module_kind", "test_sha", "module_sha",
                                         "test_author_date", "module_author_date", "test_renames", "module_renames", "order",
                                         "gap_days", "dates_agree", "transplant", "test_commit_files", "module_commit_files",
                                         "test_first_path", "module_first_path",
                                         "module_keyword_hint", "module_lines_hint", "module_lines_from",
                                         "test_keyword_hint", "test_lines_hint", "test_lines_from",
                                         "pr_number", "pr_commits", "pr_test_sha", "pr_module_sha", "pr_order"])
        print(f"\n  Saved {len(pairs)} rows to {args.pairs_out}")

    if args.id_map_out:
        with open(args.id_map_out, "w") as f:
            json.dump({"paths": path_id.ids, "shas": sha_id.ids, "prs": pr_id.ids}, f, indent=2)
        print(f"\n  Saved this run's id map to {args.id_map_out} -- local only, do not commit or submit this file")


if __name__ == "__main__":
    main()
