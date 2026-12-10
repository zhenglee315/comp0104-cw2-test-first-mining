"""Exercise shared, bounded PR history across both independent RQ1 methods."""
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from COMMON.git_remote import fetch_pr_refs
from COMMON.performance_metrics import record_metrics
from COMMON.rq1_pr_timing import PRTiming
from COMMON.tools_history import GitFileHistory
from COMMON.tools_repo import RepoTestAnalysis


class SharedPRTimingTest(unittest.TestCase):
    test = "tests/test_alpha.py"
    alpha = "src/pkg/alpha.py"
    beta = "src/pkg/beta.py"
    alpha_source = "def run(): return True\n"
    beta_source = "def read(): return 7\n"
    check_alpha = "from pkg.alpha import run\n\ndef test_run():\n    assert run()\n"
    check_both = check_alpha + "\nfrom pkg.beta import read\n\ndef test_read():\n    assert read() == 7\n"

    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.root = Path(root.name)
        self.repo = self.root / "upstream"
        self.repo.mkdir()
        self.git("init", "-qb", "main")
        self.git("config", "user.name", "Research test")
        self.git("config", "user.email", "test@example.invalid")
        self.git("config", "commit.gpgsign", "false")

    def git(self, *args, repo=None):
        return subprocess.check_output(["git", "-C", str(repo or self.repo), *args], text=True).strip()

    def commit(self, message, files):
        for filename, content in files.items():
            path = self.repo / filename
            if content is None:
                path.unlink()
            else:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(content)
        self.git("add", "-A")
        self.git("commit", "-qm", message)
        return self.git("rev-parse", "HEAD")

    def initial(self):
        return self.commit("Initial project", {"src/pkg/__init__.py": ""})

    def squash(self, number=101):
        self.git("checkout", "-q", "main")
        self.git("merge", "--squash", "feature")
        return self.commit(f"New feature (#{number})", {})

    def compare(self, *, repo=None, test=None, pr_mode="local", include_pairs=True):
        path = test or self.test
        return RepoTestAnalysis.compare_modes(
            "example", repo or self.repo, "HEAD", {"included": [path], "automatic": [path], "manual": []},
            target_basis="origin", methods=["assertion", "baseline"], allow_fetch=False,
            include_pairs=include_pairs, pr_mode=pr_mode,
            name_baseline_test_folders=["tests"], name_baseline_source_folders=["src/pkg"],
        )

    def test_both_methods_and_bases_keep_raw_pairs_and_adjust_multi_target_files(self):
        base = self.initial()
        self.git("checkout", "-qb", "feature")
        beta = self.commit("Module B first", {self.beta: self.beta_source})
        test = self.commit("Check A and B", {self.test: self.check_both})
        alpha = self.commit("Module A later", {self.alpha: self.alpha_source})
        squash = self.squash()
        self.git("update-ref", "refs/pr/101", alpha)
        with patch("COMMON.rq1_pr_timing.fetch_pr_refs", side_effect=AssertionError("implicit network")):
            summaries, rows = self.compare()
        for mode in ("included", "automatic"):
            stats = summaries[mode]
            self.assertEqual((stats["rq1_pair_same"], stats["rq1_file_same"]), (2, 1))
            pr = stats["rq1_pr_timing"]
            self.assertEqual(pr["pair_counts"], {"before": 1, "same": 0, "after": 1,
                                                 "unclear": 0, "history_unresolved": 0})
            self.assertEqual(pr["same_pair_outcomes"], {"before": 1, "same": 0, "after": 1,
                                                        "unclear": 0, "unavailable": 0})
            self.assertEqual(pr["file_counts"]["mixed"], 1)
            self.assertEqual(stats["rq1_snapshot_baseline"]["rq1_pr_timing"], pr)
            baseline = stats["rq1_name_baseline"]
            self.assertEqual((baseline["same"], baseline["pr"]["before"]), (1, 1))
            self.assertEqual(baseline["pr_timing"]["pair_counts"]["before"], 1)
            self.assertEqual(baseline["pr_timing"]["file_counts"]["before"], 1)
        self.assertEqual(sum(summaries["manual"]["rq1_pr_timing"]["file_counts"].values()), 0)
        row = rows[0]
        self.assertEqual((row["file_timing"], row["pr_adjusted_file_timing"], row["snapshot_pr_adjusted_file_timing"]),
                         ("Same", "Mixed", "Mixed"))
        edges = {edge["module_path"]: edge for edge in json.loads(row["module_results"])}
        self.assertEqual(edges[self.alpha]["pr_adjusted_timing"], "Before")
        self.assertEqual(edges[self.beta]["pr_adjusted_timing"], "After")
        for module_path, module_sha in ((self.alpha, alpha), (self.beta, beta)):
            edge = edges[module_path]
            self.assertEqual((edge["test_add_commit"], edge["module_add_commit"]), (squash, squash))
            self.assertEqual((edge["pr"]["test_add_commit"], edge["pr"]["module_add_commit"]), (test, module_sha))
            self.assertEqual((edge["pr"]["number"], edge["pr"]["base"], edge["pr"]["head"], edge["pr"]["commit_count"]),
                             (101, base, alpha, 3))
            self.assertEqual((edge["pr"]["verification"], edge["pr"]["squash_parent"]), ("identical_tree", base))
        # Detailed outputs do not change measurements.
        self.assertEqual(self.compare(include_pairs=False)[0], summaries)
        off, off_rows = self.compare(pr_mode="off")
        self.assertNotIn("rq1_pr_timing", off["included"])
        self.assertNotIn("pr_timing", off["included"]["rq1_name_baseline"])
        self.assertNotIn("pr_adjusted_file_timing", off_rows[0])
        self.assertEqual(off["included"]["rq1_pair_same"], 2)

    def test_renames_inside_and_after_squash_use_historical_paths(self):
        self.initial()
        self.git("checkout", "-qb", "feature")
        t = self.commit("Draft test", {"tests/test_draft.py": self.check_alpha})
        m = self.commit("Draft module", {"src/pkg/draft.py": self.alpha_source})
        head = self.commit("Rename draft paths", {"tests/test_draft.py": None, self.test: self.check_alpha,
                                                  "src/pkg/draft.py": None, self.alpha: self.alpha_source})
        squash = self.squash()
        self.git("update-ref", "refs/pr/101", head)
        moved = "tests/nested/test_alpha.py"
        self.commit("Move test after merge", {self.test: None, moved: self.check_alpha})
        summary, rows = self.compare(test=moved)
        row = rows[0]
        for edge in (json.loads(row["module_results"])[0], json.loads(row["snapshot_module_results"])[0],
                     json.loads(row["name_baseline"])):
            self.assertEqual((edge["test_origin_path"], edge["module_origin_path"]), (self.test, self.alpha))
            self.assertEqual((edge["test_add_commit"], edge["module_add_commit"]), (squash, squash))
            self.assertEqual((edge["pr"]["test_add_commit"], edge["pr"]["module_add_commit"]), (t, m))
            self.assertEqual(edge["pr_adjusted_timing"], "Before")
        self.assertEqual(summary["included"]["rq1_pr_timing"]["pair_counts"]["before"], 1)

    def test_missing_ambiguous_and_mismatched_refs_stay_same(self):
        self.initial()
        self.git("checkout", "-qb", "feature")
        test = self.commit("Test first", {self.test: self.check_alpha})
        head = self.commit("Implementation", {self.alpha: self.alpha_source})
        squash = self.squash()

        def check(status):
            edge = {"test_add_commit": squash, "module_add_commit": squash, "timing": "Same",
                    "test_origin_path": self.test, "module_origin_path": self.alpha}
            PRTiming(self.repo).annotate([edge])
            self.assertEqual(edge["pr"]["status"], status)
            self.assertEqual((edge["pr"]["timing"], edge["pr_adjusted_timing"]), ("unavailable", "Same"))

        check("no_ref")
        self.git("update-ref", "refs/pr/101", test)
        check("tree_mismatch")
        self.git("update-ref", "refs/pull/101/head", head)
        check("ambiguous_ref")
        self.git("update-ref", "-d", "refs/pr/101")
        self.git("update-ref", "refs/pull/101/head", squash)
        check("ancestry_mismatch")

    @staticmethod
    def _cache_edge(squash, test, module):
        return {"test_add_commit": squash, "module_add_commit": squash, "timing": "Same",
                "test_origin_path": test, "module_origin_path": module}

    def test_persistent_verified_pr_cache_preserves_pair_evidence(self):
        self.initial()
        self.git("checkout", "-qb", "feature")
        self.commit("Test first", {self.test: self.check_alpha})
        head = self.commit("Module later", {self.alpha: self.alpha_source})
        squash = self.squash()
        self.git("update-ref", "refs/pr/101", head)
        cache_dir = self.root / "pr-cache"
        first = self._cache_edge(squash, self.test, self.alpha)
        with record_metrics() as cold:
            PRTiming(self.repo, cache_dir=cache_dir).annotate([first])
        self.assertEqual(first["pr_adjusted_timing"], "Before")
        self.assertEqual(cold.snapshot()["counters"].get("pr_head_cache_writes"), 1)
        self.assertEqual(cold.snapshot()["counters"].get("pr_path_cache_writes"), 2)
        self.assertEqual(cold.snapshot()["counters"].get("pr_pair_cache_writes"), 1)
        second = self._cache_edge(squash, self.test, self.alpha)
        with (record_metrics() as warm,
              patch.object(PRTiming, "_verify_equivalence", side_effect=AssertionError("revalidated PR head")),
              patch.object(PRTiming, "_trace", side_effect=AssertionError("retraced PR paths")),
              patch.object(PRTiming, "_ancestor", side_effect=AssertionError("retested PR ancestry"))):
            PRTiming(self.repo, cache_dir=cache_dir).annotate([second])
        self.assertEqual(second, first)
        self.assertEqual(json.dumps(second), json.dumps(first))
        self.assertEqual(warm.snapshot()["counters"].get("pr_head_cache_hits"), 1)
        self.assertEqual(warm.snapshot()["counters"].get("pr_pair_cache_hits"), 1)
        self.git("update-ref", "refs/pr/101", squash)
        changed = self._cache_edge(squash, self.test, self.alpha)
        with record_metrics() as invalidated:
            PRTiming(self.repo, cache_dir=cache_dir).annotate([changed])
        self.assertEqual(changed["pr"]["status"], "ancestry_mismatch")
        self.assertNotIn("pr_pair_cache_hits", invalidated.snapshot()["counters"])
        self.assertNotIn("pr_pair_cache_writes", invalidated.snapshot()["counters"])

    def test_persistent_pr_path_cache_and_inventory_mutation_retry(self):
        self.initial()
        self.git("checkout", "-qb", "feature")
        self.commit("Module B", {self.beta: self.beta_source})
        self.commit("Test checks both", {self.test: self.check_both})
        head = self.commit("Module A", {self.alpha: self.alpha_source})
        squash = self.squash()
        self.git("update-ref", "refs/pr/101", head)
        cache_dir = self.root / "pr-cache"
        first = self._cache_edge(squash, self.test, self.alpha)
        PRTiming(self.repo, cache_dir=cache_dir).annotate([first])
        second = self._cache_edge(squash, self.test, self.beta)
        expected = self._cache_edge(squash, self.test, self.beta)
        PRTiming(self.repo).annotate([expected])
        original = GitFileHistory.trace_files
        traces = []

        def changed_during_trace(history, paths):
            traces.append(set(paths))
            if len(traces) == 1:
                # Simulate a fetch of an old blob while replaying the remaining
                # pair, without any remote or modification of pinned refs.
                subprocess.check_output(["git", "-C", str(self.repo), "hash-object", "-w", "--stdin"],
                                        input=b"new local evidence")
            return original(history, paths)

        with (record_metrics() as metrics,
              patch.object(GitFileHistory, "trace_files", autospec=True, side_effect=changed_during_trace)):
            PRTiming(self.repo, cache_dir=cache_dir).annotate([second])
        self.assertEqual(traces, [{self.beta}, {self.test, self.beta}])
        self.assertEqual(second, expected)
        self.assertEqual(metrics.snapshot()["counters"].get("pr_cache_invalidated_hits"), 2)
        self.assertNotIn("pr_pair_cache_writes", metrics.snapshot()["counters"])

    def test_cache_does_not_checkpoint_pr_acquisition_or_missing_refs(self):
        self.initial()
        self.git("checkout", "-qb", "feature")
        self.commit("Test first", {self.test: self.check_alpha})
        head = self.commit("Module later", {self.alpha: self.alpha_source})
        squash = self.squash()
        cache_dir = self.root / "pr-cache"
        missing = self._cache_edge(squash, self.test, self.alpha)
        with record_metrics() as unavailable:
            PRTiming(self.repo, cache_dir=cache_dir).annotate([missing])
        self.assertEqual(missing["pr"]["status"], "no_ref")
        self.assertNotIn("pr_head_cache_writes", unavailable.snapshot()["counters"])

        def acquire(*args):
            self.git("update-ref", "refs/pr/101", head)
            return True

        fetched = self._cache_edge(squash, self.test, self.alpha)
        with (record_metrics() as mutated,
              patch("COMMON.rq1_pr_timing.resolve_remote", return_value="remote"),
              patch("COMMON.rq1_pr_timing.fetch_pr_refs", side_effect=acquire) as fetch):
            PRTiming(self.repo, mode="fetch", cache_dir=cache_dir).annotate([fetched])
        self.assertEqual(fetch.call_count, 1)
        self.assertEqual(fetched["pr_adjusted_timing"], "Before")
        self.assertNotIn("pr_pair_cache_writes", mutated.snapshot()["counters"])
        stable = self._cache_edge(squash, self.test, self.alpha)
        with record_metrics() as stable_metrics:
            PRTiming(self.repo, mode="fetch", cache_dir=cache_dir).annotate([stable])
        self.assertEqual(stable, fetched)
        self.assertEqual(stable_metrics.snapshot()["counters"].get("pr_pair_cache_writes"), 1)

    def test_incomparable_verified_pr_edges_remain_same(self):
        base = self.initial()
        self.git("checkout", "-qb", "feature")
        self.commit("Test independently", {self.test: self.check_alpha})
        self.git("checkout", "-qb", "parallel", base)
        self.commit("Module independently", {self.alpha: self.alpha_source})
        self.git("checkout", "-q", "feature")
        self.git("merge", "-qm", "Merge feature branch", "parallel")
        head = self.git("rev-parse", "HEAD")
        squash = self.squash()
        self.git("update-ref", "refs/pr/101", head)
        summaries, rows = self.compare()
        pr = summaries["included"]["rq1_pr_timing"]
        self.assertEqual((pr["same_pair_outcomes"]["unclear"], pr["pair_counts"]["same"]), (1, 1))
        self.assertEqual(json.loads(rows[0]["module_results"])[0]["pr"]["status"], "verified")
        # The independent head/path proofs are still valid, but incomparable
        # ordering must be freshly evaluated; never persist an unclear pair.
        directory = self.root / "pr-cache"
        first = self._cache_edge(squash, self.test, self.alpha)
        second = self._cache_edge(squash, self.test, self.alpha)
        with record_metrics() as cold:
            PRTiming(self.repo, cache_dir=directory).annotate([first])
        self.assertEqual(first["pr"]["timing"], "unclear")
        self.assertNotIn("pr_pair_cache_writes", cold.snapshot()["counters"])
        with record_metrics() as warm:
            PRTiming(self.repo, cache_dir=directory).annotate([second])
        self.assertEqual(first, second)
        self.assertNotIn("pr_pair_cache_hits", warm.snapshot()["counters"])
        self.assertEqual(warm.snapshot()["counters"].get("pr_path_cache_hits"), 2)

    def test_explicit_fetch_once_and_local_replay_preserve_main_and_tags(self):
        self.initial()
        self.git("checkout", "-qb", "feature")
        self.commit("Test first", {self.test: self.check_alpha})
        head = self.commit("Implementation", {self.alpha: self.alpha_source})
        pin = self.squash()
        self.git("update-ref", "refs/pull/101/head", head)
        self.git("branch", "-D", "feature")
        downstream = self.root / "downstream"
        self.git("clone", "--no-tags", self.repo.as_uri(), str(downstream))
        refs = self.git("for-each-ref", "--format=%(refname) %(objectname)", "refs/heads", "refs/remotes", "refs/tags", repo=downstream)
        fetch_head = downstream / ".git" / "FETCH_HEAD"
        initial_fetch_head = fetch_head.read_bytes() if fetch_head.exists() else None
        unavailable = self.compare(repo=downstream)[0]["included"]["rq1_pr_timing"]
        self.assertEqual(unavailable["same_pair_outcomes"]["unavailable"], 1)
        with patch("COMMON.rq1_pr_timing.fetch_pr_refs", wraps=fetch_pr_refs) as acquire:
            fetched, _ = self.compare(repo=downstream, pr_mode="fetch")
        self.assertEqual(acquire.call_count, 1)
        self.assertEqual(self.git("rev-parse", "refs/pr/101", repo=downstream), head)
        self.assertEqual(self.git("rev-parse", "HEAD", repo=downstream), pin)
        self.assertEqual(self.git("for-each-ref", "--format=%(refname) %(objectname)", "refs/heads", "refs/remotes", "refs/tags", repo=downstream), refs)
        self.assertEqual(fetch_head.read_bytes() if fetch_head.exists() else None, initial_fetch_head)
        self.assertEqual(fetched["included"]["rq1_pr_timing"]["pair_counts"]["before"], 1)
        self.assertEqual(self.compare(repo=downstream)[0], fetched)

    def test_bound_rejects_preexisting_predecessor(self):
        base = self.commit("Existing source", {"src/pkg/old.py": self.alpha_source})
        head = self.commit("Rename existing source", {"src/pkg/old.py": None, self.alpha: self.alpha_source})
        history = GitFileHistory(self.repo, head, lower_bound=base, allow_fetch=False)
        birth = history.trace_files([self.alpha])[self.alpha]
        self.assertIsNone(birth["sha"])
        self.assertIn("verified base", birth["note"])

    def test_single_commit_pr_records_verified_same(self):
        self.initial()
        self.git("checkout", "-qb", "feature")
        head = self.commit("Test and implementation together", {self.test: self.check_alpha,
                                                                  self.alpha: self.alpha_source})
        self.squash()
        self.git("update-ref", "refs/pr/101", head)
        summaries, rows = self.compare()
        timing = summaries["included"]["rq1_pr_timing"]
        self.assertEqual((timing["same_pair_outcomes"]["same"], timing["pair_counts"]["same"]), (1, 1))
        self.assertEqual(json.loads(rows[0]["module_results"])[0]["pr"]["commit_count"], 1)

    def test_stale_pr_branch_exact_delta_validates_after_unrelated_main_change(self):
        base = self.initial()
        self.git("checkout", "-qb", "feature")
        test = self.commit("Test first", {self.test: self.check_alpha})
        implementation = self.commit("Implementation", {self.alpha: self.alpha_source})
        self.git("checkout", "-q", "main")
        parent = self.commit("Unrelated main change", {"README.md": "Unrelated docs\n"})
        squash = self.squash()
        self.git("update-ref", "refs/pr/101", implementation)
        summaries, rows = self.compare()
        edge = json.loads(rows[0]["module_results"])[0]
        self.assertEqual(edge["pr_adjusted_timing"], "Before")
        self.assertEqual((edge["pr"]["verification"], edge["pr"]["base"], edge["pr"]["squash_parent"]),
                         ("exact_delta", base, parent))
        self.assertEqual((edge["pr"]["test_add_commit"], edge["pr"]["module_add_commit"], edge["pr"]["squash"]),
                         (test, implementation, squash))
        self.assertEqual(summaries["included"]["rq1_pr_timing"]["pair_counts"]["before"], 1)

    def test_stale_pr_branch_overlapping_change_rejects_delta(self):
        base = self.commit("Initial project", {"src/pkg/__init__.py": "", "README.md": "Original docs\n"})
        self.git("checkout", "-qb", "feature")
        self.commit("Test first", {self.test: self.check_alpha})
        head = self.commit("Implementation and docs", {self.alpha: self.alpha_source, "README.md": "PR docs\n"})
        self.git("checkout", "-q", "main")
        parent = self.commit("Overlapping main docs change", {"README.md": "Main docs\n"})
        # The squash includes both code additions but resolved a docs conflict.
        self.commit("New feature (#101)", {self.test: self.check_alpha, self.alpha: self.alpha_source,
                                            "README.md": "Combined docs\n"})
        self.git("update-ref", "refs/pr/101", head)
        summaries, rows = self.compare()
        edge = json.loads(rows[0]["module_results"])[0]
        self.assertEqual((edge["pr"]["status"], edge["pr_adjusted_timing"]), ("tree_mismatch", "Same"))
        self.assertEqual((edge["pr"]["verification"], edge["pr"]["base"], edge["pr"]["squash_parent"]),
                         ("", base, parent))
        self.assertEqual(summaries["included"]["rq1_pr_timing"]["same_pair_outcomes"]["unavailable"], 1)

    def test_pr_forked_before_latest_merge_base_verifies_branch_local_births(self):
        earlier_fork = self.initial()
        self.git("checkout", "-qb", "feature")
        test = self.commit("Test first", {self.test: self.check_alpha})
        implementation = self.commit("Implementation", {self.alpha: self.alpha_source})
        self.git("checkout", "-q", "main")
        merge_base = self.commit("First unrelated main change", {"README.md": "First docs\n"})
        self.git("checkout", "-q", "feature")
        self.git("merge", "--no-ff", "-qm", "Update feature from main", "main")
        head = self.git("rev-parse", "HEAD")
        self.git("checkout", "-q", "main")
        parent = self.commit("Second unrelated main change", {"README.md": "More docs\n"})
        self.squash()
        self.git("update-ref", "refs/pr/101", head)
        # The test/implementation births predate the latest shared merge base
        # but are not in its ancestry. They are still distinct PR commits.
        bounded = GitFileHistory(self.repo, head, lower_bound=merge_base, allow_fetch=False)
        self.assertFalse(bounded._is_ancestor(merge_base, test))
        self.assertFalse(bounded._is_ancestor(test, merge_base))
        self.assertEqual(bounded.trace_files([self.test, self.alpha])[self.test]["sha"], test)
        self.assertEqual(set(bounded._boundaries), {earlier_fork, merge_base})
        summaries, rows = self.compare()
        edge = json.loads(rows[0]["module_results"])[0]
        self.assertEqual(edge["pr_adjusted_timing"], "Before")
        self.assertEqual((edge["pr"]["verification"], edge["pr"]["base"], edge["pr"]["squash_parent"]),
                         ("exact_delta", merge_base, parent))
        self.assertEqual((edge["pr"]["test_add_commit"], edge["pr"]["module_add_commit"]),
                         (test, implementation))
        self.assertEqual(summaries["included"]["rq1_pr_timing"]["pair_counts"]["before"], 1)

    def test_bound_rejects_predecessor_at_earlier_external_parent(self):
        legacy = "src/pkg/legacy.py"
        earlier_fork = self.commit("Legacy source", {legacy: self.alpha_source})
        self.git("checkout", "-qb", "feature")
        self.commit("Rename legacy source", {legacy: None, self.alpha: self.alpha_source})
        self.git("checkout", "-q", "main")
        merge_base = self.commit("Delete legacy source on main", {legacy: None})
        self.git("checkout", "-q", "feature")
        self.git("merge", "-s", "ours", "-qm", "Retain renamed legacy source", "main")
        head = self.git("rev-parse", "HEAD")
        bounded = GitFileHistory(self.repo, head, lower_bound=merge_base, allow_fetch=False)
        self.assertEqual(bounded.regular_paths_at(merge_base, [legacy]), set())
        birth = bounded.trace_files([self.alpha])[self.alpha]
        self.assertEqual(set(bounded._boundaries), {earlier_fork, merge_base})
        self.assertIsNone(birth["sha"])
        self.assertIn("earlier parent boundary", birth["note"])

    def test_missing_ref_in_batch_does_not_discard_available_ref(self):
        sha = self.initial()
        self.git("update-ref", "refs/pull/101/head", sha)
        downstream = self.root / "downstream"
        self.git("clone", "--no-tags", self.repo.as_uri(), str(downstream))
        self.assertTrue(fetch_pr_refs(downstream, "origin", [101, 102]))
        self.assertEqual(self.git("rev-parse", "refs/pr/101", repo=downstream), sha)
        self.assertEqual(self.git("for-each-ref", "--format=%(refname)", "refs/pr", repo=downstream), "refs/pr/101")

    def test_transport_error_does_not_retry_every_missing_ref(self):
        calls = []

        def run(args, **kwargs):
            if "for-each-ref" in args:
                return subprocess.CompletedProcess(args, 0, b"", b"")
            calls.append((args, kwargs))
            return subprocess.CompletedProcess(args, 128, b"", b"Could not resolve host")

        with patch("COMMON.git_remote.subprocess.run", side_effect=run):
            self.assertFalse(fetch_pr_refs(self.repo, "origin", range(1, 130)))
        self.assertEqual(len(calls), 1)
        args, options = calls[0]
        self.assertIn("--no-write-fetch-head", args)
        self.assertEqual(options["env"]["GIT_TERMINAL_PROMPT"], "0")
        self.assertEqual(options["timeout"], 180)

    def test_pr_fetch_forces_c_locale_so_localized_missing_refs_split(self):
        local_refs = set()

        def run(args, **kwargs):
            if "for-each-ref" in args:
                output = "".join(f"{ref}\n" for ref in sorted(local_refs)).encode("ascii")
                return subprocess.CompletedProcess(args, 0, output, b"")
            request = kwargs["input"].decode("ascii")
            if "refs/pull/102/head" in request:
                if kwargs["env"].get("LC_ALL") == "C":
                    error = b"fatal: couldn't find remote ref refs/pull/102/head"
                else:
                    error = "fatal: 无法找到远程引用 refs/pull/102/head".encode("utf-8")
                return subprocess.CompletedProcess(args, 128, b"", error)
            local_refs.add("refs/pr/101")
            return subprocess.CompletedProcess(args, 0, b"", b"")

        with patch("COMMON.git_remote.subprocess.run", side_effect=run):
            self.assertTrue(fetch_pr_refs(self.repo, "origin", [101, 102]))
        self.assertEqual(local_refs, {"refs/pr/101"})


if __name__ == "__main__":
    unittest.main()
