# ◆—< Pack >—————————————————————————————————◆ Python
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from configparser import ConfigParser, Error as ConfigError
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from time import perf_counter
from xml.etree import ElementTree
import ast
import copy
import json
import re
import shlex
import subprocess
import sys
import tomllib

# Keep sibling imports valid when this module is run directly from an IDE or shell.
if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    __package__ = "COMMON"

from .git_remote import fetch_blob_batches, git_object_env, resolve_remote
from .git_object_reader import git_object_reader, invalidate_git_object_reader
from .performance_metrics import span, timed, counter
from .rq1_pr_timing import PRTiming, PRTimingSummary, normalize_pr_mode
from .tools_history import FileHistoryInfo, GitFileHistory
from .scope_jvm import inspect_jvm_scope
from .scope_breeze import BREEZE_RUN_TESTS
from .scope_python import classify_pytest_items, inspect_python_scope, pytest_item_policy, workflow_script_paths


class _MissingLocalBlobs(RuntimeError):
    """Required Git objects are absent and downloading them was disabled."""


def normalize_rq1_methods(methods: Iterable[str] | None = None, *, name_baseline: bool | None = None
                          ) -> tuple[str, ...]:
    """Select RQ1 methods in a stable order, retaining the legacy comparator flag."""
    supported = ("assertion", "baseline", "vic_original", "hybrid")
    if name_baseline is not None and type(name_baseline) is not bool:
        raise ValueError("name_baseline must be True or False.")
    if methods is None:
        return ("assertion", "baseline") if name_baseline else ("assertion",)
    if isinstance(methods, (str, bytes, Mapping)) or not isinstance(methods, Iterable):
        raise ValueError("Pass methods as a nonempty iterable of 'assertion', 'baseline', 'vic_original', and 'hybrid'.")
    selected = tuple(methods)
    if not selected or any(not isinstance(method, str) or method not in supported for method in selected):
        raise ValueError("Pass methods as a nonempty iterable of 'assertion', 'baseline', 'vic_original', and 'hybrid'.")
    if ({"hybrid","vic_original"} & set(selected)) and "assertion" not in selected:
        raise ValueError("Hybrid and integrated Vic Original require Assertion in the same run.")
    if name_baseline is not None and name_baseline != ("baseline" in selected):
        raise ValueError("methods and name_baseline select different naming comparators.")
    return tuple(method for method in supported if method in selected)


