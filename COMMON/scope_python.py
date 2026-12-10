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

from .scope_breeze import inspect_breeze_scope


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


# Direct ordinary-runner ignores (not a tox or shell interpreter).  A command
# can provide positive exclusion evidence only when its invocation, collection
# roots and ignored target are all literal. Other ordinary invocations that
# could collect the same target veto that exclusion unless they ignore it too.
_PYTEST_VALUE_FLAGS = frozenset({
    "--color", "--capture", "--durations", "--durations-min", "--timeout", "-n", "--dist",
    "-m", "-k", "-o", "--override-ini", "--maxfail", "--junit-xml", "--junitxml",
})
_PYTEST_SWITCH_FLAGS = frozenset({
    "--disable-warnings", "--no-header", "--no-summary", "--cache-clear", "--verbose", "--quiet",
    "--strict-markers", "--strict-config", "--showlocals", "--exitfirst", "--benchmark-disable",
})
_ORDINARY_JOB_NAMES = frozenset({"test", "tests", "test-python", "tests-python", "python-test", "python-tests"})
_TOX_PY_ENV = re.compile(r"(?:py(?:\d+(?:\.\d+)?|(?:py){1,2}\d*(?:\.\d+)?|jion)?|unit|unit[-_]tests?|tests?)$")
_TOX_SCOPE_KEYS = frozenset({"commands", "commands_pre", "commands_post", "changedir", "change_dir",
                             "setenv", "set_env", "passenv", "pass_env"})
_TOX_SEPARATE_FACTOR = re.compile(r"(?:^|[-_])(?:dist|wheel|integration|benchmark|e2e|system|coverage|lint|docs|mypy)(?:$|[-_])")
_SHELL_CONTROL = re.compile(r"(?m)^\s*(?:cd|pushd|popd|source|eval|if|for|while|case|export|unset|set|\.)\s")


def _default_test_roots(configs, cwd, dirs):
    """Do not infer pytest's implicit collection tree when testpaths is absent."""
    for name in ("pytest.ini", ".pytest.ini", "pyproject.toml"):
        source = str(PurePosixPath(cwd) / name)
        if source not in configs:
            continue
        try:
            value = _pytest_options(source, configs[source]).get("testpaths", [])
            words = shlex.split(value) if isinstance(value, str) else value
            if not isinstance(words, (list, tuple)) or not words:
                return None
            roots = {_path(word, cwd) for word in words}
            if None in roots or not all(root in dirs and _test_tree(root) for root in roots):
                return None
            return roots
        except (IniError, ValueError, TypeError, AttributeError):
            return None
    return None


