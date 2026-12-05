import json
from pathlib import Path
import shutil
import tempfile
import unittest

import factory


ORIGINAL = "def search(query, windows):\n    return windows\n"
PROPOSED = ('def search(query, windows):\n'
            '    return [row for row in windows if row["visual"] in query.split()]\n')


class SearchGateTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.run = Path(temp.name)
        self.source = self.run / "baseline"
        self.source.mkdir()
        (self.source / "search.py").write_bytes(ORIGINAL.encode())
        shutil.copyfile(factory.ROOT / "evaluate.py", self.source / "evaluate.py")
        self.windows = [{"clip": "one", "start": 5, "visual": "cup", "speech": ""},
                        {"clip": "two", "start": 11, "visual": "lamp", "speech": ""}]
        self.case = {"query": "show lamp", "clip": "two", "second": 13}
        factory.write_json(self.source / "windows.json", self.windows)
        factory.write_json(self.source / "cases.json", [{"query": "cup", "clip": "one", "second": 5}])
        factory.write_json(self.source / "heldout.json", [dict(self.case, query="lamp please")])
        self.freeze()

    def freeze(self):
        factory.write_json(self.source / "correction.json", [self.case])
        factory.write_json(self.run / "observation.json",
                           {"expected": self.case, "actual": self.windows[0], "passed": False,
                            "baseline_sha256": factory.file_hashes(self.source)})

    def check_candidate(self, text=PROPOSED, stage="qa", paths=("search.py",)):
        return factory.evaluate_candidate(self.run, ORIGINAL, text, list(paths), self.run / stage)

    def test_correct_clip_inclusive_tolerance_and_immutable_evidence(self):
        report = self.check_candidate()
        self.assertTrue(report["verified"], report)
        self.assertEqual(report["before"]["heldout.json"]["exit"], 1)
        self.assertTrue(report["scores"]["heldout.json"][0]["passed"])
        self.assertEqual((self.source / "search.py").read_bytes(), ORIGINAL.encode())
        patch = (self.run / "qa/candidate.diff").read_bytes()
        self.assertNotIn(b"\r", patch)
        self.assertEqual(patch, factory.candidate_patch(ORIGINAL, PROPOSED))
        self.assertEqual(report, self.check_candidate())
        with self.assertRaisesRegex(ValueError, "Existing evidence differs"):
            self.check_candidate(PROPOSED + "\n")
        self.assertEqual(report, json.loads((self.run / "qa/verification.json").read_bytes()))

    def test_frozen_answer_edit_rejected_before_testing(self):
        self.case["second"] = 11
        factory.write_json(self.source / "heldout.json", [self.case])
        report = self.check_candidate()
        self.assertFalse(report["verified"])
        self.assertIn("frozen inputs changed", report["error"])
        self.assertEqual(report["after"], {})

    def test_unchanged_empty_out_of_scope_and_broken_candidates(self):
        for index, (source, paths) in enumerate([(ORIGINAL, ["search.py"]), ("", ["search.py"]),
                                                (PROPOSED, ["cases.json"]), ("def broken(\n", ["search.py"])]):
            with self.subTest(index=index):
                report = self.check_candidate(source, str(index), paths)
                self.assertFalse(report["verified"])
                if index == 3:
                    self.assertNotEqual(report["after"]["correction.json"]["exit"], 0)
                    self.assertIn("stderr", report["after"]["correction.json"])

    def test_outside_time_tolerance_fails_even_with_right_clip(self):
        self.case["second"] = 13.001
        self.freeze()
        report = self.check_candidate()
        self.assertFalse(report["verified"])
        self.assertEqual(report["after"]["correction.json"]["exit"], 1)

    def test_missing_terminal_newline_in_code_generates_applicable_diff(self):
        report = self.check_candidate(PROPOSED.rstrip("\n"))
        self.assertTrue(report["verified"], report)

    def test_crlf_checkout_replays_the_same_canonical_diff(self):
        checked_out = ORIGINAL.replace("\n", "\r\n").encode()
        (self.source / "search.py").write_bytes(checked_out)
        report = self.check_candidate()
        self.assertTrue(report["verified"], report)
        self.assertEqual((self.source / "search.py").read_bytes(), checked_out)


if __name__ == "__main__":
    unittest.main()
