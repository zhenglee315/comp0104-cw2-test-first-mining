"""Wilson verified pairing + Vic's independent first-add/PR timing policy.

Adapt Vic/scripts/mine.py steps 3, 5, 7 to a pinned, multi-edge cohort.
Unlike Wilson timing, Vic keeps the earliest birth after a deletion/readd
and infers PR correspondence from the squash message's PR number. We record
that weaker evidence explicitly; no verified-squash claim is made.
"""
from collections import Counter
from functools import lru_cache
import json
import os
import re
import subprocess
from tempfile import TemporaryFile
from types import SimpleNamespace

from .git_remote import fetch_pr_refs, git_object_env, resolve_remote
from .performance_metrics import span
from .rq1_pr_timing import PRTimingSummary

POLICY = "wilson-pairing-vic-timing-v1"
PR_NUMBER = re.compile(r"\(#([1-9][0-9]*)\)\s*$")
# Standalone Vic documents this boundary for the transplanted PyIceberg history.
COPIED_UNTIL = {"apache-iceberg-python": "b44b00a9"}


def _tokens(stream):
    remainder = b""
    while block := stream.read(1024 * 1024):
        parts = (remainder + block).split(b"\0")
        yield from parts[:-1]
        remainder = parts[-1]
    if remainder:
        yield remainder


def _events(stream):
    """Git's NUL name-status format avoids quoting/whitespace path corruption."""
    tokens = iter(_tokens(stream))
    sha = None
    for token in tokens:
        token = token.lstrip(b"\n")
        if not token:
            continue
        if re.fullmatch(rb"@[0-9a-f]{40,64}", token):
            sha = token[1:].decode("ascii")
            continue
        if sha is None or not re.fullmatch(rb"[AMDRCTUXB][0-9]*", token):
            raise ValueError("Malformed Vic name-status history.")
        status = token.decode("ascii")
        path = os.fsdecode(next(tokens))
        new = os.fsdecode(next(tokens)) if status.startswith(("R", "C")) else None
        yield sha, status, path, new


def _first_adds(events):
    """Same earliest-birth/readd and rename semantics as Vic.first_adds."""
    current, deleted = {}, {}
    for sha, status, path, new in events:
        if status == "A":
            current[path] = (deleted.pop(path) if path in deleted else (sha, path))
        elif status.startswith("R"):
            current[new] = current.pop(path, (sha, path))
        elif status == "D" and path in current:
            deleted[path] = current.pop(path)
    return current


def _pr_births(events):
    """Same PR-local first addition and rename propagation as Vic.pr_births."""
    born = {}
    for sha, status, path, new in events:
        if status == "A":
            born.setdefault(path, sha)
        elif status.startswith("R") and path in born:
            born.setdefault(new, born[path])
    return born


