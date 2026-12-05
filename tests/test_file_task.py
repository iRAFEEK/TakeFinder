import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import file_task


class FileTaskTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        root = Path(scratch.name)
        self.repo = root / "repo"
        self.repo.mkdir()
        self.run = root / "run"
        subprocess.run(["git", "init", "-q"], cwd=self.repo, check=True)
        (self.repo / "greet.py").write_text("def greet(): return 'old'", encoding="utf-8")
        subprocess.run(["git", "add", "greet.py"], cwd=self.repo, check=True)
        subprocess.run(["git", "-c", "user.name=Test", "-c", "user.email=test@example.test",
                        "-c", "commit.gpgsign=false", "commit", "-qm", "baseline"],
                       cwd=self.repo, check=True)
        commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=self.repo, text=True).strip()
        self.task = {"base": commit, "allowed_paths": ["greet.py"], "instructions": "Update greeting",
                     "checks": [["python3", "-c", "from greet import greet; assert greet() == 'hello'"]]}
        mock_root = patch.object(file_task, "ROOT", self.repo)
        mock_root.start()
        self.addCleanup(mock_root.stop)

    def test_checks_use_two_disposable_copies_of_the_committed_source(self):
        (self.repo / "greet.py").write_text("local changes", encoding="utf-8")
        file_task.prepare(self.run, self.task)
        baseline = file_task.inputs(self.run, self.task)
        self.assertEqual(baseline["source"], "def greet(): return 'old'")
        changed = "def greet(): return 'hello'"
        attempt = self.run / "attempt"
        report = file_task.test(self.run, self.task, changed, attempt)
        self.assertTrue(report["verified"])
        self.assertNotEqual(report["before"][0]["exit"], 0)
        self.assertEqual(report["after"][0]["exit"], 0)
        self.assertEqual(json.loads((attempt / "verification.json").read_text()), report)
        self.assertEqual((self.repo / "greet.py").read_text(), "local changes")
        clone = self.run / "apply"
        clone.mkdir()
        (clone / "greet.py").write_bytes(baseline["source"].encode())
        subprocess.run(["git", "apply", str(attempt / "candidate.diff")], cwd=clone, check=True)
        self.assertEqual((clone / "greet.py").read_text(), changed)

    def test_unsafe_paths_missing_checks_and_changed_assignments_fail_closed(self):
        for path in ["../escape", ".git/config", "C:/outside", "folder\\outside", "missing.py"]:
            with self.subTest(path=path), self.assertRaises(ValueError):
                file_task.prepare(self.run, dict(self.task, allowed_paths=[path]))
        with self.assertRaises(ValueError):
            file_task.prepare(self.run, dict(self.task, checks=[]))
        file_task.prepare(self.run, self.task)
        with self.assertRaisesRegex(ValueError, "changed after assignment"):
            file_task.inputs(self.run, dict(self.task, checks=[["python", "-V"]]))
        report = file_task.test(self.run, self.task, "def greet(): return 0", self.run / "bad")
        self.assertFalse(report["verified"])
