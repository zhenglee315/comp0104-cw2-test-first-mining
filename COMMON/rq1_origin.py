"""Resolve the assertions in the first Git version of each selected test file."""

from collections import OrderedDict, defaultdict
from copy import copy
from dataclasses import asdict, dataclass
from functools import cache
from pathlib import PurePosixPath
import ast
import hashlib
import json
import os
import posixpath
import subprocess
import sys

from .rq1_python import index_python_modules, module_symbol_head, production_bindings
from .performance_metrics import counter
from .tools_match import MatchTreeSitter
from .tools_repo import RepoTestAnalysis, _MissingLocalBlobs, _TestModuleMatch


@dataclass
class OriginResult:
    test_path: str
    test_sha: str
    match: _TestModuleMatch
    modules: list[dict]


def _unresolved(test_path, sha, reason):
    match = _TestModuleMatch("Review required", [], [], [], False, reason)
    return OriginResult(test_path, sha, match, [])


class _MissingSource(RuntimeError):
    pass


class _OriginAnalysis(RepoTestAnalysis):
    """Use the shared matchers. A missing input cannot prove a unique historical target."""

    def _read_sources(self, paths, blobs):
        requested = set(paths)
        remaining = requested.copy()
        try:
            for path, source in super()._read_sources(requested, blobs):
                remaining.discard(path)
                yield path, source
        except _MissingLocalBlobs as exc:
            raise _MissingSource(f"Historical source unavailable: {exc}") from exc
        if remaining:
            raise _MissingSource("Historical source unavailable: " + min(remaining))


class _OriginChecks:
    """Share immutable JVM declaration lists across historical revisions in one run."""

    def __init__(self):
        self.jvm_cache = OrderedDict()
        self.scanner = MatchTreeSitter(contents=[])

    def release_old_declarations(self):
        # Keep all declarations needed by a single replay (including its forward
        # checks), then bound memory when scanning thousands of distinct commits.
        while len(self.jvm_cache) > 65536:
            self.jvm_cache.popitem(last=False)

    def jvm(self, origin, tests):
        from .rq1_jvm import _declarations, _parse, check_jvm_test_sources

        files = {p: oid for p, oid in origin._module_blobs.items() if origin._family(p) == "jvm"}
        keys = {p: (oid, PurePosixPath(p).suffix.lower()) for p, oid in files.items()}
        missing = {key: p for p, key in keys.items() if key not in self.jvm_cache}
        for path, source in origin._read_sources(missing.values(), files):
            root = _parse(self.scanner, path, source)
            self.jvm_cache[keys[path]] = tuple(_declarations(self.scanner, root)) if root is not None else ()
        declarations = defaultdict(dict)
        for path, key in keys.items():
            self.jvm_cache.move_to_end(key)
            for name, members in self.jvm_cache[key]:
                declarations[name].setdefault(path, set()).update(members)
        gradle = dict(origin._read_sources(origin._gradle_blobs.keys(), origin._gradle_blobs))
        return check_jvm_test_sources(self.scanner, tests, declarations, gradle_sources=gradle)

    def web(self, origin, tests):
        from .rq1_web import _imports, _parse, _resolve_relative, collect_web_assertions

        needed = set()
        for path, source in tests.items():
            root = _parse(self.scanner, path, source)
            if root is not None:
                for module, _ in _imports(self.scanner, root).values():
                    target = _resolve_relative(path, module, origin._module_blobs)
                    if target:
                        needed.add(target)
        # Keep all path names for ambiguity checks across test files. Read only the
        # contents of unambiguous relative imports required by this group.
        production = dict.fromkeys((p for p in origin._module_blobs if origin._family(p) == "web"), "")
        production.update(origin._read_sources(needed, origin._module_blobs))
        return collect_web_assertions(tests, production)

    def read(self, origin, paths, family):
        if family in {"jvm", "web"}:
            tests = dict(origin._read_sources(paths, origin._test_blobs))
            return self.jvm(origin, tests) if family == "jvm" else self.web(origin, tests)
        return origin._read_assertions(paths)


