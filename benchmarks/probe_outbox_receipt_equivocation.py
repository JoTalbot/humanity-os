"""Probe conflicting authenticated receipts for one immutable Outbox operation.

Synthetic SQLite/HMAC research only. No provider or production store is contacted.
"""

from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import sqlite3
from dataclasses import dataclass
from typing import ClassVar


def canonical_json(value: dict[str, object]) -> bytes:
    encoded = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return encoded.encode("utf-8")

def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()

def sign(body: bytes, key: bytes) -> str:
    return hmac.new(key, body, hashlib.sha256).hexdigest()

@dataclass(frozen=True)
class Decision:
    state: str
    manual_review_required: bool
    may_replay_same_key: bool
    authenticated_receipt_count: int = 0

class ReceiptStore:
    """Disposable append-only SQLite receipt log."""
    def __init__(self) -> None:
        self.connection = sqlite3.connect(":memory:")
        self.connection.executescript("""
            CREATE TABLE operations (
                operation_id TEXT PRIMARY KEY,
                idempotency_key TEXT NOT NULL,
                scope_fingerprint TEXT NOT NULL,
                envelope BLOB NOT NULL
            );
            CREATE TRIGGER operations_no_update BEFORE UPDATE ON operations BEGIN
                SELECT RAISE(ABORT, 'operation identity is immutable');
            END;
            CREATE TRIGGER operations_no_delete BEFORE DELETE ON operations BEGIN
                SELECT RAISE(ABORT, 'operation identity is immutable');
            END;
            CREATE TABLE receipts (
                receipt_id TEXT PRIMARY KEY,
                body BLOB NOT NULL,
                signature TEXT NOT NULL
            );
            CREATE INDEX receipts_by_id ON receipts(receipt_id);
            CREATE TRIGGER receipts_no_update BEFORE UPDATE ON receipts BEGIN
                SELECT RAISE(ABORT, 'receipt log is append-only');
            END;
            CREATE TRIGGER receipts_no_delete BEFORE DELETE ON receipts BEGIN
                SELECT RAISE(ABORT, 'receipt log is append-only');
            END;
        """)

    def add_operation(
        self, operation_id: str, key: str, scope: str, envelope: dict[str, object]
    ) -> None:
        self.connection.execute(
            "INSERT INTO operations VALUES (?, ?, ?, ?)",
            (operation_id, key, scope, canonical_json(envelope)),
        )
        self.connection.commit()

    def append_receipt(self, receipt_id: str, body: bytes, signature: str) -> None:
        self.connection.execute(
            "INSERT INTO receipts VALUES (?, ?, ?)", (receipt_id, body, signature)
        )
        self.connection.commit()

def make_receipt(*, receipt_id: str, operation_id: str, idempotency_key: str,
                 scope_fingerprint: str, envelope: bytes, provider_key: bytes,
                 outcome: str = "accepted") -> tuple[bytes, str]:
    body = canonical_json({
        "receipt_id": receipt_id, "operation_id": operation_id,
        "idempotency_key": idempotency_key, "scope_fingerprint": scope_fingerprint,
        "envelope_sha256": digest(envelope), "outcome": outcome,
    })
    return body, sign(body, provider_key)

