"""Conservative RQ1 assertion evidence for JavaScript and TypeScript test files."""

from collections.abc import Iterable, Mapping
from pathlib import PurePosixPath
import posixpath
import re

from tree_sitter import Node

from .rq1_git_references import assertion_signature
from .tools_match import MatchTreeSitter


WEB_EXTENSIONS = (".js", ".jsx", ".ts", ".tsx")
_FRAMEWORKS = {"vitest", "@jest/globals", "node:test", "mocha", "bun:test"}
_ASSERTION_LIBRARIES = _FRAMEWORKS | {"expect", "chai", "assert", "node:assert", "node:assert/strict"}
_RENDER_LIBRARIES = {"@testing-library/react", "@testing-library/react-hooks"}
_RTL = "@testing-library/react"
_SCREEN_QUERY = re.compile(r"(?:get|query|find)(?:All)?By(Role|Text|LabelText|TestId|Title|AltText|PlaceholderText|DisplayValue)")
_JSX_QUERY_ATTRIBUTES = {"role": "Role", "aria-label": "LabelText", "data-testid": "TestId", "title": "Title",
                         "alt": "AltText", "placeholder": "PlaceholderText", "value": "DisplayValue"}
_MOCK_APIS = {"mock", "doMock", "setMock", "unstable_mockModule", "spyOn", "stub", "stubGlobal",
              "replaceProperty", "enableAutomock", "autoMockOn"}
_DECLARATIONS = {"function_declaration", "generator_function_declaration", "class_declaration"}
_VARIABLES = {"lexical_declaration", "variable_declaration"}
_LOCAL_VALUES = {"arrow_function", "function_expression", "generator_function", "class_expression",
                 "object", "array", "string", "number", "true", "false", "null", "regex"}
_CALLBACKS = {"arrow_function", "function_expression"}
# Physical path, exported symbol, verified declaration.
type Subject = tuple[str, str, bool]


def _text(node: Node | None) -> str:
    return node.text.decode("utf-8") if node is not None else ""


def _walk(node: Node) -> Iterable[Node]:
    pending = [node]
    while pending:
        child = pending.pop()
        yield child
        pending.extend(reversed(child.named_children))


def _binding_names(node: Node | None) -> set[str]:
    if node is None:
        return set()
    if node.type in {"identifier", "shorthand_property_identifier_pattern"}:
        return {_text(node)}
    if node.type in {"pair_pattern", "assignment_pattern", "required_parameter", "optional_parameter"}:
        value = (node.child_by_field_name("value") or node.child_by_field_name("left")
                 or node.child_by_field_name("pattern"))
        return _binding_names(value or next(iter(node.named_children), None))
    if node.type in {"formal_parameters", "object_pattern", "array_pattern", "rest_pattern"}:
        return set().union(*(_binding_names(child) for child in node.named_children))
    return set()


def _writes(node: Node) -> set[str]:
    names = set()
    for child in _walk(node):
        if child.type in _DECLARATIONS | {"variable_declarator"}:
            names.update(_binding_names(child.child_by_field_name("name")))
        elif child.type in {"assignment_expression", "augmented_assignment_expression"}:
            names.update(_binding_names(child.child_by_field_name("left")))
        elif child.type == "update_expression":
            names.update(_binding_names(child.child_by_field_name("argument")))
    return names


def _parse(scanner: MatchTreeSitter, path: str, source: str) -> Node | None:
    try:
        language = scanner.LANGUAGES[PurePosixPath(path).suffix.lower()]
        root, _ = scanner._parse_source(language, source.encode("utf-8"))
        return None if root.has_error else root
    except (UnicodeError, RecursionError):
        return None
    finally:
        scanner._original_source = None
        scanner._parser_edits = ()


def _resolve_relative(path: str, module: str, available: Mapping) -> str:
    """Resolve explicit relative imports, leaving ambiguous and package aliases unresolved."""
    if module != "." and module != ".." and not module.startswith(("./", "../")):
        return ""
    stem = posixpath.normpath(posixpath.join(posixpath.dirname(path), module))
    if stem.startswith("../") or stem == "..":
        return ""
    if PurePosixPath(stem).suffix.lower() in WEB_EXTENSIONS:
        return stem if stem in available else ""
    matches = [candidate for extension in WEB_EXTENSIONS
               for candidate in (stem + extension, posixpath.normpath(posixpath.join(stem, "index" + extension)))
               if candidate in available]
    return matches[0] if len(matches) == 1 else ""


