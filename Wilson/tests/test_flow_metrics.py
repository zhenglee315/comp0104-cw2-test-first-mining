"""Native research flow uses actual, same-run count partitions without replay."""
import copy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from Wilson.scripts.flow_metrics import (ASSERTION_MATCH, BASELINE_MATCH, FILE_TIMINGS, PAIR_TIMINGS,
    PR_OUTCOMES, flow_metrics_from_summary, write_flow_metrics)

PIN = "a" * 40


def counts(keys, **changes):
    return {**dict.fromkeys(keys, 0), **changes}


def pr_measurement(git, outcomes, files):
    return {"schemaVersion": 1, "same_pair_outcomes": outcomes, "file_counts": files,
            "pair_counts": {**git, "same": git["same"] - outcomes["before"] - outcomes["after"],
                            "before": git["before"] + outcomes["before"], "after": git["after"] + outcomes["after"]}}


def assertion_view(*, basis="origin", matching=None, git=None, files=None, pr=None):
    matching = matching if matching is not None else counts(ASSERTION_MATCH, single=1, multiple=1, review=1, ambiguous=1)
    git = git if git is not None else counts(PAIR_TIMINGS, before=1, same=2, after=1)
    files = files if files is not None else counts(FILE_TIMINGS, before=1, mixed=1, unresolved=2)
    measured = {"rq1_selected": sum(matching.values()), "rq1_target_basis": basis,
                **{field: matching[key] for key, field in ASSERTION_MATCH.items()},
                **{"rq1_pair_" + key: value for key, value in git.items()},
                **{"rq1_file_" + key: value for key, value in files.items()}}
    if pr is not None:
        measured["rq1_pr_timing"] = pr
    return measured


def fixture(*, repo="fixture", mode="automatic"):
    git = counts(PAIR_TIMINGS, before=1, same=2, after=1)
    pr = pr_measurement(git, counts(PR_OUTCOMES, before=1, unavailable=1),
                        counts(FILE_TIMINGS, before=1, mixed=1, unresolved=2))
    snapshot = assertion_view(basis="snapshot", matching=counts(ASSERTION_MATCH, single=2, ambiguous=1, unmatched=1),
                              git=counts(PAIR_TIMINGS, same=1, after=1), files=counts(FILE_TIMINGS, same=1, after=1, unresolved=2))
    baseline_git = counts(PAIR_TIMINGS, same=2, after=1)
    baseline_pr = counts(PR_OUTCOMES, before=1, unavailable=1)
    row = {"repo": repo, "sha": PIN, "mode": mode, "total": 8, "excluded_files": 2,
           "test_candidates": 5, "other_parsed": 2, "parse_errors": 1, "incomplete_artifacts": 0,
           "test_functions": 9, "tree_sitter_only": 1, "pattern_only": 2, "both_detectors": 2,
           "excluded_in_both": 1, "excluded_only_in_mode": 1,
           "research_scope_excluded_files": 1, "rq1_scope_excluded_files": 1,
           **assertion_view(git=git, pr=pr), "rq1_snapshot_baseline": snapshot,
           "rq1_name_baseline": {"schemaVersion": 2, "selected": 4,
                                  **counts(BASELINE_MATCH, linked=3, unmatched=1), **baseline_git,
                                  "rule_counts": {"same_name": 1, "test_init": 0, "name_as_path": 0, "drop_last_word": 1, "similar_name": 1},
                                  "pr": baseline_pr, "pr_timing": pr_measurement(baseline_git, baseline_pr,
                                                counts(FILE_TIMINGS, before=1, same=1, after=1, unresolved=1))}}
    return row


