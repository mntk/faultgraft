# FaultGraft — Agentic Engineering Control Plane

**Coordinate investigation roles. Test competing hypotheses. Verify patches independently. Turn proven discoveries into reusable engineering knowledge.**

FaultGraft is a local-first, human-steerable orchestration system for debugging and semantic Git merge rescue. Its premise: an AI proposal is not evidence, a passing trial is not independent verification, and a verified patch is not permission to change a developer's code.

The control plane owns the investigation lifecycle, tool admission, budgets, candidate lineage, durable state, review and memory. The deliberately small synthetic incidents test those architectural properties without requiring credentials or risking a real repository.

> **Release status: v0.2.0 release candidate (RC2).** Functional local vertical slice; trusted synthetic fixtures only. Default provider is scripted, not an LLM. The optional OpenAI-compatible adapter has automated loopback-stub coverage and a maintainer-reported live local-model validation on the post-RC2 implementation. This is not a production sandbox, autonomous general-purpose debugger, or hosted agent service.

## See it work in under a minute

Prerequisites: Python 3.10+ and Git on PATH. No runtime third-party dependencies, Docker, API keys, or network access required for scripted runs.

Clone the current main branch and run from the repository root:

```bash
git clone https://github.com/mntk/faultgraft.git
cd faultgraft
```