def _declared_names(statement: Node) -> set[str]:
    if statement.type in _DECLARATIONS and not statement.has_error:
        return _binding_names(statement.child_by_field_name("name"))
    if statement.type in _VARIABLES:
        return {_text(var.child_by_field_name("name")) for var in statement.named_children
                if var.type == "variable_declarator"
                and (name := var.child_by_field_name("name")) is not None and name.type == "identifier"
                and (value := var.child_by_field_name("value")) is not None and value.type in _LOCAL_VALUES}
    return set()


def _exports(root: Node) -> set[str]:
    """Verify locally defined runtime exports. Re-exports and type declarations are excluded."""
    locals_ = set()
    bindings = {}
    for statement in root.named_children:
        exporting = statement.type == "export_statement"
        declaration = statement.child_by_field_name("declaration") if exporting else statement
        if declaration is not None:
            definitions = _declared_names(declaration)
            if declaration.type in _VARIABLES | _DECLARATIONS:
                # A local declaration supersedes a previous binding.
                defined = _binding_names(declaration.child_by_field_name("name"))
                if declaration.type in _VARIABLES:
                    defined = set().union(*(_binding_names(var.child_by_field_name("name"))
                                          for var in declaration.named_children))
                locals_.difference_update(defined)
            elif declaration.type != "import_statement":
                locals_.difference_update(_writes(declaration))
            locals_.update(definitions)
        if not exporting or statement.child_by_field_name("source") is not None:
            continue
        if statement.children[1].type == "type":
            continue
        default = any(child.type == "default" for child in statement.children)
        if declaration is not None and default and declaration.type in _DECLARATIONS:
            name = _text(declaration.child_by_field_name("name"))
            bindings["default"] = name or None
        elif declaration is not None:
            for name in _declared_names(declaration):
                bindings[name] = name
        elif default:
            value = statement.child_by_field_name("value")
            if value is not None and value.type in _LOCAL_VALUES:
                bindings["default"] = None
            elif value is not None and value.type == "identifier":
                bindings["default"] = _text(value)
        else:
            clause = next((c for c in statement.named_children if c.type == "export_clause"), None)
            if clause is not None:
                for spec in clause.named_children:
                    if spec.type == "export_specifier" and spec.children[0].type != "type":
                        name = _text(spec.child_by_field_name("name"))
                        alias = _text(spec.child_by_field_name("alias"))
                        bindings[alias or name] = name
    return {name for name, local in bindings.items() if local is None or local in locals_}


def _imports(scanner: MatchTreeSitter, root: Node) -> dict[str, tuple[str, str]]:
    aliases = {}
    for statement in root.named_children:
        if statement.type != "import_statement" or statement.children[1].type == "type":
            continue
        type_names = {_text(node.child_by_field_name("alias") or node.child_by_field_name("name"))
                      for node in _walk(statement) if node.type == "import_specifier"
                      and node.children[0].type == "type"}
        for record in scanner._scan_imports(statement):
            name = record["local_name"]
            if name and name not in type_names:
                aliases[name] = (record["module"], record["symbol"] or "")
    return aliases


def _member_parts(node: Node | None) -> list[str]:
    if node is None:
        return []
    if node.type == "identifier":
        return [_text(node)]
    if node.type == "member_expression":
        parent = _member_parts(node.child_by_field_name("object"))
        prop = node.child_by_field_name("property")
        return [*parent, _text(prop)] if parent and prop is not None else []
    return []


def _screen_safe(node, imports, helpers=()):
    """Only reads, framework events and timers can intervene between a render and its check."""
    for child in _walk(node):
        if child.type in {"assignment_expression", "augmented_assignment_expression", "update_expression",
                          "new_expression", "for_statement", "while_statement", "if_statement", "try_statement"}:
            return False
        if child.type != "call_expression":
            continue
        parts = _member_parts(child.child_by_field_name("function"))
        if not parts:
            return False
        module, symbol = imports.get(parts[0], ("", ""))
        if len(parts) == 1 and (parts[0] in helpers or (module, symbol) == (_RTL, "act")):
            continue
        if len(parts) == 2:
            if module == _RTL and (symbol == "fireEvent" or symbol == "screen" and _SCREEN_QUERY.fullmatch(parts[1])):
                continue
            if module in _FRAMEWORKS and symbol in {"jest", "vi"} and parts[1] in {
                "useFakeTimers", "useRealTimers", "advanceTimersByTime", "advanceTimersByTimeAsync", "fn",
            }:
                continue
        return False
    return True


