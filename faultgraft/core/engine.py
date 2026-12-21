# SPDX-License-Identifier: Apache-2.0
"""Deterministic orchestration across proposal, experiment, verifier and reflector."""
from dataclasses import asdict
import time
import uuid
from ..gitops import ExperimentError
from .contracts import CASES, ControlError, LeaseLost, Policy, Proposal
from .fixtures import Fixture
from .providers import provider_for

def family(case):
    return "cancellation" if case == "async" else "money-units"

def identity(provider):
    return provider.identity() if hasattr(provider, "identity") else {"provider": provider.name}

def begin(store, case, provider, policy=None, steps=None):
    if steps is not None and (type(steps) is not int or steps < 1):
        raise ControlError("Steps must be a positive integer")
    if case not in CASES:
        raise ControlError("Unsupported fixture")
    # Model configuration is explicit and bound to the incident on every resume.
    adapter = provider_for(provider) if isinstance(provider, str) else provider
    policy = policy or Policy()
    state = {"schema": 1, "id": uuid.uuid4().hex, "case": case, "provider": identity(adapter),
             "created_at": time.time(), "status": "queued", "policy": asdict(policy),
             "counters": {"proposals": 0, "trials": 0, "model_calls": 0, "reported_tokens": 0},
             "candidates": [], "memory_hints": store.memory(family(case), True)[:3]}
    store.create(state)
    return run(store, state["id"], adapter, steps)

