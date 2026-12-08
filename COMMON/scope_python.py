"""Static evidence from pytest settings, CI test commands and pytest item markers."""

import ast
import re
import shlex
import tomllib
from collections import defaultdict
from configparser import ConfigParser, Error as IniError
from fnmatch import fnmatchcase
from pathlib import PurePosixPath

import yaml


class _WorkflowLoader(yaml.SafeLoader):
    """Bound alias expansion work before inspecting untrusted workflow data."""

    def __init__(self, stream):
        super().__init__(stream)
        self.alias_count = 0

    def compose_node(self, parent, index):
        if self.check_event(yaml.events.AliasEvent):
            self.alias_count += 1
            if self.alias_count > 64:
                raise yaml.YAMLError("too many workflow aliases to resolve statically")
        return super().compose_node(parent, index)


def _path(text, base="."):
    if not isinstance(text, str) or not re.fullmatch(r"[\w./ -]+", text):
        return None
    path = PurePosixPath(text)
    if path.is_absolute() or ".." in path.parts:
        return None
    return str(PurePosixPath(base) / path)


def _within(path, root):
    return root == "." or path == root or path.startswith(root + "/")


def _test_tree(path):
    """Anchor CI suite comparisons at a shared, explicitly test-only directory."""
    parts = PurePosixPath(path).parts
    for index, part in enumerate(parts):
        if part.lower() in {"tests", "test", "specs", "spec"}:
            return "/".join(parts[:index + 1])
    return None


def _pytest_options(source, text):
    if source.endswith(".toml"):
        table = tomllib.loads(text).get("tool", {}).get("pytest", {})
        return table.get("ini_options", table)
    config = ConfigParser(interpolation=None)
    config.read_string(text)
    return config["pytest"] if config.has_section("pytest") else {}


def _addopts_rules(source, text, dirs, notes):
    base = PurePosixPath(source).parent
    options = _pytest_options(source, text)
    args = options.get("addopts", ())
    args = shlex.split(args) if isinstance(args, str) else args
    if not isinstance(args, (tuple, list)) or not all(isinstance(s, str) for s in args):
        raise ValueError("unsupported pytest addopts")
    rules = {}
    tokens = iter(args)
    for arg in tokens:
        flag, _, value = arg.partition("=")
        if flag not in {"--ignore", "--ignore-glob"}:
            continue
        value = value or next(tokens, "")
        if flag == "--ignore":
            folder = _path(value, base)
            matched = [folder] if folder in dirs else []
        else:
            # Only a trailing wildcard covering all children justifies pruning a directory.
            pattern = re.fullmatch(r"((?:\*\*/)?[\w./-]+?)/\*{1,2}", value)
            if not pattern or ".." in PurePosixPath(value).parts or value.startswith("/"):
                notes.append(f"{source}: retained files for unsupported pytest scope {arg}.")
                continue
            pattern = str(base / pattern[1])
            matched = [folder for folder in dirs if fnmatchcase(folder, pattern)]
        line = next((i for i, row in enumerate(text.splitlines(), 1)
                     if not row.lstrip().startswith("#") and value in row), 1)
        for folder in matched:
            if _test_tree(folder):
                rules[folder] = {"source": f"{source}:{line}", "reason": f"pytest addopts {flag}={value}"}
    return rules


def _suite(name):
    if not isinstance(name, str):
        return None
    words = re.sub(r"(integration|unit)tests?\b", r"\1 tests", name.lower())
    unit = re.search(r"\bunit\b", words.replace("_", "-"))
    integration = re.search(r"\b(?:integration|system|e2e|benchmark)\b", words.replace("_", "-"))
    if unit and integration:
        return "mixed"
    return "unit" if unit else "integration" if integration else None


def _runs(configs, notes):
    """Read actual run steps and inherit GitHub Actions' working-directory defaults."""
    for source, text in configs.items():
        if not re.fullmatch(r"\.github/workflows/[^/]+\.ya?ml", source):
            continue
        if not re.search(r"pytest|\.sh\b", text):
            continue
        try:
            document = yaml.load(text, Loader=_WorkflowLoader) or {}
            jobs = document.get("jobs", {})
            for name, job in jobs.items():
                steps = job.get("steps", [])
                # A checkout under a different prefix or from a different repository
                # makes the runner's paths ambiguous against this repository tree.
                if any(step.get("uses", "").startswith("actions/checkout@") and
                       {"path", "repository", "ref"}.intersection(step.get("with", {})) for step in steps):
                    continue
                default = document.get("defaults", {}).get("run", {}).get("working-directory", ".")
                default = job.get("defaults", {}).get("run", {}).get("working-directory", default)
                for index, step in enumerate(steps, 1):
                    kind = (_suite(step.get("name")) or _suite(job.get("name")) or
                            _suite(name) or _suite(document.get("name")))
                    run = step.get("run")
                    if kind in {"unit", "integration"} and isinstance(run, str):
                        cwd = _path(step.get("working-directory", default))
                        if cwd:
                            yield kind, cwd, run, f"{source} [{name}, step {index}]"
                        elif "pytest" in run or ".sh" in run:
                            notes.append(f"{source}: retained paths for dynamic working-directory in {name}.")
                            yield kind, None, run, f"{source} [{name}, step {index}]"
        except (yaml.YAMLError, AttributeError, TypeError, RecursionError, ValueError):
            notes.append(f"{source}: unsupported workflow structure; retained uncertain paths.")