class ReceiptEquivocationAdapter:
    """Reconciles only when all authenticated receipts for the operation agree."""
    FIELDS: ClassVar[set[str]] = {
        "receipt_id", "operation_id", "idempotency_key",
        "scope_fingerprint", "envelope_sha256", "outcome",
    }

    def __init__(self, store: ReceiptStore, provider_key: bytes) -> None:
        self.store = store
        self.provider_key = provider_key

    def _decode(self, receipt_id: str, body: bytes, signature: str) -> dict[str, object] | None:
        if not isinstance(signature, str) or len(signature) != 64 or not signature.isascii():
            return None
        if any(c not in "0123456789abcdef" for c in signature):
            return None
        if not hmac.compare_digest(signature, sign(body, self.provider_key)):
            return None
        try:
            value = json.loads(body)
        except (UnicodeDecodeError, json.JSONDecodeError, TypeError):
            return None
        if not isinstance(value, dict) or set(value) != self.FIELDS:
            return None
        try:
            canonical = canonical_json(value)
        except UnicodeEncodeError:
            # A signed body is still bound to its persisted receipt row. Check
            # that identity before allowing malformed bytes to affect an
            # operation's reconciliation.
            if value.get("receipt_id") != receipt_id:
                return None
            return {
                "__malformed_authenticated_canonical_body__": True,
                "operation_id": value.get("operation_id"),
            }
        if canonical != body or value.get("receipt_id") != receipt_id:
            return None
        return value

    def reconcile(self, operation_id: str, receipt_id: str) -> Decision:
        operation = self.store.connection.execute(
            "SELECT operation_id, idempotency_key, scope_fingerprint, envelope "
            "FROM operations WHERE operation_id = ?", (operation_id,)
        ).fetchone()
        target = self.store.connection.execute(
            "SELECT body, signature FROM receipts WHERE receipt_id = ?", (receipt_id,)
        ).fetchone()
        if operation is None or target is None:
            return Decision("receipt_unverified", True, False)
        stored_id, stored_key, stored_scope, envelope = operation
        if self._decode(receipt_id, target[0], target[1]) is None:
            return Decision("receipt_authentication_failed", True, False)

        rows = self.store.connection.execute(
            "SELECT receipt_id, body, signature FROM receipts ORDER BY receipt_id"
        ).fetchall()
        outcomes: set[str] = set()
        authenticated_count = 0
        envelope_digest = digest(envelope)
        for row_id, body, signature in rows:
            value = self._decode(row_id, body, signature)
            if value is None:
                continue
            if value.get("__malformed_authenticated_canonical_body__") is True:
                if value.get("operation_id") == stored_id:
                    return Decision(
                        "receipt_equivocation", True, False, authenticated_count + 1
                    )
                continue
            if value.get("operation_id") != stored_id:
                continue
            authenticated_count += 1
            if (value.get("idempotency_key") != stored_key
                    or value.get("scope_fingerprint") != stored_scope
                    or value.get("envelope_sha256") != envelope_digest
                    or not isinstance(value.get("outcome"), str)
                    or value.get("outcome") not in {"accepted", "rejected"}):
                return Decision("receipt_equivocation", True, False, authenticated_count)
            outcomes.add(value["outcome"])
        if len(outcomes) != 1:
            return Decision("receipt_equivocation", True, False, authenticated_count)
        if outcomes == {"accepted"}:
            return Decision("delivered_reconciled", False, False, authenticated_count)
        return Decision("receipt_definitive_rejection", True, False, authenticated_count)

def run_scenarios() -> None:
    key = b"synthetic-only-key"
    store = ReceiptStore()
    envelope_value = {"destination": "acct-7", "payload": {"id": 42}}
    envelope = canonical_json(envelope_value)
    store.add_operation("op-1", "idem-1", "scope-1", envelope_value)
    adapter = ReceiptEquivocationAdapter(store, key)
    for receipt_id in ("r-accepted-1", "r-accepted-2"):
        body, signature = make_receipt(
            receipt_id=receipt_id, operation_id="op-1", idempotency_key="idem-1",
            scope_fingerprint="scope-1", envelope=envelope, provider_key=key)
        store.append_receipt(receipt_id, body, signature)
    assert adapter.reconcile("op-1", "r-accepted-1").state == "delivered_reconciled"
    body, signature = make_receipt(
        receipt_id="r-rejected", operation_id="op-1", idempotency_key="idem-1",
        scope_fingerprint="scope-1", envelope=envelope, provider_key=key, outcome="rejected")
    store.append_receipt("r-rejected", body, signature)
    assert adapter.reconcile("op-1", "r-accepted-1").state == "receipt_equivocation"
    assert adapter.reconcile("op-1", "r-rejected").state == "receipt_equivocation"
    print("PASS: consistent duplicates reconcile; authenticated conflicting outcomes fail closed")

def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    run_scenarios()

if __name__ == "__main__":
    main()
