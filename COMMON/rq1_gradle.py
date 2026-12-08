"""Resolve duplicate JVM declarations in conventional source sets of a pinned Gradle build."""

from collections import defaultdict
from collections.abc import Mapping
from pathlib import PurePosixPath
import re

from .scope_jvm import _blocks, _strip_comments, _top_level


_PROJECT = r"""project\(\s*['"](:[\w.:-]+)['"]\s*\)"""
_SCRIPT = {"build.gradle", "build.gradle.kts"}
_SETTINGS = {"settings.gradle", "settings.gradle.kts"}
_SOURCE = re.compile(r"(.+)/src/(main|test)/(java|scala)/(.+)\.(java|scala)$")


def _project_directories(settings):
    """Read literal includes and remaps, including alternatives enabled by version flags."""
    included = set()
    for line in re.findall(r"(?m)^\s*include\s*\(?([^\n)]+)\)?\s*$", settings):
        if re.fullmatch(r"""[\s,'":\w.-]+""", line):
            included.update(":" + name.lstrip(":") for name in re.findall(r"""['"]([:\w.-]+)['"]""", line))
    directories = {name: {name[1:].replace(":", "/")} for name in included}
    aliases = {name: {name} for name in included}
    remaps = defaultdict(set)
    for match in re.finditer(_PROJECT + r"\s*\.\s*(projectDir|name)\s*=\s*([^\n;]+)", settings):
        name, kind, value = match.groups()
        if name not in included:
            continue
        if kind == "projectDir":
            literal = re.fullmatch(r"""file\(\s*['"]([\w./-]+)['"]\s*\)""", value.strip())
            path = PurePosixPath(literal[1]) if literal else None
            remaps[name].add(str(path) if path and not path.is_absolute() and ".." not in path.parts else None)
        else:
            literal = re.fullmatch(r"""['"]([\w.-]+)['"]""", value.strip())
            if literal:
                aliases[name].add(name.rpartition(":")[0] + ":" + literal[1])
            else:
                aliases[name].clear()
    directories.update(remaps)
    names = defaultdict(set)
    for name, paths in directories.items():
        if len(paths) == 1 and None not in paths and aliases[name]:
            names[next(iter(paths))].add(name)
    by_name = {}
    for directory, ids in names.items():
        if len(ids) == 1:
            for alias in aliases[next(iter(ids))]:
                by_name[alias] = directory if alias not in by_name else None
    return by_name


_UNKNOWN_SCOPE = "__rq1_unknown_gradle_script__"
_REWRITE = re.compile(r"\b(?:srcDirs?|setSrcDirs|setClasspath|setSource)\b|\bsourceSets\s*(?:\{|[.(][^\n]*\b(?:include|exclude)\b)|"
                      r"\b(?:classpath|compileClasspath|runtimeClasspath)\s*[+=]")
_APPLY = re.compile(r"\bapply\s*(?:\(\s*)?from\s*[:=]\s*([^\n;]+)")


def _expanded(sources, file, directory, names, parents=()):
    """Follow local apply-from calls, preserving their enclosing project/condition."""
    if file not in sources or file in parents:
        return _UNKNOWN_SCOPE
    source = _strip_comments(sources[file])
    top = _top_level(source)
    for key, val in re.findall(r"""(?m)^\s*(?:String|def|val)\s+(\w+)\s*=\s*['"]([\w.-]+)['"]\s*$""", top):
        if len(re.findall(rf"\b{re.escape(key)}\s*=(?!=)", source)) == 1:
            source = source.replace("${" + key + "}", val)

    if not _APPLY.search(source):
        return source
    # An apply inside project(":x") resolves relative to x's projectDir.
    regions = [(m.end(), m.end() + len(body), names.get(m[1]))
               for m, body in _blocks(source, _PROJECT, nested=True)]
    regions.extend((m.end(), m.end() + len(body), None)
                   for m, body in _blocks(source, r"\b(?:subprojects|allprojects)", nested=True))

    def applied(match):
        expression = match[1].strip()
        # Preserve a closing closure on one-line subprojects/project blocks.
        rest = ""
        if expression.endswith("}"):
            expression, rest = expression.rstrip("}").rstrip(), expression[len(expression.rstrip("}")):]
        literal = re.fullmatch(r"""(?:file\(\s*)?['"]([^'"]+)['"]\s*\)?\s*\)?""", expression)
        if not literal:
            return _UNKNOWN_SCOPE + rest
        path = literal[1]
        scopes = [(start, project) for start, end, project in regions if start <= match.start() < end]
        context = max(scopes)[1] if scopes else directory
        base = context
        if path.startswith(("$rootDir/", "${rootDir}/")):
            base, path = ".", path.split("/", 1)[1]
        elif path.startswith(("$projectDir/", "${projectDir}/")):
            path = path.split("/", 1)[1]
        if not base or not re.fullmatch(r"[\w./-]+", path) or path.startswith("/") or ".." in PurePosixPath(path).parts:
            return _UNKNOWN_SCOPE + rest
        target = str(PurePosixPath(base, path))
        return _expanded(sources, target, context, names, (*parents, file)) + rest

    return _APPLY.sub(applied, source)