class VicTiming:
    def __init__(self, repo, revision, *, repo_name, remote, history_fetch=False, pr_mode="local"):
        self.repo, self.revision, self.remote = str(repo), revision, remote
        self.history_fetch, self.pr_mode = history_fetch, pr_mode
        self.copied_until = COPIED_UNTIL.get(repo_name)
        self.births = {}
        self.history_status = "not_needed"

    def _env(self, allow=False):
        env = {**git_object_env(allow), "LC_ALL": "C", "LANG": "C", "GIT_TERMINAL_PROMPT": "0"}
        if allow:
            # Vic's full -M similarity walk needs old blobs. This is the
            # explicit hybrid-only opt-in, not Wilson's normal object policy.
            env.pop("GIT_NO_LAZY_FETCH", None)
        return env

    def _git(self, *args, allow=False):
        return subprocess.run(["git", "-C", self.repo, *args], capture_output=True,
                              env=self._env(allow), check=True).stdout

    def _log(self, reducer, *range_args, topo=False, allow=False):
        args = ["git", "-C", self.repo, "log", "--reverse"]
        if topo:
            args.append("--topo-order")
        args += ["-M50%", "--name-status", "-z", "--format=@%H", *range_args, "--"]
        # Stream large histories to a bounded-memory reducer. Never use an
        # incomplete history as the final birth ledger on command failure.
        with TemporaryFile() as errors:
            with subprocess.Popen(args, stdout=subprocess.PIPE, stderr=errors, env=self._env(allow)) as p:
                try:
                    value = reducer(_events(p.stdout))
                except BaseException:
                    p.stdout.close()
                    p.kill()
                    raise
                if p.wait():
                    raise RuntimeError("Vic history unavailable (Git log failed).")
        return value

    @lru_cache(maxsize=None)
    def _ancestor(self, a, b):
        result = subprocess.run(["git", "-C", self.repo, "merge-base", "--is-ancestor", a, b],
                                capture_output=True, env=self._env())
        if result.returncode not in (0, 1):
            raise RuntimeError("Vic ancestry unavailable.")
        return result.returncode == 0

    def _order(self, a, b):
        if not a or not b:
            return "History unresolved"
        if a == b:
            return "Same"
        try:
            if self._ancestor(a, b):
                return "Before"
            if self._ancestor(b, a):
                return "After"
            return "Unclear"
        except (OSError, RuntimeError):
            return "History unresolved"

    @lru_cache(maxsize=None)
    def _pr_number(self, squash):
        try:
            subject = self._git("show", "-s", "--format=%B", squash).decode("utf-8", "replace").splitlines()
            match = PR_NUMBER.search(subject[0]) if subject else None
            return int(match[1]) if match else None
        except (OSError, subprocess.CalledProcessError):
            return None

    @lru_cache(maxsize=None)
    def _transplant(self, sha):
        if not self.copied_until:
            return False
        try:
            return self._ancestor(sha, self.copied_until)
        except RuntimeError:
            # Unknown boundary is not a licence to refine copied history.
            return True

    def prepare(self, pairs):
        paths = {path for pair in pairs for path in pair}
        if paths:
            print(f"[Vic timing] {self.repo}: scanning pinned earliest-add history for {len(paths):,} paths", flush=True)
            with span("vic_history"):
                try:
                    full = self._log(_first_adds, self.revision, allow=self.history_fetch)
                    self.births = {p: full[p] for p in paths if p in full}
                    self.history_status = "complete"
                except (OSError, RuntimeError, ValueError, StopIteration, subprocess.SubprocessError):
                    self.history_status = "unavailable"
                    print(f"[Vic timing] {self.repo}: incomplete history; pair order remains unresolved", flush=True)
        if self.pr_mode != "fetch":
            return
        numbers = set()
        for test, module in pairs:
            t, m = self.births.get(test), self.births.get(module)
            if t and m and t[0] == m[0] and not self._transplant(t[0]):
                if number := self._pr_number(t[0]):
                    numbers.add(number)
        if numbers:
            try:
                remote = resolve_remote(self.repo, self.remote)
                if remote:
                    with span("vic_pr_acquisition"):
                        fetch_pr_refs(self.repo, remote, sorted(numbers))
            except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
                pass

    @lru_cache(maxsize=None)
    def _pr_history(self, squash, number):
        # Vic consults refs/pr/N, not an arbitrary merge ref. Freeze the
        # actual head SHA for this worker, but do not impose Wilson's tree proof.
        try:
            head = self._git("rev-parse", "--verify", f"refs/pr/{number}^{{commit}}").decode().strip()
            parent = self._git("rev-parse", "--verify", squash + "^").decode().strip()
            count = int(self._git("rev-list", "--count", head, "^" + parent))
            with span("vic_pr_history"):
                births = self._log(_pr_births, head, "^" + parent, topo=True,
                                   allow=self.pr_mode == "fetch" and self.history_fetch)
            return head, parent, count, births
        except (OSError, RuntimeError, ValueError, StopIteration, subprocess.SubprocessError):
            return None

    @lru_cache(maxsize=None)
    def edge(self, test, module):
        t, m = self.births.get(test), self.births.get(module)
        order = self._order(t[0] if t else None, m[0] if m else None)
        edge = {"module_path": module, "test_add_commit": t[0] if t else "",
                "module_add_commit": m[0] if m else "", "test_origin_path": t[1] if t else "",
                "module_origin_path": m[1] if m else "", "timing": order,
                "history_note": ("Vic earliest-add traversal; deleted/readded paths retain original birth."
                                 if t and m else "Vic pinned history lacks at least one exact paired path."),
                "timing_policy": POLICY}
        if self.pr_mode == "off":
            return edge
        edge["pr_adjusted_timing"] = order
        if order != "Same":
            return edge
        pr = {"timing": "unavailable", "status": "no_pr", "number": None,
              "squash": t[0], "verification": "vic_pr_number",
              "reason": "No PR number in Vic squash subject."}
        edge["pr"] = pr
        if self._transplant(t[0]):
            pr.update(status="transplant", reason="Vic excludes copied history from PR adjustment.")
            return edge
        number = self._pr_number(t[0])
        if not number:
            return edge
        pr["number"] = number
        detail = self._pr_history(t[0], number)
        if detail is None:
            pr.update(status="no_ref_or_history", reason="Vic PR head or PR-local history unavailable.")
            return edge
        head, parent, count, births = detail
        a, b = births.get(t[1]), births.get(m[1])
        pr.update(head=head, squash_parent=parent, commit_count=count,
                  test_add_commit=a, module_add_commit=b)
        inside = self._order(a, b)
        if inside == "History unresolved":
            pr.update(status="not_found", reason="Vic first paths not both traceable inside PR.")
        else:
            pr.update(timing=inside.lower(), status="vic_pr_order",
                      reason="Vic PR-number and PR-local ancestry; not Wilson squash verification.")
            if inside in ("Before", "After"):
                edge["pr_adjusted_timing"] = inside
        return edge


