"""Vic-derived single-target Python naming/code Baseline for the Wilson RQ1 cohort.

Candidate modules and selected tests come from the existing pinned analysis;
this module neither changes discovery nor promotes a filename guess to a
verified assertion target. The rules adapt Vic/scripts/mine.py's ordered
matching (including its relative-layout tie break), with an import guard on
the final truncation rule and a static imported-module similarity fallback.
The shared history tracer supplies Git timing. No project code is executed.
"""
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping
from difflib import SequenceMatcher
from pathlib import PurePosixPath
import json

from tree_sitter_language_pack import get_parser

from .performance_metrics import timed
from .rq1_pr_timing import PRTimingSummary, PR_OUTCOMES


class NameBaseline:
    """Name-first Baseline: at most one heuristic module per selected Python file."""

    NAME_RULES = ("same_name", "test_init", "name_as_path", "drop_last_word")
    RULES = (*NAME_RULES, "similar_name")
    TIMINGS = ("before", "same", "after", "unclear", "history_unresolved")
    LINK_STATUSES = ("linked", "ambiguous", "unmatched", "unsupported")
    _TEST_DIRS = {"tests", "test", "__tests__", "spec", "specs"}
    _SUITE_DIRS = {"unit", "unit_tests", "integration", "integration_tests", "system", "system_tests",
                   "e2e", "e2e_tests"}
    _SOURCE_DIRS = {"src", "python", "lib"}

    def __init__(self, module_paths: Iterable[str], *,
                 test_folders: Iterable[str] = (), source_folders: Iterable[str] = (),
                 import_modules: Mapping[str, tuple[str, ...]] | None = None):
        self.modules = tuple(sorted({p for p in module_paths if PurePosixPath(p).suffix == ".py"}))
        self._module_set = frozenset(self.modules)
        self.test_roots = self._roots(test_folders)
        self.source_roots = self._roots(source_folders)
        self.import_modules = import_modules or {}
        self._parser = None
        # A real src/ boundary is evidence of an independent physical project.
        # A directory named tests alone is not: Spark's colocated Python tests,
        # for example, live in packages without a corresponding src/ boundary.
        self._source_projects = set()
        self._module_projects = {}
        for path in self.modules:
            project, boundary = self._physical_project(PurePosixPath(path).parent.parts)
            self._module_projects[path] = project
            if project and boundary == "src":
                self._source_projects.add(project)
        for root in self.source_roots:
            project, boundary = self._physical_project(root)
            if project and boundary == "src":
                self._source_projects.add(project)
        self._names = defaultdict(set)
        self._paths = defaultdict(set)
        self._places = {}
        self._directories = {}
        self._initializers = set()
        package_dirs = {PurePosixPath(path).parent.parts for path in self.modules if path.endswith("/__init__.py")}
        for path in self.modules:
            file = PurePosixPath(path)
            directory = file.parent.parts
            package = file.name == "__init__.py"
            symbol = (directory if package else (*directory, file.stem))
            name = symbol[-1] if symbol else None
            if name:
                self._names[name].add(path)
            for i in range(len(symbol)):
                self._paths[symbol[i:]].add(path)
            places = self._source_places(directory, package_dirs)
            # A package's tests may sit alongside the package or inside it.
            # Only its inside location is suitable for the test_init rule.
            if package:
                self._initializers.add(path)
                self._places[path] = (places | {place[:-1] for place in places if place}, places)
            else:
                self._places[path] = (places, places)
            # Retain full physical directory paths for project-local layout
            # evidence in a monorepo, where global relative names can collide.
            self._directories[path] = (directory, directory[:-1]) if package and directory else (directory,)

    @staticmethod
    def _roots(roots):
        if isinstance(roots, str):
            raise ValueError("Baseline roots must be an iterable of repository-relative paths, not a string.")
        normalized = set()
        for root in roots or ():
            path = PurePosixPath(root)
            if path.is_absolute() or ".." in path.parts:
                raise ValueError("Baseline roots must be repository-relative.")
            normalized.add(path.parts)
        return tuple(sorted(normalized, key=lambda p: (-len(p), p)))

    @staticmethod
    def _relative(directory, roots):
        for root in roots:  # longest configured root wins
            if directory[:len(root)] == root:
                return directory[len(root):]
        return None

    @staticmethod
    def _physical_project(parts):
        for index, part in enumerate(parts):
            if part in {"src", "tests"}:
                return parts[:index], part
        return (), None

    def _allowed(self, test, candidates):
        project, _ = self._physical_project(PurePosixPath(test).parent.parts)
        if project not in self._source_projects:
            return set(candidates)
        # Restrict both filename and code candidates to the same physical
        # project; the repository-wide import index and helper counts remain
        # unchanged. A global namesake is not an eligible candidate here.
        return {path for path in candidates if self._module_projects.get(path) == project}

    def _test_place(self, test):
        directory = PurePosixPath(test).parent.parts
        relative = self._relative(directory, self.test_roots)
        if relative is not None:
            return relative
        # Unconfigured roots: conventional test directories or colocated tests.
        for i in range(len(directory) - 1, -1, -1):
            if directory[i].lower() in self._TEST_DIRS:
                return directory[i + 1:]
        return directory

    def _source_places(self, directory, package_dirs):
        relative = self._relative(directory, self.source_roots)
        if relative is not None:
            return {relative}
        # Standard layout hints when the caller has no corresponding source root.
        # Every alternative remains a hint; equal best locations are ambiguous.
        places = {directory}
        for i, component in enumerate(directory):
            if component.lower() in self._SOURCE_DIRS:
                places.add(directory[i + 1:])
        for i in range(1, len(directory) + 1):
            prefix = directory[:i]
            if prefix in package_dirs and prefix[:-1] not in package_dirs:
                places.add(directory[i:])
        return places

    def _project_layouts(self, test):
        """A conventional test directory identifies a physical subproject.

        E.g. component/tests/unit/pkg/feature becomes project=component,
        relative= pkg/feature; pkg/feature/tests becomes project=pkg/feature,
        relative=(). The checked source must be inside that same project.
        A root-level tests folder supplies no independent project identity.
        """
        parts = PurePosixPath(test).parent.parts
        layouts = []
        for index, component in enumerate(parts):
            if index and component.lower() in self._TEST_DIRS | self._SUITE_DIRS:
                relative = parts[index + 1:]
                if component.lower() in self._TEST_DIRS and relative and relative[0].lower() in self._SUITE_DIRS:
                    relative = relative[1:]
                layouts.append((parts[:index], relative))
        return sorted(layouts, key=lambda x: -len(x[0]))

    def _project_rank(self, layouts, module, *, inside=False):
        """Prefer a verified physical project and corresponding directory.

        Colocated tests must mirror their parent package. A conventional source
        root ('src', 'python', 'lib') can introduce an extra import namespace;
        require an exact nonempty relative suffix within that same project.
        For empty suffixes, require an exact configured/default source root
        location or a directly colocated source file, not any descendant.
        """
        directories = self._directories[module][:1] if inside else self._directories[module]
        for project, place in layouts:
            for directory in directories:
                if directory[:len(project)] != project:
                    continue
                relative = directory[len(project):]
                if relative == place:
                    return len(project)
                configured = self._relative(directory, self.source_roots)
                if configured == place:
                    return len(project)
                if relative and relative[0].lower() in self._SOURCE_DIRS:
                    if place and len(relative) > len(place) and relative[-len(place):] == place:
                        return len(project)
        return -1

    @staticmethod
    def _test_name(test):
        file = PurePosixPath(test)
        if file.suffix != ".py":
            return None
        stem = file.stem
        if stem.startswith("test_"):
            return stem[len("test_"):] or None
        if stem.endswith("_test"):
            return stem[:-len("_test")] or None
        return None

    @staticmethod
    def _result(status, *, rule=None, candidates=(), module=None, reason=""):
        return {"link_status": status, "link_rule": rule,
                "module_path": module, "candidate_paths": sorted(candidates), "reason": reason}

    def _choose(self, candidates, place, rule, layouts=()):
        candidates = set(candidates)
        if not candidates:
            return None
        if len(candidates) == 1:
            module = next(iter(candidates))
        else:
            ranks = {module: self._project_rank(layouts, module, inside=rule == "test_init") for module in candidates}
            best = max(ranks.values())
            same_place = ({module for module, rank in ranks.items() if rank == best} if best >= 0
                          else {module for module in candidates if place in self._places[module][0]})
            if rule == "name_as_path" and not same_place:
                same_place = {module for module in candidates
                              if any(directory[:len(place)] == place for directory in self._places[module][1])}
            if len(same_place) != 1:
                return self._result("ambiguous", rule=rule, candidates=candidates,
                                    reason="Several candidates remain; no uniquely corresponding relative folder.")
            module = next(iter(same_place))
        return self._result("linked", rule=rule, candidates=candidates, module=module,
                            reason="Unique filename/layout candidate; not an assertion-verified target.")

    def _first_three(self, test):
        if PurePosixPath(test).suffix != ".py":
            return self._result("unsupported", reason="This Baseline covers Python test files only.")
        name = self._test_name(test)
        if not name:
            return self._result("unmatched", reason="The test has no test_*.py or *_test.py Baseline name.")
        place = self._test_place(test)
        layouts = self._project_layouts(test)
        match = self._choose(self._allowed(test, self._names.get(name, ())), place, "same_name", layouts)
        if match:
            return match
        if name == "init":
            match = self._choose(
                {module for module in self._allowed(test, self._initializers) if place in self._places[module][1]
                 or self._project_rank(layouts, module, inside=True) >= 0},
                place, "test_init", layouts)
            if match:
                return match
        words = name.split("_")
        candidates = set()
        for i in range(1, len(words)):
            if not all(words[:i]):
                continue
            candidates.update(self._paths.get((*words[:i], "_".join(words[i:])), ()))
        return self._choose(self._allowed(test, candidates), place, "name_as_path", layouts)

    def _import_paths(self, test, module, name=None, level=0):
        """Resolve exact explicit imports uniquely; never choose an arbitrary prefix."""
        if level:
            parents = PurePosixPath(test).parents
            if level > len(parents):
                return set()
            base = parents[level - 1] / module.replace(".", "/")

            def candidates(member):
                path = base / member if member else base
                return self._module_set.intersection({str(path) + ".py", str(path / "__init__.py")})
        else:
            def candidates(member):
                qualified = ".".join(part for part in (module, member) if part)
                # Test/namespace package markers in the index can also make
                # this name ambiguous. Do not drop them before checking unique.
                return set(self.import_modules.get(qualified, ()))

        return (candidates(name) or candidates("")) if name is not None else candidates("")

    def _code_facts(self, test, source):
        """Read static imports and calls without importing or executing target code.

        As in Vic, a call is attributed to its longest imported dotted-name
        prefix; this is lexical evidence, not a resolved Python call graph.
        Only complete import nodes supply evidence, even if another part of
        the test has a parse error; wildcard imports remain unsupported.
        """
        facts = {"imports": set(), "calls": Counter(), "parse_has_error": None}
        if source is None:
            return facts
        if isinstance(source, str):
            # RepoControl decodes Git blobs with surrogateescape. Recover their
            # original bytes, including a non-UTF-8 source or comment byte.
            source = source.encode("utf-8", errors="surrogateescape")
        if self._parser is None:
            self._parser = get_parser("python")
        root = self._parser.parse(source).root_node
        facts["parse_has_error"] = root.has_error

        def text(node):
            return "".join(source[node.start_byte:node.end_byte].decode("utf-8", "replace").split()) if node else ""

        def called(node):
            parts = []
            while node is not None and node.type == "attribute":
                parts.append(text(node.child_by_field_name("attribute")))
                node = node.child_by_field_name("object")
            return ".".join([text(node), *reversed(parts)]) if node is not None and node.type == "identifier" else None

        bindings = defaultdict(set)
        calls = Counter()
        stack = [root]
        while stack:
            node = stack.pop()
            if node.type in {"import_statement", "import_from_statement"}:
                if node.has_error:
                    continue
                from_import = node.type == "import_from_statement"
                module = text(node.child_by_field_name("module_name")) if from_import else ""
                level = len(module) - len(module.lstrip("."))
                module = module.lstrip(".")
                for item in node.children_by_field_name("name"):
                    name = text(item.child_by_field_name("name")) if item.type == "aliased_import" else text(item)
                    local = text(item.child_by_field_name("alias")) if item.type == "aliased_import" else name
                    if not name or name == "*":
                        continue
                    paths = self._import_paths(test, module, name, level) if from_import else self._import_paths(test, name)
                    if len(paths) == 1 and paths <= self._module_set:
                        facts["imports"].update(paths)
                        bindings[local].update(paths)
                continue
            if node.type == "call" and not node.has_error:
                name = called(node.child_by_field_name("function"))
                if name:
                    calls[name] += 1
            stack.extend(reversed(node.named_children))

        for call, count in calls.items():
            parts = call.split(".")
            for i in range(len(parts), 0, -1):
                local = ".".join(parts[:i])
                if local in bindings:
                    # An ambiguous alias is not a reason to guess its target.
                    paths = bindings[local]
                    if len(paths) == 1:
                        facts["calls"][next(iter(paths))] += count
                    break
        return facts

    def _truncated(self, test, imports):
        name = self._test_name(test)
        place = self._test_place(test)
        layouts = self._project_layouts(test)
        shorter = name
        while "_" in shorter:
            shorter = shorter.rsplit("_", 1)[0]
            if not shorter:
                break
            # Like Vic, choose by name/layout FIRST. If the first truncation
            # with any candidates is ambiguous or fails the import guard,
            # stop the name rules rather than skip to a shorter name.
            match = self._choose(self._allowed(test, self._names.get(shorter, ())), place, "drop_last_word", layouts)
            if match:
                if match["link_status"] == "linked" and match["module_path"] not in imports:
                    return self._result("unmatched", rule="drop_last_word", candidates=match["candidate_paths"],
                                        reason=f"Truncation found {match['module_path']}, but no unique explicit import of it.")
                return match
        return self._result("unmatched", reason="No ordered filename rule with sufficient layout/import evidence.")

    @staticmethod
    def _similarity(test_name, path):
        module = PurePosixPath(path)
        name = module.parent.name if module.name == "__init__.py" else module.stem
        return round(SequenceMatcher(None, test_name, name).ratio(), 2)

    def _match_facts(self, test, facts, helpers):
        imports = facts["imports"]
        first = self._first_three(test)
        if first is None:
            first = self._truncated(test, imports)
        result = first.copy()
        candidates = []
        removed_helpers = []
        name = self._test_name(test)
        if first["link_status"] != "linked" and name:
            allowed = self._allowed(test, imports)
            removed_helpers = sorted(allowed & helpers)
            candidates = [{"module_path": path, "calls": facts["calls"][path],
                           "name_similarity": self._similarity(name, path)}
                          for path in sorted(allowed - helpers)]
            # Path sort is deterministic and max keeps the first equal key.
            best = max(candidates, key=lambda item: (item["name_similarity"], item["calls"]), default=None)
            if best and best["name_similarity"] >= .60:
                result = self._result("linked", rule="similar_name", module=best["module_path"],
                                      candidates=[item["module_path"] for item in candidates],
                                      reason="Most similar explicitly imported non-helper module; not an assertion-verified target.")
            elif best:
                result["reason"] += f" Code fallback: no similar name (best {best['module_path']} {best['name_similarity']:.2f})."
            elif removed_helpers:
                result["reason"] += " Code fallback: all eligible imports are common helpers."
            elif facts["parse_has_error"] is None:
                result["reason"] += " Code fallback: test source is unavailable."
            else:
                result["reason"] += " Code fallback: no uniquely resolved eligible imported module."
        module = result["module_path"]
        result.update(
            imports_module=(module in imports) if module and facts["parse_has_error"] is not None else None,
            candidates=candidates, former_name_status=first["link_status"], former_name_rule=first["link_rule"],
            former_name_reason=first["reason"], former_name_candidates=first["candidate_paths"],
            excluded_helper_paths=removed_helpers, parse_has_error=facts["parse_has_error"],
        )
        return result

    def match(self, test: str, source: str | bytes | None = None):
        """Match one test in isolation, without estimating a cohort helper share."""
        facts = self._code_facts(test, source if PurePosixPath(test).suffix == ".py" else None)
        return self._match_facts(test, facts, set())

    def collect(self, analysis, selections, *, pr_timing=None):
        """Resolve and time one link per pinned test; aggregate each mode separately."""
        selected = sorted({p for files in selections.values() for p in files})
        python = [test for test in selected if PurePosixPath(test).suffix == ".py"]
        # Read the union once and aggregate helper counts across this repository,
        # never per mode. Even tests linked by name inform the helper threshold.
        facts = {test: self._code_facts(test, source)
                 for test, source in analysis._read_sources(python, analysis._test_blobs)}
        empty = {"imports": set(), "calls": Counter(), "parse_has_error": None}
        imported_by = Counter(path for evidence in facts.values() for path in evidence["imports"])
        helpers = {path for path, count in imported_by.items() if count * 10 > len(python)}
        links = {test: self._match_facts(test, facts.get(test, empty), helpers) for test in selected}
        paths = {path for test, link in links.items() if link["link_status"] == "linked"
                 for path in (test, link["module_path"])}
        history = analysis._control.trace_files(sorted(paths)) if paths else {}
        for test, link in links.items():
            if link["link_status"] == "linked":
                module = link["module_path"]
                link.update(analysis._module_timing(history[test], history[module], test, module))
        if pr_timing is not None:
            pr_timing.annotate(link for link in links.values() if link["link_status"] == "linked")
            for link in links.values():
                timing = link.get("pr_adjusted_timing")
                link["pr_adjusted_file_timing"] = (
                    timing if timing in {"Before", "Same", "After", "Unclear"} else "Unresolved")
        return {mode: self._summary((links[p] for p in paths), include_pr_timing=pr_timing is not None)
                for mode, paths in selections.items()}, links

    @classmethod
    def _summary(cls, links, *, include_pr_timing=False):
        count, timing, rules, pr = Counter(), Counter(), Counter(), Counter()
        adjusted = PRTimingSummary() if include_pr_timing else None
        for link in links:
            count[link["link_status"]] += 1
            if link["link_status"] == "linked":
                rules[link["link_rule"]] += 1
                label = link["timing"].lower().replace(" ", "_")
                timing[label] += 1
                if label == "same":
                    pr[link.get("pr", {}).get("timing", "unavailable")] += 1
                if adjusted is not None:
                    adjusted.add_pair(link)
            if adjusted is not None:
                adjusted.add_file(link["pr_adjusted_file_timing"])
        summary = {"schemaVersion": 2, "selected": sum(count.values()),
                   **{k: count[k] for k in cls.LINK_STATUSES},
                   **{k: timing[k] for k in cls.TIMINGS},
                   "rule_counts": {k: rules[k] for k in cls.RULES},
                   "pr": {k: pr[k] for k in PR_OUTCOMES}}
        if adjusted is not None:
            summary["pr_timing"] = adjusted.as_dict()
        return summary


@timed("baseline")
def attach_name_baseline(analysis, selections, summaries, rows, *, test_folders=(), source_folders=(), pr_timing=None):
    """Attach a separate method's counts/audit rows without changing assertion results."""
    baseline = NameBaseline(analysis._module_blobs, import_modules=analysis.modules,
                            test_folders=test_folders, source_folders=source_folders)
    results, links = baseline.collect(analysis, selections, pr_timing=pr_timing)
    for mode, summary in summaries.items():
        summary["rq1_name_baseline"] = results[mode]
    for row in rows:
        row["name_baseline"] = json.dumps(links[row["test_path"]], sort_keys=True)
