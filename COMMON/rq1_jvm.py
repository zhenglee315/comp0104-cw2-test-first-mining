"""Resolve Java and Scala assertion evidence against declarations in a Git snapshot."""

from collections import defaultdict
from collections.abc import Iterable, Mapping
from pathlib import PurePosixPath
import re

from .rq1_git_references import assertion_signature
from .rq1_gradle import GradleProjects
from .tools_match import MatchTreeSitter


_TYPE_NODES = {
    "class_declaration", "interface_declaration", "enum_declaration", "record_declaration",
    "class_definition", "object_definition", "trait_definition", "enum_definition",
}
_METHOD_NODES = {"method_declaration", "function_definition", "function_declaration"}
_CALL_NODES = {"method_invocation", "call_expression"}
_CREATION_NODES = {"object_creation_expression", "instance_expression"}
_DECLARATION_NODES = {"local_variable_declaration", "field_declaration", "val_definition", "var_definition"}
_ASSERTIONS = {
    "assert", "assertTrue", "assertFalse", "assertEquals", "assertNotEquals", "assertSame",
    "assertNotSame", "assertArrayEquals", "assertIterableEquals", "assertLinesMatch",
    "assertNull", "assertNotNull", "assertThat", "assertThatThrownBy",
    "assertThatCode", "assertThrows", "assertThrowsExactly", "assertDoesNotThrow",
    "assertResult", "expectThrows", "expectResult", "intercept", "expectException",
}
_COMPARISONS = {"assertEquals", "assertNotEquals", "assertSame", "assertNotSame",
                "assertArrayEquals", "assertIterableEquals", "assertLinesMatch"}
_FRAMEWORKS = ("org.junit.", "junit.framework.", "org.testng.", "org.assertj.",
               "org.hamcrest.", "org.scalatest.", "scala.Predef.")
_TRUTH = "com.google.common.truth.Truth"
_TRUTH_CHECKS = {
    "isTrue", "isFalse", "isEqualTo", "isNotEqualTo", "isNull", "isNotNull",
    "isEmpty", "isNotEmpty", "isSameInstanceAs", "isNotSameInstanceAs", "isInstanceOf",
    "contains", "doesNotContain", "containsExactly", "containsExactlyElementsIn",
    "hasSize", "hasLength", "startsWith", "endsWith", "matches", "isGreaterThan",
    "isLessThan", "isAtLeast", "isAtMost",
}
_IDENTIFIER = re.compile(r"[\w$]+(?:\.[\w$]+)*")
_UNKNOWN = {("", "")}


def _walk(root):
    pending = [root]
    while pending:
        node = pending.pop()
        yield node
        pending.extend(reversed(node.named_children))


def _join(*names):
    return ".".join(name for name in names if name)


def _parse(scanner, path, source):
    scanner._original_source = None
    scanner._parser_edits = ()
    try:
        language = MatchTreeSitter.LANGUAGES[PurePosixPath(path).suffix.lower()]
        root, _ = scanner._parse_source(language, source.encode("utf-8"))
        return root if not root.has_error else None
    except (UnicodeError, ValueError):
        return None


def _package(scanner, node):
    if node.type == "package_declaration":
        return scanner._text(node.named_children[0])
    return scanner._text(node.child_by_field_name("name"))


def _declarations(scanner, container, package=""):
    """Yield a declared type, with its directly declared members, and nested types."""
    for node in container.named_children:
        if node.type in {"package_declaration", "package_clause"}:
            qualified = _join(package, _package(scanner, node))
            body = node.child_by_field_name("body")
            if body is not None:
                yield from _declarations(scanner, body, qualified)
            else:
                package = qualified
        elif node.type in _TYPE_NODES:
            name = _join(package, scanner._text(node.child_by_field_name("name")))
            body = node.child_by_field_name("body")
            members = set()
            if body is not None:
                for child in body.named_children:
                    if child.type in _METHOD_NODES:
                        members.add(scanner._text(child.child_by_field_name("name")))
                    elif child.type in _DECLARATION_NODES:
                        pattern = child.child_by_field_name("pattern")
                        if pattern is not None and pattern.type == "identifier":
                            members.add(scanner._text(pattern))
                        for declaration in child.children_by_field_name("declarator"):
                            members.add(scanner._text(declaration.child_by_field_name("name")))
            yield name, members
            if body is not None:
                yield from _declarations(scanner, body, name)


