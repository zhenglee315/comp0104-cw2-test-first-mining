"""Static Python AST import resolver and test-to-module linker for bare/blobless Git repos."""

from __future__ import annotations

import ast
import io
import subprocess
import sys
import tarfile
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import NamedTuple

from COMMON.repo_scope import RepoScope


class ModuleImportEvidence(NamedTuple):
    """Aggregated import and usage evidence linking one test to one internal module."""

    module_path: str
    symbol_count: int
    usage_count: int
    via_reexport: bool


class LinkDecision(NamedTuple):
    """Unified pairing output compatible with Wilson's Match schema."""

    status: str
    rule: str
    module_path: str | None
    candidates: tuple[str, ...]
    name_key: str


class CrossValidationRecord(NamedTuple):
    """Comparison between pure filename pairing and pure AST import pairing."""

    repo: str
    test_path: str
    name_key: str
    fn_status: str
    fn_rule: str
    fn_module_path: str
    fn_candidates: str
    ast_status: str
    ast_rule: str
    ast_module_path: str
    ast_candidates: str
    agreement: str


@dataclass(frozen=True)
class _ParsedExport:
    """Raw import item extracted from a package __init__.py."""

    target_module: str | None
    level: int
    imported_name: str
    as_name: str


def load_python_sources_from_git(
    repo: Path,
    revision: str,
    roots: tuple[str, ...] = (),
) -> dict[str, str]:
    """Batch-read scoped .py files from a bare/blobless Git repo via a single git archive call."""
    cmd = ["git", "--literal-pathspecs", "-C", str(repo), "archive", "--format=tar", revision]
    if roots:
        cmd.extend(["--", *roots])
    proc = subprocess.run(cmd, capture_output=True)
    if proc.returncode:
        raise RuntimeError(proc.stderr.decode(errors="replace").strip())

    sources: dict[str, str] = {}
    with tarfile.open(fileobj=io.BytesIO(proc.stdout), mode="r:") as archive:
        for member in archive:
            if not member.isfile() or not member.name.endswith(".py"):
                continue
            extracted = archive.extractfile(member)
            if extracted is None:
                continue
            sources[member.name] = extracted.read().decode("utf-8", errors="replace")
    return sources


def _resolve_relative_module(importer_path: str, importer_dotted: str | None, level: int, module: str | None) -> str | None:
    """Resolve a relative import (level >= 1) to an absolute dotted module name."""
    if level == 0:
        return module
    if not importer_dotted:
        return None
    is_init = PurePosixPath(importer_path).stem == "__init__"
    pkg_parts = importer_dotted.split(".") if is_init else importer_dotted.split(".")[:-1]
    ascend = level - 1
    if ascend > len(pkg_parts):
        return None
    base_parts = pkg_parts[: len(pkg_parts) - ascend]
    if module:
        base_parts.extend(module.split("."))
    return ".".join(base_parts) if base_parts else None


def _count_ast_symbol_uses(tree: ast.AST) -> Counter[str]:
    """Count non-import identifier and attribute-root references across a module AST."""
    counts: Counter[str] = Counter()
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
            counts[node.id] += 1
        elif isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
            counts[node.value.id] += 1
    return counts


