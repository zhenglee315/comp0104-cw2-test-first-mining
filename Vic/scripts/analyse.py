"""
analyse.py - RQ1 summary per repository, made from the CSV files that mine.py wrote.

Airflow was mined as four test groups (Breeze's unit groups: core, task-sdk, airflow-ctl, providers).
Here they are added up into ONE repository. Writes
  <data>/summary_by_repo.csv          one row per repository: tests, links, pairs, before / same / after and
                                      the checks behind them (copied history, moved-code hints, order inside PRs)
  <figures>/rq1_*_col.png and .pdf    the three charts below again, one ACM column wide at print size, without
                                      title, subtitle or note (for the report; the caption says those)
  <figures>/rq1_linking.png and .pdf  one 100% bar per repository: test files linked by name / by code / not linked
  <figures>/rq1_order.png and .pdf    one 100% bar per repository: before / same / after
  <figures>/rq1_order_pr.png and .pdf one 100% bar per repository: the order once the 'same' pairs are split
                                      by the commits of their pull request (step 5); main-branch order is rq1_order
  <data>/stage_counts.csv             how many files every step of the method keeps or leaves out, with the flag
                                      that marks them (step, stage, flag, one column per repository)
  <data>/filtered_out.csv             every file of the test folders that is not in a pair: repo, step, flag,
                                      path, detail (so: files in the test folders = pairs + rows here)
  <figures>/stage_counts.png and .pdf the same numbers as a flow diagram (main column = what goes on,
                                      right column = what a step leaves out or passes on)
The stage counts for steps 1-2 list the files of the mined commit (data/repo_info.csv) with `git ls-tree`
(read only), so they need the clones in <repos>/; without them only the first two outputs are written.

Usage (from the project folder):
  python3 scripts/analyse.py                      # reads data/ and repo/, writes data/ and figures/
  python3 scripts/analyse.py --data data --figures figures --repos repo
"""

import argparse
import csv
import fnmatch
import os
import posixpath
import statistics
import subprocess
from collections import Counter

import matplotlib
matplotlib.use("Agg")                                   # draw to files only, no window
import matplotlib.pyplot as plt
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch, Patch, PathPatch, Rectangle
from matplotlib.path import Path

REPOS = {                                               # repository -> mine.py output names in the data folder
    "PyIceberg": ["pyiceberg"],
    "Airflow": ["airflow_core", "airflow_task_sdk", "airflow_ctl", "airflow_providers"],
    "Superset": ["superset_unit", "superset_core"],
    "Burr": ["burr"],
    "libcloud": ["libcloud"],
}
RULES = ["same_name", "test_init", "name_as_path", "drop_last_word"]    # step 3.1 name rules, in mine.py's order
CODE_RULES = ["pytest_coverage", "similar_name", "most_called"]          # step 3.2 code rules, in mine.py's order
NAME_RULES = set(RULES)
ORDERS = ["before", "same", "after"]

# Step 1 as the mine.py runs did it, written one folder level higher so that what step 1 leaves out can be counted
# too. Keep it in step with the mine.py commands in the README: count_stages() warns when it does not find the same
# test files as the links CSVs.
#   folders   where the project's own test command looks for unit tests (PyIceberg: Makefile 'make test';
#             Airflow: Breeze TEST_GROUP_TO_TEST_FOLDERS for the groups core, task-sdk, ctl, providers).
#             A '*' is any one folder, like the shell globs of the Airflow runs.
#   skip      folders that command leaves out, by label. Airflow 'test DAGs' = the core folders in its pytest
#             norecursedirs (dags, dags_corrupted, dags_with_system_exit; _internals is not in the mined commit).
#   patterns  test file names: pytest's default, or the project's own python_files setting.
STEP1 = {
    "PyIceberg": {
        "clone": "iceberg-python",
        "where": "tests/ (Makefile: make test)",
        "folders": ["tests"],
        "skip": {"integration": ["tests/integration"], "benchmark": ["tests/benchmark"],
                 "notebooks": ["tests/notebooks"]},
        "patterns": ["test_*.py", "*_test.py"],
        "patterns_from": "pytest's default"},
    "Airflow": {
        "clone": "airflow",
        "where": "Breeze unit groups core, task-sdk, ctl, providers",
        "folders": ["airflow-core/tests/unit", "task-sdk/tests", "airflow-ctl/tests",
                    "providers/*/tests", "providers/*/*/tests"],
        "skip": {"system": ["providers/*/tests/system", "providers/*/*/tests/system"],
                 "integration": ["providers/*/tests/integration", "providers/*/*/tests/integration"],
                 "test DAGs": ["airflow-core/tests/unit/_internals", "airflow-core/tests/unit/dags",
                               "airflow-core/tests/unit/dags_corrupted",
                               "airflow-core/tests/unit/dags_with_system_exit"]},
        "patterns": ["test_*.py"],
        "patterns_from": "its python_files; example_*.py only in system/"},
    "Superset": {
        "clone": "superset",
        "where": "tests/unit_tests + superset-core/tests (CI: superset-python-unittest.yml)",
        "folders": ["tests/unit_tests", "superset-core/tests"],
        "skip": {"integration": ["tests/integration_tests"],
                 "testcontainers": ["tests/testcontainers"],
                 "e2e": ["tests/e2e_extensions"]},
        "patterns": ["test_*.py", "*_test.py", "*_tests.py"],
        "patterns_from": "its python_files"},
    "Burr": {
        "clone": "burr",
        "where": "tests/ (CI: python-package.yml)",
        "folders": ["tests"],
        "skip": {"persisters": ["tests/integrations/persisters"],             # need databases: own CI job
                 "bedrock": ["tests/integrations/test_bip0042_bedrock.py"]},  # needs AWS: own CI job
        "patterns": ["test_*.py", "*_test.py"],
        "patterns_from": "pytest's default"},
    "libcloud": {
        "clone": "libcloud",
        "where": "libcloud/test (pyproject testpaths; tox)",
        "folders": ["libcloud/test"],
        "skip": {"benchmarks": ["libcloud/test/benchmarks"]},                 # tox --ignore
        "patterns": ["test_*.py", "*_test.py"],
        "patterns_from": "pytest's default"},
}
SKIP_LABELS = list(dict.fromkeys(label for s in STEP1.values() for label in s["skip"]))


