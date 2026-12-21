# ADR 0003 — Reapply in a fresh clone
Status: implemented for bundled cases.

Context: a passing trial may depend on leftover working files. Decision: clone the synthetic baseline locally, apply the selected diff, compare exact patch content and run the fixed checks again. Alternative: rerun in the candidate worktree. Consequence: verifies patch portability for the case; does not prove correctness beyond tested invariants.
