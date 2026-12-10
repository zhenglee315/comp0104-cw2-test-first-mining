"""MIDX preparation is metadata-only, offline and optional."""
from pathlib import Path
import subprocess
import tempfile
import unittest

from Wilson.scripts.git_pack_index import prepare_multi_pack_index


class GitPackIndexTests(unittest.TestCase):
    def test_midx_does_not_rewrite_packs_or_refs(self):
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory) / "repo"
            repo.mkdir()
            def git(*args):
                return subprocess.check_output(["git", "-C", str(repo), *args], text=True).strip()
            git("init", "-q")
            git("config", "user.name", "Test")
            git("config", "user.email", "test@example.invalid")
            git("config", "commit.gpgsign", "false")
            (repo / "file.py").write_text("VALUE = 1\n")
            git("add", ".")
            git("commit", "-qm", "first")
            git("repack", "-ad")
            packs = repo / ".git" / "objects" / "pack"
            objects = {p.name: p.read_bytes() for p in packs.glob("*.pack")}
            refs = git("for-each-ref", "--format=%(refname) %(objectname)")
            self.assertTrue(objects)
            self.assertEqual(prepare_multi_pack_index(repo)["status"], "small_pack_count")
            result = prepare_multi_pack_index(repo, min_packs=1)
            if result["status"] == "unavailable":
                self.skipTest("Git multi-pack-index is unsupported on this installation")
            self.assertEqual(result["status"], "ready")
            self.assertEqual(objects, {p.name: p.read_bytes() for p in packs.glob("*.pack")})
            self.assertEqual(refs, git("for-each-ref", "--format=%(refname) %(objectname)"))
            git("multi-pack-index", "verify")
            self.assertEqual(prepare_multi_pack_index(repo, min_packs=1)["status"], "ready")
            git("config", "core.multiPackIndex", "false")
            self.assertEqual(prepare_multi_pack_index(repo, min_packs=1)["status"], "disabled_by_git_config")

    def test_missing_repository_is_graceful(self):
        with tempfile.TemporaryDirectory() as directory:
            self.assertEqual(prepare_multi_pack_index(Path(directory) / "absent")["status"], "missing_clone")


if __name__ == "__main__":
    unittest.main()
