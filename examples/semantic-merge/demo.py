# SPDX-License-Identifier: Apache-2.0
"""Reproduce a semantic merge regression in a disposable, offline Git repo."""
from __future__ import annotations

import difflib
import os
from pathlib import Path
import subprocess
import sys
import tempfile

CASES = (49, 50, 1200, 4999, 5000, 5001)
DOLLARS = """from decimal import Decimal

def subtotal(cents):
    return Decimal(cents) / 100
"""
CENTS = """def subtotal(cents):
    return cents
"""
BASE = """def eligible(subtotal):
    return False
"""
PROMO = """def eligible(subtotal):
    return subtotal >= 50
"""
PATCHED = """VIP_THRESHOLD_CENTS = 5_000

def eligible(subtotal):
    return subtotal >= VIP_THRESHOLD_CENTS
"""


def require(condition: bool, message: str) -> None:
    if not condition:
        raise RuntimeError(message)


def main() -> None:
    with tempfile.TemporaryDirectory(prefix="faultgraft-") as directory:
        root = Path(directory)
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull,
                   GIT_TERMINAL_PROMPT="0", GIT_MERGE_AUTOEDIT="no")
        hooks = root / "empty-hooks"
        hooks.mkdir()

        def run(*cmd: str) -> str:
            result = subprocess.run(cmd, cwd=root, env=env, text=True,
                                    stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            if result.returncode:
                raise RuntimeError(result.stderr or result.stdout)
            return result.stdout.strip()

        def git(*args: str) -> str:
            return run("git", "-c", "user.name=FaultGraft Fixture",
                       "-c", "user.email=fixture@example.invalid",
                       "-c", f"core.hooksPath={hooks.as_posix()}", *args)

        def commit(file: str, source: str, message: str) -> None:
            (root / file).write_text(source, encoding="utf-8")
            git("add", file)
            git("commit", "-qm", message)

        def evaluate(amounts: tuple[int, ...], expr: str) -> str:
            # Only the two modules written above are imported from this directory.
            program = (
                "import sys; sys.path.insert(0, '.'); "
                "from money import subtotal; from promo import eligible; "
                f"print(''.join('1' if ({expr}) else '0' for c in {amounts!r}))"
            )
            return run(sys.executable, "-I", "-B", "-c", program)

        git("init", "--quiet", "--initial-branch=main", "--template=")
        (root / "money.py").write_text(DOLLARS, encoding="utf-8")
        git("add", "money.py")
        commit("promo.py", BASE, "Use dollars with promotions disabled")
        git("checkout", "-qb", "integer-cents")
        commit("money.py", CENTS, "Return integer cents")
        require(evaluate(CASES, "type(subtotal(c)) is int and subtotal(c) == c")
                == "111111", "Conversion check failed")
        print("A  integer-cents   PASS  subtotal returns cents")
        git("checkout", "-qb", "vip-discount", "main")
        commit("promo.py", PROMO, "Offer VIP discounts from 50 dollars")
        expected = "000011"  # independent business rule for CASES
        require(evaluate(CASES, "eligible(subtotal(c))") == expected,
                "Promotion check failed")
        print("B  vip-discount    PASS  threshold is $50.00")
        git("checkout", "-q", "integer-cents")
        git("merge", "--no-ff", "--quiet", "-m", "Combine both changes", "vip-discount")
        require(len(git("rev-list", "--parents", "-n", "1", "HEAD").split()) == 3,
                "Expected a two-parent merge commit")
        print("Git merge          CLEAN (two parents, no text conflicts)")
        actual = evaluate(CASES, "eligible(subtotal(c))")
        require(actual == "011111", f"Unexpected failure pattern: {actual}")
        print("Business rule      FAIL  $12.00 gets the discount (1200 >= 50)")
        print("\nReference patch (provided in this fixture)")
        print("\n".join(difflib.unified_diff(PROMO.splitlines(), PATCHED.splitlines(),
                     fromfile="a/promo.py", tofile="b/promo.py", lineterm="")))
        (root / "promo.py").write_text(PATCHED, encoding="utf-8")
        after = evaluate(CASES, "eligible(subtotal(c))")
        print("\nOrder     Expected  Merged    Patched")
        for cents, want, seen, got in zip(CASES, expected, actual, after):
            values = ["yes" if val == "1" else "no" for val in (want, seen, got)]
            print(f"${cents / 100:>5.2f}    {values[0]:<10}{values[1]:<10}{values[2]}")
        require(after == expected, "Reference patch failed")
        print("\nPASS  Reproduced the regression and checked the supplied fix.")


if __name__ == "__main__":
    main()