def read(path):
    with open(path, newline="") as f:
        return list(csv.DictReader(f))


def summarise(data_dir, names):
    """One summary row for a repository whose results are in data_dir/<name>_links.csv and _pairs.csv."""
    links = [r for n in names for r in read(os.path.join(data_dir, f"{n}_links.csv"))]
    pairs = [p for n in names for p in read(os.path.join(data_dir, f"{n}_pairs.csv"))]
    order = Counter(p["order"] for p in pairs)
    native = [p for p in pairs if p["transplant"] != "True"]               # not in copied (transplanted) history
    same_pr = Counter(p["pr_order"] or "not_checked" for p in native if p["order"] == "same")
    gaps = [float(p["gap_days"]) for p in pairs if p["order"] == "after" and p["gap_days"]]
    row = {"tests": len(links),
           "linked_by_name": sum(r["link_rule"] in NAME_RULES for r in links),
           "linked_by_code": sum(r["link_status"] == "linked" and r["link_rule"] not in NAME_RULES for r in links),
           "not_linked": sum(r["link_status"] != "linked" for r in links),
           "pairs": len(pairs)}
    row.update({o: order[o] for o in ORDERS})
    row["unclear"] = order["unclear"]
    row.update({f"{o}_pct": round(100 * order[o] / len(pairs), 1) for o in ORDERS})
    row["pairs_in_copied_history"] = len(pairs) - len(native)
    row.update({f"{o}_without_copied": sum(p["order"] == o for p in native) for o in ORDERS})
    row["before_with_moved_code_hint"] = sum(p["order"] == "before" and "True" in (p["module_keyword_hint"],
                                             p["module_lines_hint"]) for p in pairs)
    row.update({f"same_inside_pr_{o}": same_pr[o] for o in ORDERS})
    row["same_inside_pr_unknown"] = sum(n for k, n in same_pr.items() if k not in ORDERS)
    row["dates_disagree"] = sum(p["dates_agree"] == "no" for p in pairs)
    row["after_gap_median_days"] = round(statistics.median(gaps)) if gaps else None
    return row


# ---------------------------------------------------------------------------
# Stage counts: how many files every step keeps, leaves out or passes on, and the FLAG that says why.
# Every file in the test folders ends up either in a test-module pair or in <data>/filtered_out.csv with a flag.
# ---------------------------------------------------------------------------
STEP2_FLAG = {"__init__.py": "init_file", "conftest.py": "conftest"}    # any other name: not_test_name
FLAGS_31 = ["no_name_rule", "several_fit", "not_imported"]               # why step 3.1 passed a test on to 3.2
FLAGS_32 = ["only_helpers", "imports_none", "no_similar_name"]           # why step 3.2 could not link it either
PR_FLAGS = ["no_pr", "no_ref", "not_found", "unclear", "not_checked"]    # mine.py pr_order values with no order
LEFT_OUT = ["not_python", "skipped_folder", "init_file", "conftest", "not_test_name"] + FLAGS_32

# data/stage_counts.csv, one row per count in the order of the method: (count key, step, what it counts, flag).
# flag = how to find those files in the data: a flag of filtered_out.csv, or <column>=<value> of a mine.py CSV
# (link_rule, link_status, imports_module, order, pr_order: links / pairs CSVs).
STAGES = [
    ("files", "1", "files in the test folders", ""),
    ("step1_out", "1", "left out", ""),
    ("not_python", "1", "  not a Python file (test data)", "not_python"),
    ("skipped_folder", "1", "  Python file in a folder the unit tests skip", "skipped_folder"),
    *[(f"skipped_folder:{label}", "1", f"    folder: {label}", "skipped_folder") for label in SKIP_LABELS],
    ("kept", "1", "Python files kept", ""),
    ("step2_out", "2", "left out: not named like a test", ""),
    ("init_file", "2", "  __init__.py", "init_file"),
    ("conftest", "2", "  conftest.py", "conftest"),
    ("not_test_name", "2", "  other Python file (helpers, mocks, test DAGs ...)", "not_test_name"),
    ("tests", "2", "test files", ""),
    ("by_name", "3.1", "linked by a name rule", ""),
    *[(f"rule:{rule}", "3.1", f"  rule {rule}", f"link_rule={rule}") for rule in RULES],
    ("to_code", "3.1", "passed on to step 3.2", ""),
    ("why:no_name_rule", "3.1", "  no name rule fits", "no_name_rule"),
    ("why:several_fit", "3.1", "  several modules fit the name", "several_fit"),
    ("why:not_imported", "3.1", "  drop_last_word found a module the test does not import", "not_imported"),
    ("by_code", "3.2", "linked by reading the code", ""),
    *[(f"rule:{rule}", "3.2", f"  rule {rule}", f"link_rule={rule}") for rule in CODE_RULES],
    ("not_linked", "3.2", "left out: not linked", ""),
    ("out:only_helpers", "3.2", "  imports only helper modules", "only_helpers"),
    ("out:imports_none", "3.2", "  imports no module it can link to", "imports_none"),
    ("out:no_similar_name", "3.2", "  no module name similar enough (ratio < 0.6)", "no_similar_name"),
    ("status:unmatched", "3.2", "  of these labelled unmatched", "link_status=unmatched"),
    ("status:ambiguous", "3.2", "  of these labelled ambiguous", "link_status=ambiguous"),
    ("pairs", "3", "test-module pairs (1 test -> 1 module)", ""),
    ("no_import", "3", "  the test does not import its module (hand check)", "imports_module=False"),
    *[(f"order:{o}", "4-5", f"  {o}", f"order={o}") for o in ORDERS + ["unclear"]],
    ("before_moved_hint", "4-5", "  'before' with a moved-code hint", "module_keyword_hint or module_lines_hint=True"),
    ("transplant", "4-5", "pairs in history copied from another repository", "transplant=True"),
    *[(f"in_pr:{k}", "5", f"  same commit, inside the PR: {k}", f"pr_order={k}") for k in ORDERS + PR_FLAGS],
    ("in_pr:transplant", "5", "  same commit, in copied history: no PR", "transplant=True"),
]


