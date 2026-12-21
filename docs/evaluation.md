# Evaluation protocol and results

## Reproduce

From repository root, `python evals/run.py` runs five scenarios against a fresh temporary SQLite database and bundled Git fixtures, then emits complete JSON evidence. No model calls, credentials, or network are needed. The checked-in [recorded.json](../evals/recorded.json) is a recorded Linux/Python 3.12.16 run. IDs, wall time and durations vary; check outcomes and Git reconstruction matter. All successful trials are independently verified against a fresh clone.

| Scenario | Baseline | Trial sequence | Fresh check | End state |
|---|---:|---|---|---|
| Semantic merge | 3/6 | 4/6 rejected; 6/6 | 6/6 | approved during memory experiment |
| Async cancellation | 4/6 | 5/6 rejected; 6/6 | 6/6 | awaiting approval |
| Related, no approved memory | 3/6 | 4/6 rejected; 6/6 | 6/6 | awaiting approval |
| Related, approved memory | 3/6 | 6/6 | 6/6 | awaiting approval |
| Budget exhaustion | 4/6 | 5/6 rejected | none | unresolved |

The merge fixture creates a two-parent clean merge, after independent integer-cents conversion and dollars threshold changes. Boundary values, low inputs and qualifying inputs test the intended contract. The async fixture uses an explicit event barrier rather than a probabilistic timing race; cancellation propagation, rollback, no commit on cancellation, reusable lease, exactly one retry commit and no pending residue are checked. The related case changes the monetary threshold to 7,500 cents and reconstructs its oracle. The memory experiment explicitly approves only the initial verified merge episode, then compares the same related contract with and without approval.

The reduced trial count in the memory condition follows the scripted prioritization rule. This is a demonstration of control flow and provenance, **not** a benchmark of model reasoning, learned generalization, cost savings or a production performance estimate. No held-out arbitrary code or real provider was tested.

## Regression suite

`python -m unittest discover -s tests -v` covers the old fixture baseline and new Core. The suite includes invalid schema, forbidden actions, duplicate proposals, count and token budgets, unknown provider usage, unapproved export and memory, paused recovery, stale worker fencing, cooperative abort, altered patch refusal, failure of independent check and read-only HTTP API. Model request shape is tested both with an injected transport and a real local HTTP stub. Additional release tests cover redirects, proxy bypass for loopback HTTP, strict JSON, oversized responses, key exclusion, verifier reuse, true read-only transactions, and no-overwrite export. These test actual transport and control flow, not LLM reasoning. See the tests directly for the exact assertions.
