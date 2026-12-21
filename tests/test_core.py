# SPDX-License-Identifier: Apache-2.0
import json
import os
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
from urllib.request import urlopen, Request
from urllib.error import HTTPError

from faultgraft.core.contracts import ControlError, Policy, Proposal, digest
from faultgraft.core.engine import begin, run
from faultgraft.core.fixtures import Fixture
from faultgraft.core.monitor import make_server
from faultgraft.core.providers import OpenAICompatible, Response, Scripted, proposal
from faultgraft.core.store import Store

class Fake:
    name = "fake-metered"
    metered = True
    def __init__(self, responses):
        self.responses = iter(responses)
    def propose(self, state, max_tokens):
        return next(self.responses)

GOOD = proposal("set_threshold_cents", {"cents": 5000}, "Normalize units", "Contract passes")
BAD = proposal("disable_discounts", {}, "Disable discounts", "Early discounts disappear")

class CoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = Store(Path(self.tmp.name) / "state.sqlite")
    def test_merge_and_async_through_same_engine(self):
        for case in ("merge", "async"):
            with self.subTest(case=case):
                s = begin(self.db, case, "scripted")
                self.assertEqual(s["status"], "awaiting_approval")
                self.assertEqual([x["status"] for x in s["candidates"]], ["rejected", "verified"])
                self.assertEqual(s["candidates"][1]["parent"], s["candidates"][0]["id"])
                self.assertEqual(s["counters"]["model_calls"], 0)
                self.assertTrue(s["verification"]["passed"])
                self.assertEqual(s["verification"]["result"]["passed"], 6)
                events = self.db.events(s["id"])
                self.assertEqual([x["seq"] for x in events], list(range(1, len(events)+1)))
                self.assertEqual(sum(x["kind"] == "trial.completed" for x in events), 2)
    def test_review_and_memory_approval(self):
        s = begin(self.db, "merge", "scripted")
        uid = s["id"]
        with self.assertRaises(ControlError): self.db.patch(uid)
        with self.assertRaises(ControlError): self.db.approve_memory(uid)
        self.assertEqual(self.db.memory(approved_only=True), [])
        self.db.approve(uid)
        self.assertEqual(digest(self.db.patch(uid)), s["verification"]["patch_sha256"])
        self.assertEqual(self.db.memory(approved_only=True), [])
        self.db.approve_memory(uid)
        follow = begin(self.db, "merge-followup", "scripted")
        self.assertEqual(follow["memory_hints"][0]["incident"], uid)
        self.assertEqual(follow["counters"]["trials"], 1)
        self.assertEqual(follow["candidates"][0]["proposal"]["parameters"], {"cents": 7500})
        self.assertTrue(follow["verification"]["passed"])
    def test_followup_without_approved_memory(self):
        begin(self.db, "merge", "scripted")
        s = begin(self.db, "merge-followup", "scripted")
        self.assertEqual(s["memory_hints"], [])
        self.assertEqual(s["counters"]["trials"], 2)
    def test_pause_resume_and_process_reopen(self):
        s = begin(self.db, "merge", "scripted", steps=1)
        self.assertEqual(s["status"], "paused")
        self.assertEqual(s["counters"]["trials"], 1)
        reopened = Store(self.db.path)
        final = run(reopened, s["id"])
        self.assertEqual(final["status"], "awaiting_approval")
        self.assertEqual(final["candidates"][0], s["candidates"][0])
        self.assertEqual(sum(x["kind"]=="trial.completed" for x in reopened.events(s["id"])), 2)
    def test_fenced_worker_and_expired_recovery(self):
        s = begin(self.db, "merge", "scripted", steps=1)
        uid = s["id"]
        stale, token = self.db.claim(uid)
        with self.assertRaises(ControlError): self.db.claim(uid)
        with self.db.tx() as db:
            db.execute("UPDATE incidents SET expires=? WHERE id=?", (time.time()-1, uid))
        final = run(self.db, uid)
        with self.assertRaises(ControlError): self.db.save(stale, token, "invalid")
        self.assertEqual(final["status"], "awaiting_approval")
        self.assertIn("worker.recovered", [e["kind"] for e in self.db.events(uid)])
        self.assertEqual(final["counters"]["trials"], 2)
    def test_interrupted_trial_replays_only_uncommitted_work(self):
        s = begin(self.db, "merge", "scripted", steps=1)
        uid = s["id"]
        persisted, token = self.db.claim(uid)
        p = Proposal.parse(GOOD, "merge")
        persisted["counters"]["proposals"] += 1
        persisted["counters"]["trials"] += 1
        persisted["candidates"].append({"id": "h2", "parent": "h1",
            "proposal": p.as_dict(), "fingerprint": p.fingerprint,
            "status": "trial_pending", "role": "merge-surgeon"})
        self.db.save(persisted, token, "trial.started", {"candidate": "h2"})
        with self.db.tx() as db:
            db.execute("UPDATE incidents SET expires=? WHERE id=?", (time.time()-1, uid))
        final = run(self.db, uid)
        self.assertEqual(final["status"], "awaiting_approval")
        self.assertEqual(final["counters"]["trials"], 3)
        self.assertEqual(final["candidates"][0], s["candidates"][0])
        self.assertEqual(sum(e["kind"]=="trial.completed" for e in self.db.events(uid)), 2)

    def test_interrupted_model_request_fails_closed(self):
        s = begin(self.db, "merge", Fake([Response(BAD, 100)]), steps=1)
        uid = s["id"]
        persisted, token = self.db.claim(uid)
        persisted["model_request_pending"] = True
        persisted["counters"]["model_calls"] += 1
        self.db.save(persisted, token, "architect.requested")
        with self.db.tx() as db:
            db.execute("UPDATE incidents SET expires=? WHERE id=?", (time.time()-1, uid))
        final = run(self.db, uid, Fake([]))
        self.assertEqual(final["status"], "failed")
        self.assertEqual(final["counters"]["trials"], 1)
        self.assertIn("usage unknown", final["reason"])

    def test_age_budget_after_pause(self):
        s = begin(self.db, "merge", "scripted", steps=1)
        uid = s["id"]
        persisted, token = self.db.claim(uid)
        persisted["created_at"] -= 10000
        persisted["status"] = "paused"
        self.db.save(persisted, token, "test.aged")
        final = run(self.db, uid)
        self.assertEqual(final["status"], "unresolved")
        self.assertIn("age limit", final["reason"])

    def test_abort_paused(self):
        s = begin(self.db, "async", "scripted", steps=1)
        self.db.abort(s["id"])
        self.assertEqual(self.db.get(s["id"])["status"], "aborted")
        with self.assertRaises(ControlError): run(self.db, s["id"])
        with self.assertRaises(ControlError): self.db.approve(s["id"])
    def test_abort_requested_active_worker(self):
        s = begin(self.db, "merge", "scripted", steps=1)
        state, token = self.db.claim(s["id"])
        self.db.abort(s["id"])
        self.assertTrue(self.db.stopped(s["id"], token))
        state["status"] = "awaiting_approval"
        self.db.save(state, token, "late_completion")
        self.assertEqual(self.db.get(s["id"])["status"], "aborted")
    def test_duplicate_invalid_and_budget(self):
        fake = Fake([Response(BAD, 10), Response(BAD, 10), Response({"action": "shell"}, 10)])
        s = begin(self.db, "merge", fake, Policy(max_proposals=3))
        self.assertEqual(s["status"], "unresolved")
        self.assertEqual(s["counters"]["trials"], 1)
        self.assertEqual(s["counters"]["model_calls"], 3)
        kinds = [e["kind"] for e in self.db.events(s["id"])]
        self.assertIn("policy.duplicate_rejected", kinds)
        self.assertIn("policy.proposal_rejected", kinds)
    def test_model_usage_exceeds_budget_no_trial(self):
        s = begin(self.db, "merge", Fake([Response(GOOD, 501)]),
                  Policy(max_reported_tokens=500, completion_tokens=100))
        self.assertEqual(s["status"], "unresolved")
        self.assertEqual(s["counters"]["trials"], 0)
        self.assertEqual(s["counters"]["reported_tokens"], 501)
    def test_missing_usage_no_trial(self):
        s = begin(self.db, "merge", Fake([Response(GOOD, 0)]))
        self.assertEqual(s["status"], "failed")
        self.assertEqual(s["counters"]["trials"], 0)
    def test_max_trial_budget(self):
        s = begin(self.db, "async", "scripted", Policy(max_trials=1))
        self.assertEqual(s["status"], "unresolved")
        self.assertEqual(s["counters"]["trials"], 1)
    def test_model_call_budget(self):
        s = begin(self.db, "merge", Fake([Response(BAD, 55)]), Policy(max_model_calls=1))
        self.assertEqual(s["status"], "unresolved")
        self.assertEqual(s["counters"]["model_calls"], 1)
        self.assertEqual(s["counters"]["trials"], 1)
    def test_tampered_patch_cannot_verify(self):
        with Fixture("merge") as f:
            p = Proposal.parse(GOOD, "merge")
            evidence = f.trial(p)
            evidence["patch"] += "malicious"
            evidence["patch_sha256"] = digest(evidence["patch"])
            with self.assertRaises(ControlError): f.verify(p, evidence)
    def test_failed_fresh_check_not_approved(self):
        with Fixture("merge") as f:
            p = Proposal.parse(BAD, "merge")
            proof = f.verify(p, f.trial(p))
            self.assertFalse(proof["passed"])
    def test_strict_schema(self):
        for invalid in [dict(GOOD, extra="shell"), dict(GOOD, parameters={"cents": True}),
                        dict(GOOD, parameters={"cents": "5000"}), dict(GOOD, action="exec"),
                        dict(GOOD, hypothesis=""), dict(GOOD, parameters={"cents":5000,"file":"other.py"})]:
            with self.subTest(invalid=invalid), self.assertRaises(ControlError):
                Proposal.parse(invalid, "merge")
    def test_readonly_monitor(self):
        s = begin(self.db, "async", "scripted", steps=1)
        server = make_server(self.db, 0)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        base = f"http://127.0.0.1:{server.server_port}"
        self.assertIn(b"Incident monitor", urlopen(base).read())
        self.assertEqual(json.load(urlopen(base+"/api/incidents"))[0]["id"], s["id"])
        self.assertEqual(json.load(urlopen(base+"/api/incidents/"+s["id"]))["status"],"paused")
        self.assertGreater(len(json.load(urlopen(base+"/api/incidents/"+s["id"]+"/events"))), 3)
        for req, code in [(Request(base+"/api/incidents",method="POST"),501),
                          (Request(base,headers={"Host":"evil.example"}),403)]:
            with self.assertRaises(HTTPError) as err: urlopen(req)
            self.assertEqual(err.exception.code,code)
    def test_model_transport_contract(self):
        with patch.dict(os.environ, {"FAULTGRAFT_MODEL_BASE_URL":"http://127.0.0.1:8000/v1",
                                     "FAULTGRAFT_MODEL":"test", "FAULTGRAFT_API_KEY":"unused"}):
            def transport(payload):
                self.assertEqual(payload["model"],"test")
                self.assertNotIn("unused", json.dumps(payload))
                self.assertEqual(payload["max_tokens"], 500)
                return {"choices":[{"message":{"content": json.dumps(GOOD)}}],"usage":{"total_tokens":123}}
            s = begin(self.db, "merge", OpenAICompatible(transport))
            self.assertEqual(s["status"],"awaiting_approval")
            self.assertEqual(s["counters"]["reported_tokens"],123)
    def test_model_missing_usage_fails_closed(self):
        with patch.dict(os.environ, {"FAULTGRAFT_MODEL_BASE_URL":"https://model.example/v1","FAULTGRAFT_MODEL":"test"}):
            s = begin(self.db, "merge", OpenAICompatible(lambda _: {"choices":[{"message":{"content":json.dumps(GOOD)}}]}))
            self.assertEqual(s["status"],"failed")
            self.assertEqual(s["counters"]["trials"],0)

if __name__ == "__main__":
    unittest.main()
