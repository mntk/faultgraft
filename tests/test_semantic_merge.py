# SPDX-License-Identifier: Apache-2.0
import json
from pathlib import Path
import subprocess
import sys
import unittest

from faultgraft.gitops import ExperimentError
from faultgraft.semantic_merge import CANDIDATES, Candidate, investigate


class SemanticMergeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = investigate()

    def test_two_parent_merge_reproduces_regression(self):
        self.assertEqual(len(self.report["merge_parents"]), 2)
        self.assertEqual(self.report["baseline"]["failed_amounts_cents"], [50, 1200, 4999])

    def test_bad_candidate_is_rejected(self):
        first = self.report["candidates"][0]
        self.assertEqual(first["verdict"], "rejected")
        self.assertEqual(first["result"]["failed_amounts_cents"], [5000, 5001])

    def test_winner_is_verified_independently(self):
        winner = self.report["candidates"][1]
        verification = self.report["verification"]
        self.assertEqual(verification["candidate_id"], winner["id"])
        self.assertEqual(verification["patch_sha256"], winner["patch_sha256"])
        self.assertEqual(verification["base_commit"], self.report["base_commit"])
        self.assertEqual(verification["result"]["passed"], 6)
        self.assertTrue(self.report["verified"])

    def test_monotonic_events(self):
        events = self.report["events"]
        self.assertEqual([e["seq"] for e in events], list(range(1, len(events) + 1)))
        self.assertEqual(events[-1]["kind"], "verification.completed")

    def test_no_passing_candidate_is_unresolved(self):
        report = investigate(CANDIDATES[:1])
        self.assertFalse(report["verified"])
        self.assertIsNone(report["verification"])

    def test_duplicate_candidate_ids_are_rejected(self):
        with self.assertRaises(ExperimentError):
            investigate((CANDIDATES[0], CANDIDATES[0]))

    def test_noop_patch_is_not_accepted(self):
        from faultgraft.semantic_merge import BAD_PROMO
        with self.assertRaises(ExperimentError):
            investigate((Candidate("noop", "No change", BAD_PROMO),))

    def test_cli_json(self):
        root = Path(__file__).resolve().parents[1]
        result = subprocess.run([sys.executable, "-m", "faultgraft", "--json"],
                                cwd=root, capture_output=True, text=True, timeout=120)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(json.loads(result.stdout)["verified"])


if __name__ == "__main__":
    unittest.main()
