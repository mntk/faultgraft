# SPDX-License-Identifier: Apache-2.0
"""Run the real local-model fixture and print only aggregate evidence."""
import argparse
from collections import Counter
import json
import os
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from faultgraft.core.contracts import ControlError, Policy
from faultgraft.core.engine import begin
from faultgraft.core.providers import OpenAICompatible
from faultgraft.core.store import Store


def summary(state, events, elapsed):
    verification = state.get("verification") or {}
    result = verification.get("result") or {}
    counts = state["counters"]
    kinds = Counter(e["kind"] for e in events)
    return {
        "case": state["case"],
        "provider": state["provider"]["provider"],
        "model": state["provider"].get("model"),
        "local_only": state["provider"].get("local_only") is True,
        "reasoning_effort": state["provider"].get("reasoning_effort"),
        "status": state["status"],
        "model_calls": counts["model_calls"],
        "reported_tokens": counts["reported_tokens"],
        "trial_dispatches": counts["trials"],
        "policy_rejected_proposals": kinds["policy.proposal_rejected"],
        "duplicate_rejections": kinds["policy.duplicate_rejected"],
        "verification_passed": verification.get("passed") is True,
        "checks_passed": result.get("passed"),
        "checks_total": result.get("total"),
        "elapsed_seconds": round(elapsed, 3),
    }


def passed(record):
    return (
        record["provider"] == "openai-compatible"
        and record["local_only"]
        and record["model_calls"] > 0
        and record["reported_tokens"] > 0
        and record["verification_passed"]
        and record["checks_passed"] == record["checks_total"] == 6
        and record["status"] == "awaiting_approval"
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", required=True, help="New database under .faultgraft/")
    args = parser.parse_args()
    db_path = Path(args.db).resolve()
    root = Path(".faultgraft").resolve()
    if not db_path.is_relative_to(root) or db_path.exists():
        parser.error("Choose a fresh database under .faultgraft/")
    if os.environ.get("FAULTGRAFT_LOCAL_ONLY") != "1":
        parser.error("Set FAULTGRAFT_LOCAL_ONLY=1 before validation")
    try:
        provider = OpenAICompatible()
        db = Store(db_path)
        started = time.monotonic()
        state = begin(db, "merge", provider, Policy(
            max_proposals=3, max_trials=3, max_model_calls=3,
            max_reported_tokens=12000, completion_tokens=1400,
            max_age_seconds=1200,
        ))
        record = summary(state, db.events(state["id"]), time.monotonic() - started)
        print(json.dumps(record, indent=2))
        return 0 if passed(record) else 2
    except (ControlError, OSError):
        print("FaultGraft: local validation could not complete; inspect configuration.", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
