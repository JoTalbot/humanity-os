"""Regressions for the synthetic trusted receipt adapter."""
from __future__ import annotations

import hashlib
import importlib.util
import inspect
import sqlite3
import sys
from pathlib import Path

import pytest

_PATH = (
    Path(__file__).resolve().parents[1]
    / "benchmarks"
    / "probe_outbox_trusted_receipt_adapter.py"
)
_SPEC = importlib.util.spec_from_file_location("outbox_trusted_receipt_adapter_probe", _PATH)
assert _SPEC is not None and _SPEC.loader is not None
probe = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = probe
_SPEC.loader.exec_module(probe)


@pytest.fixture
def setup():
    key = b"test-only-provider-signing-key"
    store = probe.ReceiptStore()
    envelope = {"destination": "account-7", "operation": "notify", "payload": {"id": 42}}
    envelope_bytes = probe.canonical_json(envelope)
    store.persist_operation("op-1", "idem-1", "scope-1", envelope)
    adapter = probe.TrustedReceiptAdapter(store, key)
    return key, store, envelope_bytes, adapter


def add_receipt(setup, receipt_id="receipt-1", **overrides):
    key, store, envelope_bytes, _ = setup
    fields = {
        "receipt_id": receipt_id,
        "operation_id": "op-1",
        "idempotency_key": "idem-1",
        "scope_fingerprint": "scope-1",
        "envelope": envelope_bytes,
        "provider_key": key,
        "outcome": "accepted",
    }
    fields.update(overrides)
    body, signature = probe.make_receipt(**fields)
    store.append_receipt(receipt_id, body, signature)
    return body


def test_valid_authenticated_receipt_reconciles_actual_persisted_bytes(setup):
    add_receipt(setup)
    _, _, envelope_bytes, adapter = setup
    decision = adapter.reconcile("op-1", "receipt-1")
    assert decision.state == "delivered_reconciled"
    assert decision.envelope_sha256 == hashlib.sha256(envelope_bytes).hexdigest()
    assert decision.receipt_sha256 is not None
    assert not decision.may_replay_same_key


def test_adapter_accepts_identifiers_not_caller_asserted_digests(setup):
    _, _, _, adapter = setup
    assert list(inspect.signature(adapter.reconcile).parameters) == [
        "operation_id",
        "receipt_id",
    ]


def test_missing_operation_or_receipt_stays_unverified(setup):
    _, _, _, adapter = setup
    assert adapter.reconcile("missing", "receipt-1").state == "receipt_unverified"
    assert adapter.reconcile("op-1", "missing").state == "receipt_unverified"


def test_invalid_provider_signature_is_rejected(setup):
    _, store, envelope_bytes, adapter = setup
    body, _ = probe.make_receipt(
        receipt_id="receipt-1",
        operation_id="op-1",
        idempotency_key="idem-1",
        scope_fingerprint="scope-1",
        envelope=envelope_bytes,
        provider_key=b"test-only-provider-signing-key",
    )
    store.append_receipt("receipt-1", body, "0" * 64)
    assert adapter.reconcile("op-1", "receipt-1").state == "receipt_authentication_failed"


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("operation_id", "op-other"),
        ("idempotency_key", "idem-other"),
        ("scope_fingerprint", "scope-other"),
    ],
)
def test_receipt_identity_must_match_persisted_operation(setup, field, value):
    add_receipt(setup, **{field: value})
    _, _, _, adapter = setup
    assert adapter.reconcile("op-1", "receipt-1").state == "receipt_identity_mismatch"


def test_authenticated_but_wrong_envelope_digest_is_rejected(setup):
    key, store, _, adapter = setup
    body = probe.canonical_json(
        {
            "receipt_id": "receipt-1",
            "operation_id": "op-1",
            "idempotency_key": "idem-1",
            "scope_fingerprint": "scope-1",
            "envelope_sha256": "a" * 64,
            "outcome": "accepted",
        }
    )
    store.append_receipt("receipt-1", body, probe.sign_provider_receipt(body, key))
    assert adapter.reconcile("op-1", "receipt-1").state == "receipt_payload_mismatch"


def test_non_ascii_signature_fails_closed(setup):
    _, store, envelope_bytes, adapter = setup
    body, _ = probe.make_receipt(
        receipt_id="receipt-1",
        operation_id="op-1",
        idempotency_key="idem-1",
        scope_fingerprint="scope-1",
        envelope=envelope_bytes,
        provider_key=b"test-only-provider-signing-key",
    )
    store.append_receipt("receipt-1", body, "é" * 64)
    assert adapter.reconcile("op-1", "receipt-1").state == "receipt_authentication_failed"


def test_signed_receipt_with_non_string_outcome_fails_closed(setup):
    key, store, envelope_bytes, adapter = setup
    body = probe.canonical_json(
        {
            "receipt_id": "receipt-1",
            "operation_id": "op-1",
            "idempotency_key": "idem-1",
            "scope_fingerprint": "scope-1",
            "envelope_sha256": probe.digest(envelope_bytes),
            "outcome": ["accepted"],
        }
    )
    store.append_receipt("receipt-1", body, probe.sign_provider_receipt(body, key))
    assert adapter.reconcile("op-1", "receipt-1").state == "receipt_outcome_unknown"


def test_noncanonical_signed_receipt_is_rejected(setup):
    key, store, _, adapter = setup
    body = b'{"receipt_id":"receipt-1", "operation_id":"op-1"}'
    store.append_receipt("receipt-1", body, probe.sign_provider_receipt(body, key))
    assert adapter.reconcile("op-1", "receipt-1").state == "receipt_noncanonical"


@pytest.mark.parametrize("table", ["operations", "receipts"])
def test_persisted_rows_are_immutable_and_append_only(setup, table):
    _key, store, _envelope_bytes, _ = setup
    add_receipt(setup)
    statement = (
        "UPDATE operations SET idempotency_key='changed'"
        if table == "operations"
        else "UPDATE receipts SET signature='changed'"
    )
    with pytest.raises(sqlite3.IntegrityError):
        store.connection.execute(statement)
    with pytest.raises(sqlite3.IntegrityError):
        store.connection.execute(f"DELETE FROM {table}")


def test_definitive_rejection_is_not_reported_as_delivery(setup):
    add_receipt(setup, outcome="rejected")
    _, _, _, adapter = setup
    decision = adapter.reconcile("op-1", "receipt-1")
    assert decision.state == "receipt_definitive_rejection"
    assert decision.manual_review_required
    assert not decision.may_replay_same_key