def _screen_helpers(root, imports):
    """Discard unknown suite setup. Accept local event helpers only with inspectable bodies."""
    if not {(_RTL, "render"), (_RTL, "screen")} <= set(imports.values()):
        return None
    if any(symbol in _MOCK_APIS for module, symbol in imports.values() if module in _FRAMEWORKS or module == "sinon"):
        return None
    safe = set()
    for statement in root.named_children:
        definitions = statement.named_children if statement.type in _VARIABLES else [statement]
        for definition in definitions:
            function = definition.child_by_field_name("value") if definition.type == "variable_declarator" else definition
            if function is not None and function.type in _CALLBACKS | {"function_declaration"}:
                body = function.child_by_field_name("body")
                if body is not None and not _binding_names(function.child_by_field_name("parameters")) and _screen_safe(body, imports):
                    safe.add(_text(definition.child_by_field_name("name")))
    for node in _walk(root):
        # screen sees the entire document. A destructured or reassigned mock API can
        # replace an imported component without a literal jest.mock(...) call.
        if node.type in {"member_expression", "subscript_expression"}:
            member = node.child_by_field_name("property") or node.child_by_field_name("index")
            if member and member.type in {"property_identifier", "string"} and _text(member).strip("'\"") in _MOCK_APIS:
                return None
        if node.type == "object_pattern" and any(
            _text(prop.child_by_field_name("key") or prop).strip("'\"") in _MOCK_APIS for prop in node.named_children
        ):
            return None
        if node.type in _DECLARATIONS | {"variable_declarator", "formal_parameters", "catch_clause"}:
            binding = node if node.type == "formal_parameters" else (
                node.child_by_field_name("name") or node.child_by_field_name("parameter"))
            if _binding_names(binding) & imports.keys():
                return None
        if node.type in {"assignment_expression", "augmented_assignment_expression"}:
            left = _member_parts(node.child_by_field_name("left"))
            if left and (left[0] in imports or left[0] in {"document", "window"} or left[0] in safe):
                return None
        if node.type == "call_expression":
            parts = _member_parts(node.child_by_field_name("function"))
            if parts and parts[0] in {"document", "window"}:
                return None
            if len(parts) == 1 and imports.get(parts[0]) == (_RTL, "render"):
                # A mounted fixture outside a test shares the document queried by screen.
                parent = node.parent
                while parent is not None:
                    if parent.type == "call_expression":
                        scope = _member_parts(parent.child_by_field_name("function"))
                        if scope and (imports.get(scope[0], ("", ""))[1] or scope[0]) in {"test", "it", "specify"}:
                            break
                    parent = parent.parent
                if parent is None:
                    return None
            if parts and (imports.get(parts[0], ("", ""))[1] or parts[0]) in {
                "beforeAll", "beforeEach", "afterAll", "afterEach",
            }:
                args = node.child_by_field_name("arguments")
                if args is None or not _screen_safe(args, imports, safe):
                    return None
    return safe


def _jsx_literals(root, symbol):
    """Literals in the exported component's JSX can tie a document-wide query to its output."""
    if root is None:
        return set()
    for export in root.named_children:
        if export.type != "export_statement":
            continue
        default = any(child.type == "default" for child in export.children)
        declaration = export.child_by_field_name("declaration") or export.child_by_field_name("value")
        if declaration is None:
            continue
        definitions = declaration.named_children if declaration.type in _VARIABLES else [declaration]
        for definition in definitions:
            if ("default" if default else _text(definition.child_by_field_name("name"))) != symbol:
                continue
            literals = set()
            for node in _walk(definition):
                if node.type == "jsx_text":
                    literals.add(("Text", _text(node).strip()))
                elif node.type == "jsx_attribute" and len(node.named_children) == 2:
                    key, value = node.named_children
                    query = _JSX_QUERY_ATTRIBUTES.get(_text(key))
                    if query and value.type == "string":
                        literals.add((query, _text(value)[1:-1]))
                elif node.type == "jsx_expression" and node.parent.type in {"jsx_element", "jsx_fragment"}:
                    # Includes literal translation keys passed in a JSX child expression.
                    literals.update(("Text", _text(child)[1:-1]) for child in _walk(node) if child.type == "string")
            return literals
    return set()


