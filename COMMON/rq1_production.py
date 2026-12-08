"""Recover individual Python RQ1 candidates from static wheel and caller evidence."""

import ast
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import PurePosixPath
import tomllib

from pathspec import GitIgnoreSpec

from .rq1_python import dotted, index_python_modules


@dataclass(frozen=True)
class _Wheel:
    config: str
    packages: tuple[PurePosixPath, ...]
    exclusions: GitIgnoreSpec

    def module_name(self, path):
        relative = path.relative_to(PurePosixPath(self.config).parent)
        if "__pycache__" in relative.parts or self.exclusions.match_file(relative.as_posix()):
            return None
        for package in self.packages:
            if path.is_relative_to(package):
                parts = path.relative_to(package.parent).with_suffix("").parts
                if parts[-1] == "__init__":
                    parts = parts[:-1]
                if parts and all(part.isidentifier() for part in parts):
                    return ".".join(parts)
        return None


def _read_wheel(config, metadata):
    """Handle explicit Hatch packages and exclusions. Defer custom wheel selection."""
    root = PurePosixPath(config).parent
    if str(root / "hatch.toml") in metadata:
        return None
    text = metadata.get(config)
    if text is None:
        return None
    try:
        project = tomllib.loads(text)
        backend = project.get("build-system", {})
        if backend.get("build-backend") != "hatchling.build" or "backend-path" in backend:
            return None
        build = project["tool"]["hatch"]["build"]
        wheel = build["targets"]["wheel"]
        supported = {"packages", "exclude", "artifacts", "ignore-vcs"}
        if build.keys() - (supported | {"targets"}) or wheel.keys() - supported:
            return None
        artifacts = wheel.get("artifacts", build.get("artifacts", []))
        if not isinstance(artifacts, list) or any(not isinstance(p, str) or not p for p in artifacts):
            return None
        packages = wheel["packages"]
        if not isinstance(packages, list) or not packages:
            return None
        roots = []
        for package in packages:
            if not isinstance(package, str):
                return None
            relative = PurePosixPath(package)
            if not relative.parts or relative.is_absolute() or not all(
                part.isidentifier() or part.replace("-", "_").isidentifier() for part in relative.parts
            ):
                return None
            roots.append(root / relative)
        # Overlapping packages could map the same physical file to different imports.
        if any(p != q and p.is_relative_to(q) for p in roots for q in roots):
            return None
        ignore_vcs = wheel.get("ignore-vcs", build.get("ignore-vcs", False))
        if not isinstance(ignore_vcs, bool):
            return None
        patterns = ["/dist", "*.py[cdo]"]
        if not ignore_vcs:
            if any(str(directory / ".hgignore") in metadata for directory in (root, *root.parents)):
                return None
            # Hatch reads the nearest ignore file and matches its patterns relative
            # to the build root, even when the ignore file belongs to an ancestor.
            for directory in (root, *root.parents):
                path = str(directory / ".gitignore")
                if path in metadata:
                    if metadata[path] is None:
                        return None
                    patterns.extend(metadata[path].splitlines())
                    break
        exclude = wheel.get("exclude", build.get("exclude", []))
        if not isinstance(exclude, list) or any(not isinstance(p, str) or not p for p in exclude):
            return None
        return _Wheel(config, tuple(roots), GitIgnoreSpec.from_lines(patterns + exclude))
    except (KeyError, TypeError, ValueError, AttributeError, OverflowError):
        return None


def _bindings(tree):
    """Count rebinding anywhere in the file, including parameters and pattern captures."""
    names = Counter()
    for node in ast.walk(tree):
        if isinstance(node, ast.alias):
            names[node.asname or node.name.split(".")[0]] += 1
        elif isinstance(node, ast.Name) and isinstance(node.ctx, (ast.Store, ast.Del)):
            names[node.id] += 1
        elif isinstance(node, ast.arg):
            names[node.arg] += 1
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef,
                               ast.ExceptHandler, ast.MatchAs, ast.MatchStar)):
            names[node.name] += 1
        elif isinstance(node, ast.MatchMapping):
            names[node.rest] += 1
        elif isinstance(node, (ast.Global, ast.Nonlocal)):
            names.update(node.names)
    return names


def _parse_runtime(source):
    try:
        tree = ast.parse(source)
    except (ValueError, TypeError, SyntaxError, UnicodeError, RecursionError):
        return None
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test_"):
            return None
        if isinstance(node, ast.ImportFrom):
            imports = (node.module or "",)
        elif isinstance(node, ast.Import):
            imports = (item.name for item in node.names)
        else:
            continue
        if any(name.split(".")[0] in {"pytest", "unittest", "hypothesis"} for name in imports):
            return None
    return tree


