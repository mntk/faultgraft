# SPDX-License-Identifier: Apache-2.0
"""Run an offline evidence-first investigation."""
from __future__ import annotations

import argparse
import json
import sys

from .async_cancel import investigate_async
from .gitops import ExperimentError
from .semantic_merge import investigate


def main() -> int:
    if len(sys.argv) > 1 and sys.argv[1] == "core":
        from .core.cli import main as core_main
        return core_main(sys.argv[2:])
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", choices=("merge", "async"), default="merge",
                        help="Built-in fixture to investigate")
    parser.add_argument("--json", action="store_true", help="Emit structured evidence")
    args = parser.parse_args()
    try:
        report = investigate() if args.case == "merge" else investigate_async()
    except ExperimentError as exc:
        print(f"Experiment could not complete: {exc}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print(f"FaultGraft | {report['case_id']} (live; supplied candidates)")
        print(f"Base commit: {report['base_commit'][:12]}")
        if args.case == "merge":
            print("Clean merge (2 parents)")
        baseline = report["baseline"]
        print(f"Baseline: {baseline['passed']}/{baseline['total']} checks passed")
        for candidate in report["candidates"]:
            result = candidate["result"]
            if args.case == "merge":
                failures = ", ".join(f"${c / 100:.2f}" for c in result["failed_amounts_cents"]) or "none"
            else:
                failures = ", ".join(result["failed_checks"]) or "none"
            print(f"{candidate['id']}: {candidate['verdict']} ({result['passed']}/{result['total']}); "
                  f"failures: {failures}")
        verification = report["verification"]
        if verification:
            result = verification["result"]
            print(f"Fresh-clone verification: {result['passed']}/{result['total']} checks passed")
        print("VERIFIED" if report["verified"] else "UNRESOLVED")
    return 0 if report["verified"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
