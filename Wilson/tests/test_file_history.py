"""Exercise Git history tracing against small local repositories."""

import csv
import json
import os
import subprocess
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from COMMON.tools_history import GitFileHistory
from COMMON.tools_repo import RepoControl


class GitFileHistoryTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.repo = Path(temp.name) / "repo"
        self.repo.mkdir()
        self.git("init", "--quiet")
        self.git("config", "user.name", "Test Author")
        self.git("config", "user.email", "test@example.invalid")
        self.git("config", "commit.gpgsign", "false")

    def git(self, *args, env=None, cwd=None):
        return subprocess.run(
            ["git", "-C", str(cwd or self.repo), *args],
            capture_output=True, text=True, encoding="utf-8", check=True, env=env
        ).stdout.strip()

    def write(self, path, content):
        destination = self.repo / path
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(content, encoding="utf-8")

    def move(self, old_path, new_path):
        destination = self.repo / new_path
        destination.parent.mkdir(parents=True, exist_ok=True)
        (self.repo / old_path).rename(destination)

    def commit(self, message, date):
        self.git("add", "-A")
        env = dict(os.environ, GIT_AUTHOR_DATE=f"{date}T23:30:00-07:00",
                   GIT_COMMITTER_DATE=f"{date}T23:30:00-07:00")
        self.git("commit", "--quiet", "-m", message, env=env)
        return self.git("rev-parse", "HEAD")

    def trace(self, paths, revision="HEAD"):
        return GitFileHistory(str(self.repo), revision).trace_files(paths)

    def assert_origin(self, info, sha, date, changed_files):
        self.assertEqual(info["sha"], sha)
        self.assertEqual(info["author_date"], date)
        self.assertEqual(info["commit_files"], changed_files)

    def assert_unresolved(self, info):
        self.assertIsNone(info["sha"])
        self.assertIsNone(info["author_date"])
        self.assertIsNone(info["commit_files"])
        self.assertTrue(info["note"])

    def test_relative_timing_uses_git_ancestry_even_with_identical_dates(self):
        self.write("README", "project\n")
        root = self.commit("Start", "2024-01-01")
        self.write("test_math.py", "def test_sum(): pass\n")
        test = self.commit("Add test", "2024-01-01")
        self.git("checkout", "--quiet", "-b", "module-work", root)
        self.write("maths.py", "def add(a, b): return a + b\n")
        module = self.commit("Add module independently", "2024-01-01")
        self.git("merge", "--quiet", "--no-edit", test)

        history = GitFileHistory(self.repo, "HEAD")
        self.assertEqual(history.compare_additions(root, test), "Before")
        self.assertEqual(history.compare_additions(test, test), "Same")
        self.assertEqual(history.compare_additions(test, root), "After")
        self.assertEqual(history.compare_additions(test, module), "Unclear")

    def test_root_additions_remain_the_origin_after_modification(self):
        self.write("tests/test_alpha.py", "def test_alpha():\n    assert True\n")
        self.write("tests/test_beta.py", "def test_beta():\n    assert False\n")
        self.write("src/alpha.py", "alpha = 1\n")
        root = self.commit("Add initial source and tests", "2024-01-02")
        self.write("tests/test_alpha.py", "def test_alpha():\n    assert 1 + 1 == 2\n")
        self.commit("Modify one test", "2024-01-05")

        paths = ["tests/test_alpha.py", "tests/test_beta.py"]
        records = self.trace(iter(paths))
        self.assertEqual(set(records), set(paths))
        for path in paths:
            self.assert_origin(records[path], root, "2024-01-02", 3)

    def test_parent_witness_orders_both_directions_without_inventing_origins(self):
        from COMMON.tools_repo import RepoTestAnalysis

        older = {
            "early.py": "def early(): return 1\n",
            "test_first.py": "from late import late\ndef test_first():\n    assert late() == 2\n",
        }
        for path, content in older.items():
            for prefix in ("a", "b"):
                self.write(f"{prefix}-{path}.txt", content)
        self.commit("Record competing identical precursors", "2024-01-01")
        for path, content in older.items():
            for prefix in ("a", "b"):
                (self.repo / f"{prefix}-{path}.txt").unlink()
            self.write(path, content)
        parent = self.commit("Move the older files with ambiguous rename origins", "2024-01-02")
        self.write("late.py", "def late(): return 2\n")
        self.write("test_later.py", "from early import early\ndef test_later():\n    assert early() == 1\n")
        origin = self.commit("Add the later files", "2024-01-03")
        summary, rows = RepoTestAnalysis.compare_modes(
            "example", self.repo, "HEAD", {"included": {"test_first.py": (), "test_later.py": ()}}, include_pairs=True)
        self.assertEqual(summary["included"]["rq1_known_origins"], 0)
        self.assertEqual(summary["included"]["rq1_history_unresolved"], 0)
        self.assertEqual(len(rows), 2)
        for row in rows:
            with self.subTest(test=row["test_path"]):
                first = row["test_path"] == "test_first.py"
                self.assertEqual(row["match_status"], "Matched")
                self.assertEqual(row["timing"], "Before" if first else "After")
                self.assertEqual(row["file_timing"], row["timing"])
                self.assertEqual(row["test_add_commit"], "" if first else origin)
                self.assertEqual(row["module_add_commit"], origin if first else "")
                edge, = json.loads(row["module_results"])
                self.assertEqual(edge["order_witness"], {"commit": parent, "known_origin": origin,
                                                         "path": "test_first.py" if first else "early.py"})

    def test_presence_witness_requires_an_unbroken_regular_file_and_linear_history(self):
        for name in ("stable", "reused", "typed"):
            self.write(name, name)
        root = self.commit("Start", "2024-01-01")
        self.write("new", "new")
        origin = self.commit("Introduce known file", "2024-01-02")
        (self.repo / "reused").unlink()
        (self.repo / "typed").unlink()
        (self.repo / "typed").symlink_to("stable")
        self.commit("Remove and change file type", "2024-01-03")
        (self.repo / "typed").unlink()
        self.write("typed", "typed")
        self.write("reused", "reused")
        self.write("stable", "edited")
        tip = self.commit("Restore regular files and edit the surviving file", "2024-01-04")
        history = GitFileHistory(self.repo, tip)
        self.assertEqual(history.presence_before("stable", origin), root)
        for path in ("new", "missing", "reused", "typed"):
            self.assertIsNone(history.presence_before(path, origin))
        self.assertIsNone(history.presence_before("stable", root))
        self.git("checkout", "-qb", "parallel", root)
        self.write("unrelated", "unrelated")
        self.commit("Parallel addition", "2024-01-05")
        self.git("merge", "--no-edit", tip)
        self.assertIsNone(GitFileHistory(self.repo, "HEAD").presence_before("stable", origin))

    def test_bulk_rank_uses_first_parent_chain_and_falls_back_for_side_branches(self):
        self.write("root", "root")
        root = self.commit("Root", "2024-01-01")
        self.write("left", "left")
        left = self.commit("Independent work", "2024-01-03")
        self.git("checkout", "-qb", "mainline", root)
        self.write("right", "right")
        right = self.commit("Other independent work", "2024-01-02")
        self.git("merge", "--no-edit", left)
        tip = self.git("rev-parse", "HEAD")

        history = GitFileHistory(self.repo, tip)
        with patch.object(history, "_ANCESTRY_QUERIES_BEFORE_INDEX", 1), \
             patch.object(history, "_run", wraps=history._run) as run:
            self.assertEqual(history.compare_additions(root, right), "Before")
            self.assertEqual(history.compare_additions(right, root), "After")
            self.assertEqual(history.compare_additions(tip, right), "After")
            self.assertEqual(history.compare_additions(tip, tip), "Same")
            self.assertEqual([c.args[0] for c in run.call_args_list], ["merge-base", "rev-list"])
            self.assertEqual(history.compare_additions(left, right), "Unclear")
            self.assertEqual(history.compare_additions(left, tip), "Before")
            with self.assertRaises(RuntimeError):
                history.compare_additions("f" * 40, tip)
            self.assertEqual(sum(c.args[0] == "rev-list" for c in run.call_args_list), 1)

    def test_exact_rename_chain_follows_the_original_path(self):
        self.write("test_original.py", "def test_example():\n    assert 1\n")
        root = self.commit("Add test", "2024-02-01")
        self.move("test_original.py", "tests/test_intermediate.py")
        self.commit("Move test", "2024-02-03")
        self.write("tests/test_intermediate.py", "def test_example():\n    assert 2\n")
        self.commit("Modify test", "2024-02-05")
        self.move("tests/test_intermediate.py", "suite/test_final.py")
        self.commit("Rename test", "2024-02-07")

        self.assert_origin(self.trace(["suite/test_final.py"])["suite/test_final.py"],
                           root, "2024-02-01", 1)

    def test_edited_rename_with_high_similarity_follows_the_original_test(self):
        body = "".join(f"    assert {i} == {i}\n" for i in range(30))
        self.write("tests/test_original.py", "def test_function():\n" + body)
        root = self.commit("Add test", "2024-03-01")
        self.move("tests/test_original.py", "tests/test_renamed.py")
        self.write("tests/test_renamed.py", "def test_function():\n" + body + "    assert True\n")
        self.commit("Rename and edit test", "2024-03-03")

        # The fixture has a Git-detectable rename despite the changed blob.
        self.assertIn("R", self.git("diff", "-M50%", "--name-status", "HEAD^", "HEAD"))
        self.assert_origin(self.trace(["tests/test_renamed.py"])["tests/test_renamed.py"],
                           root, "2024-03-01", 1)

    def test_duplicate_deleted_blobs_are_not_assigned_an_arbitrary_origin(self):
        body = "def test_example():\n    assert True\n"
        self.write("old_a.py", body)
        self.commit("Add first identical test", "2024-04-01")
        self.write("old_b.py", body)
        self.commit("Add second identical test", "2024-04-02")
        (self.repo / "old_a.py").unlink()
        self.move("old_b.py", "new_test.py")
        self.commit("Remove both old paths and add one new path", "2024-04-03")

        self.assert_unresolved(self.trace(["new_test.py"])["new_test.py"])

    def test_competing_edited_destinations_are_not_both_traced_as_renames(self):
        body = "".join(f"    assert {i} == {i}\n" for i in range(30))
        self.write("test_original.py", "def test_function():\n" + body)
        self.commit("Add original test", "2024-03-01")
        (self.repo / "test_original.py").unlink()
        self.write("test_left.py", "def test_function():\n" + body + "    assert 1\n")
        self.write("test_right.py", "def test_function():\n" + body + "    assert 2\n")
        self.commit("Replace old test with two similarly edited files", "2024-03-03")

        # A destination must consider its unrequested sibling as well.
        for path in ("test_left.py", "test_right.py"):
            self.assert_unresolved(self.trace([path])[path])

    def test_path_deleted_and_readded_starts_a_new_lineage(self):
        path = "test_reused.py"
        self.write(path, "def test_first():\n    assert 1\n")
        self.commit("Add first test", "2024-05-01")
        (self.repo / path).unlink()
        self.commit("Remove first test", "2024-05-02")
        self.write(path, "def test_second():\n    assert 2\n")
        replacement = self.commit("Use the old path for a different test", "2024-05-03")
        self.move(path, "suite/test_replacement.py")
        self.commit("Move replacement", "2024-05-04")

        result = self.trace(["suite/test_replacement.py"])["suite/test_replacement.py"]
        self.assert_origin(result, replacement, "2024-05-03", 1)
        self.assertIn("path reuse", result["note"])

    def test_merge_of_independent_identical_additions_is_ambiguous(self):
        self.write("README", "project")
        base = self.commit("Start", "2024-05-01")
        self.write("test.py", "def test_alpha(): pass")
        left = self.commit("Add on left", "2024-05-02")
        self.git("checkout", "-qb", "right", base)
        self.write("test.py", "def test_alpha(): pass")
        self.commit("Independently add on right", "2024-05-03")
        self.git("merge", "--quiet", "--no-edit", left)

        self.assert_unresolved(self.trace(["test.py"])["test.py"])

    def test_exact_restoration_after_a_gap_is_not_assumed_to_be_new(self):
        self.write("test.py", "initial version")
        self.commit("Initial", "2024-05-01")
        self.write("test.py", "version later restored")
        self.commit("Edit", "2024-05-02")
        (self.repo / "test.py").unlink()
        self.commit("Delete", "2024-05-03")
        self.write("test.py", "version later restored")
        self.commit("Restore", "2024-05-04")

        outcome = self.trace(["test.py"])["test.py"]
        self.assert_unresolved(outcome)
        self.assertIn("identical deleted content", outcome["note"])

    def test_verified_rename_out_and_back_preserves_original_lineage(self):
        self.write("test.py", "test content")
        original = self.commit("Initial", "2024-05-01")
        self.move("test.py", "suite/test.py")
        self.commit("Move to suite", "2024-05-02")
        self.move("suite/test.py", "test.py")
        self.commit("Move out of suite", "2024-05-03")
        result = self.trace(["test.py"])["test.py"]
        self.assert_origin(result, original, "2024-05-01", 1)
        self.assertIn("2 exact", result["note"])

    def test_merge_that_keeps_one_parent_blob_disambiguates_the_path(self):
        self.write("README", "project")
        base = self.commit("Start", "2024-05-01")
        self.write("test.py", "def test_left(): pass")
        left = self.commit("Introduce left file", "2024-05-02")
        self.git("checkout", "-qb", "right", base)
        self.write("test.py", "def test_right(): pass")
        right = self.commit("Introduce right file", "2024-05-03")
        self.git("merge", "-s", "ours", "--no-edit", left)

        self.assert_origin(self.trace(["test.py"])["test.py"], right, "2024-05-03", 1)

        self.git("checkout", "-qb", "combine", right)
        self.git("merge", "-s", "ours", "--no-commit", left)
        self.write("test.py", "def test_left(): pass\ndef test_right(): pass")
        self.commit("Combine both introductions", "2024-05-04")
        self.assert_unresolved(self.trace(["test.py"])["test.py"])

    def test_changed_file_count_collapses_unrelated_unique_exact_renames(self):
        self.write("old.txt", "text being moved\n")
        self.write("src/alpha.py", "alpha = 1\n")
        self.commit("Initial source", "2024-06-01")

        self.move("old.txt", "new.txt")
        self.write("src/alpha.py", "alpha = 2\n")
        self.write("tests/test_alpha.py", "def test_alpha():\n    assert 2\n")
        self.write("tests/test_beta.py", "def test_beta():\n    assert 3\n")
        origin = self.commit("Add tests and reorganize source", "2024-06-02")
        paths = ["tests/test_alpha.py", "tests/test_beta.py"]
        records = self.trace(paths)

        # Count both added tests, the modified source, and the rename once.
        for path in paths:
            self.assert_origin(records[path], origin, "2024-06-02", 4)

    def test_revision_pins_history_before_a_later_path_reuse(self):
        path = "tests/test_first.py"
        self.write(path, "def test_first():\n    assert 1\n")
        origin = self.commit("Add original test", "2024-07-01")
        (self.repo / path).unlink()
        self.commit("Delete original test", "2024-07-02")
        self.write(path, "def test_second():\n    assert 2\n")
        self.write("test_later.py", "def test_later():\n    assert 3\n")
        replacement = self.commit("Add replacement and a new test", "2024-07-03")

        records = self.trace([path, "test_later.py"], revision=origin)
        self.assert_origin(records[path], origin, "2024-07-01", 1)
        self.assert_unresolved(records["test_later.py"])
        self.assert_origin(self.trace([path])[path], replacement, "2024-07-03", 2)

    def test_shallow_repository_is_rejected(self):
        path = "test_sample.py"
        self.write(path, "def test_sample():\n    assert 1\n")
        self.commit("Add test", "2024-08-01")
        self.write(path, "def test_sample():\n    assert 2\n")
        self.commit("Update test", "2024-08-02")
        shallow = self.repo.parent / "shallow"
        self.git("clone", "--quiet", "--depth=1", self.repo.as_uri(), str(shallow))
        self.assertEqual(self.git("rev-parse", "--is-shallow-repository", cwd=shallow), "true")

        with self.assertRaises((RuntimeError, ValueError)):
            GitFileHistory(str(shallow), "HEAD").trace_files([path])

    def partial_clone(self, name, *, override=None):
        self.git("config", "uploadpack.allowFilter", "true")
        self.git("config", "uploadpack.allowAnySHA1InWant", "true")
        partial = self.repo.parent / name
        self.git("clone", "--quiet", "--bare", "--filter=blob:none", "--origin", "team.mirror",
                 self.repo.as_uri(), str(partial))
        offline = (self.repo.parent / "offline").as_uri()
        self.git("remote", "add", "origin", offline, cwd=partial)
        if override is not None:
            self.git("remote", "add", override, self.repo.as_uri(), cwd=partial)
            self.git("remote", "set-url", "team.mirror", offline, cwd=partial)
        return partial

    def missing_objects(self, repo):
        lines = self.git("rev-list", "--objects", "--all", "--missing=print", cwd=repo,
                         env=dict(os.environ, GIT_NO_LAZY_FETCH="1")).splitlines()
        return {line[1:] for line in lines if line.startswith("?")}

    def test_blobless_history_fetches_rename_candidates_without_updating_refs(self):
        body = "".join(f"    assert {i} == {i}\n" for i in range(30))
        self.write("test_old.py", "def test_function():\n" + body)
        origin = self.commit("Add original test", "2024-08-01")
        self.move("test_old.py", "tests/test_new.py")
        self.write("tests/test_new.py", "def test_function():\n" + body + "    assert True\n")
        self.write("unrelated.txt", "keep this blob offline\n")
        self.commit("Rename and edit", "2024-08-02")
        old = self.git("rev-parse", f"{origin}:test_old.py")
        new = self.git("rev-parse", "HEAD:tests/test_new.py")
        unrelated = self.git("rev-parse", "HEAD:unrelated.txt")
        for remote in (None, "archive"):
            with self.subTest(remote=remote):
                partial = self.partial_clone(f"history-{remote}.git", override=remote)
                if remote:
                    tracer = RepoControl(repo_path=partial, remote=remote)
                else:
                    tracer = GitFileHistory(partial, "HEAD")
                refs = self.git("show-ref", cwd=partial)
                config = (partial / "config").read_bytes()
                fetch_head = partial / "FETCH_HEAD"
                fetch_head.write_bytes(b"previous fetch\n")
                self.assertEqual(self.missing_objects(partial), {old, new, unrelated})
                offline = GitFileHistory(partial, "HEAD", remote=remote, allow_fetch=False)
                self.assert_unresolved(offline.trace_file("tests/test_new.py"))
                self.assertEqual(self.missing_objects(partial), {old, new, unrelated})
                self.assert_origin(tracer.trace_file("tests/test_new.py"), origin, "2024-08-01", 1)
                self.assertEqual(self.missing_objects(partial), {unrelated})
                self.assertEqual(self.git("show-ref", cwd=partial), refs)
                self.assertEqual((partial / "config").read_bytes(), config)
                self.assertEqual(fetch_head.read_bytes(), b"previous fetch\n")

    def test_snapshot_and_scope_read_selected_blobs_from_the_chosen_remote(self):
        self.write("pytest.ini", "[pytest]\ntestpaths=tests\nnorecursedirs=integration\n")
        self.write("tests/integration/test_api.py", "EXCLUDED = True\n")
        self.write("tests/unit/test_api.py", "VALUE = 1\n")
        snapshot = self.commit("Add test suites", "2024-08-01")
        self.write("tests/unit/test_api.py", "VALUE = 2\n")
        self.commit("Update retained file", "2024-08-02")
        needed = {self.git("rev-parse", f"{snapshot}:{path}")
                  for path in ("pytest.ini", "tests/unit/test_api.py")}
        for batch in (False, True):
            for remote in (None, "archive"):
                with self.subTest(batch=batch, remote=remote):
                    partial = self.partial_clone(f"contents-{batch}-{remote}.git", override=remote)
                    before = self.missing_objects(partial)
                    self.assertTrue(needed <= before)
                    refs = self.git("show-ref", cwd=partial)
                    config = (partial / "config").read_bytes()
                    control = RepoControl(repo_path=partial, revision=snapshot, extensions={".py"},
                                          remote=remote, batch=batch)
                    self.assertEqual(dict(control.files_iter_contents()), {"tests/unit/test_api.py": "VALUE = 1\n"})
                    self.assertEqual(control.snapshot_sha, snapshot)
                    self.assertEqual(self.missing_objects(partial), before - needed)
                    self.assertEqual(self.git("show-ref", cwd=partial), refs)
                    self.assertEqual((partial / "config").read_bytes(), config)
                    self.assertFalse((partial / "FETCH_HEAD").exists())

    def test_unavailable_explicit_remote_does_not_fetch_from_the_healthy_promisor(self):
        self.write("old.py", "".join(f"value_{i} = {i}\n" for i in range(20)))
        self.commit("Add original", "2024-08-01")
        self.move("old.py", "new.py")
        with (self.repo / "new.py").open("a", encoding="utf-8") as dest:
            dest.write("extra = 1\n")
        self.commit("Rename and edit", "2024-08-02")
        partial = self.partial_clone("failure.git")
        before = self.missing_objects(partial)
        self.assertEqual(len(before), 2)
        for batch in (False, True):
            with self.subTest(batch=batch):
                control = RepoControl(repo_path=partial, batch=batch, remote="origin")
                with self.assertRaises((RuntimeError, subprocess.CalledProcessError)):
                    dict(control.files_iter_contents())
        history = GitFileHistory(partial, "HEAD", remote="origin")
        self.assert_unresolved(history.trace_file("new.py"))
        self.assertEqual(self.missing_objects(partial), before)

    def test_offline_discovery_requires_local_source_in_both_read_modes(self):
        from Wilson.scripts.repository_analysis import RepositoryAnalysis

        path = "tests/test_ready.py"
        self.write(path, "def test_ready():\n    assert True\n")
        self.commit("Introduce test", "2024-08-01")
        oid = self.git("rev-parse", f"HEAD:{path}")
        for batch in (False, True):
            with self.subTest(batch=batch):
                clone = self.partial_clone(f"discovery-{batch}.git")
                settings = dict(repo_path=clone, batch=batch, patterns=["test_*.py"])
                self.assertEqual(self.missing_objects(clone), {oid})
                with self.assertRaisesRegex(RuntimeError, "(?i)(local|offline|allow_fetch)"):
                    RepositoryAnalysis(**settings, allow_fetch=False).run()
                self.assertEqual(self.missing_objects(clone), {oid})
                online = RepositoryAnalysis(**settings, allow_fetch=True).run()
                self.assertEqual(self.missing_objects(clone), set())
                self.assertEqual(RepositoryAnalysis(**settings, allow_fetch=False).run(), online)
                self.assertEqual(next(iter(online.values()))["files"]["test_candidates"], 1)

    def test_offline_origin_workers_leave_missing_birth_source_unresolved(self):
        from Wilson.scripts.repository_analysis import RepositoryAnalysis

        path = "tests/test_ready.py"
        test = "from service import ready\n\ndef test_ready():\n    assert ready()\n"
        self.write("service.py", "def ready(): return True\n")
        self.write(path, test)
        birth = self.commit("Introduce implementation and test", "2024-08-01")
        original = self.git("rev-parse", f"{birth}:{path}")
        self.write(path, "# Updated test\n" + test)
        self.commit("Update test", "2024-08-02")
        clones = {name: self.partial_clone(name + ".git") for name in ("first", "second")}
        for clone in clones.values():
            # Discovery has already populated the pinned files. Only origin and
            # Git evidence collection could now retrieve the original test blob.
            dict(RepoControl(repo_path=clone, batch=True).files_iter_contents())
            self.assertEqual(self.missing_objects(clone), {original})

        directory = self.repo.parent / "reports"
        for fetch, expected in ((False, "Unresolved"), (True, "Same"), (False, "Same")):
            with self.subTest(allow_fetch=fetch, expected=expected):
                analysis = RepositoryAnalysis(repo=clones, batch=True, max_workers=2,
                                              target_basis="origin", allow_fetch=fetch)
                analysis.run(csv_pairs=True, output_dir=directory)
                with (directory / "pairs.csv").open(encoding="utf-8-sig", newline="") as stream:
                    rows = list(csv.DictReader(stream))
                self.assertEqual({(r["repo"], r["mode"]) for r in rows},
                                 {(name, mode) for name in clones for mode in ("included", "automatic", "manual")})
                self.assertTrue(all(r["test_path"] == path and r["file_timing"] == expected for r in rows))
                for clone in clones.values():
                    self.assertEqual(self.missing_objects(clone), {original} if expected == "Unresolved" else set())

    def test_complete_repository_can_read_with_unreachable_remotes(self):
        self.write("test_local.py", "def test_local(): pass\n")
        origin = self.commit("Add local test", "2024-08-01")
        offline = (self.repo.parent / "offline").as_uri()
        for name in ("team.mirror", "archive"):
            self.git("remote", "add", name, offline)
        for remote in (None, "archive"):
            with self.subTest(remote=remote):
                control = RepoControl(repo_path=self.repo, batch=True, remote=remote)
                self.assertEqual(dict(control.files_iter_contents()), {"test_local.py": "def test_local(): pass\n"})
                self.assert_origin(control.trace_file("test_local.py"), origin, "2024-08-01", 1)
        with self.assertRaisesRegex(ValueError, "typo"):
            dict(RepoControl(repo_path=self.repo, remote="typo").files_iter_contents())

    def test_shared_tools_export_history_only_for_candidate_test_rows(self):
        from Wilson.scripts.main import RepositoryAnalysis
        from COMMON.tools_match import MatchTreeSitter

        self.write("src/example.py", "def example():\n    return 1\n")
        self.write("tests/test_example.py", "from src.example import example\ndef test_example():\n    assert example() == 1\n")
        origin = self.commit("Add test and module", "2024-09-01")
        self.write("tests/test_example.py", "from src.example import example\ndef test_example():\n    assert example() > 0\n")
        self.commit("Update test", "2024-09-02")

        analysis = RepositoryAnalysis(repo_path=str(self.repo), revision="HEAD")
        analysis.run()
        result = next(iter(analysis.repository_results.values()))
        test_paths = [row["path"] for row in result.records
                      if MatchTreeSitter._file_status(row) == "test_candidates"]
        history = RepoControl(repo_path=result.repo_path, revision=result.revision).trace_files(test_paths)
        destination = self.repo.parent / "scan.csv"
        self.assertEqual(analysis.matcher.export_csv(
            result.records, repo=result.repo, revision=result.revision, output_path=destination,
            test_history=history, include_imports=False,
        ), destination.resolve())
        with destination.open(encoding="utf-8-sig", newline="") as stream:
            rows = {row["file_path"]: row for row in csv.DictReader(stream)}

        candidate = rows["tests/test_example.py"]
        self.assertEqual(candidate["file_status"], "test_candidates")
        self.assertEqual(candidate["test_path"], "tests/test_example.py")
        self.assertEqual(candidate["test_sha"], origin)
        self.assertEqual(candidate["test_author_date"], "2024-09-01")
        self.assertEqual(candidate["test_commit_files"], "2")
        source = rows["src/example.py"]
        for field in ("test_path", "test_sha", "test_author_date", "test_commit_files"):
            self.assertEqual(source[field], "")


if __name__ == "__main__":
    unittest.main()
