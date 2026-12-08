"""Infer Python import namespaces from production paths at a Git snapshot."""

from collections import defaultdict
from collections.abc import Iterable, Mapping
from configparser import ConfigParser, Error as ConfigError
import ast
import keyword
from pathlib import PurePosixPath
import re
import tomllib


_PROJECT_MARKERS = {"pyproject.toml", "setup.py", "setup.cfg"}
_IMPORT_ROOTS = {"src", "python", "lib"}


def setuptools_find_root(config_path, source):
    """Recognise a literal, unfiltered setuptools package discovery directory."""
    config = ConfigParser(interpolation=None)
    try:
        config.read_string(source)
        options = config["options"]
        find = config["options.packages.find"]
        if options.get("packages", "").strip() != "find:" or set(find) != {"where"}:
            return None
        location = find["where"].strip()
        if not re.fullmatch(r"[\w-]+(?:/[\w-]+)*", location):
            return None
        if not re.fullmatch(r"\s*=\s*" + re.escape(location) + r"\s*", options.get("package_dir", "")):
            return None
    except (ConfigError, KeyError, ValueError):
        return None
    return PurePosixPath(config_path).parent / location


def uses_configured_setuptools(setup, pyproject):
    """Allow the static declaration only with a compatible backend and plain setup()."""
    try:
        project = tomllib.loads(pyproject)
        backend = project.get("build-system", {}).get("build-backend", "setuptools.build_meta")
        if backend not in {"setuptools.build_meta", "setuptools.build_meta:__legacy__"} or (
                "setuptools" in project.get("tool", {})):
            return False
        if setup:
            tree = ast.parse(setup)
            calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and
                     ((isinstance(n.func, ast.Name) and n.func.id == "setup") or
                      (isinstance(n.func, ast.Attribute) and n.func.attr == "setup"))]
            return len(calls) == 1 and not (calls[0].args or calls[0].keywords)
    except (ValueError, SyntaxError, RecursionError, AttributeError, TypeError):
        return False
    return True


def add_setuptools_packages(modules, module_paths, roots):
    """Add import aliases for regular packages under verified find: roots."""
    root_set = set(roots)
    if not root_set:
        return
    packages = {PurePosixPath(p).parent for p in module_paths if p.endswith("/__init__.py")}
    for path in module_paths:
        file = PurePosixPath(path)
        if file.suffix != ".py":
            continue
        directory = file.parent
        while directory in packages:
            directory = directory.parent
            if directory in root_set:
                module = file.parent if file.name == "__init__.py" else file.with_suffix("")
                parts = module.relative_to(directory).parts
                if parts and all(p.isidentifier() and not keyword.iskeyword(p) for p in parts):
                    name = ".".join(parts)
                    modules[name] = tuple(sorted({*modules.get(name, ()), path}))
                break
            if directory == directory.parent:
                break


def index_python_modules(paths: Iterable[str]) -> dict[str, tuple[str, ...]]:
    """Map import spellings to candidate files without naming any repository.

    The repository root, packaging metadata and conventional import-root
    directories provide path evidence. A regular package can contain a
    directory named src or python without making it an import root.
    Package initializers are indexed under their package names so callers can
    verify local definitions and distinguish re-exports.
    """
    source_paths = sorted({PurePosixPath(path) for path in paths})
    packages = {path.parent for path in source_paths if path.name == "__init__.py"}
    project_roots = {path.parent for path in source_paths
                     if path.name in _PROJECT_MARKERS and path.parent not in packages}
    modules = defaultdict(set)
    for path in source_paths:
        if path.suffix != ".py" or path.name in {"setup.py", "conftest.py"}:
            continue
        module = path.parent if path.name == "__init__.py" else path.with_suffix("")
        ancestors = list(reversed(module.parents))
        # An initializer represents the package directory itself, which cannot
        # be its own import root.
        roots = {PurePosixPath(".")}
        project_root = next((root for root in reversed(ancestors) if root in project_roots),
                            PurePosixPath("."))
        roots.add(project_root)
        for ancestor in ancestors:
            if not ancestor.is_relative_to(project_root):
                continue
            if ancestor in packages:
                break
            if ancestor.name in _IMPORT_ROOTS:
                roots.add(ancestor)
        # Invalid identifiers (e.g. hyphenated subproject folders) cannot be
        # part of a Python import. Enable a package directly below such a
        # boundary only when its initializer or a layout marker corroborates it.
        if not all(part.isidentifier() for part in module.parts):
            for ancestor in [*ancestors, module]:
                if ancestor in packages and not ancestor.parent.name.isidentifier():
                    roots.add(ancestor.parent)
                    break
        for root in roots:
            parts = module.relative_to(root).parts
            if parts and all(part.isidentifier() and not keyword.iskeyword(part) for part in parts):
                modules[".".join(parts)].add(path.as_posix())
    return {name: tuple(sorted(candidates)) for name, candidates in sorted(modules.items())}


def module_symbol_head(path: str, symbol: str, modules: Mapping[str, tuple[str, ...]]) -> str:
    """Return the first locally declared symbol after the longest indexed prefix."""
    parts = symbol.split(".")
    for end in range(len(parts) - 1, 0, -1):
        if path in modules.get(".".join(parts[:end]), ()):
            return parts[end]
    return ""


def dotted(node):
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        prefix = dotted(node.value)
        return prefix + "." + node.attr if prefix else ""
    return ""


