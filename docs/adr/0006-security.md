# ADR 0006 — Explicit execution trust boundary
Status: current limitation; restricted driver proposed.

Context: running real untrusted project code is consequential. Decision: current CLI accepts no external project paths and runs only reviewed synthetic code. Future execution must protect host filesystem, secrets, network and evaluation contract, with tested resource limits. Alternative: treat Git worktrees or ordinary containers as a sufficient boundary. Consequence: safer scoped prototype; no claim of OS isolation or multi-tenant readiness.