def _literal_runner_command(line, cwd, configs, paths, dirs, source, runner, notes):
    """Return (roots, rules), or (None, {}) for ambiguous pytest invocations."""
    try:
        tokens = shlex.split(line, comments=True)
    except ValueError:
        return None, {}
    if (not tokens or any(re.search(r"[\x00\n\r$`{};&|<>]", token) for token in tokens)
            or any(re.match(r"PYTEST_\w+=", token) for token in tokens)):
        return None, {}
    args = _pytest_args(tokens)
    if args is None:
        return None, {}
    roots, ignores = set(), []
    index = 0
    while index < len(args):
        arg = args[index]
        index += 1
        flag, sep, value = arg.partition("=")
        if flag in _PYTEST_VALUE_FLAGS | {"--ignore", "--ignore-glob"}:
            if not sep:
                if index >= len(args) or args[index].startswith("-"):
                    return None, {}
                value = args[index]
                index += 1
            if not value:
                return None, {}
            if flag in {"-o", "--override-ini"} and not re.fullmatch(r"log_cli=(?:True|False|true|false|0|1)", value):
                return None, {}  # could change testpaths/addopts/collection semantics
            if flag in {"--ignore", "--ignore-glob"}:
                ignores.append((flag, value))
        elif arg in _PYTEST_SWITCH_FLAGS or re.fullmatch(r"-[qvsxrfa]+", arg):
            continue
        elif arg.startswith("-"):
            return None, {}  # unknown option arity or collection semantics
        else:
            root = _path(arg, cwd)
            if root is None or root not in dirs and root not in paths:
                return None, {}
            roots.add(root)
    if not roots:
        roots = _default_test_roots(configs, cwd, dirs)
    if not roots:
        return None, {}
    found = {}
    for flag, value in ignores:
        if flag == "--ignore":
            target = _path(value, cwd)
            candidates = [target] if target in dirs or target in paths else []
            if not candidates:
                notes.append(f"{source}: literal pytest ignore target {value!r} could not be resolved.")
        else:
            # A quoted leading-star basename pattern matches the absolute
            # collection path whenever it matches its basename. Resolve only
            # exact tracked .py paths, not parent directories or broader globs.
            if (not re.fullmatch(r"\*[\w.-]*[\w-][\w.*-]*", value) or value.count("*") > 3
                    or value in {"*.py", "*.pyi"}):
                notes.append(f"{source}: unsupported pytest ignore-glob {value!r}; retained uncertain paths.")
                continue
            if runner == "GitHub Actions" and not any(quote + value + quote in line for quote in ('"', "'")):
                notes.append(f"{source}: unquoted shell pytest ignore-glob {value!r}; retained uncertain paths.")
                continue
            candidates = [path for path in paths if path.endswith(".py")
                          and fnmatchcase(PurePosixPath(path).name, value)]
            if len(candidates) > 512:
                notes.append(f"{source}: pytest ignore-glob {value!r} exceeds the static path bound; retained uncertain paths.")
                continue
        for target in candidates:
            if any(root in dirs and _test_tree(root) and target != root and _within(target, root) for root in roots):
                found[target] = {"source": source, "reason": f"Ordinary {runner} pytest {flag}={value}",
                                 "kind": "file" if target in paths else "folder"}
    return roots, found


def _ordinary_job(document, name, job, step):
    """A generic step name in an integration/service job is not a unit runner."""
    names = [document.get("name"), name, job.get("name"), step.get("name")]
    explicit_unit = any(_suite(value) == "unit" for value in names)
    if any(_suite(value) in {"integration", "mixed"} for value in names) or (job.get("services") and not explicit_unit):
        return False
    if any(isinstance(value, str) and re.search(r"\b(?:examples?|coverage|smoke|docs|documentation|lint)\b",
                                               value.lower().replace("_", "-").replace("-", " ")) for value in names):
        return False
    normalized = name.lower().replace("_", "-") if isinstance(name, str) else ""
    return normalized in _ORDINARY_JOB_NAMES or explicit_unit


def _command_source(source, text, line):
    """Use exact unique source line when available; never invent a line number."""
    def match(value):
        value = value.strip()
        if value == line.strip():
            return True
        # INI command assignment and YAML inline scalar representations.
        prefix = r"commands(?:_pre|_post)?\s*=\s*" if PurePosixPath(source).name == "tox.ini" else r"(?:-\s+)?run:\s*"
        return re.fullmatch(prefix + re.escape(line.strip()), value) is not None
    matches = [number for number, value in enumerate(text.splitlines(), 1) if match(value)]
    return f"{source}:{matches[0]}" if len(matches) == 1 else source


