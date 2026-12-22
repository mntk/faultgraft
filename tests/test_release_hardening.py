# SPDX-License-Identifier: Apache-2.0
"""Adversarial release checks; the HTTP server is a local stub, not an LLM."""
from contextlib import contextmanager, redirect_stdout, redirect_stderr
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import threading
import unittest
from unittest.mock import MagicMock, Mock, patch
from urllib.request import ProxyHandler

from faultgraft.async_cancel import _evaluate
from faultgraft.core.cli import main
from faultgraft.core.contracts import ControlError, LeaseLost, Policy, Proposal
from faultgraft.core.engine import begin, run
from faultgraft.core.fixtures import Fixture
from faultgraft.core.providers import OpenAICompatible, Response, proposal, strict_json
from faultgraft.core.store import Store
from faultgraft.gitops import ExperimentError, Runner

GOOD = proposal("set_threshold_cents", {"cents": 5000}, "Normalize units", "Contract passes")
BAD = proposal("disable_discounts", {}, "Disable discounts", "Early discounts disappear")
DUMMY_KEY = "local-http-test-not-a-real-key"


def answer(content=None, *, tokens=123):
    return json.dumps({"choices": [{"message": {"content": content or json.dumps(GOOD)}}],
                       "usage": {"total_tokens": tokens}}).encode()


@contextmanager
def local_endpoint(body, *, redirect=False):
    """Use a real loopback socket with a deterministic HTTP response."""
    hits = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            payload = self.rfile.read(int(self.headers["Content-Length"]))
            hits.append((self.path, self.headers.get("Authorization"), json.loads(payload)))
            if redirect:
                self.send_response(307)
                self.send_header("Location", "/elsewhere")
                self.end_headers()
                return
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        env = {
            "FAULTGRAFT_MODEL_BASE_URL": f"http://127.0.0.1:{server.server_port}/v1",
            "FAULTGRAFT_MODEL": "local-test-stub", "FAULTGRAFT_API_KEY": DUMMY_KEY,
            "FAULTGRAFT_LOCAL_ONLY": "1", "FAULTGRAFT_MODEL_REASONING_EFFORT": "",
            "http_proxy": "http://127.0.0.1:1", "HTTP_PROXY": "http://127.0.0.1:1",
            "NO_PROXY": "", "no_proxy": "", "FAULTGRAFT_MODEL_TIMEOUT_SECONDS": "120",
        }
        try:
            with patch.dict(os.environ, env):
                yield hits
        finally:
            server.shutdown()
            thread.join(timeout=3)


