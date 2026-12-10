"""Replay only Vic-style runner roots/exclusions and filename discovery at fixed pins.

This Wilson-owned reference is independent of the original Vic CSVs and the
Wilson RQ1 matching cohort. It reads tracked Git trees (no pytest, mining,
network, checkout, matching or timing) and records disjoint discovery counts.
The public JSON contains aggregate scope evidence; the local path ledger is
private. Its offline loader needs only the aggregate JSON, never Git clones.

Usage: python -m Wilson.scripts.vic_discovery_replay
"""
from __future__ import annotations

import argparse
from collections import Counter
from copy import deepcopy
import csv
from fnmatch import fnmatchcase
import json
import os
from pathlib import Path, PurePosixPath
import subprocess
from tempfile import NamedTemporaryFile


WILSON_DIR = Path(__file__).resolve().parents[1]
SOURCE_PATH = "web/data/vic_discovery_replay.json"
LEDGER_PATH = "results/derived/vic_discovery_replay_paths.csv"
SOURCE_KIND = "vic-style-runner-replay"
COUNTS_KEYS = ("folderFiles", "nonPython", "excludedPython", "pythonKept", "nonTestName", "detectedTests")
LEDGER_FIELDS = ("repo", "sha", "path", "git_mode", "disposition", "root", "exclusion_kind", "exclusion_path",
                 "exclusion_reason", "filename_pattern")
DEFAULT_PATTERNS = ["test_*.py", "*_test.py"]


def _evidence(path, start, end, description):
    return {"path": path, "start": start, "end": end, "description": description}


def _exclude(path, reason, kind="folder"):
    return {"kind": kind, "path": path, "reason": reason}


def _spec(name, sha, folders, exclusions, patterns, evidence, note):
    return {"name": name, "sha": sha, "scope": {"folders": folders, "exclusions": exclusions,
                                                 "patterns": list(patterns), "evidence": evidence, "note": note}}


_BREEZE = "dev/breeze/src/airflow_breeze/utils/run_tests.py"
_BURR_CI = ".github/workflows/python-package.yml"
_SUPERSET_CI = ".github/workflows/superset-python-unittest.yml"
_SUPERSET_CLI_CI = ".github/workflows/superset-extensions-cli.yml"