def in_folder(path, folder):
    """True when path lies inside folder (or is that file); a part of folder may be a shell pattern such as '*'."""
    p, f = path.split("/"), folder.split("/")
    return len(p) >= len(f) and all(fnmatch.fnmatchcase(a, b) for a, b in zip(p, f))


def why_no_name_link(note):
    """Flag: why step 3.1 passed a test on to step 3.2 (the first part of mine.py's link_note)."""
    first = note.split(";")[0]
    if "several modules fit" in first:
        return "several_fit"
    if first.startswith("drop_last_word: found"):
        return "not_imported"
    return "no_name_rule"


def why_not_linked(note):
    """Flag: why step 3.2 could not link a test either (the last part of mine.py's link_note)."""
    last = note.split(";")[-1]
    if "all helpers" in last:
        return "only_helpers"
    if "imports none" in last:
        return "imports_none"
    return "no_similar_name"


def count_stages(repo, names, data_dir, clone, commit):
    """For one repository (Airflow's runs added up): the counts of every step, and one (step, flag, path, detail)
    row per file left out. Steps 1-2: the files of the mined commit (git ls-tree); steps 3-5: the mine.py CSVs."""
    s = STEP1[repo]
    tree = subprocess.run(["git", "-C", clone, "ls-tree", "-r", "--name-only", commit],
                          capture_output=True, text=True, check=True).stdout.splitlines()
    files = [p for p in tree if any(in_folder(p, f) for f in s["folders"])]
    python = [p for p in files if p.endswith(".py")]
    skipped = {}                                                          # Python file -> label of its folder
    for label, folders in s["skip"].items():
        skipped.update({p: label for p in python if p not in skipped and any(in_folder(p, f) for f in folders)})
    kept = [p for p in python if p not in skipped]
    other = {p: STEP2_FLAG.get(posixpath.basename(p), "not_test_name") for p in kept
             if not any(fnmatch.fnmatchcase(posixpath.basename(p), pat) for pat in s["patterns"])}

    links = [r for n in names for r in read(os.path.join(data_dir, f"{n}_links.csv"))]
    pairs = [p for n in names for p in read(os.path.join(data_dir, f"{n}_pairs.csv"))]
    if len(kept) - len(other) != len(links):
        print(f"WARNING {repo}: STEP1 finds {len(kept) - len(other)} test files, the links CSVs have {len(links)}: "
              "STEP1 differs from the mine.py commands")
    rest = [r for r in links if r["link_rule"] not in NAME_RULES]              # passed on to step 3.2
    left = [r for r in rest if r["link_status"] != "linked"]                  # not linked by step 3.2 either
    why = Counter(why_no_name_link(r["link_note"]) for r in rest)
    why_not = Counter(why_not_linked(r["link_note"]) for r in left)
    order = Counter(p["order"] for p in pairs)
    in_pr = Counter("transplant" if p["transplant"] == "True" else p["pr_order"] or "not_checked"
                    for p in pairs if p["order"] == "same")
    dropped = ([("1", "not_python", p, posixpath.splitext(p)[1] or posixpath.basename(p))
                for p in files if not p.endswith(".py")]
               + [("1", "skipped_folder", p, label) for p, label in skipped.items()]
               + [("2", flag, p, "") for p, flag in other.items()]
               + [("3.2", why_not_linked(r["link_note"]), r["test_path"],
                   f"{r['link_status']}, passed on as {why_no_name_link(r['link_note'])}: {r['link_note']}")
                  for r in left])

    c = Counter({"files": len(files), "step1_out": len(files) - len(kept), "not_python": len(files) - len(python),
                 "skipped_folder": len(skipped), "kept": len(kept), "step2_out": len(other), "tests": len(links),
                 "by_name": len(links) - len(rest), "to_code": len(rest), "by_code": len(rest) - len(left),
                 "not_linked": len(left), "pairs": len(pairs)})
    c.update(f"skipped_folder:{label}" for label in skipped.values())
    c.update(other.values())
    c.update(f"rule:{r['link_rule']}" for r in links if r["link_status"] == "linked")
    c.update(f"why:{flag}" for flag in why.elements())
    c.update(f"out:{flag}" for flag in why_not.elements())
    c.update(f"status:{r['link_status']}" for r in left)
    c["no_import"] = sum(r["link_status"] == "linked" and r["imports_module"] == "False" for r in links)
    c.update(f"order:{o}" for o in order.elements())
    c["before_moved_hint"] = sum(p["order"] == "before" and "True" in (p["module_keyword_hint"],
                                 p["module_lines_hint"]) for p in pairs)
    c["transplant"] = sum(p["transplant"] == "True" for p in pairs)
    c.update(f"in_pr:{k}" for k in in_pr.elements())
    return c, dropped