class _WebAssertions:
    def __init__(self, scanner, path, imports, production, export_cache, global_writes, jsx_cache):
        self.scanner = scanner
        self.path = path
        self.imports = imports
        self.production = production
        self.export_cache = export_cache
        self.jsx_cache = jsx_cache
        self.values: dict[str, set[Subject]] = {name: set() for name in global_writes}

    def subject(self, parts: list[str]) -> set[Subject]:
        if not parts:
            return set()
        name, *members = parts
        if name in self.values:
            return self.values[name].copy()
        module, exported = self.imports.get(name, ("", ""))
        resolved = _resolve_relative(self.path, module, self.production)
        if not resolved or not exported:
            return set()
        if exported == "*":
            if not members:
                return set()
            exported = members.pop(0)
        if resolved not in self.export_cache:
            root = _parse(self.scanner, resolved, self.production[resolved])
            self.export_cache[resolved] = _exports(root) if root is not None else set()
        return {(resolved, ".".join([exported, *members]), exported in self.export_cache[resolved])}

    def observed(self, node: Node | None) -> set[Subject]:
        if node is None:
            return set()
        parts = _member_parts(node)
        if parts:
            return self.subject(parts)
        kind = node.type
        if kind in {"call_expression", "new_expression"}:
            function = node.child_by_field_name("function") or node.child_by_field_name("constructor")
            parts = _member_parts(function)
            if parts:
                module, symbol = self.imports.get(parts[0], ("", ""))
                args = node.child_by_field_name("arguments")
                if ({parts[-1], symbol} & {"render", "renderHook"}
                        and args is not None and args.named_children):
                    first = args.named_children[0]
                    rendered = self.observed(first)
                    if module in _RENDER_LIBRARIES:
                        return rendered
                    if rendered or first.type in _CALLBACKS or any(
                        n.type in {"jsx_element", "jsx_self_closing_element"} for n in _walk(first)
                    ):
                        # A local render helper may forward to a component, but its
                        # runtime wiring needs review. Do not time the helper itself.
                        return rendered | {("", "", False)}
            direct = self.subject(parts)
            if direct:
                return direct
            if function is not None and function.type == "member_expression":
                result = self.observed(function.child_by_field_name("object"))
                if result:
                    return result
            return set()
        if kind in {"jsx_element", "jsx_self_closing_element"}:
            opening = node.child_by_field_name("open_tag") if kind == "jsx_element" else node
            parts = _member_parts(opening.child_by_field_name("name") if opening else None)
            subjects = self.subject(parts) if parts and parts[0][:1].isupper() else set()
            for child in node.named_children:
                if child.type in {"jsx_element", "jsx_self_closing_element"}:
                    nested = self.observed(child)
                    subjects.update(nested)
            return subjects
        if kind in {"await_expression", "parenthesized_expression", "unary_expression",
                    "as_expression", "non_null_expression", "type_assertion"}:
            return self.observed(next(iter(node.named_children), None))
        if kind == "member_expression":
            return self.observed(node.child_by_field_name("object"))
        if kind == "subscript_expression":
            return self.observed(node.child_by_field_name("object"))
        if kind in _CALLBACKS:
            if _binding_names(node.child_by_field_name("parameters") or node.child_by_field_name("parameter")):
                return set()
            body = node.child_by_field_name("body")
            if body is not None and body.type == "statement_block":
                if len(body.named_children) != 1:
                    return set()
                statement = body.named_children[0]
                if statement.type not in {"expression_statement", "return_statement"}:
                    return set()
                body = next(iter(statement.named_children), None)
            return self.observed(body)
        if kind == "binary_expression":
            sides = [node.child_by_field_name("left"), node.child_by_field_name("right")]
            observed = [self.observed(side) for side in sides]
            return set().union(*observed) if all(
                subjects or (side is not None and side.type in _LOCAL_VALUES - _CALLBACKS - {"array", "object"})
                for side, subjects in zip(sides, observed)
            ) else set()
        return set()

    def assertion_value(self, node: Node) -> Node | None:
        if node.type != "call_expression":
            return None
        function = node.child_by_field_name("function")
        if function is None:
            return None
        # Follow expect(actual).not.toEqual(...) or expect(actual).resolves.toBe(...).
        anchor = function
        while anchor.type == "member_expression":
            anchor = anchor.child_by_field_name("object")
            if anchor is None:
                return None
        if anchor.type == "call_expression":
            parts = _member_parts(anchor.child_by_field_name("function"))
            arguments = anchor.child_by_field_name("arguments")
            expected = "expect"
        else:
            parts = _member_parts(function)
            arguments = node.child_by_field_name("arguments")
            expected = "assert"
        if not parts or arguments is None or not arguments.named_children:
            return None
        name = parts[0]
        source, symbol = self.imports.get(name, ("", ""))
        recognized = ((source in _ASSERTION_LIBRARIES and symbol in {expected, "default", "*"})
                      or (name == expected and name not in self.imports and name not in self.values))
        recognized &= name not in self.values
        return arguments.named_children[0] if recognized else None

    def screen_results(self, statements, body, helpers):
        """Bind a direct screen assertion to the single, unmocked component mounted in this test."""
        if helpers is None:
            return {}
        renders = [node for node in _walk(body) if node.type == "call_expression"
                   and self.imports.get(_text(node.child_by_field_name("function"))) == (_RTL, "render")]
        if len(renders) != 1:
            return {}
        render = renders[0]
        args = render.child_by_field_name("arguments").named_children
        if not args or args[0].type != "jsx_self_closing_element" or not _screen_safe(args[0], self.imports):
            return {}
        if any(n.type in {"jsx_element", "jsx_self_closing_element", "spread_element"} and n != args[0]
               for n in _walk(args[0])):
            return {}
        if len(args) > 1:
            options = args[1].named_children
            if (len(args) != 2 or args[1].type != "object" or len(options) != 1 or options[0].type != "pair"
                    or _text(options[0].child_by_field_name("key")) != "wrapper"
                    or _text(options[0].child_by_field_name("value")) not in self.imports):
                return {}
        component = _member_parts(args[0].child_by_field_name("name"))
        if len(component) != 1 or not component[0][:1].isupper() or component[0] not in self.imports:
            return {}
        targets = self.subject(component)
        if len(targets) != 1:
            return {}
        path, symbol, verified = next(iter(targets))
        if not verified:
            return {}
        if (path, symbol) not in self.jsx_cache:
            root = _parse(self.scanner, path, self.production[path])
            self.jsx_cache[path, symbol] = _jsx_literals(root, symbol)
        literals = self.jsx_cache[path, symbol]
        mounted = False
        seen = {}
        for statement in statements:
            expr = next(iter(statement.named_children), None) if statement.type == "expression_statement" else None
            if expr == render:
                mounted = True
                continue
            value = self.assertion_value(expr) if expr is not None else None
            if mounted and value is not None and value.type == "call_expression":
                parts = _member_parts(value.child_by_field_name("function"))
                if (len(parts) == 2 and self.imports.get(parts[0]) == (_RTL, "screen")
                        and (query := _SCREEN_QUERY.fullmatch(parts[1])) and _screen_safe(value, self.imports)):
                    query_args = value.child_by_field_name("arguments").named_children
                    probes = {(query[1], _text(arg)[1:-1]) for arg in query_args[:1] if arg.type == "string"}
                    matcher = expr.child_by_field_name("function").child_by_field_name("property")
                    if _text(matcher) == "toHaveTextContent":
                        probes.update(("Text", _text(arg)[1:-1]) for arg in expr.child_by_field_name("arguments").named_children[:1]
                                      if arg.type == "string")
                    if probes & literals:
                        seen[expr.start_byte] = targets
                    if _screen_safe(expr.child_by_field_name("arguments"), self.imports):
                        continue
            if not _screen_safe(statement, self.imports, helpers):
                break
        return seen

    def analyze(self, body: Node, parameters: Node | None, name: str, patched: bool, screen_helpers=None):
        # Local parameters, declarations and assignments shadow imported bindings.
        shadowed = _binding_names(parameters) | _writes(body)
        for local in shadowed:
            self.imports.pop(local, None)
            self.values[local] = set()
        evidence = []
        statements = body.named_children if body.type == "statement_block" else [body]
        screen_rows = {} if patched or screen_helpers is None else self.screen_results(
            statements, body, screen_helpers - shadowed)

        def record(assertion, value, partial=False):
            found = self.observed(value) if not (patched or partial) else set()
            rendered = screen_rows.get(assertion.start_byte)
            if rendered and not partial:
                found = rendered
            # Record expected-value providers for audit without timing them as tested modules.
            expected_symbols = set()
            if found and (arguments := assertion.child_by_field_name("arguments")) is not None:
                for expected in arguments.named_children:
                    if expected != value:
                        expected_symbols.update((path, symbol) for path, symbol, _ in self.observed(expected) if path)
            for path, symbol, verified in sorted(found or {("", "", False)}):
                row = {"module": path if verified else "", "function": name,
                       "line": assertion.start_point.row + 1, "symbol": symbol}
                if rendered and verified:
                    row.update(evidence_kind="rendered_screen", assertion_signature=assertion_signature(assertion))
                if path and not verified:
                    row.update(candidate_module=path, reason="Local declaration unverified")
                if expected_symbols:
                    row["expected_symbols"] = [{"path": p, "symbol": s} for p, s in sorted(expected_symbols)]
                evidence.append(row)

        for statement in statements:
            if statement.type in _VARIABLES:
                for declaration in statement.named_children:
                    if declaration.type != "variable_declarator":
                        continue
                    initializer = declaration.child_by_field_name("value")
                    value = self.observed(initializer)
                    # Inline assertions also occur in a returned/awaited assignment.
                    if not value and initializer is not None:
                        for child in _walk(initializer):
                            if (actual := self.assertion_value(child)) is not None:
                                record(child, actual, partial=True)
                    for local in _binding_names(declaration.child_by_field_name("name")):
                        self.values[local] = value
                continue
            expression = (next(iter(statement.named_children), None)
                          if statement.type in {"expression_statement", "return_statement"} else statement)
            while expression is not None and expression.type in {"await_expression", "parenthesized_expression"}:
                expression = next(iter(expression.named_children), None)
            if expression is not None and expression.type == "assignment_expression":
                left = expression.child_by_field_name("left")
                if left is not None and left.type == "identifier":
                    self.values[_text(left)] = self.observed(expression.child_by_field_name("right"))
                    continue
            value = self.assertion_value(expression) if expression is not None else None
            if value is not None:
                record(expression, value)
                continue
            # Unknown control flow does not supply a confident target.
            for child in _walk(statement):
                if (value := self.assertion_value(child)) is not None:
                    record(child, value, partial=True)
            for local in _writes(statement):
                self.values[local] = set()
        return evidence


