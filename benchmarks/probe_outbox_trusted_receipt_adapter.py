"""Model a trusted adapter boundary for receiver receipt reconciliation.

Synthetic SQLite/HMAC research only. No provider or production store is contacted.
"""
from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import sqlite3
from dataclasses import dataclass


def canonical_json(value: dict[str, object]) -> bytes:
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


@dataclass(frozen=True)
class Decision:
    state: str
    manual_review_required: bool
    may_replay_same_key: bool
    envelope_sha256: str | None = None
    receipt_sha256: str | None = None


class ReceiptStore:
    """Disposable SQLite store with immutable operation and receipt rows."""

    def __init__(self) -> None:
        self.connection = sqlite3.connect(":memory:")
        self.connection.executescript(
            """
            CREATE TABLE operations (
                operation_id TEXT PRIMARY KEY,
                idempotency_key TEXT NOT NULL,
                scope_fingerprint TEXT NOT NULL,
                envelope BLOB NOT NULL
            );
            CREATE TRIGGER operations_no_update
            BEFORE UPDATE ON operations BEGIN
                SELECT RAISE(ABORT, 'operation identity is immutable');
            END;
            CREATE TRIGGER operations_no_delete
            BEFORE DELETE ON operations BEGIN
                SELECT RAISE(ABORT, 'operation identity is immutable');
            END;
            CREATE TABLE receipts (
                receipt_id TEXT PRIMARY KEY,
                body BLOB NOT NULL,
                signature TEXT NOT NULL
            );
            CREATE TRIGGER receipts_no_update
            BEFORE UPDATE ON receipts BEGIN
                SELECT RAISE(ABORT, 'receipt is append-only');
            END;
            CREATE TRIGGER receipts_no_delete
            BEFORE DELETE ON receipts BEGIN
                SELECT RAISE(ABORT, 'receipt is append-only');
            END;
            """
        )

    def persist_operation(
        self,
        operation_id: str,
        idempotency_key: str,
        scope_fingerprint: str,
        envelope: dict[str, object],
    ) -> None:
        self.connection.execute(
            """
            INSERT INTO operations
                (operation_id, idempotency_key, scope_fingerprint, envelope)
            VALUES (?, ?, ?, ?)
            """,
            (operation_id, idempotency_key, scope_fingerprint, canonical_json(envelope)),
        )
        self.connection.commit()

    def append_receipt(self, receipt_id: str, body: bytes, signature: str) -> None:
        self.connection.execute(
            "INSERT INTO receipts (receipt_id, body, signature) VALUES (?, ?, ?)",
            (receipt_id, body, signature),
        )
        self.connection.commit()


def sign_provider_receipt(body: bytes, provider_key: bytes) -> str:
    """Provider-side fixture signer; this is not a production key-management design."""
    return hmac.new(provider_key, body, hashlib.sha256).hexdigest()