# ---------------------------------------------------------------------------
# Result figures: one 100% bar per repository, made by plot_shares().
#   rq1_linking  test files split into linked by file name / linked by code / not linked. An ordinal scale (strong
#                evidence -> weaker -> none): two steps of the reference blue ramp (600, 250) and neutral grey.
#   rq1_order    test-module pairs split into before / same / after. An ordered scale with a middle
#                (test first <- same commit -> module first): the diverging pair blue / red, neutral grey middle.
# Each part is labelled where the label fits; a part too small for its label gets it above the bar, with a leader
# line. Colours, inks and gaps follow the dataviz reference palette; the grey parts carry visible labels.
# ---------------------------------------------------------------------------
FILL = {"before": "#257de0", "same": "#efefef", "after": "#ec4647"}
INK_ON = {"before": "#ffffff", "same": "#191919", "after": "#ffffff"}
LEGEND = {"before": "before: test file added first", "same": "same commit", "after": "after: module file added first"}
PRIMARY, SECONDARY, GRID, AXIS = "#191919", "#666666", "#e7e7e7", "#c2c2c2"
ORDER_PARTS = ([(o, FILL[o], INK_ON[o], LEGEND[o], o) for o in ORDERS]      # (key, fill, ink, legend, short name)
               + [("unclear", "#8c8c8c", "#ffffff", "unclear", "unclear")])  # only with merges
# shorter legend names for the column-width (paper) version
COLUMN_LEGEND = {LEGEND["before"]: "before (test first)", LEGEND["same"]: "same commit",
                 LEGEND["after"]: "after (module first)",
                 "linked by file name (step 3.1)": "by file name", "linked by reading the code (step 3.2)": "by code",
                 "not linked": "not linked", "unclear": "unclear"}
LINK_PARTS = [("linked_by_name", "#1757ac", "#ffffff", "linked by file name (step 3.1)", "by name"),
              ("linked_by_code", "#84b9f3", "#191919", "linked by reading the code (step 3.2)", "by code"),
              ("not_linked", "#efefef", "#191919", "not linked", "not linked")]


def style():
    # a list of families (not the generic 'sans-serif') so a glyph Helvetica lacks, such as →, comes from the next
    plt.rcParams.update({"font.family": ["Helvetica", "Arial", "DejaVu Sans"], "font.size": 9})


def right_rounded(x, y, w, h, rx, ry):
    """Outline of a bar part with its two right corners rounded (radius rx, ry in data units = 4 px)."""
    k = 0.5523                                                        # cubic Bezier handle for a quarter circle
    x1, y1 = x + w, y + h
    verts = [(x, y), (x1 - rx, y), (x1 - rx + k * rx, y), (x1, y + ry - k * ry), (x1, y + ry),
             (x1, y1 - ry), (x1, y1 - ry + k * ry), (x1 - rx + k * rx, y1), (x1 - rx, y1), (x, y1), (x, y)]
    codes = [Path.MOVETO, Path.LINETO, Path.CURVE4, Path.CURVE4, Path.CURVE4,
             Path.LINETO, Path.CURVE4, Path.CURVE4, Path.CURVE4, Path.LINETO, Path.CLOSEPOLY]
    return Path(verts, codes)