class ReleaseHardening(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.db = Store(self.root / "state.sqlite")

    def test_sanitized_local_validation_aggregate(self):
        from evals.run_local import summary, passed
        with local_endpoint(answer()):
            state = begin(self.db, "merge", "openai-compatible")
        record = summary(state, self.db.events(state["id"]), 0.1)
        self.assertTrue(passed(record))
        self.assertEqual(record["checks_passed"], 6)
        self.assertNotIn(DUMMY_KEY, json.dumps(record))
        self.assertNotIn("endpoint_sha256", record)
        self.assertNotIn("id", record)
        with local_endpoint(answer(content="not JSON")):
            state = begin(self.db, "merge", "openai-compatible", Policy(max_model_calls=1))
        failed = summary(state, self.db.events(state["id"]), 0.1)
        self.assertFalse(passed(failed))
        self.assertEqual(failed["policy_rejected_proposals"], 1)
        self.assertEqual(failed["trial_dispatches"], 0)

    def test_text_validation_uses_raw_length_and_valid_unicode(self):
        for bad in [dict(GOOD, hypothesis=" " * 1200 + "a"),
                    dict(GOOD, prediction="\ud800"),
                    dict(GOOD, hypothesis="   ")]:
            with self.subTest(bad=repr(bad)[:70]), self.assertRaises(ControlError):
                Proposal.parse(bad, "merge")
        self.assertEqual(Proposal.parse(dict(GOOD, hypothesis="Valid €"), "merge").hypothesis, "Valid €")
        with self.assertRaises(ControlError):
            Proposal.parse(GOOD, "unsupported")

    def test_strict_json_rejects_duplicate_fields_and_nonfinite_constants(self):
        for bad in ['{"action":"disable_discounts","action":"set_threshold_cents"}',
                    '{"parameters":{"cents":1,"cents":2}}', '{"value":NaN}']:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                strict_json(bad)

    def test_real_loopback_http_path_and_key_exclusion(self):
        with local_endpoint(answer()) as hits:
            s = begin(self.db, "merge", "openai-compatible")
        self.assertEqual(s["status"], "awaiting_approval")
        self.assertEqual(s["counters"]["model_calls"], 1)
        self.assertEqual(s["counters"]["reported_tokens"], 123)
        self.assertEqual(len(hits), 1)
        path, authorization, payload = hits[0]
        self.assertEqual(path, "/v1/chat/completions")
        self.assertEqual(authorization, "Bearer " + DUMMY_KEY)
        self.assertEqual(payload["model"], "local-test-stub")
        self.assertNotIn("reasoning_effort", payload)
        self.assertNotIn("reasoning_effort", s["provider"])
        self.assertNotIn(DUMMY_KEY, json.dumps(payload))
        self.assertNotIn(DUMMY_KEY, json.dumps(s))
        self.assertNotIn(DUMMY_KEY, json.dumps(self.db.events(s["id"])))
        with patch.dict(os.environ, {"FAULTGRAFT_API_KEY": DUMMY_KEY}):
            self.assertNotIn("FAULTGRAFT_API_KEY", Runner(self.root / "hooks").env)

    def test_opt_in_reasoning_effort_reaches_local_endpoint_and_summary(self):
        from evals.run_local import summary
        with local_endpoint(answer()) as hits:
            with patch.dict(os.environ, {"FAULTGRAFT_MODEL_REASONING_EFFORT": "none"}):
                s = begin(self.db, "merge", "openai-compatible")
        self.assertEqual(s["status"], "awaiting_approval")
        self.assertEqual(hits[0][2]["reasoning_effort"], "none")
        self.assertEqual(s["provider"]["reasoning_effort"], "none")
        self.assertEqual(summary(s, self.db.events(s["id"]), 0.1)["reasoning_effort"], "none")

    def test_invalid_reasoning_effort_fails_before_dispatch(self):
        with local_endpoint(answer()) as hits:
            with patch.dict(os.environ, {"FAULTGRAFT_MODEL_REASONING_EFFORT": "invalid"}):
                with self.assertRaisesRegex(ControlError, "must be empty or none"):
                    OpenAICompatible()
        self.assertEqual(hits, [])

    def test_timeout_configuration_is_bounded_and_part_of_provider_identity(self):
        env = {"FAULTGRAFT_MODEL_BASE_URL":"http://127.0.0.1:11434/v1",
               "FAULTGRAFT_MODEL":"local-test", "FAULTGRAFT_MODEL_TIMEOUT_SECONDS":"180",
               "FAULTGRAFT_LOCAL_ONLY":"1"}
        with patch.dict(os.environ, env):
            self.assertEqual(OpenAICompatible().identity()["socket_timeout_seconds"], 180)
            self.assertTrue(OpenAICompatible().identity()["local_only"])
            with patch.dict(os.environ, {"FAULTGRAFT_MODEL_TIMEOUT_SECONDS":"301"}):
                with self.assertRaises(ControlError):
                    OpenAICompatible()

    def test_local_only_rejects_remote_endpoint_before_dispatch(self):
        env = {"FAULTGRAFT_MODEL_BASE_URL":"https://model.example/v1",
               "FAULTGRAFT_MODEL":"local-test", "FAULTGRAFT_LOCAL_ONLY":"1"}
        with patch.dict(os.environ, env):
            with self.assertRaisesRegex(ControlError, "loopback"):
                OpenAICompatible()

    def test_local_only_setting_rejects_ambiguous_values(self):
        env = {"FAULTGRAFT_MODEL_BASE_URL":"http://127.0.0.1:1234/v1",
               "FAULTGRAFT_MODEL":"local-test", "FAULTGRAFT_LOCAL_ONLY":"yes"}
        with patch.dict(os.environ, env):
            with self.assertRaisesRegex(ControlError, "must be 0 or 1"):
                OpenAICompatible()

    def test_local_only_https_loopback_bypasses_configured_proxy(self):
        env = {"FAULTGRAFT_MODEL_BASE_URL":"https://127.0.0.1:1234/v1",
               "FAULTGRAFT_MODEL":"local-test", "FAULTGRAFT_LOCAL_ONLY":"1",
               "HTTPS_PROXY":"http://proxy.example:8080"}
        with patch.dict(os.environ, env):
            provider = OpenAICompatible()
        opener = MagicMock()
        response = MagicMock()
        response.__enter__.return_value = response
        response.read.return_value = b"{}"
        opener.open.return_value = response
        with patch("faultgraft.core.providers.build_opener", return_value=opener) as build:
            self.assertEqual(provider._request({}), {})
        self.assertTrue(any(isinstance(handler, ProxyHandler) and handler.proxies == {}
                            for handler in build.call_args.args))

    def test_http_redirect_is_not_followed(self):
        with local_endpoint(b"", redirect=True) as hits:
            s = begin(self.db, "merge", "openai-compatible")
        self.assertEqual(len(hits), 1)
        self.assertEqual(s["status"], "failed")
        self.assertEqual(s["counters"]["model_calls"], 1)
        self.assertEqual(s["counters"]["trials"], 0)

    def test_invalid_inner_json_records_usage_and_rejects_candidate(self):
        duplicate = '{"action":"disable_discounts","action":"set_threshold_cents","parameters":{"cents":5000},"hypothesis":"a","prediction":"b"}'
        with local_endpoint(answer(duplicate)) as hits:
            s = begin(self.db, "merge", "openai-compatible", Policy(max_proposals=1))
        self.assertEqual(len(hits), 1)
        self.assertEqual(s["status"], "unresolved")
        self.assertEqual(s["counters"]["reported_tokens"], 123)
        self.assertEqual(s["counters"]["trials"], 0)
        self.assertIn("policy.proposal_rejected", [e["kind"] for e in self.db.events(s["id"])])

    def test_http_missing_usage_fails_closed(self):
        data = json.dumps({"choices": [{"message": {"content": json.dumps(GOOD)}}]}).encode()
        with local_endpoint(data) as hits:
            s = begin(self.db, "merge", "openai-compatible")
        self.assertEqual(len(hits), 1)
        self.assertEqual(s["status"], "failed")
        self.assertEqual(s["counters"]["trials"], 0)
        self.assertTrue(s["model_request_pending"])

    def test_http_oversize_response_fails_closed(self):
        with local_endpoint(b" " * 262146) as hits:
            s = begin(self.db, "merge", "openai-compatible")
        self.assertEqual(len(hits), 1)
        self.assertEqual(s["status"], "failed")
        self.assertEqual(s["counters"]["trials"], 0)

    def test_separate_clean_clone_for_every_verifier_attempt(self):
        with Fixture("merge") as fixture:
            bad = Proposal.parse(BAD, "merge")
            good = Proposal.parse(GOOD, "merge")
            self.assertFalse(fixture.verify(bad, fixture.trial(bad))["passed"])
            self.assertTrue(fixture.verify(good, fixture.trial(good))["passed"])
            self.assertFalse(list(fixture.root.glob("verify-*")))

    def test_oracle_rejects_malformed_or_wrong_named_checks(self):
        for invalid in ["not-json", "[]", json.dumps({str(i): True for i in range(6)})]:
            runner = Mock()
            runner.python.return_value = invalid
            with self.subTest(invalid=invalid), self.assertRaises(ExperimentError):
                _evaluate(runner, self.root)

    def test_unexpected_error_is_terminal_and_sanitized(self):
        class BrokenProvider:
            name = "broken-test"
            metered = True
            def propose(self, state, max_tokens):
                raise RuntimeError(DUMMY_KEY)
        s = begin(self.db, "merge", BrokenProvider())
        self.assertEqual(s["status"], "failed")
        self.assertEqual(s["counters"]["trials"], 0)
        self.assertNotIn(DUMMY_KEY, json.dumps(self.db.events(s["id"])))
        self.assertIn("RuntimeError", s["reason"])
        with self.assertRaises(ControlError):
            self.db.claim(s["id"])

    def test_pause_reason_does_not_leak_into_success_and_abort_reason_is_current(self):
        s = begin(self.db, "merge", "scripted", steps=1)
        self.assertEqual(s["status"], "paused")
        self.assertIn("reason", s)
        resumed = run(self.db, s["id"])
        self.assertEqual(resumed["status"], "awaiting_approval")
        self.assertNotIn("reason", resumed)
        paused = begin(self.db, "async", "scripted", steps=1)
        self.db.abort(paused["id"])
        self.assertEqual(self.db.get(paused["id"])["reason"], "Human requested abort")

    def test_read_only_transaction_observes_committed_snapshot_during_writer(self):
        s = begin(self.db, "merge", "scripted", steps=1)
        with self.db.tx() as writer:
            writer.execute("UPDATE incidents SET stop=1 WHERE id=?", (s["id"],))
            self.assertEqual(self.db.get(s["id"])["status"], "paused")
        with self.db.tx(write=False) as reader:
            with self.assertRaises(sqlite3.OperationalError):
                reader.execute("UPDATE incidents SET stop=0 WHERE id=?", (s["id"],))

    def test_lease_failure_does_not_publish_terminal_event(self):
        s = begin(self.db, "merge", "scripted", steps=1)
        with patch.object(self.db, "stopped", side_effect=LeaseLost("Worker lease lost")):
            with self.assertRaises(LeaseLost):
                run(self.db, s["id"])
        self.assertEqual(self.db.get(s["id"])["status"], "running")
        self.assertNotIn("incident.failed", [e["kind"] for e in self.db.events(s["id"])])

    def test_cli_export_requires_approval_and_never_overwrites(self):
        s = begin(self.db, "merge", "scripted")
        path = self.root / "review.patch"
        args = ["--db", str(self.db.path), "export", s["id"], "--output", str(path)]
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            self.assertEqual(main(args), 2)
            self.assertFalse(path.exists())
            self.db.approve(s["id"])
            self.assertEqual(main(args), 0)
            original = path.read_bytes()
            self.assertIn(b"VIP_THRESHOLD_CENTS", original)
            self.assertEqual(main(args), 2)
            self.assertEqual(path.read_bytes(), original)


if __name__ == "__main__":
    unittest.main()
