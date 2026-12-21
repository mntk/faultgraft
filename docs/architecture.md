# Implemented architecture — Core v0.2

The coordinator is a single-process sequential worker per incident. SQLite is the local authority for snapshots and events; read-only HTTP is a separate process/server. The model gateway cannot call Git, provide executable code, choose a working directory or write memory. A proposal is admitted only after the closed action contract validates.

## Incident lifecycle

```mermaid
stateDiagram-v2
    [*] --> queued
    queued --> running: claim
    running --> paused: trial checkpoint
    paused --> running: resume
    running --> running: reject / propose / trial / verify
    running --> awaiting_approval: fresh-clone pass + episode proposal
    awaiting_approval --> approved: human patch approval
    approved --> [*]
    running --> unresolved: budget or no viable hypothesis
    running --> failed: execution or provider error
    running --> aborted: cooperative abort
    queued --> aborted
    paused --> aborted
    awaiting_approval --> aborted
```

A successful trial is a candidate for verification, not approval. Verification regenerates the permitted template on an independent clone, compares its patch, restores the baseline, applies the exact recorded patch, and runs the fixed contract. Patch export validates the stored digest and is gated by human approval. Candidate parent identifies the previously admitted hypothesis, representing serial refinement lineage; no concurrent branch expansion or arbitrary graph edits exist yet.

## Data and recovery

| SQLite table | Data |
|---|---|
| incidents | ID, JSON snapshot (policy, provider identity, candidate nodes, evidence, counters, verification), lease token and expiry, abort flag |
| events | Incident ID, monotonic sequence, event kind, wall time, JSON payload |
| episodes | Incident reference, family, approval flag and evidence-linked JSON |

A single write transaction stores snapshot and event; read-only queries use WAL snapshots without taking an immediate write transaction. Episode creation accompanies the awaiting-approval state atomically. Patch and memory approvals are separate transactional transitions. The journal is append-only through the application; databases are not cryptographically tamper-evident or protected from a local user with write access.

Claiming a worker uses a transaction; a 600-second renewable lease and random fencing token reject stale writes. A restarted worker can claim an expired lease. Committed trial results are not re-dispatched. Interrupted uncommitted trials may be replayed and consume another dispatch; effects are confined to disposable fixture repositories. Model calls are reserved before dispatch; an interrupted request with unknown usage fails closed on recovery. There is no exactly-once model billing or general-purpose job scheduling. Pause is checkpoint-based and abort is cooperative, not immediate process termination. The wall-clock incident age includes paused time and is checked at control boundaries, not a hard process kill deadline.

## Agent role contracts

| Role | Input | Output | Authority |
|---|---|---|---|
| Coordinator | Incident snapshot, policy, evidence | State transition and event | Admit, dispatch, stop, record; cannot approve as a human |
| Hypothesis architect | Synthetic contract, baseline, prior results, approved hints | Action, parameters, hypothesis, prediction | Propose only |
| Merge surgeon / root-cause detective | Admitted action and baseline | Patch + test results | Trusted fixture template only |
| Independent verifier | Action, patch digest, base | Fresh-clone result | Reconstruct, compare, reapply, check; cannot approve |
| Reflector | Verified evidence | Proposed family rule and provenance | Cannot activate memory |
| Human | State, evidence, proposed episode | Approval or abort | Patch export and episode eligibility |

## Model accounting and limitations

Model calls are counted before network dispatch; invalid JSON is metered if the provider reports usage. Missing usage causes failure. Reported tokens may exceed the cap on the final request because input token usage is known only after a response; no further trial is admitted from that response. Completion limit is sent to the provider but enforcement depends on provider behavior. No exact monetary cost accounting, token estimator, request retries, dynamic model routing or live-LLM validation exists yet. The local HTTP adapter has been exercised against a deterministic stub.

## Future architecture

The original target includes arbitrary repo capture, richer hypothesis DAGs, distributed agents, isolated container runners, embeddings and IDE integration. These are design directions, not current features. See [roadmap](../ROADMAP.md).
