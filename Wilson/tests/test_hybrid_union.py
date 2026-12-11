"""Full Hybrid v2 policy regression: union, asymmetry and independent PR orders."""
from copy import deepcopy
from types import SimpleNamespace
from unittest import TestCase

from COMMON.hybrid_union_contract import ORDERS, choose_order, valid_pr, validate_audit
from COMMON.rq1_hybrid_union import combine_edge, _summarize
from Wilson.scripts.flow_metrics import flow_metrics_from_summary


class HybridUnionTest(TestCase):
    def test_all_timing_combinations(self):
        for vic in ORDERS:
            for wilson in ORDERS:
                with self.subTest(vic=vic,wilson=wilson):
                    expected=("Before","wilson_before") if vic in ("Same","History unresolved") and wilson=="Before" else (vic,"vic")
                    self.assertEqual(choose_order(vic,wilson),expected)

    def test_vic_pr_after_overrides_git_before_without_conflict(self):
        w={"timing":"Before","pr_adjusted_timing":"Before","test_add_commit":"a","module_add_commit":"b"}
        v={"timing":"Same","pr_adjusted_timing":"After","pr":{"timing":"after"}}
        edge=combine_edge("module.py",w,v,"both",pr_enabled=True)
        self.assertEqual((edge["timing"],edge["git_decision"]),("Before","wilson_before"))
        self.assertEqual((edge["pr_adjusted_timing"],edge["pr_decision"]),("After","vic"))
        self.assertEqual(edge["wilson"],w)
        self.assertEqual(edge["vic"],v)
        files=[{"test_path":"tests/test_module.py","discovery_source":"both",
                "match_status":"Matched","wilson_targets":["module.py"],"vic_targets":["module.py"],
                "file_timing":"Before","pr_adjusted_file_timing":"After","module_results":[edge]}]
        timer=SimpleNamespace(history_status="complete",history_fetch=False,pr_mode="local")
        summary=_summarize(None,files,"snapshot",timer)
        self.assertEqual(summary["rq1_pr_timing"]["transitions"]["before"]["after"],1)
        self.assertEqual(summary["git_decisions"]["wilson_before"],1)
        self.assertEqual(summary["pr_decisions"]["wilson_before"],0)
        row={"repo":"sample","sha":"a"*40,"mode":"included","rq1_target_basis":"snapshot","rq1_vic_hybrid":summary}
        detail={"repo":"sample","sha":"a"*40,"mode":"included","basis":"snapshot","files":files}
        self.assertTrue(validate_audit([detail],[row]))
        bad=deepcopy(detail)
        bad["files"][0]["module_results"][0]["pr_adjusted_timing"]="Before"
        with self.assertRaises(ValueError):
            validate_audit([bad],[row])
        corrupt=deepcopy(summary["rq1_pr_timing"])
        corrupt["transitions"]["before"]["after"]=0
        self.assertFalse(valid_pr(corrupt,{k:summary["rq1_pair_"+k] for k in ("before","same","after","unclear","history_unresolved")},1))

    def test_unresolved_only_wilson_before_supplements(self):
        for w in ORDERS:
            result=combine_edge("a.py",{"timing":w},{"timing":"History unresolved"},"vic_only",pr_enabled=False)
            self.assertEqual(result["timing"],"Before" if w=="Before" else "History unresolved")
            self.assertNotIn("pr_adjusted_timing",result)
