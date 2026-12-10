"""RQ1 memoization is reusable only for identical validated local evidence."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
import gzip
import json
import subprocess

from COMMON.evidence_cache import DiskEvidenceCache, contains_retryable_evidence
from Wilson.scripts.repository_analysis import _compare_rq1_repository, _valid_cached_comparison


class EvidenceCacheTests(TestCase):
    @staticmethod
    def git(repo, *args, input=None):
        return subprocess.check_output(["git", "-C", str(repo), *args], input=input).strip().decode()

    def repository(self, root):
        repo = Path(root) / "repo"
        repo.mkdir()
        self.git(repo, "init", "-q")
        self.git(repo, "config", "user.email", "cache@example.invalid")
        self.git(repo, "config", "user.name", "Cache Test")
        (repo / "test_example.py").write_text("from example import number\ndef test_number(): assert number() == 1\n")
        (repo / "example.py").write_text("def number(): return 1\n")
        self.git(repo, "add", ".")
        self.git(repo, "commit", "-q", "-m", "initial")
        return repo, self.git(repo, "rev-parse", "HEAD")

    def test_exact_payload_and_inventory_invalidation(self):
        with TemporaryDirectory() as root:
            repo, sha = self.repository(root)
            directory = Path(root) / "cache"
            inputs = {"sha": sha, "filters": frozenset({"z", "a"})}
            payload = {"ordered": {"z": 1, "a": 2}, "number": 42}
            with patch("COMMON.evidence_cache._implementation_fingerprint", return_value="version-a"):
                cache = DiskEvidenceCache.create(repo, directory, "origin")
                self.assertIsNotNone(cache)
                self.assertTrue(cache.store(inputs, payload))
                self.assertEqual(list(cache.load(inputs)["ordered"]), ["z", "a"])
                self.assertEqual(cache.load(inputs), payload)
                self.assertIsNone(cache.load({"sha": sha, "filters": frozenset({"a"})}))
                self.assertTrue(cache.still_current())
                # A PR ref can appear without introducing any new objects.
                self.git(repo, "update-ref", "refs/pr/1", sha)
                new = DiskEvidenceCache.create(repo, directory, "origin")
                self.assertFalse(cache.still_current())
                self.assertIsNone(new.load(inputs))
                # Loose object availability can change with every ref unchanged.
                self.assertTrue(new.store(inputs, payload))
                self.git(repo, "hash-object", "-w", "--stdin", input=b"new object")
                latest = DiskEvidenceCache.create(repo, directory, "origin")
                self.assertFalse(new.still_current())
                self.assertIsNone(latest.load(inputs))
                self.assertTrue(latest.store(inputs, payload))
            with patch("COMMON.evidence_cache._implementation_fingerprint", return_value="version-b"):
                changed = DiskEvidenceCache.create(repo, directory, "origin")
                self.assertFalse(latest.still_current())
                self.assertIsNone(changed.load(inputs))

    def test_corrupt_or_modified_payload_is_ignored(self):
        with TemporaryDirectory() as root:
            repo, sha = self.repository(root)
            cache = DiskEvidenceCache.create(repo, Path(root) / "cache", "test")
            self.assertTrue(cache.store(sha, {"count": 42}))
            path = cache._path(cache.key(sha))
            with gzip.open(path, "rt", encoding="ascii") as source:
                envelope = json.load(source)
            envelope["payload"]["count"] = 43
            with gzip.open(path, "wt", encoding="ascii") as out:
                json.dump(envelope, out)
            self.assertIsNone(cache.load(sha))
            path.write_bytes(b"broken")
            self.assertIsNone(cache.load(sha))

    def test_retryable_evidence_not_considered_reusable(self):
        self.assertTrue(contains_retryable_evidence({"pr": {"status": "no_ref"}}))
        self.assertTrue(contains_retryable_evidence({"row": '[{"pr":{"status":"git_error"}}]'}))
        self.assertTrue(contains_retryable_evidence({"message": "Historical source unavailable: old blob"}))
        self.assertTrue(contains_retryable_evidence({"history_note": "Git could not read the blobs required to verify a possible rename."}))
        self.assertTrue(contains_retryable_evidence({"rq1_git_incomplete_files": 1}))
        self.assertFalse(contains_retryable_evidence({"pr": {"status": "no_pr"}, "timing": "History unresolved",
                                                     "history_note": "Found 2 possible additions."}))

    def test_worker_reuses_exact_real_result_and_invalidates_ref_and_policy(self):
        with TemporaryDirectory() as root:
            repo, sha = self.repository(root)
            directory = Path(root) / "cache"
            paths = {"included": {"test_example.py": frozenset()}}
            args = ("sample", str(repo), sha, paths, True, True, None, (), False)
            options = dict(target_basis="origin", allow_fetch=False,
                           methods=("assertion", "baseline"), pr_mode="off",
                           rq1_cache_dir=directory, performance_metrics=True)
            with patch("COMMON.evidence_cache._implementation_fingerprint", return_value="test-version"):
                counts, details, first = _compare_rq1_repository(args, (), (), **options)
                self.assertTrue(_valid_cached_comparison((counts, details), args, options["methods"]))
                self.assertEqual(first["counters"].get("cache_misses"), 1)
                self.assertEqual(first["counters"].get("cache_writes"), 1)
                # A cache hit must not invoke the comparison backend at all.
                with patch("Wilson.scripts.repository_analysis.RepoTestAnalysis.compare_modes",
                           side_effect=AssertionError("unexpected recalculation")):
                    c2, d2, second = _compare_rq1_repository(args, (), (), **options)
                self.assertEqual((c2, d2), (counts, details))
                self.assertEqual(json.dumps(c2), json.dumps(counts))
                self.assertEqual(second["counters"].get("cache_hits"), 1)
                self.assertNotIn("origin_group", second["stages"])
                # Methods/observation basis are research inputs, not cache hints.
                _, _, policy = _compare_rq1_repository(args, (), (), **{**options, "target_basis": "snapshot"})
                self.assertEqual(policy["counters"].get("cache_misses"), 1)
                self.git(repo, "update-ref", "refs/pr/5", sha)
                _, _, changed = _compare_rq1_repository(args, (), (), **options)
                self.assertEqual(changed["counters"].get("cache_misses"), 1)

    def test_invalid_cohort_and_retryable_worker_result_no_cache(self):
        with TemporaryDirectory() as root:
            repo, sha = self.repository(root)
            args = ("sample", str(repo), sha, {"included": {"test_example.py": frozenset()}},
                    True, True, None, (), False)
            summary = {"included": {"rq1_selected": 1, "rq1_status": "baseline_compared",
                                    "rq1_name_baseline": {}}}
            row = {"repo": "sample", "snapshot_sha": sha, "mode": "included", "test_path": "test_example.py",
                   "name_baseline": '{"pr":{"status":"no_ref"}}'}
            opts = dict(target_basis="snapshot", allow_fetch=False, methods=("baseline",),
                        pr_mode="fetch", rq1_cache_dir=Path(root) / "cache", performance_metrics=True)
            self.assertFalse(_valid_cached_comparison((summary, [row]), args, opts["methods"]))
            with patch("Wilson.scripts.repository_analysis.RepoTestAnalysis.compare_modes",
                       return_value=(summary, [row])) as compare:
                _, _, first = _compare_rq1_repository(args, (), (), **opts)
                _, _, second = _compare_rq1_repository(args, (), (), **opts)
                self.assertEqual(compare.call_count, 2)
            self.assertEqual(first["counters"].get("cache_rejected"), 1)
            self.assertEqual(second["counters"].get("cache_misses"), 1)
            self.assertFalse(_valid_cached_comparison((summary, [{**row, "name_baseline": "{}", "test_path": "other.py"}]), args, opts["methods"]))