The [v0.2.0-rc.2 release](https://github.com/mntk/faultgraft/releases/tag/v0.2.0-rc.2) predates the local-only hardening on `main`.

```bash
python -m faultgraft core start --case merge
python -m faultgraft core start --case async
python -m unittest discover -s tests -v
```

Each incident prints its ID, evidence, candidate lineage and status. A successful fresh-clone verification ends at **awaiting_approval**, not automatic application.

In another terminal, launch the local monitor:

```bash
python -m faultgraft core serve
```

Open [http://127.0.0.1:8765](http://127.0.0.1:8765) to see persisted live state, hypothesis lineage, rejected candidates, evidence and events. The page polls every two seconds and is read-only. Approval and abort remain CLI actions. Do not expose this port to the internet.

**Semantic merge — incorrect threshold after a clean merge:** baseline 3/6; the first candidate is rejected (4/6), the second independently verifies (6/6).

![Real scripted merge incident monitor showing rejected and verified candidates](docs/assets/monitor-merge.png)

**Async cancellation — pending state and retry:** baseline 4/6; the first candidate is rejected (5/6), the second independently verifies (6/6).

![Real scripted async incident monitor showing rejected and verified candidates](docs/assets/monitor-async.png)

*Actual browser captures of fresh scripted runs (zero LLM calls), not screenshots of LM Studio.* Generated and checked in [GitHub Actions run 51164055647](https://github.com/mntk/faultgraft/actions/runs/51164055647) with `evals/capture_monitor.py`. The [CI workflow](https://github.com/mntk/faultgraft/actions/workflows/ci.yml) retains fresh screenshot artifacts when the browser check passes.

To exercise human controls, substitute the actual incident ID printed by the CLI for ID below:

```bash
python -m faultgraft core status ID
python -m faultgraft core events ID
python -m faultgraft core approve ID
python -m faultgraft core export ID --output reviewed.patch
python -m faultgraft core memory
python -m faultgraft core approve-memory ID
python -m faultgraft core start --case merge-followup
```

Export writes a new patch file; it does not apply the patch to any repository. Episode approval is a separate action. An approved lesson can reorder later proposals, but never bypass testing.

Pause at a trial checkpoint and resume with the same database:

```bash
python -m faultgraft core start --case merge --steps 1
python -m faultgraft core resume ID
# Or abort while paused / request cooperative abort during a run:
python -m faultgraft core abort ID
```

Use `python -m faultgraft core --db path/to/state.sqlite3 <command>` for a separate database. Default is `.faultgraft/incidents.sqlite3`, ignored by Git. Run CLI help for policy parameters.

## Architecture

```mermaid
flowchart TD
    Human["Developer / CLI"] --> Core["Deterministic coordinator"]
    Core --> Architect["Hypothesis architect"]
    Architect --> Model["Scripted or optional model provider"]
    Model --> Gate["Typed proposal + policy gate"]
    Gate --> Trial["Merge surgeon / root-cause detective"]
    Trial --> Worktree["Separate Git trial"]
    Worktree --> Oracle["Fixed evaluation contract"]
    Oracle --> Core
    Core --> Verify["Independent fresh-clone verifier"]
    Verify --> Review["Human patch approval"]
    Review --> Export["Patch export only"]
    Verify --> Reflect["Deterministic reflector"]
    Reflect --> MemoryGate["Separate memory approval"]
    Review --> MemoryGate
    MemoryGate --> Memory[("Approved episodes")]
    Memory -->|"Hints only"| Architect
    Core --> DB[("SQLite state + event journal")]
    DB --> Monitor["Local live read-only monitor"]
```

Roles are explicit execution responsibilities. They are **not** five independent LLM instances, a swarm or autonomous distributed services. The architect can be model-driven; the experiment, verifier and reflector are deterministic. The orchestrator is the authority.

| Capability | Implemented evidence |
|---|---|
| Bounded hypotheses | Strict action schema, proposal/trial limits, parent lineage and duplicate-action detection |
| Model governance | Explicit selection, call reservations, reported-token accounting, socket I/O timeout; invalid output/missing usage blocks execution |
| Durable orchestration | Transactional state + ordered events, per-incident worker lease and fencing; checkpoint pause/resume and expired-lease recovery |
| Execution discipline | Allowlisted fixture templates, disposable worktrees, external fixed contracts; fresh-clone exact patch reconstruction and verification |
| Human oversight | Abort, patch approval before export, separate approval before memory eligibility |
| Engineering memory | Evidence-linked episode; retrieve up to three approved episodes by incident family, never copy a previous numeric threshold blindly |
| Observability | CLI JSON, live local monitor, recorded reproducible evaluation outputs |
| Release quality | Standard-library tests, CI configuration, security boundaries, ADRs and Apache-2.0 license |

## Evaluation

The fixtures test failure modes rather than decorate the README.

| Incident | Baseline | Deliberately inadequate proposal | Verified candidate |
|---|---:|---|---:|
| Clean semantic merge: dollars → cents | 3/6 | Disable discounts: 4/6 | Normalize threshold: 6/6 |
| Async cancellation / retry invariant | 4/6 | Drop all writes: 5/6 | Roll back pending state: 6/6 |
| Related threshold at 75 dollars | 3/6 | Disable discounts: 4/6 (without recall) | Derive new integer threshold: 6/6 |

Run the paired memory experiment and other scenarios:

```bash
python evals/run.py
```

The included [recorded evaluation](evals/recorded.json) is a real scripted run, not a live model trace or statistically meaningful benchmark. The related case is a controlled variation of a known fixture, not an unseen held-out engineering task. Approved memory changes the scripted order from two trials to one in that scenario by construction; generalization or cost improvement is not established.

Read [evaluation protocol and results](docs/evaluation.md), [implemented architecture](docs/architecture.md), [decision records](docs/adr/README.md), [security model](SECURITY.md), and [roadmap](ROADMAP.md).

## Optional model provider (bring your own configuration)

The explicit `openai-compatible` mode sends a bounded synthetic fixture description, prior trial outcomes and approved memory hints to a configured chat-completions endpoint. Set the following environment variables in your shell:

- `FAULTGRAFT_MODEL_BASE_URL`: HTTPS endpoint base including its version path, or HTTP loopback endpoint for a local model.
- `FAULTGRAFT_MODEL`: exact model identifier accepted by your endpoint.
- `FAULTGRAFT_API_KEY`: optional credential; required if your provider requires it. Never commit it.
- `FAULTGRAFT_LOCAL_ONLY=1`: optional fail-closed privacy guard that rejects any non-loopback inference endpoint before a request is made.
- `FAULTGRAFT_MODEL_TIMEOUT_SECONDS`: optional socket I/O timeout (1–300 seconds). Defaults to 120 for loopback HTTP and 20 for HTTPS; this is not a hard end-to-end deadline.

```bash
python -m faultgraft core start --case merge --provider openai-compatible --max-model-calls 3 --max-trials 3
```

The API adapter expects a JSON proposal within chat-completions message content and positive `usage.total_tokens` in the response. It refuses incompatible responses instead of silently falling back to scripted behavior. Some providers use different response shapes or token parameters and will not work without another adapter. Remote requests can incur charges. Set `FAULTGRAFT_LOCAL_ONLY=1` when using a local model to reject remote endpoints; this constrains FaultGraft's destination but does not control other applications' network access. Limits are call/dispatch counts and **reported** token limits, not guaranteed provider-side spend caps. Automated integration tests use a loopback stub; a separate real local-model run is documented below. See [local-model validation](docs/local-model-validation.md) for reproduction instructions.

## Live local-model validation

On 2026-12-22, the maintainer ran the synthetic semantic-merge fixture on Windows using LM Studio and `unsloth/qwen3.5-4b` (non-thinking mode), with `FAULTGRAFT_LOCAL_ONLY=1`. The verified source was the [local-only hardening PR](https://github.com/mntk/faultgraft/pull/1) head `1d298ca4a3ebc90e8a72ff69640162e697d7c984`.

| Evidence | Observed |
| --- | --- |
| Real model calls | 1 |
| Reported tokens | 457 |
| LM Studio reported model processing time | 21.587 s |
| Fresh-clone verification | Passed (6/6 checks) |
| Incident status | `awaiting_approval` |

Earlier 500-token thinking-mode responses reached the length limit with empty final content. FaultGraft rejects invalid proposal schema before trial dispatch; the earlier run journal was not collected, so its rejection count is unknown. A non-thinking run with a 1400-token completion limit returned a valid proposal; the verified patch was not automatically approved or applied. These are maintainer-reported aggregate observations on one synthetic fixture, not a general debugging benchmark or a guarantee of network isolation for other applications. See the [sanitized local-model evidence](evals/local-model-validation.json), [reproduction guide](docs/local-model-validation.md), and [PR #1](https://github.com/mntk/faultgraft/pull/1). A new live run is required to validate a later revision.

## Design tradeoffs & lessons learned

- A valid Git merge can still violate a domain invariant: use an external contract to verify behavior rather than trusting a clean merge.
- Thinking-mode Qwen exhausted its response budget without valid JSON during early local runs; a bounded non-thinking configuration produced a usable candidate. Invalid proposals cannot enter experiments.
- Local-only inference is an explicit fail-closed provider policy, not an operating-system sandbox. The default scripted provider remains a reproducible offline baseline.

## Code map

```text
faultgraft/core/
  contracts.py   typed proposals, budgets, fingerprints
  providers.py   scripted and optional compatible API adapters
  engine.py      coordinator and role lifecycle
  fixtures.py    trusted patch templates, Git trials, independent verification
  store.py       SQLite snapshots, events, lease fencing, approved episodes
  cli.py         human control and export
  monitor.py     loopback-only read-only HTTP state
faultgraft/      original fixture evaluators and subprocess primitives
tests/           regression, governance, recovery and monitor tests
evals/           reproducible experiment and recorded results
docs/            architecture, security and decisions
```

The original standalone fixture commands (`python -m faultgraft --case merge` and `--case async`) remain available for compatibility. They are deterministic experiments, not control-plane runs.

## Project ownership and license

FaultGraft originated from Ivan Turcinov's concept for evidence-driven agent coordination, recursive engineering investigations and verified memory. The project is developed with AI assistance; the portfolio focuses on architectural direction, system design, constraints, acceptance criteria and verifiable artifacts, not a claim that every line was manually authored.

Licensed under [Apache-2.0](LICENSE). See [NOTICE](NOTICE) and [third-party notices](THIRD_PARTY_NOTICES.md). Contributions are welcome after the maintainer's release review. See [CONTRIBUTING.md](CONTRIBUTING.md).