def _by_line(rows):
    grouped = defaultdict(list)
    for row in rows:
        grouped[row["line"]].append(row)
    return grouped


def _checked_symbol_exists(path, symbol, modules, bindings):
    head = module_symbol_head(path, symbol, modules)
    names, members, _ = bindings
    if head not in names:
        return False
    parts = symbol.split(".")
    for i in range(len(parts) - 1, 0, -1):
        if path in modules.get(".".join(parts[:i]), ()):
            tail = parts[i:]
            return len(tail) == 1 or (len(tail) == 2 and tail[1] in members.get(head, ()))
    return False


def _qualified_jvm_imports(path, text):
    # Require an explicit source-level owner for a class that did not yet exist.
    # A wildcard or a simple unqualified name resolved by a later classpath is insufficient.
    from .rq1_jvm import _join, _parse, _walk

    scanner = MatchTreeSitter(contents=[])
    tree = _parse(scanner, path, text)
    return {_join(item["module"], item["symbol"]) for node in _walk(tree) if node.type in scanner.IMPORT_NODES
            for item in scanner._scan_imports(node)} if tree is not None else set()


def _origin_tree(lineage, revision):
    entries = lineage._git("ls-tree", "-rz", "--full-tree", revision).split(b"\0")
    tree = {}
    for entry in entries:
        if entry:
            metadata, raw_path = entry.split(b"\t", 1)
            mode, _, _ = metadata.split()
            tree[os.fsdecode(raw_path)] = mode
    return tree


def _forward_history(origin, lineage, prospects):
    if not prospects:
        return {}, {}
    histories = lineage.trace_files(sorted(prospects))
    tree = _origin_tree(lineage, origin.revision)
    allowed = {}
    for path, history in histories.items():
        birth = history["sha"]
        if not birth or history.get("origin_path") != path:
            continue
        if not lineage.has_single_regular_addition(path, birth):
            continue
        if lineage.compare_additions(origin.revision, birth) != "Before":
            continue
        # An existing non-production file, symlink or submodule can shadow a name.
        if any(str(p) in tree for p in (PurePosixPath(path), *PurePosixPath(path).parents)):
            continue
        allowed[path] = history
    return allowed, tree


def _package_allows_new_module(source, child_name):
    """Accept declarations with no dynamic lookup or binding that could supply the child."""
    try:
        body = ast.parse(source).body
    except (ValueError, SyntaxError, UnicodeError, RecursionError):
        return False
    for node in body:
        if isinstance(node, ast.Pass) or isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant):
            continue
        if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and node.name not in {
            "__getattr__", child_name
        } and not node.decorator_list:
            continue
        return False
    return True


def _forward_python_checks(origin, overlay, future, tree, competing):
    # Include paths filtered out of the production index when checking for an
    # original competing import. A later install layout must not hide an older file.
    available = index_python_modules(p for p in tree if p.endswith(".py") or PurePosixPath(p).name in {
        "pyproject.toml", "setup.py", "setup.cfg"})
    bindings = {p: production_bindings(source, p) for p, source in overlay._read_sources(future, overlay._module_blobs)}
    package_cache = {}
    symlink_names = {PurePosixPath(p).name for p, mode in tree.items() if mode in {b"120000", b"160000"}}

    def permitted(row):
        path, symbol = row["module"], row["symbol"]
        if not _checked_symbol_exists(path, symbol, overlay.modules, bindings[path]):
            return False
        parts = symbol.split(".")
        # Standard-library imports already have a plausible implementation before
        # an identically named repository module is introduced.
        if parts[0] in sys.stdlib_module_names or symlink_names.intersection(parts[:-1]):
            return False
        for end in range(1, len(parts)):
            name = ".".join(parts[:end])
            if path in overlay.modules.get(name, ()):
                stem = "/".join(parts[:end])
                if competing(path, (stem + ".py", stem + "/__init__.py")):
                    return False
            old_paths = available.get(name, ())
            if not old_paths:
                continue
            if len(old_paths) != 1 or path in overlay.modules.get(name, ()):
                return False
            package = old_paths[0]
            if not package.endswith("/__init__.py") or package not in origin._module_blobs:
                return False
            key = package, parts[end]
            if key not in package_cache:
                text = dict(origin._read_sources([package], origin._module_blobs))[package]
                package_cache[key] = _package_allows_new_module(text, parts[end])
            if not package_cache[key]:
                return False
        return True
    return permitted


