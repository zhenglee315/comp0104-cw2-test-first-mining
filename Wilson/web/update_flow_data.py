"""Build the offline Flow Explorer from bounded, real pinned-source replays.

This is a sample demonstration of discovery, not a second RQ1 analysis. It only
lists local Git trees and reads the selected source blobs. No history traversal,
production matching, timing computation or object fetching is performed.
"""

from __future__ import annotations

import ast
from collections import defaultdict
from collections.abc import Mapping
from datetime import UTC, datetime
from fnmatch import fnmatchcase
import json
from pathlib import Path, PurePosixPath
import re
import subprocess
import sys
from tempfile import NamedTemporaryFile

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from COMMON.tools_match import MatchTreeSitter
from COMMON.tools_pattern import MatchPattern
from COMMON.tools_repo import RepoControl
from Wilson.scripts.repository_analysis import _language_extensions, _normalize_languages, _rq1_paths


WILSON_DIR = Path(__file__).resolve().parents[1]
_MAX_SAMPLES = 4
_EXCERPT_LINES = 18
_CATEGORIES = ("both", "pattern", "tree_sitter")


def _literal_settings(path):
    """Read current main.py configuration without importing or running it."""
    root = ast.parse(path.read_text(encoding="utf-8"))
    calls = [node for node in ast.walk(root) if isinstance(node, ast.Call)
             and isinstance(node.func, ast.Name) and node.func.id == "RepositoryAnalysis"]
    if len(calls) != 1:
        raise ValueError("Expected one RepositoryAnalysis configuration in main.py")
    keywords = {kw.arg: kw.value for kw in calls[0].keywords}
    defaults = {"repo": None, "repo_path": "", "revision": "HEAD", "languages": None,
                "patterns": (), "test_folders": (".",)}
    return {key: ast.literal_eval(keywords[key]) if key in keywords else default
            for key, default in defaults.items()}


def _archive_hints(wilson_dir):
    """Archived candidates nominate paths only; never use their old detector flags as results."""
    path = wilson_dir / "results/origin/test_discovery_files.html"
    if not path.is_file():
        return {}, {}
    try:
        text = path.read_text(encoding="utf-8")
        match = re.search(r'<script[^>]*type="application/json"[^>]*>(.*?)</script>', text, re.S)
        if not match:
            return {}, {}
        payload = json.loads(match.group(1))
        by_repo = defaultdict(dict)
        for record in payload.get("files", []):
            hint = record.get("modes", {}).get("included", {}).get("source")
            if hint in _CATEGORIES:
                by_repo[record["repo"]][record["path"]] = hint
        return dict(by_repo), payload.get("pins", {})
    except (OSError, UnicodeError, ValueError, KeyError, TypeError, AttributeError):
        return {}, {}


def _path_context(path):
    file = PurePosixPath(path)
    filename = bool(MatchTreeSitter.TEST_FILE_PATTERN.search(file.stem))
    dirs = [part for part in file.parts[:-1] if part.lower() in MatchTreeSitter.TEST_DIRS]
    return {"testContext": filename or bool(dirs), "matchedTestFilePattern": filename,
            "matchedTestDirs": dirs}


def _rank(path, allowed):
    file = PurePosixPath(path)
    return (not allowed(path), file.suffix.lower() != ".py", file.stem == "__init__",
            len(path), path)


def _choose_paths(paths, hints, negative_hints, raw_matcher, allowed):
    """Choose at most four sample paths without scanning any source blobs."""
    picked = []
    eligible = {path for path in paths if MatchTreeSitter.supports_path(path) or raw_matcher.matches_name(path)}
    for category in _CATEGORIES:
        available = [path for path, hint in hints.items() if hint == category and path in eligible
                     and path not in picked]
        if available:
            picked.append(min(available, key=lambda p: _rank(p, allowed)))
            continue
        # No archived/cached path hint in this category. Nominate paths by names
        # and context only; the actual replay may classify them differently.
        if category in {"both", "pattern"}:
            available = [p for p in eligible if p not in picked and raw_matcher.matches_name(p)]
        else:
            available = [p for p in eligible if p not in picked and MatchTreeSitter.supports_path(p)
                         and not raw_matcher.matches_name(p) and _path_context(p)["testContext"]]
        if available:
            picked.append(min(available, key=lambda p: _rank(p, allowed)))
    if len(picked) < _MAX_SAMPLES:
        negative = [path for path in negative_hints if path in eligible and path not in picked]
        if not negative:
            negative = [p for p in eligible if p not in picked and p not in hints
                        and not _path_context(p)["testContext"] and not raw_matcher.matches_name(p)]
        if negative:
            picked.append(min(negative, key=lambda p: _rank(p, allowed)))
    # Small or unusual repositories might have no naming/context hits at all.
    if len(picked) < 2:
        picked.extend(sorted(eligible - set(picked), key=lambda p: _rank(p, allowed))[:2-len(picked)])
    return picked[:_MAX_SAMPLES]


