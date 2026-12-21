# SPDX-License-Identifier: Apache-2.0
"""A second deterministic fixture: cancellation leaves a staged record behind.

No timing lottery: an asyncio.Event identifies the exact cancellation window.
This models an in-memory lease/transaction invariant, not a real database.
"""
from __future__ import annotations

import hashlib
from pathlib import Path
import tempfile
from typing import Any

from .gitops import ExperimentError, Runner
from .semantic_merge import check, write_source

BASELINE = """async def process(ledger, lease, staged, proceed, key):
    async with lease:
        ledger["pending"].append(key)
        staged.set()
        await proceed.wait()
        ledger["committed"].append(key)
        ledger["pending"].remove(key)
"""
DROP_WRITES = """async def process(ledger, lease, staged, proceed, key):
    async with lease:
        staged.set()
        await proceed.wait()
"""
ROLLBACK = """async def process(ledger, lease, staged, proceed, key):
    async with lease:
        ledger["pending"].append(key)
        try:
            staged.set()
            await proceed.wait()
            ledger["committed"].append(key)
        finally:
            ledger["pending"].remove(key)
"""
# The subprocess oracle is not located in the candidate checkout.
HARNESS = """
import asyncio
import json
import sys
sys.path.insert(0, ".")
from worker import process

async def run():
    ledger = {"pending": [], "committed": []}
    lease = asyncio.Semaphore(1)
    staged, proceed = asyncio.Event(), asyncio.Event()
    first = asyncio.create_task(process(ledger, lease, staged, proceed, "job"))
    await asyncio.wait_for(staged.wait(), timeout=2)
    first.cancel()
    cancelled = False
    try:
        await first
    except asyncio.CancelledError:
        cancelled = True
    clean_cancel = ledger["pending"] == []
    no_commit_on_cancel = ledger["committed"] == []
    await asyncio.wait_for(lease.acquire(), timeout=2)
    lease.release()
    staged, proceed = asyncio.Event(), asyncio.Event()
    proceed.set()
    await asyncio.wait_for(process(ledger, lease, staged, proceed, "job"), timeout=2)
    return {
        "cancellation_propagates": cancelled,
        "pending_rolled_back": clean_cancel,
        "cancel_does_not_commit": no_commit_on_cancel,
        "lease_reusable": True,
        "retry_commits_once": ledger["committed"] == ["job"],
        "retry_leaves_no_pending": ledger["pending"] == [],
    }

print(json.dumps(asyncio.run(run()), sort_keys=True))
"""


EXPECTED_CHECKS = {"cancellation_propagates", "pending_rolled_back", "cancel_does_not_commit",
                   "lease_reusable", "retry_commits_once", "retry_leaves_no_pending"}


def _evaluate(runner: Runner, repo: Path) -> dict[str, Any]:
    import json
    try:
        observed = json.loads(runner.python(repo, HARNESS))
    except (ValueError, TypeError):
        raise ExperimentError("Invalid cancellation evaluator response") from None
    check(isinstance(observed, dict) and set(observed) == EXPECTED_CHECKS and
          all(type(value) is bool for value in observed.values()),
          "Invalid cancellation test evidence")
    failures = [key for key, value in observed.items() if not value]
    return {"passed": len(observed) - len(failures), "total": len(observed),
            "failed_checks": failures, "checks": observed}


def investigate_async() -> dict[str, Any]:
    with tempfile.TemporaryDirectory(prefix="faultgraft-async-") as directory:
        root = Path(directory)
        repo = root / "repo"
        repo.mkdir()
        runner = Runner(root / "hooks")
        runner.git(repo, "init", "--quiet", "--initial-branch=main", "--template=")
        write_source(repo / "worker.py", BASELINE)
        base = runner.commit(repo, "Cancellation fixture", "worker.py")
        baseline = _evaluate(runner, repo)
        check(set(baseline["failed_checks"]) == {"pending_rolled_back", "retry_leaves_no_pending"},
              "Cancellation regression was not reproduced")
        candidates = []
        for index, (uid, source) in enumerate((
            ("drop-writes", DROP_WRITES), ("rollback-pending", ROLLBACK),
        )):
            trial = root / f"trial-{index}"
            runner.git(repo, "worktree", "add", "--quiet", "--detach", str(trial), base)
            write_source(trial / "worker.py", source)
            patch = runner.git(trial, "diff", "--no-ext-diff", "--no-color", "--", "worker.py")
            result = _evaluate(runner, trial)
            candidates.append({"id": uid, "patch": patch, "result": result,
                               "verdict": "passed_contract" if result["passed"] == 6 else "rejected"})
            runner.git(repo, "worktree", "remove", "--force", str(trial))
        winner = next((c for c in candidates if c["verdict"] == "passed_contract"), None)
        verification = None
        if winner:
            fresh = root / "verification"
            runner.git(root, "clone", "--quiet", "--no-local", str(repo), str(fresh))
            runner.git(fresh, "switch", "--quiet", "--detach", base)
            check(not runner.git(fresh, "status", "--porcelain").strip(), "Fresh clone not clean")
            runner.git(fresh, "apply", "--check", "-", input_text=winner["patch"])
            runner.git(fresh, "apply", "-", input_text=winner["patch"])
            actual = runner.git(fresh, "diff", "--no-ext-diff", "--no-color", "--", "worker.py")
            check(actual == winner["patch"], "Verification patch differs")
            result = _evaluate(runner, fresh)
            check(runner.git(fresh, "status", "--porcelain").splitlines() == [" M worker.py"],
                  "Unexpected files changed")
            verification = {"candidate_id": winner["id"], "base_commit": base,
                            "patch_sha256": hashlib.sha256(actual.encode()).hexdigest(),
                            "result": result, "passed": result["passed"] == 6}
        check(not runner.git(repo, "status", "--porcelain").strip(), "Fixture changed")
        return {"schema_version": 1, "case_id": "async-cancellation-v1",
                "mode": "live", "candidate_origin": "supplied", "base_commit": base,
                "baseline": baseline, "candidates": candidates, "verification": verification,
                "verified": bool(verification and verification["passed"])}
