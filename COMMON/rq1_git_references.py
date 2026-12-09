"""Find checked references at test creation or in later test-only edits of a pinned history."""

from collections import defaultdict
from dataclasses import dataclass
from functools import lru_cache
import hashlib
import logging
import os
import subprocess

from .git_remote import git_object_env


def assertion_signature(node):
    """Hash syntax tokens, preserving literal values but ignoring layout and comments."""
    digest = hashlib.sha256()
    stack = [node]
    while stack:
        current = stack.pop()
        if "comment" in current.type:
            continue
        if current.child_count:
            stack.extend(reversed(current.children))
        else:
            token = current.text
            digest.update(len(token).to_bytes(4, "big"))
            digest.update(token)
    return digest.hexdigest()


@dataclass
class Reference:
    row: dict
    module: str
    symbol: str
    kind: str
    signature: str = ""
    owner: str = ""
    member: str = ""

    @property
    def key(self):
        return self.row["function"], self.module, self.symbol, self.kind, self.signature


_MAX_RECENT_TEST_EDITS = 8
_REGULAR = (b"100644", b"100755")


def _path_edits(history, targets, test_blobs, module_blobs):
    """Follow the pinned blob backwards on the first-parent chain, stopping at path reuse.

    A merge that changed the test can have several contributing parents. Stop
    there rather than attribute its assertions to one parent by assumption.
    Keep the current path's addition as well as its latest modifications.
    """
    tests = {test: test_blobs[test] for test in targets}
    current = {path: module_blobs[path] for paths in targets.values() for path in paths}
    older_lifetime = set()
    recent = defaultdict(list)
    additions = []
    args = ["git", "-C", history.repo_path, "log", "--first-parent",
            "--diff-merges=first-parent", "--root", "--no-renames", "--raw", "--no-abbrev", "-z",
            "--format=commit %H %P", history.revision, "--"]
    env = git_object_env(history.allow_fetch) | {"GIT_OPTIONAL_LOCKS": "0"}

    def collect(commit, parents, changes):
        # All paths here are still in their post-commit state until the second loop.
        for path, (old_mode, new_mode, old, new, status) in changes.items():
            if path not in tests:
                continue
            if len(parents) > 1 or tests[path] != new or new_mode not in _REGULAR:
                tests.pop(path)
                continue
            modules = {m: current[m] for m in targets[path] if not (m in older_lifetime and current[m])}
            if status == b"A":
                additions.append((commit, path, None, new, modules))
                tests.pop(path)
            elif status == b"M" and old_mode in _REGULAR:
                if len(recent[path]) < _MAX_RECENT_TEST_EDITS:
                    recent[path].append((commit, path, old, new, modules))
                tests[path] = old
            else:
                tests.pop(path)
        for path, (old_mode, _, old, _, status) in changes.items():
            if path in current:
                if status == b"A" or old_mode not in _REGULAR:
                    older_lifetime.add(path)
                current[path] = old if old_mode in _REGULAR else None

    def fields(stream):
        pending = b""
        while chunk := stream.read(64 * 1024):
            parts = (pending + chunk).split(b"\0")
            pending = parts.pop()
            yield from parts

    with subprocess.Popen(args, env=env, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as git:
        changes = {}
        commit, parents = None, []
        items = fields(git.stdout)
        for field in items:
            line = field.lstrip(b"\n")
            if line.startswith(b"commit "):
                if commit:
                    collect(commit, parents, changes)
                changes = {}
                _, commit, *parents = line.decode("ascii").split()
            elif line.startswith(b":"):
                raw_path = next(items, None)
                if raw_path is None:
                    raise RuntimeError("Truncated Git path record while reading test-reference history")
                path = os.fsdecode(raw_path)
                if path in tests or path in current:
                    old_mode, new_mode, old, new, status = line[1:].split()
                    changes[path] = old_mode, new_mode, old.decode("ascii"), new.decode("ascii"), status
        if git.wait():
            raise RuntimeError("Unable to enumerate test-reference history")
        if commit:
            collect(commit, parents, changes)
    return additions, [edit for edits in recent.values() for edit in reversed(edits)]


def enrich_references(history, read, references, test_blobs, module_blobs):
    """A checked binding must survive at the pin and be identifiable in the selected edit.

    The observation is not necessarily the earliest reference: first-parent
    traversal, renames and the bounded set of edits limit historical coverage.
    """
    from .rq1_git_detail import _checks, _members, _tree
    from .rq1_jvm import _parse, collect_jvm_assertions
    from .rq1_web import collect_web_assertions
    from .tools_match import MatchTreeSitter

    scanner = MatchTreeSitter(contents=[])

    try:
        targets = {test: {ref.module for ref in rows} for test, rows in references.items()}
        additions, modifications = _path_edits(history, targets, test_blobs, module_blobs)
    except RuntimeError as error:
        for refs in references.values():
            for ref in refs:
                ref.row["git_detail_status"] = str(error)
        logging.getLogger(__name__).warning("%s: %s", history.repo_path, error)
        return

    @lru_cache(maxsize=256)
    def members(oid, owner):
        tree = _tree(read(oid))
        return None if tree is None else _members(tree, owner)

    @lru_cache(maxsize=128)
    def native_source(path, oid):
        blob = read(oid)
        if blob is None:
            return None
        try:
            source = blob.decode()
        except UnicodeError:
            return None
        return source if _parse(scanner, path, source) is not None else None

    @lru_cache(maxsize=256)
    def checked(path, test_oid, target_oids):
        if not test_oid:
            return set()
        source = read(test_oid)
        if source is None:
            return None
        if path.endswith(".py"):
            tree = _tree(source)
            if tree is None:
                return None
            result = set()
            paths = {ref.symbol: ref.module for ref in references[path]}
            for check in _checks(tree):
                if not check.imported:
                    continue
                symbol = ".".join(check.imported)
                if check.member != "<raise>":
                    symbol += "." + check.member
                if symbol in paths:
                    result.add((check.method, paths[symbol], symbol, "python", check.signature))
            return result

        analyze = collect_jvm_assertions if path.endswith((".java", ".scala")) else collect_web_assertions
        module, oid = target_oids
        production = native_source(module, oid)
        source = native_source(path, test_oid)
        if production is None or source is None:
            return None
        methods = {ref.row["function"] for ref in references[path] if ref.module == module}
        assertions = analyze({path: source}, {module: production}, {path: methods})
        return {(r["function"], r["module"], r["symbol"], r.get("evidence_kind"), r.get("assertion_signature", ""))
                for rows in assertions.get(path, {}).values() for r in rows}

    for edits in (additions, modifications):
        # An initial-version match needs no later test blobs. Fetch only
        # objects for tests and modules with remaining nominated checks.
        pending = {test: [ref for ref in refs if not ref.row.get("git_reference_commit")]
                   for test, refs in references.items()}
        edits = [edit for edit in edits if pending[edit[1]]]
        objects = {oid for _, _, old, new, _ in edits for oid in (old, new) if oid}
        objects.update(oid or module_blobs[module] for _, test, _, _, modules in edits if not test.endswith(".py")
                       for module, oid in modules.items())
        history._prefetch(objects)
        nominees = []
        for commit, test, old, new, modules in edits:
            refs = [ref for ref in pending[test] if ref.module in modules]
            if not refs:
                continue
            # The later pin can supply a declaration when the test predates the
            # module file. Record where the declaration was actually verified.
            for ref in refs:
                oids = () if test.endswith(".py") else (ref.module, modules[ref.module] or module_blobs[ref.module])
                before, after = checked(test, old, oids), checked(test, new, oids)
                row = ref.row
                if before is None or after is None:
                    row["git_reference_unavailable"] = row.get("git_reference_unavailable", 0) + 1
                    continue
                row["git_reference_edits_inspected"] = row.get("git_reference_edits_inspected", 0) + 1
                if ref.key in after and ref.key not in before:
                    nominees.append((commit, old, ref, modules[ref.module]))

        # Fetch Python declarations only for candidates with a semantic test edit.
        history._prefetch(oid or module_blobs[ref.module] for _, _, ref, oid in nominees if ref.kind == "python")
        for commit, old, ref, oid in nominees:
            row = ref.row
            if row.get("git_reference_commit"):
                continue
            if ref.kind == "python":
                declared = members(oid or module_blobs[ref.module], ref.owner)
                if declared is None:
                    row["git_reference_unavailable"] = row.get("git_reference_unavailable", 0) + 1
                    continue
                if ref.member not in declared:
                    continue
                row.update(module=ref.module, symbol=ref.symbol,
                           evidence_kind="raised_exception" if ref.member == "<raise>" else "imported_class_member")
                row.pop("reason", None)
            row.update(git_reference_commit=commit,
                       git_reference_declaration_revision=commit if oid else history.revision,
                       git_reference_reason=("Checked binding in initial version at this path" if not old
                                             else "Checked binding added or changed in this test method"))
