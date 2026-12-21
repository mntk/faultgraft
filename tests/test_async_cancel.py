# SPDX-License-Identifier: Apache-2.0
import unittest

from faultgraft.async_cancel import investigate_async


class CancellationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = investigate_async()

    def test_baseline_exposes_cancelled_staged_state(self):
        self.assertEqual(set(self.report["baseline"]["failed_checks"]),
                         {"pending_rolled_back", "retry_leaves_no_pending"})

    def test_ignoring_all_writes_is_wrong(self):
        candidate = self.report["candidates"][0]
        self.assertEqual(candidate["verdict"], "rejected")
        self.assertEqual(candidate["result"]["failed_checks"], ["retry_commits_once"])

    def test_cleanup_patch_is_verified(self):
        self.assertEqual(self.report["verification"]["candidate_id"], "rollback-pending")
        self.assertEqual(self.report["verification"]["result"]["passed"], 6)
        self.assertTrue(self.report["verified"])