def _command_lines(text):
    if re.search(r"(?m)^\s*(?:cd|pushd|popd|eval|source|\.)\s", text):
        return
    for line in text.replace("\\\n", " ").splitlines():
        try:
            tokens = shlex.split(line, comments=True)
        except ValueError:
            continue
        if not tokens or any(token in {"&&", "||", "|", ";"} for token in tokens):
            continue
        yield tokens


def _script(tokens, cwd, paths):
    if tokens and tokens[0] in {"bash", "sh"}:
        tokens = tokens[1:]
    if len(tokens) == 1 and tokens[0].endswith(".sh"):
        path = _path(tokens[0], cwd)
        if path in paths:
            return path
    return None


def workflow_script_paths(configs: dict[str, str], paths: set[str]) -> set[str]:
    """Tracked, literal scripts directly invoked by named unit/integration CI steps."""
    return {path for _, cwd, run, _ in _runs(configs, []) if cwd
            for tokens in _command_lines(run) if (path := _script(tokens, cwd, paths))}


def _pytest_args(tokens):
    while tokens and re.fullmatch(r"\w+=[^;]*", tokens[0]):
        tokens = tokens[1:]
    if tokens[:2] in (["uv", "run"], ["poetry", "run"]):
        tokens = tokens[2:]
    if len(tokens) >= 3 and re.fullmatch(r"python(?:3(?:\.\d+)?)?", tokens[0]) and tokens[1] == "-m":
        tokens = tokens[2:]
    return tokens[1:] if tokens and tokens[0] == "pytest" else None


def _command_roots(args, cwd, paths, dirs, *, unit):
    roots = set()
    tokens = iter(args)
    for arg in tokens:
        if arg == "$@":
            continue
        if arg in {"-n", "--dist", "--maxfail", "--durations", "--durations-min", "--junit-xml",
                   "--rootdir", "--confcutdir", "--basetemp", "--cov", "--cov-report", "-o", "--override-ini", "-p"}:
            next(tokens, None)
        elif arg in {"-k", "-m", "--deselect", "--ignore", "--ignore-glob", "-c"}:
            # This command takes only a subset of items below its positional roots.
            if not unit:
                return set()
            next(tokens, None)
        elif arg.startswith(("-m", "-k")):
            if not unit:
                return set()
        elif arg.startswith("-"):
            if not re.fullmatch(r"-[qvsx]+|--(?:cache-clear|disable-warnings)|"
                                r"--(?:dist|maxfail|durations(?:-min)?|junit-xml|cov(?:-report|-fail-under)?)=.*", arg):
                return None
        else:
            target = _path(arg, cwd)
            if target is None:
                return None
            if target in paths or target in dirs:
                roots.add(target)
    return roots or None