def collect_web_assertions(
    test_sources: Mapping[str, str], production_sources: Mapping[str, str],
    test_definitions: Mapping[str, Iterable[str]] | None = None,
) -> dict[str, dict[str, list[dict]]]:
    """Match test assertions against locally defined exports from a pinned JS/TS source tree."""
    scanner = MatchTreeSitter(path="test.js")
    cache, jsx_cache = {}, {}
    result = {}
    for path, source in test_sources.items():
        root = _parse(scanner, path, source)
        if root is None:
            continue
        imports = _imports(scanner, root)
        global_writes = set().union(*(
            _writes(statement) if statement.type in _VARIABLES else
            _binding_names(statement.child_by_field_name("name"))
            for statement in root.named_children if statement.type in _VARIABLES | _DECLARATIONS
        ))
        for local in global_writes:
            imports.pop(local, None)
        screen_helpers = _screen_helpers(root, imports)
        selected = (set(test_definitions[path]) if test_definitions is not None and path in test_definitions
                    else set(scanner._scan_tree(path, root, include_imports=False)[1]))
        methods = {name: [] for name in selected}
        mock_objects = {"jest", "vi", "sinon"} | {
            name for name, (module, symbol) in imports.items()
            if module in _FRAMEWORKS and symbol in {"jest", "vi"} or module == "sinon"
        }
        patched = any(parts and (
            (parts[0] in mock_objects and parts[-1] in
             {"mock", "doMock", "unstable_mockModule", "spyOn", "stub", "replaceProperty"})
            or parts[-1] in {"mockImplementation", "mockReturnValue", "mockResolvedValue"}
        ) for node in _walk(root) if node.type == "call_expression"
          for parts in [_member_parts(node.child_by_field_name("function"))])
        for node in _walk(root):
            candidate = scanner._test_name(node, path, True, scanner._call_parts(node)
                                           if node.type in scanner.CALL_NODES else None)
            if candidate is None or candidate[0] not in selected:
                continue
            name = candidate[0]
            function = node
            if node.type == "call_expression":
                arguments = node.child_by_field_name("arguments")
                function = next((arg for arg in arguments.named_children if arg.type in _CALLBACKS), None) if arguments else None
            if function is None:
                continue
            body = function.child_by_field_name("body")
            params = function.child_by_field_name("parameters") or function.child_by_field_name("parameter")
            if body is not None:
                analyzer = _WebAssertions(scanner, path, imports.copy(), production_sources, cache, global_writes, jsx_cache)
                rows = analyzer.analyze(body, params, name, patched, screen_helpers)
                methods[name].extend(rows or [{"module": "", "function": name,
                                               "line": body.start_point.row + 1, "symbol": ""}])
        result[path] = methods
    return result