def _syntax_lines(scanner, path, source, record):
    """Find display anchors using the actual scanner's context/name/assertion helpers.

    This only annotates the excerpt. The detector flags and candidate functions
    come exclusively from scan_file(), never from the display annotations.
    """
    language = record["language"]
    if language == "unknown" or record.get("parse_error") or record.get("non_runnable_reason"):
        return []
    try:
        root, _ = scanner._parse_source(language, source)
        stack = [(root, None)]
        candidates = []
        context = _path_context(path)["testContext"]
        while stack:
            node, active = stack.pop()
            if node.is_error or node.is_missing:
                continue
            intact = not node.has_error
            call = scanner._call_parts(node) if intact and node.type in scanner.CALL_NODES else None
            if intact and (node.type in scanner.FUNCTION_NODES or node.type in scanner.CALL_NODES):
                match = scanner._test_name(node, path, context, call)
                if match is not None:
                    name, strong = match
                    active = len(candidates)
                    candidates.append({"name": name, "strong": strong,
                                       "declaration": node.start_point.row + 1, "assertions": []})
            if active is not None and intact:
                if (node.type == "assert_statement" or call is not None and (
                        scanner.ASSERTION_PATTERN.match(call[0].split(".")[-1])
                        or call[0] in {"pytest.raises", "pytest.warns"})):
                    candidates[active]["assertions"].append(node.start_point.row + 1)
            stack.extend((child, active) for child in reversed(node.named_children))
        verified = [c for c in candidates if (c["strong"] or c["assertions"]) and c["name"] in record["test_functions"]]
        if verified:
            # Prefer a short contiguous excerpt with the checked declaration and assertion.
            entry = min(verified, key=lambda c: (not c["assertions"], abs(
                c["assertions"][0] - c["declaration"]) if c["assertions"] else 0, c["declaration"]))
            return [entry["declaration"], *entry["assertions"]]
        weak = [c for c in candidates if not c["strong"] and not c["assertions"]]
        if weak:
            return [weak[0]["declaration"]]
        return []
    finally:
        # Parser recovery temporarily adjusts offsets; match the scan_file cleanup.
        scanner._original_source = None
        scanner._parser_edits = ()


def _excerpt(path, source, scanner=None, record=None):
    lines = source.decode("utf-8", errors="replace").splitlines()
    if not lines:
        return {"path": path, "startLine": 1, "lines": []}
    highlights = []
    if scanner is not None and record is not None:
        try:
            highlights = _syntax_lines(scanner, path, source, record)
        except (ValueError, RuntimeError, UnicodeError, RecursionError):
            pass
    if not highlights and record is not None and record.get("parse_error"):
        error = re.search(r"\b(\d+):\d+\b", record["parse_error"])
        if error and 1 <= int(error[1]) <= len(lines):
            highlights = [int(error[1])]
    # Prefer actual declaration/verification anchors. When none exists, omit
    # boilerplate comments and show the first real source lines without highlights.
    if highlights:
        anchor = min(highlights)
        first = max(1, anchor - 2)
        if len(highlights) > 1 and min(highlights[1:]) >= first + _EXCERPT_LINES:
            # Long setup bodies: show the assertion itself, rather than claiming
            # the visible declaration alone was sufficient for detection.
            anchor = min(highlights[1:])
            first = max(1, anchor - 3)
    else:
        first = next((i for i, line in enumerate(lines, 1)
                      if line.strip() and not line.lstrip().startswith(("#", "//", "/*", "*", "*/"))), 1)
    first = min(first, max(1, len(lines) - _EXCERPT_LINES + 1))
    return {"path": path, "startLine": first, "lines": [
        {"number": i, "text": lines[i-1], "highlight": i in highlights}
        for i in range(first, min(len(lines) + 1, first + _EXCERPT_LINES))
    ]}


