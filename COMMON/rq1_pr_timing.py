"""Independent, evidence-checked refinement of Git-level Same test/module edges.

Both assertion and Baseline matching supply their original file lineages. This
module neither creates links nor mutates their original Git-level order. A PR
number alone is never evidence of a squash: we require a distinct history
and either an identical final tree or an exact net tree delta on a stale branch.
"""
from collections import Counter, defaultdict
from collections.abc import Iterable
import re
import subprocess

from .performance_metrics import timed, counter, span
from .evidence_cache import DiskEvidenceCache, contains_retryable_evidence
from .git_remote import fetch_pr_refs, git_object_env, resolve_remote
from .tools_history import GitFileHistory


PR_MODES = ("off", "local", "fetch")
PAIR_TIMINGS = ("before", "same", "after", "unclear", "history_unresolved")
FILE_TIMINGS = ("before", "same", "after", "unclear", "mixed", "unresolved")
PR_OUTCOMES = ("before", "same", "after", "unclear", "unavailable")


def normalize_pr_mode(mode: str) -> str:
    if mode not in PR_MODES:
        raise ValueError("pr_mode must be off, local or fetch.")
    return mode


def _label_key(label: str) -> str:
    return label.lower().replace(" ", "_")


class PRTimingSummary:
    """Partition the same measured edge/file cohort without overwriting raw counts."""

    def __init__(self):
        self.pairs = Counter()
        self.same = Counter()
        self.files = Counter()

    def add_pair(self, edge: dict) -> None:
        self.pairs[_label_key(edge["pr_adjusted_timing"])] += 1
        if edge["timing"] == "Same":
            self.same[edge["pr"]["timing"]] += 1

    def add_file(self, timing: str) -> None:
        self.files[_label_key(timing)] += 1

    def as_dict(self) -> dict:
        return {"schemaVersion": 1,
                "pair_counts": {k: self.pairs[k] for k in PAIR_TIMINGS},
                "same_pair_outcomes": {k: self.same[k] for k in PR_OUTCOMES},
                "file_counts": {k: self.files[k] for k in FILE_TIMINGS}}


