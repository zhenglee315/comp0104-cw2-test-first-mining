"""Vic-derived single-target Python filename Baseline for the Wilson RQ1 cohort.

Candidate modules and selected tests come from the existing pinned analysis;
this module neither changes discovery nor promotes a filename guess to a
verified assertion target. The rules adapt Vic/scripts/mine.py's ordered
matching (including its relative-layout tie break), with an import guard on
the final truncation rule. The shared history tracer supplies Git timing.
"""
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping
from pathlib import PurePosixPath
import ast
import json
import re
import subprocess

from .git_remote import git_object_env
from .tools_history import GitFileHistory


class NameBaseline:
    """Name-first Baseline: at most one heuristic module per selected Python file."""

    RULES = ("same_name", "test_init", "name_as_path", "drop_last_word")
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
        match = self._choose(self._names.get(name, ()), place, "same_name", layouts)
        if match:
            return match
        if name == "init":
            match = self._choose(
                {module for module in self._initializers if place in self._places[module][1]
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
        return self._choose(candidates, place, "name_as_path", layouts)

    def _imported_modules(self, test, source):
        """Collect only uniquely resolved, explicitly named imports (not checked behavior)."""
        if not source:
            return set()
        try:
            tree = ast.parse(source, filename=test)
        except (SyntaxError, ValueError, RecursionError, UnicodeError):
            return set()
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    paths = self.import_modules.get(alias.name, ())
                    if len(paths) == 1:
                        imported.add(paths[0])
            elif isinstance(node, ast.ImportFrom):
                # Prefer an exactly indexed imported submodule, otherwise the
                # explicitly named base. Do not resolve to an arbitrary shorter
                # package prefix if the named base is itself unavailable.
                if node.level:
                    parents = PurePosixPath(test).parents
                    if node.level > len(parents):
                        continue
                    directory = parents[node.level - 1]
                    base = directory / (node.module or "").replace(".", "/")

                    def candidates(name):
                        path = base / name if name else base
                        return self._module_set.intersection({str(path) + ".py", str(path / "__init__.py")})
                else:
                    def candidates(name):
                        qualified = ".".join(part for part in (node.module, name) if part)
                        return self.import_modules.get(qualified, ())

                for alias in node.names:
                    if alias.name == "*":
                        continue
                    matches = candidates(alias.name) or candidates("")
                    if len(matches) == 1:
                        imported.update(matches)
        return imported

    def _truncated(self, test, source):
        name = self._test_name(test)
        place = self._test_place(test)
        layouts = self._project_layouts(test)
        imports = self._imported_modules(test, source)
        shorter = name
        while "_" in shorter:
            shorter = shorter.rsplit("_", 1)[0]
            if not shorter:
                break
            # A truncation candidate must pass the explicit import guard.
            match = self._choose(set(self._names.get(shorter, ())) & imports, place, "drop_last_word", layouts)
            if match:
                return match
        return self._result("unmatched", reason="No ordered filename rule with sufficient layout/import evidence.")

    def match(self, test: str, source: str | bytes | None = None):
        """Return the first successful ordered name rule, an ambiguity, or no link."""
        match = self._first_three(test)
        return match if match is not None else self._truncated(test, source)

    def collect(self, analysis, selections):
        """Resolve and time one link per pinned test; aggregate each mode separately."""
        selected = sorted({p for files in selections.values() for p in files})
        links = {}
        pending = []
        for test in selected:
            match = self._first_three(test)
            if match is not None:
                links[test] = match
            elif "_" in self._test_name(test):
                pending.append(test)
            else:
                links[test] = self._result("unmatched", reason="No filename candidate.")
        sources = dict(analysis._read_sources(pending, analysis._test_blobs))
        for test in pending:
            links[test] = self._truncated(test, sources.get(test))
        paths = {path for test, link in links.items() if link["link_status"] == "linked"
                 for path in (test, link["module_path"])}
        history = analysis._control.trace_files(sorted(paths)) if paths else {}
        for test, link in links.items():
            if link["link_status"] == "linked":
                module = link["module_path"]
                link.update(analysis._module_timing(history[test], history[module], test, module))
        same = {test: link for test, link in links.items() if link.get("timing") == "Same"}
        if same:
            LocalPRTiming(analysis._control.repo_path).annotate(same, history)
        return {mode: self._summary(links[p] for p in paths) for mode, paths in selections.items()}, links

    @classmethod
    def _summary(cls, links):
        count, timing, rules, pr = Counter(), Counter(), Counter(), Counter()
        for link in links:
            count[link["link_status"]] += 1
            if link["link_status"] == "linked":
                rules[link["link_rule"]] += 1
                label = link["timing"].lower().replace(" ", "_")
                timing[label] += 1
                if label == "same":
                    pr[link.get("pr", {}).get("timing", "unavailable")] += 1
        return {"schemaVersion": 1, "selected": sum(count.values()),
                **{k: count[k] for k in cls.LINK_STATUSES},
                **{k: timing[k] for k in cls.TIMINGS},
                "rule_counts": {k: rules[k] for k in cls.RULES},
                "pr": {k: pr[k] for k in LocalPRTiming.OUTCOMES}}


class LocalPRTiming:
    """Supplemental timing for locally available squash PRs; never fetch or rewrite Same.

    A local PR ref is not itself evidence that it corresponds to a squash.
    Require one unambiguous ref, ancestor base, and identical final tree before
    tracing both paths from the shared history helper. Inconclusive refs remain
    unavailable. PR-level timing is never substituted for Git-level timing.
    """

    OUTCOMES = ("before", "same", "after", "unclear", "unavailable")
    _PR_NUMBER = re.compile(r"\(#([0-9]+)\)\s*$")
    _LOCAL_REF = re.compile(r"refs/(?:pr/([0-9]+)|pull/([0-9]+)/head)")

    def __init__(self, repo_path):
        self.repo_path = str(repo_path)
        self.refs = defaultdict(set)
        try:
            for line in self._git("for-each-ref", "--format=%(refname) %(objectname)", "refs/pr", "refs/pull").splitlines():
                name, _, sha = line.partition(" ")
                found = self._LOCAL_REF.fullmatch(name)
                if found:
                    self.refs[found[1] or found[2]].add(sha)
        except (RuntimeError, subprocess.SubprocessError):
            pass

    def _git(self, *args):
        result = subprocess.run(["git", "-C", self.repo_path, *args], capture_output=True,
                                env=git_object_env(False))
        if result.returncode:
            raise RuntimeError(result.stderr.decode("utf-8", errors="replace").strip())
        return result.stdout.decode("utf-8", errors="replace").strip()

    def _ancestor(self, earlier, later):
        result = subprocess.run(["git", "-C", self.repo_path, "merge-base", "--is-ancestor", earlier, later],
                                capture_output=True, env=git_object_env(False))
        if result.returncode not in (0, 1):
            raise RuntimeError("Local PR ancestry is unavailable.")
        return result.returncode == 0

    def _head(self, squash):
        line = self._git("show", "-s", "--format=%s%n%P", squash).splitlines()
        parents = line[1].split() if len(line) == 2 else ()
        number = self._PR_NUMBER.search(line[0]) if line else None
        if len(parents) != 1 or not number:
            return None, None, "No uniquely identifiable single-parent squash PR."
        refs = self.refs.get(number[1], ())
        if len(refs) != 1:
            return None, None, "No unique matching local PR head ref."
        head, = refs
        base, = parents
        if head == squash or self._git("rev-parse", head + "^{tree}") != self._git("rev-parse", squash + "^{tree}"):
            return None, None, "Local PR final tree does not match the squash commit."
        if not self._ancestor(base, head) or self._ancestor(squash, head):
            return None, None, "Local PR head does not prove a distinct history from the squash parent."
        return head, base, ""

    def annotate(self, same, history):
        grouped = defaultdict(list)
        for test, link in same.items():
            link["pr"] = {"timing": "unavailable", "reason": "No local PR refs."}
            if self.refs:
                grouped[link["test_add_commit"]].append((test, link))
        for squash, pairs in grouped.items():
            try:
                head, base, reason = self._head(squash)
                if not head:
                    for _, link in pairs:
                        link["pr"]["reason"] = reason
                    continue
                pairs = [(test, link, history[test]["origin_path"], history[link["module_path"]]["origin_path"])
                         for test, link in pairs]
                paths = sorted({path for _, _, t, m in pairs for path in (t, m) if path})
                trace = GitFileHistory(self.repo_path, head, allow_fetch=False)
                pr_history = trace.trace_files(paths)
                for _, link, t_path, m_path in pairs:
                    t = pr_history.get(t_path, {}).get("sha")
                    m = pr_history.get(m_path, {}).get("sha")
                    if not t or not m or not all(trace._is_ancestor(base, tip) and base != tip
                                                  and trace._is_ancestor(tip, head) for tip in (t, m)):
                        link["pr"]["reason"] = "Both introductions inside the verified local PR could not be established."
                        continue
                    link["pr"] = {"timing": trace.compare_additions(t, m).lower(),
                                  "test_add_commit": t, "module_add_commit": m,
                                  "head": head, "base": base,
                                  "reason": "Verified local PR head tree and both introductions within PR history."}
            except (ValueError, RuntimeError, subprocess.SubprocessError):
                # Missing local objects, unverifiable history or invalid refs
                # are not evidence of an ordering. Leave the main result Same.
                for item in pairs:
                    link = item[1]
                    if link.get("pr", {}).get("timing") == "unavailable":
                        link["pr"]["reason"] = "Local PR history could not be verified."


def attach_name_baseline(analysis, selections, summaries, rows, *, test_folders=(), source_folders=()):
    """Attach a separate method's counts/audit rows without changing assertion results."""
    baseline = NameBaseline(analysis._module_blobs, import_modules=analysis.modules,
                            test_folders=test_folders, source_folders=source_folders)
    results, links = baseline.collect(analysis, selections)
    for mode, summary in summaries.items():
        summary["rq1_name_baseline"] = results[mode]
    for row in rows:
        row["name_baseline"] = json.dumps(links[row["test_path"]], sort_keys=True)
