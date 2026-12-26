"""Probe tenant/account-scoped receiver idempotency and receipt reconciliation.

Disposable SQLite only. This does not contact a provider or production store.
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


class ReceiptConflict(RuntimeError):
    pass


def canonical_envelope(envelope: dict[str, Any]) -> str:
    required = {
        "provider", "provider_account", "tenant", "destination",
        "operation", "schema_version", "payload", "idempotency_key",
    }
    if set(envelope) != required:
        raise ValueError(
            "envelope must contain exactly the required scope and payload fields"
        )
    for field in required - {"schema_version", "payload"}:
        if not isinstance(envelope[field], str) or not envelope[field]:
            raise ValueError(f"{field} must be a non-empty string")
    if (
        not isinstance(envelope["schema_version"], int)
        or isinstance(envelope["schema_version"], bool)
        or envelope["schema_version"] < 1
    ):
        raise ValueError("schema_version must be a positive integer")
    if not isinstance(envelope["payload"], dict):
        raise ValueError("payload must be an object")
    return json.dumps(
        envelope, sort_keys=True, separators=(",", ":"),
        ensure_ascii=False, allow_nan=False,
    )


def envelope_digest(envelope: dict[str, Any]) -> str:
    return hashlib.sha256(canonical_envelope(envelope).encode("utf-8")).hexdigest()


def scope(envelope: dict[str, Any]) -> tuple[str, str, str, str]:
    canonical_envelope(envelope)
    return (
        envelope["provider"], envelope["provider_account"],
        envelope["tenant"], envelope["idempotency_key"],
    )


def connect(path: str | Path) -> sqlite3.Connection:
    db = sqlite3.connect(path, timeout=5, isolation_level=None)
    db.execute("PRAGMA foreign_keys=ON")
    db.execute("PRAGMA busy_timeout=5000")
    return db


def initialize(sender_path: str | Path, receiver_path: str | Path) -> None:
    with closing(connect(sender_path)) as db:
        db.executescript("""
            CREATE TABLE operations (
                operation_id TEXT PRIMARY KEY,
                provider TEXT NOT NULL,
                provider_account TEXT NOT NULL,
                tenant TEXT NOT NULL,
                idempotency_key TEXT NOT NULL,
                envelope_json TEXT NOT NULL,
                envelope_digest TEXT NOT NULL,
                state TEXT NOT NULL,
                receipt TEXT,
                UNIQUE(provider, provider_account, tenant, idempotency_key)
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
                provider TEXT NOT NULL,
                provider_account TEXT NOT NULL,
                tenant TEXT NOT NULL,
                idempotency_key TEXT NOT NULL,
                envelope_digest TEXT NOT NULL,
                receipt TEXT NOT NULL,
                PRIMARY KEY(provider, provider_account, tenant, idempotency_key)
            );
            CREATE TRIGGER receipts_no_update BEFORE UPDATE ON receipts
            BEGIN SELECT RAISE(ABORT, 'receipts are immutable'); END;
            CREATE TRIGGER receipts_no_delete BEFORE DELETE ON receipts
            BEGIN SELECT RAISE(ABORT, 'receipts are immutable'); END;
        """)


def enqueue(sender_path: str | Path, operation_id: str,
            envelope: dict[str, Any]) -> str:
    encoded = canonical_envelope(envelope)
    digest = hashlib.sha256(encoded.encode("utf-8")).hexdigest()
    provider, account, tenant, key = scope(envelope)
    with closing(connect(sender_path)) as db:
        db.execute("BEGIN IMMEDIATE")
        db.execute(
            """INSERT INTO operations
            (operation_id, provider, provider_account, tenant, idempotency_key,
             envelope_json, envelope_digest, state, receipt)
            VALUES (?, ?, ?, ?, ?, ?, ?, 'pending', NULL)""",
            (operation_id, provider, account, tenant, key, encoded, digest),
        )
        db.execute(
            "INSERT INTO events(operation_id, kind) VALUES (?, 'enqueued')",
            (operation_id,),
        )
        db.commit()
    return digest


def mark_claimed(sender_path: str | Path, operation_id: str) -> None:
    with closing(connect(sender_path)) as db:
        db.execute("BEGIN IMMEDIATE")
        changed = db.execute(
            "UPDATE operations SET state='claimed' "
            "WHERE operation_id=? AND state='pending'", (operation_id,),
        ).rowcount
        if changed != 1:
            db.rollback()
            raise RuntimeError("operation is not claimable")
        db.execute(
            "INSERT INTO events(operation_id, kind) VALUES (?, 'claimed')",
            (operation_id,),
        )
        db.commit()


def mark_unknown(sender_path: str | Path, operation_id: str) -> None:
    with closing(connect(sender_path)) as db:
        db.execute("BEGIN IMMEDIATE")
        changed = db.execute(
            "UPDATE operations SET state='unknown' "
            "WHERE operation_id=? AND state='claimed'", (operation_id,),
        ).rowcount
        if changed:
            db.execute(
                "INSERT INTO events(operation_id, kind) VALUES (?, 'unknown')",
                (operation_id,),
            )
        db.commit()


def receiver_accept(receiver_path: str | Path,
                    envelope: dict[str, Any]) -> str:
    encoded = canonical_envelope(envelope)
    digest = hashlib.sha256(encoded.encode("utf-8")).hexdigest()
    provider, account, tenant, key = scope(envelope)
    with closing(connect(receiver_path)) as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute(
            """SELECT envelope_digest, receipt FROM receipts
            WHERE provider=? AND provider_account=? AND tenant=?
            AND idempotency_key=?""",
            (provider, account, tenant, key),
        ).fetchone()
        if row is not None:
            if row[0] != digest:
                db.rollback()
                raise ReceiptConflict(
                    "same scoped key was reused with a different envelope"
                )
            db.commit()
            return row[1]
        receipt = "receipt:" + hashlib.sha256(
            f"{provider}\0{account}\0{tenant}\0{key}\0{digest}".encode()
        ).hexdigest()[:24]
        db.execute(
            "INSERT INTO receipts VALUES (?, ?, ?, ?, ?, ?)",
            (provider, account, tenant, key, digest, receipt),
        )
        db.commit()
        return receipt


def recover(sender_path: str | Path, receiver_path: str | Path,
            operation_id: str) -> bool:
    with closing(connect(sender_path)) as db:
        row = db.execute(
            """SELECT provider, provider_account, tenant, idempotency_key,
            envelope_digest, state FROM operations WHERE operation_id=?""",
            (operation_id,),
        ).fetchone()
    if row is None or row[5] not in {"claimed", "unknown"}:
        return False
    provider, account, tenant, key, digest, _ = row
    with closing(connect(receiver_path)) as db:
        receipt = db.execute(
            """SELECT envelope_digest, receipt FROM receipts
            WHERE provider=? AND provider_account=? AND tenant=?
            AND idempotency_key=?""",
            (provider, account, tenant, key),
        ).fetchone()
    if receipt is None:
        return False
    if receipt[0] != digest:
        raise ReceiptConflict("scoped receiver receipt does not match sender envelope")
    with closing(connect(sender_path)) as db:
        db.execute("BEGIN IMMEDIATE")
        changed = db.execute(
            """UPDATE operations SET state='delivered', receipt=?
            WHERE operation_id=? AND envelope_digest=?
            AND state IN ('claimed', 'unknown')""",
            (receipt[1], operation_id, digest),
        ).rowcount
        if changed:
            db.execute(
                "INSERT INTO events(operation_id, kind) VALUES (?, 'reconciled')",
                (operation_id,),
            )
        db.commit()
        return changed == 1


def snapshot(path: str | Path, operation_id: str) -> tuple[Any, ...]:
    with closing(connect(path)) as db:
        row = db.execute(
            """SELECT state, envelope_digest, receipt FROM operations
            WHERE operation_id=?""",
            (operation_id,),
        ).fetchone()
        events = db.execute(
            "SELECT kind FROM events WHERE operation_id=? ORDER BY event_id",
            (operation_id,),
        ).fetchall()
        integrity = db.execute("PRAGMA integrity_check").fetchone()[0]
    return row, tuple(item[0] for item in events), integrity


def sample_envelope(**overrides: Any) -> dict[str, Any]:
    envelope: dict[str, Any] = {
        "provider": "demo-provider",
        "provider_account": "account-A",
        "tenant": "tenant-A",
        "destination": "channel-7",
        "operation": "message.create",
        "schema_version": 1,
        "payload": {"text": "hello", "priority": 2},
        "idempotency_key": "key-1",
    }
    envelope.update(overrides)
    return envelope


def run() -> None:
    with tempfile.TemporaryDirectory(prefix="outbox-receiver-scope-") as folder:
        root = Path(folder)
        sender, receiver = root / "sender.sqlite", root / "receiver.sqlite"
        initialize(sender, receiver)
        original = sample_envelope()
        enqueue(sender, "op-1", original)
        mark_claimed(sender, "op-1")
        receipt = receiver_accept(receiver, original)
        mark_unknown(sender, "op-1")
        assert recover(sender, receiver, "op-1")
        assert not recover(sender, receiver, "op-1")
        assert snapshot(sender, "op-1") == (
            ("delivered", envelope_digest(original), receipt),
            ("enqueued", "claimed", "unknown", "reconciled"), "ok",
        )
        other_tenant = sample_envelope(tenant="tenant-B")
        other_account = sample_envelope(provider_account="account-B")
        assert receiver_accept(receiver, other_tenant) != receipt
        assert receiver_accept(receiver, other_account) != receipt
    print("PASS: scoped idempotency, envelope binding, isolated receipts, recovery")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    run()


if __name__ == "__main__":
    main()
