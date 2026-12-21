# SPDX-License-Identifier: Apache-2.0
"""Contracts at the model/controller trust boundary. No model-supplied code."""
from dataclasses import asdict, dataclass
import hashlib
import json

CASES = ("merge", "async", "merge-followup")
ACTION_SCHEMA = {
    "merge": ("disable_discounts", "set_threshold_cents"),
    "merge-followup": ("disable_discounts", "set_threshold_cents"),
    "async": ("drop_writes", "rollback_pending"),
}

class ControlError(RuntimeError):
    """Expected, safe-to-display controller error."""

class LeaseLost(ControlError):
    """The worker no longer has authority to publish state."""

def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)

def digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()

@dataclass(frozen=True)
class Policy:
    max_proposals: int = 4
    max_trials: int = 3
    max_model_calls: int = 4
    max_reported_tokens: int = 12000
    completion_tokens: int = 500
    max_age_seconds: int = 900

    def __post_init__(self):
        for key, value in asdict(self).items():
            if type(value) is not int or not 1 <= value <= 86400:
                raise ControlError(f"Invalid policy field: {key}")
        if self.completion_tokens > self.max_reported_tokens:
            raise ControlError("Completion limit exceeds total token limit")

@dataclass(frozen=True)
class Proposal:
    action: str
    parameters: dict
    hypothesis: str
    prediction: str

    @classmethod
    def parse(cls, raw, case):
        if case not in ACTION_SCHEMA:
            raise ControlError("Unsupported fixture")
        if not isinstance(raw, dict) or set(raw) != {"action", "parameters", "hypothesis", "prediction"}:
            raise ControlError("Proposal must contain exactly four contract fields")
        action, params = raw["action"], raw["parameters"]
        if not isinstance(action, str) or action not in ACTION_SCHEMA[case]:
            raise ControlError("Action not admitted for this fixture")
        if not isinstance(params, dict):
            raise ControlError("Parameters must be an object")
        if action == "set_threshold_cents":
            if set(params) != {"cents"} or type(params["cents"]) is not int or not 1 <= params["cents"] <= 1_000_000:
                raise ControlError("Threshold must be an integer from 1 to 1000000")
        elif params:
            raise ControlError("This action takes no parameters")
        for field in ("hypothesis", "prediction"):
            value = raw[field]
            if not isinstance(value, str) or not 1 <= len(value) <= 1000 or not value.strip():
                raise ControlError(f"Invalid {field}")
            try:
                value.encode("utf-8")
            except UnicodeEncodeError:
                raise ControlError(f"Invalid Unicode in {field}") from None
        return cls(**raw)

    @property
    def fingerprint(self):
        return digest(canonical({"action": self.action, "parameters": self.parameters}))

    def as_dict(self):
        return asdict(self)