class _AssertionReader:
    def __init__(self, scanner, root, declarations, gradle, path):
        self.scanner = scanner
        self.declarations = declarations
        self.gradle = gradle
        self.test_path = path
        self.gradle_subjects = set()
        self.package = ""
        self.imports = defaultdict(set)
        self.wildcards = set()
        self.static_wildcards = set()
        self.asserting_method = {}
        self.local_helpers = {}
        self.static_mocks = set()
        if b"mockStatic" in root.text:
            for node in _walk(root):
                if node.type != "method_invocation":
                    continue
                _, method, args = self.call_parts(node)
                if method == "mockStatic" and args:
                    literal = re.fullmatch(r"([\w$.]+)\.class", self.text(args[0]))
                    self.static_mocks.add(literal[1].split(".")[-1] if literal else "*")
        for node in root.named_children:
            if node.type in {"package_declaration", "package_clause"} and node.child_by_field_name("body") is None:
                self.package = _join(self.package, _package(scanner, node))
            elif node.type in MatchTreeSitter.IMPORT_NODES:
                for imported in scanner._scan_imports(node):
                    name = _join(imported["module"], imported["symbol"])
                    if imported["local_name"]:
                        self.imports[imported["local_name"]].add(name)
                    elif imported["symbol"] == "*":
                        self.wildcards.add(imported["module"])
                        if re.match(r"import\s+static\s+", scanner._text(node)):
                            self.static_wildcards.add(imported["module"])

    def text(self, node):
        return self.scanner._text(node)

    def qualified(self, name, values):
        """Resolve explicit imports, qualified names and unambiguous package bindings."""
        if not _IDENTIFIER.fullmatch(name):
            return None
        first, _, tail = name.partition(".")
        if first in values:
            return _join(values[first][0], tail) if values[first][0] else None
        imported = {_join(prefix, tail) for prefix in self.imports.get(first, ())}
        if imported:
            return next(iter(imported)) if len(imported) == 1 else None
        if name in self.declarations:
            return name
        local = _join(self.package, name)
        if local in self.declarations:
            return local
        candidates = {_join(package, name) for package in self.wildcards}
        candidates.intersection_update(self.declarations)
        if not candidates:
            for owner in self.wildcards:
                if any(name in members for members in self.declarations.get(owner, {}).values()):
                    candidates.add(_join(owner, name))
        return next(iter(candidates)) if len(candidates) == 1 else None

    def evidence(self, owner, member):
        paths = self.declarations.get(owner, {})
        if len(paths) > 1:
            selected = self.gradle.select(self.test_path, paths)
            if selected is not None:
                paths = {selected: paths[selected]}
                self.gradle_subjects.add((selected, owner + "." + member))
        if len(paths) == 1:
            path, members = next(iter(paths.items()))
            if member == "<init>" or member in members:
                return {(path, owner + "." + member)}
        return set()

    def creation_type(self, node, values):
        if node.type not in _CREATION_NODES:
            return None
        type_node = node.child_by_field_name("type") or next(iter(node.named_children), None)
        # Strip type arguments from an explicitly constructed generic type.
        return self.qualified(self.text(type_node).split("[")[0].split("<")[0], values)

    def call_parts(self, node):
        args = node.child_by_field_name("arguments")
        arguments = args.named_children if args is not None else []
        if node.type == "method_invocation":
            return node.child_by_field_name("object"), self.text(node.child_by_field_name("name")), arguments
        function = node.child_by_field_name("function")
        if function is None:
            return None, "", arguments
        if function.type == "generic_function":
            function = function.child_by_field_name("function") or function
        if function.type == "field_expression":
            return function.child_by_field_name("value"), self.text(function.child_by_field_name("field")), arguments
        if function.type in _CALL_NODES:
            return function, "", arguments
        return None, self.text(function), arguments

    def observed(self, node, values):
        """Follow asserted calls, constructor expressions and straight-line local bindings."""
        if node is None:
            return set()
        if node.type == "identifier":
            return values.get(self.text(node), (None, set()))[1]
        if node.type in _CREATION_NODES:
            return self.evidence(self.creation_type(node, values), "<init>") or _UNKNOWN
        if node.type in _CALL_NODES:
            receiver, name, args = self.call_parts(node)
            target = self.qualified(name, values) if receiver is None else None
            if receiver is not None:
                owner = self.creation_type(receiver, values) or self.qualified(self.text(receiver), values)
                if owner:
                    return self.evidence(owner, name) or _UNKNOWN
                return self.observed(receiver, values) or _UNKNOWN
            if target is not None:
                if target in self.declarations:
                    return self.evidence(target, "apply") or _UNKNOWN
                owner, _, member = target.rpartition(".")
                return self.evidence(owner, member) or _UNKNOWN
            return _UNKNOWN
        if node.type in {"field_expression", "field_access", "method_reference"}:
            receiver = (node.child_by_field_name("value") or node.child_by_field_name("object")
                        or next(iter(node.named_children), None))
            member = (node.child_by_field_name("field")
                      or (node.named_children[-1] if len(node.named_children) >= 2 else None))
            owner = self.creation_type(receiver, values) or self.qualified(self.text(receiver), values)
            if owner:
                return self.evidence(owner, self.text(member)) or _UNKNOWN
            return self.observed(receiver, values) or _UNKNOWN
        if node.type == "lambda_expression":
            scoped = values.copy()
            parameters = node.child_by_field_name("parameters")
            if parameters is not None:
                for parameter in _walk(parameters):
                    if parameter.type == "identifier":
                        scoped[self.text(parameter)] = None, set()
            return self.observed(node.child_by_field_name("body"), scoped)
        if node.type in {"binary_expression", "infix_expression"}:
            operands = (node.child_by_field_name("left"), node.child_by_field_name("right"))
            subjects = [self.observed(child, values) for child in operands]
            operator = self.text(node.child_by_field_name("operator"))
            if operator in {"&&", "||"} and any(
                not sources and self.text(child) not in {"true", "false"}
                for child, sources in zip(operands, subjects)
            ):
                subjects.append(_UNKNOWN)
            return set().union(*subjects)
        if node.type in {"unary_expression", "parenthesized_expression", "block",
                         "expression_statement", "return_statement", "cast_expression"}:
            return set().union(*(self.observed(child, values) for child in node.named_children))
        return set()

    def assertion_owner(self, receiver, name, values):
        """Recognize assertion APIs without treating production helpers as assertions."""
        if name not in _ASSERTIONS:
            return None
        if receiver is None:
            if name in values:
                return None
            imported = self.imports.get(name, ())
            if imported:
                return next(iter(imported)) if len(imported) == 1 and all(
                    target.startswith(_FRAMEWORKS) for target in imported
                ) else None
            if any(
                any(name in members for members in self.declarations.get(owner, {}).values())
                for owner in self.wildcards
            ):
                return None
            if any(
                not (owner + ".").startswith(_FRAMEWORKS)
                for owner in self.static_wildcards
            ):
                return None
            frameworks = {owner for owner in self.wildcards if (owner + ".").startswith(_FRAMEWORKS)}
            return next(iter(frameworks)) if len(frameworks) == 1 else ""
        text = self.text(receiver)
        owner = self.qualified(text, values)
        if owner:
            return owner if (owner + ".").startswith(_FRAMEWORKS) else None
        if text.startswith(_FRAMEWORKS):
            return text
        if (text in {"Assert", "Assertions", "Predef", "this", "super"}
                and name not in values and text not in values and text not in self.imports):
            return ""
        return None

    def assertion(self, node, values):
        if node.type == "assert_statement":
            return node.named_children[:1], node.named_children[:1], "assert"
        if node.type in _CALL_NODES:
            receiver, name, args = self.call_parts(node)
            if name in _TRUTH_CHECKS and receiver is not None and receiver.type in _CALL_NODES:
                owner, builder, actual = self.call_parts(receiver)
                if builder == "assertThat" and len(actual) == 1:
                    imported = self.qualified(self.text(owner) if owner is not None else builder, values)
                    target = _TRUTH if owner is not None else _TRUTH + ".assertThat"
                    if imported == target or (
                        owner is None and builder not in values and builder not in self.imports
                        and self.static_wildcards == {_TRUTH}
                    ):
                        return actual + args, actual, "google_truth"
            owner = self.assertion_owner(receiver, name, values)
            if owner is not None:
                actual = 0
                if name in _COMPARISONS and len(args) >= 2:
                    actual = 0 if owner.startswith("org.testng.") else 1
                    if len(args) >= 3 and self.text(args[0]).startswith('"') and (
                        owner.startswith(("org.junit.Assert", "junit.framework."))
                    ):
                        actual = 2
                elif name in {"assertThrows", "assertThrowsExactly", "expectThrows", "expectException"}:
                    actual = 1
                elif name in {"assertTrue", "assertFalse", "assertThat"} and len(args) >= 2 and (
                    self.text(args[0]).startswith('"') and not owner.startswith("org.junit.jupiter.")
                ):
                    actual = 1
                return args, args[actual:actual + 1], name
            if receiver is not None:
                prefix = self.assertion(receiver, values)
                if prefix is not None:
                    previous, required, anchor = prefix
                    if anchor in {"assertResult", "expectResult"}:
                        required = args
                    return previous + args, required, anchor
        return None

    def bind(self, node, values, *, initialized=True):
        bindings = [(item.child_by_field_name("name"), item.child_by_field_name("value"))
                    for item in node.children_by_field_name("declarator")]
        if node.type in {"val_definition", "var_definition"}:
            bindings = [(node.child_by_field_name("pattern"), node.child_by_field_name("value"))]
        for pattern, value in bindings:
            if pattern is None or pattern.type != "identifier":
                continue
            if not initialized:
                values[self.text(pattern)] = None, set()
                continue
            owner = self.creation_type(value, values) if value is not None else None
            observed = self.observed(value, values)
            if value is not None and value.type == "identifier":
                owner = values.get(self.text(value), (None, set()))[0]
            values[self.text(pattern)] = owner, observed

    def calls_asserting_helper(self, node, values):
        """Identify calls to assertion-bearing methods declared in this test class."""
        receiver, name, arguments = self.call_parts(node)
        helper = self.local_helpers.get((name, len(arguments)))
        if helper is None:
            return None
        binding, methods = helper
        if receiver is None:
            if values.get(name) is not binding:
                return None
        elif self.text(receiver) != "this":
            return None
        for method in methods:
            if method.id not in self.asserting_method:
                scope = self.member_values.copy()
                for parameter in method.child_by_field_name("parameters").named_children:
                    scope[self.text(parameter.child_by_field_name("name"))] = None, set()
                body = method.child_by_field_name("body")
                pending = [body] if body is not None else []
                has_assertion = False
                while pending:
                    child = pending.pop()
                    if self.assertion(child, scope) is not None:
                        has_assertion = True
                        break
                    if child.type not in _METHOD_NODES | _TYPE_NODES | {"class_body", "template_body"}:
                        pending.extend(child.named_children)
                self.asserting_method[method.id] = has_assertion
            if self.asserting_method[method.id]:
                return name, methods
        return None

    def inspect_helper(self, call, test, values, evidence, name, methods):
        """Follow positional arguments into a uniquely bound, assertion-only helper."""
        if len(methods) != 1:
            return False
        method = methods[0]
        modifiers = next((n for n in method.named_children if n.type == "modifiers"), None)
        if modifiers is None or not any(self.text(n) in {"private", "static", "final"} for n in modifiers.children):
            return False
        body = method.child_by_field_name("body")
        if body is None:
            return False
        statements = body.named_children if body.type == "block" else [body]
        assertions = [next(iter(n.named_children), None) if n.type == "expression_statement" else n
                      for n in statements if n.type not in {"line_comment", "block_comment", "comment"}]
        parameters = method.child_by_field_name("parameters").named_children
        arguments = self.call_parts(call)[2]
        if len(parameters) != len(arguments) or not assertions:
            return False
        scope = self.member_values.copy()
        unbound = scope.copy()
        for parameter, arg in zip(parameters, arguments):
            binding = parameter.child_by_field_name("name")
            if binding is None or parameter.type not in {"parameter", "formal_parameter"}:
                return False
            if arg.type == "assignment_expression":
                return False
            owner = self.creation_type(arg, values)
            if arg.type == "identifier":
                owner = values.get(self.text(arg), (None, set()))[0]
            scope[self.text(binding)] = owner, self.observed(arg, values)
            unbound[self.text(binding)] = None, set()
        if any(n is None or self.assertion(n, scope) is None for n in assertions):
            return False
        for assertion in assertions:
            rows = []
            self.inspect(assertion, test, scope, rows)
            # Utilities used only inside the helper can normalize both values
            # (e.g. parsing two strings as JSON). Keep only targets that depend
            # on a binding supplied by the caller at this particular assertion.
            _, operands, _ = self.assertion(assertion, scope)
            local_targets = set().union(*(self.observed(arg, unbound) for arg in operands))
            for row in rows:
                if row["module"] and (row["module"], row["symbol"]) in local_targets:
                    row.update(module="", reason="Helper uses a local utility without a verified caller target.")
                    row.pop("evidence_kind", None)
                    row.pop("assertion_signature", None)
                row.update(helper=name, helper_line=row["line"], line=call.start_point.row + 1)
            evidence.extend(rows)
        return True

    def inspect(self, node, name, values, evidence):
        if node.type in MatchTreeSitter.IMPORT_NODES:
            for imported in self.scanner._scan_imports(node):
                if imported["local_name"]:
                    values[imported["local_name"]] = _join(imported["module"], imported["symbol"]), set()
            return
        if node.type in _DECLARATION_NODES:
            for declaration in node.children_by_field_name("declarator") or [node]:
                value = declaration.child_by_field_name("value")
                if value is not None:
                    self.inspect(value, name, values.copy(), evidence)
            self.bind(node, values)
            return
        if node.type == "assignment_expression":
            left = node.child_by_field_name("left")
            if left is not None and left.type == "identifier":
                values[self.text(left)] = None, set()
            return
        assertion = self.assertion(node, values)
        if assertion is not None:
            args, required, anchor = assertion
            subjects = set().union(*(self.observed(arg, values) for arg in required))
            expected = set().union(*(self.observed(arg, values) for arg in args if arg not in required))
            expected_symbols = [{"path": path, "symbol": symbol} for path, symbol in sorted(expected - subjects) if path]
            for path, symbol in sorted(subjects or _UNKNOWN):
                row = {"module": path, "function": name, "line": node.start_point.row + 1, "symbol": symbol}
                if (path, symbol) in self.gradle_subjects:
                    row.update(gradle_settings=self.gradle.settings, gradle_project_dir=path.rsplit("/src/main/", 1)[0])
                if anchor == "google_truth":
                    owner = symbol.rpartition(".")[0].split(".")[-1]
                    if path and (owner in self.static_mocks or "*" in self.static_mocks):
                        row.update(module="", candidate_module=path, reason="Possible static mock of the checked class.")
                    else:
                        row.update(evidence_kind=anchor, assertion_signature=assertion_signature(node))
                if expected_symbols:
                    row["expected_symbols"] = expected_symbols
                evidence.append(row)
            return
        if node.type in _CALL_NODES:
            helper = self.calls_asserting_helper(node, values)
            if helper is not None:
                helper, methods = helper
                if self.inspect_helper(node, name, values, evidence, helper, methods):
                    return
                evidence.append({"module": "", "function": name, "line": node.start_point.row + 1,
                                 "symbol": helper, "reason": "Same-class test helper contains assertions whose targets are unresolved."})
                return
        # Scope-sensitive branches are evaluated independently. Bindings made
        # inside them are not propagated to subsequent straight-line assertions.
        if node.type in {"if_statement", "if_expression", "for_statement", "for_expression",
                         "enhanced_for_statement", "while_statement", "while_expression",
                         "try_statement", "try_expression", "match_expression"}:
            for child in node.named_children:
                self.inspect(child, name, values.copy(), evidence)
            for nested in _walk(node):
                if nested.type == "assignment_expression":
                    target = nested.child_by_field_name("left")
                    if target is not None and target.type == "identifier":
                        values[self.text(target)] = None, set()
            return
        if node.type in {"block", "constructor_body"}:
            scoped = values.copy()
            for child in node.named_children:
                self.inspect(child, name, scoped, evidence)
            for nested in _walk(node):
                if nested.type == "assignment_expression":
                    target = nested.child_by_field_name("left")
                    if target is not None and target.type == "identifier":
                        values[self.text(target)] = None, set()
            return
        if node.type in _METHOD_NODES or node.type in _TYPE_NODES:
            local = node.child_by_field_name("name")
            if local is not None:
                values[self.text(local)] = None, set()
            return
        for child in node.named_children:
            self.inspect(child, name, values, evidence)

    def tests(self, path, root, requested):
        result = {}
        found = set()
        for node in _walk(root):
            if node.type not in _METHOD_NODES and node.type not in _CALL_NODES:
                continue
            call = self.scanner._call_parts(node) if node.type in _CALL_NODES else None
            candidate = self.scanner._test_name(node, path, True, call)
            if candidate is None:
                continue
            short_name = candidate[0]
            ancestors = []
            parent = node.parent
            while parent is not None:
                if parent.type in _TYPE_NODES:
                    ancestors.append(parent)
                parent = parent.parent
            name = _join(*(self.text(parent.child_by_field_name("name"))
                           for parent in reversed(ancestors)), short_name)
            if requested is not None and short_name not in requested and name not in requested:
                continue
            found.update((name, short_name))
            values = {}
            methods = defaultdict(list)
            # Immutable, directly initialized fields can supply receiver evidence.
            for container in reversed(ancestors):
                body = container.child_by_field_name("body")
                if body is None:
                    continue
                for field in body.named_children:
                    if field.type in _DECLARATION_NODES:
                        immutable = field.type == "val_definition" or (
                            field.type == "field_declaration"
                            and re.search(r"\bfinal\b", self.text(field).split("=")[0])
                        )
                        self.bind(field, values, initialized=bool(immutable))
                    elif field.type in _METHOD_NODES or field.type in _TYPE_NODES:
                        local = field.child_by_field_name("name")
                        if local is not None:
                            values[self.text(local)] = None, set()
                            groups = field.children_by_field_name("parameters")
                            if container == ancestors[0] and field.type in _METHOD_NODES and len(groups) == 1:
                                arity = sum(child.type in {"parameter", "formal_parameter", "spread_parameter"}
                                            for child in groups[0].named_children)
                                methods[self.text(local), arity].append(field)
                    elif field.type in MatchTreeSitter.IMPORT_NODES:
                        self.inspect(field, name, values, [])
            self.member_values = values.copy()
            self.local_helpers = {key: (values[key[0]], declarations) for key, declarations in methods.items()}
            parameters = node.child_by_field_name("parameters")
            if parameters is not None:
                for parameter in parameters.named_children:
                    local = parameter.child_by_field_name("name")
                    if local is not None:
                        values[self.text(local)] = None, set()
            body = node.child_by_field_name("body") or node.child_by_field_name("arguments")
            evidence = result.setdefault(name, [])
            if body is not None:
                self.inspect(body, name, values, evidence)
        if requested is not None:
            for name in requested - found:
                result[name] = []
        return result


