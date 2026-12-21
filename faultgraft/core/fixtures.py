# SPDX-License-Identifier: Apache-2.0
"""Trusted fixture driver. Only these templates may reach the subprocess runner."""
from pathlib import Path
import tempfile

from .. import async_cancel as ac
from .. import semantic_merge as sm
from ..gitops import Runner
from .contracts import Proposal, digest, ControlError, CASES

def description(case):
    if case == "async":
        return {"problem": "Cancellation leaves a pending record; retry must commit once.",
                "actions": {"drop_writes": {}, "rollback_pending": {}},
                "contract": "Cancellation propagates, rollback occurs, lease reusable, retry commits once."}
    threshold = 7500 if case == "merge-followup" else 5000
    return {"problem": "A clean merge changed dollars to integer cents but not discount threshold.",
            "actions": {"disable_discounts": {}, "set_threshold_cents": {"cents": "integer"}},
            "contract": f"Discount eligibility begins at exactly {threshold} cents."}

class Fixture:
    def __init__(self, case):
        if case not in CASES:
            raise ControlError("Unsupported fixture")
        self.case = case
        self.threshold = 7500 if case == "merge-followup" else 5000
        self.filename = "worker.py" if case == "async" else "promo.py"

    def __enter__(self):
        self.temp = tempfile.TemporaryDirectory(prefix="faultgraft-core-")
        try:
            self.root = Path(self.temp.name)
            self.repo = self.root / "repo"
            self.repo.mkdir()
            self.runner = Runner(self.root / "hooks")
            g = self.runner.git
            g(self.repo, "init", "--quiet", "--initial-branch=main", "--template=")
            if self.case == "async":
                sm.write_source(self.repo / self.filename, ac.BASELINE)
                self.base = self.runner.commit(self.repo, "Cancellation fixture", self.filename)
                self.parents = []
            else:
                sm.write_source(self.repo / "money.py", sm.DOLLARS)
                sm.write_source(self.repo / "promo.py", sm.BASE_PROMO)
                self.runner.commit(self.repo, "Initial dollars", "money.py", "promo.py")
                g(self.repo, "switch", "-qc", "integer-cents")
                sm.write_source(self.repo / "money.py", sm.CENTS)
                self.runner.commit(self.repo, "Return integer cents", "money.py")
                check = self.runner.python(self.repo, "import sys; sys.path.insert(0,'.'); from money import subtotal; print(type(subtotal(123)) is int and subtotal(123)==123)")
                if check != "True":
                    raise ControlError("Conversion branch failed")
                g(self.repo, "switch", "-qc", "discount", "main")
                sm.write_source(self.repo / "promo.py", f"def eligible(subtotal):\n    return subtotal >= {self.threshold // 100}\n")
                self.runner.commit(self.repo, "Offer discount in dollars", "promo.py")
                if not self.passes(self.evaluate(self.repo)):
                    raise ControlError("Discount branch failed")
                g(self.repo, "switch", "-q", "integer-cents")
                g(self.repo, "merge", "--no-ff", "--quiet", "-m", "Combine changes", "discount")
                self.base, *self.parents = g(self.repo, "rev-list", "--parents", "-n", "1", "HEAD").split()
                if len(self.parents) != 2:
                    raise ControlError("Expected two parents")
            self.baseline = self.evaluate(self.repo)
            if self.passes(self.baseline):
                raise ControlError("Expected regression not reproduced")
            return self
        except BaseException:
            self.temp.cleanup()
            raise

    def __exit__(self, *exc):
        self.temp.cleanup()

    @staticmethod
    def passes(result):
        return result["total"] > 0 and result["passed"] == result["total"]

    def evaluate(self, root):
        if self.case == "async":
            # Use the established external event-barrier evaluator; verify exact keys.
            result = ac._evaluate(self.runner, root)
            if set(result["checks"]) != {"cancellation_propagates", "pending_rolled_back", "cancel_does_not_commit",
                                          "lease_reusable", "retry_commits_once", "retry_leaves_no_pending"}:
                raise ControlError("Unexpected evaluation contract")
            return result
        amounts = (self.threshold // 100 - 1, self.threshold // 100, 1200,
                   self.threshold - 1, self.threshold, self.threshold + 1)
        bits = self.runner.python(root, "import sys; sys.path.insert(0,'.'); from money import subtotal; "
            f"from promo import eligible; print(''.join('1' if eligible(subtotal(c)) else '0' for c in {amounts!r}))")
        if len(bits) != len(amounts) or not set(bits) <= {"0", "1"}:
            raise ControlError("Invalid evaluator response")
        results = [{"cents": c, "expected": c >= self.threshold, "actual": bit == "1",
                    "passed": (c >= self.threshold) == (bit == "1")} for c, bit in zip(amounts, bits)]
        return {"passed": sum(r["passed"] for r in results), "total": len(results), "checks": results}

    def source(self, proposal):
        proposal = Proposal.parse(proposal.as_dict(), self.case)
        if proposal.action == "set_threshold_cents":
            return f"VIP_THRESHOLD_CENTS = {proposal.parameters['cents']}\n\ndef eligible(subtotal):\n    return subtotal >= VIP_THRESHOLD_CENTS\n"
        return {"disable_discounts": sm.BASE_PROMO, "drop_writes": ac.DROP_WRITES,
                "rollback_pending": ac.ROLLBACK}[proposal.action]

    def _diff(self, root):
        if self.runner.git(root, "status", "--porcelain").splitlines() != [f" M {self.filename}"]:
            raise ControlError("Unexpected changed files or empty change")
        patch = self.runner.git(root, "diff", "--no-ext-diff", "--no-color", "--", self.filename)
        if not patch:
            raise ControlError("Candidate has no diff")
        return patch

    def trial(self, proposal):
        trial = self.root / "trial"
        self.runner.git(self.repo, "worktree", "add", "--quiet", "--detach", str(trial), self.base)
        try:
            sm.write_source(trial / self.filename, self.source(proposal))
            result = self.evaluate(trial)
            patch = self._diff(trial)
            return {"result": result, "patch": patch, "patch_sha256": digest(patch)}
        finally:
            self.runner.git(self.repo, "worktree", "remove", "--force", str(trial))

    def verify(self, proposal, evidence):
        with tempfile.TemporaryDirectory(prefix="verify-", dir=self.root) as directory:
            fresh = Path(directory) / "clone"
            g = self.runner.git
            g(self.root, "clone", "--quiet", "--no-local", str(self.repo), str(fresh))
            g(fresh, "switch", "--quiet", "--detach", self.base)
            if g(fresh, "status", "--porcelain").strip():
                raise ControlError("Verifier clone not clean")
            patch = evidence["patch"]
            if digest(patch) != evidence["patch_sha256"]:
                raise ControlError("Patch digest mismatch")
            # Never apply unchecked external source: independently reconstruct the allowed template first.
            sm.write_source(fresh / self.filename, self.source(proposal))
            if self._diff(fresh) != patch:
                raise ControlError("Patch does not match approved action template")
            g(fresh, "restore", "--", self.filename)
            g(fresh, "apply", "--check", "-", input_text=patch)
            g(fresh, "apply", "-", input_text=patch)
            if self._diff(fresh) != patch:
                raise ControlError("Reapplied patch differs")
            result = self.evaluate(fresh)
            if self._diff(fresh) != patch:
                raise ControlError("Files changed during verification")
            return {"base_commit": self.base, "patch_sha256": digest(patch), "result": result,
                    "passed": self.passes(result), "method": "fresh-clone/reapply/protected-oracle"}
