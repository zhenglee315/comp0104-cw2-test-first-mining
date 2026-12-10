"""Pin- and evidence-bound Origin group reuse in a real small Git repository."""
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from COMMON import rq1_origin
from COMMON.tools_repo import RepoTestAnalysis


class OriginEvidenceCacheTests(unittest.TestCase):
    def setUp(self):
        workspace = tempfile.TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.repo = Path(workspace.name) / "repo"
        self.repo.mkdir()
        self.cache = Path(workspace.name) / "private_cache"
        self.git("init", "-q")
        self.git("config", "user.name", "Cache test")
        self.git("config", "user.email", "test@example.invalid")
        self.git("config", "commit.gpgsign", "false")
        self.write("pkg/__init__.py", "")
        self.write("pkg/value.py", "def read():\n    return 1\n")
        self.commit("Production module")
        self.test = "tests/test_value.py"
        self.write(self.test, "from pkg.value import read\n\ndef test_value():\n    assert read() == 1\n")
        self.pin = self.commit("Check the value")

    def git(self, *args):
        return subprocess.check_output(["git", "-C", str(self.repo), *args], text=True).strip()

    def write(self, path, content):
        f = self.repo / path
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(content)

    def commit(self, message):
        self.git("add", "-A")
        self.git("commit", "-qm", message)
        return self.git("rev-parse", "HEAD")

    def compare(self, cache):
        return RepoTestAnalysis.compare_modes(
            "example", self.repo, self.pin, {"included": {self.test: ()}},
            include_pairs=True, target_basis="origin", methods=["assertion"],
            pr_mode="off", allow_fetch=False, rq1_cache_dir=cache
        )

    def test_successful_origin_group_reused_and_evidence_change_invalidates(self):
        cold = self.compare(None)
        warmup = self.compare(self.cache)
        self.assertEqual(cold, warmup)
        self.assertTrue(list((self.cache / "origin").rglob("*.json.gz")))
        with patch.object(rq1_origin, "_group", side_effect=AssertionError("must use validated cache")):
            hit = self.compare(self.cache)
        # Nested JSON evidence must remain semantically identical, too.
        self.assertEqual(cold[0], hit[0])
        for before, after in zip(cold[1], hit[1], strict=True):
            self.assertEqual(set(before), set(after))
            for k in before:
                if isinstance(before[k], str) and before[k].startswith(("[", "{")):
                    self.assertEqual(json.loads(before[k]), json.loads(after[k]), k)
                else:
                    self.assertEqual(before[k], after[k], k)
        # New ref at the same immutable pin invalidates the evidence inventory.
        self.git("update-ref", "refs/pr/1", self.pin)
        with patch.object(rq1_origin, "_group", wraps=rq1_origin._group) as compute:
            self.compare(self.cache)
            self.assertGreater(compute.call_count, 0)

    def test_incomplete_group_is_never_reused(self):
        failed = {(self.test, frozenset()): rq1_origin._unresolved(
            self.test, self.pin, "Historical source unavailable")}
        self.assertIsNone(rq1_origin._encode_origin_group(failed, True))
        self.assertIsNone(rq1_origin._decode_origin_group(
            {"unexpected": "value"}, self.pin, [(self.test, self.test, ())], True))


if __name__ == "__main__":
    unittest.main()
