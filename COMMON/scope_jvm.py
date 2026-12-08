"""Recognize literal JVM suite declarations without evaluating repository build code."""

from collections import defaultdict
from fnmatch import fnmatchcase
from pathlib import PurePosixPath as Path
import re
from xml.etree import ElementTree as ET

# Keep braces in strings/comments out of Groovy block matching and preserve offsets.
_LEXEMES = re.compile(r"(?s:" r"\"\"\".*?\"\"\"|'''.*?'''|\"(?:\\.|[^\"\\])*\"|'(?:\\.|[^'\\])*'|/\*.*?\*/)|//[^\n]*")
_SUITE = re.compile(r"(?:integration[-_ ]?tests?|(?:^|[-_ ])e2e(?:$|[-_ ]))", re.I)
_BUILD = {"build.gradle", "build.gradle.kts"}
_SETTINGS = {"settings.gradle", "settings.gradle.kts"}


def _strip_comments(text):
    return _LEXEMES.sub(lambda m: re.sub(r"[^\n]", " ", m[0]) if m[0].startswith("/") else m[0], text)


def _brace_ranges(text):
    mask = _LEXEMES.sub(lambda m: " " * len(m[0]), text)
    pairs, depths, stack = {}, {}, []
    for token in re.finditer(r"[{}]", mask):
        pos = token.start()
        if token[0] == "{":
            depths[pos] = len(stack)
            stack.append(pos)
        elif stack:
            pairs[stack.pop()] = pos
    return pairs, depths


def _top_level(text):
    """Mask closure bodies before reading unconditional Gradle declarations."""
    pairs, depths = _brace_ranges(text)
    chars = list(text)
    for start, end in pairs.items():
        if depths[start] == 0:
            chars[start:end + 1] = re.sub(r"[^\n]", " ", text[start:end + 1])
    return "".join(chars)


def _blocks(text, expression, *, nested=False):
    """Yield matching declarations and bodies, at the current brace depth by default."""
    pairs, depths = _brace_ranges(text)
    for match in re.finditer(expression + r"\s*\{", text, re.M):
        start = match.end() - 1
        if start in pairs and (nested or depths[start] == 0):
            yield match, text[start + 1:pairs[start]]


def _profile_rules(poms, directories):
    """Require both an opt-in reactor profile and a child identified as a test module."""
    rules = {}
    for source, root in poms.items():
        profiles = root.findall("profiles/profile")
        ordinary = {Path(e.text.strip()) for e in root.findall("modules/module") if e.text}
        for profile in profiles:
            if profile.find("activation") is not None or not _SUITE.search(profile.findtext("id", "")):
                ordinary.update(Path(e.text.strip()) for e in profile.findall("modules/module") if e.text)
        for profile in profiles:
            name = profile.findtext("id", "")
            if profile.find("activation") is not None or not _SUITE.search(name):
                continue
            for module in profile.findall("modules/module"):
                relative = (module.text or "").strip()
                if not re.fullmatch(r"[\w./-]+", relative):
                    continue
                part = Path(relative)
                if part in ordinary or part.is_absolute() or ".." in part.parts:
                    continue
                base = Path(source).parent / part
                child_source = str(base / "pom.xml")
                child = poms.get(child_source)
                folder = str(base / "src/test")
                if child is None or folder not in directories or not _SUITE.search(child.findtext("name", "")):
                    continue
                if any(model.find(key) is not None for model in (root, child)
                       for key in ("build/sourceDirectory", "build/testSourceDirectory")):
                    continue
                rules[folder] = {"source": source, "reason": f"Maven profile {name}, test module declared in {child_source}"}
    return rules


def _project_dirs(text):
    """Translate literal Gradle project paths, including simple settings name aliases."""
    top = _top_level(text)
    included = set(re.findall(r"""^\s*include\s*\(?\s*['"]([:\w-]+)['"]""", top, re.M))
    dirs = {name.strip(":"): name.strip(":").replace(":", "/") for name in included}
    renames = {}
    for match in re.finditer(r"""project\(\s*['"]:([:\w-]+)['"]\s*\)\.(name|projectDir)\s*=\s*([^\n]+)""", text):
        name, kind, value = match.groups()
        if name not in dirs:
            continue
        if top[match.start():match.end()] != match[0]:
            dirs.pop(name)
            continue
        if kind == "name":
            literal = re.fullmatch(r"""['"]([\w-]+)['"]""", value.strip())
            if literal:
                parent = name.rpartition(":")[0]
                renames[":".join(filter(None, (parent, literal[1])))] = name
        else:
            literal = re.fullmatch(r"""file\(\s*['"]([\w./-]+)['"]\s*\)""", value.strip())
            if literal and not Path(literal[1]).is_absolute() and ".." not in Path(literal[1]).parts:
                dirs[name] = literal[1]
            else:
                dirs.pop(name)
    return {**dirs, **{alias: dirs[key] for alias, key in renames.items() if key in dirs}}