# Exact reviewed runner scopes at the five current study pins. Airflow and
# PyIceberg preserve the *original Vic folder and basename rules* rather than
# replacing them with Wilson's product scope or a reconstructed pytest run.
SPECS = {
    "apache-airflow": _spec(
        "Airflow", "3d1c11431dd33273b5971e257d51225fd2dbf4f2",
        ["airflow-core/tests/unit", "task-sdk/tests", "airflow-ctl/tests", "providers/*/tests", "providers/*/*/tests"],
        [_exclude("providers/*/tests/system", "system"), _exclude("providers/*/*/tests/system", "system"),
         _exclude("providers/*/tests/integration", "integration"), _exclude("providers/*/*/tests/integration", "integration"),
         *[_exclude(f"airflow-core/tests/unit/{folder}", "fixture") for folder in
           ("_internals", "dags", "dags_corrupted", "dags_with_system_exit")]], ["test_*.py"],
        [_evidence(_BREEZE, 338, 366, "Breeze provider test roots and distinct test groups: core, providers, task SDK, CTL, integration, Helm and API client."),
         _evidence(_BREEZE, 609, 616, "Non-system and non-integration pytest groups ignore system and integration paths."),
         _evidence(_BREEZE, 369, 377, "NO_RECURSE_DIRS identifies fixture/DAG paths outside ordinary test collection."),
         _evidence("pyproject.toml", 1025, 1034, "Root pytest norecursedirs repeats the fixture exclusions."),
         _evidence("pyproject.toml", 1061, 1064, "Root pytest filename patterns include test_*.py and example_*.py; the original Vic unit-census basename rule is test_*.py."),
         _evidence("airflow-ctl/pyproject.toml", 208, 213, "CTL pytest configuration."),
         _evidence("task-sdk/pyproject.toml", 305, 310, "Task SDK pytest configuration.")],
        "vic_airflow_original_scope"),
    "apache-libcloud": _spec(
        "Libcloud", "7969fcb07ea2a0846157e55f6e5a68568de00fab", ["libcloud/test"],
        [_exclude("libcloud/test/benchmarks", "benchmark"),
         _exclude("libcloud/test/benchmarks/test_list_objects_filtering_performance.py", "benchmark", "file")],
        DEFAULT_PATTERNS,
        [_evidence(".github/workflows/main.yml", 25, 28, "Regular unit-test CI job."),
         _evidence(".github/workflows/main.yml", 73, 74, "CI invokes the corresponding tox Python environment."),
         _evidence("pyproject.toml", 203, 210, "Pytest testpaths = libcloud/test; no custom python_files."),
         _evidence("tox.ini", 36, 44, "Both serial and non-serial ordinary suites ignore the benchmark folder and the performance filename glob; the matched file is inside that folder."),
         _evidence(".github/workflows/main.yml", 386, 387, "Micro-benchmarks run separately."),
         _evidence("tox.ini", 310, 331, "Compute/storage integration runs use separate commands outside the ordinary test root.")],
        "libcloud_ordinary_unit_scope"),
    "apache-iceberg-python": _spec(
        "PyIceberg", "9abf5b1919f5767b8bd70a8fc9135183a7026257", ["tests"],
        [_exclude("tests/integration", "integration"), _exclude("tests/benchmark", "benchmark"),
         _exclude("tests/notebooks", "notebook")], DEFAULT_PATTERNS,
        [_evidence("Makefile", 110, 111, "make test invokes pytest tests/ -m unit and explicitly ignores tests/integration."),
         _evidence("Makefile", 122, 123, "Integration tests have a separate marker-specific command."),
         _evidence("pyproject.toml", 233, 244, "Pytest testpaths and distinct unit, integration, benchmark and notebook markers; original Vic also excludes benchmark and notebooks folders.")],
        "vic_pyiceberg_original_scope"),
    "apache-burr": _spec(
        "Burr", "d55f80c52ed98a176a2ff77f610198687e801e4f", ["tests"],
        [_exclude("tests/integrations/persisters", "runner-ignore"),
         _exclude("tests/integrations/test_bip0042_bedrock.py", "runner-ignore", "file")], DEFAULT_PATTERNS,
        [_evidence(_BURR_CI, 50, 76, "Ordinary Python CI runs pytest tests with two explicit ignores: persisters and the Bedrock file."),
         _evidence("tests/pytest.ini", 18, 19, "Only asyncio_mode=auto is configured; default pytest basename patterns apply."),
         _evidence(_BURR_CI, 97, 99, "Dedicated S3 test job; that file is not explicitly excluded by the ordinary runner."),
         _evidence(_BURR_CI, 120, 142, "Dedicated Bedrock job and example-validation jobs outside the ordinary tests root."),
         _evidence(_BURR_CI, 144, 186, "Dedicated database persister job supplies service containers and BURR_CI_INTEGRATION_TESTS."),
         _evidence("tests/test_end_to_end.py", 18, 21, "Ordinary CI retains this explicitly integration-like smoke test."),
         _evidence("tests/integration_tests/test_app.py", 56, 83, "Ordinary CI retains this cross-component integration application test."),
         _evidence("tests/core/test_streaming_early_stop_example.py", 18, 35, "Ordinary CI also retains a test of an educational example.")],
        "burr_ordinary_ci_mixed_scope"),
    "apache-superset": _spec(
        "Superset", "0966aa6cf70451fb518c2f3fc636f1c65857195b", ["tests", "superset-core/tests", "superset-extensions-cli/tests"],
        [_exclude("tests/integration_tests", "integration"), _exclude("tests/testcontainers", "integration"),
         _exclude("tests/e2e_extensions", "system"), _exclude("tests/example_data", "example"),
         _exclude("tests/mypy_fixtures", "fixture")], ["test_*.py", "*_test.py", "*_tests.py"],
        [_evidence("pytest.ini", 18, 28, "Root pytest includes three ordinary basename globs and a viz/utils.py path glob; testcontainers marker excluded by default."),
         _evidence(_SUPERSET_CI, 76, 81, "SDK tests run under superset-core/tests."),
         _evidence(_SUPERSET_CI, 100, 105, "Ordinary Python unit CI runs tests/common and tests/unit_tests."),
         _evidence(_SUPERSET_CLI_CI, 30, 32, "Extension CLI pytest runs in its own project directory."),
         _evidence(_SUPERSET_CLI_CI, 53, 56, "The CLI workflow executes pytest."),
         _evidence("superset-extensions-cli/pyproject.toml", 86, 103, "CLI has its own tests root, default basename globs and item markers."),
         _evidence("scripts/python_tests.sh", 34, 36, "Integration tests have a separate runner."),
         _evidence(".github/workflows/testcontainers.yml", 193, 195, "Dedicated testcontainers suite."),
         _evidence(".github/workflows/superset-e2e.yml", 275, 279, "End-to-end runner loads a test-only provider from tests/e2e_extensions."),
         _evidence(".github/workflows/pre-commit.yml", 270, 279, "mypy fixtures run separately as static typing guards."),
         _evidence("tests/conftest.py", 55, 55, "Shared fixture plugin is retained as a non-test-named Python file.")],
        "superset_unit_ci_scope"),
}