def _web_shadowing(origin, overlay, open_paths, tree, future, scanner, competing):
    from .rq1_web import WEB_EXTENSIONS, _imports, _parse, _resolve_relative

    all_paths = tree.keys() | overlay._module_blobs.keys()
    blocked = defaultdict(set)
    for path, source in origin._read_sources(open_paths, origin._test_blobs):
        root = _parse(scanner, path, source)
        if root is None:
            continue
        for specifier, _ in _imports(scanner, root).values():
            projected = _resolve_relative(path, specifier, overlay._module_blobs)
            if projected in future:
                stem = posixpath.normpath(posixpath.join(posixpath.dirname(path), specifier))
                if tree.get(stem) in {b"120000", b"160000"} or _resolve_relative(path, specifier, all_paths) != projected:
                    blocked[path].add(projected)
                if PurePosixPath(stem).suffix.lower() not in WEB_EXTENSIONS:
                    suffixes = tuple(p for ext in WEB_EXTENSIONS for p in (stem + ext, stem + "/index" + ext))
                    alternatives = competing(projected, suffixes)
                    if any(p in suffixes for p in alternatives):
                        blocked[path].add(projected)
    return blocked


def _replace_open_checks(original, replacements, historical, future, permitted, revision):
    """Accept every new operand of an assertion together, preserving previously verified operands."""
    updated, accepted = [], set()
    replay_lines = _by_line(replacements)
    for line, existing in _by_line(original).items():
        rows = replay_lines.get(line, [])
        later = [r for r in rows if r["module"] in future]
        old = {(r["module"], r["symbol"]) for r in existing if r["module"]}
        retained = {(r["module"], r["symbol"]) for r in rows if r["module"] in historical}
        open_check = any(not r["module"] for r in existing)
        unresolved_candidate = any(r.get("candidate_module") and
                                   not r["candidate_module"].endswith("/__init__.py") for r in existing)
        verified = (later and open_check and old == retained and not unresolved_candidate
                    and all(r["module"] in historical or r["module"] in future for r in rows)
                    and all(not r.get("reexported_from") and not r.get("writer_call_line") and permitted(r)
                            for r in later))
        if verified:
            for row in later:
                row.update(declaration_revision=revision, origin_reference="forward_reference")
                accepted.add(row["module"])
            updated.extend(rows)
        else:
            updated.extend(existing)
    return updated, accepted


def _record_unverified_forward_checks(assertions, replay, later_paths):
    """Preserve an auditable clue without marking a competing declaration as verified."""
    for test, methods in replay.items():
        for name, rows in methods.items():
            proposals = defaultdict(set)
            for row in rows:
                if row["module"] in later_paths:
                    proposals[row["line"]].add(row["module"])
            for row in assertions.get(test, {}).get(name, ()):
                candidates = proposals.get(row["line"])
                if not row["module"] and candidates:
                    row["unverified_later_paths"] = sorted(candidates)
                    row.setdefault("reason", "A later declaration failed the original binding or lineage checks.")


