import subprocess
from tempfile import TemporaryDirectory
import unittest

from COMMON.git_remote import resolve_remote


class GitRemoteTests(unittest.TestCase):
    def test_remote_selection_uses_effective_repository_configuration(self):
        with TemporaryDirectory() as repo:
            def git(*args):
                subprocess.run(["git", "-C", repo, *args], capture_output=True, check=True)

            git("init", "-b", "main")
            for name in ("team.Mirror", "backup"):
                git("remote", "add", name, "file:///unreachable")
            with self.assertRaisesRegex(ValueError, "Multiple Git remotes"):
                resolve_remote(repo)
            self.assertIsNone(resolve_remote(repo, promisor_only=True))

            git("config", "branch.main.remote", "backup")
            self.assertEqual(resolve_remote(repo), "backup")
            git("config", "remote.team.Mirror.promisor", "yes")
            self.assertEqual(resolve_remote(repo), "team.Mirror")
            git("config", "remote.backup.promisor", "on")
            self.assertEqual(resolve_remote(repo, promisor_only=True), "backup")
            git("config", "--add", "remote.backup.promisor", "false")
            self.assertEqual(resolve_remote(repo), "team.Mirror")

            git("config", "extensions.partialClone", "backup")
            self.assertEqual(resolve_remote(repo, promisor_only=True), "backup")
            self.assertEqual(resolve_remote(repo, "team.Mirror"), "team.Mirror")
            with self.assertRaisesRegex(ValueError, "Unknown Git remote"):
                resolve_remote(repo, "unknown")


if __name__ == "__main__":
    unittest.main()
