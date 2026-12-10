"""Independent pinned-tree runner discovery; no runtime pytest/mining required."""
from copy import deepcopy
import csv
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from Wilson.scripts import vic_discovery_replay as replay


def entry(path, mode="100644", kind="blob"):
    return f"{mode} {kind} {'a' * 40}\t{path}".encode("utf-8") + b"\0"


class RunnerScopeTests(unittest.TestCase):
    def test_component_globs_and_disjoint_path_dispositions(self):
        spec = replay._spec("Fixture", "a" * 40,
                            ["tests", "providers/*/tests", "providers/*/*/tests", "tests/nested"],
                            [replay._exclude("tests/integration", "integration"),
                             replay._exclude("tests/integration/test_overlap.py", "integration", "file"),
                             replay._exclude("tests/test_skip.py", "runner-ignore", "file")],
                            replay.DEFAULT_PATTERNS, [], "test")
        raw = b"".join((entry("tests/test_first.py"), entry("tests/nested/second_test.py"),
                        entry("tests/integration/test_overlap.py"), entry("tests/integration/fixture.json"),
                        entry("tests/test_skip.py"), entry("tests/test_skip.py.extra.py"),
                        entry("tests/conftest.py"), entry("tests/test_two\tfiles\n.py"),
                        entry("providers/aws/tests/test_first.py", "100755"),
                        entry("providers/google/cloud/tests/test_first.py"),
                        entry("providers/google/cloud/platform/tests/test_first.py"),  # not in the two globs
                        entry("providers/aws/tests/symlink_test.py", "120000"),
                        entry("tests/submodule", "160000", "commit"), entry("tests-old/test_not_in_root.py"),
                        entry("examples/test_outside.py")))
        counts, rows = replay.count_tree(raw, "fixture", spec)
        self.assertEqual(counts, dict(zip(replay.COUNTS_KEYS, (10, 1, 2, 7, 1, 6), strict=True)))
        by_path = {row["path"]: row for row in rows}
        self.assertEqual(len(rows), len(by_path))
        self.assertEqual(by_path["tests/integration/test_overlap.py"]["exclusion_path"], "tests/integration")
        self.assertEqual(by_path["tests/integration/fixture.json"]["disposition"], "nonPython")
        self.assertEqual(by_path["tests/test_skip.py.extra.py"]["disposition"], "detectedTests")
        self.assertEqual(by_path["tests/test_two\tfiles\n.py"]["disposition"], "detectedTests")
        self.assertNotIn("providers/google/cloud/platform/tests/test_first.py", by_path)
        self.assertNotIn("providers/aws/tests/symlink_test.py", by_path)
        with self.assertRaisesRegex(ValueError, "Duplicate regular path"):
            replay.count_tree(raw + entry("tests/test_first.py"), "fixture", spec)

    def test_reads_exact_commit_and_evidence_not_head(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)

            def git(*args):
                return subprocess.check_output(["git", "-C", str(path), *args], text=True).strip()

            git("init", "-q")
            git("config", "user.name", "Research fixture")
            git("config", "user.email", "fixture@example.invalid")
            git("config", "commit.gpgsign", "false")
            (path / "tests").mkdir()
            (path / "tests/test_first.py").write_text("def test_first(): pass\n")
            (path / "runner.ini").write_text("[pytest]\ntestpaths=tests\n")
            git("add", "-A")
            git("commit", "-qm", "Original test")
            pin = git("rev-parse", "HEAD")
            (path / "tests/test_later.py").write_text("def test_later(): pass\n")
            git("add", "-A")
            git("commit", "-qm", "Later test")
            current = git("rev-parse", "HEAD")
            spec = replay._spec("Fixture", pin, ["tests"], [], replay.DEFAULT_PATTERNS,
                                [replay._evidence("runner.ini", 1, 2, "Pinned pytest scope")], "test")
            counts, rows = replay.replay_repo(path, "fixture", spec)
            self.assertEqual(counts["detectedTests"], 1)
            self.assertEqual([row["path"] for row in rows], ["tests/test_first.py"])
            self.assertEqual(git("rev-parse", "HEAD"), current)
            bad = deepcopy(spec)
            bad["scope"]["evidence"][0]["end"] = 3
            with self.assertRaisesRegex(ValueError, "Missing pinned runner evidence"):
                replay.replay_repo(path, "fixture", bad)


class ReplayAggregateTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.wilson = Path(directory.name) / "Wilson"
        self.source = self.wilson / replay.SOURCE_PATH
        self.source.parent.mkdir(parents=True)
        self.payload = replay.make_payload(replay.EXPECTED_COUNTS)

    def write_payload(self, value):
        self.source.write_text(json.dumps(value))

    def test_offline_exact_json_roundtrip_and_no_clone_access(self):
        self.assertIsNone(replay.load_replay(self.wilson))
        self.write_payload(self.payload)
        with patch.object(replay, "_git", side_effect=AssertionError("Offline loader queried Git")):
            self.assertEqual(replay.load_replay(self.wilson), self.payload)
        self.assertEqual(self.payload["sourceKind"], replay.SOURCE_KIND)
        self.assertEqual(set(self.payload["repositories"]), set(replay.SPECS))
        self.assertNotIn("ledger", self.payload)

    def test_modified_pin_scope_count_or_private_path_rejected(self):
        for mutation in (
            lambda value: value["repositories"]["apache-burr"].update(sha="b" * 40),
            lambda value: value["repositories"]["apache-burr"]["scope"]["folders"].append("examples"),
            lambda value: value["repositories"]["apache-burr"]["scope"]["evidence"][0].update(start=1),
            lambda value: value["repositories"]["apache-burr"]["counts"].update(nonTestName=3, detectedTests=41),
            lambda value: value["repositories"]["apache-burr"]["counts"].update(nonPython=True),
            lambda value: value["repositories"]["apache-burr"].update(privatePath="tests/example.py"),
            lambda value: value["repositories"].pop("apache-superset"),
        ):
            with self.subTest(mutation=mutation):
                modified = deepcopy(self.payload)
                mutation(modified)
                self.write_payload(modified)
                with self.assertRaises(ValueError):
                    replay.load_replay(self.wilson)
        self.source.write_text('{"schemaVersion":1,"schemaVersion":1}')
        with self.assertRaisesRegex(ValueError, "Duplicate replay JSON key"):
            replay.load_replay(self.wilson)

    def test_generator_publishes_only_counts_and_local_ledger(self):
        fixture_ledger = []
        for repo, spec in replay.SPECS.items():
            fixture_ledger.append({"repo": repo, "sha": spec["sha"], "path": "PRIVATE_TEST_PATH"})

        def replay_fixture(_, repo, spec):
            return replay.EXPECTED_COUNTS[repo], [next(row for row in fixture_ledger if row["repo"] == repo)]

        with patch.object(replay, "replay_repo", side_effect=replay_fixture):
            self.assertEqual(replay.generate(self.wilson), self.payload)
        self.assertNotIn("PRIVATE_TEST_PATH", self.source.read_text())
        with (self.wilson / replay.LEDGER_PATH).open(newline="") as stream:
            rows = list(csv.DictReader(stream))
            self.assertEqual(len(rows), len(replay.SPECS))
            self.assertTrue(all(row["path"] == "PRIVATE_TEST_PATH" for row in rows))


if __name__ == "__main__":
    unittest.main()