def _sourceset_rules(body, base, source, directories, other_config=""):
    """A dedicated conventional source root must be connected to an integration Test task."""
    rules = {}
    sets = list(_blocks(body, r"\bsourceSets"))
    for _, source_sets in sets:
        for match, declaration in _blocks(source_sets, r"\b(integration(?:Test|Tests)?)"):
            name = match[1]
            tasks = _blocks(body, r"\btask\s+(\w+)\s*\(\s*type\s*:\s*Test\s*\)")
            if not any(_SUITE.search(task[1]) and re.search(
                rf"\btestClassesDirs\s*=\s*sourceSets\.{name}\.output\.classesDirs\b", recipe
            ) for task, recipe in tasks):
                continue
            remaining = body.replace(declaration, "", 1) + other_config
            ordinary_blocks = list(_blocks(remaining, r"""(?:\btest|\bmain|tasks\.named\(\s*['"]test['"]\s*\))""", nested=True))
            if any(re.search(rf"\bsourceSets\.{name}\b", region) for _, region in ordinary_blocks):
                continue
            protected = []
            for _, ordinary in ordinary_blocks:
                for value in re.findall(r"""\bsrcDirs?\s*\(?\s*['"](?:\$projectDir/|\$\{projectDir\}/)?(src(?:/[\w/-]+)?)['"]""", ordinary):
                    protected.append(Path(value))
            for item in re.finditer(r"""\b(?:java|scala|kotlin|resources)\.srcDir\s*\(?\s*['"](?:\$projectDir/|\$\{projectDir\}/)?(src/[\w/-]+)['"]""", declaration):
                relative = item[1]
                if not relative.startswith(f"src/{name}/"):
                    continue
                # Another declaration referring to this source root may share its classes.
                if relative in remaining or re.search(rf"sourceSets\.{name}\.(?:allSource|\w+\.srcDirs)\b", remaining):
                    continue
                if any(Path(relative).is_relative_to(p) or p.is_relative_to(relative) for p in protected):
                    continue
                folder = str(base / relative)
                if folder in directories:
                    rules[folder] = {"source": source, "reason": f"Gradle integration task uses sourceSets.{name} in {base}"}
    return rules


def _class_globs(body, directive):
    """Return simple JVM class basename globs. Dynamic filters remain unresolved."""
    globs = []
    declaration = rf"(?m)(?:^|;)\s*{directive}\b([^\n;}}]+)"
    lines = re.findall(declaration, body)
    tokens = _LEXEMES.sub(" ", body)
    if (len(lines) != len(re.findall(rf"\b{directive}\b", tokens))
            or lines != re.findall(declaration, _top_level(body))):
        return None
    for line in lines:
        match = re.fullmatch(r"""\s*\(?\s*['"]\*\*/([\w*?-]+)\.class['"]\s*\)?\s*""", line)
        if not match:
            return None
        globs.append(match[1])
    return globs


