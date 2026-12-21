# SPDX-License-Identifier: Apache-2.0
"""CLI: local control plane; JSON output for automation."""
import argparse
import json
from pathlib import Path
import sys
import sqlite3
from .contracts import CASES, ControlError, Policy
from .engine import begin, run
from .store import Store

def main(argv=None):
    parser = argparse.ArgumentParser(prog="faultgraft core", description=__doc__)
    parser.add_argument("--db", default=".faultgraft/incidents.sqlite3")
    sub = parser.add_subparsers(dest="command", required=True)
    start = sub.add_parser("start")
    start.add_argument("--case", choices=CASES, default="merge")
    start.add_argument("--provider", choices=("scripted", "openai-compatible"), default="scripted")
    start.add_argument("--steps", type=int)
    start.add_argument("--max-proposals", type=int, default=4)
    start.add_argument("--max-trials", type=int, default=3)
    start.add_argument("--max-model-calls", type=int, default=4)
    start.add_argument("--max-reported-tokens", type=int, default=12000)
    start.add_argument("--completion-tokens", type=int, default=500)
    start.add_argument("--max-age-seconds", type=int, default=900)
    for name in ("resume", "status", "events", "abort", "approve", "approve-memory", "export"):
        cmd = sub.add_parser(name)
        cmd.add_argument("id")
        if name == "resume":
            cmd.add_argument("--steps", type=int)
        elif name == "export":
            cmd.add_argument("--output", required=True)
    sub.add_parser("list")
    sub.add_parser("memory")
    monitor = sub.add_parser("serve")
    monitor.add_argument("--port", type=int, default=8765)
    args = parser.parse_args(argv)
    try:
        db = Store(args.db)
        name = args.command
        if name == "start":
            if args.steps is not None and args.steps < 1:
                raise ControlError("Steps must be positive")
            result = begin(db, args.case, args.provider, Policy(
                args.max_proposals, args.max_trials, args.max_model_calls,
                args.max_reported_tokens, args.completion_tokens, args.max_age_seconds), args.steps)
        elif name == "resume":
            result = run(db, args.id, steps=args.steps)
        elif name in ("status", "events", "list", "memory"):
            result = getattr(db, "get" if name == "status" else name)(*([args.id] if name in ("status", "events") else []))
        elif name == "export":
            value = db.patch(args.id)
            with Path(args.output).open("x", encoding="utf-8", newline="\n") as out:
                out.write(value)
            result = {"exported": args.output, "applied": False}
        elif name == "serve":
            from .monitor import serve
            serve(db, args.port)
            return 0
        else:
            getattr(db, name.replace("-", "_"))(args.id)
            result = db.get(args.id)
        print(json.dumps(result, indent=2))
        return 2 if name in ("start", "resume") and result["status"] in ("failed", "unresolved", "aborted") else 0
    except (ControlError, OSError) as exc:
        print(f"FaultGraft: {exc}", file=sys.stderr)
        return 2
    except sqlite3.Error:
        print("FaultGraft: database operation failed", file=sys.stderr)
        return 2
