# ADR 0001 — Deterministic-first validation
Status: implemented for bundled cases.

Context: a plausible patch may pass one input and fail a valid boundary case. Decision: keep a fixed contract outside supplied candidate changes; evaluate both positive and negative outcomes. Alternative: ask a model to judge diffs. Consequence: decisions are reproducible but only as strong as the test contract. No general repair success rate is inferred.