def run(store, uid, provider=None, steps=None):
    if steps is not None and (type(steps) is not int or steps < 1):
        raise ControlError("Steps must be a positive integer")
    previous = store.get(uid)
    adapter = provider or provider_for(previous["provider"]["provider"])
    if identity(adapter) != previous["provider"]:
        raise ControlError("Provider configuration differs from incident")
    state, token = store.claim(uid)
    policy = Policy(**state["policy"])
    counts = state["counters"]
    executed = 0

    def emit(kind, payload=None, episode=None):
        store.save(state, token, kind, payload, episode)

    def finish(status, reason):
        state["status"], state["reason"] = status, reason
        emit("incident." + status, {"reason": reason})
        return state

    def checkpoint():
        if store.stopped(uid, token):
            return finish("aborted", "Human requested abort")
        if time.time() - state["created_at"] >= policy.max_age_seconds:
            return finish("unresolved", "Incident age limit reached")
        return None

    try:
        if checkpoint():
            return state
        if state.get("model_request_pending"):
            return finish("failed", "Interrupted model request; usage unknown; not automatically retried")
        with Fixture(state["case"]) as fixture:
            if "base_commit" in state:
                if state["base_commit"] != fixture.base or state["baseline"] != fixture.baseline:
                    return finish("failed", "Fixture baseline drift")
            else:
                state.update(base_commit=fixture.base, baseline=fixture.baseline, merge_parents=fixture.parents)
                emit("baseline.evaluated", {"commit": fixture.base, "parents": fixture.parents, "result": fixture.baseline})
            while True:
                if checkpoint():
                    return state
                pending = next((c for c in state["candidates"] if c["status"] in ("admitted", "trial_pending", "trial_passed")), None)
                if pending and pending["status"] == "trial_passed":
                    item = pending
                    # Verification never trusts the trial verdict alone.
                    emit("verifier.started", {"candidate": item["id"]})
                    verification = fixture.verify(Proposal.parse(item["proposal"], state["case"]), item["evidence"])
                    state["verification"] = verification
                    item["status"] = "verified" if verification["passed"] else "verification_failed"
                    emit("verifier.completed", {"candidate": item["id"], **verification})
                    if not verification["passed"]:
                        continue
                    if checkpoint():
                        return state
                    state["winner"] = item["id"]
                    # Deterministic reflector; no claim of model-generated knowledge.
                    action = item["proposal"]["action"]
                    rules = {"set_threshold_cents": "Normalize the threshold to the current unit and re-test the boundary; derive the value from the new contract.",
                             "rollback_pending": "Clean pending state on cancellation while preserving successful retry."}
                    episode = {"incident": uid, "family": family(state["case"]), "action": action,
                               "rule": rules.get(action, "Repeat independent verification before accepting the action."),
                               "case": state["case"], "candidate": item["id"], "base_commit": fixture.base,
                               "patch_sha256": verification["patch_sha256"], "checks": verification["result"]}
                    state["status"] = "awaiting_approval"
                    emit("reflector.episode_proposed", {"episode": episode}, episode=episode)
                    return state
                # Recovery after a crash between verifier completion and episode commit.
                verified = next((c for c in state["candidates"] if c["status"] == "verified"), None)
                if verified:
                    verified["status"] = "trial_passed"
                    continue
                if steps is not None and executed >= steps:
                    return finish("paused", "Requested trial checkpoint")
                if pending is None:
                    if counts["proposals"] >= policy.max_proposals or counts["trials"] >= policy.max_trials:
                        return finish("unresolved", "Proposal or trial budget exhausted")
                    if adapter.metered and (counts["model_calls"] >= policy.max_model_calls or
                                            counts["reported_tokens"] >= policy.max_reported_tokens):
                        return finish("unresolved", "Model budget exhausted")
                    counts["proposals"] += 1
                    if adapter.metered:
                        counts["model_calls"] += 1
                        state["model_request_pending"] = True
                    emit("architect.requested", {"proposal_number": counts["proposals"], "provider": state["provider"]})
                    response = adapter.propose(state, min(policy.completion_tokens,
                                              policy.max_reported_tokens - counts["reported_tokens"]))
                    if adapter.metered:
                        if type(response.tokens) is not int or response.tokens <= 0:
                            return finish("failed", "Model usage unavailable")
                        counts["reported_tokens"] += response.tokens
                        state["model_request_pending"] = False
                        emit("architect.usage_recorded", {"reported_tokens": response.tokens})
                        if counts["reported_tokens"] > policy.max_reported_tokens:
                            return finish("unresolved", "Reported token budget exceeded; proposal not executed")
                    if checkpoint():
                        return state
                    try:
                        proposal = Proposal.parse(response.proposal, state["case"])
                    except ControlError:
                        emit("policy.proposal_rejected", {"reason": "Invalid proposal schema or forbidden action"})
                        continue
                    if any(c["fingerprint"] == proposal.fingerprint for c in state["candidates"]):
                        emit("policy.duplicate_rejected", {"fingerprint": proposal.fingerprint})
                        continue
                    item = {"id": f"h{counts['proposals']}", "parent": state["candidates"][-1]["id"] if state["candidates"] else None,
                            "proposal": proposal.as_dict(), "fingerprint": proposal.fingerprint,
                            "status": "admitted", "role": "root-cause-detective" if state["case"] == "async" else "merge-surgeon"}
                    state["candidates"].append(item)
                    emit("hypothesis.admitted", {"candidate": item["id"], "parent": item["parent"], "action": proposal.action})
                else:
                    item = pending
                    proposal = Proposal.parse(item["proposal"], state["case"])
                if checkpoint():
                    return state
                # A crash can repeat an uncommitted isolated trial, but every dispatch consumes budget.
                if counts["trials"] >= policy.max_trials:
                    return finish("unresolved", "Trial budget exhausted")
                counts["trials"] += 1
                item["status"] = "trial_pending"
                emit("trial.started", {"candidate": item["id"], "role": item["role"]})
                evidence = fixture.trial(proposal)
                item["evidence"] = evidence
                item["status"] = "trial_passed" if fixture.passes(evidence["result"]) else "rejected"
                executed += 1
                emit("trial.completed", {"candidate": item["id"], "status": item["status"], "result": evidence["result"],
                                         "patch_sha256": evidence["patch_sha256"]})
    except LeaseLost:
        # A stale worker may no longer record even a failure.
        raise
    except (ControlError, ExperimentError) as exc:
        # Trust-boundary errors are sanitized by their sources; no raw model or subprocess output.
        return finish("failed", str(exc))
    except Exception as exc:
        # Unexpected internal or malformed evidence: fail closed without leaking
        # model content, private paths or raw database/subprocess diagnostics.
        return finish("failed", f"Unexpected internal error ({type(exc).__name__}); no further actions admitted")