def plot_shares(summary, total, unit, parts, title, subtitle, out_base, labels=None, note=None, column=False):
    """One 100% bar per row of summary. summary[row][total] is the whole bar; parts = [(key, fill, ink, legend text,
    short name)], left to right. Left of a bar: the row name in bold and '<n> <unit>' in grey, or labels[row] =
    (bold text, grey text). note: a grey footnote under the axis.
    column=True: the paper version, one ACM column wide (3.33 in) at print size (7 pt text), no title, subtitle
    or note (the LaTeX caption says those), short legend names; written as <out_base>_col.pdf / .png."""
    style()
    repos = list(summary)
    parts = [part for part in parts if any(row.get(part[0]) for row in summary.values())]   # drop empty parts
    fs, fs_bold = (7, 7.5) if column else (8, 9.5)                   # label / row name font sizes (pt)
    row_h = 0.42 if column else 0.658                                 # inches per bar row
    head = 0.27 if column else 0.775                                  # inches for title, subtitle and legend
    if column:
        title = subtitle = note = None
    foot = 0.22 if note else 0.0                                      # inches for the footnote
    fig_w = 3.33 if column else 6.4
    left_frac = 0.205 if column else 0.19
    fig_h = (0.22 if column else 0.26) + foot + row_h * len(repos) + head   # axis labels + note + bars + head
    fig = plt.figure(figsize=(fig_w, fig_h))
    ax = fig.add_axes([left_frac, ((0.22 if column else 0.26) + foot) / fig_h, (0.935 if column else 0.96) - left_frac,
                       row_h * len(repos) / fig_h])
    ax.set_xlim(0, 100)
    ax.set_ylim(-0.45, len(repos) - 0.25)
    for side in ("top", "right", "left"):
        ax.spines[side].set_visible(False)
    ax.spines["bottom"].set_color(AXIS)
    ax.spines["bottom"].set_linewidth(0.8)
    ax.set_yticks([])
    ax.set_xticks([0, 25, 50, 75, 100])
    ax.set_xticklabels(["0%", "25%", "50%", "75%", "100%"], color=SECONDARY, fontsize=fs)
    ax.tick_params(axis="x", length=0, pad=4)
    ax.grid(axis="x", color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)

    fig.canvas.draw()
    box = ax.get_window_extent()
    px_x, px_y = box.width / 100, box.height / (len(repos) + 0.2)   # pixels per data unit
    gap = 2 / px_x                                                    # 2 px surface gap between parts
    radius_x, radius_y = 4 / px_x, 4 / px_y                           # 4 px rounded data end
    height = 0.48 if column else 0.42
    pad = 3 if column else 6                                          # px padding inside a part
    renderer = fig.canvas.get_renderer()

    def text_px(text):
        t = ax.text(0, 0, text, fontsize=fs)
        w = t.get_window_extent(renderer).width
        t.remove()
        return w

    for i, repo in enumerate(repos):
        y = len(repos) - 1 - i                                        # first repository on top
        row = summary[repo]
        bold, grey = (labels or {}).get(repo, (repo, f"{row[total]:,} {unit}"))
        ax.text(-0.02, y + 0.07, bold, transform=ax.get_yaxis_transform(), ha="right", va="bottom",
                color=PRIMARY, fontsize=fs_bold, fontweight="bold")
        ax.text(-0.02, y + 0.03, grey, transform=ax.get_yaxis_transform(), ha="right",
                va="top", color=SECONDARY, fontsize=fs)
        shown = [(fill, ink, name, row[key], 100 * row[key] / row[total])
                 for key, fill, ink, _, name in parts if row[key]]
        start, small = 0.0, []
        for k, (fill, ink, name, n, share) in enumerate(shown):
            left = start + (gap / 2 if k else 0)
            width = share - (gap / 2 if k else 0) - (gap / 2 if k < len(shown) - 1 else 0)
            if k == len(shown) - 1:                                   # data end: round the right corners only
                ax.add_patch(PathPatch(right_rounded(left, y - height / 2, width, height, radius_x, radius_y),
                                       linewidth=0, facecolor=fill))
            else:
                ax.add_patch(Rectangle((left, y - height / 2), width, height, linewidth=0, facecolor=fill))
            full, short = f"{n:,} · {share:.0f}%", f"{share:.0f}%"
            if text_px(full) + 2 * pad <= width * px_x:               # padding on both sides
                ax.text(left + pad / px_x, y, full, va="center", fontsize=fs, color=ink)
            elif text_px(short) + 2 * pad <= width * px_x:
                ax.text(left + pad / px_x, y, short, va="center", fontsize=fs, color=ink)
            else:                                                     # too small: label above, with a leader line
                label, mid = f"{name}: {full}", left + width / 2
                ax.plot([mid] * 2, [y + height / 2, y + height / 2 + 0.12], color=AXIS, lw=0.8)
                if column:                                            # placed after the row (see below)
                    small.append((left, width, label))
                elif left + text_px(label) / px_x <= 100:
                    ax.text(left, y + height / 2 + 0.14, label, va="bottom", fontsize=fs, color=PRIMARY)
                else:                                                 # would run past the axis: end it at the part
                    ax.text(left + width, y + height / 2 + 0.14, label, ha="right", va="bottom", fontsize=fs,
                            color=PRIMARY)
            start += share
        if len(small) == 1:                                           # column version, one small part: as above
            sl, sw, label = small[0]
            if sl + text_px(label) / px_x <= 100:
                ax.text(sl, y + height / 2 + 0.14, label, va="bottom", fontsize=fs, color=PRIMARY)
            else:
                ax.text(sl + sw, y + height / 2 + 0.14, label, ha="right", va="bottom", fontsize=fs, color=PRIMARY)
        elif small:                                                   # several: one joined label ending at 100%
            ax.text(100, y + height / 2 + 0.14, "   ".join(l for _, _, l in small), ha="right", va="bottom",
                    fontsize=fs, color=PRIMARY)

    if title:
        fig.text(0.02, 1 - 0.1175 / fig_h, title, fontsize=11, color=PRIMARY, fontweight="bold", va="top")
    if subtitle:
        fig.text(0.02, 1 - 0.329 / fig_h, subtitle, fontsize=8.5, color=SECONDARY, va="top")
    if note:
        fig.text(0.02, 0.1 / fig_h, note, fontsize=7.5, color=SECONDARY, va="bottom")
    handles = [Patch(facecolor=fill, edgecolor=AXIS if fill == "#efefef" else fill, linewidth=0.5)
               for _, fill, _, _, _ in parts]
    names = [COLUMN_LEGEND.get(legend, legend) if column else legend for _, _, _, legend, _ in parts]
    fig.legend(handles, names, loc="upper left",
               bbox_to_anchor=((0.0, 1 - 0.04 / fig_h) if column else (0.19, 1 - 0.47 / fig_h)),
               ncol=len(parts), frameon=False, fontsize=fs, labelcolor=SECONDARY, handlelength=1.0,
               handleheight=1.0, columnspacing=1.0 if column else 1.6, handletextpad=0.4 if column else 0.5,
               borderaxespad=0)
    suffix = "_col" if column else ""
    for ext in ("png", "pdf"):
        fig.savefig(f"{out_base}{suffix}.{ext}", dpi=300 if column else 200, facecolor="#ffffff")
    plt.close(fig)


# ---------------------------------------------------------------------------
# Figure 2: the method as a flow diagram with the counts of every step (CONSORT style). Boxes in the left column
# hold what goes on to the next step; grey boxes on the right hold what a step leaves out. Every box is a small
# table: one number column per repository, headed once above each column of boxes. A name in code font is a flag
# (filtered_out.csv) or a value of a mine.py CSV column, with its meaning beside it in grey. Inches, y downward.
# ---------------------------------------------------------------------------
LINE_H = {"title": 0.2, "row": 0.155, "flag": 0.155, "swatch": 0.155, "link": 0.165, "sub": 0.15, "note": 0.14}
FONT = {"title": 8, "row": 7.5, "flag": 7, "swatch": 7, "link": 7, "sub": 7, "note": 6.8}
MONO = ["Menlo", "DejaVu Sans Mono"]                           # code font for flags
BOX_W, NUM_COL, PAD, MEANING_X = 3.25, 0.55, 0.06, 1.15        # box width, number column step, padding, meaning x
EDGE, OUT_FILL, OUT_EDGE, ARROW = "#c2c2c2", "#f4f4f4", "#d9d9d9", "#8c8c8c"
RULE_EXAMPLE = {"same_name": "test_x.py → x.py", "test_init": "test_init.py → __init__.py",
                "name_as_path": "test_a_b.py → a/b.py", "drop_last_word": "test_a_b.py → a.py *"}