def _imports(tree, caller, module):
    """Accept unconditional, uniquely bound imports at module scope."""
    bindings = _bindings(tree)
    if "*" in bindings:
        return
    for stmt in tree.body:
        if not isinstance(stmt, (ast.Import, ast.ImportFrom)):
            continue
        base = ""
        if isinstance(stmt, ast.ImportFrom):
            parts = []
            if stmt.level:
                package = module.split(".")
                if PurePosixPath(caller).name != "__init__.py":
                    package.pop()
                if stmt.level > len(package):
                    continue
                parts.extend(package[:len(package) - stmt.level + 1])
            if stmt.module:
                parts.append(stmt.module)
            base = ".".join(parts)
        for item in stmt.names:
            local = item.asname or item.name.split(".")[0]
            if bindings[local] != 1:
                continue
            imported = f"{base}.{item.name}" if base else item.name
            # Plain 'import a.b' binds 'a', but a subsequent use must name 'a.b'.
            expression = item.asname or item.name
            yield expression, imported, base, stmt.lineno


def _calls(body):
    """Find executable calls in straight-line bodies; skip guards, annotations and scopes in expressions."""
    for stmt in body:
        if isinstance(stmt, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            yield from _calls(stmt.body)
        elif isinstance(stmt, (ast.Expr, ast.Return, ast.Assign, ast.AnnAssign)):
            pending = [stmt.value] if stmt.value is not None else []
            while pending:
                node = pending.pop()
                if isinstance(node, ast.Call):
                    yield node
                if not isinstance(node, (ast.Lambda, ast.IfExp, ast.BoolOp, ast.ListComp, ast.SetComp,
                                         ast.DictComp, ast.GeneratorExp)):
                    pending.extend(ast.iter_child_nodes(node))
        if isinstance(stmt, (ast.Return, ast.Raise)):
            break


def _sources(read_sources, paths):
    values = read_sources(sorted(paths))
    return values.items() if isinstance(values, Mapping) else values


def _namespace_stub(source):
    """Recognize an initializer consisting solely of the standard pkgutil namespace idiom."""
    tree = _parse_runtime(source)
    if tree is None or len(tree.body) != 1 or not isinstance(tree.body[0], ast.Assign):
        return False
    assignment = tree.body[0]
    call = assignment.value
    if ([dotted(n) for n in assignment.targets] != ["__path__"] or not isinstance(call, ast.Call)
            or call.keywords or [dotted(arg) for arg in call.args] != ["__path__", "__name__"]
            or not isinstance(call.func, ast.Attribute) or call.func.attr != "extend_path"):
        return False
    package = call.func.value
    return (isinstance(package, ast.Call) and dotted(package.func) == "__import__" and not package.keywords
            and len(package.args) == 1 and isinstance(package.args[0], ast.Constant)
            and package.args[0].value == "pkgutil")


def _unique_module(name, path, modules, namespace_stubs):
    if modules[name] != {path}:
        return False
    # Either a plain module or an unrelated regular package can hide a namespace.
    parts = name.split(".")
    file = PurePosixPath(path)
    package_or_module = file.parent if file.name == "__init__.py" else file.with_suffix("")
    for end in range(1, len(parts)):
        directory = package_or_module.parents[len(parts) - end - 1]
        prefix = ".".join(parts[:end])
        if modules.get(prefix, set()) - {str(directory / "__init__.py")} - namespace_stubs:
            return False
    return True


def _matched_imports(tree, caller, namespace, caller_config, targets, owners, modules,
                     definitions, parent_bindings):
    matched = {}
    for local, imported, parent, line in _imports(tree, caller, namespace):
        path = targets.get(imported)
        member = ""
        if path and parent:
            conflicting = {"*", "__getattr__", imported.rpartition(".")[2]}
            for parent_file in modules.get(parent, ()):
                if parent_file not in parent_bindings or conflicting & parent_bindings[parent_file].keys():
                    break
            else:
                if path in definitions and owners[path] == caller_config:
                    matched[local] = path, member, imported, line
            continue
        if not path and parent:
            path = targets.get(parent)
            member = imported.rpartition(".")[2]
            if member not in definitions.get(path, ()):
                continue
        if path in definitions and owners[path] == caller_config:
            matched[local] = path, member, imported, line
    return matched


def _registration_arguments(call, function):
    method = function.rsplit(".", 1)[-1]
    if method != "register" and not method.startswith(("register_", "add_")):
        return set()
    return {dotted(arg) for arg in call.args} | {dotted(kw.value) for kw in call.keywords}


def recover_python_production(eligible_paths, excluded_paths, build_paths, read_sources):
    """Return file-specific evidence at one snapshot. read_sources yields (path, text) pairs."""
    eligible = {p for p in eligible_paths if p.endswith(".py")}
    excluded = {p for p in excluded_paths if p.endswith(".py")}
    if not excluded:
        return {}
    build_paths = set(build_paths)
    marker_names = {"pyproject.toml", "setup.py", "setup.cfg", "hatch.toml"}
    markers = {p for p in build_paths if PurePosixPath(p).name in marker_names}
    configs = {p for p in markers if PurePosixPath(p).name == "pyproject.toml"}
    if not configs:
        return {}
    metadata = dict.fromkeys(build_paths)
    ignores = {p for p in build_paths if PurePosixPath(p).name == ".gitignore"}
    for path, text in _sources(read_sources, configs | ignores):
        try:
            metadata[path] = text.decode("utf-8") if isinstance(text, bytes) else text
        except UnicodeError:
            continue
    projects = {PurePosixPath(p).parent for p in markers}
    wheels = {PurePosixPath(p).parent: w for p in configs if (w := _read_wheel(p, metadata))}
    owners = {}
    namespaces = {}
    for p in sorted(eligible | excluded):
        path = PurePosixPath(p)
        root = next((parent for parent in path.parents if parent in projects), None)
        wheel = wheels.get(root)
        if wheel and (name := wheel.module_name(path)):
            owners[p] = wheel.config
            namespaces[p] = name
    candidates = excluded & namespaces.keys()
    if not candidates:
        return {}

    modules = {name: set(paths) for name, paths in index_python_modules(eligible | excluded | markers).items()}
    for p, name in namespaces.items():
        modules.setdefault(name, set()).add(p)
    parent_initializers = set()
    for path in candidates:
        parts = namespaces[path].split(".")
        for end in range(1, len(parts)):
            parent_initializers.update(p for p in modules.get(".".join(parts[:end]), ()) if p.endswith("/__init__.py"))
    namespace_stubs = {p for p, source in _sources(read_sources, parent_initializers) if _namespace_stub(source)}
    target_paths = {namespaces[p]: p for p in candidates if _unique_module(namespaces[p], p, modules, namespace_stubs)}
    if not target_paths:
        return {}
    # A package can expose an attribute with the same name as its on-disk submodule.
    parent_names = {name.rpartition(".")[0] for name in target_paths}
    initializers = {p for name in parent_names for p in modules.get(name, ()) if p.endswith("/__init__.py")}
    definitions = {}
    parent_bindings = {}
    for path, text in _sources(read_sources, set(target_paths.values()) | initializers):
        tree = _parse_runtime(text)
        if tree is None:
            continue
        if path in initializers:
            parent_bindings[path] = _bindings(tree)
        if path in candidates:
            bindings = _bindings(tree)
            definitions[path] = {s.name for s in tree.body
                                 if isinstance(s, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
                                 and bindings[s.name] == 1 and not s.decorator_list}

    evidence = {}
    relevant_configs = {owners[p] for p in target_paths.values()}
    callers = {p for p in eligible & namespaces.keys() if owners[p] in relevant_configs}
    for caller, text in _sources(read_sources, callers):
        tree = _parse_runtime(text)
        if tree is None:
            continue
        matched = _matched_imports(tree, caller, namespaces[caller], owners[caller], target_paths,
                                   owners, modules, definitions, parent_bindings)
        if not matched:
            continue
        for call in _calls(tree.body):
            function = dotted(call.func)
            arguments = _registration_arguments(call, function)
            for local, (path, member, imported, line) in matched.items():
                if path in evidence or call.lineno <= line:
                    continue
                kind = ""
                if not member and local in arguments:
                    kind = "module passed to registration call"
                elif member and function == local:
                    kind = "declared callable invoked"
                elif not member and function.startswith(local + ".") and function[len(local) + 1:] in definitions[path]:
                    kind = "declared callable invoked"
                if kind:
                    evidence[path] = {
                        "config_path": owners[path], "config_section": "tool.hatch.build.targets.wheel.packages",
                        "caller_config": owners[caller], "caller_path": caller, "import_symbol": imported,
                        "module_name": namespaces[path], "import_line": line, "use_line": call.lineno, "use_kind": kind,
                    }
    return evidence
