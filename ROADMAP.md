# Roadmap

## v0.2.0 — local Core review candidate (implemented)

- Shared typed incident engine for semantic merge, async cancellation and related threshold.
- Explicit scripted provider and optional compatible LLM gateway (mock transport and loopback HTTP-stub validated).
- Sequential hypothesis lineage, budget/duplicate checks, SQLite events and fenced recovery.
- Checkpoint pause, cooperative abort, separate patch and memory approval.
- Fresh clone verification, evidence-linked family retrieval and local read-only monitor.
- Reproducible scripted paired evaluation and regression tests.

## Release gate before public flagship

- Maintainer confirms contributor rights and reviews Apache-2.0 LICENSE, NOTICE and packaging.
- Second-pass code audit and adversarial tests completed for RC2. Independent external review is still recommended.
- Run one real local provider with explicit loopback configuration; publish sanitized trace clearly labeled. No cloud API credits required.
- Run CI on GitHub (Linux, Windows, macOS); local tests currently executed only on Linux.
- Verify browser rendering of live monitor and repository Markdown/Mermaid on target platform.
- Confirm target GitHub identity and repo visibility; publish only the reviewed revision.

## Next stages (not implemented)

1. Non-mutating capture of user repositories, including dirty/conflicted states; enforce consent and scope.
2. Restricted execution driver for untrusted code, with read-only oracle, resource/network controls, tested isolation.
3. Real three-way conflict and human branch-intent constraints; richer hypothesis DAG, prune/fork/redirect controls.
4. Live authenticated control API, explicit scheduling/parallelism and richer visual workflow.
5. Hybrid retrieval and model routing based on measured results, not claimed improvement.
6. Windows/VPS deployment, IDE integration, additional runtimes, team mode after threat-model validation.
