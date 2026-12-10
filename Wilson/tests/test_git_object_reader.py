"""Regression coverage for process-owned offline Git object readers."""
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from COMMON.git_object_reader import (
    close_git_object_readers,
    git_object_reader,
    invalidate_git_object_reader,
)
from COMMON.performance_metrics import record_metrics
from COMMON.tools_repo import RepoControl, _MissingLocalBlobs


class GitObjectReaderTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.root = Path(temp.name)
        self.addCleanup(temp.cleanup)
        self.addCleanup(close_git_object_readers)
        self.repo = self.root / "repo"
        self.repo.mkdir()
        self.git("init", "-q")

    def git(self, *args, repo=None, data=None):
        return subprocess.run(
            ["git", "-C", str(repo or self.repo), *args], input=data,
            capture_output=True, check=True,
        ).stdout

    def oid(self, data, *, write=True, repo=None):
        args = ("hash-object", "-w", "--stdin") if write else ("hash-object", "--stdin")
        return self.git(*args, repo=repo, data=data).decode("ascii").strip()

    def test_reuses_only_two_pipes_and_preserves_exact_bytes(self):
        # These sources include CRLF, invalid UTF-8, a NUL, and an empty blob.
        values = [b"alpha\r\n\xff\0beta\n", b"", b"tail without newline"]
        selected = [(f"weird\n\tpath-{i}.py", self.oid(data)) for i, data in enumerate(values)]
        oids = [oid for _, oid in selected]
        with record_metrics() as metrics:
            for _ in range(5):
                control = RepoControl(repo_path=self.repo, allow_fetch=False, batch=True)
                self.assertEqual(control._missing_blobs(oids), [])
                self.assertEqual(
                    [text.encode("utf-8", errors="surrogateescape")
                     for _, text in control._read_blobs_batch(selected)], values,
                )
        counters = metrics.snapshot()["counters"]
        self.assertEqual(counters["git_batch_starts"], 2)
        self.assertEqual(counters["git_object_check_requests"], 15)
        self.assertEqual(counters["git_object_read_requests"], 15)
        self.assertGreaterEqual(counters["git_batch_reader_reuses"], 8)

    def test_missing_object_is_not_cached_and_repository_reads_are_isolated(self):
        data = b"later local acquisition\n"
        oid = self.oid(data, write=False)
        ctl = RepoControl(repo_path=self.repo, allow_fetch=False)
        self.assertEqual(ctl._missing_blobs([oid]), [oid])
        self.assertEqual(ctl._missing_blobs([oid, oid]), [oid, oid])
        self.oid(data)
        self.assertEqual(ctl._missing_blobs([oid]), [])
        self.assertEqual(dict(ctl._read_blobs_batch([("new.py", oid)])), {"new.py": data.decode()})
        other = self.root / "other"
        other.mkdir()
        self.git("init", "-q", repo=other)
        other_control = RepoControl(repo_path=other, allow_fetch=False)
        self.assertEqual(other_control._missing_blobs([oid]), [oid])
        self.assertEqual(ctl._missing_blobs([oid]), [])

    def test_explicit_fetch_only_and_reader_invalidation(self):
        data = b"not yet present"
        oid = self.oid(data, write=False)
        # Real Git pinning requires a commit when reporting unavailable evidence.
        self.git("config", "user.name", "Test")
        self.git("config", "user.email", "test@example.invalid")
        self.git("config", "commit.gpgsign", "false")
        self.git("commit", "--allow-empty", "-qm", "baseline")
        ctl = RepoControl(repo_path=self.repo, allow_fetch=False)
        with patch("COMMON.tools_repo.fetch_blob_batches") as fetch:
            with self.assertRaises(_MissingLocalBlobs):
                ctl._prefetch_missing([oid])
            fetch.assert_not_called()
        with git_object_reader(self.repo) as first:
            self.assertEqual(first.env["GIT_NO_LAZY_FETCH"], "1")
            self.assertEqual(first.env["GIT_ALLOW_PROTOCOL"], "")
            self.assertEqual(first.check([oid]), ["missing"])

        def explicit(repo, remote, oids, *, check):
            self.assertEqual(list(oids), [oid])
            self.assertEqual(remote, "origin")
            self.assertTrue(check)
            self.oid(data)

        fetching = RepoControl(repo_path=self.repo, allow_fetch=True)
        with patch("COMMON.tools_repo.resolve_remote", return_value="origin"), \
                patch("COMMON.tools_repo.fetch_blob_batches", side_effect=explicit) as fetch:
            fetching._prefetch_missing([oid])
            self.assertEqual(fetch.call_count, 1)
        with git_object_reader(self.repo) as second:
            self.assertIsNot(first, second)
            self.assertEqual(second.env["GIT_ALLOW_PROTOCOL"], "")
            self.assertEqual(second.read_blob(oid, "new.py"), data)

    def test_early_generator_close_and_dead_reader_recovery(self):
        first = self.oid(b"one")
        second = self.oid(b"two")
        ctl = RepoControl(repo_path=self.repo, allow_fetch=False)
        stream = ctl._read_blobs_batch([("first.py", first), ("second.py", second)])
        self.assertEqual(next(stream), ("first.py", "one"))
        stream.close()
        self.assertEqual(dict(ctl._read_blobs_batch([("second.py", second)])), {"second.py": "two"})

        with git_object_reader(self.repo) as reader:
            process = reader.pipes["read"]
            process.kill()
            process.wait()
            self.assertEqual(reader.read_blob(first, "first.py"), b"one")
            self.assertIsNot(reader.pipes["read"], process)
            process = reader.pipes["read"]
            invalidate_git_object_reader(self.repo)
            self.assertIsNotNone(process.poll())
        close_git_object_readers()
        self.assertEqual(dict(ctl._read_blobs_batch([("first.py", first)])), {"first.py": "one"})

    def test_replace_refs_are_not_silently_cached(self):
        old = self.oid(b"old")
        new = self.oid(b"new")
        with git_object_reader(self.repo) as reader:
            self.assertEqual(reader.read_blob(old, "source.py"), b"old")
        self.git("replace", old, new)
        with git_object_reader(self.repo) as reader:
            self.assertEqual(reader.read_blob(old, "source.py"), b"new")
        self.git("replace", "-d", old)
        with git_object_reader(self.repo) as reader:
            self.assertEqual(reader.read_blob(old, "source.py"), b"old")

    @unittest.skipUnless(hasattr(os, "fork"), "fork semantics only on POSIX")
    def test_fork_does_not_inherit_parent_pipes(self):
        oid = self.oid(b"parent and child")
        with git_object_reader(self.repo) as parent:
            self.assertEqual(parent.read_blob(oid, "child.py"), b"parent and child")
            parent_process = parent.pipes["read"]
            child = os.fork()
            if child == 0:
                try:
                    with git_object_reader(self.repo) as reader:
                        assert reader is not parent
                        assert reader.pid == os.getpid()
                        assert reader.read_blob(oid, "child.py") == b"parent and child"
                        assert reader.pipes["read"].pid != parent_process.pid
                    close_git_object_readers()
                    os._exit(0)
                except BaseException:
                    os._exit(1)
            _, status = os.waitpid(child, 0)
            self.assertEqual(os.waitstatus_to_exitcode(status), 0)
            self.assertIsNone(parent_process.poll())
            self.assertEqual(parent.read_blob(oid, "parent.py"), b"parent and child")


if __name__ == "__main__":
    unittest.main()
