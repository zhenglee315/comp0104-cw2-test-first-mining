"""Use changes to an assertion and its target to corroborate a test-to-module link."""

from __future__ import annotations

import ast
from collections import defaultdict
from contextlib import contextmanager
from dataclasses import dataclass
from functools import lru_cache
import logging
import os
from pathlib import Path, PurePosixPath
import re
import subprocess

from .git_remote import git_object_env, resolve_remote


_FUNCTION = (ast.FunctionDef, ast.AsyncFunctionDef)
_COMMIT = re.compile(rb"[0-9a-f]{40,64}")
_MAX_CHANGED_FILES = 32
_MAX_CHANGES_PER_PAIR = 8


def _tree(source):
    if not source or len(source) > 1_000_000:
        return None
    try:
        return ast.parse(source)
    except (SyntaxError, ValueError, RecursionError):
        return None


def _imported_classes(tree):
    """Only accept one unconditional module-level binding for each imported name."""
    bindings = defaultdict(list)
    for node in tree.body:
        if isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            for alias in node.names:
                if alias.name == "*":
                    return {}
                bindings[alias.asname or alias.name].append((node.module, alias.name))
        elif isinstance(node, (*_FUNCTION, ast.ClassDef)):
            bindings[node.name].append(None)
        else:
            for child in ast.walk(node):
                if isinstance(child, ast.Name) and isinstance(child.ctx, (ast.Store, ast.Del)):
                    bindings[child.id].append(None)
                elif isinstance(child, ast.alias):
                    if child.name == "*":
                        return {}
                    bindings[child.asname or child.name.split(".")[0]].append(None)
    return {name: values[0] for name, values in bindings.items() if len(values) == 1 and values[0]}


def _simple_access(expression):
    """Return the actual receiver/member of a single, literal-valued check."""
    if isinstance(expression, ast.Compare):
        if len(expression.ops) != 1 or not isinstance(expression.comparators[0], ast.Constant):
            return None
        expression = expression.left
    if isinstance(expression, ast.Call):
        if expression.keywords or any(not isinstance(arg, ast.Constant) for arg in expression.args):
            return None
        expression = expression.func
    attrs = []
    while isinstance(expression, ast.Attribute):
        attrs.append(expression.attr)
        expression = expression.value
    if not isinstance(expression, ast.Name) or not attrs:
        return None
    if len(attrs) == 1 or (len(attrs) == 2 and attrs[0] in {"name", "value"}):
        return expression.id, attrs[-1]
    return None


@dataclass(frozen=True)
class _Check:
    method: str
    receiver: str
    member: str
    imported: tuple[str, str] | None
    signature: str
    line: int
    argument: bool