def _ordinary_ci_commands(configs, notes):
    for source, text in configs.items():
        if not re.fullmatch(r"\.github/workflows/[^/]+\.ya?ml", source) or "pytest" not in text:
            continue
        try:
            document = yaml.load(text, Loader=_WorkflowLoader) or {}
            for name, job in document.get("jobs", {}).items():
                steps = job.get("steps", [])
                checkout_uncertain = any(step.get("uses", "").startswith("actions/checkout@") and
                                         {"path", "repository", "ref"}.intersection(step.get("with", {}))
                                         for step in steps)
                workflow_defaults = document.get("defaults", {}).get("run", {})
                job_defaults = job.get("defaults", {}).get("run", {})
                default = job_defaults.get("working-directory", workflow_defaults.get("working-directory", "."))
                default_shell = job_defaults.get("shell", workflow_defaults.get("shell"))
                env_file_override = any(isinstance(step.get("run"), str) and
                                        "GITHUB_ENV" in step["run"] and "PYTEST" in step["run"] for step in steps)
                for index, step in enumerate(steps, 1):
                    run = step.get("run")
                    if not isinstance(run, str) or not re.search(r"\bpytest\b", run) or not _ordinary_job(document, name, job, step):
                        continue
                    cwd = _path(step.get("working-directory", default))
                    location = f"{source} [{name}, step {index}]"
                    # Environment/cwd mutations and shell control flow can change
                    # collection. Keep these commands only as uncertainty evidence.
                    env_override = any(any(isinstance(key, str) and key.startswith("PYTEST_") for key in thing.get("env", {}))
                                       for thing in (document, job, step))
                    if (cwd is None or checkout_uncertain or env_override or env_file_override or
                            step.get("if") is not None or job.get("if") is not None or
                            step.get("shell", default_shell) not in {None, "bash", "sh"} or _SHELL_CONTROL.search(run)):
                        yield None, cwd or ".", location, "GitHub Actions"
                        continue
                    for line in run.replace("\\\n", " ").splitlines():
                        if re.search(r"\bpytest\b", line) and not line.lstrip().startswith("#"):
                            yield line, cwd, _command_source(source, text, line), "GitHub Actions"
        except (yaml.YAMLError, AttributeError, TypeError, RecursionError, ValueError):
            notes.append(f"{source}: unsupported workflow structure; retained uncertain paths.")
            yield None, ".", source, "GitHub Actions"


def _tox_commands(configs, notes):
    """Inspect ordinary testenv declarations only; never run or interpolate tox."""
    for source, text in configs.items():
        if PurePosixPath(source).name != "tox.ini" or "pytest" not in text:
            continue
        base = str(PurePosixPath(source).parent)
        try:
            config = ConfigParser(interpolation=None)
            config.read_string(text)
        except (IniError, ValueError):
            notes.append(f"{source}: unsupported tox configuration; retained uncertain paths.")
            yield None, base, source, "tox"
            continue
        defaults = config["testenv"] if config.has_section("testenv") else {}
        # Only default testenv or ordinary Python/unit/test environments. A
        # separate benchmark, integration, coverage or distribution environment
        # does not redefine the ordinary test suite's explicit ignored paths.
        ordinary_sections = []
        for name in config.sections():
            if not name.startswith("testenv:"):
                continue
            envnames = name.split(":", 1)[1]
            # Literal lists are recognized. Dynamic/factor-expanded definitions
            # that could alter ordinary commands are uncertainty, not evidence.
            if all(_TOX_PY_ENV.fullmatch(env.strip()) for env in envnames.split(",")):
                ordinary_sections.append(config[name])
            elif ((any(char in envnames for char in "{},") and re.search(r"\b(?:py|unit|test)", envnames)) or
                    (re.search(r"\b(?:py[\w.]*|unit|tests?)[-_]", envnames) and not _TOX_SEPARATE_FACTOR.search(envnames))):
                if _TOX_SCOPE_KEYS.intersection(config[name]):
                    yield None, base, source, "tox"
        envlist = config["tox"].get("envlist", config["tox"].get("env_list", "")) if config.has_section("tox") else ""
        if envlist and not any(_TOX_PY_ENV.fullmatch(env.strip()) for env in re.split(r"[,\s]+", envlist)) \
                and not re.search(r"(?:^|[,\s])py\{[\w.,]+\}(?:$|[,\s])", envlist):
            # An explicitly specialized-only environment list cannot establish
            # that the default testenv is actually an ordinary test runner.
            sections = ordinary_sections
        else:
            sections = ([defaults] if config.has_section("testenv") else []) + ordinary_sections
        seen = set()
        for section in sections:
            commands = []
            for key in ("commands_pre", "commands", "commands_post"):
                value = section.get(key, defaults.get(key, ""))
                if value not in commands:
                    commands.append(value)
            command = "\n".join(commands)
            if not re.search(r"\bpytest\b", command):
                if section is not defaults and any(key in section for key in ("commands", "commands_pre", "commands_post")):
                    yield None, base, source, "tox"
                continue
            cwd_setting = section.get("changedir", section.get("change_dir", defaults.get(
                "changedir", defaults.get("change_dir", "."))))
            cwd = base if cwd_setting in {".", "{toxinidir}", "{tox_root}"} else _path(cwd_setting, base)
            env = section.get("setenv", defaults.get("setenv", "")) + section.get("set_env", defaults.get("set_env", ""))
            inherited = section.get("passenv", defaults.get("passenv", "")) + section.get("pass_env", defaults.get("pass_env", ""))
            if (cwd is None or "PYTEST_" in env or any(fnmatchcase("PYTEST_ADDOPTS", word) for word in inherited.split())
                    or _SHELL_CONTROL.search(command)):
                yield None, base, source, "tox"
                continue
            for line in command.replace("\\\n", " ").splitlines():
                if not re.search(r"\bpytest\b", line) or line.lstrip().startswith("#") or (line, cwd) in seen:
                    continue
                seen.add((line, cwd))
                yield line, cwd, _command_source(source, text, line), "tox"