def _filters(body):
    defaults = []
    test_block = r"(?:\bproject\.)?\btest"
    direct_tests = {match.start(): recipe for match, recipe in _blocks(body, test_block)}
    for match, recipe in _blocks(body, test_block, nested=True):
        if re.search(r"\b(?:getIncludes|setIncludes|includes)\b", _LEXEMES.sub(" ", recipe)):
            return None, []
        if match.start() not in direct_tests and re.search(r"\binclude\b", _LEXEMES.sub(" ", recipe)):
            return None, []
    overrides = (r"""(?:tasks\.(?:named|getByName)(?:<Test>)?\(\s*['"]test['"]\s*\)"""
                 r"""|tasks\.withType(?:\(\s*Test(?:::class)?\s*\)|<Test>\(\))(?:\.configureEach)?)""")
    if any(re.search(r"\b(?:include|includes|setIncludes)\b", recipe)
           for _, recipe in _blocks(body, overrides, nested=True)):
        return None, []
    for recipe in direct_tests.values():
        patterns = _class_globs(recipe, "include")
        if patterns is None:
            return None, []
        defaults.extend(patterns)
    tasks = _blocks(body, r"""(?:\btask\s+(\w+)\s*\(\s*type\s*:\s*Test[^)]*\)|\bproject\.task\(\s*['"](\w+)['"]\s*,\s*type\s*:\s*Test\s*\))""")
    suites = []
    for task, recipe in tasks:
        if not _SUITE.search(task[1] or task[2]):
            continue
        if re.search(r"\btestClassesDirs\s*=", recipe) and not re.search(
            r"\btestClassesDirs\s*=\s*sourceSets\.test\.output\.classesDirs\b", recipe
        ):
            continue
        inc, exc = _class_globs(recipe, "include"), _class_globs(recipe, "exclude")
        if inc and exc is not None:
            suites.append((inc, exc))
    return defaults, suites


def _extensions(configs):
    """Resolve the convention plugin ID through its Gradle registration and FQCN."""
    plugins = {}
    for source, text in configs.items():
        builder = Path(source)
        if builder.parent.name != "buildSrc" or builder.name not in _BUILD:
            continue
        for _, declaration in _blocks(text, r"""\bcreate\(\s*['"][\w-]+['"]\s*\)""", nested=True):
            ident = re.search(r"""\bid\s*=\s*['"]([\w.-]+)['"]""", declaration)
            impl = re.search(r"""\bimplementationClass\s*=\s*['"]([\w.]+)['"]""", declaration)
            if not (ident and impl):
                continue
            origin = str(builder.parent / "src/main/groovy" / (impl[1].replace(".", "/") + ".groovy"))
            extensions = _blocks(configs.get(origin, ""), r"\bproject\.ext\.(\w+)\s*=", nested=True)
            filters = {}
            for extension, recipe in extensions:
                defaults, suites = _filters(recipe)
                if defaults or suites:
                    filters[extension[1]] = (defaults, suites)
            if filters:
                plugins[(builder.parent.parent, ident[1])] = (origin, filters)
    return plugins


def _java_rules(source, text, files, plugins, settings):
    base = Path(source).parent
    defaults, suites = _filters(text)
    if defaults is None or re.search(r"\b(?:setIncludes|test\.(?:includes?|getIncludes))\b", text):
        return {}
    origins = []
    for (plugin_root, ident), (origin, extensions) in plugins.items():
        if not base.is_relative_to(plugin_root) or any(
            parent != plugin_root and parent.is_relative_to(plugin_root) and base.is_relative_to(parent)
            for parent in settings
        ):
            continue
        if base != plugin_root and str(base.relative_to(plugin_root)) not in settings.get(plugin_root, {}).values():
            continue
        ids = _blocks(text, r"\bplugins")
        if not any(re.search(rf"""\bid\s*\(?\s*['"]{re.escape(ident)}['"]""", block) for _, block in ids):
            continue
        for extension, (normal, integration) in extensions.items():
            if re.search(rf"(?m)^\s*{re.escape(extension)}\s*\(", _top_level(text)):
                defaults.extend(normal or [])
                suites.extend(integration)
                origins.append(origin)
    if not defaults or not suites:
        return {}
    rules = {}
    for path in files:
        stem = Path(path).stem
        if any(fnmatchcase(stem, pattern) for pattern in defaults):
            continue
        if any(any(fnmatchcase(stem, p) for p in inc) and not any(fnmatchcase(stem, p) for p in exc)
               for inc, exc in suites):
            reason = "Java basename fits integration task class filters outside default test includes"
            if origins:
                reason += f" in {', '.join(dict.fromkeys(origins))}"
            rules[path] = {"kind": "file", "source": source, "reason": reason, "unit_globs": defaults}
    return rules


