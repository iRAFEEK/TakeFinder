"""End-to-end coordinator tests. Only the external model responses are test doubles."""
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from contextlib import ExitStack, redirect_stdout
from pathlib import Path
from unittest.mock import patch

import factory
import orchestration as runner


# Launched by the production agent adapter in a new subprocess for every role.
TEST_MODEL = """import json, sys
from pathlib import Path
request = json.load(sys.stdin)
role = request["assignment"]
script, journal = map(Path, sys.argv[1:])
calls = [json.loads(line) for line in journal.read_text().splitlines()] if journal.exists() else []
index = sum(call["assignment"] == role for call in calls)
with journal.open("a", encoding="utf-8") as f:
    print(json.dumps(request), file=f)
reply = json.loads(script.read_text(encoding="utf-8"))[role][index]
if reply == "disconnect":
    sys.exit(7)
print(json.dumps(reply))
"""

ORIGINAL = "def search(query, windows):\n    return windows\n"
UNHELPFUL = ORIGINAL + "\n# This test candidate does not change the ranking.\n"
FIX = ('def search(query, windows):\n'
       '    return [window for window in windows if window["visual"] in query.split()]\n')
PLAN = {"plan": ["Rank the described object first"], "acceptance": ["Keep top hit within two seconds"]}
APPROVE = {"verdict": "APPROVE", "findings": [], "rationale": "Test review accepts the candidate."}
REJECT = {"verdict": "REQUEST_CHANGES", "findings": ["The ranking still ignores the query."],
          "rationale": "The first window always wins."}


def proposal(source):
    return {"source": source, "summary": "Deterministic test candidate."}


class FactoryWorkflowTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.brain = root / "brain"
        self.runs = root / "runs"
        self.directory = self.runs / "test-run"
        self.context = root / "CONTEXT.md"
        self.context.write_text("Context version: test-1\nFind local video moments.", encoding="utf-8")
        (root / "AGENTS.md").write_text("The reviewer makes an independent decision.", encoding="utf-8")
        for folder in ("roles", "guardians"):
            (self.brain / folder).mkdir(parents=True)
            for role in runner.ROLES:
                (self.brain / folder / (role + ".md")).write_text(role, encoding="utf-8")
        (self.brain / "decisions.md").write_text("Keep editor answers fixed.", encoding="utf-8")
        shutil.copy2(factory.ROOT / "evaluate.py", root / "evaluate.py")
        (root / "search.py").write_bytes(ORIGINAL.encode())
        factory.write_json(root / "windows.json", [
            {"clip": "a.mp4", "start": 3, "visual": "cup", "speech": ""},
            {"clip": "b.mp4", "start": 9, "visual": "lamp", "speech": ""}])
        self.target = {"clip": "b.mp4", "second": 9, "query": "show lamp"}
        self.heldout = dict(self.target, query="find the lamp nearby")
        factory.write_json(root / "cases.json", [{"clip": "a.mp4", "second": 3, "query": "cup"}])
        factory.write_json(root / "case.json", [self.target])
        factory.write_json(root / "heldout.json", [self.heldout])
        # The ad-hoc working-copy path in the snapshotter is sufficient for these fixtures.
        self.task = {"id": "QA-1", "title": "Correct a search miss", "kind": "search-correction",
                     "base": None, "allowed_paths": ["search.py"], "depends_on": [],
                     "max_attempts": 2, "correction": "case.json", "heldout": "heldout.json"}
        self.script = root / "test-replies.json"
        self.journal = root / "test-invocations.jsonl"
        shim = root / "test-model.py"
        shim.write_text(TEST_MODEL, encoding="utf-8")
        agent = [sys.executable, str(shim), str(self.script), str(self.journal)]
        patches = ExitStack()
        self.addCleanup(patches.close)
        for obj, key, val in ((factory, "ROOT", root), (factory, "DEMO", root / "demo"),
                              (runner, "ROOT", root), (runner, "BRAIN", self.brain), (runner, "RUNS", self.runs)):
            patches.enter_context(patch.object(obj, key, val))
        patches.enter_context(patch.dict(os.environ, {"TAKEFINDER_AGENT": json.dumps(agent)}))

    def run_cli(self, *args):
        with redirect_stdout(io.StringIO()):
            return runner.cli(list(args))

    def configure(self, engineers, reviewers):
        factory.write_json(self.script, {"planner": [PLAN], "engineer": engineers, "reviewer": reviewers})
        factory.write_json(self.brain / "backlog.json", {"context_version": "test-1", "tasks": [self.task]})

    def start(self):
        return self.run_cli("run", self.task["id"], "--out", str(self.directory))

    def resume(self):
        return self.run_cli("resume", str(self.directory))

    def read(self, name):
        return runner.read(self.directory / name)

    def calls(self):
        return [json.loads(line) for line in self.journal.read_text().splitlines()]

    def assert_unreleased(self):
        self.assertFalse((self.directory / "release.json").exists())
        self.assertFalse((self.runs / "approved" / "QA-1.json").exists())

    def test_review_returns_first_candidate_then_qa_releases_repair(self):
        self.configure([proposal(UNHELPFUL), proposal(FIX)], [REJECT, APPROVE])
        self.assertEqual(self.start(), 0)
        state = self.read("state.json")
        calls = self.calls()
        self.assertEqual([c["assignment"] for c in calls], ["planner", "engineer", "reviewer", "engineer", "reviewer"])
        self.assertEqual(calls[3]["packet"]["inputs"]["repair_feedback"], REJECT["findings"])
        self.assertEqual(calls[3]["packet"]["inputs"]["previous_candidate"], UNHELPFUL)
        self.assertEqual({c["packet"]["context_hash"] for c in calls}, {state["context_hash"]})
        self.assertNotIn(self.heldout["query"], self.journal.read_text())
        self.assertEqual(state["status"], "READY_FOR_PR")
        self.assertFalse((self.directory / "attempts/1/verification.json").exists())
        qa = self.read("attempts/2/verification.json")
        self.assertTrue(qa["verified"])
        self.assertEqual(qa["after"]["heldout.json"]["exit"], 0)
        release = self.read("release.json")
        self.assertEqual(release["attempt"], 2)
        self.assertEqual(release["verification_hash"], runner.digest(qa))
        self.assertEqual(runner.read(self.runs / "approved/QA-1.json"), release)

    def test_provider_disconnect_resumes_without_rerunning_completed_planner(self):
        self.configure(["disconnect", proposal(FIX)], [APPROVE])
        self.assertEqual(self.start(), 1)
        self.assertEqual(self.read("state.json")["status"], "INTERRUPTED")
        self.assert_unreleased()
        self.assertEqual(self.resume(), 0)
        self.assertEqual([c["assignment"] for c in self.calls()], ["planner", "engineer", "engineer", "reviewer"])
        self.assertEqual(self.read("state.json")["status"], "READY_FOR_PR")

    def test_approved_but_failing_qa_exhausts_budget_without_release(self):
        self.task["max_attempts"] = 1
        self.configure([proposal(UNHELPFUL)], [APPROVE])
        self.assertEqual(self.start(), 1)
        self.assertEqual(self.read("state.json")["status"], "BLOCKED")
        qa = self.read("attempts/1/verification.json")
        self.assertFalse(qa["verified"])
        self.assertEqual(qa["after"]["correction.json"]["exit"], 1)
        self.assert_unreleased()

    def test_changed_context_or_frozen_label_blocks_resume(self):
        self.configure(["disconnect", proposal(FIX)], [APPROVE])
        self.assertEqual(self.start(), 1)
        original_context = self.context.read_bytes()
        self.context.write_bytes(original_context + b"\nNew decision\n")
        self.assertEqual(self.resume(), 1)
        self.assertEqual(self.read("state.json")["status"], "STALE_CONTEXT")
        self.context.write_bytes(original_context)
        factory.write_json(self.directory / "baseline/heldout.json", [dict(self.heldout, second=100)])
        self.assertEqual(self.resume(), 1)
        self.assertEqual([c["assignment"] for c in self.calls()], ["planner", "engineer"])
        self.assert_unreleased()

    def test_edited_planner_handoff_blocks_resume(self):
        self.configure(["disconnect", proposal(FIX)], [APPROVE])
        self.assertEqual(self.start(), 1)
        plan = self.read("planner/handoff.json")
        plan["result"]["plan"] = ["Change the editor's answer"]
        factory.write_json(self.directory / "planner/handoff.json", plan)
        self.assertEqual(self.resume(), 1)
        self.assertEqual([c["assignment"] for c in self.calls()], ["planner", "engineer"])
        self.assert_unreleased()


if __name__ == "__main__":
    unittest.main()
