# ADR 0004 — SQLite for a private control plane

Status: implemented (local vertical slice).

Use SQLite WAL, atomic snapshot/event writes and renewable fencing leases rather than introducing a distributed scheduler. Incidents recover from committed checkpoints. Interrupted trials may repeat; interrupted uncertain-usage model calls fail closed. One active worker per incident; no distributed job delivery guarantee. See implementation and recovery tests.
