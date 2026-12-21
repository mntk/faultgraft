# SPDX-License-Identifier: Apache-2.0
"""Reproduce the scripted evaluation. No provider keys or network required."""
from pathlib import Path
import json
import platform
import sys
import tempfile
import time
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from faultgraft.core.engine import begin
from faultgraft.core.contracts import Policy
from faultgraft.core.store import Store

def evaluate():
    with tempfile.TemporaryDirectory(prefix="faultgraft-evaluation-") as directory:
        db = Store(Path(directory)/"incidents.sqlite3")
        rows = {}
        def case(label, name, policy=None, steps=None):
            start = time.perf_counter()
            s = begin(db, name, "scripted", policy, steps)
            rows[label] = {"elapsed_seconds": round(time.perf_counter()-start, 3),
                           "state": s, "events": db.events(s["id"])}
            return s
        merge = case("semantic_merge", "merge")
        case("async_cancellation", "async")
        case("related_no_approved_memory", "merge-followup")
        db.approve(merge["id"])
        db.approve_memory(merge["id"])
        rows["semantic_merge"]["state"] = db.get(merge["id"])
        rows["semantic_merge"]["events"] = db.events(merge["id"])
        case("related_with_approved_memory", "merge-followup")
        case("budget_exhaustion", "async", Policy(max_trials=1))
        expected = {
            "semantic_merge": ("approved", 3, 2, True),
            "async_cancellation": ("awaiting_approval", 4, 2, True),
            "related_no_approved_memory": ("awaiting_approval", 3, 2, True),
            "related_with_approved_memory": ("awaiting_approval", 3, 1, True),
            "budget_exhaustion": ("unresolved", 4, 1, False),
        }
        for label, (status, baseline, trials, verified) in expected.items():
            state = rows[label]["state"]
            observed = (state["status"], state["baseline"]["passed"],
                        state["counters"]["trials"], bool(state.get("verification", {}).get("passed")))
            if observed != (status, baseline, trials, verified):
                raise RuntimeError(f"Evaluation regression: {label}: {observed}")
        return {"schema": 1, "provider": "scripted", "model_requests": 0,
                "python": platform.python_version(), "platform": platform.system(),
                "runs": rows,
                "qualification": "Controlled scripted demonstration; no model benchmark, live model usage, or held-out arbitrary task."}
if __name__ == "__main__":
    print(json.dumps(evaluate(), indent=2))