CODE_MEANING = {"pytest_coverage": "the module it runs most", "similar_name": "most similar name ≥ 0.6",
                "most_called": "the module it calls most"}
PR_MEANING = {"no_pr": "no (#N) in the message", "no_ref": "PR commits not fetched",
              "not_found": "file not added in the PR", "unclear": "parallel commits in the PR",
              "not_checked": "run without --pr-order"}


def box_rows(rows):
    """Centre of every row (from the box top) and the height of the box."""
    centres, y = [], PAD
    for row in rows:
        h = LINE_H[row[0].split(":")[0]]
        centres.append(y + h / 2)
        y += h
    return centres, y + PAD


def draw_box(ax, x, top, rows, out=False):
    """A box at (x, top). A row is (kind, label, numbers per repository or None[, meaning]); a row with a meaning
    shows its label as a flag (code font) and the meaning in grey beside it. Kind 'swatch:<order>' puts the order's
    colour square before the label ('swatch:none' only indents the label)."""
    centres, height = box_rows(rows)
    ax.add_patch(FancyBboxPatch((x, top), BOX_W, height, boxstyle="round,pad=0,rounding_size=0.05", linewidth=0.8,
                                facecolor=OUT_FILL if out else "#ffffff", edgecolor=OUT_EDGE if out else EDGE))
    for row, centre in zip(rows, centres):
        kind, label, numbers = row[:3]
        meaning = row[3] if len(row) > 3 else None
        base, y = kind.split(":")[0], top + centre
        bold = "bold" if base in ("title", "link") else "normal"
        ink = SECONDARY if base in ("sub", "note") else PRIMARY
        left = x + (0.1 if base in ("title", "sub", "note") else 0.2)
        if base == "swatch":
            order = kind.split(":")[1]
            if order != "none":
                ax.add_patch(Rectangle((left, y - 0.045), 0.09, 0.09, facecolor=FILL.get(order, "#ffffff"),
                                       edgecolor=FILL[order] if order in ("before", "after") else AXIS, lw=0.6))
            left += 0.15
        code = {"fontfamily": MONO} if meaning else {}
        ax.text(left, y, label, fontsize=FONT[base], color=ink, va="center", fontweight=bold,
                fontstyle="italic" if base == "sub" else "normal", **code)
        if meaning:
            ax.text(x + MEANING_X, y, meaning, fontsize=6.8, color=SECONDARY, va="center")
        for k, n in enumerate(numbers or []):
            ax.text(number_x(x, k, len(numbers)), y, f"{n:,}", fontsize=FONT["title"] if base == "title" else 7.5,
                    color=ink, ha="right", va="center", fontweight=bold)


def number_x(x, k, n):
    """Right edge of number column k (of n) in a box at x."""
    return x + BOX_W - 0.1 - (n - 1 - k) * NUM_COL


def arrow(ax, *points):
    ax.add_patch(FancyArrowPatch(path=Path(points), arrowstyle="-|>", mutation_scale=9, color=ARROW,
                                 linewidth=0.9))


