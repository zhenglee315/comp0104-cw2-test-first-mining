"""Explicit product-research test selection, independent of repository suite policies."""

from collections.abc import Mapping
from pathlib import PurePosixPath
import re


RESEARCH_SCOPE_REASONS = frozenset({
    "developer_tooling", "performance_harness", "fixture_only", "integration_e2e",
    "non_python_target", "repository_policy", "documentation", "educational_example",
    "ci_infrastructure",
})


def normalize_research_exclusions(settings):
    """Return a canonical, validated mapping of distinct literal path rules by repository.

    Paths are relative to the pinned repository, never globs. Directory rules
    cover descendants only; file rules match an exact path. Overlaps are rejected
    so each excluded test can be attributed to at most one documented reason.
    """
    if settings is None:
        return {}
    if not isinstance(settings, Mapping):
        raise ValueError("Research exclusions must be mapped by repository name.")
    normalized = {}
    for repo, rules in settings.items():
        if not isinstance(repo, str) or not repo.strip() or repo != repo.strip():
            raise ValueError("Research exclusions must use nonempty repository names.")
        if not isinstance(rules, (tuple, list)):
            raise ValueError(f"Research exclusion rules for {repo} must be a list.")
        items = []
        for rule in rules:
            if not isinstance(rule, Mapping) or set(rule) != {"path", "kind", "reason"}:
                raise ValueError(f"Research exclusion rule for {repo} must specify path, kind and reason.")
            path, kind, reason = rule["path"], rule["kind"], rule["reason"]
            if (not isinstance(path, str) or not path or path != path.strip()
                    or re.search(r"[\x00-\x1f\x7f\\:*?\[\]{}]", path)
                    or any(part in {"", ".", ".."} for part in path.split("/"))
                    or PurePosixPath(path).is_absolute()):
                raise ValueError(f"Expected a literal repository-relative research exclusion path: {path!r}.")
            if kind not in ("folder", "file"):
                raise ValueError(f"Research exclusion kind must be folder or file: {kind!r}.")
            if not isinstance(reason, str) or reason not in RESEARCH_SCOPE_REASONS:
                raise ValueError(f"Unsupported research exclusion reason: {reason!r}.")
            item = {"path": path, "kind": kind, "reason": reason}
            if any(path == previous["path"]
                   or (kind == "folder" and previous["path"].startswith(path + "/"))
                   or (previous["kind"] == "folder" and path.startswith(previous["path"] + "/"))
                   for previous in items):
                raise ValueError(f"Overlapping research exclusion rules for {repo}: {path!r}.")
            items.append(item)
        # Keep rule order as configured, even when a rule has no matching path.
        normalized[repo] = items
    return normalized


def research_rule_for(path, rules):
    """Find the applicable literal rule, not a filename heuristic."""
    for rule in rules:
        applies = (path.startswith(rule["path"] + "/") if rule["kind"] == "folder"
                   else path == rule["path"])
        if applies:
            return rule
    return None


def research_rule_counts(candidate_paths, rules):
    """Measure a per-rule candidate exclusion partition, including zero rules."""
    counts = {rule["path"]: 0 for rule in rules}
    for path in set(candidate_paths):
        rule = research_rule_for(path, rules)
        if rule is not None:
            counts[rule["path"]] += 1
    return [{**rule, "excluded_files": counts[rule["path"]]} for rule in rules]