def _checks(tree):
    """Describe simple assertions; refuse patched tests and re-bound receivers."""
    from .rq1_python import qualified, static_imports
    imports = _imported_classes(tree)
    aliases = static_imports(tree.body, "")
    tests = [(node, "") for node in tree.body]
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and not node.decorator_list:
            tests.extend((child, node.name + ".") for child in node.body)
    for test, prefix in tests:
        if not isinstance(test, _FUNCTION) or not test.name.startswith("test"):
            continue
        if test.decorator_list:
            continue
        patch_aliases = {name for name, binding in imports.items() if binding in
                         {("unittest.mock", "patch"), ("mock", "patch"), ("unittest", "mock")}}
        if any(isinstance(node, ast.Name) and node.id in patch_aliases | {"mock", "mocker", "patch", "monkeypatch"}
               or isinstance(node, ast.Attribute) and node.attr in {"patch", "patch_object", "setattr"}
               for node in ast.walk(test)):
            continue
        args = {arg.arg for arg in ast.walk(test.args) if isinstance(arg, ast.arg)}
        rebound = {n.id for n in ast.walk(test) if isinstance(n, ast.Name)
                   and isinstance(n.ctx, (ast.Store, ast.Del))}
        rebound.update(n.asname or n.name.split(".")[0] for n in ast.walk(test) if isinstance(n, ast.alias))
        rebound.update(n.name for n in ast.walk(test) if isinstance(n, ast.ExceptHandler))
        rebound.update(n.name for n in ast.walk(test) if n is not test and isinstance(n, (*_FUNCTION, ast.ClassDef)))
        for statement in test.body:
            # The exception being raised is the observed value; the class passed to
            # pytest.raises is the expectation and must not supply the subject.
            if isinstance(statement, ast.With) and len(statement.items) == len(statement.body) == 1:
                context = statement.items[0].context_expr
                raised = statement.body[0]
                if (isinstance(context, ast.Call) and qualified(context.func, aliases) == "pytest.raises"
                        and not any(isinstance(n, ast.Name) and n.id in args | rebound for n in ast.walk(context.func))
                        and isinstance(raised, ast.Raise) and isinstance(raised.exc, ast.Call)
                        and isinstance(raised.exc.func, ast.Name) and not raised.cause
                        and not raised.exc.keywords and all(isinstance(arg, ast.Constant) for arg in raised.exc.args)):
                    name = raised.exc.func.id
                    if name in imports and name not in args | rebound:
                        yield _Check(prefix + test.name, name, "<raise>", imports[name],
                                     ast.dump(statement), statement.lineno, False)
                continue
            access = _simple_access(statement.test) if isinstance(statement, ast.Assert) else None
            if not access:
                continue
            receiver, member = access
            if receiver not in rebound:
                yield _Check(prefix + test.name, receiver, member,
                             None if receiver in args else imports.get(receiver),
                             ast.dump(statement.test), statement.lineno, receiver in args)


def _members(tree, owner):
    classes = [node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == owner]
    from .rq1_python import _bound_names

    if len(classes) != 1 or any(owner in set(_bound_names(statement)) for statement in
                                tree.body[tree.body.index(classes[0]) + 1:]):
        return {}
    # A directly raised imported class can be checked even when the class body
    # has no methods (a common exception declaration).
    declarations = {"<raise>": tuple(map(ast.dump, classes[0].bases))}
    for child in classes[0].body:
        if isinstance(child, _FUNCTION):
            body = child.body[1:] if ast.get_docstring(child, clean=False) is not None else child.body
            declarations[child.name] = (ast.dump(child.args), tuple(map(ast.dump, body)))
        elif isinstance(child, (ast.Assign, ast.AnnAssign)):
            targets = child.targets if isinstance(child, ast.Assign) else [child.target]
            for target in targets:
                if isinstance(target, ast.Name):
                    declarations[target.id] = ast.dump(child)
    return declarations


@dataclass
class _Probe:
    check: _Check
    row: dict
    owner: str
    qualified: str
    module: str
    fixture: bool


def _historical_fixture(probe, tree):
    """Check the historical fixture still returned the same imported owner."""
    from .rq1_python import fixture_scope, static_imports

    path = probe.row["fixture_path"]
    local = fixture_scope(tree.body, path, static_imports(tree.body, path))
    binding = local.get(probe.check.receiver)
    return bool(binding and binding[0] == probe.qualified)


@dataclass
class _NativeCheck:
    test: str
    module: str
    row: dict
    assertion: bytes