class FlowMetricsTests(unittest.TestCase):
    def test_measurements_preserve_each_method_and_denominator(self):
        source = fixture()
        before = copy.deepcopy(source)
        payload = flow_metrics_from_summary([source])
        self.assertEqual(source, before)
        self.assertEqual(payload["schemaVersion"], 1)
        row = payload["rows"][0]
        self.assertEqual((row["repo"], row["sha"], row["mode"]), ("fixture", PIN, "automatic"))
        discovery = row["discovery"]
        self.assertEqual((discovery["eligible_total"], discovery["total"], discovery["excluded_files"]), (10, 8, 2))
        self.assertEqual((discovery["test_candidates"], discovery["selected"], discovery["scope_excluded"],
                          discovery["research_scope_excluded"]), (5, 4, 1, 1))
        self.assertEqual((discovery["tree_sitter_only"], discovery["pattern_only"], discovery["both_detectors"]), (1, 2, 2))
        origin, snapshot, baseline = row["methods"]
        self.assertEqual([(m["method"], m["basis"]) for m in row["methods"]],
                         [("assertion", "origin"), ("assertion", "snapshot"), ("baseline", "snapshot")])
        # The Review-required file can contribute an actual verified edge;
        # exclude neither that nor the additional edges of Multiple files.
        self.assertEqual(origin["matching"], counts(ASSERTION_MATCH, single=1, multiple=1, review=1, ambiguous=1))
        self.assertEqual(origin["pair_total"], 4)
        self.assertEqual(origin["git_timing"], counts(PAIR_TIMINGS, before=1, same=2, after=1))
        self.assertEqual(origin["pr_outcomes"], counts(PR_OUTCOMES, before=1, unavailable=1))
        self.assertEqual(origin["adjusted_timing"], counts(PAIR_TIMINGS, before=2, same=1, after=1))
        self.assertEqual(origin["pr_source"], "refinement")
        self.assertIsNone(origin["rule_yield"])
        self.assertEqual(snapshot["pair_total"], 2)
        self.assertIsNone(snapshot["pr_outcomes"])
        self.assertIsNone(snapshot["adjusted_timing"])
        self.assertEqual(baseline["matching"], counts(BASELINE_MATCH, linked=3, unmatched=1))
        self.assertEqual(baseline["pair_total"], 3)
        self.assertEqual(baseline["rule_yield"], source["rq1_name_baseline"]["rule_counts"])
        self.assertEqual(baseline["adjusted_file_timing"], counts(FILE_TIMINGS, before=1, same=1, after=1, unresolved=1))

    def test_historical_missing_fields_remain_unavailable(self):
        row = fixture()
        row.pop("rq1_pr_timing")
        row.pop("rq1_scope_excluded_files")  # redundant count: mathematically recover from recorded counts
        row.pop("research_scope_excluded_files")
        for key in ("tree_sitter_only", "pattern_only", "both_detectors"):
            row.pop(key)
        for key in ["rq1_pair_" + k for k in PAIR_TIMINGS] + ["rq1_file_" + k for k in FILE_TIMINGS]:
            row.pop(key)
        row["rq1_name_baseline"].pop("pr_timing")
        row["rq1_name_baseline"]["schemaVersion"] = 1
        row["rq1_name_baseline"]["rule_counts"] = {"same_name": 2, "test_init": 0, "name_as_path": 0, "drop_last_word": 1}
        measured = flow_metrics_from_summary([row])["rows"][0]
        discovery = measured["discovery"]
        self.assertEqual(discovery["scope_excluded"], 1)
        self.assertIsNone(discovery["research_scope_excluded"])
        self.assertIsNone(discovery["both_detectors"])
        origin, _, baseline = measured["methods"]
        self.assertEqual(origin["matching"]["review"], 1)
        self.assertIsNone(origin["pair_total"])
        self.assertIsNone(origin["git_timing"])
        self.assertIsNone(origin["adjusted_timing"])
        self.assertIsNone(origin["file_timing"])
        self.assertEqual(baseline["baseline_schema_version"], 1)
        self.assertNotIn("similar_name", baseline["rule_yield"])
        self.assertEqual(baseline["pr_source"], "legacy-supplement")
        self.assertEqual(baseline["pr_outcomes"], counts(PR_OUTCOMES, before=1, unavailable=1))
        self.assertIsNone(baseline["adjusted_timing"])
        self.assertIsNone(baseline["adjusted_file_timing"])

    def test_baseline_rule_yield_missing_and_versioned(self):
        row = fixture()
        row["rq1_name_baseline"].pop("rule_counts")
        self.assertIsNone(flow_metrics_from_summary([row])["rows"][0]["methods"][-1]["rule_yield"])
        row = fixture()
        row["rq1_name_baseline"]["rule_counts"]["similar_name"] = 2
        with self.assertRaisesRegex(ValueError, "Baseline rule yield"):
            flow_metrics_from_summary([row])
        row = fixture()
        row["rq1_name_baseline"]["schemaVersion"] = 1  # newer code-fallback rule impossible in v1
        with self.assertRaisesRegex(ValueError, "Baseline rule yield"):
            flow_metrics_from_summary([row])

    def test_discovery_only_and_measured_zero_are_distinct(self):
        row = {"repo": "empty", "sha": PIN, "mode": "included", "total": 0, "excluded_files": 0,
               "test_candidates": 0, "other_parsed": 0, "parse_errors": 0, "incomplete_artifacts": 0}
        discovery_only = flow_metrics_from_summary([row])["rows"][0]
        self.assertEqual(discovery_only["methods"], [])
        self.assertIsNone(discovery_only["discovery"]["selected"])
        row.update(assertion_view(basis="snapshot", matching=counts(ASSERTION_MATCH), git=counts(PAIR_TIMINGS),
                                  files=counts(FILE_TIMINGS)))
        measured = flow_metrics_from_summary([row])["rows"][0]
        self.assertEqual(measured["discovery"]["selected"], 0)
        self.assertEqual(measured["methods"][0]["pair_total"], 0)
        self.assertEqual(measured["methods"][0]["git_timing"], counts(PAIR_TIMINGS))
        self.assertIsNone(measured["methods"][0]["adjusted_timing"])

    def test_partition_mismatch_rejected(self):
        for field, value in (("other_parsed", 3), ("both_detectors", 3), ("rq1_selected", 6),
                             ("research_scope_excluded_files", 2), ("rq1_scope_excluded_files", 0),
                             ("rq1_matched", 2), ("rq1_pair_before", 0), ("rq1_file_before", 2),
                             ("excluded_in_both", 2)):
            with self.subTest(field=field):
                row = fixture()
                row[field] = value
                with self.assertRaises(ValueError):
                    flow_metrics_from_summary([row])
        row = fixture()
        row["rq1_pr_timing"]["pair_counts"]["before"] = 1
        row["rq1_pr_timing"]["pair_counts"]["after"] = 2
        with self.assertRaisesRegex(ValueError, "PR-adjusted pair counts"):
            flow_metrics_from_summary([row])
        row = fixture()
        row["rq1_name_baseline"]["pr_timing"]["file_counts"]["mixed"] = 1
        row["rq1_name_baseline"]["pr_timing"]["file_counts"]["before"] = 0
        with self.assertRaisesRegex(ValueError, "Baseline PR-adjusted file"):
            flow_metrics_from_summary([row])

    def test_mode_pin_identity_and_atomic_native_output(self):
        a = fixture(repo="a")
        b = fixture(repo="b")
        with TemporaryDirectory() as temp:
            path = Path(temp) / "flow_metrics.json"
            payload = write_flow_metrics([b, a], path)
            self.assertEqual(json.loads(path.read_text()), payload)
            self.assertEqual(payload, flow_metrics_from_summary([a, b]))
            original = path.read_bytes()
            bad = dict(a, mode="manual", total=9, other_parsed=3)
            with self.assertRaisesRegex(ValueError, "eligible source-file inventory"):
                write_flow_metrics([a, bad], path)
            self.assertEqual(path.read_bytes(), original)
            with self.assertRaisesRegex(ValueError, "duplicate"):
                flow_metrics_from_summary([a, a])
            with self.assertRaisesRegex(ValueError, "pin"):
                flow_metrics_from_summary([a, dict(a, mode="manual", sha="b" * 40)])


if __name__ == "__main__":
    unittest.main()
