# SPDX-License-Identifier: Apache-2.0
"""Transactional SQLite snapshots + ordered audit events and fenced worker lease."""
from contextlib import contextmanager
import json
from pathlib import Path
import sqlite3
import time
import uuid
from .contracts import ControlError, LeaseLost, canonical, digest

LEASE_SECONDS = 600
TERMINAL = {"approved", "failed", "unresolved", "aborted"}

class Store:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.tx(initialize=True) as db:
            db.execute("CREATE TABLE IF NOT EXISTS incidents (id TEXT PRIMARY KEY, snapshot TEXT NOT NULL, lease TEXT, expires REAL, stop INTEGER NOT NULL DEFAULT 0)")
            db.execute("CREATE TABLE IF NOT EXISTS events (incident TEXT NOT NULL REFERENCES incidents(id), seq INTEGER NOT NULL, kind TEXT NOT NULL, time REAL NOT NULL, payload TEXT NOT NULL, PRIMARY KEY (incident,seq))")
            db.execute("CREATE TABLE IF NOT EXISTS episodes (incident TEXT PRIMARY KEY REFERENCES incidents(id), family TEXT NOT NULL, approved INTEGER NOT NULL, content TEXT NOT NULL)")

    @contextmanager
    def tx(self, *, write=True, initialize=False):
        db = sqlite3.connect(self.path, timeout=10)
        try:
            db.execute("PRAGMA foreign_keys=ON")
            if initialize:
                db.execute("PRAGMA journal_mode=WAL")
            if not write:
                db.execute("PRAGMA query_only=ON")
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    @staticmethod
    def _row(db, uid):
        row = db.execute("SELECT snapshot,lease,expires,stop FROM incidents WHERE id=?", (uid,)).fetchone()
        if row is None:
            raise ControlError("Incident not found")
        return json.loads(row[0]), row[1], row[2], bool(row[3])

    @staticmethod
    def _event(db, uid, kind, payload):
        seq = db.execute("SELECT COALESCE(MAX(seq),0)+1 FROM events WHERE incident=?", (uid,)).fetchone()[0]
        db.execute("INSERT INTO events VALUES(?,?,?,?,?)", (uid, seq, kind, time.time(), canonical(payload)))

    @staticmethod
    def _save(db, state):
        db.execute("UPDATE incidents SET snapshot=? WHERE id=?", (canonical(state), state["id"]))

    def create(self, state):
        with self.tx() as db:
            db.execute("INSERT INTO incidents(id,snapshot) VALUES(?,?)", (state["id"], canonical(state)))
            self._event(db, state["id"], "incident.created", {"case": state["case"], "provider": state["provider"], "policy": state["policy"]})

    def get(self, uid):
        with self.tx(write=False) as db:
            return self._row(db, uid)[0]

    def list(self):
        with self.tx(write=False) as db:
            return [json.loads(row[0]) for row in db.execute("SELECT snapshot FROM incidents ORDER BY rowid DESC")]

    def events(self, uid):
        with self.tx(write=False) as db:
            self._row(db, uid)
            return [{"seq": seq, "kind": kind, "time": timestamp, "data": json.loads(payload)}
                    for seq, kind, timestamp, payload in db.execute("SELECT seq,kind,time,payload FROM events WHERE incident=? ORDER BY seq", (uid,))]

    def claim(self, uid):
        with self.tx() as db:
            state, lease, expires, stop = self._row(db, uid)
            if state["status"] not in {"queued", "paused", "running"}:
                raise ControlError("Incident cannot be resumed from its current status")
            if lease and expires > time.time():
                raise ControlError("Incident already has an active worker")
            token = uuid.uuid4().hex
            state["status"] = "running"
            state.pop("reason", None)
            self._save(db, state)
            db.execute("UPDATE incidents SET lease=?, expires=? WHERE id=?", (token, time.time()+LEASE_SECONDS, uid))
            self._event(db, uid, "worker.recovered" if lease else "worker.claimed", {})
            return state, token

    def _fence(self, db, uid, token):
        row = self._row(db, uid)
        if row[1] != token or not row[2] or row[2] <= time.time():
            raise LeaseLost("Worker lease lost")
        return row

    def stopped(self, uid, token):
        with self.tx(write=False) as db:
            return self._fence(db, uid, token)[3]

    def save(self, state, token, kind, payload=None, episode=None):
        uid = state["id"]
        with self.tx() as db:
            row = self._fence(db, uid, token)
            if row[3] and state["status"] != "running":
                state["status"], state["reason"] = "aborted", "Human requested abort"
                kind, payload, episode = "incident.aborted", {"reason": state["reason"]}, None
            self._save(db, state)
            self._event(db, uid, kind, payload or {})
            if episode is not None:
                db.execute("INSERT INTO episodes VALUES(?,?,0,?)", (uid, episode["family"], canonical(episode)))
            if state["status"] == "running":
                db.execute("UPDATE incidents SET expires=? WHERE id=?", (time.time()+LEASE_SECONDS, uid))
            else:
                db.execute("UPDATE incidents SET lease=NULL,expires=NULL,stop=0 WHERE id=?", (uid,))

    def abort(self, uid):
        with self.tx() as db:
            state, lease, expires, _ = self._row(db, uid)
            if state["status"] in TERMINAL:
                raise ControlError("Incident is already terminal")
            if lease and expires > time.time():
                db.execute("UPDATE incidents SET stop=1 WHERE id=?", (uid,))
                self._event(db, uid, "human.abort_requested", {})
            else:
                state["status"], state["reason"] = "aborted", "Human requested abort"
                self._save(db, state)
                db.execute("UPDATE incidents SET lease=NULL,expires=NULL,stop=0 WHERE id=?", (uid,))
                self._event(db, uid, "human.aborted", {})

    def approve(self, uid):
        with self.tx() as db:
            state, _, _, _ = self._row(db, uid)
            if state["status"] != "awaiting_approval" or not state.get("verification", {}).get("passed"):
                raise ControlError("Patch requires successful independent verification")
            state["status"] = "approved"
            self._save(db, state)
            self._event(db, uid, "human.patch_approved", {"patch_sha256": state["verification"]["patch_sha256"]})

    def patch(self, uid):
        state = self.get(uid)
        if state["status"] != "approved":
            raise ControlError("Patch export requires explicit human approval")
        winner = next(c for c in state["candidates"] if c["id"] == state["winner"])
        value = winner["evidence"]["patch"]
        if digest(value) != state["verification"]["patch_sha256"]:
            raise ControlError("Patch does not match verification digest")
        return value

    def approve_memory(self, uid):
        with self.tx() as db:
            state, _, _, _ = self._row(db, uid)
            if state["status"] != "approved":
                raise ControlError("Approve the verified patch before its memory")
            result = db.execute("UPDATE episodes SET approved=1 WHERE incident=? AND approved=0", (uid,))
            if result.rowcount != 1:
                raise ControlError("No pending episode")
            self._event(db, uid, "human.memory_approved", {})

    def memory(self, family=None, approved_only=False):
        with self.tx(write=False) as db:
            clauses, values = [], []
            if family is not None:
                clauses.append("family=?")
                values.append(family)
            if approved_only:
                clauses.append("approved=1")
            query = "SELECT content,approved FROM episodes" + (" WHERE " + " AND ".join(clauses) if clauses else "") + " ORDER BY rowid DESC"
            return [dict(json.loads(content), approved=bool(approved)) for content, approved in db.execute(query, values)]