def bind_import(statement, aliases, source_path):
    if isinstance(statement, ast.Import):
        for item in statement.names:
            head = item.name.split(".")[0]
            aliases[item.asname or head] = item.name if item.asname else head
    elif isinstance(statement, ast.ImportFrom):
        base = statement.module or ""
        if statement.level:
            parents = PurePosixPath(source_path).parents
            if statement.level > len(parents):
                return
            # A relative import resolves against the importing file's physical package.
            directory = parents[statement.level - 1]
            base = "@" + (directory / base.replace(".", "/")).as_posix() + ":"
        for item in statement.names:
            if item.name == "*":
                aliases.clear()
            else:
                aliases[item.asname or item.name] = base + ("" if base.endswith(":") else ".") + item.name


def qualified(node, aliases):
    name = dotted(node)
    first, sep, rest = name.partition(".")
    return aliases[first] + sep + rest if first in aliases else ""


def resolve_symbol(symbol, modules):
    if symbol.startswith("@"):
        directory, _, suffix = symbol[1:].partition(":")
        parts = suffix.split(".")
        for end in range(len(parts) - 1, -1, -1):
            path = PurePosixPath(directory, *parts[:end])
            expected = {str(path) + ".py", str(path / "__init__.py")}
            for start in range(len(path.parts)):
                name = ".".join(path.parts[start:])
                found = expected.intersection(modules.get(name, ()))
                if len(found) == 1:
                    return next(iter(found)), ".".join([name, *parts[end:]])
        return None
    # Imported classes and instance methods use the longest known module prefix.
    parts = symbol.split(".")
    for end in range(len(parts) - 1, 0, -1):
        candidates = modules.get(".".join(parts[:end]), ())
        if candidates:
            return (candidates[0], symbol) if len(candidates) == 1 else None
    return None


def _bound_names(statement):
    """Names that this statement may bind in its enclosing scope."""
    if isinstance(statement, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
        yield statement.name
    elif isinstance(statement, (ast.Import, ast.ImportFrom)):
        for item in statement.names:
            yield item.asname or item.name.split(".")[0]
    elif isinstance(statement, ast.Name) and isinstance(statement.ctx, (ast.Store, ast.Del)):
        yield statement.id
    elif not isinstance(statement, ast.Lambda):
        for child in ast.iter_child_nodes(statement):
            yield from _bound_names(child)


def static_imports(body, source_path):
    """Keep unconditional imports whose names are still bound at the selected snapshot."""
    aliases = {}
    for statement in body:
        if isinstance(statement, (ast.Import, ast.ImportFrom)):
            bind_import(statement, aliases, source_path)
        else:
            for name in _bound_names(statement):
                if name == "*":
                    aliases.clear()
                else:
                    aliases.pop(name, None)
    return aliases


def fixture_scope(body, source_path, aliases):
    """Find direct fixture constructors and mask overrides lacking equivalent evidence.

    The narrow supported shape is a single return or yield of an imported constructor.
    The production class and accessed member are verified after the test is inspected.
    """
    scope, declared_fixtures = {}, set()
    for statement in body:
        for name in _bound_names(statement):
            scope[name] = None
        if not isinstance(statement, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for dec in statement.decorator_list:
            func = dec.func if isinstance(dec, ast.Call) else dec
            if qualified(func, aliases) != "pytest.fixture":
                continue
            name = statement.name
            if isinstance(dec, ast.Call):
                options = {kw.arg: kw.value for kw in dec.keywords}
                renamed = options.get("name")
                if isinstance(renamed, ast.Constant) and isinstance(renamed.value, str):
                    name = renamed.value
                elif renamed is not None or None in options:
                    scope["*"] = None
                    continue
                scope[name] = None
            if name in declared_fixtures:
                scope[name] = None
                continue
            declared_fixtures.add(name)
            if isinstance(dec, ast.Call) and (dec.args or "params" in options):
                continue
            lines = [n for n in statement.body if not (
                isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant) and isinstance(n.value.value, str))]
            if len(lines) != 1 or len(statement.decorator_list) != 1:
                continue
            line = lines[0]
            call = line.value if isinstance(line, ast.Return) else None
            if isinstance(line, ast.Expr) and isinstance(line.value, ast.Yield):
                call = line.value.value
            if not isinstance(call, ast.Call):
                continue
            ctor = qualified(call.func, aliases)
            bound_args = {arg.arg for arg in ast.walk(statement.args) if isinstance(arg, ast.arg)}
            if ctor and dotted(call.func).split(".")[0] not in bound_args:
                scope[name] = (ctor, source_path, statement.lineno)
    # An unknown fixture name or dynamic parametrization can mask any inherited binding.
    if "*" in scope or "pytest_generate_tests" in scope:
        return {"*": None}
    return scope


def pinned_fixture_scopes(sources):
    """Read conftest layers once. Unavailable or invalid layers mask inherited fixtures."""
    scopes = {}
    for path, source in sources.items():
        try:
            nodes = ast.parse(source).body
        except (SyntaxError, UnicodeError, TypeError, ValueError, RecursionError):
            scopes[path] = {"*": None}
            continue
        scopes[path] = fixture_scope(nodes, path, static_imports(nodes, path))
    return scopes


def production_bindings(source, path):
    """Return local definitions, direct class methods and explicit import bindings."""
    try:
        body = ast.parse(source).body
    except (SyntaxError, UnicodeError, ValueError, RecursionError):
        return set(), {}, {}

    def definitions(nodes):
        bound = {}
        for node in nodes:
            for name in _bound_names(node):
                if name == "*":
                    bound.clear()
                else:
                    bound.pop(name, None)
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                bound[node.name] = node
        return bound

    local = definitions(body)
    methods = {}
    for name, node in local.items():
        if isinstance(node, ast.ClassDef) and not node.decorator_list and not node.keywords:
            members = definitions(node.body)
            if "__new__" not in members:
                methods[name] = set(members)
    return set(local), methods, static_imports(body, path)