def _sample(controller, oid, path, scoped_matcher, raw_matcher, allowed, modes=None):
    file = PurePosixPath(path)
    scoped_match = scoped_matcher.matches_name(path)
    without_language = raw_matcher.matches_name(path)
    context = _path_context(path)
    context["eligibleUnderConfiguredLanguage"] = allowed(path)
    if modes is not None:
        context["cachedModes"] = {mode: {"present": path in records, "rq1Selected": path in selected}
                                  for mode, (records, selected) in modes.items()}
    language = MatchTreeSitter.LANGUAGES.get(file.suffix.lower(), "unknown")
    sample = {
        "path": path, "language": language, "languageAllowed": allowed(path),
        "grammarSupported": MatchTreeSitter.supports_path(path),
        "patternMatch": scoped_match, "patternMatchWithoutLanguage": without_language,
        "matchedPatterns": [pattern for pattern in scoped_matcher.patterns if fnmatchcase(file.name, pattern)],
        "matchedFolders": [root for root in scoped_matcher.test_folders
                           if root == "." or raw_matcher._inside(path, root)],
        "context": context, "scopeModes": context.get("cachedModes"),
        "available": False, "parseError": None, "testFunctions": None, "treeSitterMatch": None,
        "fileStatus": None, "discoverySource": None, "excerpt": {"path": path, "startLine": None, "lines": []},
    }
    try:
        # controller is explicitly local-only. The OID came from the pinned ls-tree.
        source = controller._git_bytes("cat-file", "blob", oid)
    except (OSError, subprocess.CalledProcessError):
        sample["error"] = "Source blob is unavailable locally at this pinned revision."
        return sample
    sample["available"] = True
    if not sample["grammarSupported"] and not scoped_match:
        sample["error"] = "No supported grammar or eligible filename pattern; not scanned."
        sample["excerpt"] = _excerpt(path, source)
        return sample
    scanner = MatchTreeSitter(path=path, content=source)
    try:
        record = scanner.scan_file(include_imports=False, match_pattern=scoped_matcher.matches_name)
    except (ValueError, RuntimeError, UnicodeError, RecursionError) as exc:
        sample["error"] = f"Sample scanner did not complete: {exc}"
        sample["excerpt"] = _excerpt(path, source)
        return sample
    sample.update(
        language=record["language"], patternMatch=bool(record.get("pattern_match")),
        treeSitterMatch=bool(record["test_functions"]), testFunctions=record["test_functions"],
        parseError=record.get("parse_error"), fileStatus=MatchTreeSitter._file_status(record),
        discoverySource=MatchTreeSitter.discovery_source(record),
        excerpt=_excerpt(path, source, scanner, record),
    )
    if record.get("non_runnable_reason"):
        sample["nonRunnableReason"] = record["non_runnable_reason"]
    if record.get("recovered_with"):
        sample["recoveredWith"] = record["recovered_with"]
    return sample


def _setting(settings, name, path, default):
    if isinstance(settings, Mapping):
        repo_name = path.parent.name if path.name == "upstream.git" else path.stem
        return settings.get(name, settings.get(repo_name, default))
    return settings


def _local_specs(wilson_dir, settings):
    root = wilson_dir.parent
    selection = settings["repo"]
    if isinstance(selection, dict):
        chosen = selection
    elif settings["repo_path"]:
        path = Path(settings["repo_path"])
        name = selection if isinstance(selection, str) else (path.parent.name if path.name == "upstream.git" else path.stem)
        chosen = {name: path}
    else:
        names = [selection] if isinstance(selection, str) else list(selection or ())
        if not names:
            names = sorted(p.parent.name for p in root.glob("data/*/upstream.git") if p.is_dir())
        chosen = {name: root / "data" / name / "upstream.git" for name in names}
    for name, repo_path in chosen.items():
        path = Path(repo_path)
        if not path.is_absolute():
            path = root / path
        yield {
            "name": name, "path": path, "revision": _setting(settings["revision"], name, path, "HEAD"),
            "patterns": _setting(settings["patterns"], name, path, ()),
            "test_folders": _setting(settings["test_folders"], name, path, (".",)),
            "modes": None, "hints": {}, "negative": (),
        }


