# ◆—< Pack >—————————————————————————————————◆ Python
from collections.abc import Callable, Iterable, Iterator, Mapping
from pathlib import Path
from typing import TYPE_CHECKING, Literal, NotRequired, TypedDict
from tempfile import NamedTemporaryFile
from time import perf_counter
import csv
import json
import os
import re
import sys

from tree_sitter import Language, Node, Parser
from tree_sitter_language_pack import get_parser
import tree_sitter_golang
import tree_sitter_kotlin
import tree_sitter_scala
import tree_sitter_typescript

if TYPE_CHECKING:
    from matplotlib.figure import Figure
    from COMMON.tools_history import FileHistoryInfo


class ImportInfo(TypedDict):
    """Describe an imported module or symbol and its local binding."""

    module: str
    symbol: str | None
    alias: str | None
    local_name: str | None
    level: int
    line: int


class FileScanInfo(TypedDict):
    """Store the import and test discovery results for a source file."""

    path: str
    pattern_match: NotRequired[bool]
    pytest_items: NotRequired[dict[str, str]]
    language: str
    imports: list[ImportInfo]
    test_functions: list[str]
    parse_error: str | None
    recovered_with: NotRequired[str]
    non_runnable_reason: NotRequired[str]


class TestFileStatistics(TypedDict):
    """Mutually exclusive counts of supported source files."""

    test_candidates: int
    other_parsed: int
    parse_errors: int
    incomplete_artifacts: int


class ScanStatistics(TypedDict):
    """File classification and candidate test function counts."""

    files: TestFileStatistics
    test_functions: int


type SourceContents = Iterable[tuple[str | Path, str | bytes]]
type FileStatus = Literal["test_candidates", "other_parsed", "parse_errors", "incomplete_artifacts"]


