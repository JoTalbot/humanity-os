#!/usr/bin/env python3
"""Research-only SQLite outbox delivery-semantics probe.

Synthetic local SQLite model only. It performs no network I/O, schedules no
background work, and does not modify HUMANITY OS runtime code.
"""
from __future__ import annotations

import json
import sqlite3
import tempfile
import threading
import uuid
from pathlib import Path

SCHEMA = """
CREATE TABLE business_changes(id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL, value TEXT NOT NULL);
CREATE TABLE outbox(
 id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL, aggregate_id TEXT NOT NULL,
 dedupe_key TEXT NOT NULL, payload TEXT NOT NULL,
 status TEXT NOT NULL CHECK(status IN ('pending','leased','delivered','dead')),
 attempts INTEGER NOT NULL DEFAULT 0, available_at INTEGER NOT NULL,
 lease_owner TEXT, lease_token TEXT, lease_expires_at INTEGER,
 created_at INTEGER NOT NULL, delivered_at INTEGER, last_error TEXT,
 UNIQUE(workspace_id,dedupe_key)
);
CREATE INDEX outbox_ready ON outbox(status,available_at,created_at,id);
"""
SINK_SCHEMA = """
CREATE TABLE received(event_id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL);
CREATE TABLE non_idempotent(event_id TEXT NOT NULL);
"""

def db(path: Path):
    conn = sqlite3.connect(path, timeout=10, isolation_level=None)
    conn.row_factory = sqlite3.Row
    return conn

def initialize(source: Path, sink: Path):
    with db(source) as c: c.executescript(SCHEMA)
    with db(sink) as c: c.executescript(SINK_SCHEMA)

def enqueue(source: Path, event_id: str, workspace: str, dedupe: str, now: int) -> bool:
    """Domain mutation and delivery intent commit in one write transaction."""
    with db(source) as c:
        c.execute("BEGIN IMMEDIATE")
        try:
            c.execute("INSERT INTO business_changes VALUES(?,?,?)", (event_id, workspace, "changed"))
            c.execute("""INSERT INTO outbox(
                id,workspace_id,aggregate_id,dedupe_key,payload,status,available_at,created_at
                ) VALUES(?,?,?,?,?,'pending',?,?)""",
                (event_id, workspace, "aggregate-1", dedupe,
                 json.dumps({"kind":"changed"}), now, now))
            c.commit()
            return True
        except sqlite3.IntegrityError:
            c.rollback()
            return False

def claim(source: Path, worker: str, now: int, lease: int = 10, max_attempts: int = 2):
    """Atomically dead-letter exhausted expired leases, then claim one eligible row."""
    token = str(uuid.uuid4())
    with db(source) as c:
        c.execute("BEGIN IMMEDIATE")
        # A worker can crash after claiming and never call retry(). Without this
        # sweep, expired leases can be reclaimed forever despite a retry budget.
        c.execute("""UPDATE outbox SET status='dead',last_error='lease expired after retry budget',
            lease_owner=NULL,lease_token=NULL,lease_expires_at=NULL
            WHERE attempts>=? AND (
                (status='pending') OR (status='leased' AND lease_expires_at<=?)
            )""", (max_attempts,now))
        row = c.execute("""SELECT id FROM outbox
            WHERE (status='pending' AND available_at<=? AND attempts<?)
               OR (status='leased' AND lease_expires_at<=? AND attempts<?)
            ORDER BY available_at,created_at,id LIMIT 1""", (now,max_attempts,now,max_attempts)).fetchone()
        if row is None:
            c.commit()
            return None
        changed = c.execute("""UPDATE outbox SET status='leased', attempts=attempts+1,
            lease_owner=?,lease_token=?,lease_expires_at=?
            WHERE id=? AND ((status='pending' AND available_at<=?)
               OR (status='leased' AND lease_expires_at<=?))""",
            (worker,token,now+lease,row["id"],now,now)).rowcount
        if changed != 1:
            c.rollback()
            return None
        result = dict(c.execute("SELECT * FROM outbox WHERE id=?", (row["id"],)).fetchone())
        c.commit()
        return result

def receiver_apply(sink: Path, item: dict) -> bool:
    """Receiver-side durable dedupe by immutable event ID."""
    with db(sink) as c:
        c.execute("BEGIN IMMEDIATE")
        inserted = c.execute("INSERT OR IGNORE INTO received VALUES(?,?)",
                             (item["id"],item["workspace_id"])).rowcount == 1
        c.commit()
        return inserted

def acknowledge(source: Path, item: dict, worker: str, now: int) -> bool:
    with db(source) as c:
        c.execute("BEGIN IMMEDIATE")
        changed = c.execute("""UPDATE outbox SET status='delivered',delivered_at=?,
            lease_owner=NULL,lease_token=NULL,lease_expires_at=NULL
            WHERE id=? AND status='leased' AND lease_owner=? AND lease_token=?
              AND lease_expires_at>?""",
            (now,item["id"],worker,item["lease_token"],now)).rowcount
        c.commit()
        return changed == 1

def retry(source: Path, item: dict, worker: str, now: int, error: str, max_attempts: int=2):
    terminal = item["attempts"] >= max_attempts
    delay = min(300, 2 ** max(0,item["attempts"]-1))
    with db(source) as c:
        c.execute("BEGIN IMMEDIATE")
        changed = c.execute("""UPDATE outbox SET status=?,available_at=?,last_error=?,
            lease_owner=NULL,lease_token=NULL,lease_expires_at=NULL
            WHERE id=? AND status='leased' AND lease_owner=? AND lease_token=?
              AND lease_expires_at>?""",
            ("dead" if terminal else "pending",now if terminal else now+delay,error[:200],
             item["id"],worker,item["lease_token"],now)).rowcount
        c.commit()
        return ("dead" if terminal else "pending") if changed == 1 else "lease-lost"