# Independent audited pin invariants. The exporter does NOT create the counts
# from these values: it reads every matching tree path and reconciles the
# resulting ledger. Fixed expectations let the offline loader reject a changed
# result even if its arithmetic still balances, without rereading cloned data.
EXPECTED_COUNTS = {repo: dict(zip(COUNTS_KEYS, values)) for repo, values in (
    ("apache-airflow", (4312, 235, 1057, 3020, 1033, 1987)),
    ("apache-libcloud", (2395, 2246, 2, 147, 11, 136)),
    ("apache-iceberg-python", (138, 14, 29, 95, 5, 90)),
    ("apache-burr", (52, 1, 7, 44, 2, 42)),
    ("apache-superset", (1653, 12, 325, 1316, 191, 1125)),
)}


def _matches(path, pattern, *, folder):
    """Glob one path component at a time (Vic STEP1 folder semantics)."""
    parts, wanted = path.split("/"), pattern.split("/")
    if (len(parts) <= len(wanted) if folder else len(parts) != len(wanted)):
        return False
    return all(fnmatchcase(part, rule) for part, rule in zip(parts, wanted))


def count_tree(raw: bytes, repo: str, spec: dict) -> tuple[dict, list[dict]]:
    """Classify each distinct regular file in the broad audited roots once.

    Count non-Python first (even inside an excluded folder), then excluded
    Python, then retained Python by basename. Overlapping ignore rules never
    double count a path. Symlinks/submodules are outside the regular-file
    inventory, as in the Wilson census; none appear under the five fixed roots.
    """
    scope = spec["scope"]
    paths = set()
    ledger = []
    counts = Counter()
    for entry in raw.split(b"\0"):
        if not entry:
            continue
        try:
            metadata, path_bytes = entry.split(b"\t", 1)
            mode, kind, _ = metadata.split(b" ")
        except ValueError as exc:
            raise ValueError("Malformed NUL-delimited Git tree entry.") from exc
        if mode not in (b"100644", b"100755") or kind != b"blob":
            continue
        path = os.fsdecode(path_bytes)
        root = next((folder for folder in scope["folders"] if _matches(path, folder, folder=True)), None)
        if root is None:
            continue
        if path in paths:
            raise ValueError("Duplicate regular path in discovery tree.")
        paths.add(path)
        exclusion = {}
        pattern = ""
        if not path.endswith(".py"):
            disposition = "nonPython"
        else:
            exclusion = next((rule for rule in scope["exclusions"]
                              if _matches(path, rule["path"], folder=rule["kind"] == "folder")), {})
            if exclusion:
                disposition = "excludedPython"
            else:
                pattern = next((pat for pat in scope["patterns"] if fnmatchcase(PurePosixPath(path).name, pat)), "")
                disposition = "detectedTests" if pattern else "nonTestName"
                counts["pythonKept"] += 1
        counts[disposition] += 1
        counts["folderFiles"] += 1
        ledger.append({"repo": repo, "sha": spec["sha"], "path": path, "git_mode": mode.decode("ascii"),
                       "disposition": disposition, "root": root, "exclusion_kind": exclusion.get("kind", ""),
                       "exclusion_path": exclusion.get("path", ""), "exclusion_reason": exclusion.get("reason", ""),
                       "filename_pattern": pattern})
    ordered = {key: counts[key] for key in COUNTS_KEYS}
    _validate_counts(ordered)
    return ordered, sorted(ledger, key=lambda row: row["path"])


def _validate_counts(counts):
    if (not isinstance(counts, dict) or set(counts) != set(COUNTS_KEYS) or
            any(type(value) is not int or value < 0 for value in counts.values()) or
            counts["nonPython"] + counts["excludedPython"] + counts["pythonKept"] != counts["folderFiles"] or
            counts["nonTestName"] + counts["detectedTests"] != counts["pythonKept"]):
        raise ValueError("Vic-style replay counts do not reconcile.")


def _git(repo_path, *args):
    env = {**os.environ, "GIT_NO_LAZY_FETCH": "1", "GIT_ALLOW_PROTOCOL": ""}
    return subprocess.run(["git", "-C", str(repo_path), *args], check=True, capture_output=True,
                          env=env, timeout=120).stdout


def replay_repo(repo_path: Path, repo: str, spec: dict) -> tuple[dict, list[dict]]:
    """Read the exact study commit and its tracked runner evidence, never HEAD."""
    sha = spec["sha"]
    if _git(repo_path, "rev-parse", "--verify", sha + "^{commit}").decode("ascii").strip() != sha:
        raise ValueError(f"The exact replay pin is unavailable for {repo}.")
    # The fixed pin identifies the evidence text. Reconfirm every cited line
    # range is present; a missing runner blob must not trigger lazy retrieval.
    source_lines = {}
    for evidence in spec["scope"]["evidence"]:
        path = evidence["path"]
        if path not in source_lines:
            source_lines[path] = _git(repo_path, "show", f"{sha}:{path}").splitlines()
        if not 1 <= evidence["start"] <= evidence["end"] <= len(source_lines[path]):
            raise ValueError(f"Missing pinned runner evidence range for {repo}: {path}.")
    tree = _git(repo_path, "ls-tree", "-r", "-z", "--full-tree", sha)
    return count_tree(tree, repo, spec)


