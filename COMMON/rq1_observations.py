"""Report when a snapshot target outside the verified original set was observed."""

from collections import defaultdict
from functools import lru_cache
import subprocess

from .rq1_git_detail import GitDetailEvidence
from .rq1_git_references import _path_edits
from .rq1_origin import _OriginAnalysis


def _original_target(target, pinned_history, origin_edges):
    """Recognise a surviving module across a rename, and distinguish path reuse."""
    for edge in origin_edges:
        if (edge.get("module_add_commit") and edge["module_add_commit"] == pinned_history["sha"]
                and edge.get("module_origin_path") == pinned_history["origin_path"]):
            return True
        if edge["module_path"] == target and (
            not edge.get("module_add_commit") or not pinned_history["sha"]
        ):
            # The same path might still represent the original file. Its lineage is uncertain.
            return True
    return False


def _check_key(test, method, row):
    return test, method, row["module"], row["symbol"]


def _direct_edit_observations(analysis, requested):
    """Nominate changes to checked Python calls, then verify in the actual commit tree."""
    history = analysis._control.file_history
    targets = defaultdict(set)
    for test, method, module, symbol in requested:
        targets[test].add(module)
    if not targets:
        return {}
    _, edits = _path_edits(history, targets, analysis._test_blobs, analysis._module_blobs)
    history._prefetch(oid for _, _, old, new, _ in edits for oid in (old, new))
    candidates = defaultdict(set)
    evidence = GitDetailEvidence(history.repo_path, analysis.revision, allow_fetch=analysis._control.allow_fetch)
    with evidence._blobs() as read:
        @lru_cache(maxsize=128)
        def checks(path, oid):
            source = read(oid)
            if source is None:
                return None
            # This fast pass only nominates revisions. Binding and declaration
            # are checked against the complete historical index below.
            assertions = analysis.assertion_targets(source, path, analysis.modules)
            return {_check_key(path, method, row) for method, rows in assertions.items()
                    for row in rows if row.get("module") and row.get("symbol")}

        for sha, path, old, new, live_modules in edits:
            before, after = checks(path, old), checks(path, new)
            if before is None or after is None:
                continue
            candidates[sha].update(key for key in (after - before) & requested
                                   if live_modules.get(key[2]))

    verified = {}
    for sha, keys in candidates.items():
        pending = keys - verified.keys()
        if not pending:
            continue
        paths = {key[0] for key in pending}
        try:
            snapshot = _OriginAnalysis(
                analysis.repo_name, analysis._control.repo_path, sha, remote=analysis._control.remote,
                allow_fetch=analysis._control.allow_fetch,
                test_paths=paths, production_include_folders=analysis.production_include_folders,
                auto_detect_production_modules=analysis.auto_detect_production_modules,
            )
            snapshot._add_declared_python_roots()
            assertions = snapshot._read_assertions(paths)
        except (OSError, RuntimeError, subprocess.CalledProcessError):
            continue
        for path, methods in assertions.items():
            for method, rows in methods.items():
                for row in rows:
                    if not row.get("module") or not row.get("symbol"):
                        continue
                    key = _check_key(path, method, row)
                    if key in pending:
                        verified[key] = sha, row["line"]
    return verified


def _observed_timing(history, observed, module_birth):
    if observed and module_birth:
        try:
            return history.compare_additions(observed, module_birth)
        except (OSError, RuntimeError, subprocess.CalledProcessError):
            pass
    return "History unresolved"


def _coedit_observation(history, test, target, origin, module_history, evidence):
    """A removed assertion was present in the parent; each file must have the expected lineage."""
    commit = evidence["git_commit"]
    try:
        observed = (history._git("rev-parse", "--verify", f"{commit}^").decode("ascii").strip()
                    if evidence["git_check_side"] == "parent" else commit)
        lineage = history.trace_files_at(observed, [test, target])
        original_test = origin.test_sha, origin.test_path
        original_module = module_history["sha"], module_history["origin_path"]
        if (all(original_test) and all(original_module)
                and (lineage[test]["sha"], lineage[test]["origin_path"]) == original_test
                and (lineage[target]["sha"], lineage[target]["origin_path"]) == original_module):
            return observed
    except (OSError, RuntimeError, subprocess.CalledProcessError):
        pass
    return ""


def subsequent_observations(analysis, origins, snapshot_matches, snapshot_edges):
    """Supply one supported observation per target and mode; an edit need not be the first."""
    history = analysis._control.file_history
    if not snapshot_edges:
        return {}
    target_histories = history.trace_files({target for _, target in snapshot_edges})
    output = defaultdict(list)
    pending = defaultdict(list)
    for key, match in snapshot_matches.items():
        test, _excluded = key
        origin = origins[key]
        for target in match.targets:
            if _original_target(target, target_histories[target], origin.modules):
                continue
            rows = [r for r in match.evidence if r.get("module") == target]
            evidence = next((r for r in rows if r.get("git_reference_commit")), None)
            snapshot_rows = [r for r in rows if r.get("git_match_basis") != "historical_coedit"]
            observed = analysis.revision
            source = "snapshot_match"
            if evidence:
                source, observed = "checked_reference", evidence["git_reference_commit"]
            elif not snapshot_rows:
                source, observed = "coedit_lineage_unresolved", ""
                for row in rows:
                    observed = _coedit_observation(history, test, target, origin, target_histories[target], row)
                    if observed:
                        source, evidence = "historical_coedit", row
                        break
            module_birth = snapshot_edges[test, target]["module_add_commit"]
            observation = {
                "module_path": target,
                "original_target_evidence_complete": origin.match.complete,
                "observed_commit": observed,
                "source": source,
                "module_add_commit": module_birth,
                "observed_timing": _observed_timing(history, observed, module_birth),
            }
            if evidence:
                observation.update(test_method=evidence["function"], symbol=evidence["symbol"])
                if source == "historical_coedit":
                    observation.update(git_commit=evidence["git_commit"], check_side=evidence["git_check_side"])
            elif snapshot_rows:
                row = snapshot_rows[0]
                observation.update(test_method=row["function"], symbol=row["symbol"], line=row["line"])
                if test.endswith(".py"):
                    for row in snapshot_rows:
                        if row.get("symbol") and not row.get("fixture"):
                            pending[_check_key(test, row["function"], row)].append(observation)
            output[key].append(observation)

    try:
        verified = _direct_edit_observations(analysis, set(pending))
    except (OSError, RuntimeError, subprocess.CalledProcessError):
        verified = {}
    for key, (commit, line) in verified.items():
        for observation in pending[key]:
            if observation["source"] != "snapshot_match":
                continue
            module_birth = observation["module_add_commit"]
            observation.update(observed_commit=commit, source="checked_test_edit",
                               observed_timing=_observed_timing(history, commit, module_birth),
                               test_method=key[1], symbol=key[3], line=line)
    return dict(output)