def plot_stages(counts, commits, out_base):
    global BOX_W
    style()
    repos = list(counts)
    BOX_W = 2.15 + NUM_COL * len(repos)                       # room for one number column per repository

    def n(key):
        return [counts[r][key] for r in repos]

    def per_repo(text):                                       # one note line per repository
        return [("note", f"{r}: {text(r)}", None) for r in repos]

    boxes = {
        "files": [("title", "Files in the test folders", n("files")),
                  *per_repo(lambda r: STEP1[r]["where"])],
        "out1": [("title", "Step 1 — left out", n("step1_out")),
                 ("flag", "not_python", n("not_python"), "test data: .json, .avro …"),
                 ("flag", "skipped_folder", n("skipped_folder"), "folder the unit tests skip"),
                 *per_repo(lambda r: ", ".join(f"{label} {counts[r]['skipped_folder:' + label]:,}"
                                               for label in STEP1[r]["skip"]))],
        "kept": [("title", "Python files kept", n("kept"))],
        "out2": [("title", "Step 2 — not named like a test", n("step2_out")),
                 ("flag", "init_file", n("init_file"), "__init__.py"),
                 ("flag", "conftest", n("conftest"), "conftest.py (fixtures)"),
                 ("flag", "not_test_name", n("not_test_name"), "helpers, mocks, test DAGs")],
        "tests": [("title", "Test files", n("tests")),
                  *per_repo(lambda r: " or ".join(STEP1[r]["patterns"]) + f" ({STEP1[r]['patterns_from']})")],
        "name": [("title", "Step 3.1 — linked by file name", n("by_name")),
                 *[("flag", rule, n("rule:" + rule), RULE_EXAMPLE[rule]) for rule in RULES],
                 ("note", "a name that several files share: the same folder path wins", None),
                 ("note", "* kept only if the test imports a.py", None)],
        "code": [("title", "Step 3.2 — link by reading the code", n("to_code")),
                 ("sub", "why step 3.1 passed it on", None),
                 ("flag", "no_name_rule", n("why:no_name_rule"), "no name rule fits"),
                 ("flag", "several_fit", n("why:several_fit"), "several modules fit"),
                 ("flag", "not_imported", n("why:not_imported"), "drop_last_word: no import"),
                 ("note", "Tree-sitter lists the modules the test imports, minus helpers", None),
                 ("note", "(imported by > 10% of all tests); the most similar name wins", None),
                 *[("link", rule, n("rule:" + rule), CODE_MEANING[rule]) for rule in CODE_RULES
                   if any(n("rule:" + rule))]],
        "left": [("title", "Step 3.2 — not linked, left out", n("not_linked")),
                 ("sub", "why (flag)", None),
                 ("flag", "only_helpers", n("out:only_helpers"), "imports only helpers"),
                 ("flag", "imports_none", n("out:imports_none"), "no module it can link to"),
                 ("flag", "no_similar_name", n("out:no_similar_name"), "best name ratio < 0.6"),
                 ("sub", "labelled as (link_status)", None),
                 ("flag", "unmatched", n("status:unmatched"), "no module chosen"),
                 ("flag", "ambiguous", n("status:ambiguous"), "several fit, none chosen")],
        "pairs": [("title", "Test–module pairs", n("pairs")),
                  ("note", "always 1 test → 1 module", None),
                  ("flag", "imports_module", n("no_import"), "= False: hand check")],
        "order": [("title", "Steps 4–5 — which file was added first?", None),
                  ("note", "first commit of each file (renames followed), by commit ancestry", None),
                  ("swatch:before", "before", n("order:before"), "test file added first"),
                  ("swatch:same", "same", n("order:same"), "same commit"),
                  ("swatch:after", "after", n("order:after"), "module file added first"),
                  ("swatch:unclear", "unclear", n("order:unclear"), "parallel branches"),
                  ("note", "'before' with a moved-code hint: " + ", ".join(
                      f"{r} {counts[r]['before_moved_hint']:,} of {counts[r]['order:before']:,}" for r in repos), None),
                  *[("note", f"{r}: {counts[r]['transplant']:,} of {counts[r]['pairs']:,} pairs in history copied "
                             "from another repository", None) for r in repos if counts[r]["transplant"]]],
        "pr": [("title", "Step 5 — inside the pull request", n("order:same")),
               ("sub", "same-commit pairs, ordered by the PR's own commits", None),
               ("swatch:before", "before", n("in_pr:before"), "test file first"),
               ("swatch:same", "same", n("in_pr:same"), "same PR commit"),
               ("swatch:after", "after", n("in_pr:after"), "module file first"),
               *[("swatch:none", k, n("in_pr:" + k), PR_MEANING[k]) for k in PR_FLAGS if any(n("in_pr:" + k))],
               ("swatch:none", "transplant", n("in_pr:transplant"), "copied history, no PR")],
    }
    out_boxes = {"out1", "out2", "left"}

    # layout, top to bottom
    x_main, x_side = 0.15, 0.15 + BOX_W + 0.45
    width = x_side + BOX_W + 0.15
    gap, branch_gap, sep = 0.3, 0.44, 0.14
    title_off = PAD + LINE_H["title"] / 2                     # box top -> centre of its title row
    size = {k: box_rows(rows) for k, rows in boxes.items()}
    top, branches = {"files": 1.08}, []

    def bottom(k):
        return top[k] + size[k][1]

    def row_y(k, i):
        return top[k] + size[k][0][i]

    floor = 0.0                                               # bottom of the side box above
    for main, side, nxt in [("files", "out1", "kept"), ("kept", "out2", "tests"), ("tests", "code", "name")]:
        top[side] = max(bottom(main) + branch_gap / 2 - title_off, floor + sep)
        b = top[side] + title_off                             # the branch points at the side box's title
        branches.append((main, nxt, b))
        floor = bottom(side)
        top[nxt] = b + branch_gap / 2
    link_y = row_y("code", len(boxes["code"]) - 1)            # last row of the code box = linked by code
    top["pairs"] = max(bottom("name") + gap, link_y + 0.15 - size["pairs"][1] / 2)
    top["left"] = bottom("code") + gap
    top["order"] = bottom("pairs") + gap
    i_same = [row[0] for row in boxes["order"]].index("swatch:same")
    top["order"] += max(0.0, bottom("left") + sep - (row_y("order", i_same) - title_off))
    same_y = row_y("order", i_same)
    top["pr"] = same_y - title_off
    height = max(bottom(k) for k in boxes) + 0.15

    fig = plt.figure(figsize=(width, height))
    ax = fig.add_axes([0, 0, 1, 1])
    ax.set_xlim(0, width)
    ax.set_ylim(height, 0)
    ax.axis("off")
    ax.text(x_main, 0.3, "What each step of the method keeps, and what it leaves out", fontsize=11,
            fontweight="bold", color=PRIMARY, va="center")
    ax.text(x_main, 0.53, "Files per step: " + ", ".join(f"{r} (commit {commits[r]})" for r in repos)
            + "; Airflow's four Breeze unit-test groups added up", fontsize=8, color=SECONDARY, va="center")
    ax.text(x_main, 0.71, "Names in code font are flags: every file left out is listed with its flag in "
            "data/filtered_out.csv", fontsize=8, color=SECONDARY, va="center")
    for k, rows in boxes.items():
        draw_box(ax, x_side if k in out_boxes | {"code", "pr"} else x_main, top[k], rows, out=k in out_boxes)
    for x, k in ((x_main, "files"), (x_side, "out1")):        # number column heads, once per column of boxes
        for i, r in enumerate(repos):
            ax.text(number_x(x, i, len(repos)), top[k] - 0.05, r, fontsize=7, color=SECONDARY, fontweight="bold",
                    ha="right", va="bottom")

    mid = x_main + BOX_W / 2
    for main, nxt, b in branches:
        arrow(ax, (mid, bottom(main)), (mid, top[nxt]))
        arrow(ax, (mid, b), (x_side, b))
    arrow(ax, (mid, bottom("name")), (mid, top["pairs"]))
    if any(n("by_code")):                                     # linked by code -> joins the pairs
        lane, pairs_y = x_main + BOX_W + 0.225, top["pairs"] + size["pairs"][1] / 2
        arrow(ax, (x_side, link_y), (lane, link_y), (lane, pairs_y), (x_main + BOX_W, pairs_y))
    arrow(ax, (x_side + BOX_W / 2, bottom("code")), (x_side + BOX_W / 2, top["left"]))
    arrow(ax, (mid, bottom("pairs")), (mid, top["order"]))
    arrow(ax, (x_main + BOX_W, same_y), (x_side, same_y))
    for ext in ("png", "pdf"):
        fig.savefig(f"{out_base}.{ext}", dpi=200, facecolor="#ffffff")
    plt.close(fig)


