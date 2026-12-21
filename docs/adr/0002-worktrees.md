# ADR 0002 — Detached worktree experiments
Status: implemented for bundled cases.

Context: competing patches must not contaminate one another. Decision: construct each trial in a detached worktree against the same recorded base. Alternative: mutate one checkout repeatedly. Consequence: shared Git metadata reduces duplication, but worktree separation is not security isolation. Sequential trials keep the prototype simple.