def _future_checks(origin, pin, checks, assertions, family, lineage):
    """Resolve still-open birth assertions with uniquely bound, subsequently created declarations.

    The test, fixtures, Gradle settings and every existing declaration stay at birth.
    Later files are considered solely as evidence for otherwise unresolved original checks.
    """
    open_paths = {p for p, methods in assertions.items()
                  if any(not row["module"] for rows in methods.values() for row in rows)}
    if not open_paths or family not in {"python", "web", "jvm"} or origin.revision == pin.revision:
        return {}
    extra = {p: oid for p, oid in pin._module_blobs.items()
             if p not in origin._module_blobs and pin._family(p) == family}
    if not extra:
        return {}
    overlay = copy(origin)
    overlay._module_blobs = origin._module_blobs | extra
    # Preserve every historical import ambiguity. Introduce only previously unseen names.
    if family == "python":
        overlay.modules = {name: paths for name, paths in pin.modules.items()
                           if name not in origin.modules and all(p in extra for p in paths)} | origin.modules
    replay = checks.read(overlay, open_paths, family)
    prospects = {r["module"] for methods in replay.values() for rows in methods.values()
                 for r in rows if r["module"] in extra}
    future, tree = _forward_history(origin, lineage, prospects)
    if not future:
        _record_unverified_forward_checks(assertions, replay, extra)
        return {}

    @cache
    def competing(path, suffixes):
        return lineage.competing_paths_since(origin.revision, path, suffixes)

    python_check = _forward_python_checks(origin, overlay, future, tree, competing) if family == "python" else None
    jvm_owners = set()
    excluded_jvm_names = set()
    jvm_imports = {}
    web_shadowing = _web_shadowing(origin, overlay, open_paths, tree, future, checks.scanner, competing) if family == "web" else {}
    if family == "jvm":
        jvm_imports = {p: _qualified_jvm_imports(p, text) for p, text in origin._read_sources(open_paths, origin._test_blobs)}
        for p, oid in origin._module_blobs.items():
            if origin._family(p) == "jvm":
                jvm_owners.update(name for name, _ in checks.jvm_cache[oid, PurePosixPath(p).suffix.lower()])
        excluded_jvm_names = {PurePosixPath(p).stem for p in tree if p not in origin._module_blobs
                              and origin._family(p) == "jvm"}

    # Evaluate the whole proposal before changing any evidence; a missing object
    # during optional forward verification leaves the historical read intact.
    proposals = []
    verified = set()
    for path, methods in replay.items():
        def permitted(row):
            if python_check is not None:
                return python_check(row)
            if family == "jvm":
                owner = row["symbol"].rpartition(".")[0]
                type_name = PurePosixPath(row["module"]).stem
                return (owner not in jvm_owners and not excluded_jvm_names.intersection(owner.split("."))
                        and bool(jvm_imports[path].intersection({owner, row["symbol"]}))
                        and not competing(row["module"], (type_name + ".java", type_name + ".scala")))
            return row["module"] not in web_shadowing.get(path, ())

        for name, rows in methods.items():
            merged, added = _replace_open_checks(
                assertions.get(path, {}).get(name, []), rows, origin._module_blobs, future, permitted, pin.revision)
            if added:
                proposals.append((path, name, merged))
                verified.update(added)
    for path, name, merged in proposals:
        assertions[path][name] = merged
    _record_unverified_forward_checks(assertions, replay, extra)
    return {p: future[p] for p in verified}


def _edges(sha, targets, lineage, future):
    historical_paths = sorted(set(targets) - future.keys())
    origins = lineage.trace_files_at(sha, historical_paths) | future
    unresolved = [p for p in historical_paths if not origins[p]["sha"]]
    witnesses = lineage.historical_parent_presence(sha, unresolved) if unresolved else {}
    edges = {}
    for path in targets:
        info = origins[path]
        module_sha = info["sha"] or ""
        timing = lineage.compare_additions(sha, module_sha) if module_sha else "History unresolved"
        edge = {"module_path": path, "test_add_commit": sha, "module_add_commit": module_sha,
                "timing": timing, "history_note": info["note"], "module_origin_path": info.get("origin_path") or ""}
        if path in witnesses:
            edge.update(timing="After", order_witness={"commit": witnesses[path], "path": path, "known_origin": sha},
                        history_note=info["note"] + " The module already existed in the test introduction's parent.")
        edges[path] = edge
    return edges