class GradleProjects:
    def __init__(self, sources: Mapping[str, str]):
        self.projects = {}
        self.closures = {}
        self.deps = {}
        self.directories = set()
        settings = [path for path in sources if path in _SETTINGS]
        self.settings = settings[0] if len(settings) == 1 else None
        if not self.settings:
            return
        model = _expanded(sources, self.settings, ".", {})
        if _UNKNOWN_SCOPE in model or re.search(r"\.buildFileName\s*=", model):
            return
        names = _project_directories(model)
        directories = set(names.values()) - {None}
        if len(directories) < 2:
            return
        self.directories = directories
        bodies = defaultdict(list)
        plugin_bodies = defaultdict(list)
        shared = []
        nested = {str(PurePosixPath(path).parent) for path in sources
                  if path != self.settings and PurePosixPath(path).name in _SETTINGS}
        for directory in sorted(directories | {"."}):
            scripts = [str(PurePosixPath(directory, name)) for name in _SCRIPT
                       if str(PurePosixPath(directory, name)) in sources]
            if not scripts:
                continue
            if len(scripts) != 1:
                return
            source = _expanded(sources, scripts[0], directory, names)
            # Positive plugin evidence comes from declared projects. Also inspect
            # conditional project blocks in applied scripts for competing dependencies.
            declaration = r"^[ \t]*" + _PROJECT
            project_blocks = list(_blocks(source, declaration, nested=True))
            direct = {match.start() for match, _ in _blocks(source, declaration)}
            outside = list(source)
            for match, body in project_blocks:
                if target := names.get(match[1]):
                    bodies[target].append(body)
                    if match.start() in direct:
                        plugin_bodies[target].append(body)
                end = match.end() + len(body) + 1
                outside[match.start():end] = " " * (end - match.start())
            remaining = "".join(outside)
            if directory != ".":
                bodies[directory].append(remaining)
                plugin_bodies[directory].append(remaining)
                continue
            if _UNKNOWN_SCOPE in remaining:
                return
            shared.extend(body for _, body in _blocks(remaining, r"\b(?:subprojects|allprojects)"))
            # Unbound configure(...) targets can affect any project. Reject
            # source/classpath reconfiguration within these blocks.
            if any(_REWRITE.search(body) or re.search(r"\bdependencies\s*\{", body)
                   for _, body in _blocks(remaining, r"\bconfigure\([^)]*\)", nested=True)):
                return

        global_body = "\n".join(shared)
        for directory in directories:
            if any(PurePosixPath(directory).is_relative_to(base) for base in nested):
                continue
            body = global_body + "\n" + "\n".join(bodies[directory])
            dependencies = "\n".join(b for _, b in _blocks(body, r"\bdependencies", nested=True))
            literal = r"""\bproject\(\s*(?:path\s*[:=]\s*)?['"](:[\w.:-]+)['"]"""
            targets = re.findall(literal, dependencies)
            if (_UNKNOWN_SCOPE not in body and not re.search(r"\bdependencies\s*\.\s*add\b", body)
                    and all(names.get(t) for t in targets)
                    and len(targets) == len(re.findall(r"\bproject\s*\(", dependencies))
                    and not re.search(r"\bprojects\.", dependencies)):
                self.deps[directory] = {names[t] for t in targets}
            # A classpath or source-root rewrite invalidates the conventional test/main relationship.
            compile_tasks = (r"""\b(?:tasks\.(?:named|getByName)\(\s*['"]compile\w+['"]\s*\)"""
                             r"""|tasks\.withType\(\s*(?:JavaCompile|ScalaCompile)\s*\)|compileJava|compileScala)"""
                             r"(?:\.configure(?:Each)?)?")
            if (_REWRITE.search(body) or any(re.search(r"\b(?:exclude|include)\b", task)
                    for _, task in _blocks(body, compile_tasks, nested=True))):
                continue
            enabled = global_body + "\n" + "\n".join(plugin_bodies[directory])
            applied = r"""(?m)(?:^|;)\s*apply\s+plugin\s*:\s*['"](java|java-library|scala)['"]\s*(?:$|;)"""
            plugins = set(re.findall(applied, _top_level(enabled)))
            for _, declaration in _blocks(enabled, r"\bplugins"):
                syntax = r"""(?:id\s*\(?\s*['"](java|java-library|scala)['"]\s*\)?|(java|scala))"""
                for line in re.split(r"[;\n]", _top_level(declaration)):
                    plugin = re.fullmatch(syntax, line.strip())
                    if plugin:
                        plugins.add(plugin[1] or plugin[2])
            if plugins:
                self.projects[directory] = {"java", "scala"} if "scala" in plugins else {"java"}

    def _dependencies(self, project):
        if project not in self.closures:
            visited = set()
            pending = [project]
            while pending:
                current = pending.pop()
                if current in visited:
                    continue
                visited.add(current)
                if current not in self.deps:
                    visited = None
                    break
                pending.extend(self.deps[current] - visited)
            self.closures[project] = visited
        return self.closures[project]

    def select(self, test_path, declarations):
        test = _SOURCE.fullmatch(test_path)
        if not test or test[2] != "test" or test[3] != test[5] or test[3] not in self.projects.get(test[1], ()):
            return None
        owners = {}
        for path in declarations:
            source = _SOURCE.fullmatch(path)
            if (not source or source[2] != "main" or source[3] != source[5]
                    or source[1] not in self.directories or source[1] in owners):
                return None
            if source[1] == test[1] and source[3] not in self.projects[test[1]]:
                return None
            owners[source[1]] = path
        if test[1] not in owners:
            return None
        reachable = self._dependencies(test[1])
        if reachable is not None and reachable.intersection(owners) == {test[1]}:
            return owners[test[1]]
        return None