def _single_java_suite(tree, stem, unit_globs):
    """Retain files with unaccounted top-level types or nested unit-class matches."""
    types = {"class_declaration", "interface_declaration", "annotation_type_declaration",
             "record_declaration", "enum_declaration"}
    if tree.root_node.has_error:
        return False
    top = [node for node in tree.root_node.named_children if node.type in types]
    if len(top) != 1 or top[0].child_by_field_name("name").text.decode() != stem:
        return False
    pending = [(node, stem) for node in top[0].named_children]
    while pending:
        node, prefix = pending.pop()
        if node.type in types:
            name = node.child_by_field_name("name").text.decode()
            prefix = f"{prefix}${name}"
            if any(fnmatchcase(prefix, pattern) for pattern in unit_globs):
                return False
        pending.extend((child, prefix) for child in node.named_children)
    return True


def inspect_jvm_scope(configs: dict[str, str], paths: set[str], *, provisional=False) -> tuple[dict[str, dict], list[str]]:
    """Discover provisional class paths, then verify their Java sources before exclusion."""
    poms, scripts, notes = {}, {}, []
    for name, text in configs.items():
        file = Path(name)
        if any(part in {"test", "tests", "testFixtures", "fixtures", "testdata"} for part in file.parts[:-1]):
            continue
        if file.name == "pom.xml":
            try:
                root = ET.fromstring(text)
                for node in root.iter():
                    node.tag = node.tag.rsplit("}", 1)[-1]
                poms[name] = root
            except ET.ParseError:
                notes.append(f"Unresolved Maven scope in {name}")
        elif file.name in _BUILD | _SETTINGS or file.suffix == ".groovy":
            scripts[name] = _strip_comments(text)
    if not poms and not scripts:
        return {}, notes

    directories = set()
    java_files = defaultdict(list)
    for path in paths:
        file = Path(path)
        if "src" not in file.parts:
            continue
        directories.update(str(parent) for parent in file.parents)
        if file.suffix == ".java" and "/src/test/java/" in "/" + path:
            base, _, _ = ("/" + path).rpartition("/src/test/java/")
            java_files[Path(base.lstrip("/"))].append(path)

    rules = _profile_rules(poms, directories)
    settings = {Path(s).parent: _project_dirs(t) for s, t in scripts.items() if Path(s).name in _SETTINGS}
    plugins = _extensions(scripts)
    shared = {Path(s).parent: "\n".join(body for _, body in _blocks(t, r"\b(?:subprojects|allprojects)", nested=True))
              for s, t in scripts.items() if Path(s).name in _BUILD}
    for source, text in scripts.items():
        build = Path(source)
        if build.name not in _BUILD:
            continue
        base = build.parent
        if "sourceSets" in text and "integration" in text:
            rules.update(_sourceset_rules(text, base, source, directories))
            for project, body in _blocks(text, r"""\bproject\(\s*['"]:([\w:-]+)['"]\s*\)"""):
                relative = settings.get(base, {}).get(project[1])
                if relative is not None:
                    module = base / relative
                    other = shared[base] + "".join(scripts.get(str(module / b), "") for b in _BUILD)
                    rules.update(_sourceset_rules(body, module, source, directories, other))
        if base in java_files:
            # Parent task overrides may widen unit includes for otherwise opted-in modules.
            inherited = "\n".join(code for root, code in shared.items() if base.is_relative_to(root))
            if not re.search(r"\b(?:include|includes|setIncludes)\b[^\n]*\.class\b|\btest\.(?:include|includes|setIncludes)\b", inherited):
                rules.update(_java_rules(source, text, java_files[base], plugins, settings))
    class_rules = [path for path, rule in rules.items() if rule.get("kind") == "file"]
    parser = None
    if class_rules and not provisional:
        try:
            from tree_sitter_language_pack import get_parser
            parser = get_parser("java")
        except (ImportError, OSError, RuntimeError, LookupError, ValueError):
            notes.append("Java parser unavailable for class scope verification.")
    retained = 0
    for path in class_rules:
        globs = rules[path].pop("unit_globs")
        if provisional:
            continue
        verified = False
        if parser is not None and path in configs:
            try:
                verified = _single_java_suite(parser.parse(configs[path].encode()), Path(path).stem, globs)
            except (UnicodeError, ValueError):
                pass
        if not verified:
            del rules[path]
            retained += 1
    if retained:
        notes.append(f"Retained {retained} Java class filter matches with missing, mixed or unverified source.")
    if rules:
        notes.append("JVM scope follows literal source roots and class-name filters. Dynamic tasks, tags and conditional rules require review.")
    return rules, notes