def _exclude_test_dependencies(assertions, origin, pin, scanner, trace, test_lineages):
    """A checked declaration in another selected test cannot supply a production target."""
    from .rq1_web import _parse, _walk

    rows = [row for methods in assertions.values() for calls in methods.values() for row in calls]
    nominated = {path for row in rows for path in (row["module"], row.get("candidate_module"))}
    for test in assertions:
        nominated.update(origin._modules_by_stem.get((origin._family(test), origin.tests[test]), ()))
    # Trace only candidate production declarations. Timing reuses these results.
    histories = trace.trace_files_at(origin.revision, nominated & origin._module_blobs.keys())
    excluded = set()
    inspect = set()
    for path, info in histories.items():
        selected = test_lineages.get((info["sha"], info["origin_path"]))
        if not selected:
            continue
        if path in selected and origin._module_blobs[path] == pin._test_blobs.get(path):
            # Same lineage, path and contents as the selected test.
            excluded.add(path)
        else:
            # A rename or edit can turn production code into a test. Require a test
            # declaration or framework call in the version that supplied this target.
            inspect.add(path)
    for path, source in origin._read_sources(inspect, origin._module_blobs):
        root = _parse(scanner, path, source)
        if root is None:
            continue
        for node in _walk(root):
            if node.type not in scanner.FUNCTION_NODES and node.type not in scanner.CALL_NODES:
                continue
            call = scanner._call_parts(node) if node.type in scanner.CALL_NODES else None
            if scanner._test_name(node, path, True, call):
                excluded.add(path)
                break
    for row in rows:
        if row.get("candidate_module") in excluded:
            row["test_dependency"] = row.pop("candidate_module")
        if row["module"] in excluded:
            row.update(test_dependency=row["module"], module="")
        if not row["module"] and row.get("test_dependency"):
            row["reason"] = "The checked declaration belongs to another selected test file."
    for stem in {(origin._family(path), PurePosixPath(path).stem) for path in excluded}:
        origin._modules_by_stem[stem] = [p for p in origin._modules_by_stem[stem] if p not in excluded]


def _group(analysis, checks, trace, sha, group, include_timing, test_lineages, cache_status=None):
    historical_paths = {old for old, _, _ in group}
    origin = _OriginAnalysis(analysis.repo_name, analysis._control.repo_path, sha, test_paths=historical_paths,
                             remote=analysis._control.remote, allow_fetch=analysis._control.allow_fetch,
                             production_include_folders=analysis.production_include_folders,
                             auto_detect_production_modules=analysis.auto_detect_production_modules)
    results = {}
    families = defaultdict(list)
    for old, test, excluded in group:
        families[origin._family(old)].append((old, test, excluded))
    for family, files in families.items():
        try:
            if family not in {"python", "web", "jvm"}:
                raise _MissingSource(f"No historical assertion matcher for {family}.")
            if family == "python":
                origin._add_declared_python_roots()
            assertions = checks.read(origin, {p for p, _, _ in files}, family)
            try:
                future = _future_checks(origin, analysis, checks, assertions, family, trace)
            except (_MissingSource, subprocess.CalledProcessError):
                # Later evidence is optional. The original snapshot evidence is still available.
                if cache_status is not None:
                    cache_status["complete_read"] = False
                future = {}
            _exclude_test_dependencies(assertions, origin, analysis, checks.scanner, trace, test_lineages)
            for methods in assertions.values():
                for rows in methods.values():
                    for row in rows:
                        row["assertion_revision"] = sha
                        if row["module"]:
                            row.setdefault("declaration_revision", sha)
                            row.setdefault("origin_reference", "same_revision")
            matches = {(test, excluded): origin._match(old, assertions.get(old), excluded)
                       for old, test, excluded in files}
            targets = {p for match in matches.values() for p in match.targets}
            edges = _edges(sha, targets, trace, future) if include_timing else {}
            for old, test, excluded in files:
                match = matches[test, excluded]
                # A shared module can be checked by multiple tests introduced
                # in the same commit. Preserve each historical test path on a
                # separate edge for PR-level timing and audit evidence.
                results[test, excluded] = OriginResult(
                    old, sha, match,
                    [{**edges[p], "test_origin_path": old} for p in match.targets] if include_timing else [])
        except (RuntimeError, subprocess.CalledProcessError) as exc:
            if cache_status is not None:
                cache_status["complete_read"] = False
            for old, test, excluded in files:
                results[test, excluded] = _unresolved(old, sha, str(exc))
    return results