def inspect_runner_ignores(configs, paths, dirs):
    """Resolve literal ignores shared by overlapping ordinary runner commands."""
    notes, invocations = [], []
    for line, cwd, source, runner in (*_tox_commands(configs, notes), *_ordinary_ci_commands(configs, notes)):
        roots, rules = (_literal_runner_command(line, cwd, configs, paths, dirs, source, runner, notes)
                        if line is not None else (None, {}))
        invocations.append((roots or {cwd}, rules))
        if roots is None and (line is None or "--ignore" in line):
            notes.append(f"{source}: ordinary pytest command could not be resolved; retained uncertain paths.")
    candidates = {target for _, rules in invocations for target in rules}
    result = {}
    for target in sorted(candidates):
        supporting = []
        for roots, rules in invocations:
            if not any(_within(target, root) or _within(root, target) for root in roots):
                continue
            covered = next((rule for ignored, rule in rules.items() if ignored == target or
                            rule.get("kind") == "folder" and _within(target, ignored)), None)
            if covered is None:
                notes.append(f"{target}: retained because an ordinary pytest command did not establish its exclusion.")
                break
            if target in rules and rules[target] not in supporting:
                supporting.append(rules[target])
        else:
            if supporting:
                first = supporting[0]
                # Adjacent lines in the same source establish the shared
                # serial/non-serial ignore; compact provenance to a line range.
                source, _, line = first["source"].rpartition(":")
                same = [rule for rule in supporting if rule["reason"] == first["reason"] and
                        rule["source"].startswith(source + ":") and rule["source"].rsplit(":", 1)[1].isdigit()]
                lines = sorted({int(rule["source"].rsplit(":", 1)[1]) for rule in same}) if line.isdigit() else []
                if lines and lines == list(range(lines[0], lines[-1] + 1)) and len(lines) > 1:
                    first = dict(first, source=f"{source}:{lines[0]}-{lines[-1]}")
                    supporting = [rule for rule in supporting if rule not in same]
                else:
                    supporting = supporting[1:]
                if supporting:
                    first = dict(first, also_supported_by=supporting)
                result[target] = first
    return result, notes


def inspect_python_scope(configs: dict[str, str], paths: set[str], existing_rules=None) -> tuple[dict[str, dict], list[str]]:
    dirs = {str(parent) for path in paths for parent in PurePosixPath(path).parents}
    rules, notes = dict(existing_rules or {}), []

    def add(folder, rule):
        previous = rules.get(folder)
        if previous is None:
            rules[folder] = {"kind": "folder", **rule}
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

    breeze_rules, breeze_notes = inspect_breeze_scope(configs, dirs)
    for folder, rule in breeze_rules.items():
        add(folder, rule)
    notes.extend(breeze_notes)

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
                if kind == "unit" and any(re.match(
                    r"^(?:-o|--override-ini=)?(?:addopts|norecursedirs)=", arg) for arg in args):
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
    runner_rules, runner_notes = inspect_runner_ignores(configs, paths, dirs)
    notes.extend(runner_notes)
    for target, rule in runner_rules.items():
        # Existing explicit unit roots (including a recognised shell script)
        # can still contradict an otherwise proven ordinary runner ignore.
        if (unresolved_unit_root or any(_within(root, target) for root in units)
                or any(_within(target, root) for root in overriding_roots)):
            notes.append(f"{target}: retained because an explicit unit target overlaps its runner ignore rule.")
            continue
        add(target, rule)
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