# ■—< CLS >———————————————————————————————————————————————————————————————————■ Tree-sitter Matching
class MatchTreeSitter:
    """Discover candidate tests and import dependencies, and plot scan statistics."""

    # Shared pastel palette: sky blue, grass green, soft coral and lavender.
    GRAPH_PALETTE = ("#A8CFE8", "#B5D98A", "#F2B5A5", "#D9CBE9")
    GRAPH_TEST_COLOR = "#2E7D32"
    GRAPH_WARNING_COLOR = "#C62828"
    GRAPH_WARNING_STATUSES = {"parse_errors", "incomplete_artifacts"}
    # Split the original test-candidate segment while preserving the common green.
    GRAPH_DISCOVERY_CATEGORIES = (
        ("both_detectors", "Both detectors", "#B5D98A", "#286C2C", "both"),
        ("tree_sitter_only", "Tree-sitter only (TS)", "#77BFBB", "#19635E", "TS only"),
        ("pattern_only", "Path pattern only (PP)", "#F3CE77", "#805810", "PP only"),
    )

    # Only the grammar changes between languages; the scanner is shared.
    LANGUAGES = {
        ".py": "python", ".java": "java", ".scala": "scala", ".go": "go",
        ".js": "javascript", ".jsx": "javascript", ".ts": "typescript", ".tsx": "tsx",
        ".c": "c", ".cpp": "cpp", ".rs": "rust", ".dart": "dart",
        ".kt": "kotlin", ".r": "r"
    }
    CODE_EXTENSIONS = set(LANGUAGES)
    # Retry only failed parses, preserving the original grammar for existing results.
    FALLBACK_GRAMMARS = {
        "go": ("tree-sitter-golang", tree_sitter_golang.language),
        "kotlin": ("tree-sitter-kotlin", tree_sitter_kotlin.language),
        "scala": ("tree-sitter-scala", tree_sitter_scala.language),
        "typescript": ("tree-sitter-typescript", tree_sitter_typescript.language_typescript),
        "tsx": ("tree-sitter-typescript", tree_sitter_typescript.language_tsx),
    }

    IMPORT_NODES = {
        "import_statement", "import_from_statement", "future_import_statement",
        "import_declaration", "import_spec", "import_header", "import_specification",
        "preproc_include", "use_declaration"
    }
    FUNCTION_NODES = {
        "function_definition", "function_declaration", "method_declaration", "function_item"
    }
    CALL_NODES = {"call", "call_expression", "method_invocation", "macro_invocation", "expression_statement"}
    TEST_CALLS = {"test", "it", "specify", "test_that", "testWidgets", "TEST_CASE", "asyncTest"}
    TEST_MACROS = {"TEST", "TEST_F", "TEST_P", "TYPED_TEST"}
    DEPENDENCY_CALLS = {
        "javascript": {"require", "import"}, "typescript": {"require", "import"},
        "tsx": {"require", "import"}, "r": {"library", "require", "source"}
    }
    TEST_DIRS = {"test", "tests", "__tests__", "spec", "specs"}
    TEST_FILE_PATTERN = re.compile(r"^(?:test[_-]|Test[A-Z_])|(?:[_.-](?:test|spec)|Tests?|Suite|Spec)$")
    TEST_FUNCTION_PATTERN = re.compile(r"^(?:test_|test[A-Z]|Test[A-Z])")
    TEST_ANNOTATION_PATTERN = re.compile(
        r"@(?:[\w.]+\.)?(?:Test|ParameterizedTest|RepeatedTest|TestFactory|TestTemplate)\b|"
        r"#\[\s*(?:[\w:]+::)?test\b"
    )
    ASSERTION_PATTERN = re.compile(r"^(?:assert|expect|ASSERT_|EXPECT_|fail$|Fatal|Error|Fail)", re.IGNORECASE)


    def __init__(
        self,
        path: str | Path | None = None,
        content: str | bytes | None = None,
        *,
        contents: SourceContents | Callable[[], SourceContents] | None = None
    ):
        """
            Initialize the shared source scanner.
            Reuse one Tree-sitter parser per language within this instance.

            :param path: A local file, directory, or repository-relative file path.
            :param content: Optional source text or bytes for a single file.
            :param contents: Iterable of (path, content) pairs, or a callable that
                             provides a fresh iterable for repeated scans.
            :raises ValueError: If the source is missing or multiple sources are provided.

                                                                         ♂ Wilson 2026.12.07
        """
        if (path is None) == (contents is None):
            raise ValueError("Provide either a path or source contents.")
        if content is not None and path is None:
            raise ValueError("A file path is required when providing content.")

        self.path = path
        self.content = content
        self.contents = contents
        self._parsers: dict[str, Parser] = {}
        self._fallback_parsers: dict[str, Parser] = {}
        self._original_source: bytes | None = None
        self._parser_edits: tuple[tuple[int, int, int], ...] = ()


    # ■—< FUNC >----------------------------------------------------------■ Scanning file
    @classmethod
    def supports_path(cls, path: str | Path) -> bool:
        """Check the source extension, excluding named Dockerfile variants."""
        file = Path(path)
        return file.suffix.lower() in cls.CODE_EXTENSIONS and not file.name.lower().startswith("dockerfile.")

    def _parse_source(self, language: str, source: bytes) -> tuple[Node, str | None]:
        """
            Parse unchanged source with the bundled grammar, then retry with
            a pinned alternative grammar and narrowly scoped syntax-equivalent
            parser-input adjustments when necessary.

            :return: Syntax tree root and the successful fallback grammar name, if any.
        """
        if language not in self._parsers:
            self._parsers[language] = get_parser(language)
        root = self._parsers[language].parse(source).root_node
        if root.has_error and language in self.FALLBACK_GRAMMARS:
            name, grammar = self.FALLBACK_GRAMMARS[language]
            if language not in self._fallback_parsers:
                self._fallback_parsers[language] = Parser(Language(grammar()))
            alternative = self._fallback_parsers[language].parse(source).root_node
            if not alternative.has_error:
                return alternative, name
            if language == "scala":
                edits = self._scala_identifier_edits(source, alternative)
                recovered = self._retry_parser_input(
                    self._fallback_parsers[language], source, edits, f"{name}:escaped-identifiers"
                )
                if recovered is not None:
                    return recovered

        # Some JavaScript grammars treat a literal NUL as end-of-input.
        # Escape only NUL characters confirmed inside complete quoted strings.
        if root.has_error and language in {"javascript", "typescript", "tsx"} and b"\x00" in source:
            edits = self._nul_string_edits(source, root)
            recovered = self._retry_parser_input(self._parsers[language], source, edits, "escaped-nul-string")
            if recovered is None and language in self._fallback_parsers:
                name, _ = self.FALLBACK_GRAMMARS[language]
                recovered = self._retry_parser_input(
                    self._fallback_parsers[language], source, edits, f"escaped-nul-string + {name}"
                )
            if recovered is not None:
                return recovered
        return root, None

    @staticmethod
    def _nul_string_edits(source: bytes, root: Node) -> list[tuple[int, int, bytes]]:
        """
            Escape literal NUL-only strings in a temporary parser input.
            All NUL positions must belong to complete, quoted string nodes.
            The original string values, line numbers and repository bytes are unchanged.
        """
        positions = {index for index, byte in enumerate(source) if byte == 0}
        covered = set()
        pending = [root]
        while pending:
            node = pending.pop()
            if node.type == "string" and node.text in (b"'\x00'", b'"\x00"'):
                covered.add(node.start_byte + 1)
            elif node.has_error:
                pending.extend(node.children)
        if not positions or covered != positions:
            return []
        return [(index, index + 1, b"\\u0000") for index in sorted(positions)]

    @staticmethod
    def _scala_identifier_edits(source: bytes, root: Node) -> list[tuple[int, int, bytes]]:
        """
            Escape Scala soft keywords only in unambiguous identifier contexts
            identified by the parser's error nodes. Backticks preserve the name.
            Interpolator prefixes (e.g. inline"...") are deliberately not changed.
        """
        spans = set()
        pending = [(root, False)]
        while pending:
            node, in_error = pending.pop()
            in_error = in_error or node.is_error
            parent = node.parent
            previous = node.prev_sibling

            # A named argument of an annotation, not a Scala 3 using clause.
            if (node.is_error and node.text == b"=" and parent is not None
                    and parent.type == "arguments" and parent.parent is not None
                    and parent.parent.type == "annotation" and previous is not None
                    and previous.type == "using" and previous.text == b"using"):
                spans.add((previous.start_byte, previous.end_byte))

            # A call to a function named inline, not an inline declaration or string interpolator.
            if (in_error and node.type == "inline_modifier" and node.text == b"inline"
                    and source[node.end_byte:node.end_byte + 1] == b"("):
                spans.add((node.start_byte, node.end_byte))

            # A reference to a variable already bound by a typed case pattern.
            if (node.type == "extension_definition" and node.has_error and parent is not None
                    and parent.type == "case_clause" and len(node.children) >= 2):
                token, following = node.children[:2]
                pattern = parent.child_by_field_name("pattern")
                binding = pattern.child_by_field_name("pattern") if pattern is not None else None
                if (token.type == "extension" and token.text == b"extension"
                        and following.is_error and following.text == b"case"
                        and pattern is not None and pattern.type == "typed_pattern"
                        and binding is not None and binding.text == b"extension"):
                    spans.add((token.start_byte, token.end_byte))

            if node.has_error or in_error:
                pending.extend((child, in_error) for child in node.children)

        return [(offset, offset, b"`") for span in sorted(spans) for offset in span]

    def _retry_parser_input(
        self, parser: Parser, source: bytes, edits: list[tuple[int, int, bytes]], label: str
    ) -> tuple[Node, str] | None:
        """Parse a temporary source representation and retain its original byte mapping."""
        if not edits:
            return None
        adjusted = bytearray()
        offsets = []
        cursor = 0
        for start, end, replacement in sorted(edits):
            if start < cursor:
                return None
            adjusted.extend(source[cursor:start])
            position = len(adjusted)
            adjusted.extend(replacement)
            offsets.append((position, len(adjusted), end - start))
            cursor = end
        adjusted.extend(source[cursor:])
        root = parser.parse(bytes(adjusted)).root_node
        if root.has_error:
            return None
        self._original_source = source
        self._parser_edits = tuple(offsets)
        return root, label

    def _describe_parse_error(self, language: str, root: Node) -> str:
        """Report the first syntax errors with their source locations."""
        locations = []
        pending = [root]
        while pending and len(locations) < 3:
            node = pending.pop()
            if node.is_error or node.is_missing:
                line, column = node.start_point.row + 1, node.start_point.column + 1
                detail = f"missing {node.type}" if node.is_missing else repr(self._text(node)[:60])
                locations.append(f"{line}:{column} near {detail}")
            elif node.has_error:
                pending.extend(reversed(node.children))
        suffix = f" at {'; '.join(locations)}" if locations else ""
        return f"Tree-sitter reported syntax errors ({language}){suffix}."

    @staticmethod
    def _non_runnable_reason(path: str, source: bytes, root: Node) -> str | None:
        """
            Identify incomplete fixtures and source templates using positive evidence.
            Only called after parsing fails; normal examples and test files remain
            eligible for analysis even when stored in fixture directories.
        """
        parts = {part.casefold() for part in Path(path).parts[:-1]}
        if "testdata" in parts and b"<caret>" in source:
            pending = [root]
            while pending:
                node = pending.pop()
                if node.is_error and b"<caret>" in node.text:
                    return "IDE completion fixture containing a caret placeholder."
                if node.has_error:
                    pending.extend(node.children)
        if "archetype-resources" in parts and re.search(
            rb"(?m)^\s*package\s+\$\{[\w.-]+\}\s*;", source
        ):
            return "Unexpanded Maven archetype source template."
        if {"examples", "content"} <= parts and re.search(
            rb"//\s*\[START unfold\w*\]", source
        ) and re.search(rb"//\s*\[START readonly\w*\]", source):
            return "Incomplete editor display fixture with editable/read-only sections."
        return None

    def _original_offset(self, offset: int) -> int:
        """Map a temporary parser byte offset back to the original source."""
        shift = 0
        for start, end, original_size in self._parser_edits:
            if offset < start:
                break
            if offset < end:
                return start - shift
            shift += end - start - original_size
        return offset - shift

    def _text(self, node: Node | None) -> str:
        """Return original source text, even after a parser-input recovery."""
        if node is None:
            return ""
        if self._original_source is not None:
            start = self._original_offset(node.start_byte)
            end = self._original_offset(node.end_byte)
            return self._original_source[start:end].decode("utf-8", errors="replace")
        return node.text.decode("utf-8", errors="replace")

    @staticmethod
    def _split_list(text: str) -> list[str]:
        """Split comma-separated imports without splitting nested import groups."""
        items = []
        depth = start = 0
        for index, char in enumerate(text):
            if char == "{":
                depth += 1
            elif char == "}":
                depth -= 1
            elif char == "," and depth == 0:
                items.append(text[start:index].strip())
                start = index + 1
        items.append(text[start:].strip())
        return [item for item in items if item]

    @staticmethod
    def _import_record(
        module: str, line: int, symbol: str | None = None, alias: str | None = None,
        local_name: str | None = None, level: int = 0
    ) -> ImportInfo:
        """Normalize a dependency into the common import record format."""
        return {
            "module": module, "symbol": symbol, "alias": alias,
            "local_name": local_name, "level": level, "line": line
        }

    def _qualified_imports(self, text: str, line: int, separator: str = ".", prefix: str = "") -> list[ImportInfo]:
        """Expand dotted or scoped imports, including grouped imports and aliases."""
        records = []
        for item in self._split_list(text):
            if "{" in item and item.endswith("}"):
                parent, _, group = item.partition("{")
                records.extend(self._qualified_imports(
                    group[:-1], line, separator, prefix + parent.strip().rstrip(separator) + separator
                ))
                continue

            parts = re.split(r"\s+(?:as|=>)\s+", item, maxsplit=1)
            qualified = prefix + parts[0].strip()
            alias = parts[1].strip() if len(parts) > 1 else None
            module, delimiter, symbol = qualified.rpartition(separator)
            if not delimiter:
                module, symbol = qualified, None
            if symbol == "_":
                symbol = "*"
            local_name = None if symbol == "*" or alias == "_" else (alias or symbol or module)
            records.append(self._import_record(module, line, symbol, alias, local_name))
        return records

    def _scan_imports(self, node: Node) -> list[ImportInfo]:
        """
            Extract import records from a recognized dependency syntax node.
            The rules use Tree-sitter node types and fields, not a separate
            repository scanner for each language.

            :param node: Import, include, use, or other dependency node.
            :return: Normalized import records; paths are not resolved yet.
        """
        kind = node.type
        line = node.start_point.row + 1
        text = self._text(node).strip()

        # Import statements with a source field (e.g. JavaScript and TypeScript).
        source = node.child_by_field_name("source")
        if source is not None:
            module = self._text(source).strip("'\"")
            clause = next((child for child in node.named_children if child.type == "import_clause"), None)
            if clause is None:
                return [self._import_record(module, line)]
            records = []
            for child in clause.named_children:
                if child.type == "identifier":
                    name = self._text(child)
                    records.append(self._import_record(module, line, "default", name, name))
                elif child.type == "namespace_import":
                    name = self._text(child.named_children[-1])
                    records.append(self._import_record(module, line, "*", name, name))
                elif child.type == "named_imports":
                    for spec in child.named_children:
                        if spec.type != "import_specifier":
                            continue
                        symbol = self._text(spec.child_by_field_name("name"))
                        alias = self._text(spec.child_by_field_name("alias")) or None
                        records.append(self._import_record(module, line, symbol, alias, alias or symbol))
            return records

        # Import nodes using name/module_name fields (including relative imports).
        if kind in {"import_statement", "import_from_statement", "future_import_statement"}:
            module = "__future__" if kind == "future_import_statement" else self._text(node.child_by_field_name("module_name"))
            level = len(module) - len(module.lstrip("."))
            module = module.lstrip(".")
            names = node.children_by_field_name("name")
            names += [child for child in node.named_children if child.type == "wildcard_import"]
            records = []
            for child in names:
                name = self._text(child.child_by_field_name("name") or child)
                alias = self._text(child.child_by_field_name("alias")) or None
                if kind == "import_statement":
                    records.append(self._import_record(name, line, alias=alias, local_name=alias or name.split(".")[0]))
                else:
                    records.append(self._import_record(module, line, name, alias, None if name == "*" else alias or name, level))
            return records

        # Path-based dependencies, including grouped Go imports and C/C++ headers.
        if kind in {"import_spec", "preproc_include"}:
            module = self._text(node.child_by_field_name("path")).strip("'\"`<>")
            alias = self._text(node.child_by_field_name("name")) or None
            local = None if kind == "preproc_include" or alias in {"_", "."} else (alias or module.rsplit("/", 1)[-1])
            return [self._import_record(module, line, alias=alias, local_name=local)] if module else []

        # URI imports can also have an alias or a list of visible symbols.
        if kind == "import_specification":
            uri = re.search(r"(['\"])(.*?)\1", text)
            if not uri:
                return []
            module = uri.group(2)
            alias_match = re.search(r"\bas\s+(\w+)", text)
            alias = alias_match.group(1) if alias_match else None
            shown = re.search(r"\bshow\s+([^;]+?)(?:\bhide\b|;|$)", text)
            if shown:
                return [self._import_record(module, line, name.strip(), alias, alias or name.strip())
                        for name in shown.group(1).split(",") if name.strip()]
            return [self._import_record(module, line, alias=alias, local_name=alias)]

        # Grouped imports are handled with the same qualified-name rules.
        if kind == "use_declaration":
            return self._qualified_imports(self._text(node.child_by_field_name("argument")), line, "::")
        if kind in {"import_declaration", "import_header"}:
            # Go declarations contain import_spec children; do not report them twice.
            if any(child.type in {"import_spec", "import_spec_list"} for child in node.named_children):
                return []
            qualified = re.sub(r"^import\s+(?:static\s+)?", "", text).rstrip(";").strip()
            return self._qualified_imports(qualified, line)
        return []

    def _call_parts(self, node: Node) -> tuple[str, list[Node]]:
        """Return the callee and argument nodes using shared syntax-tree fields."""
        function = (node.child_by_field_name("function") or node.child_by_field_name("name")
                    or node.child_by_field_name("macro"))
        arguments = node.child_by_field_name("arguments")
        if function is None and node.named_children:
            first = node.named_children[0]
            if first.type in {"identifier", "simple_identifier", "type_identifier"}:
                function = first
                # Some grammars wrap arguments in selectors or call suffixes.
                pending = list(node.named_children[1:])
                while pending and arguments is None:
                    child = pending.pop(0)
                    if child.type in {"arguments", "argument_list", "value_arguments"}:
                        arguments = child
                    elif child.type in {"selector", "argument_part", "call_suffix"}:
                        pending.extend(child.named_children)
        if function is not None and function.type in self.CALL_NODES:
            return self._call_parts(function)
        return self._text(function), arguments.named_children if arguments is not None else []

    def _argument_text(self, node: Node) -> str:
        """Unwrap argument nodes and return a literal string or identifier."""
        if node.type in {"argument", "value_argument"} and node.named_children:
            node = node.child_by_field_name("value") or node.named_children[0]
        return self._text(node).strip()

    def _test_name(
        self, node: Node, path: str, test_context: bool,
        call: tuple[str, list[Node]] | None = None
    ) -> tuple[str, bool] | None:
        """
            Identify a test candidate from a function declaration or test-framework call.

            :return: (test name, strong evidence). Named functions without explicit
                     framework evidence still need an assertion in their body.
        """
        if node.type in self.FUNCTION_NODES:
            name_node = node.child_by_field_name("name")
            declarator = node.child_by_field_name("declarator")
            while name_node is None and declarator is not None:
                nested = declarator.child_by_field_name("declarator")
                if nested is None:
                    name_node = declarator
                declarator = nested
            if name_node is None:
                name_node = next((child for child in node.named_children
                                  if child.type in {"identifier", "simple_identifier"}), None)
            name = self._text(name_node)
            if not name:
                return None
            modifiers = next((child for child in node.named_children if child.type == "modifiers"), None)
            previous = node.prev_named_sibling
            annotated = self.TEST_ANNOTATION_PATTERN.search(self._text(modifiers))
            while previous is not None and previous.type == "attribute_item":
                annotated = annotated or self.TEST_ANNOTATION_PATTERN.search(self._text(previous))
                previous = previous.prev_named_sibling
            if annotated:
                return name, True
            if name in self.TEST_MACROS:
                signature = self._text(node.child_by_field_name("declarator"))
                match = re.search(r"\(([^)]+)\)", signature)
                return (".".join(self._split_list(match.group(1))) if match else name), True
            if test_context and self.TEST_FUNCTION_PATTERN.match(name):
                # Go tests are verified by their testing.T signature, not assert syntax.
                parameters = self._text(node.child_by_field_name("parameters"))
                if path.endswith("_test.go") and name != "TestMain" and re.search(r"\*\s*\w+\.T\b", parameters):
                    return name, True
                return name, False

        if test_context and call is not None:
            callee, arguments = call
            call_name = callee.split(".")[-1]
            if call_name in self.TEST_CALLS and arguments:
                title = self._argument_text(arguments[0])
                if len(title) >= 2 and title[0] in "'\"`" and title[-1] == title[0]:
                    # A chained call (Scala test("title") {...}) is handled by its outer node.
                    parent = node.parent
                    if parent is not None and parent.type in self.CALL_NODES and parent.child_by_field_name("function") == node:
                        return None
                    function = node.child_by_field_name("function")
                    has_body = len(arguments) > 1 or (
                        function is not None and function.type in self.CALL_NODES
                        and node.child_by_field_name("arguments") is not None
                    )
                    if has_body:
                        return title[1:-1], True
        return None

    def _scan_tree(self, path: str, root: Node, *, include_imports: bool = True) -> tuple[list[ImportInfo], list[str]]:
        """
            Walk a syntax tree once to collect dependency records and test evidence.
            Assertions are associated with the enclosing candidate test function.
        """
        file = Path(path)
        test_context = bool(self.TEST_FILE_PATTERN.search(file.stem)) or any(
            part.lower() in self.TEST_DIRS for part in file.parts[:-1]
        )
        language = self.LANGUAGES[file.suffix.lower()]
        dependency_calls = self.DEPENDENCY_CALLS.get(language, set()) if include_imports else set()
        imports: list[ImportInfo] = []
        candidates: list[str] = []
        verified: set[int] = set()
        stack: list[tuple[Node, int | None]] = [(root, None)]

        while stack:
            node, active_test = stack.pop()
            # Do not extract evidence from malformed subtrees. Intact siblings
            # may still provide useful, explicitly partial evidence.
            if node.is_error or node.is_missing:
                continue
            intact = not node.has_error
            if include_imports and intact and node.type in self.IMPORT_NODES:
                imports.extend(self._scan_imports(node))

            call = self._call_parts(node) if intact and node.type in self.CALL_NODES else None
            if intact and (node.type in self.FUNCTION_NODES or node.type in self.CALL_NODES):
                candidate = self._test_name(node, path, test_context, call)
                if candidate is not None:
                    name, strong_evidence = candidate
                    active_test = len(candidates)
                    candidates.append(name)
                    if strong_evidence:
                        verified.add(active_test)

            if call is not None:
                callee, arguments = call
                # Literal dependency calls are evidence, not resolved production links.
                if callee in dependency_calls and arguments:
                    target = self._argument_text(arguments[0])
                    if target and target[0] in "'\"`" and target[-1] == target[0]:
                        parent = node.parent
                        binding = self._text(parent.child_by_field_name("name")) if (
                            parent is not None and parent.type == "variable_declarator"
                            and parent.child_by_field_name("value") == node
                        ) else None
                        imports.append(self._import_record(
                            target[1:-1], node.start_point.row + 1, alias=binding, local_name=binding
                        ))
                    elif language == "r" and callee in {"library", "require"} and re.fullmatch(r"[\w.]+", target):
                        imports.append(self._import_record(target, node.start_point.row + 1))
                if active_test is not None and (
                    self.ASSERTION_PATTERN.match(callee.split(".")[-1])
                    or callee in {"pytest.raises", "pytest.warns"}
                ):
                    verified.add(active_test)
            elif intact and active_test is not None and node.type == "assert_statement":
                verified.add(active_test)

            stack.extend((child, active_test) for child in reversed(node.named_children))

        return imports, [name for index, name in enumerate(candidates) if index in verified]


    def _scan_file(
        self, path: str | Path, content: str | bytes | None = None, *, include_imports: bool = True,
        pattern_match: bool | None = None,
    ) -> FileScanInfo:
        """
            Analyze a source file using its extension to select the language.
            Supply content directly for files from Git, or omit it to read a local file.

            :param path: Local file path or repository-relative source path.
            :param content: Optional source text or bytes; None reads the local file.
            :param include_imports: Extract dependency evidence; False skips it without changing test detection.
            :return: Dictionary containing language, imports, test functions and parse status.
            :raises ValueError: If the file extension is not supported.

            Example output:
                {
                    "path": "tests/test_dag.py",
                    "language": "python",
                    "imports": [{"module": "airflow.models.dag", "symbol": "DAG",
                                 "alias": None, "local_name": "DAG", "level": 0, "line": 1}],
                    "test_functions": ["test_dag_creation"],
                    "parse_error": None
                }

                                                                         ♂ Wilson 2026.12.07
        """
        path_name = path.as_posix() if isinstance(path, Path) else path
        supported = self.supports_path(path_name)
        if not supported and not pattern_match:
            raise ValueError(f"Unsupported source file: {path_name}")
        language = self.LANGUAGES[Path(path_name).suffix.lower()] if supported else "unknown"
        info: FileScanInfo = {
            "path": path_name, "language": language, "imports": [],
            "test_functions": [], "parse_error": None
        }
        if pattern_match is not None:
            info["pattern_match"] = pattern_match
        if not supported:
            # A filename can be evidence even when no grammar can supply test functions.
            return info

        if content is None:
            content = Path(path).read_bytes()

        try:
            if isinstance(content, str):
                source = content.encode("utf-8")
            else:
                source = content
                source.decode("utf-8")
        except UnicodeError:
            info["parse_error"] = "Source file is not valid UTF-8."
            return info

        try:
            root, recovered_with = self._parse_source(language, source)
            if root.has_error:
                info["parse_error"] = self._describe_parse_error(language, root)
                reason = self._non_runnable_reason(path_name, source, root)
                if reason is not None:
                    info["non_runnable_reason"] = reason
                    return info
            elif recovered_with is not None:
                info["recovered_with"] = recovered_with

            info["imports"], info["test_functions"] = self._scan_tree(path_name, root, include_imports=include_imports)
            return info
        finally:
            self._original_source = None
            self._parser_edits = ()

    # ■—< FUNC >----------------------------------------------------------■ Public Scan Interface
    def scan_file(
        self, *, include_imports: bool = True, match_pattern: Callable[[str], bool] | None = None,
    ) -> FileScanInfo:
        """
            Analyze the single file configured in the constructor.

            :param include_imports: Include dependency evidence in the result.
            :param match_pattern: Optional filename predicate applied to the configured path.
            :return: Dictionary containing the file's analysis information.
            :raises ValueError: If a single file source was not supplied.
        """
        if self.path is None:
            raise ValueError("Configure a single file path before calling scan_file().")
        if self.content is None and Path(self.path).is_dir():
            raise IsADirectoryError(self.path)
        start = perf_counter()
        matched = match_pattern(Path(self.path).as_posix()) if match_pattern is not None else None
        info = self._scan_file(self.path, self.content, include_imports=include_imports, pattern_match=matched)
        print(f"[MatchTreeSitter] 1 file analyzed in {perf_counter() - start:.3f}s", flush=True)
        return info

    def scan_files(
        self, *, include_imports: bool = True, classify_items=None,
        match_pattern: Callable[[str], bool] | None = None,
    ) -> Iterator[FileScanInfo]:
        """
            Scan the configured source, automatically handling a single file,
            a directory, or an iterable of path/content pairs.

            :param include_imports: Include dependency evidence in each result.
            :param match_pattern: Optional filename predicate. Its result is recorded
                                  separately from the tests found in the syntax tree.
            :return: One record per supported file or additional filename match.
        """
        if self.contents is not None:
            start = perf_counter()
            analysis_time = 0.0
            file_count = 0
            contents = self.contents() if callable(self.contents) else self.contents
            for path, content in contents:
                matched = match_pattern(Path(path).as_posix()) if match_pattern is not None else None
                if self.supports_path(path) or matched:
                    # Measure analysis separately from source retrieval.
                    file_start = perf_counter()
                    info = self._scan_file(path, content, include_imports=include_imports, pattern_match=matched)
                    if classify_items and info["language"] == "python" and not info["parse_error"]:
                        items = classify_items(info["path"], content)
                        if items:
                            info["pytest_items"] = items
                    analysis_time += perf_counter() - file_start
                    file_count += 1
                    yield info
            print(f"[MatchTreeSitter] {file_count:,} files analyzed in {analysis_time:.3f}s "
                  f"(total elapsed: {perf_counter() - start:.3f}s)", flush=True)
        elif self.path is not None and self.content is None and Path(self.path).is_dir():
            yield from self.scan_directory(include_imports=include_imports, match_pattern=match_pattern)
        else:
            yield self.scan_file(include_imports=include_imports, match_pattern=match_pattern)

    def scan_directory(
        self, *, include_imports: bool = True, match_pattern: Callable[[str], bool] | None = None,
    ) -> Iterator[FileScanInfo]:
        """
            Recursively scan the directory configured in the constructor.
            Git metadata, common dependency caches and symbolic links are skipped.

            :param include_imports: Include dependency evidence in each result.
            :param match_pattern: Optional predicate applied to paths relative to the directory.
            :return: Iterator yielding analysis dictionaries with root-relative paths.
            :raises NotADirectoryError: If the root is not a directory.
        """
        if self.path is None or self.content is not None:
            raise ValueError("Configure a directory path before calling scan_directory().")
        root = Path(self.path)
        if not root.is_dir():
            raise NotADirectoryError(root)

        start = perf_counter()
        analysis_time = 0.0
        file_count = 0
        excluded_dirs = {".git", ".venv", "node_modules", "__pycache__"}
        for directory, dirs, files in os.walk(root):
            dirs[:] = sorted(name for name in dirs if name not in excluded_dirs)
            for name in sorted(files):
                path = Path(directory) / name
                relative = path.relative_to(root)
                matched = match_pattern(relative.as_posix()) if match_pattern is not None else None
                supported = self.supports_path(relative)
                if (supported or matched) and not path.is_symlink() and path.is_file():
                    content = path.read_bytes() if supported else None
                    file_start = perf_counter()
                    info = self._scan_file(relative, content, include_imports=include_imports, pattern_match=matched)
                    analysis_time += perf_counter() - file_start
                    file_count += 1
                    yield info
        print(f"[MatchTreeSitter] {file_count:,} files analyzed in {analysis_time:.3f}s "
              f"(total elapsed: {perf_counter() - start:.3f}s)", flush=True)

    # ■—< FUNC >----------------------------------------------------------■ Statistics
    @staticmethod
    def _file_status(record: FileScanInfo) -> FileStatus:
        """Apply the same mutually exclusive categories to summaries and CSV exports."""
        if record.get("non_runnable_reason"):
            return "incomplete_artifacts"
        if record["parse_error"] is not None:
            return "parse_errors"
        return "test_candidates" if record["test_functions"] or record.get("pattern_match") else "other_parsed"

    @staticmethod
    def discovery_source(record: FileScanInfo) -> Literal["both", "tree_sitter", "pattern"] | None:
        """Identify how a file was admitted to the candidate count."""
        if MatchTreeSitter._file_status(record) != "test_candidates":
            return None
        if record.get("pattern_match"):
            return "both" if record["test_functions"] else "pattern"
        return "tree_sitter"

    @classmethod
    def discovery_counts(cls, records: Iterable[FileScanInfo]) -> dict[str, int]:
        """Count the three disjoint discovery sources among candidate files."""
        keys = {"both": "both_detectors", "tree_sitter": "tree_sitter_only", "pattern": "pattern_only"}
        counts = dict.fromkeys(keys.values(), 0)
        for record in records:
            source = cls.discovery_source(record)
            if source is not None:
                counts[keys[source]] += 1
        return counts

    @staticmethod
    def summarize_records(records: Iterable[FileScanInfo]) -> ScanStatistics:
        """
            Summarize an existing scan in a single pass. Each file belongs to
            one file category. Candidate test functions are counted in files
            that have been fully parsed.

            :param records: File analysis dictionaries returned by scan_files().
            :return: File classification and candidate test function counts.
        """
        files: TestFileStatistics = {
            "test_candidates": 0, "other_parsed": 0,
            "parse_errors": 0, "incomplete_artifacts": 0
        }
        test_functions = 0
        for record in records:
            status = MatchTreeSitter._file_status(record)
            files[status] += 1
            if status == "test_candidates":
                test_functions += len(record["test_functions"])
        return {"files": files, "test_functions": test_functions}

    # ■—< FUNC >----------------------------------------------------------■ CSV Export
    @staticmethod
    def csv_output_path(
        repo: str = "", output_path: str | Path | None = None,
        caller_file: str | Path | None = None
    ) -> Path:
        """Resolve the CSV filename without opening or creating the output file."""
        directory = (Path(caller_file).resolve().parent
                     if caller_file and not str(caller_file).startswith("<") else Path.cwd())
        safe_repo = re.sub(r"[^A-Za-z0-9._-]+", "_", repo).strip("._-")
        filename = f"{safe_repo}_scan.csv" if safe_repo else "scan_results.csv"
        path = Path(output_path).expanduser() if output_path is not None else Path(filename)
        return (directory / path).resolve()

    def export_csv(
        self, records: Iterable[FileScanInfo] | None = None, *,
        repo: str = "", revision: str = "", output_path: str | Path | None = None,
        caller_file: str | Path | None = None,
        test_history: "Mapping[str, FileHistoryInfo] | None" = None,
        include_imports: bool = True
    ) -> Path:
        """
            Export one row per analyzed file, including import and test evidence.
            By default, write the CSV beside the calling script, not COMMON/.
            Include optional Git history supplied by the caller for candidate test files.
            No test-to-production links or Git history values are inferred here.

            :param records: Existing scan records; None scans the configured source.
            :param repo: Optional repository name used in the output and filename.
            :param revision: Configured source revision; use a pinned SHA for reproducibility.
            :param output_path: Optional destination; relative paths use the caller directory.
            :param caller_file: Optional calling script path for wrapper functions.
            :param test_history: Optional test paths mapped to their introduction commit information.
            :param include_imports: Include import columns; False also skips import extraction when scanning fresh records.
            :return: Absolute path of the exported CSV.

                                                                         ♂ Wilson 2026.12.07
        """
        start = perf_counter()
        if caller_file is None:
            caller_file = sys._getframe(1).f_globals.get("__file__")
        path = self.csv_output_path(repo, output_path, caller_file)
        path.parent.mkdir(parents=True, exist_ok=True)

        fields = (
            "repo", "revision", "file_path", "test_path", "language", "file_status",
            "test_function_count", "import_count",
            "recovered_with", "parse_error", "non_runnable_reason",
            "test_sha", "test_author_date", "test_commit_files", "test_history_note",
            "test_functions", "imports"
        )
        if not include_imports:
            fields = tuple(field for field in fields if field not in {"import_count", "imports"})

        # Stage the file so a failed scan cannot leave a partially written CSV.
        temporary: Path | None = None
        row_count = 0
        try:
            with NamedTemporaryFile(mode="w", encoding="utf-8", newline="", dir=path.parent,
                                    prefix=f".{path.name}.", suffix=".tmp", delete=False) as stream:
                temporary = Path(stream.name)
                writer = csv.DictWriter(stream, fieldnames=fields, lineterminator="\n")
                writer.writeheader()
                for record in self.scan_files(include_imports=include_imports) if records is None else records:
                    status = self._file_status(record)
                    is_test = status == "test_candidates"
                    history = test_history.get(record["path"]) if is_test and test_history is not None else None
                    row = {
                        "repo": repo,
                        "revision": revision,
                        "file_path": record["path"],
                        "test_path": record["path"] if is_test else "",
                        "language": record["language"],
                        "file_status": status,
                        "test_function_count": len(record["test_functions"]),
                        "test_functions": json.dumps(record["test_functions"], ensure_ascii=False),
                        "recovered_with": record.get("recovered_with", ""),
                        "parse_error": record["parse_error"] or "",
                        "non_runnable_reason": record.get("non_runnable_reason", ""),
                        "test_sha": history["sha"] or "" if history else "",
                        "test_author_date": history["author_date"] or "" if history else "",
                        "test_commit_files": history["commit_files"] if history else "",
                        "test_history_note": history["note"] if history else ""
                    }
                    if include_imports:
                        row["import_count"] = len(record["imports"])
                        row["imports"] = json.dumps(record["imports"], ensure_ascii=False)
                    writer.writerow(row)
                    row_count += 1
            temporary.replace(path)
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
        print(f"[MatchTreeSitter] CSV exported: {row_count:,} rows in "
              f"{perf_counter() - start:.3f}s", flush=True)
        return path

    # ■—< FUNC >----------------------------------------------------------■ Graphs
    @staticmethod
    def graph_test_files(
        statistics: Mapping[str, TestFileStatistics],
        output_path: str | Path | None = None,
        *,
        discovery_counts: Mapping[str, Mapping[str, int]] | None = None,
        draw_test_candidates: bool = True,
        draw_other_parsed: bool = True,
        draw_parse_errors: bool = True,
        draw_incomplete_artifacts: bool = True
    ) -> "Figure | None":
        """
            Plot a stacked bar chart of selected file counts by repository.
            Each metric has an independent boolean switch.

            :param statistics: Repository names mapped to file counts.
            :param output_path: Optional path for saving the chart as PNG.
            :param discovery_counts: Optional disjoint detector counts by repository.
                                    Each repository's counts must sum to test_candidates.
            :param draw_test_candidates: Include candidate test files.
            :param draw_other_parsed: Include other successfully parsed files.
            :param draw_parse_errors: Include unresolved parse errors.
            :param draw_incomplete_artifacts: Include incomplete fixtures/templates.
            :return: Matplotlib Figure, or None when every metric is disabled.
        """
        split = draw_test_candidates and discovery_counts is not None
        palette = MatchTreeSitter.GRAPH_PALETTE
        test_color = MatchTreeSitter.GRAPH_TEST_COLOR
        warning_color = MatchTreeSitter.GRAPH_WARNING_COLOR
        normal_color = "#243645"
        categories = []
        if draw_other_parsed:
            categories.append(("other_parsed", "Others", palette[0], normal_color, "others"))
        if draw_test_candidates:
            categories.extend(MatchTreeSitter.GRAPH_DISCOVERY_CATEGORIES if split else (
                ("test_candidates", "Test files", palette[1], test_color, "test files"),
            ))
        if draw_parse_errors:
            categories.append(("parse_errors", "Parse errors", palette[2], warning_color, "parse errors"))
        if draw_incomplete_artifacts:
            categories.append(("incomplete_artifacts", "Incomplete files", palette[3], warning_color,
                               "incomplete files"))
        if not categories:
            return None

        start = perf_counter()
        from matplotlib import pyplot as plt
        from matplotlib.ticker import StrMethodFormatter
        import seaborn as sns

        if not statistics:
            raise ValueError("At least one repository is required for the graph.")

        repositories = list(statistics)
        values_by_repo = {repo: dict(statistics[repo]) for repo in repositories}
        if split:
            detector_keys = tuple(category[0] for category in MatchTreeSitter.GRAPH_DISCOVERY_CATEGORIES)
            for repo, files in values_by_repo.items():
                details = discovery_counts.get(repo, {})
                if any(key not in details for key in detector_keys):
                    raise ValueError(f"Missing detector counts for {repo}.")
                values = {key: details[key] for key in detector_keys}
                if sum(values.values()) != files["test_candidates"]:
                    raise ValueError(f"Detector counts must sum to test_candidates for {repo}.")
                files.update(values)
        counts = [[values_by_repo[repo][key] for repo in repositories] for key, *_ in categories]
        if any(count < 0 for series in counts for count in series):
            raise ValueError("File counts must not be negative.")

        totals = [sum(series) for series in zip(*counts)]
        maximum = max(totals) or 1
        minimum_label = 0.055 * maximum
        all_metrics = all((draw_other_parsed, draw_test_candidates, draw_parse_errors, draw_incomplete_artifacts))
        candidate_subtotal = split and (draw_other_parsed or draw_parse_errors or draw_incomplete_artifacts)
        height = 7.6 if split else 6.8

        with sns.axes_style("whitegrid"), sns.plotting_context("notebook"):
            fig, ax = plt.subplots(figsize=(max(13 if split else 8, 1.7 * len(repositories)), height),
                                   layout="constrained")

            # Use Seaborn's weighted categorical histogram to stack exact
            # precomputed counts (one observation per repository/category).
            category_labels = [label for _, label, _, _, _ in categories]
            sns.histplot(
                data={
                    "repo": repositories * len(categories),
                    "category": [label for label in category_labels for _ in repositories],
                    "count": [count for values in counts for count in values],
                },
                x="repo", hue="category", weights="count", stat="count",
                discrete=True, multiple="stack", hue_order=category_labels[::-1],
                palette={label: fill for _, label, fill, _, _ in categories},
                shrink=0.72, alpha=1, linewidth=0, legend=False, ax=ax,
            )

            for (_, _, _, color, _), bars, values in zip(categories, ax.containers, counts):
                # Label only segments tall enough to accommodate their counts.
                labels = [f"{count:,}" if count >= minimum_label else "" for count in values]
                ax.bar_label(bars, labels=labels, label_type="center",
                             color=color,
                             fontsize=9, fontweight="bold")

            for position, total in enumerate(totals):
                if split and not candidate_subtotal:
                    label = f"{total:,} tests"
                else:
                    label = f"{total:,}" if all_metrics else f"{total:,} selected"
                details = []
                if len(categories) > 1:
                    for (_, _, _, color, short_label), values in zip(categories, counts):
                        count = values[position]
                        if 0 < count < minimum_label:
                            details.append((color if color != normal_color else "#262626",
                                            f"{count:,} {short_label}"))
                details.reverse()
                if candidate_subtotal:
                    repo = repositories[position]
                    details.append(("#46535A", f"{statistics[repo]['test_candidates']:,} tests"))
                for offset, (color, detail) in enumerate(details):
                    ax.annotate(detail, (position, total), xytext=(0, 5 + 11 * offset),
                                textcoords="offset points", ha="center", va="bottom",
                                fontsize=9, fontweight="bold",
                                color=color,
                                bbox={"facecolor": "white", "edgecolor": "none", "pad": 0.5} if split else None)
                total_color = "#262626"
                if len(categories) == 1 and total > 0 and categories[0][3] != normal_color:
                    total_color = categories[0][3]
                ax.annotate(label, (position, total), xytext=(0, 5 + 11 * len(details)),
                            textcoords="offset points", ha="center", va="bottom",
                            fontsize=9, fontweight="bold", color=total_color)

            ax.set_title("Test files", fontsize=15, fontweight="bold", pad=42)
            ax.set_ylabel("Files")
            ax.set_xlabel("")
            ax.set_ylim(0, maximum * (1.31 if split else 1.20))
            ax.yaxis.set_major_formatter(StrMethodFormatter("{x:,.0f}"))
            ax.tick_params(axis="x", rotation=90)
            for tick in ax.get_xticklabels():
                tick.set_horizontalalignment("center")
            ax.grid(axis="x", visible=False)
            ax.set_axisbelow(True)
            ax.legend(ax.containers, category_labels, loc="lower center",
                      bbox_to_anchor=(0.5, 1.015), ncol=len(categories),
                      frameon=False, fontsize=10)
            sns.despine(ax=ax, left=True)

        if output_path is not None:
            path = Path(output_path)
            path.parent.mkdir(parents=True, exist_ok=True)
            fig.savefig(path, format="png", dpi=220, bbox_inches="tight")

        print(f"[MatchTreeSitter] Test files chart generated in {perf_counter() - start:.3f}s", flush=True)
        return fig

    @staticmethod
    def graph_test_functions(
        statistics: Mapping[str, int],
        output_path: str | Path | None = None
    ) -> "Figure":
        """
            Plot the number of candidate test functions in fully parsed files.

            :param statistics: Repository names mapped to candidate function counts.
            :param output_path: Optional path for saving the chart as PNG.
            :return: Matplotlib Figure containing the chart.
        """
        start = perf_counter()
        from matplotlib import pyplot as plt
        from matplotlib.ticker import StrMethodFormatter
        import seaborn as sns

        if not statistics:
            raise ValueError("At least one repository is required for the graph.")
        repositories = list(statistics)
        counts = list(statistics.values())
        if any(count < 0 for count in counts):
            raise ValueError("Test function counts must not be negative.")

        with sns.axes_style("whitegrid"), sns.plotting_context("notebook"):
            palette = sns.color_palette(MatchTreeSitter.GRAPH_PALETTE)
            fig, ax = plt.subplots(figsize=(max(8, 1.7 * len(repositories)), 6.8),
                                   layout="constrained")
            sns.barplot(x=repositories, y=counts, order=repositories, errorbar=None,
                        width=0.72, color=palette[1], saturation=1, ax=ax)
            bars = ax.containers[0]
            ax.bar_label(bars, labels=[f"{count:,}" for count in counts], padding=5,
                         fontsize=9, fontweight="bold")
            ax.set_title("Candidate test functions by repository", fontsize=15,
                         fontweight="bold", pad=12)
            ax.set_ylabel("Test functions")
            ax.set_xlabel("")
            ax.set_ylim(0, (max(counts) or 1) * 1.20)
            ax.yaxis.set_major_formatter(StrMethodFormatter("{x:,.0f}"))
            ax.tick_params(axis="x", rotation=90)
            for tick in ax.get_xticklabels():
                tick.set_horizontalalignment("center")
            ax.grid(axis="x", visible=False)
            ax.set_axisbelow(True)
            sns.despine(ax=ax, left=True)

        if output_path is not None:
            path = Path(output_path)
            path.parent.mkdir(parents=True, exist_ok=True)
            fig.savefig(path, format="png", dpi=220, bbox_inches="tight")

        print(f"[MatchTreeSitter] Test functions chart generated in {perf_counter() - start:.3f}s", flush=True)
        return fig

    @classmethod
    def graph_results(
        cls,
        statistics: Mapping[str, ScanStatistics],
        *,
        draw_files: bool = True,
        draw_functions: bool = False,
        draw_test_candidates: bool = True,
        draw_other_parsed: bool = True,
        draw_parse_errors: bool = True,
        draw_incomplete_artifacts: bool = True,
        output_dir: str | Path | None = None
    ) -> dict[str, "Figure"]:
        """
            Draw the requested charts from precomputed repository summaries.

            :param statistics: Repository names mapped to scan summaries.
            :param draw_files: Whether to draw file classification counts.
            :param draw_functions: Whether to draw candidate test function counts.
            :param draw_test_candidates: Include candidate test files.
            :param draw_other_parsed: Include other successfully parsed files.
            :param draw_parse_errors: Include unresolved parse errors.
            :param draw_incomplete_artifacts: Include incomplete fixtures/templates.
            :param output_dir: Optional directory for chart PNG files.
            :return: Selected figures under the keys files and functions.
        """
        figures: dict[str, "Figure"] = {}
        directory = Path(output_dir) if output_dir is not None else None
        if draw_files:
            figure = cls.graph_test_files(
                {repo: summary["files"] for repo, summary in statistics.items()},
                directory / "test_file_counts.png" if directory is not None else None,
                draw_test_candidates=draw_test_candidates,
                draw_other_parsed=draw_other_parsed,
                draw_parse_errors=draw_parse_errors,
                draw_incomplete_artifacts=draw_incomplete_artifacts
            )
            if figure is not None:
                figures["files"] = figure
        if draw_functions:
            figures["functions"] = cls.graph_test_functions(
                {repo: summary["test_functions"] for repo, summary in statistics.items()},
                directory / "test_function_counts.png" if directory is not None else None
            )
        return figures