def _native_checks(test, methods, read, oid, candidates):
    """Restrict the additional audit to identified targets in mixed or partial files."""
    rows = [r for entries in methods.values() for r in entries]
    modules = {r["module"] for r in rows}
    if not modules - {""} or len(modules) == 1 and all(methods.values()):
        return
    source = read(oid)
    if not source or len(source) > 1_000_000:
        return
    lines = source.splitlines()
    for row in rows:
        if row.get("gradle_project_dir"):
            # The single-file historical replay cannot verify the build at that revision.
            continue
        module, line = row["module"], row["line"]
        name = row["symbol"].rsplit(".", 1)[-1]
        if not module or not name.isidentifier() or not 0 < line <= len(lines):
            continue
        statement = lines[line - 1].strip().rstrip(b";")
        if (not re.match(rb"^(?:(?:Assert|Assertions|Predef)\.)?(?:assert|expect)\w*\s*\(", statement)
                or not statement.endswith(b")") or b";" in statement):
            continue
        # Keep only a direct call in the observed position. Comparing to an
        # expected value produced by a second module does not corroborate it.
        tested_call = rb"(?:[\w$]+\.)*" + re.escape(name.encode()) + rb"\s*\("
        actual = re.match(rb"^(?:(?:Assert|Assertions|Predef)\.)?(?:expect|assert|assertThat|"
                          rb"assertTrue|assertFalse|assertNull|assertNotNull)\s*\(\s*" + tested_call, statement)
        if not actual:
            literal = rb'(?:-?\d+(?:\.\d+)?|true|false|null|"[^"\\]*")'
            actual = re.match(rb"^(?:(?:Assert|Assertions)\.)?assert(?:Equals|NotEquals|Same|NotSame)"
                              rb"\s*\(\s*" + literal + rb"\s*,\s*" + tested_call, statement)
        if actual:
            candidates[test][module].append(_NativeCheck(test, module, row, b"".join(statement.split())))


def _implementation(scanner, path, source, symbol):
    """Tokenize the uniquely declared member's body, ignoring comments and formatting."""
    from .rq1_jvm import _TYPE_NODES, _walk, _parse

    root = _parse(scanner, path, source)
    if root is None:
        return None
    parts = symbol.split(".")
    bodies = []
    for node in _walk(root):
        if node.type not in {"method_declaration", "method_definition", "function_declaration",
                             "function_definition", "variable_declarator"}:
            continue
        if scanner._text(node.child_by_field_name("name")) != parts[-1]:
            continue
        parent = node.parent
        while parent and parent.type not in _TYPE_NODES and parent.type != "class":
            if parent.type in {"block", "statement_block", "function_declaration", "method_declaration",
                               "arrow_function", "method_definition", "function_definition"}:
                break
            parent = parent.parent
        if parent is not None and (len(parts) < 2 or scanner._text(parent.child_by_field_name("name")) != parts[-2]):
            continue
        body = node.child_by_field_name("body") or node.child_by_field_name("value")
        if body is None:
            continue
        tokens = []
        pending = [body]
        while pending:
            token = pending.pop()
            if "comment" in token.type:
                continue
            if token.child_count:
                pending.extend(reversed(token.children))
            elif token.type != ";":
                tokens.append(token.text)
        bodies.append(tuple(tokens))
    return bodies[0] if len(bodies) == 1 else None


def _verify_native(scanner, sha, probes, sources):
    """Confirm the historical assertion with the existing language-specific matcher."""
    old_test, new_test, old_module, new_module = sources
    before, after = b"".join(old_test.split()), b"".join(new_test.split())
    added = [p for p in probes if p.assertion not in before and p.assertion in after]
    if not added:
        return
    test, module = added[0].test, added[0].module
    from .rq1_jvm import collect_jvm_assertions
    from .rq1_web import collect_web_assertions

    analyze = collect_jvm_assertions if test.endswith((".java", ".scala")) else collect_web_assertions
    try:
        old_source, new_source = old_module.decode(), new_module.decode()
        source = new_test.decode()
    except UnicodeError:
        return
    keep = {p.row["function"] for p in added}
    history = analyze({test: source}, {module: new_source}, {test: keep}).get(test, {})
    lines = new_test.splitlines()
    for symbol in {p.row["symbol"] for p in added}:
        old = _implementation(scanner, module, old_source, symbol)
        new = _implementation(scanner, module, new_source, symbol)
        if not new or new == old:
            continue
        for p in (p for p in added if p.row["symbol"] == symbol):
            method = p.row["function"]
            for r in history.get(method, ()):
                if (r["module"] == module and r["symbol"] == symbol and 0 < r["line"] <= len(lines)
                        and b"".join(lines[r["line"] - 1].strip().rstrip(b";").split()) == p.assertion):
                    p.row.update(git_commit=sha, git_symbol=symbol, git_test_method=method,
                                 git_reason=f"Modified both existing files; added this verified check of "
                                            f"{symbol} and changed its implementation")
                    break