def _cached_specs(analysis):
    if analysis.repository_results is None:
        raise ValueError("The provided analysis has no cached repository results.")
    for name, result in analysis.repository_results.items():
        all_modes = (analysis.exclusion_comparison_results or {}).get(name, {})
        modes = {mode: ({r["path"] for r in mode_result.records}, set(_rq1_paths(mode_result)))
                 for mode, mode_result in all_modes.items()}
        if not modes:
            modes = {"active": ({r["path"] for r in result.records}, set(_rq1_paths(result)))}
        baseline = all_modes.get("included", result)
        hints = {r["path"]: source for r in baseline.records if (source := MatchTreeSitter.discovery_source(r))}
        negative = [r["path"] for r in baseline.records if MatchTreeSitter._file_status(r) == "other_parsed"
                    and not _path_context(r["path"])["testContext"]]
        yield {"name": name, "path": result.repo_path, "revision": result.revision,
               "patterns": result.patterns, "test_folders": result.test_folders,
               "modes": modes, "hints": hints, "negative": negative}


def _repo_data(spec, languages, archived_hints=None, archive_pin=None):
    name, path, revision = spec["name"], spec["path"], spec["revision"]
    extensions = _language_extensions(languages)
    allowed = lambda path: extensions is None or PurePosixPath(path).suffix.lower() in extensions
    controller = RepoControl(repo_path=path, revision=revision, allow_fetch=False, exclude_folders=())
    # The direct name predicate includes the configured extension guard, exactly as
    # _source_tools does. A second matcher only exposes the counterfactual name hit.
    scoped = MatchPattern(repo_path=path, revision=revision, allow_fetch=False, exclude_folders=(),
                          patterns=spec["patterns"], test_folders=spec["test_folders"], extensions=extensions)
    raw = MatchPattern(repo_path=path, revision=revision, allow_fetch=False, exclude_folders=(),
                       patterns=scoped.patterns, test_folders=scoped.test_folders)
    data = {"name": name, "pin": None, "patterns": list(scoped.patterns),
            "testFolders": list(scoped.test_folders), "samples": [],
            "sampleSource": "cached-scan" if spec["modes"] is not None else
            "archived-path-hints" if archived_hints else "local-path-list"}
    try:
        data["pin"] = controller.pin_revision()
        paths = dict(controller._tree_blobs(regular_only=True))
    except (OSError, subprocess.CalledProcessError, RuntimeError) as exc:
        data["error"] = f"Local repository tree unavailable: {exc}"
        return data
    if archived_hints:
        data["archiveHintPin"] = archive_pin
    hints = spec["hints"] if spec["modes"] is not None else (archived_hints or {})
    picked = _choose_paths(paths, hints, spec["negative"], raw, allowed)
    for file in picked:
        sample = _sample(controller, paths[file], file, scoped, raw, allowed, spec["modes"])
        sample["nominationSource"] = ("cached-record" if spec["modes"] is not None and (
            file in hints or file in spec["negative"]) else "archived-path-hint" if file in hints else "local-path-list")
        data["samples"].append(sample)
    return data


def _code_excerpt(root, relative, owner, functions, blocks=None, highlight=()):
    """Select actual code ranges by AST name and stable text anchors."""
    try:
        source = (root / relative).read_text(encoding="utf-8")
        lines = source.splitlines()
        tree = ast.parse(source)
        body = next(n.body for n in tree.body if isinstance(n, ast.ClassDef) and n.name == owner) if owner else tree.body
        nodes = [next(n for n in body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == fn)
                 for fn in functions]
        if blocks is None:
            chosen = {i for node in nodes for i in range(node.lineno, node.end_lineno + 1)}
        else:
            chosen = set()
            for fn_index, start_anchor, end_anchor in blocks:
                node = nodes[fn_index]
                start = next(i for i in range(node.lineno, node.end_lineno + 1) if start_anchor in lines[i-1])
                end = next(i for i in range(start, node.end_lineno + 1) if end_anchor in lines[i-1])
                chosen.update(range(start, end + 1))
        selected = sorted(chosen)
        return {"path": relative, "startLine": selected[0], "available": True,
                "lines": [{"number": i, "text": lines[i-1], "highlight": any(token in lines[i-1] for token in highlight)}
                          for i in selected]}
    except (OSError, UnicodeError, SyntaxError, StopIteration, ValueError, IndexError):
        return {"path": relative, "startLine": None, "available": False, "lines": []}