def _origin_cache_key(analysis, selections, history, include_timing):
    """Key the *whole* selected and production context, not just a birth SHA.

    Forward evidence and test dependency classification also depend on the
    pinned snapshot, all retained paths, configuration and test lineages.
    Hash once so every per-commit cache lookup does not hash the large index.
    """
    from .tools_json import normalize_json
    value = {
        "repo": analysis.repo_name, "pin": analysis.revision,
        "remote": analysis._control.remote, "allowFetch": analysis._control.allow_fetch,
        "productionIncludes": analysis.production_include_folders,
        "autoDetectProduction": analysis.auto_detect_production_modules,
        "tests": analysis.tests, "testBlobs": analysis._test_blobs,
        "productionBlobs": analysis._module_blobs, "modules": analysis.modules,
        "fixtureBlobs": analysis._fixture_blobs, "packagingBlobs": analysis._packaging_blobs,
        "gradleBlobs": analysis._gradle_blobs, "selections": selections,
        "history": history, "includeTiming": include_timing,
    }
    return hashlib.sha256(json.dumps(normalize_json(value), sort_keys=True, ensure_ascii=True,
                                    separators=(",", ":")).encode()).hexdigest()


def _origin_complete(result, include_timing):
    """Cache only successful, fully evidenced replay results, never review/error states."""
    if (result.match.complete is not True or result.match.status not in {"Matched", "Multiple modules"}
            or not result.match.targets or not all(isinstance(p, str) for p in result.match.targets)):
        return False
    if include_timing:
        return (sorted(edge.get("module_path", "") for edge in result.modules) == sorted(result.match.targets)
                and all(edge.get("timing") in {"Before", "Same", "After", "Unclear"}
                        for edge in result.modules))
    return not result.modules


def _encode_origin_group(results, include_timing):
    if not results or not all(_origin_complete(result, include_timing) for result in results.values()):
        return None
    from .evidence_cache import contains_retryable_evidence
    payload = [{"test": test, "excluded": sorted(excluded), "result": asdict(result)}
               for (test, excluded), result in sorted(results.items(), key=lambda item: (item[0][0], sorted(item[0][1])))]
    return None if contains_retryable_evidence(payload) else payload


