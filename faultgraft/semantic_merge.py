# SPDX-License-Identifier: Apache-2.0
"""Reproduce, evaluate and independently verify a semantic Git merge regression."""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
from pathlib import Path
import tempfile
from typing import Any

from .gitops import ExperimentError, Runner

CASES = (49, 50, 1200, 4999, 5000, 5001)
EXPECTED = (False, False, False, False, True, True)
DOLLARS = """from decimal import Decimal

def subtotal(cents):
    return Decimal(cents) / 100
"""
CENTS = """def subtotal(cents):
    return cents
"""
BASE_PROMO = """def eligible(subtotal):
    return False
"""
BAD_PROMO = """def eligible(subtotal):
    return subtotal >= 50
"""
FIXED_PROMO = """VIP_THRESHOLD_CENTS = 5_000

def eligible(subtotal):
    return subtotal >= VIP_THRESHOLD_CENTS
"""


@dataclass(frozen=True)
class Candidate:
    uid: str
    hypothesis: str
    source: str


CANDIDATES = (
    Candidate("disable-discounts", "Disable all promotions", BASE_PROMO),
    Candidate("normalize-unit", "Express the threshold in integer cents", FIXED_PROMO),
)


def write_source(path: Path, source: str) -> None:
    path.write_text(source, encoding="utf-8", newline="\n")


def check(condition: bool, message: str) -> None:
    if not condition:
        raise ExperimentError(message)


def evaluate(runner: Runner, root: Path) -> dict[str, Any]:
    # The oracle lives outside each candidate worktree. Only reviewed fixture
    # source is executed; candidate code is not treated as hostile.
    program = (
        "import sys; sys.path.insert(0, '.'); "
        "from money import subtotal; from promo import eligible; "
        f"print(''.join('1' if eligible(subtotal(c)) else '0' for c in {CASES!r}))"
    )
    bits = runner.python(root, program)
    check(len(bits) == len(CASES) and set(bits) <= {"0", "1"},
          "Evaluator emitted an invalid result")
    results = [
        {"amount_cents": amount, "expected": expected,
         "actual": bit == "1", "passed": (bit == "1") == expected}
        for amount, expected, bit in zip(CASES, EXPECTED, bits)
    ]
    failures = [item["amount_cents"] for item in results if not item["passed"]]
    return {"passed": len(results) - len(failures), "total": len(results),
            "failed_amounts_cents": failures, "cases": results}


def digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def investigate(candidates: tuple[Candidate, ...] = CANDIDATES) -> dict[str, Any]:
    """Run the entire reviewed fixture; candidates are supplied, not AI-generated."""
    check(0 < len(candidates) <= 8, "Supply one to eight trusted candidates")
    check(len({c.uid for c in candidates}) == len(candidates), "Duplicate candidate IDs")
    events: list[dict[str, Any]] = []

    def emit(kind: str, **data: Any) -> None:
        events.append({"seq": len(events) + 1, "kind": kind, "data": data})

    with tempfile.TemporaryDirectory(prefix="faultgraft-") as directory:
        root = Path(directory)
        repo = root / "repo"
        repo.mkdir()
        runner = Runner(root / "empty-hooks")
        runner.git(repo, "init", "--quiet", "--initial-branch=main", "--template=")
        write_source(repo / "money.py", DOLLARS)
        write_source(repo / "promo.py", BASE_PROMO)
        runner.commit(repo, "Use dollars with promotions disabled", "money.py", "promo.py")
        runner.git(repo, "switch", "-qc", "integer-cents")
        write_source(repo / "money.py", CENTS)
        runner.commit(repo, "Return integer cents", "money.py")
        conversion = runner.python(
            repo, "import sys; sys.path.insert(0, '.'); from money import subtotal; "
            f"print(all(type(subtotal(c)) is int and subtotal(c) == c for c in {CASES!r}))",
        )
        check(conversion == "True", "Integer cents branch failed")
        emit("branch.checked", branch="integer-cents", passed=True)
        runner.git(repo, "switch", "-qc", "vip-discount", "main")
        write_source(repo / "promo.py", BAD_PROMO)
        runner.commit(repo, "Offer VIP discounts from 50 dollars", "promo.py")
        branch_eval = evaluate(runner, repo)
        check(branch_eval["passed"] == len(CASES), "Discount branch failed")
        emit("branch.checked", branch="vip-discount", passed=True)
        runner.git(repo, "switch", "-q", "integer-cents")
        runner.git(repo, "merge", "--no-ff", "--quiet", "-m", "Combine changes", "vip-discount")
        parents = runner.git(repo, "rev-list", "--parents", "-n", "1", "HEAD").split()
        check(len(parents) == 3, "Expected a two-parent merge")
        base = parents[0]
        emit("merge.created", commit=base, parents=parents[1:])
        baseline = evaluate(runner, repo)
        check(baseline["failed_amounts_cents"] == [50, 1200, 4999],
              "Expected semantic regression was not reproduced")
        emit("baseline.evaluated", result=baseline)
        trials: list[dict[str, Any]] = []
        verified: dict[str, Any] | None = None
        for index, candidate in enumerate(candidates):
            worktree = root / f"trial-{index}"
            runner.git(repo, "worktree", "add", "--quiet", "--detach", str(worktree), base)
            write_source(worktree / "promo.py", candidate.source)
            delta = runner.git(worktree, "diff", "--no-ext-diff", "--no-color", "--", "promo.py")
            changes = runner.git(worktree, "status", "--porcelain").splitlines()
            check(changes == [" M promo.py"], "Candidate must change only promo.py")
            result = evaluate(runner, worktree)
            trial = {"id": candidate.uid, "hypothesis": candidate.hypothesis,
                     "base_commit": base, "patch": delta, "patch_sha256": digest(delta),
                     "result": result,
                     "verdict": "passed_contract" if result["passed"] == len(CASES) else "rejected"}
            trials.append(trial)
            emit("candidate.evaluated", candidate_id=candidate.uid,
                 verdict=trial["verdict"], result=result)
            runner.git(repo, "worktree", "remove", "--force", str(worktree))
        # Verify the first passing candidate in a separately cloned checkout.
        # If independent verification fails, do not report a verified solution.
        winners = [t for t in trials if t["verdict"] == "passed_contract"]
        if winners:
            winner = winners[0]
            clean = root / "verification"
            runner.git(root, "clone", "--quiet", "--no-local", str(repo), str(clean))
            runner.git(clean, "switch", "--quiet", "--detach", base)
            check(not runner.git(clean, "status", "--porcelain").strip(),
                  "Verification checkout was not clean")
            runner.git(clean, "apply", "--check", "-", input_text=winner["patch"])
            runner.git(clean, "apply", "-", input_text=winner["patch"])
            fresh_delta = runner.git(clean, "diff", "--no-ext-diff", "--no-color", "--", "promo.py")
            check(digest(fresh_delta) == winner["patch_sha256"], "Verification patch differs")
            result = evaluate(runner, clean)
            check(runner.git(clean, "status", "--porcelain").splitlines() == [" M promo.py"],
                  "Unexpected files changed during verification")
            verified = {"candidate_id": winner["id"], "base_commit": base,
                        "patch_sha256": winner["patch_sha256"], "result": result,
                        "passed": result["passed"] == len(CASES)}
            emit("verification.completed", **verified)
        check(not runner.git(repo, "status", "--porcelain").strip(),
              "Original fixture repository was altered")
        return {"schema_version": 1, "case_id": "semantic-merge-v1",
                "mode": "live", "candidate_origin": "supplied", "base_commit": base,
                "merge_parents": parents[1:], "baseline": baseline, "candidates": trials,
                "verification": verified, "verified": bool(verified and verified["passed"]),
                "events": events}