def collect_jvm_assertions(
    test_sources: Mapping[str, str], production_sources: Mapping[str, str],
    test_definitions: Mapping[str, Iterable[str]] | None = None,
    *, gradle_sources: Mapping[str, str] | None = None,
):
    """Map Java and Scala test definitions to checked production calls at the snapshot.

    The production index is based on qualified source declarations. Imports and
    matching filenames alone cannot establish assertion evidence. Missing,
    ambiguous and unsupported observations remain available for review.
    """
    scanner = MatchTreeSitter(contents=[])
    declarations = defaultdict(dict)
    for path, source in production_sources.items():
        if PurePosixPath(path).suffix.lower() not in {".java", ".scala"}:
            continue
        root = _parse(scanner, path, source)
        if root is not None:
            for name, members in _declarations(scanner, root):
                declarations[name].setdefault(path, set()).update(members)
    return check_jvm_test_sources(scanner, test_sources, declarations, test_definitions, gradle_sources)


def check_jvm_test_sources(scanner, test_sources, declarations, test_definitions=None, gradle_sources=None):
    """Check tests against the qualified declarations and build configuration of one snapshot."""
    gradle = GradleProjects(gradle_sources or {})
    result = {}
    for path, source in test_sources.items():
        if PurePosixPath(path).suffix.lower() not in {".java", ".scala"}:
            continue
        root = _parse(scanner, path, source)
        requested = set(test_definitions[path]) if test_definitions is not None and path in test_definitions else None
        if root is not None:
            result[path] = _AssertionReader(scanner, root, declarations, gradle, path).tests(path, root, requested)
        else:
            result[path] = {name: [] for name in requested or ()}
    return result