def _decode_origin_group(payload, sha, group, include_timing):
    """Reject unexpected keys, shapes, pins, paths or incomplete evidence."""
    expected = {(test, frozenset(excluded)): old for old, test, excluded in group}
    if not isinstance(payload, list) or len(payload) != len(expected):
        return None
    results = {}
    try:
        for item in payload:
            if set(item) != {"test", "excluded", "result"} or not isinstance(item["excluded"], list):
                return None
            key = (item["test"], frozenset(item["excluded"]))
            value = item["result"]
            if (key not in expected or key in results or set(value) != {"test_path", "test_sha", "match", "modules"}
                    or value["test_sha"] != sha or value["test_path"] != expected[key]):
                return None
            match = value["match"]
            if (set(match) != {"status", "targets", "candidates", "evidence", "complete", "reason"}
                    or not isinstance(match["reason"], str)
                    or not all(isinstance(match[name], list) for name in ("targets", "candidates", "evidence"))
                    or not all(isinstance(row, dict) for row in match["evidence"])
                    or not all(isinstance(path, str) for path in match["candidates"])
                    or not isinstance(value["modules"], list)
                    or not all(isinstance(edge, dict) for edge in value["modules"])):
                return None
            result = OriginResult(value["test_path"], value["test_sha"], _TestModuleMatch(**match), value["modules"])
            if not _origin_complete(result, include_timing):
                return None
            results[key] = result
    except (KeyError, TypeError, ValueError):
        return None
    return results if set(results) == set(expected) else None


def collect_origin_results(analysis, selections, history, *, include_timing=True, cache_dir=None):
    """Replay introductions of files in the pinned cohort, applying the supplied method exclusions.

    Later declarations are evidence from the pin, not a complete inventory of
    transient modules or third-party dependencies used by arbitrary deployments.
    """
    keys = {(path, frozenset(excluded)) for paths in selections.values() for path, excluded in paths.items()}
    by_commit = defaultdict(list)
    test_lineages = defaultdict(set)
    results = {}
    for test, excluded in sorted(keys):
        info = history.get(test) or {}
        sha, old_path = info.get("sha"), info.get("origin_path")
        if sha and old_path:
            by_commit[sha].append((old_path, test, excluded))
            test_lineages[sha, old_path].add(test)
        else:
            reason = "Test introduction or original path unresolved. " + info.get("note", "")
            results[test, excluded] = _unresolved(old_path or "", sha or "", reason.strip())
    checks = _OriginChecks()
    trace = analysis._control.file_history
    cache = None
    context = None
    if cache_dir is not None and not analysis._control.allow_fetch:
        # Offline replay is deterministic only for this exact object/ref
        # inventory and analysis implementation; no cache for fetch-capable
        # origin replay or unsupported Git storage.
        from .evidence_cache import DiskEvidenceCache
        try:
            cache = DiskEvidenceCache.create(analysis._control.repo_path, cache_dir, "origin")
            if cache is not None:
                context = _origin_cache_key(analysis, selections, history, include_timing)
        except (OSError, RuntimeError, TypeError, ValueError):
            cache = None
    pending = []
    loaded = False
    for sha, group in by_commit.items():
        inputs = {"context": context, "sha": sha,
                  "group": [(old, test, sorted(excluded)) for old, test, excluded in group]}
        if cache is not None:
            cached = _decode_origin_group(cache.load(inputs), sha, group, include_timing)
            if cached is not None:
                results.update(cached)
                loaded = True
                counter("origin_cache_hits")
                continue
            counter("origin_cache_misses")
        status = {"complete_read": True}
        try:
            computed = _group(analysis, checks, trace, sha, group, include_timing, test_lineages,
                              cache_status=status if cache is not None else None)
            results.update(computed)
            if cache is not None and status["complete_read"]:
                encoded = _encode_origin_group(computed, include_timing)
                if encoded is not None:
                    pending.append((inputs, encoded))
        except (RuntimeError, subprocess.CalledProcessError) as exc:
            for old, test, excluded in group:
                results[test, excluded] = _unresolved(old, sha, str(exc))
        checks.release_old_declarations()
    if cache is not None:
        if not cache.still_current():
            # Repository evidence changed during replay. Do not return a mixture
            # of cached and newly observed states or write mixed-state results.
            if loaded:
                counter("origin_cache_invalidations")
                return collect_origin_results(analysis, selections, history, include_timing=include_timing)
        else:
            for inputs, payload in pending:
                if cache.store(inputs, payload):
                    counter("origin_cache_writes")
    return results