# ■—< CLS >———————————————————————————————————————————————————————————————————■ Repository Control
class RepoControl:
    """Provide reusable access to files and history in a local Git repository."""

    DATA_DIR = Path(__file__).resolve().parents[1] / "data"

    @classmethod
    def available_repositories(cls) -> tuple[str, ...]:
        """List locally available repository names under data/<repo>/upstream.git."""
        return tuple(sorted(path.parent.name for path in cls.DATA_DIR.glob("*/upstream.git") if path.is_dir()))

    def __init__(
        self,
        repo: str | None = None,
        repo_path: str | Path = '',
        revision: str = "HEAD",
        *,
        batch: bool = False,
        extensions: Iterable[str] | None = None,
        path_filter: Callable[[str], bool] | None = None,
        exclude_folders: Iterable[str] | None = None,
        remote: str | None = None,
        allow_fetch: bool = True,
    ):
        """
            Initialize repository access without reading Git until it is needed.

            :param repo: Repository name under the project's data/ directory.
            :param repo_path: Custom Git repository path; takes precedence over repo.
            :param revision: Git commit, branch, or tag to read.
            :param remote: Configured Git remote to use when required blobs are missing.
            :param allow_fetch: Allow downloads of missing Git objects. False reads only local objects.
            :param batch: Read selected source blobs in batches when True.
            :param extensions: Allowed file suffixes; None includes every extension.
            :param path_filter: Optional predicate for selecting repository-relative paths.
            :param exclude_folders: None detects explicit test-directory exclusions; an empty
                                    iterable disables exclusion; otherwise use only these folders.
            :raises ValueError: If neither a repository name nor a path is provided.

                                                                         ♂ Wilson 2026.12.07
        """
        if not repo and not repo_path:
            raise ValueError("Please provide a repository name or path.")

        self.repo_path = str(repo_path or (self.DATA_DIR / repo / "upstream.git"))
        self.revision = revision
        self.remote = remote
        self.allow_fetch = allow_fetch
        self.batch = batch
        self.extensions = None if extensions is None else {extension.lower() for extension in extensions}
        self.path_filter = path_filter
        self._snapshot_source: tuple[str, str, str | None, bool] | None = None
        self._snapshot_sha: str | None = None
        self._object_remote: str | None = None
        self._file_history: GitFileHistory | None = None
        self.exclude_folders = exclude_folders

    # ■—< FUNC >----------------------------------------------------------■ Git Control
    @timed("repo_git_command")
    def _git_bytes(
        self, *args: str, input: bytes | None = None, env: dict[str, str] | None = None
    ) -> bytes:
        """Run Git without altering file contents or translating line endings."""
        if not self.allow_fetch or (self.remote is not None and env is None):
            env = git_object_env(self.allow_fetch, env)
        return subprocess.run(
            ["git", "-C", str(self.repo_path), *args],
            input=input, capture_output=True, check=True, env=env
        ).stdout

    def _git(self, *args: str) -> str:
        """Decode Git output as UTF-8 while preserving original bytes."""
        return self._git_bytes(*args).decode("utf-8", errors="surrogateescape")

    @property
    def repo_name(self) -> str:
        """Derive the repository name from a bare clone or working copy path."""
        path = Path(self.repo_path)
        return path.parent.name if path.name == "upstream.git" else path.stem

    @property
    def source_key(self) -> tuple[str, str, str | None, bool]:
        """Identify the configured repository, revision and object source for cache validation."""
        return str(self.repo_path), self.revision, self.remote, self.allow_fetch

    @property
    def snapshot_sha(self) -> str | None:
        """Return the pinned snapshot only when the configuration still matches."""
        return self._snapshot_sha if self.source_key == self._snapshot_source else None

    def pin_revision(self) -> str:
        """
            Resolve the configured revision once to an immutable commit SHA.
            Reuse the same snapshot until the source changes or the cache is cleared.

            :return: Commit SHA used for subsequent repository and history reads.

                                                                         ♂ Wilson 2026.12.07
        """
        snapshot = self.snapshot_sha
        if snapshot is None:
            self.clear_cache()
            if self.remote is not None:
                self._object_remote = resolve_remote(self.repo_path, self.remote)
            snapshot = self._git("rev-parse", "--verify", f"{self.revision}^{{commit}}").strip()
            self._snapshot_source = self.source_key
            self._snapshot_sha = snapshot
        return snapshot

    def clear_cache(self) -> None:
        """Release the pinned snapshot and its cached Git history."""
        self._snapshot_source = None
        self._snapshot_sha = None
        self._object_remote = None
        self._file_history = None
        self._clear_exclusion_cache()

    # ■—< FUNC >----------------------------------------------------------■ Folder Exclusion
    @staticmethod
    def normalize_exclude_folders(folders: Iterable[str] | None) -> tuple[str, ...] | None:
        """Normalize explicit Git-relative directory prefixes; never accept a root or glob."""
        if folders is None:
            return None
        if isinstance(folders, (str, bytes)):
            raise ValueError("Folder paths must be an iterable of repository-relative directories.")
        normalized = []
        for folder in folders:
            if not isinstance(folder, str):
                raise ValueError("Folder paths must be strings.")
            path = PurePosixPath(folder)
            if (path == PurePosixPath(".") or path.is_absolute() or ".." in path.parts
                    or any(char in folder for char in "\0*?[]\\")):
                raise ValueError(f"Folder paths must name directories inside the repository: {folder!r}")
            normalized.append(path.as_posix())
        return tuple(dict.fromkeys(normalized))

    @property
    def exclude_folders(self) -> tuple[str, ...] | None:
        return self._exclude_folders

    @exclude_folders.setter
    def exclude_folders(self, folders: Iterable[str] | None) -> None:
        self._exclude_folders = self.normalize_exclude_folders(folders)
        self._clear_exclusion_cache()

    def _clear_exclusion_cache(self) -> None:
        self._exclusion_rules = None
        self._exclusion_notes: list[str] = []
        self._exclusion_report = None
        self._item_policy = {}
        self._config_unavailable = False
        self._unresolved_rule = False

    def _base_report(self) -> dict:
        mode = ("automatic" if self.exclude_folders is None
                else "manual" if self.exclude_folders else "disabled")
        return {"mode": mode, "folders": [], "skipped_files": 0, "notes": []}

    @property
    def exclusion_report(self) -> dict:
        """Return the last selection's evidence/counts, independently of mutable internals."""
        if self._snapshot_source is not None and self.snapshot_sha is None:
            return self._base_report()
        return copy.deepcopy(self._exclusion_report or self._base_report())

    @staticmethod
    def _inside(path: str, folder: str) -> bool:
        return path.startswith(folder + "/")

    def _apply_exclusions(self, paths, rules: dict, notes: list[str]):
        """Filter path/value pairs and count eligible files skipped, including overlaps once."""
        report = self._base_report()
        report["notes"] = list(notes)
        entries = {target: dict(rule, folder=target, skipped_files=0) for target, rule in rules.items()}
        report["folders"] = list(entries.values())
        for path, value in paths:
            normalized = PurePosixPath(path).as_posix()
            if self._supports_path(normalized):
                # Directory ancestors and evidenced single files can both match.
                parts = normalized.split("/")
                matched = False
                if entries:
                    for index in range(1, len(parts) + 1):
                        item = entries.get("/".join(parts[:index]))
                        if not item:
                            continue
                        file_rule = item.get("kind") == "file"
                        if (file_rule and index == len(parts)) or (not file_rule and index < len(parts)):
                            item["skipped_files"] += 1
                            matched = True
                if matched:
                    report["skipped_files"] += 1
                else:
                    yield path, value
        if self.exclude_folders is None:
            if self._config_unavailable:
                report["status"] = "incomplete_evidence"
            elif not entries:
                report["status"] = "unresolved_rule" if self._unresolved_rule else "no_supported_rule"
            else:
                report["status"] = "applied" if report["skipped_files"] else "no_eligible_match"
        elif entries:
            unmatched = sum(row["skipped_files"] == 0 for row in entries.values())
            report["status"] = ("no_eligible_match" if unmatched == len(entries)
                                else "partial_match" if unmatched else "applied")
        else:
            report["status"] = "disabled"
        self._exclusion_report = report
        lines = [f"[RepoControl] {self.repo_name}: folder exclusion ({report['mode']})",
                 *(f"  Excluded: {item['folder']} | {item['skipped_files']:,} files | "
                   f"{item['source']} | {item['reason']}" for item in report["folders"] if item.get("kind") != "file"),
                 *(["  File-specific rules and their sources are recorded in the exclusion report."]
                   if any(item.get("kind") == "file" for item in entries.values()) else []),
                 f"  Skipped {report['skipped_files']:,} eligible source files in total.",
                 *(f"  Note: {note}" for note in notes)]
        print("\n".join(lines), flush=True)

    def _manual_rules(self) -> dict:
        return {folder: {"source": "exclude_folders", "reason": "Manual folder exclusion"}
                for folder in self.exclude_folders or ()}

    def filter_contents(self, contents: Iterable[tuple[str | Path, str | bytes]]):
        """Filter externally supplied source pairs without accessing Git."""
        notes = (["Automatic configuration detection unavailable for custom source contents; "
                  "retained eligible files."] if self.exclude_folders is None else [])
        self._config_unavailable = self.exclude_folders is None
        yield from self._apply_exclusions(contents, self._manual_rules(), notes)

    def pytest_items(self, path, content, *, match_filename=None):
        """Annotate retained Python tests while their pinned source is already in memory."""
        if not self._item_policy:
            return {}
        return classify_pytest_items(path, content, self._item_policy, match_filename=match_filename)

    def _selected_blobs(self, extensions: set[str] | None = None) -> list[tuple[str, str]]:
        blobs = list(self._tree_blobs())
        if self.exclude_folders is None:
            if self._exclusion_rules is None:
                self._exclusion_rules, self._exclusion_notes = self._detect_exclusions(blobs)
            rules, notes = self._exclusion_rules, self._exclusion_notes
        else:
            rules, notes = self._manual_rules(), []
        eligible = ((path, oid) for path, oid in blobs
                    if extensions is None or PurePosixPath(path).suffix.lower() in extensions)
        return list(self._apply_exclusions(eligible, rules, notes))

    @staticmethod
    def _literal_folder(value: str, base: PurePosixPath) -> str | None:
        """Return a concrete repo-relative path, or None for a dynamic/glob expression."""
        if not isinstance(value, str) or any(char in value for char in "$*?[]{}\\"):
            return None
        path = PurePosixPath(value)
        if not value.strip() or path.is_absolute() or ".." in path.parts:
            return None
        folder = base / path
        return folder.as_posix() if folder != PurePosixPath(".") else None

    @staticmethod
    def _is_test_root(folder: str) -> bool:
        """Avoid interpreting broad production roots as exclusive test directories."""
        return any(re.fullmatch(r"(?:test|tests|spec|specs|[\w-]+[_-]tests?|tests?[_-][\w-]+)", part.lower())
                   for part in PurePosixPath(folder).parts)

    def _makefile_rules(self, source: str, text: str, dirs: set[str]) -> dict:
        """Recognize literal pytest --ignore arguments in ordinary/unit test recipes."""
        base = PurePosixPath(source).parent
        target = False
        commands = []
        # Keep the starting line of continued Make recipes for the evidence log.
        lines = iter(enumerate(text.splitlines(), 1))
        for number, line in lines:
            while line.endswith("\\"):
                next_line = next(lines, None)
                if next_line is None:
                    break
                line = line[:-1] + next_line[1].lstrip()
            if not line.startswith("\t"):
                if line.strip() and not line.lstrip().startswith("#"):
                    names = line.split(":", 1)[0].split() if ":" in line else []
                    target = any(name.lower().replace("_", "-") in {
                        "test", "tests", "unit", "unit-test", "unit-tests", "test-unit", "test-units"
                    } for name in names)
                continue
            if not target or "pytest" not in line:
                continue
            try:
                tokens = shlex.split(line.strip().lstrip("@+-"), comments=True)
            except ValueError:
                commands.append({})
                continue
            if "pytest" not in tokens or any(t in {";", "&&", "||", "|"} for t in tokens):
                commands.append({})
                continue
            index = tokens.index("pytest")
            # Literal runner or common wrappers only; never interpret echo/cd/eval.
            if any(not (re.fullmatch(r"\$\([\w-]+\)|\$\{[\w-]+\}", t)
                        or re.fullmatch(r"python(?:3(?:\.\d+)?)?", t)
                        or t in {"uv", "poetry", "pipenv", "run", "-m", "exec"})
                   for t in tokens[:index]):
                commands.append({})
                continue
            roots, ignored = set(), {}
            marker, possible_option_value = None, False
            args = iter(tokens[index + 1:])
            for arg in args:
                if possible_option_value and not arg.startswith("-"):
                    possible_option_value = False
                    continue
                possible_option_value = False
                if arg == "--ignore" or arg.startswith("--ignore="):
                    value = next(args, "") if arg == "--ignore" else arg.split("=", 1)[1]
                    folder = self._literal_folder(value, base)
                    if folder in dirs:
                        ignored[folder] = {"source": f"{source}:{number}",
                                           "reason": "Explicit pytest --ignore in test target"}
                elif arg.startswith("-m"):
                    marker = next(args, "") if arg == "-m" else arg[2:].lstrip("=")
                elif arg in {"-k", "-c", "-o", "--rootdir", "--confcutdir",
                             "--ignore-glob", "--deselect", "--basetemp", "--import-mode"}:
                    next(args, None)
                elif arg.startswith("-") and "=" not in arg and arg not in {
                    "-v", "-vv", "-q", "-qq", "-s", "-x", "--verbose", "--quiet",
                    "--disable-warnings", "--no-header", "--no-summary", "--collect-only"
                }:
                    # Unknown/plugin option may consume a path, which is not a
                    # positional test root (e.g. --cov src).
                    possible_option_value = True
                elif not arg.startswith("-"):
                    folder = self._literal_folder(arg, base)
                    if folder in dirs and self._is_test_root(folder):
                        roots.add(folder)
            if marker is not None and not re.fullmatch(
                r"unit(?:[_-]tests?)?|not\s+(?:integration|benchmark|notebook)", marker.strip()
            ):
                commands.append({})
                continue
            commands.append({folder: rule for folder, rule in ignored.items()
                             if any(self._inside(folder, root) for root in roots)})
        # If multiple recognized test invocations disagree, retain the uncertain folders.
        return ({folder: rule for folder, rule in commands[0].items()
                 if all(folder in command for command in commands[1:])} if commands else {})

    def _pytest_rules(self, source: str, text: str, dirs: set[str]) -> dict:
        """Expand literal norecursedirs within explicit testpaths or exact test descendants."""
        if source.endswith(".toml"):
            table = tomllib.loads(text).get("tool", {}).get("pytest", {})
            # Pytest supports both legacy ini_options and native TOML settings.
            options = table.get("ini_options", table)
        else:
            config = ConfigParser(interpolation=None)
            config.read_string(text)
            options = config["pytest"] if config.has_section("pytest") else {}
        def words(value):
            return shlex.split(value) if isinstance(value, str) else value if isinstance(value, list) else []
        base = PurePosixPath(source).parent
        declared_roots = {self._literal_folder(value, base) for value in words(options.get("testpaths", []))}
        roots = {folder for folder in declared_roots & dirs if self._is_test_root(folder)}
        missing_roots = (not options.get("testpaths") or
                         (declared_roots and None not in declared_roots and not declared_roots & dirs))
        result = {}
        for value in words(options.get("norecursedirs", [])):
            folder = self._literal_folder(value, base)
            if folder is None:
                continue
            for candidate in dirs:
                under_testpaths = any(self._inside(candidate, root) for root in roots) and (
                    candidate == folder or ("/" not in value and PurePosixPath(candidate).name == value)
                )
                # When testpaths is absent, or all its literal roots are absent
                # at this pin (Airflow's monorepo config declares root "tests"),
                # a qualified literal path can still identify a directory nested
                # in a clearly test-only tree. Never guess bare names or globs;
                # dynamic paths and existing non-test roots remain uncertain.
                exact_test_path = (missing_roots and "/" in value
                                   and candidate == folder
                                   and self._is_test_root(PurePosixPath(folder).parent.as_posix()))
                if under_testpaths or exact_test_path:
                    result[candidate] = {"source": source,
                                         "reason": f"Explicit pytest norecursedirs: {value}"}
        return result

    def _maven_rules(self, source: str, text: str, dirs: set[str]) -> dict:
        """Use concrete folder-wide Surefire excludes, not class/file pattern guesses."""
        root = ElementTree.fromstring(text)
        for node in root.iter():
            node.tag = node.tag.rsplit("}", 1)[-1]
        base = PurePosixPath(source).parent
        test_root = self._literal_folder(root.findtext("build/testSourceDirectory", "src/test/java").strip(), base)
        production_root = self._literal_folder(root.findtext("build/sourceDirectory", "src/main/java").strip(), base)
        if test_root is None or production_root is None:
            return {}
        result = {}
        for plugin in root.findall("build/plugins/plugin"):
            if plugin.findtext("artifactId") != "maven-surefire-plugin":
                continue
            if plugin.findall("executions/execution/configuration/excludes"):
                continue  # execution-specific overrides cannot be resolved reliably
            for exclusion in plugin.findall("configuration/excludes/exclude"):
                pattern = (exclusion.text or "").strip()
                if pattern.endswith("/**/*"):
                    value = pattern[:-5]
                elif pattern.endswith("/**"):
                    value = pattern[:-3]
                else:
                    continue
                folder = self._literal_folder(value, PurePosixPath(test_root))
                if folder in dirs and self._inside(folder, test_root) and not (
                    folder == production_root or self._inside(folder, production_root)
                    or self._inside(production_root, folder)
                ):
                    result[folder] = {"source": source, "reason": f"Surefire folder-wide exclude: {pattern}"}
        return result

    @staticmethod
    def _gradle_blocks(text: str, pattern: str):
        """Find balanced literal blocks without treating quoted braces as syntax."""
        masked = re.sub(r'"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'', lambda m: " " * len(m[0]), text)
        for match in re.finditer(pattern, text):
            start = match.end() - 1
            if masked[start] != "{" or masked[:match.start()].count("{") != masked[:match.start()].count("}"):
                continue
            depth = 0
            for offset in range(start, len(masked)):
                if masked[offset] == "{":
                    depth += 1
                elif masked[offset] == "}":
                    depth -= 1
                    if depth == 0:
                        yield match, text[start + 1:offset]
                        break

    def _gradle_rules(self, source: str, text: str, dirs: set[str]) -> dict:
        """Recognize independent, literal non-unit sourceSets without unit/main overlap."""
        # Mask comments, preserving quoted strings and offsets (not an executable Gradle parser).
        text = re.sub(r'"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'|//[^\n]*|/\*.*?\*/',
                      lambda m: m[0] if m[0][0] in "'\"" else " " * len(m[0]), text, flags=re.S)
        base = PurePosixPath(source).parent
        protected = {str(base / "src/main"), str(base / "src/test")}
        nonunit = {}
        # Direct mutations beyond these simple declarations are too ambiguous.
        if re.search(r'\bsourceSets\s*[.\[][^\n;]*srcDirs?', text, re.I):
            return {}
        for _, block in self._gradle_blocks(text, r"\bsourceSets\s*\{"):
            declarations = (r'\b(?:(?:create|register|named|getByName)\s*\(\s*["\']([\w]+)["\']\s*\)'
                            r'|([A-Za-z_]\w*))\s*\{')
            for match, body in self._gradle_blocks(block, declarations):
                name = match[1] or match[2]
                if name not in {"main", "test", "integrationTest", "integrationTests", "benchmark",
                                "benchmarkTest", "notebookTest", "notebookTests", "jmh"}:
                    continue
                values = []
                for assignment in re.finditer(r"\bsrcDirs?\s*(?:\+?=\s*)?([^\n;}]+)", body):
                    rhs = assignment[1].strip()
                    literals = re.findall(r"""['"]([^'"]+)['"]""", rhs)
                    residual = re.sub(r"""['"][^'"]+['"]""", "", rhs)
                    if not literals or residual.strip(" ,()[]\t"):
                        if name in {"main", "test"}:
                            return {}
                        values = []
                        break
                    values.extend(self._literal_folder(value, base) for value in literals)
                if None in values:
                    if name in {"main", "test"}:
                        return {}
                    continue
                if name in {"main", "test"}:
                    protected.update(values)
                else:
                    for value in values:
                        nonunit[value] = {"source": source, "reason": f"Independent Gradle {name} sourceSet"}
        return {folder: rule for folder, rule in nonunit.items() if folder in dirs and not any(
            folder == root or self._inside(folder, root) or self._inside(root, folder)
            for root in protected)}

    @staticmethod
    def _is_scope_config(path: str) -> bool:
        config = PurePosixPath(path)
        if {"fixtures", "__fixtures__", "testdata", "node_modules"} & set(config.parts[:-1]):
            return False
        if "/src/test/resources/" in "/" + path:
            return False
        if path == BREEZE_RUN_TESTS:
            return True
        if config.name in {"Makefile", "pytest.ini", ".pytest.ini", "pyproject.toml", "conftest.py", "tox.ini",
                           "pom.xml", "build.gradle", "build.gradle.kts", "settings.gradle", "settings.gradle.kts"}:
            return True
        if config.parent == PurePosixPath(".github/workflows"):
            return config.suffix in {".yml", ".yaml"}
        return "buildSrc/src/main/groovy/" in path and config.name.endswith("Plugin.groovy")

    def _read_scope_configs(self, selected, notes):
        """Read pinned configuration as data, reporting any unavailable evidence."""
        configs = {}
        if not selected:
            return configs
        oids = list(dict.fromkeys(oid for _, oid in selected))
        try:
            self._prefetch_missing(oids)
        except (subprocess.CalledProcessError, RuntimeError):
            self._config_unavailable = True
            try:
                missing = set(self._missing_blobs(oids))
                unavailable = [path for path, oid in selected if oid in missing]
                notes.append(f"Configuration unavailable: {', '.join(unavailable)}")
                selected = [(path, oid) for path, oid in selected if oid not in missing]
            except subprocess.CalledProcessError:
                notes.append("Configuration objects could not be inspected.")
                return configs
        try:
            configs.update(self._read_blobs_batch(selected))
        except (subprocess.CalledProcessError, RuntimeError) as exc:
            self._config_unavailable = True
            notes.append(f"Configuration read stopped: {exc}")
        return configs

    def _detect_exclusions(self, blobs: list[tuple[str, str]]) -> tuple[dict, list[str]]:
        """Resolve unit-suite exclusions from the same tree used for source analysis."""
        names = {"Makefile": self._makefile_rules, "pytest.ini": self._pytest_rules,
                 ".pytest.ini": self._pytest_rules,
                 "pyproject.toml": self._pytest_rules, "pom.xml": self._maven_rules,
                 "build.gradle": self._gradle_rules, "build.gradle.kts": self._gradle_rules}
        paths = {path for path, _ in blobs}
        dirs = {str(parent) for path in paths for parent in PurePosixPath(path).parents
                if parent != PurePosixPath(".")}
        priority = ("pytest.ini", ".pytest.ini", "pyproject.toml")
        selected = []
        for path, oid in blobs:
            if not self._is_scope_config(path):
                continue
            config = PurePosixPath(path)
            if config.name in priority and any(str(config.with_name(name)) in paths
                                               for name in priority[:priority.index(config.name)]):
                continue
            selected.append((path, oid))

        notes, rules = [], {}
        configs = self._read_scope_configs(selected, notes)
        scripts = workflow_script_paths(configs, paths)
        configs.update(self._read_scope_configs([(p, oid) for p, oid in blobs if p in scripts], notes))
        if self._config_unavailable:
            notes.append("Configuration missing at this revision. Retained paths because unit overrides cannot be checked.")
            return {}, notes
        provisional, _ = inspect_jvm_scope(configs, paths, provisional=True)
        java_candidates = {p for p, rule in provisional.items() if rule.get("kind") == "file"}
        configs.update(self._read_scope_configs([(p, oid) for p, oid in blobs if p in java_candidates], notes))

        def merge(found):
            for target, rule in found.items():
                if target not in dirs and target not in paths:
                    continue
                if target not in rules:
                    rules[target] = dict(rule, kind="file" if target in paths else "folder")
                elif (rule["source"], rule["reason"]) != (rules[target]["source"], rules[target]["reason"]):
                    evidence = rules[target].setdefault("also_supported_by", [])
                    if rule not in evidence:
                        evidence.append(rule)

        for path, content in configs.items():
            parser = names.get(PurePosixPath(path).name)
            if parser:
                try:
                    merge(parser(path, content, dirs))
                except (ValueError, TypeError, AttributeError, ConfigError, ElementTree.ParseError):
                    self._config_unavailable = True
                    notes.append(f"Unsupported configuration: {path}")
        found, observations = inspect_jvm_scope(configs, paths)
        merge(found)
        notes.extend(observations)
        rules, observations = inspect_python_scope(configs, paths, existing_rules=rules)
        notes.extend(observations)
        if not rules:
            # Direct runner parsing retains uncertain or contradictory ignores
            # rather than guessing, including unresolved workflow expressions.
            runner_selectors = {path for path, content in configs.items()
                                if (PurePosixPath(path).name == "tox.ini"
                                    or PurePosixPath(path).parent == PurePosixPath(".github/workflows"))
                                and re.search(r"--ignore(?:-glob)?(?:=|\s)", content)}
            self._unresolved_rule = any(
                ("ordinary pytest command could not be resolved" in note
                 and any(note.startswith(path + ":") or note.startswith(path + " [")
                         for path in runner_selectors))
                or "literal pytest ignore target" in note
                or "unsupported pytest ignore-glob" in note
                or "unquoted shell pytest ignore-glob" in note
                or ("pytest ignore-glob" in note and "exceeds the static path bound" in note)
                or "did not establish its exclusion" in note
                or "overlaps its runner ignore rule" in note
                for note in observations)
            selectors = {path for path, content in configs.items()
                         if (PurePosixPath(path).name in names or path == BREEZE_RUN_TESTS) and re.search(
                             r"--ignore(?:-glob)?(?:=|\s)|\bnorecursedirs\s*=|<excludes>|\bintegrationTest\b", content)}
            if selectors:
                self._unresolved_rule = True
                notes.append("No applicable exclusion could be established from selectors in " +
                             ", ".join(sorted(selectors)))
        self._item_policy = {} if self._config_unavailable else pytest_item_policy(configs)
        notes.append("Only evidenced exclusions applied; retained uncertain paths." if rules
                     else "No supported explicit folder exclusions found; retained uncertain files.")
        return dict(sorted(rules.items())), list(dict.fromkeys(notes))

    # ■—< FUNC >----------------------------------------------------------■ File Control
    def _tree_blobs(self, *, regular_only: bool = False,
                    symlinks: set[str] | None = None) -> Iterator[tuple[str, str]]:
        """List tracked blobs as (path, object ID), excluding Git submodules."""
        start = perf_counter()
        file_count = 0
        tree = self._git("ls-tree", "-r", "-z", "--full-tree", self.pin_revision())
        for record in tree.split("\0"):
            if not record:
                continue
            metadata, path = record.split("\t", 1)
            mode, object_type, oid = metadata.split()
            if symlinks is not None and mode == "120000":
                symlinks.add(path)
            if object_type == "blob" and (not regular_only or mode in {"100644", "100755"}):
                file_count += 1
                yield path, oid
        print(f"[RepoControl] {self.repo_name}: {file_count:,} files discovered in "
              f"{perf_counter() - start:.3f}s", flush=True)

    def get_files(self) -> list[str]:
        """
            Retrieve all repository-relative file paths at the pinned Git snapshot.

            :return: List of file paths, including names with spaces or newlines.

                                                                         ♂ Wilson 2026.12.07
        """
        return [path for path, _ in self._tree_blobs()]

    def _supports_path(self, path: str, extensions: set[str] | None = None) -> bool:
        """Apply the configured filters and any additional extension selection."""
        extension = PurePosixPath(path).suffix.lower()
        return (
            (self.extensions is None or extension in self.extensions)
            and (extensions is None or extension in extensions)
            and (self.path_filter is None or self.path_filter(path))
        )

    def files_group_path(self, code_only: bool = True) -> dict[str, list[str]]:
        """
            Group file paths by extension at the pinned Git snapshot.

            :param code_only: If True, apply the configured extensions and path filter.
                              If False, include all file paths.
            :return: Dictionary mapping file extensions to lists of file paths.

            Example output:
                {
                    ".py": ["src/main.py", "tests/test_main.py"],
                    ".java": ["src/Main.java"],
                    ".ts": ["src/index.ts"]
                }

                                                                         ♂ Wilson 2026.12.07
        """
        groups: dict[str, list[str]] = {}
        blobs = self._selected_blobs() if code_only else self._tree_blobs()
        for path, _ in blobs:
            extension = PurePosixPath(path).suffix.lower()
            groups.setdefault(extension, []).append(path)
        return groups

    def files_iter_contents(self, extensions: Iterable[str] | None = None) -> Iterator[tuple[str, str]]:
        """
            Recursively retrieve the contents of the selected repository files.

            :param extensions: Additional suffix filter; None uses the configured selection.
            :return: Iterator yielding (file path, file content).

                                                                         ♂ Wilson 2026.12.07
        """
        if self.batch:
            yield from self.files_iter_contents_batch(extensions=extensions)
            return

        selected_extensions = None if extensions is None else {extension.lower() for extension in extensions}
        env = git_object_env(self.allow_fetch)
        for path, oid in self._selected_blobs(selected_extensions):
            try:
                data = self._git_bytes("cat-file", "blob", oid, env=env)
            except subprocess.CalledProcessError:
                self._prefetch_missing([oid])
                data = self._git_bytes("cat-file", "blob", oid, env=env)
            yield path, data.decode("utf-8", errors="surrogateescape")

    # ■—< FUNC >----------------------------------------------------------■ Batch File Control
    def _missing_blobs(self, oids: Sequence[str]) -> list[str]:
        """Check object availability without triggering individual lazy fetches."""
        if not oids:
            return []
        with git_object_reader(self.repo_path) as reader:
            return [oid for oid, kind in zip(oids, reader.check(oids), strict=True) if kind == "missing"]

    def _prefetch_missing(self, oids: Sequence[str]) -> None:
        """Add only missing selected blobs to a partial clone's local object store."""
        missing = self._missing_blobs(oids)
        if not missing:
            return
        if not self.allow_fetch:
            raise _MissingLocalBlobs(
                f"{self.repo_name} at {self.pin_revision()}: {len(missing)} required Git blobs "
                f"missing locally (first: {missing[0]}). Rerun with allow_fetch=True to download them."
            )

        if self._object_remote is None:
            self._object_remote = resolve_remote(self.repo_path, self.remote)
        if self._object_remote is None:
            raise RuntimeError(f"No configured Git remote can supply {len(missing)} missing blobs in {self.repo_path}")
        try:
            fetch_blob_batches(self.repo_path, self._object_remote, missing, check=True)
        finally:
            # Git may have received a new pack (even on a partial failure).
            # Reading is always offline and pack acquisition is explicit.
            invalidate_git_object_reader(self.repo_path)

        remaining = self._missing_blobs(missing)
        if remaining:
            raise RuntimeError(f"Git did not supply {len(remaining)} selected blobs")

    def files_iter_contents_batch(self, extensions: Iterable[str] | None = None) -> Iterator[tuple[str, str]]:
        """
            Read the selected repository blobs using a shared Git batch-reader process.
            Bulk-fetch missing source blobs in partial clones without updating refs.

            :param extensions: Additional suffix filter; None uses the configured selection.
            :return: Iterator yielding (file path, file content).

                                                                         ♂ Wilson 2026.12.07
        """
        selected_extensions = None if extensions is None else {extension.lower() for extension in extensions}
        selected = self._selected_blobs(selected_extensions)
        if not selected:
            return

        # Duplicate contents can have multiple paths; fetch each object only once.
        self._prefetch_missing(list(dict.fromkeys(oid for _, oid in selected)))
        yield from self._read_blobs_batch(selected)

    def _read_blobs_batch(self, selected: Sequence[tuple[str, str]]) -> Iterator[tuple[str, str]]:
        """Read known-present blobs, including configuration files outside source extensions."""
        if not selected:
            return
        with git_object_reader(self.repo_path) as reader:
            for path, oid in selected:
                yield path, reader.read_blob(oid, path).decode("utf-8", errors="surrogateescape")

    # ■—< FUNC >----------------------------------------------------------■ Git History
    @property
    def file_history(self) -> GitFileHistory | None:
        """Return the cached history helper for the pinned snapshot, if initialized."""
        return self._file_history if self.snapshot_sha is not None else None

    @timed("git_history")
    def trace_files(self, paths: Iterable[str]) -> dict[str, FileHistoryInfo]:
        """
            Trace repository files back to their identifiable introduction commits.
            Reuse the history index and results for the same immutable snapshot.

            :param paths: Repository-relative file paths to trace.
            :return: Dictionary mapping file paths to commit information.

                                                                         ♂ Wilson 2026.12.07
        """
        requested = list(paths)
        if not requested:
            return {}
        start = perf_counter()
        snapshot = self.pin_revision()
        if self._file_history is None:
            self._file_history = GitFileHistory(self.repo_path, snapshot, remote=self.remote,
                                                allow_fetch=self.allow_fetch)
        history = self._file_history.trace_files(requested)
        print(f"[RepoControl] Git history traced for {len(history):,} files in "
              f"{perf_counter() - start:.3f}s", flush=True)
        return history

    def trace_file(self, path: str) -> FileHistoryInfo:
        """
            Trace one repository file using the cached history index.

            :param path: Repository-relative file path.
            :return: Introduction commit information for the file.
        """
        return self.trace_files([path])[path]


# ■—< CLS >———————————————————————————————————————————————————————————————————■ Repository Test Analysis
@dataclass
class _TestModuleMatch:
    status: str
    targets: list[str]
    candidates: list[str]
    evidence: list[dict]
    complete: bool
    reason: str


class RepoTestAnalysis:
    """Link selected test assertions to production modules and compare their Git additions."""

    MATCH_LABELS = {
        "Matched": "Single", "Multiple modules": "Multiple", "Ambiguous": "Ambiguous",
        "Unmatched": "Unmatched", "Review required": "Review required",
    }
    FILE_TIMINGS = ("After", "Same", "Before", "Unclear", "Mixed", "Unresolved")
    TIMING_FIELDS = (
        "rq1_known_origins", "rq1_history_unresolved", "rq1_before", "rq1_same", "rq1_after", "rq1_unclear",
        "rq1_file_before", "rq1_file_same", "rq1_file_after", "rq1_file_unclear",
        "rq1_file_mixed", "rq1_file_unresolved", "rq1_pair_before", "rq1_pair_same",
        "rq1_pair_after", "rq1_pair_unclear", "rq1_pair_history_unresolved", "rq1_timing_by_match",
    )
    SUMMARY_FIELDS = (
        "rq1_cohort", "rq1_status", "rq1_selected", "rq1_matched", "rq1_multiple_modules",
        "rq1_unmatched", "rq1_ambiguous", "rq1_review_required", "rq1_unsupported_language",
        *TIMING_FIELDS, "rq1_git_evidence_files", "rq1_git_incomplete_files",
        "rq1_target_basis", "rq1_snapshot_baseline",
    )
    PAIR_FIELDS = (
        "repo", "snapshot_sha", "mode", "test_path", "match_status", "module_paths",
        "candidate_paths", "evidence", "test_add_commit", "module_add_commit", "timing", "history_note",
        "match_reason", "target_evidence_complete", "module_results", "file_timing", "file_timing_reason",
        "target_basis", "origin_test_path", "origin_test_commit", "snapshot_match_status",
        "snapshot_module_paths", "snapshot_file_timing", "snapshot_module_results", "subsequent_target_evidence",
        "pr_adjusted_file_timing", "snapshot_pr_adjusted_file_timing",
    )
    _NON_PRODUCTION_DIRS = {"test", "tests", "__tests__", "spec", "specs", "docs", "example", "examples",
                            "example_dags", "fixture", "fixtures", "test_data", "testdata",
                            "integration", "integration_tests"}
    _SOURCE_FAMILIES = {
        ".py": "python", ".java": "jvm", ".scala": "jvm",
        ".js": "web", ".jsx": "web", ".ts": "web", ".tsx": "web",
    }
    _PYTHON_BUILD_FILES = {"pyproject.toml", "setup.py", "setup.cfg", "hatch.toml", ".gitignore", ".hgignore"}

    def __init__(self, repo_name: str, repo_path: str | Path, revision: str = "HEAD",
                 *, test_paths: Iterable[str] | None = None, remote: str | None = None,
                 allow_fetch: bool = True,
                 production_include_folders: Iterable[str] = (), auto_detect_production_modules: bool = False):
        """
            Index production modules and selected tests at a fixed revision.

            :param repo_name: Repository name used in reports.
            :param repo_path: Git working copy or bare repository.
            :param revision: Commit or ref to resolve once for evidence and history.
            :param remote: Configured Git remote for missing source and history blobs.
            :param allow_fetch: Allow missing source and history objects to be downloaded.
            :param test_paths: Explicit test candidates from the source scan. If omitted,
                               discover candidates using conventional test filenames.
            :param production_include_folders: Repository-relative folders whose own path
                components may cross a non-production directory. Nested directory and
                filename exclusions still apply beneath each included folder.
            :param auto_detect_production_modules: Recover individual directory-filtered Python
                modules supported by wheel selection and a production caller at this commit.
        """
        from .rq1_python import index_python_modules
        from .tools_match import MatchTreeSitter

        self.repo_name = repo_name
        folders = RepoControl.normalize_exclude_folders(production_include_folders) or ()
        self.production_include_folders = folders
        include_prefixes = sorted((PurePosixPath(folder).parts for folder in folders), key=len, reverse=True)
        self._control = RepoControl(repo_path=repo_path, revision=revision, remote=remote, allow_fetch=allow_fetch)
        self.revision = self._control.pin_revision()
        self.cohort = "retained_test_paths" if test_paths is not None else "filename_test_candidates"
        self.tests: dict[str, str] = {
            name: self._test_stem(PurePosixPath(name)) or PurePosixPath(name).stem
            for name in (test_paths or ())
        }
        self._test_blobs = {}
        self._fixture_blobs = {}
        self._gradle_blobs = {}
        self._module_blobs = {}
        self._packaging_blobs = {}
        self._modules_by_stem = defaultdict(list)
        self.auto_detect_production_modules = auto_detect_production_modules
        self.recovered_production_modules = {}
        build_blobs = {}
        directory_filtered_python = {}
        symlinks = set() if auto_detect_production_modules else None
        package_markers = []
        for name, oid in self._control._tree_blobs(regular_only=True, symlinks=symlinks):
            path = PurePosixPath(name)
            if path.name.endswith((".gradle", ".gradle.kts")):
                self._gradle_blobs[name] = oid
            if path.name in {"pyproject.toml", "setup.py", "setup.cfg"}:
                package_markers.append(name)
                self._packaging_blobs[name] = oid
            if auto_detect_production_modules and path.name in self._PYTHON_BUILD_FILES:
                build_blobs[name] = oid
            if not MatchTreeSitter.supports_path(name):
                continue
            if path.name == "conftest.py":
                self._fixture_blobs[name] = oid
            stem = self._test_stem(path)
            if name in self.tests or (test_paths is None and stem):
                self.tests.setdefault(name, stem or path.stem)
                self._test_blobs[name] = oid
                continue
            if stem or path.name in {"conftest.py", "setup.py"}:
                continue
            if (auto_detect_production_modules and path.suffix == ".py"
                    and self._in_non_production_directory(path, [])):
                directory_filtered_python[name] = oid
            if self._in_non_production_directory(path, include_prefixes):
                continue
            self._module_blobs[name] = oid
        if auto_detect_production_modules and directory_filtered_python:
            from .rq1_production import recover_python_production

            # A manual exception can admit a target, but cannot vouch for another target.
            ordinary_python = {p for p in self._module_blobs
                               if p.endswith(".py") and p not in directory_filtered_python}
            sources = self._module_blobs | directory_filtered_python | build_blobs
            # Symlink names may shadow an import or override build settings. Their
            # contents are unavailable as evidence in the pinned regular-file tree.
            build_paths = build_blobs.keys() | {p for p in symlinks if PurePosixPath(p).name in self._PYTHON_BUILD_FILES}
            filtered_paths = directory_filtered_python.keys() | {p for p in symlinks if p.endswith(".py")}
            recovered = recover_python_production(
                ordinary_python, filtered_paths, build_paths, lambda paths: self._read_sources(paths, sources),
            )
            for name, evidence in recovered.items():
                if name not in self._module_blobs:
                    self._module_blobs[name] = directory_filtered_python[name]
                    self.recovered_production_modules[name] = {**evidence, "snapshot_sha": self.revision}
        for name in self._module_blobs:
            self._modules_by_stem[self._family(name), PurePosixPath(name).stem].append(name)
        self.modules = index_python_modules(
            [name for name in self._module_blobs if self._family(name) == "python"] + package_markers)
        for path, evidence in self.recovered_production_modules.items():
            # Hatch can collapse a nonstandard package root when building the wheel.
            alias = evidence["module_name"]
            self.modules[alias] = tuple(sorted({*self.modules.get(alias, ()), path}))

    def _add_declared_python_roots(self):
        """Use setuptools' explicit source directory even inside a nested regular package."""
        from .rq1_python import add_setuptools_packages, setuptools_find_root, uses_configured_setuptools

        configs = [p for p in self._packaging_blobs if PurePosixPath(p).name == "setup.cfg"]
        declared = {}
        for path, source in self._read_sources(configs, self._packaging_blobs):
            root = setuptools_find_root(path, source)
            if root:
                declared[PurePosixPath(path).parent] = root
        neighbors = {str(parent / name) for parent in declared for name in ("setup.py", "pyproject.toml")}
        contents = dict(self._read_sources(neighbors & self._packaging_blobs.keys(), self._packaging_blobs))
        roots = [root for parent, root in declared.items()
                 if uses_configured_setuptools(contents.get(str(parent / "setup.py"), ""),
                                               contents.get(str(parent / "pyproject.toml"), ""))]
        add_setuptools_packages(self.modules, self._module_blobs, roots)

    @classmethod
    def _in_non_production_directory(cls, path: PurePosixPath, include_prefixes: list[tuple[str, ...]]) -> bool:
        directories = path.parts[:-1]
        for prefix in include_prefixes:  # Longest first, so nested exceptions are honored.
            if directories[:len(prefix)] == prefix:
                directories = directories[len(prefix):]
                break
        return any(part.lower() in cls._NON_PRODUCTION_DIRS for part in directories)

    @classmethod
    def _family(cls, path):
        extension = PurePosixPath(path).suffix.lower()
        return cls._SOURCE_FAMILIES.get(extension, extension)

    @staticmethod
    def _test_stem(path):
        """Infer a production filename hint, independent of the repository."""
        stem = re.sub(r"^(?:test[_-]|Test(?=[A-Z_]))", "", path.stem)
        stem = re.sub(r"(?:[_.-](?:test|spec)|Tests?|Suite|Spec)$", "", stem)
        return stem if stem and stem != path.stem else None

    # ■—< FUNC >----------------------------------------------------------■ Assertion Evidence
    @staticmethod
    def assertion_targets(source: str | bytes, test_path: str, modules: dict[str, tuple[str, ...]],
                          inherited_fixtures=None, *, state_writers=None) -> dict:
        """Trace checked values and expected-exception calls to production modules at one snapshot.

        Each named test maps to its assertion evidence. An empty module on a row marks a
        check that needs review. Bare imports and unasserted setup calls supply no link.
        """
        from .rq1_python import bind_import, dotted, fixture_scope, qualified, resolve_symbol, static_imports

        try:
            tree = ast.parse(source)
        except (SyntaxError, ValueError, UnicodeError, RecursionError):
            return {}

        def observed(node, aliases, values):
            if isinstance(node, ast.Name):
                return values.get(node.id, set())
            if isinstance(node, (ast.Attribute, ast.Subscript)):
                return observed(node.value, aliases, values)
            if isinstance(node, ast.Call):
                parts = dotted(node.func).split(".")
                if len(parts) == 2 and parts[0] in bound_fixtures:
                    constructor = bound_fixtures[parts[0]][0]
                    target = resolve_symbol(constructor, modules)
                    if target:
                        path, symbol = target
                        return {(path, symbol + "." + parts[1], parts[0])}
                subject = resolve_symbol(qualified(node.func, aliases), modules)
                if subject:
                    return {(*subject, "")}
                if isinstance(node.func, ast.Attribute):
                    return observed(node.func.value, aliases, values)
                if isinstance(node.func, ast.Name) and node.func.id in {"len", "abs", "sorted", "list", "tuple"}:
                    if node.func.id not in aliases and node.func.id not in values and len(node.args) == 1:
                        return observed(node.args[0], aliases, values)
                return set()
            if isinstance(node, ast.Compare):
                sides = [observed(side, aliases, values) for side in [node.left, *node.comparators]]
                subjects = set().union(*sides)
                if not sides[0] and subjects and not isinstance(node.left, ast.Constant):
                    return set()
                # Both sides may call production code to construct an expected value.
                return subjects if len({p for p, _, _ in subjects if p}) <= 1 else set()
            if isinstance(node, (ast.BoolOp, ast.BinOp, ast.UnaryOp, ast.Tuple, ast.List)):
                subjects = set()
                for child in ast.iter_child_nodes(node):
                    if isinstance(child, ast.expr) and not isinstance(child, ast.Constant):
                        subjects.update(observed(child, aliases, values) or {("", "", "")})
                return subjects
            return set()

        def written_names(statement):
            return {node.id for node in ast.walk(statement)
                    if isinstance(node, ast.Name) and isinstance(node.ctx, (ast.Store, ast.Del))}

        global_aliases = static_imports(tree.body, test_path)
        fixtures = dict(inherited_fixtures or {})
        local_scope = fixture_scope(tree.body, test_path, global_aliases)
        if "*" in local_scope:
            fixtures.clear()
        fixtures.update(local_scope)
        class_fixtures = {}

        def may_override_fixture(decorators):
            for dec in decorators:
                value = qualified(dec.func if isinstance(dec, ast.Call) else dec, global_aliases)
                if not value.startswith("pytest.mark.") or value == "pytest.mark.parametrize":
                    return True
            return False

        result = {}
        test_nodes = [(node, "") for node in tree.body]
        for container in tree.body:
            if isinstance(container, ast.ClassDef) and (
                container.name.startswith("Test") or container.bases and (
                    container.name.endswith(("Test", "TestCase")) or
                    any(dotted(base).endswith("TestCase") for base in container.bases)
                )
            ):
                prefix = container.name + "."
                class_fixtures[prefix] = fixtures | fixture_scope(container.body, test_path, global_aliases)
                if container.bases or may_override_fixture(container.decorator_list) or "*" in class_fixtures[prefix]:
                    # Inherited or decorated classes can supply unmodelled fixture overrides.
                    class_fixtures[prefix] = {}
                test_nodes.extend((node, prefix) for node in container.body)
        for test, prefix in test_nodes:
            if not isinstance(test, (ast.FunctionDef, ast.AsyncFunctionDef)) or not test.name.startswith("test"):
                continue
            if any(qualified(dec.func if isinstance(dec, ast.Call) else dec, global_aliases) == "pytest.fixture"
                   for dec in test.decorator_list):
                continue
            name = prefix + test.name
            aliases, values, evidence = global_aliases.copy(), {}, []
            layer = class_fixtures.get(prefix, fixtures)
            # Pytest parametrization and other decorators can replace a fixture argument.
            positional = test.args.posonlyargs + test.args.args
            required = positional[:len(positional) - len(test.args.defaults)]
            fixture_args = {p.arg for p in required if p in test.args.args}
            fixture_args.update(p.arg for p, default in zip(test.args.kwonlyargs, test.args.kw_defaults)
                                if default is None)
            if prefix and positional:
                fixture_args.discard(positional[0].arg)
            bound_fixtures = {arg: layer[arg] for arg in fixture_args if layer.get(arg)}
            if may_override_fixture(test.decorator_list) or "pytestmark" in local_scope or "pytestmark" in layer:
                bound_fixtures.clear()
            assignments = written_names(test)
            if bound_fixtures:
                for node in ast.walk(test):
                    if isinstance(node, ast.alias):
                        bound_fixtures.pop(node.asname or node.name.split(".")[0], None)
                    elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and node is not test:
                        bound_fixtures.pop(node.name, None)
                    elif isinstance(node, ast.ExceptHandler):
                        bound_fixtures.pop(node.name, None)
            for local in assignments:
                bound_fixtures.pop(local, None)
            # Local arguments and assignments shadow module imports throughout the function.
            local_names = assignments | {arg.arg for arg in ast.walk(test.args) if isinstance(arg, ast.arg)}
            for local in local_names:
                aliases.pop(local, None)
                values[local] = set()

            def record(node, subjects):
                for path, symbol, fixture in sorted(subjects or {("", "", "")}):
                    row = {"module": path, "function": name, "line": node.lineno, "symbol": symbol}
                    if fixture:
                        _, source_path, line = bound_fixtures[fixture]
                        row.update(fixture=fixture, fixture_path=source_path, fixture_line=line,
                                   fixture_constructor=symbol.rsplit(".", 1)[0])
                    if not path and len(subjects) > 1:
                        row["reason"] = "Unresolved assertion operand"
                    evidence.append(row)

            def is_raises(node):
                return (isinstance(node, ast.Call) and
                        (qualified(node.func, aliases) == "pytest.raises" or
                         dotted(node.func) in {"self.assertRaises", "self.assertRaisesRegex"}))

            patched = False
            for call in (n for n in ast.walk(test) if isinstance(n, ast.Call)):
                target = qualified(call.func, aliases)
                if (target in {"unittest.mock.patch", "mock.patch"} or
                        target.startswith(("unittest.mock.patch.", "mock.patch.")) or
                        dotted(call.func) in {"monkeypatch.setattr", "mocker.patch", "mocker.patch.object"}):
                    patched = True
                    break
            for index, statement in enumerate(test.body):
                if isinstance(statement, (ast.Import, ast.ImportFrom)):
                    bind_import(statement, aliases, test_path)
                elif isinstance(statement, (ast.Assign, ast.AnnAssign)):
                    found = observed(statement.value, aliases, values)
                    targets = statement.targets if isinstance(statement, ast.Assign) else [statement.target]
                    for target in targets:
                        for local in written_names(target):
                            aliases.pop(local, None)
                            values[local] = found if isinstance(target, ast.Name) else set()
                elif isinstance(statement, ast.Assert):
                    subjects = observed(statement.test, aliases, values)
                    record(statement, subjects)
                    if state_writers is not None and not patched and index and len(subjects) == 1:
                        from .rq1_python_state import nominate

                        probe = nominate(statement.test, test.body, index, aliases, modules)
                        if probe:
                            state_writers.append((evidence[-1], probe))
                elif isinstance(statement, ast.Expr) and isinstance(statement.value, ast.Call):
                    call = statement.value
                    if is_raises(call):
                        at = 2 if dotted(call.func).endswith("Regex") else 1
                        target = resolve_symbol(qualified(call.args[at], aliases), modules) if len(call.args) > at else None
                        record(call, {(*target, "")} if target else set())
                    elif dotted(call.func).startswith("self.assert") and call.args:
                        subjects = observed(call.args[0], aliases, values)
                        if len(call.args) >= 2 and dotted(call.func) in {
                            "self.assertEqual", "self.assertAlmostEqual", "self.assertNotEqual",
                        } and (subjects or isinstance(call.args[0], ast.Constant)):
                            subjects = subjects | observed(call.args[1], aliases, values)
                            if len({p for p, _, _ in subjects if p}) > 1:
                                subjects = set()
                        record(call, subjects)
                elif (isinstance(statement, ast.With) and len(statement.items) == 1 and
                      is_raises(statement.items[0].context_expr)):
                    body = statement.body
                    if len(body) == 1 and isinstance(body[0], (ast.Expr, ast.Assign, ast.AnnAssign)):
                        record(body[0], observed(body[0].value, aliases, values))
                    else:
                        record(statement, set())
                    for local in written_names(statement):
                        aliases.pop(local, None)
                        values[local] = set()
                else:
                    # Branch-dependent bindings cannot safely flow into a later assertion.
                    for node in ast.walk(statement):
                        if isinstance(node, ast.Assert) or (isinstance(node, ast.Call) and
                                (is_raises(node) or dotted(node.func).startswith("self.assert"))):
                            record(node, set())
                    for local in written_names(statement):
                        aliases.pop(local, None)
                        values[local] = set()
            if patched:
                for row in evidence:
                    row.update(module="", symbol="")
            result[name] = evidence
        return result

    def _read_sources(self, paths, blobs):
        """Read available snapshot blobs in one batch, omitting unavailable sources."""
        selected = [(p, blobs[p]) for p in sorted(paths) if p in blobs]
        if not selected:
            return
        oids = list(dict.fromkeys(oid for _, oid in selected))
        try:
            self._control._prefetch_missing(oids)
        except _MissingLocalBlobs:
            raise
        except (RuntimeError, subprocess.CalledProcessError):
            missing = set(self._control._missing_blobs(oids))
            selected = [(path, oid) for path, oid in selected if oid not in missing]
        yield from self._control._read_blobs_batch(selected)

    def _read_assertions(self, paths):
        """Check assertions for retained tests against production sources at the same revision."""
        from .rq1_python import module_symbol_head, pinned_fixture_scopes, production_bindings, resolve_symbol

        sources = defaultdict(dict)
        for path, text in self._read_sources(paths, self._test_blobs):
            sources[self._family(path)][path] = text
        tests = sources.pop("python", {})
        fixture_paths = {
            path: [candidate for parent in reversed(PurePosixPath(path).parents)
                   if (candidate := str(parent / "conftest.py")) in self._fixture_blobs]
            for path in tests
        }
        needed = {p for parents in fixture_paths.values() for p in parents}
        fixture_sources = dict.fromkeys(needed)
        fixture_sources.update(self._read_sources(needed, self._fixture_blobs))
        scopes = pinned_fixture_scopes(fixture_sources)
        assertions = {}
        state_writers = []
        for path, text in tests.items():
            fixtures = {}
            for parent in fixture_paths[path]:
                if "*" in scopes[parent]:
                    fixtures.clear()
                else:
                    fixtures.update(scopes[parent])
            assertions[path] = self.assertion_targets(text, path, self.modules, fixtures, state_writers=state_writers)
        calls = [call for methods in assertions.values() for rows in methods.values()
                 for call in rows if call["module"]]
        referenced = {call["module"] for call in calls}
        bindings = {p: production_bindings(text, p)
                    for p, text in self._read_sources(referenced, self._module_blobs)}
        # Follow a single explicit re-export, with a unique destination verified at the same pin.
        redirects = []
        for call in calls:
            path, symbol = call["module"], call["symbol"]
            head = module_symbol_head(path, symbol, self.modules)
            names, methods, imports = bindings.get(path, ((), {}, {}))
            if head in names:
                if call.get("fixture") and symbol.rsplit(".", 1)[-1] not in methods.get(head, ()):
                    call.update(module="", candidate_module=path, reason="Fixture class member unverified")
                continue
            redirected = resolve_symbol(imports.get(head, ""), self.modules)
            if redirected and not call.get("fixture") and symbol.endswith("." + head):
                redirects.append((call, redirected))
            call.update(module="", candidate_module=path, reason="Local declaration unverified")
        extra = {p for _, (p, _) in redirects} - bindings.keys()
        bindings.update((p, production_bindings(text, p)) for p, text in self._read_sources(extra, self._module_blobs))
        for call, (path, symbol) in redirects:
            if module_symbol_head(path, symbol, self.modules) in bindings.get(path, ((), {}, {}))[0]:
                call.update(module=path, symbol=symbol, reexported_from=call.pop("candidate_module"))
                del call["reason"]
        if state_writers:
            from .rq1_python_state import apply_checked_writers

            apply_checked_writers(state_writers, self.modules, lambda paths: self._read_sources(paths, self._module_blobs))
        if tests := sources.pop("jvm", {}):
            from .rq1_jvm import collect_jvm_assertions

            jvm_paths = [p for p in self._module_blobs if self._family(p) == "jvm"]
            production = dict(self._read_sources(jvm_paths, self._module_blobs))
            gradle_sources = dict(self._read_sources(self._gradle_blobs, self._gradle_blobs))
            if len(production) != len(jvm_paths) or gradle_sources.keys() != self._gradle_blobs.keys():
                gradle_sources.clear()
            assertions.update(collect_jvm_assertions(tests, production, gradle_sources=gradle_sources))
            del production
        if tests := sources.pop("web", {}):
            from .rq1_web import collect_web_assertions

            production = dict(self._read_sources(
                (path for path in self._module_blobs if self._family(path) == "web"), self._module_blobs))
            assertions.update(collect_web_assertions(tests, production))
        for family, tests in sources.items():
            for path in tests:
                assertions[path] = {"<file>": [{"module": "", "function": "<file>", "line": 0, "symbol": "",
                                               "reason": f"No assertion matcher for {family}"}]}
        return assertions

    def _match(self, test, by_method, excluded_methods):
        named = set(self._modules_by_stem.get((self._family(test), self.tests[test]), ()))
        representatives = {}
        targets = set()
        incomplete_methods = set()
        needs_review = False
        retained_methods = 0
        for method, calls in (by_method or {}).items():
            if method in excluded_methods:
                continue
            retained_methods += 1
            if not calls:
                incomplete_methods.add(method)
                representatives[(method,)] = {
                    "function": method, "module": "", "symbol": "", "line": 0,
                    "reason": "No recognized assertion in the retained test method.",
                }
            for call in calls:
                module = call["module"]
                candidate = call.get("candidate_module")
                if module:
                    targets.add(module)
                else:
                    incomplete_methods.add(method)
                    needs_review |= bool(candidate or call.get("reason"))
                    if not call.get("reason"):
                        call = {**call, "reason": "No production target resolved for this assertion."}
                if candidate:
                    named.add(candidate)
                # Keep line-specific corroboration, expected-value references and coverage gaps.
                audited_line = (call.get("line"), call.get("helper_line"), call.get("symbol"),
                                call.get("git_reference_commit")) if any(
                    field in call for field in ("git_diffs_unavailable", "git_diffs_inspected",
                                                "git_detail_status", "git_reference_commit", "git_reference_unavailable",
                                                "git_reference_edits_inspected", "helper_line", "expected_symbols",
                                                "gradle_project_dir", "writer_call_line")
                ) else None
                key = (method, module, candidate, call.get("symbol") if candidate else "",
                       call.get("reason"), call.get("fixture"), call.get("git_commit"), call.get("git_symbol"),
                       audited_line)
                representatives.setdefault(key, call)

        if len(targets) > 1:
            status, reason = "Multiple modules", "Assertions identify more than one production module."
        elif targets:
            if incomplete_methods:
                status, reason = "Review required", "One module identified with unresolved assertion evidence."
            else:
                status, reason = "Matched", "All analyzed test methods resolve to one production module."
        elif not retained_methods or needs_review:
            status, reason = "Review required", "The retained methods lack sufficient verifiable target evidence."
        elif len(named) > 1:
            status, reason = "Ambiguous", "Several candidate modules remain without a verified target."
        elif named:
            status, reason = "Review required", "A candidate exists without a verified link to the checked behavior."
        else:
            status, reason = "Unmatched", "No verified target or candidate module found."
        return _TestModuleMatch(status, sorted(targets), sorted(named), list(representatives.values()),
                                bool(targets) and not incomplete_methods, reason)

    @staticmethod
    def _file_timing(match, modules):
        """Aggregate verified edges once per test file, preserving incomplete evidence."""
        labels = {edge["timing"] for edge in modules}
        if len(labels & {"Before", "Same", "After"}) > 1:
            return "Mixed", "Verified modules have different introduction orderings."
        if not match.complete:
            return "Unresolved", match.reason if len(match.targets) < 2 else "Additional targets may be unresolved."
        if "History unresolved" in labels:
            return "Unresolved", "Git history supplies insufficient evidence to order at least one verified pair."
        if "Unclear" in labels:
            return "Unclear", "At least one verified pair has known origins on incomparable Git branches."
        return labels.pop(), "Every verified module has this ordering and target evidence is complete."

    def _module_timing(self, test_origin, module_origin, test_path, module_path):
        test_sha = test_origin["sha"] or ""
        module_sha = module_origin["sha"] or ""
        edge = {"module_path": module_path, "test_add_commit": test_sha, "module_add_commit": module_sha,
                "test_origin_path": test_origin.get("origin_path") or "",
                "module_origin_path": module_origin.get("origin_path") or "",
                "timing": "History unresolved", "history_note": f"Test: {test_origin['note']} Module: {module_origin['note']}"}
        if test_sha and module_sha:
            edge["timing"] = self._control.file_history.compare_additions(test_sha, module_sha)
        elif test_sha or module_sha:
            path = module_path if test_sha else test_path
            known_origin = test_sha or module_sha
            parent = self._control.file_history.presence_before(path, known_origin)
            if parent:
                edge["timing"] = "After" if test_sha else "Before"
                edge["order_witness"] = {"commit": parent, "path": path, "known_origin": known_origin}
                edge["history_note"] += (f" {path} was a regular file in parent {parent} of {known_origin}"
                                         " and remained at that path through the pinned single-parent chain.")
        return edge

    # ■—< FUNC >----------------------------------------------------------■ RQ1 Comparison
    @classmethod
    def compare_modes(cls, repo_name, repo_path, revision, retained_paths, include_pairs=False,
                      include_timing=True, remote: str | None = None, production_include_folders: Iterable[str] = (),
                      auto_detect_production_modules: bool = False, target_basis: str = "snapshot",
                      allow_fetch: bool = True, name_baseline: bool | None = None,
                      name_baseline_test_folders: Iterable[str] = (),
                      name_baseline_source_folders: Iterable[str] = (),
                      methods: Iterable[str] | None = None, known_test_paths: Iterable[str] = (),
                      pr_mode: str = "local", rq1_cache_dir=None, vic_history_fetch=False):
        """Analyze retained tests without treating known out-of-scope tests as production."""
        selections = {
            mode: paths if isinstance(paths, Mapping) else
            dict.fromkeys((path for path in paths if cls._test_stem(PurePosixPath(path))), ())
            for mode, paths in retained_paths.items()
        }
        candidates = {path for paths in selections.values() for path in paths} | set(known_test_paths)
        with span("snapshot_index"):
            analysis = cls(repo_name, repo_path, revision, test_paths=candidates, remote=remote, allow_fetch=allow_fetch,
                           production_include_folders=production_include_folders,
                           auto_detect_production_modules=auto_detect_production_modules)
        return analysis.compare(
            selections, include_pairs=include_pairs, include_timing=include_timing, target_basis=target_basis,
            name_baseline=name_baseline, name_baseline_test_folders=name_baseline_test_folders,
            name_baseline_source_folders=name_baseline_source_folders, methods=methods, pr_mode=pr_mode,
            rq1_cache_dir=rq1_cache_dir, vic_history_fetch=vic_history_fetch)

    def compare(self, retained_paths: Mapping, *, include_pairs: bool = False, include_timing: bool = True,
                target_basis: str = "snapshot", name_baseline: bool | None = None,
                name_baseline_test_folders: Iterable[str] = (), name_baseline_source_folders: Iterable[str] = (),
                methods: Iterable[str] | None = None, pr_mode: str = "local", rq1_cache_dir=None, vic_history_fetch=False):
        """
            Compare test files against the full production index at the pinned revision.

            :param retained_paths: Mode to retained paths, or a mapping of path to qualified
                                   test definitions excluded from that particular mode.
            :param include_pairs: Return an audit row per selected file and mode alongside totals.
            :param include_timing: Report file/edge timing. Detailed audit rows always include timing.
            :param target_basis: "origin" replays tests at creation and includes the pinned baseline.
                                 "snapshot" uses the verified targets of the pinned snapshot.
            :param name_baseline: Also compare a Vic-derived pinned filename Baseline on exactly the
                                  selected cohort. Its heuristic links never modify assertion targets
                                  and it is reported only when Git timing is enabled.
            :param methods: Select assertion, legacy baseline, Vic Original, and Hybrid. Baseline alone observes the pinned
                            snapshot and skips assertion analysis. The naming method computes the
                            Git order of its own links.
            :param name_baseline_test_folders: Optional relative test roots for Baseline layout ties.
            :param name_baseline_source_folders: Optional relative source roots for Baseline layout ties.
            :param pr_mode: "off" skips PR evidence; "local" checks existing refs only;
                            "fetch" explicitly acquires missing candidate PR heads/rename blobs.
        """
        if target_basis not in {"origin", "snapshot"}:
            raise ValueError("target_basis must be origin or snapshot.")
        selected_methods = normalize_rq1_methods(methods, name_baseline=name_baseline)
        name_baseline = "baseline" in selected_methods
        hybrid = "hybrid" in selected_methods
        original = "vic_original" in selected_methods
        requested_pairs = include_pairs
        include_pairs = include_pairs or hybrid
        include_timing = include_timing or include_pairs
        pr_mode = normalize_pr_mode(pr_mode)
        pr_timing = (PRTiming(self._control.repo_path, mode=pr_mode, remote=self._control.remote,
                              cache_dir=rq1_cache_dir)
                     if pr_mode != "off" and (include_timing or name_baseline) else None)
        selections = {}
        for mode, paths in retained_paths.items():
            filters = paths if isinstance(paths, Mapping) else {}
            selections[mode] = {p: frozenset(filters.get(p) or ()) for p in paths if p in self.tests}
        def with_vic(summaries, rows, observations):
            if not (hybrid or original):
                return summaries, rows if requested_pairs else []
            from .rq1_vic_hybrid import attach_vic_hybrid
            detail = None
            if original:
                from . import rq1_vic_original
                with span("vic_original_discovery_pairing"):
                    detail = rq1_vic_original.collect(self)
            union_audit = None
            if hybrid and original:
                from .rq1_hybrid_union import attach_union
                timer, union_audit = attach_union(self, observations, selections, detail,
                    history_fetch=vic_history_fetch, pr_mode=pr_mode, pr_timing=pr_timing, rq1_cache_dir=rq1_cache_dir)
            else:
                timer = attach_vic_hybrid(self, observations if hybrid else [],
                          history_fetch=vic_history_fetch, pr_mode=pr_mode,
                          additional_pairs=rq1_vic_original.pair_set(detail) if original else ())
            if original:
                detail = rq1_vic_original.finish(detail, timer)
                for summary in summaries.values():
                    summary["rq1_vic_original"] = detail["summary"]
                return (summaries, rows if requested_pairs else [], detail, union_audit) if union_audit is not None else (summaries, rows if requested_pairs else [], detail)
            return summaries, rows if requested_pairs else []

        if "assertion" not in selected_methods:
            # Do not synthesize assertion counters, evidence or module targets
            # from filename links. Build just the common cohort and attach the
            # naming method's own counts and audit rows.
            from .rq1_baseline import attach_name_baseline
            summaries = {
                mode: {"rq1_cohort": self.cohort, "rq1_status": "baseline_compared",
                       "rq1_selected": len(files), "rq1_target_basis": "snapshot"}
                for mode, files in selections.items()
            }
            rows = [
                {"repo": self.repo_name, "snapshot_sha": self.revision,
                 "mode": mode, "test_path": test, "target_basis": "snapshot"}
                for mode, files in selections.items() for test in sorted(files)
            ] if include_pairs else []
            attach_name_baseline(self, selections, summaries, rows,
                                 test_folders=name_baseline_test_folders,
                                 source_folders=name_baseline_source_folders, pr_timing=pr_timing)
            return summaries, rows

        from .rq1_git_detail import GitDetailEvidence

        selected = {test for files in selections.values() for test in files}
        counter("snapshot_tests", len(selected))
        with span("snapshot_assertions"):
            assertions = self._read_assertions(selected)
        with span("snapshot_enrich"):
            GitDetailEvidence(self._control.repo_path, self.revision, remote=self._control.remote,
                              allow_fetch=self._control.allow_fetch).enrich(
                assertions, self._test_blobs, self._module_blobs, python_modules=self.modules)
        matches = {}
        # Origin matching also needs files whose pinned assertions have no verified target.
        history_paths = set(selected) if target_basis == "origin" else set()
        with span("snapshot_matching"):
            for files in selections.values():
                for test, excluded in files.items():
                    key = (test, excluded)
                    if key not in matches:
                        match = self._match(test, assertions.get(test), excluded)
                        matches[key] = match
                        if include_timing and match.targets:
                            history_paths.add(test)
                            history_paths.update(match.targets)
        del assertions
        history = self._control.trace_files(sorted(history_paths)) if history_paths else {}

        snapshot_edges = {}
        with span("snapshot_summary"):
            snapshot_summary, snapshot_rows = self._summarize_matches(
                selections, matches, history, include_pairs, include_timing, snapshot_edges, pr_timing=pr_timing)
        if target_basis == "snapshot":
            if name_baseline and (include_timing or methods is not None):
                from .rq1_baseline import attach_name_baseline
                attach_name_baseline(self, selections, snapshot_summary, snapshot_rows,
                                     test_folders=name_baseline_test_folders, source_folders=name_baseline_source_folders,
                                     pr_timing=pr_timing)
            return with_vic(snapshot_summary, snapshot_rows, [(snapshot_summary, snapshot_rows)])

        from .rq1_origin import collect_origin_results
        with span("origin_replay"):
            origins = collect_origin_results(self, selections, history, include_timing=include_timing,
                                             cache_dir=rq1_cache_dir)
        with span("origin_summary"):
            summaries, rows = self._summarize_matches(
                selections, {key: result.match for key, result in origins.items()}, history,
                include_pairs, include_timing, snapshot_edges, origins=origins, pr_timing=pr_timing)
        for mode, summary in summaries.items():
            summary["rq1_snapshot_baseline"] = snapshot_summary[mode]
        observations = {}
        if rows:
            from .rq1_observations import subsequent_observations
            with span("subsequent_evidence"):
                observations = subsequent_observations(self, origins, matches, snapshot_edges)
        for row, baseline in zip(rows, snapshot_rows, strict=True):
            key = (row["test_path"], selections[row["mode"]][row["test_path"]])
            origin = origins[key]
            row.update(origin_test_commit=origin.test_sha, origin_test_path=origin.test_path,
                       subsequent_target_evidence=json.dumps(observations.get(key, [])),
                       snapshot_match_status=baseline["match_status"],
                       snapshot_module_paths=baseline["module_paths"],
                       snapshot_file_timing=baseline["file_timing"],
                       snapshot_module_results=baseline["module_results"])
            if pr_timing is not None:
                row["snapshot_pr_adjusted_file_timing"] = baseline["pr_adjusted_file_timing"]
        if name_baseline and (include_timing or methods is not None):
            from .rq1_baseline import attach_name_baseline
            attach_name_baseline(self, selections, summaries, rows,
                                 test_folders=name_baseline_test_folders, source_folders=name_baseline_source_folders,
                                 pr_timing=pr_timing)
        return with_vic(summaries, rows, [(summaries, rows), (snapshot_summary, snapshot_rows)])

    def _summarize_matches(self, selections, matches, history, include_pairs, include_timing, snapshot_edges,
                           *, origins=None, pr_timing=None):
        """Apply the same per-file and per-pair counting rules to either observation point."""
        if include_timing and pr_timing is not None:
            if origins is None:
                # Resolve the distinct edge union before acquiring any PR refs;
                # exclusions can yield different target subsets in each mode.
                for (test, _), match in matches.items():
                    for target in match.targets:
                        if (test, target) not in snapshot_edges:
                            snapshot_edges[test, target] = self._module_timing(history[test], history[target], test, target)
                pr_timing.annotate(snapshot_edges.values())
            else:
                pr_timing.annotate(edge for origin in origins.values() for edge in origin.modules)
        summaries, rows = {}, []
        for mode, files in selections.items():
            counts = Counter()
            adjusted = PRTimingSummary() if include_timing and pr_timing is not None else None
            timing_by_match = {label: dict.fromkeys(self.FILE_TIMINGS, 0) for label in self.MATCH_LABELS.values()}
            for test, excluded in sorted(files.items()):
                match = matches[test, excluded]
                origin = origins[test, excluded] if origins is not None else None
                counts["rq1_" + match.status.lower().replace(" ", "_")] += 1
                source_path = origin.test_path if origin and origin.test_path else test
                if self._family(source_path) not in self._SOURCE_FAMILIES.values():
                    counts["rq1_unsupported_language"] += 1
                if any(row.get("git_commit") or row.get("git_reference_commit") or
                       (row.get("module") and row.get("assertion_revision")) for row in match.evidence):
                    counts["rq1_git_evidence_files"] += 1
                if any(row.get("git_detail_status") or row.get("git_diffs_unavailable")
                       or row.get("git_reference_unavailable") for row in match.evidence):
                    counts["rq1_git_incomplete_files"] += 1
                if not include_timing:
                    continue
                modules = []
                references = defaultdict(set)
                if include_pairs and origin is None:
                    for row in match.evidence:
                        if row["module"] and (sha := row.get("git_reference_commit")):
                            references[row["module"]].add(sha)
                origin_edges = {edge["module_path"]: edge for edge in origin.modules} if origin else {}
                for target in match.targets:
                    if origins is None:
                        key = (test, target)
                        if key not in snapshot_edges:
                            snapshot_edges[key] = self._module_timing(history[test], history[target], test, target)
                        edge = snapshot_edges[key]
                    else:
                        edge = origin_edges[target]
                    if include_pairs:
                        commits = {origin.test_sha} if origin else references[target]
                        # Restricted to this mode's retained assertions. An observation at
                        # the test file's origin also establishes the earliest such reference.
                        edge = {**edge, "reference_commits": sorted(commits),
                                "first_verified_reference_commit": (
                                    edge["test_add_commit"] if edge["test_add_commit"] in commits else "")}
                    modules.append(edge)
                    counts["rq1_pair_" + edge["timing"].lower().replace(" ", "_")] += 1
                    if adjusted is not None:
                        adjusted.add_pair(edge)
                file_timing, file_reason = self._file_timing(match, modules)
                counts["rq1_file_" + file_timing.lower()] += 1
                timing_by_match[self.MATCH_LABELS[match.status]][file_timing] += 1
                if adjusted is not None:
                    # Re-evaluate every verified edge with the original match
                    # completeness rules, never collapse multi-target files.
                    adjusted_label, _ = self._file_timing(
                        match, [{**edge, "timing": edge["pr_adjusted_timing"]} for edge in modules])
                    adjusted.add_file(adjusted_label)

                # The original timing columns describe only uniquely matched tests.
                single = modules[0] if match.status == "Matched" else {}
                if single:
                    timing = single["timing"]
                    if single["test_add_commit"] and single["module_add_commit"]:
                        counts["rq1_known_origins"] += 1
                    counts["rq1_" + timing.lower().replace(" ", "_")] += 1
                if include_pairs:
                    rows.append({
                        "repo": self.repo_name, "snapshot_sha": self.revision, "mode": mode, "test_path": test,
                        "target_basis": "origin" if origins is not None else "snapshot",
                        "match_status": match.status, "module_paths": json.dumps(match.targets),
                        "candidate_paths": json.dumps(match.candidates), "evidence": json.dumps(match.evidence),
                        "test_add_commit": single.get("test_add_commit", ""), "module_add_commit": single.get("module_add_commit", ""),
                        "timing": single.get("timing", ""), "history_note": single.get("history_note", ""),
                        "match_reason": match.reason, "target_evidence_complete": match.complete,
                        "module_results": json.dumps(modules), "file_timing": file_timing, "file_timing_reason": file_reason,
                    })
                    if adjusted is not None:
                        rows[-1]["pr_adjusted_file_timing"] = adjusted_label
            summaries[mode] = {field: counts[field] for field in self.SUMMARY_FIELDS if field != "rq1_snapshot_baseline"}
            summaries[mode]["rq1_target_basis"] = "origin" if origins is not None else "snapshot"
            summaries[mode].update(rq1_selected=len(files), rq1_cohort=self.cohort, rq1_timing_by_match=timing_by_match,
                                   rq1_status="compared" if files else "no_tests_retained")
            if adjusted is not None:
                summaries[mode]["rq1_pr_timing"] = adjusted.as_dict()
            if self.auto_detect_production_modules and origins is None:
                summaries[mode]["rq1_recovered_modules"] = self.recovered_production_modules
            if not include_timing:
                summaries[mode].update(dict.fromkeys(self.TIMING_FIELDS))
                summaries[mode]["rq1_status"] = "matched_only"
        return summaries, rows


def iter_blob_contents(
    repo_path: str | Path, revision: str, extensions: Iterable[str] | None, *, remote: str | None = None,
    allow_fetch: bool = True,
) -> Iterator[tuple[str, str]]:
    """Compatibility entry point for callers of the original batch Git reader."""
    yield from RepoControl(repo_path=repo_path, revision=revision, batch=True, remote=remote, allow_fetch=allow_fetch,
                           extensions=extensions).files_iter_contents()