def _snippets(root):
    """Expose live implementation excerpts, not hand-written pseudocode."""
    repo_analysis = "Wilson/scripts/repository_analysis.py"
    scanner = "COMMON/tools_match.py"
    repo = "COMMON/tools_repo.py"
    def excerpt(path, owner, functions, blocks=None, highlight=()):
        return _code_excerpt(root, path, owner, functions, blocks, highlight)
    return {
        "language": excerpt(repo_analysis, None, ["_language_extensions", "_source_tools"],
                           [(0, "def _language_extensions", 'in languages}'),
                            (1, "extensions = _language_extensions", "path_filter=MatchTreeSitter.supports_path)")],
                           ["extensions = _language_extensions", "extensions=extensions", "in languages}", "path_filter"]),
        "pattern": excerpt("COMMON/tools_pattern.py", "MatchPattern", ["matches_name"], highlight=[
            "file.suffix.lower()", "self._inside", "fnmatchcase"]),
        "syntaxContext": excerpt(scanner, "MatchTreeSitter", ["_scan_tree"],
                                 [(0, "file = Path(path)", "language = self.LANGUAGES")],
                                 ["test_context", "self.TEST_DIRS"]),
        "syntaxTest": excerpt(scanner, "MatchTreeSitter", ["_test_name"],
                              [(0, "annotated =", "return name, False"),
                               (0, "if test_context and call", "return title[1:-1], True")],
                              ["if annotated", "if test_context", "return name,", "return title", "TEST_CALLS"]),
        "syntaxAssert": excerpt(scanner, "MatchTreeSitter", ["_scan_tree"],
                                [(0, "if intact and (node.type", "verified.add(active_test)"),
                                 (0, "if active_test is not None and", "stack.extend"),
                                 (0, "return imports,", "return imports,")],
                                ["_test_name", "strong_evidence", "ASSERTION_PATTERN", "pytest.raises",
                                 "assert_statement", "return imports"]),
        "union": excerpt(scanner, "MatchTreeSitter", ["_file_status", "discovery_source"],
                         highlight=["non_runnable_reason", "parse_error", 'return "test_candidates"', 'return "both"']),
        "scope": excerpt(repo_analysis, None, ["_rq1_paths"],
                         highlight=["_file_status", "non_unit", "continue", "paths[record"]),
        "breeze": excerpt("COMMON/scope_breeze.py", None, ["inspect_breeze_scope"],
                          [(0, 'for group in ("INTEGRATION_CORE"', '"reason": f"Breeze')],
                          ["expected_guard", "for group in", "--ignore-glob", "roots is None", "roots & dirs"]),
        "runner": excerpt("COMMON/scope_python.py", None, ["inspect_runner_ignores"],
                          highlight=["ordinary", "tox", "ignore", "conflict", "retain", "rules"]),
        "readAssertions": excerpt(repo, "RepoTestAnalysis", ["_read_assertions"],
                                  [(0, "for path, text in self._read_sources", 'tests = sources.pop("python"'),
                                   (0, "for path, text in tests.items()", "for p, text in self._read_sources(referenced"),
                                   (0, "for call in calls:", 'call.update(module="", candidate_module=path, reason="Local declaration unverified")'),
                                   (0, 'if tests := sources.pop("jvm"', "return assertions")],
                                  ["assertion_targets", "production_bindings", "if head in names", "collect_jvm_assertions",
                                   "collect_web_assertions", "No assertion matcher"]),
        "matchDecision": excerpt(repo, "RepoTestAnalysis", ["_match"],
                                 [(0, "for call in calls:", "needs_review |= bool"),
                                  (0, "if len(targets) > 1:", "bool(targets) and not incomplete_methods")],
                                 ['targets.add(module)', 'incomplete_methods.add(method)', '"Multiple modules"',
                                  '"Matched"', '"Review required"', '"Ambiguous"', '"Unmatched"']),
        "origin": excerpt("COMMON/rq1_origin.py", None, ["collect_origin_results", "_group"],
                          [(0, "sha, old_path = ", "results[test, excluded] = _unresolved"),
                           (1, "assertions = checks.read", "edges = _edges")],
                          ["sha, old_path", "checks.read", "_future_checks", "_exclude_test_dependencies",
                           "assertion_revision", "declaration_revision", "origin._match", "_edges"]),
        "timing": excerpt("COMMON/tools_history.py", "GitFileHistory", ["compare_additions"],
                          highlight=["test_sha == module_sha", "_is_ancestor", 'return "Unclear"']),
        "prTiming": excerpt("COMMON/rq1_pr_timing.py", "PRTiming", ["_verify_equivalence", "_annotate_groups", "annotate"],
                            [(0, 'if self._ancestor(parent, head):', 'commit_count=int'),
                             (1, 'for edge in group:', 'edge["pr_adjusted_timing"] = edge["pr"]["timing"].title()'),
                             (2, 'by_squash = defaultdict', 'self._prepare(by_squash)')],
                            ["_ancestor", "^{tree}", "merge-base", "main_delta", "pr_delta", 'edge["timing"] != "Same"', "verified_head",
                             'edge["pr_adjusted_timing"]', '{"before", "after"}']),
        "prAcquisition": excerpt("COMMON/rq1_pr_timing.py", "PRTiming", ["_candidate", "_prepare"],
                                 [(0, 'def _candidate', 'return self._unavailable(squash, "no_ref"'),
                                  (1, 'if self.mode != "fetch"', 'self.refs[number] = fetched[number]')],
                                 ["_PR_NUMBER", "fetch_pr_refs", "_acquisition_attempted", 'self.mode != "fetch"']),
        "prTrace": excerpt("COMMON/rq1_pr_timing.py", "PRTiming", ["_trace", "_pair"],
                           [(0, "trace = GitFileHistory", 'origins[path] = info'),
                            (1, 't_sha, m_sha =', 'module_add_commit=m_sha')],
                           ["lower_bound", "_ancestor", 'status="origin_unverified"', 'status="verified"']),
        "aggregate": excerpt(repo, "RepoTestAnalysis", ["_file_timing"], highlight=[
            'return "Mixed"', "not match.complete", 'return "Unresolved"', 'return "Unclear"', "labels.pop"]),
    }