class PRTiming:
    """Reuse candidate PR refs and trace results across methods, bases and modes.

    Local mode never performs network operations. Fetch mode explicitly sources
    only needed missing PR refs from a configured remote; all subsequent checks
    use the actual resolved, immutable head SHA rather than a moving ref.
    """

    OUTCOMES = PR_OUTCOMES
    _PR_NUMBER = re.compile(r"\(#([1-9][0-9]*)\)\s*$")
    _LOCAL_REF = re.compile(r"refs/(?:pr/([1-9][0-9]*)|pull/([1-9][0-9]*)/head)")

    def __init__(self, repo_path, *, mode="local", remote=None, cache_dir=None):
        self.repo_path = str(repo_path)
        self.mode = normalize_pr_mode(mode)
        if self.mode == "off":
            raise ValueError("Do not create a PR history analyzer in off mode.")
        self.remote = remote
        self.refs = self._read_refs()
        self._candidates: dict[str, dict] = {}
        self._verified_heads: dict[str, dict] = {}
        self._acquisition_attempted: set[int] = set()
        self._path_history: dict[tuple[str, str], dict] = {}
        self._pair_evidence: dict[tuple[str, str, str], dict] = {}
        self._acquisition_failed = False
        self._cache_dir = cache_dir
        self._disk_cache = None
        self._disk_writes = []
        self._disk_hits = Counter()

    @staticmethod
    def _oid(value):
        return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", value) is not None

    def _disk_inputs(self, kind, *parts):
        # Modes and remote policies are part of the provenance even for a
        # successfully verified local PR. Never reuse acquisition failures.
        return [kind, self.mode, self.remote, *parts]

    def _disk_read(self, kind, inputs, valid):
        if self._disk_cache is None:
            return None
        with span("pr_cache_lookup"):
            value = self._disk_cache.load(inputs)
        if valid(value) and not contains_retryable_evidence(value):
            self._disk_hits[kind] += 1
            return value
        counter(f"pr_{kind}_cache_misses")
        return None

    def _disk_write(self, kind, inputs, value):
        if self._disk_cache is not None and not contains_retryable_evidence(value):
            self._disk_writes.append((kind, inputs, value.copy()))

    def _proof_valid(self, value, squash, number, parent, head):
        return (isinstance(value, dict)
                and set(value) == set(self._unavailable(squash, "", ""))
                and value.get("status") == "verified_head"
                and value.get("timing") == "unavailable"  # head proof, not an order
                and value.get("squash") == squash and value.get("number") == number
                and value.get("squash_parent") == parent and value.get("head") == head
                and self._oid(value.get("base")) and value.get("base") != head
                and value.get("verification") in ("identical_tree", "exact_delta")
                and ((value["base"] == parent) == (value["verification"] == "identical_tree"))
                and type(value.get("commit_count")) is int and value["commit_count"] > 0
                and value.get("test_add_commit") == value.get("module_add_commit") == ""
                and value.get("reason") == (
                    "Verified distinct PR history and identical final tree."
                    if value["verification"] == "identical_tree" else
                    "Verified distinct PR history and exact net tree delta from its unique merge base."))

    def _path_valid(self, value):
        return (isinstance(value, dict)
                and set(value) == {"sha", "origin_path", "author_date", "commit_files", "note"}
                and self._oid(value.get("sha"))
                and isinstance(value.get("origin_path"), str) and bool(value["origin_path"])
                and isinstance(value.get("author_date"), str) and bool(value["author_date"])
                and type(value.get("commit_files")) is int and value["commit_files"] > 0
                and isinstance(value.get("note"), str) and value["note"].startswith("Unique addition found"))

    def _pair_valid(self, value, evidence):
        common = ("squash", "number", "squash_parent", "head", "base", "verification", "commit_count")
        return (isinstance(value, dict) and set(value) == set(evidence)
                and value.get("status") == "verified" and value.get("timing") in ("before", "same", "after")
                and all(value.get(key) == evidence[key] for key in common)
                and self._oid(value.get("test_add_commit")) and self._oid(value.get("module_add_commit"))
                and ((value["timing"] == "same") == (value["test_add_commit"] == value["module_add_commit"]))
                and value.get("reason") == evidence["reason"] + " Both introductions verified inside PR history.")

    @timed("pr_git_command")
    def _git_bytes(self, *args):
        result = subprocess.run(["git", "-C", self.repo_path, *args], capture_output=True,
                                env=git_object_env(False))
        if result.returncode:
            raise RuntimeError(result.stderr.decode("utf-8", errors="replace").strip())
        return result.stdout

    def _git(self, *args):
        return self._git_bytes(*args).decode("utf-8", errors="replace").strip()

    @timed("pr_ancestry_command")
    def _ancestor(self, earlier, later):
        result = subprocess.run(["git", "-C", self.repo_path, "merge-base", "--is-ancestor", earlier, later],
                                capture_output=True, env=git_object_env(False))
        if result.returncode not in (0, 1):
            raise RuntimeError("Local PR ancestry is unavailable.")
        return result.returncode == 0

    def _read_refs(self):
        refs = defaultdict(set)
        try:
            for line in self._git("for-each-ref", "--format=%(refname) %(objectname)",
                                  "refs/pr", "refs/pull").splitlines():
                name, _, sha = line.partition(" ")
                if found := self._LOCAL_REF.fullmatch(name):
                    refs[int(found[1] or found[2])].add(sha)
        except (RuntimeError, subprocess.SubprocessError):
            pass
        return refs

    @staticmethod
    def _unavailable(squash, status, reason, **evidence):
        return {"timing": "unavailable", "status": status, "reason": reason,
                "number": None, "head": "", "base": "", "squash": squash,
                "squash_parent": "", "verification": "", "test_add_commit": "",
                "module_add_commit": "", "commit_count": None, **evidence}

    def _candidate(self, squash, subject, parents):
        found = self._PR_NUMBER.search(subject)
        if len(parents) != 1 or not found:
            return self._unavailable(squash, "no_pr", "No uniquely identifiable single-parent squash PR.")
        return self._unavailable(squash, "no_ref", "No unique matching local PR head ref.",
                                 number=int(found[1]), squash_parent=parents[0])

    @timed("pr_prepare")
    def _prepare(self, squashes):
        # Read original main-branch metadata in batches, before any acquisition.
        missing = sorted(set(squashes) - self._candidates.keys())
        for start in range(0, len(missing), 128):
            batch = missing[start:start + 128]
            try:
                raw = self._git("show", "-s", "--format=%H%x00%s%x00%P", *batch)
                # Only the subject is read; a NUL is impossible in an ordinary
                # message and any malformed row leaves the candidate unavailable.
                for line in raw.splitlines():
                    parts = line.split("\0")
                    if len(parts) == 3 and parts[0] in batch:
                        self._candidates[parts[0]] = self._candidate(parts[0], parts[1], parts[2].split())
            except (RuntimeError, subprocess.SubprocessError):
                # A missing object must not taint other candidates in its batch.
                for squash in batch:
                    try:
                        fields = self._git("show", "-s", "--format=%s%x00%P", squash).split("\0")
                        if len(fields) == 2:
                            self._candidates[squash] = self._candidate(squash, fields[0], fields[1].split())
                    except (RuntimeError, subprocess.SubprocessError):
                        pass
            for squash in batch:
                self._candidates.setdefault(squash, self._unavailable(
                    squash, "git_error", "Original squash commit metadata could not be read."))

        if self.mode != "fetch" or self._acquisition_failed:
            return
        numbers = sorted({self._candidates[s]["number"] for s in squashes
                          if self._candidates[s]["number"] is not None
                          and not self.refs[self._candidates[s]["number"]]
                          and self._candidates[s]["number"] not in self._acquisition_attempted})
        if not numbers:
            return
        self._acquisition_attempted.update(numbers)
        try:
            remote = resolve_remote(self.repo_path, self.remote)
            if remote is not None:
                self._acquisition_failed = not fetch_pr_refs(self.repo_path, remote, numbers)
                # Freeze the first observed heads for each candidate; never
                # switch a previously resolved ref halfway through a run.
                fetched = self._read_refs()
                for number in numbers:
                    self.refs[number] = fetched[number]
            else:
                self._acquisition_failed = True
        except (OSError, RuntimeError, ValueError, subprocess.SubprocessError):
            self._acquisition_failed = True
        loaded = sum(bool(self.refs[n]) for n in numbers)
        warning = " (transport unavailable; further network acquisition skipped)" if self._acquisition_failed else ""
        print(f"[PRTiming] {self.repo_path}: {loaded}/{len(numbers)} requested PR heads available{warning}", flush=True)

    @timed("pr_head_validation")
    def _head(self, squash):
        if squash in self._verified_heads:
            return self._verified_heads[squash]
        evidence = self._candidates[squash].copy()
        number, parent = evidence["number"], evidence["squash_parent"]
        if number is not None:
            refs = self.refs[number]
            if len(refs) > 1:
                evidence.update(status="ambiguous_ref", reason="Several local refs disagree about the PR head.")
            elif not refs:
                if self.mode == "fetch":
                    evidence["reason"] = ("PR acquisition could not reach the configured remote."
                                          if self._acquisition_failed else
                                          "No matching PR head was available after explicit acquisition.")
            else:
                head, = refs
                evidence["head"] = head
                inputs = self._disk_inputs("head", squash, number, parent, head)
                valid = lambda value: self._proof_valid(value, squash, number, parent, head)
                cached = self._disk_read("head", inputs, valid)
                if cached is not None:
                    evidence = cached
                else:
                    try:
                        if head in {parent, squash} or self._ancestor(squash, head):
                            evidence.update(status="ancestry_mismatch",
                                            reason="PR head does not prove a distinct history from the squash parent.")
                        else:
                            self._verify_equivalence(squash, parent, head, evidence)
                    except (ValueError, RuntimeError, subprocess.SubprocessError):
                        evidence.update(status="git_error", reason="Local PR head or ancestry could not be verified.")
                    if valid(evidence):
                        self._disk_write("head", inputs, evidence)
        self._verified_heads[squash] = evidence
        return evidence

    def _verify_equivalence(self, squash, parent, head, evidence):
        """Prove a distinct PR produces the same tree or exact net path/blob delta.

        The head may have forked before unrelated main-branch commits. In that
        case a *unique* actual merge base and exact raw delta equality prove
        the PR's net additions, deletions, modes and old/new blob identities
        match the squash, with no overlapping changes on those paths. No
        fuzzy patch IDs, conflict resolution guesses or working-tree edits.
        """
        if self._ancestor(parent, head):
            base = parent
            evidence["base"] = base
            if self._git("rev-parse", head + "^{tree}") != self._git("rev-parse", squash + "^{tree}"):
                evidence.update(status="tree_mismatch", reason="PR final tree does not match the squash commit.")
                return
            verification = "identical_tree"
            reason = "Verified distinct PR history and identical final tree."
        else:
            bases = self._git("merge-base", "--all", parent, head).splitlines()
            if (len(bases) != 1 or bases[0] in {head, parent} or
                    not self._ancestor(bases[0], head) or not self._ancestor(bases[0], parent)):
                evidence.update(status="ancestry_mismatch", reason="No unique, distinct PR merge base is available.")
                return
            base = bases[0]
            evidence["base"] = base
            args = ("diff-tree", "-r", "--no-commit-id", "--raw", "--no-renames", "--no-abbrev",
                    "--ignore-submodules=none", "--no-ext-diff", "-z")
            main_delta = self._git_bytes(*args, parent, squash)
            pr_delta = self._git_bytes(*args, base, head)
            if not main_delta or pr_delta != main_delta:
                evidence.update(status="tree_mismatch", reason="PR net raw tree delta does not match the squash commit.")
                return
            verification = "exact_delta"
            reason = "Verified distinct PR history and exact net tree delta from its unique merge base."
        evidence.update(status="verified_head", reason=reason, verification=verification,
                        commit_count=int(self._git("rev-list", "--count", f"{base}..{head}")))

    @timed("pr_path_trace")
    def _trace(self, evidence, paths):
        # Cache only resolved path evidence, not thousands of full history indexes.
        key = (evidence["base"], evidence["head"])
        origins = self._path_history.setdefault(key, {})
        missing = sorted(set(paths) - origins.keys())
        if self._disk_cache is not None:
            for path in missing:
                inputs = self._disk_inputs("path", *key, path)
                cached = self._disk_read("path", inputs, self._path_valid)
                if cached is not None:
                    origins[path] = cached
            missing = sorted(set(missing) - origins.keys())
        if missing:
            try:
                trace = GitFileHistory(self.repo_path, key[1], lower_bound=key[0],
                                       allow_fetch=self.mode == "fetch" and not self._acquisition_failed,
                                       remote=self.remote)
                for path, info in trace.trace_files(missing).items():
                    birth = info.get("sha")
                    # A PR can fork before its latest shared merge base. Such
                    # feature commits need not descend from that base, but
                    # must be on head's ancestry and outside base's ancestry.
                    if birth and (self._ancestor(birth, key[0]) or not self._ancestor(birth, key[1])):
                        info = {**info, "sha": None,
                                "note": "The introduction is not inside the verified PR history."}
                    origins[path] = info
                    if self._path_valid(info):
                        self._disk_write("path", self._disk_inputs("path", *key, path), info)
            except (ValueError, RuntimeError, subprocess.SubprocessError) as exc:
                for path in missing:
                    origins[path] = {"sha": None, "note": str(exc) or "PR history could not be read."}
        return origins

    def _pair(self, squash, t_path, m_path, evidence, origins):
        key = (squash, t_path, m_path)
        if key not in self._pair_evidence:
            result = evidence.copy()
            if evidence["status"] == "verified_head":
                t, m = origins.get(t_path, {}), origins.get(m_path, {})
                t_sha, m_sha = t.get("sha"), m.get("sha")
                if not t_sha or not m_sha:
                    result.update(status="origin_unverified",
                                  reason=("Both introductions inside the verified PR could not be established. "
                                          f"Test: {t.get('note', 'Original path unavailable.')} "
                                          f"Module: {m.get('note', 'Original path unavailable.')}"))
                else:
                    try:
                        order = ("same" if t_sha == m_sha else "before" if self._ancestor(t_sha, m_sha)
                                 else "after" if self._ancestor(m_sha, t_sha) else "unclear")
                        result.update(timing=order, status="verified", test_add_commit=t_sha,
                                      module_add_commit=m_sha,
                                      reason=evidence["reason"] + " Both introductions verified inside PR history.")
                    except (RuntimeError, subprocess.SubprocessError):
                        result.update(status="git_error", reason="PR introduction ancestry could not be verified.")
            if self._pair_valid(result, evidence):
                self._disk_write("pair", self._pair_inputs(evidence, t_path, m_path), result)
            self._pair_evidence[key] = result
        return self._pair_evidence[key].copy()

    def _pair_inputs(self, evidence, t_path, m_path):
        # Include the entire verified head proof, not just the PR number.
        return self._disk_inputs("pair", evidence, t_path, m_path)

    def _annotate_groups(self, by_squash):
        for squash, group in by_squash.items():
            evidence = self._head(squash)
            if evidence["status"] == "verified_head":
                # Fully verified pair proofs can avoid path tracing and both
                # introduction ancestry checks. Partial hits still share the
                # verified path-history cache for remaining edges.
                missing = set()
                for edge in group:
                    t_path = edge.get("test_origin_path") or ""
                    m_path = edge.get("module_origin_path") or ""
                    key = (squash, t_path, m_path)
                    if key not in self._pair_evidence:
                        cached = self._disk_read("pair", self._pair_inputs(evidence, t_path, m_path),
                                                 lambda value: self._pair_valid(value, evidence))
                        if cached is not None:
                            self._pair_evidence[key] = cached
                        else:
                            missing.update((t_path, m_path))
                origins = self._trace(evidence, missing - {""}) if missing else {}
            else:
                origins = {}
            for edge in group:
                # Reset raw order on a possible cache-invalidated retry.
                edge["pr_adjusted_timing"] = edge["timing"]
                edge["pr"] = self._pair(squash, edge.get("test_origin_path") or "",
                                        edge.get("module_origin_path") or "", evidence, origins)
                if edge["pr"]["timing"] in {"before", "after"}:
                    edge["pr_adjusted_timing"] = edge["pr"]["timing"].title()

    @timed("pr_annotations")
    def annotate(self, edges: Iterable[dict]) -> None:
        """Annotate verified pairs, including multiple target edges per test.

        Unknown PR order (including incomparable branches) remains Git-level
        Same in the adjusted projection. Only proven Before/After can move a
        pair; no original timing or commit field is overwritten.
        """
        by_squash = defaultdict(list)
        for edge in edges:
            edge["pr_adjusted_timing"] = edge["timing"]
            if edge["timing"] != "Same":
                continue
            squash = edge.get("test_add_commit") or ""
            if not squash or squash != edge.get("module_add_commit"):
                edge["pr"] = self._unavailable(squash, "origin_unverified", "A common Git introduction is unavailable.")
                continue
            by_squash[squash].append(edge)
        attempted = len(self._acquisition_attempted)
        self._prepare(by_squash)
        if (not by_squash or self._cache_dir is None or self._acquisition_failed
                or len(self._acquisition_attempted) != attempted):
            # Network acquisition must finish before any later, stable cache
            # use. Never checkpoint a potentially incomplete acquisition pass.
            self._annotate_groups(by_squash)
            return

        with span("pr_cache_lookup"):
            cache = DiskEvidenceCache.create(self.repo_path, self._cache_dir, "pr")
        if cache is None:
            self._annotate_groups(by_squash)
            return

        # A trace in fetch mode may acquire old rename blobs even when every
        # PR ref was already present. Treat a stage as an inventory transaction:
        # if Git evidence changes, discard disk hits and compute it afresh.
        saved = (self._verified_heads.copy(),
                 {key: values.copy() for key, values in self._path_history.items()},
                 self._pair_evidence.copy())
        self._disk_cache = cache
        self._disk_writes = []
        self._disk_hits = Counter()
        try:
            self._annotate_groups(by_squash)
            with span("pr_cache_lookup"):
                stable = cache.still_current()
            if stable:
                for kind, hits in self._disk_hits.items():
                    counter(f"pr_{kind}_cache_hits", hits)
                with span("pr_cache_write"):
                    for kind, inputs, value in self._disk_writes:
                        if cache.store(inputs, value):
                            counter(f"pr_{kind}_cache_writes")
            elif self._disk_hits:
                counter("pr_cache_invalidated_hits", sum(self._disk_hits.values()))
                self._verified_heads, self._path_history, self._pair_evidence = saved
                self._disk_cache = None
                self._annotate_groups(by_squash)
        finally:
            self._disk_cache = None
            self._disk_writes = []
            self._disk_hits.clear()