def run_probe() -> dict:
    with tempfile.TemporaryDirectory(prefix="humanity-outbox-") as tmp:
        root=Path(tmp); source=root/"source.sqlite"; sink=root/"sink.sqlite"
        initialize(source,sink)
        assert enqueue(source,"evt-a","ws-a","op-1",100)
        assert not enqueue(source,"evt-duplicate","ws-a","op-1",100)
        with db(source) as c:
            assert c.execute("SELECT count(*) FROM business_changes WHERE id='evt-duplicate'").fetchone()[0] == 0
        assert enqueue(source,"evt-b","ws-b","op-1",100)

        barrier=threading.Barrier(3); claims=[]; lock=threading.Lock()
        def contender(name):
            barrier.wait()
            result=claim(source,name,101)
            with lock: claims.append(result)
        workers=[threading.Thread(target=contender,args=(f"worker-{i}",)) for i in range(2)]
        for t in workers: t.start()
        barrier.wait()
        for t in workers: t.join()
        winners=[x for x in claims if x]
        assert len(winners)==2 and len({x["id"] for x in winners})==2
        item=next(x for x in winners if x["id"]=="evt-a")
        other=next(x for x in winners if x["id"]=="evt-b")

        # Simulate crash after receiver commit but before sender acknowledgement.
        assert receiver_apply(sink,item)
        with db(sink) as c: c.execute("INSERT INTO non_idempotent VALUES(?)",(item["id"],))
        reclaimed=claim(source,"recovery-worker",112)
        assert reclaimed and reclaimed["id"]=="evt-a"
        assert not receiver_apply(sink,reclaimed)
        with db(sink) as c: c.execute("INSERT INTO non_idempotent VALUES(?)",(item["id"],))
        assert acknowledge(source,reclaimed,"recovery-worker",113)

        # Expired/reassigned worker token cannot acknowledge.
        replacement=claim(source,"replacement-worker",112)
        assert replacement and replacement["id"]=="evt-b"
        assert not acknowledge(source,other,other["lease_owner"],113)
        assert acknowledge(source,replacement,"replacement-worker",114)

        # Retry is delayed and bounded; terminal attempt moves to dead-letter.
        assert enqueue(source,"evt-c","ws-a","op-2",200)
        first=claim(source,"retry-worker",200)
        assert first and retry(source,first,"retry-worker",201,"temporary")=="pending"
        assert claim(source,"retry-worker",201) is None
        second=claim(source,"retry-worker",202)
        assert second and retry(source,second,"retry-worker",203,"permanent")=="dead"

        # Repeated worker crashes must consume the lease-attempt budget too.
        assert enqueue(source,"evt-d","ws-a","op-3",300)
        crashed_once=claim(source,"crash-worker-1",300,lease=10,max_attempts=2)
        assert crashed_once and crashed_once["attempts"] == 1
        crashed_twice=claim(source,"crash-worker-2",310,lease=10,max_attempts=2)
        assert crashed_twice and crashed_twice["attempts"] == 2
        # No retry() call occurs: the next poll must dead-letter the expired lease.
        assert claim(source,"reaper",320,lease=10,max_attempts=2) is None
        with db(source) as c:
            crash_state=c.execute("SELECT status,last_error FROM outbox WHERE id='evt-d'").fetchone()
            assert crash_state["status"] == "dead"
            assert crash_state["last_error"] == "lease expired after retry budget"

        # Reclaim with the SAME worker identity must still rotate the claim token.
        assert enqueue(source,"evt-e","ws-a","op-4",400)
        same_worker_first=claim(source,"same-worker",400,lease=10)
        assert same_worker_first and same_worker_first["id"] == "evt-e"
        same_worker_reclaimed=claim(source,"same-worker",410,lease=10)
        assert same_worker_reclaimed and same_worker_reclaimed["id"] == "evt-e"
        assert same_worker_reclaimed["lease_token"] != same_worker_first["lease_token"]
        # Worker identity matches, but the stale claim token must not finalize the row.
        assert not acknowledge(source,same_worker_first,"same-worker",411)
        assert acknowledge(source,same_worker_reclaimed,"same-worker",411)

        with db(source) as c:
            states=[dict(r) for r in c.execute("SELECT id,status,attempts FROM outbox ORDER BY id")]
        with db(sink) as c:
            deduped=c.execute("SELECT count(*) FROM received").fetchone()[0]
            duplicate_deliveries=c.execute("SELECT count(*) FROM non_idempotent WHERE event_id='evt-a'").fetchone()[0]
        assert deduped==1 and duplicate_deliveries==2
        return {
            "atomic_domain_plus_outbox": "PASS",
            "workspace_scoped_dedupe": "PASS",
            "concurrent_claim_exclusion": "PASS",
            "crash_after_delivery_redelivery": "PASS",
            "receiver_idempotency": "PASS",
            "stale_lease_fencing": "PASS",
            "same_worker_reclaim_token_fencing": "PASS",
            "bounded_retry_dead_letter": "PASS",
            "crash_loop_dead_letter": "PASS",
            "duplicate_enqueue_rollback": "PASS",
            "idempotent_receiver_effects": deduped,
            "non_idempotent_delivery_attempts_after_crash": duplicate_deliveries,
            "outbox_states": states,
            "evidence_scope": "synthetic local SQLite protocol model; no network or production runtime",
        }

if __name__=="__main__":
    print(json.dumps(run_probe(),indent=2,sort_keys=True))