class GitDetailEvidence:
    """Look for matching changes in existing test files and production files.

    Inspect scoped test additions and edits independently of production changes.
    Also retain the eight latest small non-merge edits for each nominated pair.
    Historical blobs are fetched in batches from the selected Git remote.
    """

    def __init__(self, repo_path, revision, *, remote: str | None = None, allow_fetch: bool = True):
        self.repo_path = str(repo_path)
        self.revision = revision
        self.allow_fetch = allow_fetch
        self.remote = resolve_remote(self.repo_path, remote) if remote is not None else None
        self._env = git_object_env(allow_fetch) | {"GIT_OPTIONAL_LOCKS": "0"}

    @contextmanager
    def _blobs(self):
        args = ["git", "-C", self.repo_path, "cat-file", "--batch"]
        with subprocess.Popen(args, env=self._env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL) as git:
            @lru_cache(maxsize=48)
            def read(oid):
                if "\n" in oid:
                    return None
                git.stdin.write(os.fsencode(oid) + b"\n")
                git.stdin.flush()
                header = git.stdout.readline().split()
                if len(header) != 3 or header[1] not in {b"blob", b"tree", b"commit", b"tag"} or not header[2].isdigit():
                    return None
                size = int(header[2])
                if header[1] == b"blob" and size <= 1_000_000:
                    source = git.stdout.read(size)
                else:
                    source = None
                    while size:
                        size -= len(git.stdout.read(min(size, 64 * 1024)))
                git.stdout.read(1)
                return source

            try:
                yield read
            finally:
                read.cache_clear()
                git.stdin.close()

    def _changes(self, candidates):
        """Stream raw object IDs; work on small commits modifying both existing paths."""
        args = ["git", "-c", "core.quotePath=false", "-C", self.repo_path, "log", "--no-renames",
                "--no-merges", "--topo-order", "--raw", "--no-abbrev", "--format=%H", self.revision, "--"]
        wanted = set(candidates)
        wanted.update(mod for modules in candidates.values() for mod in modules)
        remaining = defaultdict(int)
        additions = set()
        with subprocess.Popen(args, env=self._env, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as git:
            sha = ""
            changes = {}
            size = 0
            for line in git.stdout:
                line = line.rstrip(b"\n")
                if _COMMIT.fullmatch(line):
                    if sha and size <= _MAX_CHANGED_FILES:
                        yield from self._eligible(sha, changes, candidates, remaining, additions)
                    sha, changes, size = line.decode("ascii"), {}, 0
                elif line.startswith(b":"):
                    size += 1
                    fields, _, raw_path = line.partition(b"\t")
                    path = os.fsdecode(raw_path)
                    if path in wanted:
                        _, _, old, new, status = fields.split()
                        if status == b"A":
                            # Earlier occurrences of a subsequently re-added path may be unrelated.
                            additions.add(path)
                        elif status == b"M":
                            changes[path] = (old.decode("ascii"), new.decode("ascii"))
            if git.wait():
                raise RuntimeError("Unable to enumerate complete Git history")
            if sha and size <= _MAX_CHANGED_FILES:
                yield from self._eligible(sha, changes, candidates, remaining, additions)

    @staticmethod
    def _eligible(sha, changes, candidates, remaining, additions):
        for test in (candidates.keys() & changes.keys()) - additions:
            for module in (candidates[test].keys() & changes.keys()) - additions:
                pair = (test, module)
                if remaining[pair] < _MAX_CHANGES_PER_PAIR:
                    remaining[pair] += 1
                    yield sha, candidates[test][module], changes[test], changes[module]

    def enrich(self, assertions, test_blobs, module_blobs, *, python_modules):
        """Attach Git evidence to the specific checked row before applying each mode's filters.

        Verify explicit imported Python subjects, rendered components and Java
        Truth checks against test edits. Joint changes can additionally corroborate
        qualified members and fixture bindings.
        """
        from .tools_match import MatchTreeSitter
        from .tools_history import GitFileHistory
        if not assertions:
            return
        scanner = MatchTreeSitter(contents=[])
        from .rq1_git_references import Reference, enrich_references

        candidates = defaultdict(lambda: defaultdict(list))
        references = defaultdict(list)
        # Static analysis has normally already read these snapshot tests. On a
        # cold clone, request only those containing eligible assertion evidence.
        current_tests = {}
        for test, methods in assertions.items():
            if test not in test_blobs:
                continue
            rows = [r for entries in methods.values() for r in entries]
            if test.endswith(".py"):
                if any(r.get("fixture") or not r["module"] and not r.get("candidate_module") for r in rows):
                    current_tests[test] = methods
            elif test.endswith((".java", ".scala", ".js", ".jsx", ".ts", ".tsx")):
                modules = {r["module"] for r in rows}
                if (any(r.get("evidence_kind") in {"google_truth", "rendered_screen"} for r in rows)
                        or modules - {""} and (len(modules) > 1 or not all(methods.values()))):
                    current_tests[test] = methods
        if not current_tests:
            return
        try:
            history = GitFileHistory(self.repo_path, self.revision, remote=self.remote, allow_fetch=self.allow_fetch)
        except (RuntimeError, ValueError) as error:
            for methods in current_tests.values():
                for rows in methods.values():
                    for row in rows:
                        row["git_detail_status"] = "Git history unavailable"
            logging.getLogger(__name__).warning("%s: Git detail unavailable (%s)", self.repo_path, error)
            return
        missing = history._prefetch(test_blobs[test] for test in current_tests)
        if missing:
            logging.getLogger(__name__).warning("%s: %d snapshot test blobs unavailable for Git detail",
                                                self.repo_path, len(missing))
        with self._blobs() as read:
            for test, methods in current_tests.items():
                if test_blobs[test] in missing:
                    for entries in methods.values():
                        for row in entries:
                            row["git_detail_status"] = "Snapshot test blob unavailable"
                    continue
                if test.endswith((".java", ".scala", ".js", ".jsx", ".ts", ".tsx")):
                    _native_checks(test, methods, read, test_blobs[test], candidates)
                    for rows in methods.values():
                        for row in rows:
                            kind = row.get("evidence_kind")
                            if (kind in {"google_truth", "rendered_screen"} and row.get("assertion_signature")
                                    and row["module"] in module_blobs and not row.get("gradle_project_dir")):
                                references[test].append(Reference(row, row["module"], row["symbol"], kind,
                                                                  row["assertion_signature"]))
                if not test.endswith(".py"):
                    continue
                rows = {(method, row["line"]): row for method, entries in methods.items() for row in entries
                        if row.get("fixture") or not row["module"] and not row.get("candidate_module")}
                if not rows:
                    continue
                source = read(test_blobs[test])
                if not source or len(source) > 1_000_000:
                    continue
                lines = source.splitlines()
                if not any(0 < n <= len(lines) and re.match(rb"\s*(?:assert\s+\w+\.\w+|with\s+)", lines[n - 1])
                           for _, n in rows):
                    continue
                tree = _tree(source)
                if tree is None:
                    continue
                for check in _checks(tree):
                    row = rows.get((check.method, check.line))
                    if row is None:
                        continue
                    fixture = bool(row.get("fixture") == check.receiver and check.argument and row["module"])
                    if fixture:
                        fixture_file = row.get("fixture_path", "")
                        if fixture_file not in {test, str(PurePosixPath(test).with_name("conftest.py"))}:
                            continue
                        module = row["module"]
                        # A verified fixture call stores the fully qualified owner and current member.
                        qualified, _, member = row["symbol"].rpartition(".")
                        if member != check.member or "." not in qualified:
                            continue
                        owner = qualified.rsplit(".", 1)[-1]
                    elif check.imported and not row["module"]:
                        namespace, owner = check.imported
                        paths = python_modules.get(namespace, ())
                        if len(paths) != 1:
                            continue
                        module, qualified = paths[0], namespace + "." + owner
                    else:
                        continue
                    if module not in module_blobs:
                        continue
                    candidates[test][module].append(_Probe(check, row, owner, qualified, module, fixture))

            # Validate every proposed receiver's local declaration at the research snapshot.
            @lru_cache(maxsize=512)
            def current_members(module, owner):
                tree = _tree(read(module_blobs[module]))
                return set(_members(tree, owner)) if tree else set()

            missing = history._prefetch(module_blobs[mod] for test, mods in candidates.items()
                                        if test.endswith(".py") for mod in mods)
            if missing:
                logging.getLogger(__name__).warning("%s: %d snapshot module blobs unavailable for Git detail",
                                                    self.repo_path, len(missing))
            for test, modules in list(candidates.items()):
                if not test.endswith(".py"):
                    continue
                for module, probes in list(modules.items()):
                    if module_blobs[module] in missing:
                        for p in probes:
                            p.row["git_detail_status"] = "Snapshot module blob unavailable"
                    supported = [p for p in probes if p.check.member in current_members(module, p.owner)]
                    for p in supported:
                        if not p.fixture:
                            symbol = p.qualified if p.check.member == "<raise>" else p.qualified + "." + p.check.member
                            references[test].append(Reference(p.row, module, symbol, "python",
                                                              p.check.signature, p.owner, p.check.member))
                    paired = [p for p in supported if p.check.member != "<raise>"]
                    if paired:
                        modules[module] = paired
                    else:
                        del modules[module]
                if not modules:
                    del candidates[test]
            if references:
                enrich_references(history, read, references, test_blobs, module_blobs)
            if not candidates:
                return

            # Stage the historical test versions first. Only assertions with an
            # actual change warrant fetching the corresponding production blobs.
            try:
                changes = list(self._changes(candidates))
            except RuntimeError as error:
                for modules in candidates.values():
                    for probes in modules.values():
                        for p in probes:
                            p.row["git_detail_status"] = str(error)
                logging.getLogger(__name__).warning("%s: Git detail unavailable (%s)", self.repo_path, error)
                return
            missing = history._prefetch(oid for _, _, delta, _ in changes for oid in delta)
            nominees = []
            fixture_specs = set()
            inspected = unavailable = 0
            for sha, probes, test_delta, module_delta in changes:
                sources = [None if oid in missing else read(oid) for oid in test_delta]
                if any(src is None for src in sources):
                    self._count(probes, "unavailable")
                    unavailable += 1
                    continue
                if isinstance(probes[0], _NativeCheck):
                    before, after = (b"".join(source.split()) for source in sources)
                    matched = [(p, ()) for p in probes if p.assertion not in before and p.assertion in after]
                else:
                    trees = [_tree(source) for source in sources]
                    if not all(trees):
                        self._count(probes, "unavailable")
                        unavailable += 1
                        continue
                    before, after = (list(_checks(tree)) for tree in trees)
                    matched = [(p, edits) for p in probes if (edits := self._assertion_edits(p, before, after))]
                    for p, edits in matched:
                        if p.fixture:
                            fixture_specs.update((sha if direction == "added" else sha + "^",
                                                  p.row["fixture_path"]) for direction, _, _ in edits)
                changed_probes = {id(p) for p, _ in matched}
                self._count([p for p in probes if id(p) not in changed_probes], "inspected")
                if matched:
                    nominees.append((sha, matched, test_delta, module_delta))
                else:
                    inspected += 1

            # ls-tree resolves fixture paths from local trees even when their
            # blob contents have never been downloaded. Group paths by revision.
            fixture_oids = self._fixture_oids(fixture_specs)
            module_oids = {oid for _, _, _, delta in nominees for oid in delta}
            missing = history._prefetch(module_oids | {oid for oid in fixture_oids.values() if oid})
            for sha, matched, test_delta, module_delta in nominees:
                pending = [(p, edits) for p, edits in matched if not p.row.get("git_commit")]
                if not pending:
                    continue
                probes = [p for p, _ in pending]
                sources = [None if oid in missing else read(oid) for oid in module_delta]
                if any(src is None for src in sources):
                    self._count(probes, "unavailable")
                    unavailable += 1
                    continue
                if isinstance(probes[0], _NativeCheck):
                    _verify_native(scanner, sha, probes, [*(read(oid) for oid in test_delta), *sources])
                    self._count(probes, "inspected")
                else:
                    old, new = (_tree(src) for src in sources)
                    if old is None or new is None:
                        self._count(probes, "unavailable")
                        unavailable += 1
                        continue
                    incomplete = []
                    for p, edits in pending:
                        absent = self._verify(sha, p, edits, read, fixture_oids, missing, old, new)
                        self._count([p], "unavailable" if absent else "inspected")
                        incomplete.append(absent)
                    if any(incomplete):
                        unavailable += 1
                        if all(incomplete):
                            continue
                inspected += 1
            if unavailable:
                logging.getLogger(__name__).warning(
                    "%s at %.12s: %d candidate Git diffs inspected, %d had unavailable or unreadable evidence",
                    Path(self.repo_path).name, self.revision, inspected, unavailable)

    @staticmethod
    def _count(probes, result):
        for p in probes:
            key = "git_diffs_" + result
            p.row[key] = p.row.get(key, 0) + 1

    def _fixture_oids(self, specs):
        by_revision = defaultdict(set)
        for rev, path in specs:
            by_revision[rev].add(path)
        oids = {}
        for revision, paths in by_revision.items():
            result = subprocess.run(
                ["git", "--literal-pathspecs", "-C", self.repo_path, "ls-tree", "-z", revision, "--", *sorted(paths)],
                env=self._env, capture_output=True)
            if result.returncode:
                for path in paths:
                    oids[revision, path] = None
                continue
            for item in result.stdout.split(b"\0"):
                header, _, name = item.partition(b"\t")
                fields = header.split()
                if len(fields) == 3 and fields[1] == b"blob":
                    oids[revision, os.fsdecode(name)] = fields[2].decode("ascii")
        return oids

    @staticmethod
    def _assertion_edits(probe, before, after):
        check = probe.check
        def related(other):
            if probe.fixture:
                return (other.argument and other.receiver == check.receiver and
                        other.method.rpartition(".")[0] == check.method.rpartition(".")[0])
            return (other.method == check.method and other.imported == check.imported
                    and other.member == check.member and other.signature == check.signature)

        old = {(c.method, c.member, c.signature) for c in before if related(c)}
        new = {(c.method, c.member, c.signature) for c in after if related(c)}
        return [(direction, method, member) for direction, edits in (("added", new - old), ("removed", old - new))
                for method, member, _ in sorted(edits)]

    @staticmethod
    def _verify(sha, probe, edits, read, fixture_oids, missing, old_module, new_module):
        owner = probe.owner
        old, new = _members(old_module, owner), _members(new_module, owner)
        unavailable = False
        for direction, method, member in edits:
            if old.get(member) == new.get(member) or member not in (new if direction == "added" else old):
                continue
            if probe.fixture:
                rev = sha if direction == "added" else sha + "^"
                key = rev, probe.row["fixture_path"]
                if key not in fixture_oids:  # The fixture file did not exist on this side.
                    continue
                oid = fixture_oids[key]
                binding = _tree(read(oid)) if oid and oid not in missing else None
                if binding is None:
                    unavailable = True
                    continue
                if not _historical_fixture(probe, binding):
                    continue
            probe.row.update(git_commit=sha, git_symbol=owner + "." + member,
                             git_test_method=method,
                             git_reason=f"Modified both existing files; {direction} a check of "
                                        f"{owner}.{member} and changed its declaration")
            if not probe.fixture:
                if not probe.row["module"]:
                    probe.row.update(git_match_basis="historical_coedit",
                                     git_check_side="commit" if direction == "added" else "parent")
                probe.row.pop("reason", None)
                probe.row.update(module=probe.module, symbol=probe.qualified + "." + member)
            return False
        return unavailable