class ASTLinker:
    """Resolve internal Python imports via static AST analysis and cross-validate filename rules."""

    def __init__(
        self,
        scope: RepoScope,
        sources: dict[str, str],
        production_paths: list[str] | set[str],
    ) -> None:
        self.scope = scope
        self.sources = sources
        self.production_set = set(production_paths)
        self.stdlib_modules = getattr(sys, "stdlib_module_names", frozenset())

        self.module_to_path: dict[str, str] = {}
        self.package_to_init: dict[str, str] = {}
        self._modules_by_stem: dict[str, list[str]] = defaultdict(list)
        self._modules_by_path_key: dict[str, list[str]] = defaultdict(list)

        for path in sorted(self.production_set):
            dotted = self.scope.dotted_module(path)
            if dotted:
                self.module_to_path[dotted] = path
            pp = PurePosixPath(path)
            self._modules_by_stem[pp.stem].append(path)
            for key in self.scope.path_keys(path):
                self._modules_by_path_key[key].append(path)

        # Index package __init__.py files from sources (excluding test/excluded trees)
        for path in sorted(sources):
            pp = PurePosixPath(path)
            if pp.stem != "__init__" or self.scope.is_test_or_support(path):
                continue
            if self.scope.module_roots and not any(path.startswith(r) for r in self.scope.module_roots):
                continue
            dotted = self.scope.dotted_module(path)
            if dotted:
                self.package_to_init[dotted] = path

        self._raw_init_exports: dict[str, list[_ParsedExport]] = {}
        self._init_star_imports: dict[str, list[tuple[str | None, int]]] = {}
        self._resolved_export_cache: dict[tuple[str, str], str | None] = {}
        self._index_init_files()
        self.parse_errors: dict[str, str] = {}
        self._module_test_idf: Counter[str] = Counter()

    def _index_init_files(self) -> None:
        """Parse __init__.py ASTs once to capture re-exported symbols and star imports."""
        for pkg_dotted, init_path in self.package_to_init.items():
            src = self.sources.get(init_path)
            if not src:
                continue
            try:
                tree = ast.parse(src, filename=init_path)
            except SyntaxError:
                continue
            exports: list[_ParsedExport] = []
            stars: list[tuple[str | None, int]] = []
            for node in ast.walk(tree):
                if isinstance(node, ast.ImportFrom):
                    target = _resolve_relative_module(init_path, pkg_dotted, node.level, node.module)
                    for alias in node.names:
                        if alias.name == "*":
                            stars.append((target, node.level))
                        else:
                            exports.append(
                                _ParsedExport(
                                    target_module=target,
                                    level=node.level,
                                    imported_name=alias.name,
                                    as_name=alias.asname or alias.name,
                                )
                            )
                elif isinstance(node, ast.Import):
                    for alias in node.names:
                        top = alias.asname or alias.name.split(".")[0]
                        exports.append(
                            _ParsedExport(
                                target_module=alias.name,
                                level=0,
                                imported_name="",
                                as_name=top,
                            )
                        )
            self._raw_init_exports[pkg_dotted] = exports
            self._init_star_imports[pkg_dotted] = stars

    def _resolve_package_symbol(
        self,
        pkg_dotted: str,
        symbol: str,
        visited: frozenset[tuple[str, str]] = frozenset(),
    ) -> str | None:
        """Resolve `from pkg import symbol` to a concrete production module path if traceable."""
        cache_key = (pkg_dotted, symbol)
        if cache_key in self._resolved_export_cache:
            return self._resolved_export_cache[cache_key]
        if cache_key in visited or len(visited) > 6:
            return None

        next_visited = visited | {cache_key}
        # 1. Direct submodule: `from pkg import submod`
        sub_dotted = f"{pkg_dotted}.{symbol}"
        if sub_dotted in self.module_to_path:
            self._resolved_export_cache[cache_key] = self.module_to_path[sub_dotted]
            return self.module_to_path[sub_dotted]

        # 2. Explicit re-export in pkg/__init__.py
        for exp in self._raw_init_exports.get(pkg_dotted, ()):
            if exp.as_name != symbol or not exp.target_module:
                continue
            if exp.target_module in self.module_to_path:
                res = self.module_to_path[exp.target_module]
                self._resolved_export_cache[cache_key] = res
                return res
            if exp.target_module in self.package_to_init and exp.imported_name:
                res = self._resolve_package_symbol(exp.target_module, exp.imported_name, next_visited)
                if res:
                    self._resolved_export_cache[cache_key] = res
                    return res

        # 3. Star imports inside pkg/__init__.py
        for target_mod, _ in self._init_star_imports.get(pkg_dotted, ()):
            if not target_mod:
                continue
            if target_mod in self.module_to_path:
                # Could be exported from target_mod; check if target_mod defines/exports it
                if self._module_mentions_symbol(self.module_to_path[target_mod], symbol):
                    res = self.module_to_path[target_mod]
                    self._resolved_export_cache[cache_key] = res
                    return res
            elif target_mod in self.package_to_init:
                res = self._resolve_package_symbol(target_mod, symbol, next_visited)
                if res:
                    self._resolved_export_cache[cache_key] = res
                    return res

        self._resolved_export_cache[cache_key] = None
        return None

    def _module_mentions_symbol(self, module_path: str, symbol: str) -> bool:
        """Check whether a concrete module defines a top-level class/def/assignment for symbol."""
        src = self.sources.get(module_path)
        if not src:
            return False
        try:
            tree = ast.parse(src, filename=module_path)
        except SyntaxError:
            return False
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and node.name == symbol:
                return True
            if isinstance(node, ast.Assign):
                for target in node.targets:
                    if isinstance(target, ast.Name) and target.id == symbol:
                        return True
            if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) and node.target.id == symbol:
                return True
        return False

    def _is_external_top_level(self, dotted: str) -> bool:
        top = dotted.split(".", 1)[0]
        if top in self.stdlib_modules:
            return True
        return False

    def extract_imports(self, test_path: str) -> list[ModuleImportEvidence]:
        """Parse a test file's AST and return sorted evidence for imported production modules."""
        src = self.sources.get(test_path)
        if src is None:
            return []
        try:
            tree = ast.parse(src, filename=test_path)
        except SyntaxError as exc:
            self.parse_errors[test_path] = f"{exc.msg} (line {exc.lineno})"
            return []

        uses = _count_ast_symbol_uses(tree)
        test_dotted = self.scope.dotted_module(test_path)

        # Accumulate (symbol_count, usage_count, via_reexport) per concrete production path
        acc: dict[str, list[int | bool]] = {}
        # Track local aliases bound to internal packages: alias -> package dotted name
        pkg_aliases: dict[str, str] = {}

        def record(mod_path: str, bound_name: str, via_reexport: bool, weight: int | None = None) -> None:
            if mod_path not in self.production_set or self.scope.is_test_or_support(mod_path):
                return
            entry = acc.setdefault(mod_path, [0, 0, via_reexport])
            entry[0] = int(entry[0]) + 1
            entry[1] = int(entry[1]) + (uses.get(bound_name, 0) if weight is None else weight)
            entry[2] = bool(entry[2]) and via_reexport

        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if self._is_external_top_level(alias.name):
                        continue
                    bound = alias.asname or alias.name.split(".")[0]
                    if alias.name in self.module_to_path:
                        record(self.module_to_path[alias.name], bound, False)
                    elif alias.name in self.package_to_init:
                        if alias.asname:
                            pkg_aliases[alias.asname] = alias.name
                        elif "." not in alias.name:
                            pkg_aliases[alias.name] = alias.name
            elif isinstance(node, ast.ImportFrom):
                target_mod = _resolve_relative_module(test_path, test_dotted, node.level, node.module)
                if not target_mod or self._is_external_top_level(target_mod):
                    continue
                if target_mod in self.module_to_path:
                    mod_path = self.module_to_path[target_mod]
                    for alias in node.names:
                        bound = alias.asname or alias.name
                        record(mod_path, bound, False)
                elif target_mod in self.package_to_init:
                    for alias in node.names:
                        if alias.name == "*":
                            continue
                        bound = alias.asname or alias.name
                        sub_pkg = f"{target_mod}.{alias.name}"
                        if sub_pkg in self.package_to_init and sub_pkg not in self.module_to_path:
                            pkg_aliases[bound] = sub_pkg
                            continue
                        resolved = self._resolve_package_symbol(target_mod, alias.name)
                        if resolved:
                            via_reexport = f"{target_mod}.{alias.name}" not in self.module_to_path
                            record(resolved, bound, via_reexport)
                else:
                    # Handle `from pkg.subpkg import module_name` where pkg.subpkg has no __init__.py (namespace pkg)
                    for alias in node.names:
                        if alias.name == "*":
                            continue
                        sub_dotted = f"{target_mod}.{alias.name}"
                        if sub_dotted in self.module_to_path:
                            bound = alias.asname or alias.name
                            record(self.module_to_path[sub_dotted], bound, False)
                        elif sub_dotted in self.package_to_init:
                            bound = alias.asname or alias.name
                            pkg_aliases[bound] = sub_dotted

        # Resolve `pkg_alias.Symbol` attribute accesses (e.g., `from pyspark import pandas as ps; ps.DataFrame(...)`)
        if pkg_aliases:
            attr_counts: Counter[tuple[str, str]] = Counter()
            for node in ast.walk(tree):
                if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
                    pkg_dotted = pkg_aliases.get(node.value.id)
                    if pkg_dotted:
                        attr_counts[(pkg_dotted, node.attr)] += 1
            for (pkg_dotted, attr), cnt in attr_counts.items():
                resolved = self._resolve_package_symbol(pkg_dotted, attr)
                if resolved:
                    via_reexport = f"{pkg_dotted}.{attr}" not in self.module_to_path
                    record(resolved, attr, via_reexport, weight=cnt)

        evidences = [
            ModuleImportEvidence(path, int(vals[0]), int(vals[1]), bool(vals[2]))
            for path, vals in acc.items()
        ]
        evidences.sort(key=lambda ev: (-(ev.symbol_count + ev.usage_count), -ev.usage_count, ev.module_path))
        return evidences

    # Filename-based matching (Wilson rules generalized via RepoScope).

    def _match_basename_filename(
        self, test_path: str, stem: str, rule: str, name_key: str
    ) -> LinkDecision | None:
        module_name = f"{stem}.py"
        candidates = tuple(self._modules_by_stem.get(stem, ()))
        if not candidates:
            return None

        colocated = str(PurePosixPath(test_path).with_name(module_name))
        mirrored_paths = self.scope.mirrored_paths(test_path, module_name)
        if rule == "drop_last_word":
            aligned_paths = mirrored_paths | {colocated}
            aligned = tuple(path for path in candidates if path in aligned_paths)
            if len(aligned) == 1:
                return LinkDecision("Matched", rule, aligned[0], candidates, name_key)
            if aligned:
                return LinkDecision("Ambiguous", rule, None, candidates, name_key)
            return LinkDecision("Unmatched", "", None, candidates, name_key)

        if colocated in candidates:
            return LinkDecision("Matched", rule, colocated, candidates, name_key)
        mirrored = tuple(path for path in candidates if path in mirrored_paths)
        if len(mirrored) == 1:
            return LinkDecision("Matched", rule, mirrored[0], candidates, name_key)
        if len(candidates) == 1:
            return LinkDecision("Matched", rule, candidates[0], candidates, name_key)
        return LinkDecision("Ambiguous", rule, None, candidates, name_key)

    def match_filename(self, test_path: str) -> LinkDecision:
        """Run Wilson's three filename/path rules using RepoScope normalization."""
        name_key = self.scope.test_stem(test_path)
        if name_key is None:
            raise ValueError(f"Path is outside the selected test scope: {test_path}")

        exact = self._match_basename_filename(test_path, name_key, "same_name", name_key)
        if exact is not None:
            return exact

        path_matches = tuple(self._modules_by_path_key.get(name_key, ()))
        if len(path_matches) == 1:
            return LinkDecision("Matched", "name_as_path", path_matches[0], path_matches, name_key)
        if path_matches:
            return LinkDecision("Ambiguous", "name_as_path", None, path_matches, name_key)

        shortened, separator, suffix = name_key.rpartition("_")
        if shortened and separator and suffix:
            fallback = self._match_basename_filename(test_path, shortened, "drop_last_word", name_key)
            if fallback is not None:
                return fallback
        return LinkDecision("Unmatched", "", None, (), name_key)

    # AST import-based matching and 1-to-many disambiguation.

    def _name_aligned_subset(
        self, test_path: str, name_key: str, imported_paths: tuple[str, ...]
    ) -> tuple[str, ...]:
        """Return AST-imported modules that also align with the test's name_key or mirrored dir."""
        mirrored_exact = self.scope.mirrored_paths(test_path, f"{name_key}.py")
        aligned_mirrored = tuple(p for p in imported_paths if p in mirrored_exact)
        if aligned_mirrored:
            return aligned_mirrored

        stem_aligned = tuple(p for p in imported_paths if PurePosixPath(p).stem == name_key)
        if stem_aligned:
            return stem_aligned

        path_key_aligned = tuple(
            p for p in imported_paths if name_key in self.scope.path_keys(p)
        )
        if path_key_aligned:
            return path_key_aligned

        shortened, sep, _ = name_key.rpartition("_")
        if shortened and sep:
            mirrored_short = self.scope.mirrored_paths(test_path, f"{shortened}.py")
            short_aligned = tuple(p for p in imported_paths if p in mirrored_short)
            if short_aligned:
                return short_aligned
        return ()

    def match_ast(
        self,
        test_path: str,
        evidences: list[ModuleImportEvidence] | None = None,
    ) -> LinkDecision:
        """Link a test to a production module using static AST imports and transparent disambiguation."""
        name_key = self.scope.test_stem(test_path)
        if name_key is None:
            raise ValueError(f"Path is outside the selected test scope: {test_path}")

        if evidences is None:
            evidences = self.extract_imports(test_path)
        candidates = tuple(ev.module_path for ev in evidences)
        if not evidences:
            return LinkDecision("Unmatched", "", None, (), name_key)
        if len(evidences) == 1:
            return LinkDecision("Matched", "ast_unique", evidences[0].module_path, candidates, name_key)

        # 1-to-many step 1: name/path alignment within imported modules
        aligned = self._name_aligned_subset(test_path, name_key, candidates)
        if len(aligned) == 1:
            return LinkDecision("Matched", "ast_name_aligned", aligned[0], candidates, name_key)

        # 1-to-many step 2: dominant reference weight (requires >=2x total signal & >=2 usages)
        top = evidences[0]
        runner_up = evidences[1]
        top_score = top.symbol_count + top.usage_count
        runner_score = runner_up.symbol_count + runner_up.usage_count
        if top.usage_count >= 2 and top_score >= max(4, 2 * runner_score):
            return LinkDecision("Matched", "ast_dominant", top.module_path, candidates, name_key)

        return LinkDecision("Ambiguous", "ast_multi", None, candidates, name_key)

    def match_hybrid(self, test_path: str) -> tuple[LinkDecision, CrossValidationRecord]:
        """Combine filename and AST matching, and return a side-by-side cross-validation record."""
        fn = self.match_filename(test_path)
        evidences = self.extract_imports(test_path)
        ast_dec = self.match_ast(test_path, evidences)
        ast_all = tuple(ev.module_path for ev in evidences)

        # Classify agreement between pure filename and pure AST
        if fn.status == "Matched" and ast_dec.status == "Matched":
            if fn.module_path == ast_dec.module_path:
                agreement = "Agree"
            elif fn.module_path in ast_all:
                agreement = "AST_contains_filename"
            else:
                agreement = "Conflict"
        elif fn.status == "Matched" and ast_dec.status == "Ambiguous":
            agreement = "AST_contains_filename" if fn.module_path in ast_all else "Conflict"
        elif fn.status == "Matched" and ast_dec.status == "Unmatched":
            agreement = "Filename_only"
        elif fn.status != "Matched" and ast_dec.status == "Matched":
            agreement = "AST_rescues_filename"
        elif fn.status != "Matched" and ast_dec.status == "Ambiguous":
            agreement = "Both_ambiguous" if fn.status == "Ambiguous" else "AST_multi_only"
        else:
            agreement = "Both_unmatched"

        xval = CrossValidationRecord(
            repo=self.scope.repo_name,
            test_path=test_path,
            name_key=fn.name_key,
            fn_status=fn.status,
            fn_rule=fn.rule,
            fn_module_path=fn.module_path or "",
            fn_candidates="; ".join(fn.candidates),
            ast_status=ast_dec.status,
            ast_rule=ast_dec.rule,
            ast_module_path=ast_dec.module_path or "",
            ast_candidates="; ".join(ast_dec.candidates),
            agreement=agreement,
        )

        # Hybrid decision:
        # 1. Strong filename match kept (with filename rule name for Wilson comparability)
        if fn.status == "Matched":
            return fn, xval

        # 2. Filename Ambiguous resolved if AST narrows candidates to 1
        if fn.status == "Ambiguous" and ast_all:
            narrowed = tuple(c for c in fn.candidates if c in set(ast_all))
            if len(narrowed) == 1:
                return (
                    LinkDecision("Matched", "ast_disambiguated", narrowed[0], fn.candidates, fn.name_key),
                    xval,
                )

        # 3. Filename Unmatched or Ambiguous rescued by AST match
        if ast_dec.status == "Matched":
            return ast_dec, xval

        if fn.status == "Ambiguous" or ast_dec.status == "Ambiguous":
            merged = tuple(dict.fromkeys([*fn.candidates, *ast_dec.candidates]))
            rule = fn.rule or ast_dec.rule
            return LinkDecision("Ambiguous", rule, None, merged, fn.name_key), xval

        return fn, xval