class TrustedReceiptAdapter:
    """Reads persisted bytes itself and verifies provider-authenticated receipt bytes."""

    def __init__(self, store: ReceiptStore, provider_key: bytes) -> None:
        self._store = store
        self._provider_key = provider_key

    def reconcile(self, operation_id: str, receipt_id: str) -> Decision:
        operation = self._store.connection.execute(
            """
            SELECT operation_id, idempotency_key, scope_fingerprint, envelope
            FROM operations WHERE operation_id = ?
            """,
            (operation_id,),
        ).fetchone()
        receipt = self._store.connection.execute(
            "SELECT body, signature FROM receipts WHERE receipt_id = ?",
            (receipt_id,),
        ).fetchone()
        if operation is None or receipt is None:
            return Decision("receipt_unverified", True, False)

        stored_operation_id, stored_key, stored_scope, envelope_bytes = operation
        receipt_bytes, signature = receipt
        expected_signature = sign_provider_receipt(receipt_bytes, self._provider_key)
        if (
            not isinstance(signature, str)
            or len(signature) != 64
            or not signature.isascii()
            or any(char not in "0123456789abcdef" for char in signature)
            or not hmac.compare_digest(signature, expected_signature)
        ):
            return Decision("receipt_authentication_failed", True, False)

        try:
            body = json.loads(receipt_bytes)
        except (UnicodeDecodeError, json.JSONDecodeError):
            return Decision("receipt_malformed", True, False)
        expected_fields = {
            "receipt_id",
            "operation_id",
            "idempotency_key",
            "scope_fingerprint",
            "envelope_sha256",
            "outcome",
        }
        if (
            not isinstance(body, dict)
            or set(body) != expected_fields
            or canonical_json(body) != receipt_bytes
        ):
            return Decision("receipt_noncanonical", True, False)

        if (
            body.get("receipt_id") != receipt_id
            or body.get("operation_id") != stored_operation_id
            or body.get("idempotency_key") != stored_key
            or body.get("scope_fingerprint") != stored_scope
        ):
            return Decision("receipt_identity_mismatch", True, False)

        actual_envelope_digest = digest(envelope_bytes)
        if body.get("envelope_sha256") != actual_envelope_digest:
            return Decision("receipt_payload_mismatch", True, False)

        outcome = body.get("outcome")
        if not isinstance(outcome, str) or outcome not in {"accepted", "rejected"}:
            return Decision("receipt_outcome_unknown", True, False)

        receipt_digest = digest(receipt_bytes)
        if outcome == "accepted":
            return Decision(
                "delivered_reconciled",
                False,
                False,
                actual_envelope_digest,
                receipt_digest,
            )
        return Decision(
            "receipt_definitive_rejection",
            True,
            False,
            actual_envelope_digest,
            receipt_digest,
        )


def make_receipt(
    *,
    receipt_id: str,
    operation_id: str,
    idempotency_key: str,
    scope_fingerprint: str,
    envelope: bytes,
    provider_key: bytes,
    outcome: str = "accepted",
) -> tuple[bytes, str]:
    body = canonical_json(
        {
            "receipt_id": receipt_id,
            "operation_id": operation_id,
            "idempotency_key": idempotency_key,
            "scope_fingerprint": scope_fingerprint,
            "envelope_sha256": digest(envelope),
            "outcome": outcome,
        }
    )
    return body, sign_provider_receipt(body, provider_key)


def run_scenarios() -> None:
    key = b"test-only-provider-signing-key"
    store = ReceiptStore()
    envelope = {"destination": "account-7", "operation": "notify", "payload": {"id": 42}}
    envelope_bytes = canonical_json(envelope)
    store.persist_operation("op-1", "idem-1", "scope-1", envelope)
    body, signature = make_receipt(
        receipt_id="receipt-1",
        operation_id="op-1",
        idempotency_key="idem-1",
        scope_fingerprint="scope-1",
        envelope=envelope_bytes,
        provider_key=key,
    )
    store.append_receipt("receipt-1", body, signature)
    decision = TrustedReceiptAdapter(store, key).reconcile("op-1", "receipt-1")
    assert decision.state == "delivered_reconciled"
    assert not decision.may_replay_same_key
    assert decision.envelope_sha256 == digest(envelope_bytes)

    forged_body, _ = make_receipt(
        receipt_id="forged",
        operation_id="op-1",
        idempotency_key="idem-1",
        scope_fingerprint="scope-1",
        envelope=envelope_bytes,
        provider_key=key,
    )
    store.append_receipt("forged", forged_body, "0" * 64)
    assert TrustedReceiptAdapter(store, key).reconcile("op-1", "forged").state == (
        "receipt_authentication_failed"
    )

    wrong_scope_body = canonical_json(
        {
            "receipt_id": "wrong-scope",
            "operation_id": "op-1",
            "idempotency_key": "idem-1",
            "scope_fingerprint": "scope-other",
            "envelope_sha256": digest(envelope_bytes),
            "outcome": "accepted",
        }
    )
    store.append_receipt(
        "wrong-scope",
        wrong_scope_body,
        sign_provider_receipt(wrong_scope_body, key),
    )
    assert TrustedReceiptAdapter(store, key).reconcile("op-1", "wrong-scope").state == (
        "receipt_identity_mismatch"
    )
    print("PASS: trusted receipt adapter authentication, identity and digest checks")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    run_scenarios()


if __name__ == "__main__":
    main()
