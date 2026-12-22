# SPDX-License-Identifier: Apache-2.0
"""Explicit providers. The default makes zero model requests."""
from dataclasses import dataclass
import json
import os
from urllib.parse import urlparse
from urllib.request import Request, build_opener, HTTPRedirectHandler, ProxyHandler
from .contracts import ControlError, digest
from .fixtures import description

@dataclass(frozen=True)
class Response:
    proposal: dict
    tokens: int = 0

def proposal(action, params, hypothesis, prediction):
    return {"action": action, "parameters": params, "hypothesis": hypothesis, "prediction": prediction}

class Scripted:
    name = "scripted"
    metered = False

    def propose(self, state, max_tokens):
        case = state["case"]
        hints = state["memory_hints"]
        if case == "async":
            options = [proposal("drop_writes", {}, "Avoid staging records", "Cancellation clean but retry may fail"),
                       proposal("rollback_pending", {}, "Rollback pending record in finally", "All six checks pass")]
        else:
            threshold = 7500 if case == "merge-followup" else 5000
            options = [proposal("disable_discounts", {}, "Disable application of discounts", "Early discounts disappear"),
                       proposal("set_threshold_cents", {"cents": threshold}, "Normalize threshold to cents", "Boundary contract passes")]
        if hints and hints[0]["action"] == options[1]["action"]:
            options.reverse()
        index = state["counters"]["proposals"] - 1
        if index >= len(options):
            raise ControlError("Scripted candidate set exhausted")
        return Response(options[index])

def strict_json(value):
    """Reject duplicate object keys and non-JSON numeric constants."""
    def object_pairs(pairs):
        result = {}
        for key, item in pairs:
            if key in result:
                raise ValueError("Duplicate JSON field")
            result[key] = item
        return result

    def reject_constant(value):
        raise ValueError("Non-JSON numeric constant")

    return json.loads(value, object_pairs_hook=object_pairs, parse_constant=reject_constant)

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None

class OpenAICompatible:
    metered = True
    name = "openai-compatible"

    def __init__(self, transport=None):
        self.model = os.environ.get("FAULTGRAFT_MODEL", "").strip()
        base = os.environ.get("FAULTGRAFT_MODEL_BASE_URL", "").rstrip("/")
        self.key = os.environ.get("FAULTGRAFT_API_KEY", "")
        local_only_setting = os.environ.get("FAULTGRAFT_LOCAL_ONLY", "").strip()
        if local_only_setting not in ("", "0", "1"):
            raise ControlError("FAULTGRAFT_LOCAL_ONLY must be 0 or 1")
        self.local_only = local_only_setting == "1"
        try:
            url = urlparse(base)
            # Accessing port validates the endpoint before any dispatch.
            url.port
            loopback = url.hostname in ("localhost", "127.0.0.1", "::1")
            valid = (url.scheme == "https" and url.hostname or
                     url.scheme == "http" and loopback)
            if self.local_only and not loopback:
                valid = False
            if not valid or url.username or url.password or url.query or url.fragment or not self.model:
                raise ValueError
        except ValueError:
            message = ("Local-only mode requires a loopback model endpoint" if self.local_only else
                       "Configure model and HTTPS or loopback base URL")
            raise ControlError(message) from None
        self.url = base + "/chat/completions"
        self.loopback_http = url.scheme == "http"
        try:
            self.timeout = int(os.environ.get("FAULTGRAFT_MODEL_TIMEOUT_SECONDS",
                                             "120" if self.loopback_http else "20"))
            if not 1 <= self.timeout <= 300:
                raise ValueError
        except ValueError:
            raise ControlError("Model socket timeout must be between 1 and 300 seconds") from None
        self.reasoning_effort = os.environ.get("FAULTGRAFT_MODEL_REASONING_EFFORT", "").strip()
        if self.reasoning_effort not in ("", "none"):
            raise ControlError("FAULTGRAFT_MODEL_REASONING_EFFORT must be empty or none")
        self.transport = transport or self._request

    def identity(self):
        identity = {"provider": self.name, "model": self.model, "endpoint_sha256": digest(self.url),
                    "socket_timeout_seconds": self.timeout, "local_only": self.local_only}
        if self.reasoning_effort:
            identity["reasoning_effort"] = self.reasoning_effort
        return identity

    def _request(self, payload):
        headers = {"Content-Type": "application/json"}
        if self.key:
            headers["Authorization"] = "Bearer " + self.key
        request = Request(self.url, data=json.dumps(payload).encode(), headers=headers)
        try:
            # HTTP loopback traffic must not pass through a configured external proxy.
            handlers = [NoRedirect()]
            if self.loopback_http or self.local_only:
                handlers.append(ProxyHandler({}))
            with build_opener(*handlers).open(request, timeout=self.timeout) as response:
                raw = response.read(262145)
            if len(raw) > 262144:
                raise ControlError("Model response exceeds limit")
            return strict_json(raw)
        except Exception:
            raise ControlError("Model request failed; no automatic retry") from None

    def propose(self, state, max_tokens):
        context = {"fixture": description(state["case"]), "baseline": state["baseline"],
                   "history": [{"action": x["proposal"]["action"], "parameters": x["proposal"]["parameters"],
                                "result": x.get("evidence", {}).get("result")} for x in state["candidates"]],
                   "approved_hints": state["memory_hints"]}
        payload = {"model": self.model, "max_tokens": max_tokens, "messages": [
            {"role": "system", "content": "Return one JSON object only: action, parameters, hypothesis, prediction. "
             "Use only listed actions. Do not output code. Consider failed experiments and avoid repeats. "
             "Hypothesis and prediction must be nonempty strings."},
            {"role": "user", "content": json.dumps(context)}]}
        if self.reasoning_effort:
            payload["reasoning_effort"] = self.reasoning_effort
        try:
            answer = self.transport(payload)
            tokens = answer["usage"]["total_tokens"]
            if type(tokens) is not int or tokens <= 0:
                raise ValueError
            # Preserve metering even if model content is not a valid JSON proposal.
            try:
                raw = strict_json(answer["choices"][0]["message"]["content"])
            except (ValueError, KeyError, TypeError, IndexError):
                raw = None
            return Response(raw, tokens)
        except ControlError:
            raise
        except Exception:
            raise ControlError("Invalid model response or missing usage; no trial admitted") from None

def provider_for(name):
    if name == "scripted":
        return Scripted()
    if name == "openai-compatible":
        return OpenAICompatible()
    raise ControlError("Unknown provider")
