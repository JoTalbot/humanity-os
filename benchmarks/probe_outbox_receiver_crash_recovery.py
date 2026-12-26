"""Model receiver-commit/local-outcome crash recovery for a transactional Outbox.

Disposable two-database experiment only; no provider or production store is used.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path
from typing import Any


class LookupUnavailable(RuntimeError):
    pass


class PayloadConflict(RuntimeError):
    pass


def connect(path: str | Path) -> sqlite3.Connection:
    connection = sqlite3.connect(path, timeout=5, isolation_level=None)
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA busy_timeout = 5000")
    return connection


def digest_payload(payload: dict[str, Any]) -> str:
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def initialize(sender_path: str | Path, receiver_path: str | Path) -> None:
    with closing(connect(sender_path)) as db:
        db.executescript("""
            CREATE TABLE operations (
                operation_id TEXT PRIMARY KEY,
                idempotency_key TEXT NOT NULL UNIQUE,
                payload_digest TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                state TEXT NOT NULL,
                receiver_receipt TEXT
            );
            CREATE TABLE events (
                event_id INTEGER PRIMARY KEY AUTOINCREMENT,
                operation_id TEXT NOT NULL,
                kind TEXT NOT NULL
            );
            CREATE TRIGGER events_no_update BEFORE UPDATE ON events
            BEGIN SELECT RAISE(ABORT, 'events are append-only'); END;
            CREATE TRIGGER events_no_delete BEFORE DELETE ON events
            BEGIN SELECT RAISE(ABORT, 'events are append-only'); END;
        """)
    with closing(connect(receiver_path)) as db:
        db.executescript("""
            CREATE TABLE receipts (
                idempotency_key TEXT PRIMARY KEY,
                payload_digest TEXT NOT NULL,
                receipt TEXT NOT NULL
            );
            CREATE TRIGGER receipts_no_update BEFORE UPDATE ON receipts
            BEGIN SELECT RAISE(ABORT, 'receiver receipts are immutable'); END;
            CREATE TRIGGER receipts_no_delete BEFORE DELETE ON receipts
            BEGIN SELECT RAISE(ABORT, 'receiver receipts are immutable'); END;
        """)


def enqueue(sender_path: str | Path, operation_id: str, key: str,
            payload: dict[str, Any]) -> str:
    digest = digest_payload(payload)
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    with closing(connect(sender_path)) as db:
        db.execute("BEGIN IMMEDIATE")
        db.execute(
            "INSERT INTO operations VALUES (?, ?, ?, ?, 'pending', NULL)",
            (operation_id, key, digest, encoded),
        )
        db.execute("INSERT INTO events(operation_id, kind) VALUES (?, 'enqueued')",
                   (operation_id,))
        db.commit()
    return digest


def receiver_accept(receiver_path: str | Path, key: str,
                    digest: str) -> str:
    """Atomically accept once; exact duplicate returns the original receipt."""
    with closing(connect(receiver_path)) as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute(
            "SELECT payload_digest, receipt FROM receipts WHERE idempotency_key=?",
            (key,),
        ).fetchone()
        if row is not None:
            if row[0] != digest:
                db.rollback()
                raise PayloadConflict("idempotency key reused with another payload")
            db.commit()
            return row[1]
        receipt = "receipt:" + key
        db.execute("INSERT INTO receipts VALUES (?, ?, ?)", (key, digest, receipt))
        db.commit()
        return receipt


def mark_claimed(sender_path: str | Path, operation_id: str) -> tuple[str, str]:
    with closing(connect(sender_path)) as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute(
            "SELECT idempotency_key, payload_digest, state FROM operations "
            "WHERE operation_id=?", (operation_id,),
        ).fetchone()
        if row is None or row[2] != "pending":
            db.rollback()
            raise RuntimeError("operation is not claimable")
        db.execute("UPDATE operations SET state='claimed' WHERE operation_id=? "
                   "AND state='pending'", (operation_id,))
        db.execute("INSERT INTO events(operation_id, kind) VALUES (?, 'claimed')",
                   (operation_id,))
        db.commit()
        return row[0], row[1]


def record_unknown(sender_path: str | Path, operation_id: str) -> None:
    with closing(connect(sender_path)) as db:
        db.execute("BEGIN IMMEDIATE")
        changed = db.execute(
            "UPDATE operations SET state='unknown' WHERE operation_id=? "
            "AND state='claimed'", (operation_id,),
        ).rowcount
        if changed:
            db.execute("INSERT INTO events(operation_id, kind) "
                       "VALUES (?, 'outcome_unknown')", (operation_id,))
        db.commit()


def recover_from_receiver(sender_path: str | Path, receiver_path: str | Path,
                          operation_id: str, *, lookup_available: bool = True) -> bool:
    """Resolve only by the stable key+digest; unavailable/absent stays unknown."""
    if not lookup_available:
        raise LookupUnavailable("receiver lookup unavailable; keep operation unknown")
    with closing(connect(sender_path)) as sender:
        row = sender.execute(
            "SELECT idempotency_key, payload_digest, state FROM operations "
            "WHERE operation_id=?", (operation_id,),
        ).fetchone()
    if row is None or row[2] not in {"claimed", "unknown"}:
        return False
    key, digest, _ = row
    with closing(connect(receiver_path)) as receiver:
        receipt = receiver.execute(
            "SELECT payload_digest, receipt FROM receipts WHERE idempotency_key=?",
            (key,),
        ).fetchone()
    if receipt is None:
        return False
    if receipt[0] != digest:
        raise PayloadConflict("receiver receipt digest does not match operation")
    with closing(connect(sender_path)) as sender:
        sender.execute("BEGIN IMMEDIATE")
        current = sender.execute(
            "SELECT state, idempotency_key, payload_digest FROM operations "
            "WHERE operation_id=?", (operation_id,),
        ).fetchone()
        if current is None or current[0] not in {"claimed", "unknown"}:
            sender.rollback()
            return False
        if current[1:] != (key, digest):
            sender.rollback()
            raise PayloadConflict("sender operation identity changed during recovery")
        changed = sender.execute(
            "UPDATE operations SET state='delivered', receiver_receipt=? "
            "WHERE operation_id=? AND state IN ('claimed', 'unknown')",
            (receipt[1], operation_id),
        ).rowcount
        if changed:
            sender.execute(
                "INSERT INTO events(operation_id, kind) VALUES (?, 'delivered_reconciled')",
                (operation_id,),
            )
        sender.commit()
        return changed == 1


def snapshot(path: str | Path, operation_id: str) -> dict[str, Any]:
    with closing(connect(path)) as db:
        operation = db.execute(
            "SELECT state, idempotency_key, payload_digest, receiver_receipt "
            "FROM operations WHERE operation_id=?", (operation_id,),
        ).fetchone()
        events = db.execute(
            "SELECT kind FROM events WHERE operation_id=? ORDER BY event_id",
            (operation_id,),
        ).fetchall()
        integrity = db.execute("PRAGMA integrity_check").fetchone()[0]
    return {"operation": operation, "events": [e[0] for e in events],
            "integrity": integrity}


def run() -> None:
    with tempfile.TemporaryDirectory(prefix="outbox-receiver-crash-") as folder:
        root = Path(folder)
        sender, receiver = root / "sender.sqlite", root / "receiver.sqlite"
        initialize(sender, receiver)
        payload = {"workspace": "w1", "action": "notify", "body": "hello"}
        digest = enqueue(sender, "op-1", "idem-1", payload)
        key, claimed_digest = mark_claimed(sender, "op-1")
        assert claimed_digest == digest
        # Receiver commits the side effect, then the sender process is assumed to crash.
        first_receipt = receiver_accept(receiver, key, digest)
        record_unknown(sender, "op-1")
        assert snapshot(sender, "op-1")["operation"][0] == "unknown"
        assert recover_from_receiver(sender, receiver, "op-1")
        assert recover_from_receiver(sender, receiver, "op-1") is False
        final = snapshot(sender, "op-1")
        assert final["operation"] == ("delivered", key, digest, first_receipt)
        assert final["events"] == ["enqueued", "claimed", "outcome_unknown",
                                   "delivered_reconciled"]
        assert final["integrity"] == "ok"
        # Receiver idempotency returns the same receipt and rejects key/payload drift.
        assert receiver_accept(receiver, key, digest) == first_receipt
        try:
            receiver_accept(receiver, key, digest_payload({"body": "different"}))
        except PayloadConflict:
            pass
        else:
            raise AssertionError("receiver accepted idempotency-key payload drift")

        # Missing receipt and unavailable lookup must never turn unknown into pending.
        sender2, receiver2 = root / "sender2.sqlite", root / "receiver2.sqlite"
        initialize(sender2, receiver2)
        enqueue(sender2, "op-2", "idem-2", payload)
        mark_claimed(sender2, "op-2")
        record_unknown(sender2, "op-2")
        assert not recover_from_receiver(sender2, receiver2, "op-2")
        try:
            recover_from_receiver(sender2, receiver2, "op-2", lookup_available=False)
        except LookupUnavailable:
            pass
        else:
            raise AssertionError("unavailable lookup was treated as evidence")
        assert snapshot(sender2, "op-2")["operation"][0] == "unknown"
    print("PASS: receiver-commit/local-outcome crash recovery; stable idempotency; "
          "digest fencing; absent/unavailable lookup stays unknown; integrity_check=ok")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    run()


if __name__ == "__main__":
    main()