def inspect_python_scope(configs: dict[str, str], paths: set[str], existing_rules=None) -> tuple[dict[str, dict], list[str]]:
    dirs = {str(parent) for path in paths for parent in PurePosixPath(path).parents}
    rules, notes = dict(existing_rules or {}), []

    def add(folder, rule):
        previous = rules.get(folder)
        if previous is None:
            rules[folder] = dict(rule, kind="folder")
        elif (previous["source"], previous["reason"]) != (rule["source"], rule["reason"]):
            extra = previous.get("also_supported_by", [])
            if rule not in extra:
                rules[folder] = dict(previous, also_supported_by=[*extra, rule])

    for source, text in configs.items():
        if PurePosixPath(source).name not in {"pyproject.toml", "pytest.ini", ".pytest.ini"}:
            continue
        try:
            for folder, rule in _addopts_rules(source, text, dirs, notes).items():
                add(folder, rule)
        except (ValueError, TypeError, AttributeError, IniError):
            notes.append(f"{source}: unsupported pytest options; retained uncertain paths.")

    suites = {"unit": defaultdict(set), "integration": defaultdict(set)}
    overriding_roots = set()
    unresolved_unit_root = False
    for kind, cwd, run, location in _runs(configs, notes):
        if cwd is None:
            if kind == "unit":
                unresolved_unit_root = True
            continue
        commands = []
        for tokens in _command_lines(run):
            script = _script(tokens, cwd, paths)
            if script and script in configs:
                commands.extend((cmd, f"{location} -> {script}") for cmd in _command_lines(configs[script]))
            else:
                commands.append((tokens, location))
        for tokens, evidence in commands:
            args = _pytest_args(tokens)
            if args is not None:
                roots = _command_roots(args, cwd, paths, dirs, unit=kind == "unit")
                if roots is None:
                    notes.append(f"{evidence}: pytest target could not be resolved; retained uncertain paths.")
                    roots = {cwd} if kind == "unit" else set()
                if kind == "unit" and any(re.match(r"^(?:-o|--override-ini=)?addopts=", arg) for arg in args):
                    overriding_roots.update(roots)
                for path in roots:
                    suites[kind][path].add(evidence)

    units = suites["unit"]
    for root, locations in sorted(units.items()):
        notes.append(f"Unit pytest target {root} in {min(locations)}.")
    for folder in list(rules):
        # An explicit positional test target can request a path ignored during ordinary recursion.
        if rules[folder].get("kind") == "file" and not folder.endswith(".py"):
            continue
        if any(_within(root, folder) for root in units) or any(_within(folder, root) for root in overriding_roots):
            notes.append(f"{folder}: retained because an explicit unit target overlaps its pytest ignore rule.")
            del rules[folder]
    for folder, locations in suites["integration"].items():
        tree = _test_tree(folder)
        if not tree or folder not in dirs or folder == tree:
            continue
        related = [root for root in units if _test_tree(root) == tree]
        if related and not unresolved_unit_root and not any(_within(root, folder) or _within(folder, root) for root in units):
            unit_source = min(e for root in related for e in units[root])
            add(folder, {"source": f"{min(locations)}; {unit_source}",
                         "reason": "Dedicated integration pytest root, disjoint from declared unit roots in its test tree"})
    return rules, sorted(set(notes))


def _unit_roots(configs):
    """Find literal roots of a Make unit target with the positive -m unit selector."""
    roots = set()
    for source, text in configs.items():
        if PurePosixPath(source).name != "Makefile":
            continue
        target = False
        for line in text.replace("\\\n", " ").splitlines():
            if not line.startswith("\t"):
                if line.strip() and not line.lstrip().startswith("#"):
                    target = bool(re.match(r"^(?:test|tests|unit|unit[-_]tests?|test[-_]unit)\s*:", line))
                continue
            if not target:
                continue
            for tokens in _command_lines(line.strip().lstrip("@+-")):
                # Make runners and forwarded arguments are advisory; match the default recipe.
                tokens = [t for t in tokens if not re.fullmatch(r"\$\([A-Za-z_]\w*\)", t)]
                args = _pytest_args(tokens)
                if not args or not any(pair == ("-m", "unit") for pair in zip(args, args[1:])):
                    continue
                # Only accept the initial positional roots. Later arguments may be values for options.
                for arg in args:
                    if arg.startswith("-"):
                        break
                    root = _path(arg, PurePosixPath(source).parent)
                    if root and _test_tree(root):
                        roots.add(root)
    return roots


def _string_set(node):
    if isinstance(node, (ast.Set, ast.List, ast.Tuple)) and all(
        isinstance(e, ast.Constant) and isinstance(e.value, str) for e in node.elts
    ):
        return frozenset(e.value for e in node.elts)
    return None


def _default_unit_hook(module, hook):
    """Require the loop to add unit exactly when no existing marker belongs to a literal set."""
    assignments = {target.id: _string_set(node.value) for node in module.body if isinstance(node, ast.Assign)
                   for target in node.targets if isinstance(target, ast.Name)}
    body = [node for node in hook.body if not (isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant))]
    if len(body) != 1 or not isinstance(body[0], ast.For):
        return None
    loop = body[0]
    if not isinstance(loop.target, ast.Name) or not isinstance(loop.iter, ast.Name):
        return None
    if loop.iter.id != "items" or not any(arg.arg == "items" for arg in hook.args.args):
        return None
    item = loop.target.id
    for gen in (n for n in ast.walk(loop) if isinstance(n, ast.GeneratorExp)):
        if len(gen.generators) != 1 or not isinstance(gen.generators[0].target, ast.Name):
            continue
        marker = gen.generators[0].target.id
        for name, values in assignments.items():
            if values is None:
                continue
            expected = (f"for {item} in items:\n"
                        f" if not any({marker}.name in {name} for {marker} in {item}.iter_markers()):\n"
                        f"  {item}.add_marker('unit')")
            if ast.dump(loop) == ast.dump(ast.parse(expected).body[0]):
                return values
    return None