def attach_vic_hybrid(analysis, observations, *, history_fetch=False, pr_mode="local", additional_pairs=()):
    """Retiming only: consume exactly the already-verified edges at each basis."""
    from .tools_repo import RepoTestAnalysis

    def edges(row):
        return json.loads(row["module_results"])

    pairs = {(r["test_path"], e["module_path"]) for _, rows in observations for r in rows for e in edges(r)}
    timer = VicTiming(analysis._control.repo_path, analysis.revision, repo_name=analysis.repo_name,
                      remote=analysis._control.remote, history_fetch=history_fetch, pr_mode=pr_mode)
    timer.prepare(pairs | set(additional_pairs))
    saved = {}
    for summaries, rows in observations:
        groups = {mode: [] for mode in summaries}
        for row in rows:
            groups[row["mode"]].append(row)
        for mode, primary in summaries.items():
            count = Counter()
            matrix = {label: dict.fromkeys(RepoTestAnalysis.FILE_TIMINGS, 0)
                      for label in RepoTestAnalysis.MATCH_LABELS.values()}
            pr = PRTimingSummary() if pr_mode != "off" else None
            for row in groups[mode]:
                modules = [timer.edge(row["test_path"], e["module_path"]) for e in edges(row)]
                match = SimpleNamespace(status=row["match_status"], complete=row["target_evidence_complete"],
                                        targets=[e["module_path"] for e in modules], reason=row["match_reason"])
                timing, reason = RepoTestAnalysis._file_timing(match, modules)
                count["rq1_file_" + timing.lower()] += 1
                matrix[RepoTestAnalysis.MATCH_LABELS[match.status]][timing] += 1
                for edge in modules:
                    key = edge["timing"].lower().replace(" ", "_")
                    count["rq1_pair_" + key] += 1
                    if match.status == "Matched":
                        count["rq1_" + key] += 1
                        count["rq1_known_origins"] += bool(edge["test_add_commit"] and edge["module_add_commit"])
                    if pr:
                        pr.add_pair(edge)
                value = {"match_status": match.status, "target_evidence_complete": match.complete,
                         "module_results": modules, "file_timing": timing, "file_timing_reason": reason}
                if pr:
                    adjusted, _ = RepoTestAnalysis._file_timing(match, [{**e, "timing": e["pr_adjusted_timing"]} for e in modules])
                    pr.add_file(adjusted)
                    value["pr_adjusted_file_timing"] = adjusted
                row.setdefault("vic_hybrid", {})[row["target_basis"]] = value
                saved.setdefault((mode, row["test_path"]), {}).update(row["vic_hybrid"])
            hybrid = {k: v for k, v in primary.items() if k in RepoTestAnalysis.SUMMARY_FIELDS and
                      k not in (*RepoTestAnalysis.TIMING_FIELDS, "rq1_snapshot_baseline")}
            hybrid.update({key: count[key] for key in RepoTestAnalysis.TIMING_FIELDS if key != "rq1_timing_by_match"})
            hybrid.update(schemaVersion=1, timingPolicy=POLICY, vicHistoryStatus=timer.history_status,
                          vicHistoryFetch=history_fetch, rq1_timing_by_match=matrix)
            if pr:
                hybrid["rq1_pr_timing"] = pr.as_dict()
            primary["rq1_vic_hybrid"] = hybrid
    # Primary audit row carries both measured observation points.
    for _, rows in observations:
        for row in rows:
            row["vic_hybrid"] = json.dumps(saved[(row["mode"], row["test_path"])])
    return timer