def refresh_flow_data(analysis=None, *, wilson_dir=WILSON_DIR):
    """Refresh flow_data.js from cached records or a few local pinned source files."""
    wilson_dir = Path(wilson_dir).resolve()
    if analysis is not None:
        languages = analysis.languages
        specs = _cached_specs(analysis)
        hints, archive_pins = {}, {}
    else:
        settings = _literal_settings(wilson_dir / "scripts/main.py")
        languages = _normalize_languages(settings["languages"])
        specs = _local_specs(wilson_dir, settings)
        hints, archive_pins = _archive_hints(wilson_dir)
    repos = [_repo_data(spec, languages, hints.get(spec["name"]), archive_pins.get(spec["name"]))
             for spec in specs]
    payload = {
        "generatedAt": datetime.now(UTC).isoformat(), "configuredLanguages": list(languages) if languages else None,
        "replayKind": "local-pinned-source", "scopePolicy": "no-folder-exclusions",
        "replayNote": ("Detector flags are freshly computed for these selected local source files at their pins, "
                       "without folder exclusions or pytest-item filtering. Archived categories only nominate files. "
                       "Later matching and timing are rule excerpts, not computed sample results."),
        "repos": repos, "snippets": _snippets(wilson_dir.parent),
    }
    output = wilson_dir / "web/flow_data.js"
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with NamedTemporaryFile(mode="w", encoding="utf-8", newline="\n", dir=output.parent,
                                prefix=".flow_data.", suffix=".tmp", delete=False) as stream:
            temporary = Path(stream.name)
            stream.write("window.RQ1_FLOW_DATA = ")
            json.dump(payload, stream, ensure_ascii=True, allow_nan=False, separators=(",", ":"))
            stream.write(";\n")
        temporary.replace(output)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    print(f"[Wilson web] Updated {output} ({sum(len(repo['samples']) for repo in repos)} sample files).", flush=True)
    return payload


if __name__ == "__main__":
    refresh_flow_data()