def make_payload(counts_by_repo: dict) -> dict:
    if set(counts_by_repo) != set(SPECS):
        raise ValueError("No partial five-repository replay is accepted.")
    payload = {"schemaVersion": 1, "sourceKind": SOURCE_KIND, "source": SOURCE_PATH,
               "repositories": {repo: {**deepcopy(spec), "counts": dict(counts_by_repo[repo])}
                                for repo, spec in SPECS.items()}}
    validate_payload(payload)
    return payload


def validate_payload(payload: dict) -> None:
    if (not isinstance(payload, dict) or set(payload) != {"schemaVersion", "sourceKind", "source", "repositories"} or
            type(payload["schemaVersion"]) is not int or payload["schemaVersion"] != 1 or
            payload["sourceKind"] != SOURCE_KIND or payload["source"] != SOURCE_PATH or
            not isinstance(payload["repositories"], dict) or set(payload["repositories"]) != set(SPECS)):
        raise ValueError("Invalid Vic-style runner replay aggregate format.")
    for repo, spec in SPECS.items():
        entry = payload["repositories"][repo]
        if (not isinstance(entry, dict) or set(entry) != {"name", "sha", "scope", "counts"} or
                any(type(entry[key]) is not type(spec[key]) or entry[key] != spec[key] for key in spec)):
            raise ValueError(f"Replay repository scope or exact Git pin differs for {repo}.")
        _validate_counts(entry["counts"])
        if entry["counts"] != EXPECTED_COUNTS[repo]:
            raise ValueError(f"Replay counts differ from the audited fixed pin for {repo}.")


def _unique_object(pairs):
    values = {}
    for key, value in pairs:
        if key in values:
            raise ValueError(f"Duplicate replay JSON key: {key}.")
        values[key] = value
    return values


def _invalid_constant(value):
    raise ValueError(f"Invalid replay JSON number: {value}.")


def load_replay(wilson_dir: Path = WILSON_DIR) -> dict | None:
    """Validate the exact saved aggregate, with no Git/private-ledger access."""
    path = Path(wilson_dir).resolve() / SOURCE_PATH
    if not path.exists() and not path.is_symlink():
        return None
    if not path.is_file() or path.resolve() != path:
        raise ValueError("Missing or symlinked Vic-style discovery replay.")
    payload = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=_unique_object,
                         parse_constant=_invalid_constant)
    validate_payload(payload)
    return payload


def _atomic_text(path: Path, writer, *, errors="strict"):
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(mode="w", encoding="utf-8", errors=errors, newline="", dir=path.parent,
                            prefix=f".{path.name}.", delete=False) as stream:
        temporary = Path(stream.name)
        try:
            writer(stream)
        except BaseException:
            temporary.unlink(missing_ok=True)
            raise
    try:
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def generate(wilson_dir: Path = WILSON_DIR, *, ledger_path: Path | None = None) -> dict:
    wilson_dir = Path(wilson_dir).resolve()
    root = wilson_dir.parent
    counts = {}
    ledger = []
    for repo, spec in SPECS.items():
        counts[repo], rows = replay_repo(root / "data" / repo / "upstream.git", repo, spec)
        ledger.extend(rows)
    payload = make_payload(counts)  # all five pin invariants, before touching output files

    def csv_writer(stream):
        writer = csv.DictWriter(stream, fieldnames=LEDGER_FIELDS)
        writer.writeheader()
        writer.writerows(ledger)

    _atomic_text(Path(ledger_path) if ledger_path else wilson_dir / LEDGER_PATH, csv_writer, errors="surrogateescape")
    _atomic_text(wilson_dir / SOURCE_PATH, lambda stream: json.dump(payload, stream, indent=2, ensure_ascii=False))
    return payload


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wilson-dir", type=Path, default=WILSON_DIR)
    parser.add_argument("--ledger", type=Path, help="Optional local path for private file-level CSV; never a website asset.")
    args = parser.parse_args()
    result = generate(args.wilson_dir, ledger_path=args.ledger)
    for repo, row in result["repositories"].items():
        counts = row["counts"]
        print(f"{repo} {row['sha'][:12]}: {counts['folderFiles']:,} folder files; {counts['detectedTests']:,} filename tests")
    print(f"Aggregate: {args.wilson_dir / SOURCE_PATH}; detailed path ledger stays local.")


if __name__ == "__main__":
    main()