def main():
    ap = argparse.ArgumentParser(description="RQ1 summary table and figures per repository.")
    ap.add_argument("--data", default="data", help="folder with the mine.py CSV files, default data")
    ap.add_argument("--figures", default="figures", help="folder for the figures, default figures")
    ap.add_argument("--repos", default="repo", help="folder with the clones (stage counts), default repo")
    args = ap.parse_args()

    summary = {repo: summarise(args.data, names) for repo, names in REPOS.items()}
    columns = ["repo"] + list(next(iter(summary.values())))
    out_csv = os.path.join(args.data, "summary_by_repo.csv")
    with open(out_csv, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=columns)
        w.writeheader()
        for repo, row in summary.items():
            w.writerow({"repo": repo, **{k: "" if v is None else v for k, v in row.items()}})

    print(f"{'repo':10} {'tests':>6} {'linked':>7} {'pairs':>6}   {'before':>12} {'same':>13} {'after':>12}")
    for repo, r in summary.items():
        linked = r["linked_by_name"] + r["linked_by_code"]
        cells = [f"{r[o]:,} ({r[o + '_pct']:.0f}%)" for o in ORDERS]
        print(f"{repo:10} {r['tests']:>6,} {linked:>7,} {r['pairs']:>6,}   {cells[0]:>12} {cells[1]:>13} {cells[2]:>12}")
    print(f"\nSaved {out_csv}")

    os.makedirs(args.figures, exist_ok=True)
    for name, total, unit, parts, title, subtitle in [
            ("rq1_linking", "tests", "test files", LINK_PARTS, "How many test files could be linked to a module?",
             "Share of test files, by the step that linked each one to the module it tests"),
            ("rq1_order", "pairs", "pairs", ORDER_PARTS, "When was the test file added, compared with its module?",
             "Share of test–module pairs, by the commit that first added each file (commit ancestry)")]:
        out_base = os.path.join(args.figures, name)
        plot_shares(summary, total, unit, parts, title, subtitle, out_base)
        plot_shares(summary, total, unit, parts, title, subtitle, out_base, column=True)
        print(f"Saved {out_base}.png/.pdf and {out_base}_col.png/.pdf")

    # main-branch order vs the order after looking inside the pull request of the 'same' pairs (step 5)
    rows, labels, unknowns = {}, {}, []
    for repo, r in summary.items():
        unknown = r["same"] - sum(r[f"same_inside_pr_{o}"] for o in ORDERS)      # copied history or no PR order
        rows[repo + " pr"] = {"pairs": r["pairs"], "before": r["before"] + r["same_inside_pr_before"],
                              "same": r["same_inside_pr_same"] + unknown,
                              "after": r["after"] + r["same_inside_pr_after"], "unclear": r["unclear"]}
        labels[repo + " pr"] = (repo, f"{r['pairs']:,} pairs")
        unknowns.append(f"{repo} {unknown:,}")
    out_base = os.path.join(args.figures, "rq1_order_pr")
    plot_shares(rows, "pairs", "pairs", ORDER_PARTS, "Order after looking inside the pull request",
                "Share of test–module pairs: 'same' pairs split by the commits of their pull request",
                out_base, labels=labels,
                note="Not checkable, kept in 'same': " + ", ".join(unknowns)
                     + " (no PR number, file not in the PR, copied history)")
    plot_shares(rows, "pairs", "pairs", ORDER_PARTS, "", "", out_base, labels=labels, column=True)
    print(f"Saved {out_base}.png/.pdf and {out_base}_col.png/.pdf")

    heads = {r["repo"]: r["head"] for r in read(os.path.join(args.data, "repo_info.csv"))}
    clones = {repo: os.path.join(args.repos, STEP1[repo]["clone"]) for repo in REPOS}
    missing = [c for c in clones.values() if not os.path.isdir(c)]
    if missing:
        print(f"Stage counts skipped: no clone at {', '.join(missing)}")
        return
    found = {repo: count_stages(repo, names, args.data, clones[repo], heads[STEP1[repo]["clone"]])
             for repo, names in REPOS.items()}
    counts = {repo: c for repo, (c, _) in found.items()}
    out_csv = os.path.join(args.data, "stage_counts.csv")
    with open(out_csv, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["step", "stage", "flag"] + list(counts))
        for key, step, stage, flag in STAGES:
            w.writerow([step, stage, flag] + [c[key] for c in counts.values()])
    out_left = os.path.join(args.data, "filtered_out.csv")
    with open(out_left, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["repo", "step", "flag", "path", "detail"])
        for repo, (_, dropped) in found.items():
            w.writerows([repo, *row] for row in sorted(dropped))

    print(f"\nleft out   {'flag':16}" + "".join(f"{repo:>11}" for repo in counts) + "   meaning")
    for flag in LEFT_OUT:                                     # the first STAGES row with the flag holds its total
        key, step, stage = next((k, st, sg) for k, st, sg, fl in STAGES if fl == flag)
        print(f"step {step:5} {flag:16}" + "".join(f"{c[key]:>11,}" for c in counts.values()) + f"   {stage.strip()}")
    for repo, (c, dropped) in found.items():                 # every file is in a pair or in filtered_out.csv
        sign = "=" if c["files"] == c["pairs"] + len(dropped) else "!= (CHECK)"
        print(f"{repo}: {c['files']:,} files in the test folders {sign} {c['pairs']:,} in pairs + "
              f"{len(dropped):,} left out")
    out_base = os.path.join(args.figures, "stage_counts")
    plot_stages(counts, {repo: heads[STEP1[repo]["clone"]][:8] for repo in REPOS}, out_base)
    print(f"Saved {out_csv}, {out_left}, {out_base}.png and {out_base}.pdf")


if __name__ == "__main__":
    main()