def pytest_item_policy(configs: dict[str, str]) -> dict[str, frozenset[str] | None]:
    """Map test roots to static default-unit markers, with unknown hooks overriding a parent."""
    roots = _unit_roots(configs)
    if not roots:
        return {}
    for source, text in configs.items():
        if PurePosixPath(source).name in {"pyproject.toml", "pytest.ini", ".pytest.ini"}:
            try:
                opts = _pytest_options(source, text)
                custom = any(key in opts for key in ("python_files", "python_classes", "python_functions"))
            except (ValueError, TypeError, AttributeError, IniError):
                custom = True
            if custom:
                base = str(PurePosixPath(source).parent)
                roots = {r for r in roots if not (_within(r, base) or _within(base, r))}
    if not roots:
        return {}
    policy = {}
    for source, text in configs.items():
        if PurePosixPath(source).name != "conftest.py" or "pytest_collection_modifyitems" not in text:
            continue
        directory = str(PurePosixPath(source).parent)
        try:
            module = ast.parse(text)
            hooks = [node for node in module.body if isinstance(node, ast.FunctionDef)
                     and node.name == "pytest_collection_modifyitems"]
            markers = _default_unit_hook(module, hooks[0]) if len(hooks) == 1 else None
        except (SyntaxError, ValueError, RecursionError):
            markers = None
        for root in roots:
            if _within(root, directory) or _within(directory, root):
                common = root if _within(root, directory) else directory
                # Multiple applicable hooks can change each other's marks.
                policy[common] = markers if common not in policy else None
    return policy


def _markers(node):
    """Extract simple pytest.mark annotations. Dynamic markers produce an unknown flag."""
    if isinstance(node, (ast.List, ast.Tuple)):
        return set().union(*(_markers(v) for v in node.elts))
    name = ast.unparse(node.func if isinstance(node, ast.Call) else node)
    match = re.fullmatch(r"pytest\.mark\.(\w+)", name)
    if match:
        if match[1] == "parametrize":
            if any(isinstance(n, ast.keyword) and n.arg == "marks" for n in ast.walk(node)):
                return {"?"}
            if isinstance(node, ast.Call) and len(node.args) >= 2:
                if not isinstance(node.args[1], (ast.Tuple, ast.List)):
                    return {"?"}
        return {match[1]}
    return {"?"}


def classify_pytest_items(path: str, source: str | bytes, policy: dict, *, match_filename=None) -> dict[str, str]:
    """Apply a verified unit policy to default or explicitly configured Python test filenames."""
    rules = [markers for root, markers in policy.items() if _within(path, root)]
    if not rules or any(markers is None for markers in rules):
        return {}
    if not (re.fullmatch(r"(?:test_.*|.*_test)\.py", PurePosixPath(path).name)
            or match_filename is not None and match_filename(path)):
        return {}
    nonunit = set().union(*rules)
    try:
        module = ast.parse(source)
    except (SyntaxError, ValueError, UnicodeError, RecursionError):
        return {}
    items = {}

    def scan(body, prefix, inherited):
        marks = set(inherited)
        for node in body:
            if isinstance(node, ast.Assign) and any(isinstance(n, ast.Name) and n.id == "pytestmark"
                                                    for n in node.targets):
                marks.update(_markers(node.value))
            if isinstance(node, ast.ImportFrom) and any(
                (alias.asname or alias.name).startswith(("Test", "test_")) or alias.name == "*" for alias in node.names
            ):
                items["<imported tests>"] = "unknown"
            if isinstance(node, ast.Assign) and any(
                isinstance(target, ast.Attribute) and target.attr in {"pytestmark", "__test__"}
                for target in node.targets
            ):
                items["<dynamic collection>"] = "unknown"
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name in {
                "pytest_generate_tests", "pytest_collection_modifyitems"
            }:
                items["<dynamic collection>"] = "unknown"
        for node in body:
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                continue
            decorated = marks.union(*(_markers(dec) for dec in node.decorator_list))
            if isinstance(node, ast.ClassDef):
                if node.name.startswith("Test") or node.bases and any("TestCase" in ast.unparse(b) for b in node.bases):
                    if prefix or node.bases:
                        items[f"{prefix}{node.name}.<inherited or nested tests>"] = "unknown"
                    scan(node.body, f"{prefix}{node.name}.", decorated)
            elif node.name.startswith("test_"):
                if any(ast.unparse(dec.func if isinstance(dec, ast.Call) else dec) == "pytest.fixture"
                       for dec in node.decorator_list):
                    continue
                if "?" in decorated:
                    status = "unknown"
                elif "unit" in decorated or not nonunit.intersection(decorated):
                    status = "unit"
                else:
                    status = "non_unit"
                items[prefix + node.name] = status
    scan(module.body, "", set())
    return items
