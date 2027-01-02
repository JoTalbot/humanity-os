"""Regressions for conflicting authenticated receipts on one Outbox operation."""
from __future__ import annotations

import importlib.util
import sqlite3
import sys
from pathlib import Path

import pytest

_PATH = Path(__file__).resolve().parents[1] / "benchmarks" / "probe_outbox_receipt_equivocation.py"
_SPEC = importlib.util.spec_from_file_location("outbox_receipt_equivocation_probe", _PATH)
assert _SPEC is not None and _SPEC.loader is not None
probe = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = probe
_SPEC.loader.exec_module(probe)

@pytest.fixture
def setup():
    key = b"synthetic-only-key"
    envelope_value = {"destination": "acct-7", "payload": {"id": 42}}
    envelope = probe.canonical_json(envelope_value)
    store = probe.ReceiptStore()
    store.add_operation("op-1", "idem-1", "scope-1", envelope_value)
    return key, store, envelope, probe.ReceiptEquivocationAdapter(store, key)

def append(setup, receipt_id, *, outcome="accepted", **overrides):
    key, store, envelope, _adapter = setup
    fields = {
        "receipt_id": receipt_id, "operation_id": "op-1",
        "idempotency_key": "idem-1", "scope_fingerprint": "scope-1",
        "envelope": envelope, "provider_key": key, "outcome": outcome,
    }
    fields.update(overrides)
    body, signature = probe.make_receipt(**fields)
    store.append_receipt(receipt_id, body, signature)

def test_one_authenticated_accepted_receipt_reconciles(setup):
    append(setup, "r1")
    decision = setup[3].reconcile("op-1", "r1")
    assert decision.state == "delivered_reconciled"
    assert decision.authenticated_receipt_count == 1
    assert not decision.may_replay_same_key

def test_duplicate_consistent_receipts_are_idempotent_evidence(setup):
    append(setup, "r1")
    append(setup, "r2")
    decision = setup[3].reconcile("op-1", "r1")
    assert decision.state == "delivered_reconciled"
    assert decision.authenticated_receipt_count == 2

@pytest.mark.parametrize("requested", ["r-accepted", "r-rejected"])
def test_conflicting_signed_outcomes_fail_closed_regardless_of_requested_receipt(setup, requested):
    append(setup, "r-accepted", outcome="accepted")
    append(setup, "r-rejected", outcome="rejected")
    decision = setup[3].reconcile("op-1", requested)
    assert decision.state == "receipt_equivocation"
    assert decision.manual_review_required
    assert not decision.may_replay_same_key

def test_authenticated_malformed_outcome_type_is_equivocation(setup):
    append(setup, "r1")
    append(setup, "r2", outcome=["accepted"])
    assert setup[3].reconcile("op-1", "r1").state == "receipt_equivocation"


def test_authenticated_same_operation_wrong_scope_is_equivocation(setup):
    append(setup, "r1")
    append(setup, "r2", scope_fingerprint="scope-other")
    assert setup[3].reconcile("op-1", "r1").state == "receipt_equivocation"

def test_authenticated_same_operation_wrong_digest_is_equivocation(setup):
    append(setup, "r1")
    key, store, _envelope, _adapter = setup
    body = probe.canonical_json({
        "receipt_id": "r2", "operation_id": "op-1", "idempotency_key": "idem-1",
        "scope_fingerprint": "scope-1", "envelope_sha256": "a" * 64, "outcome": "accepted",
    })
    store.append_receipt("r2", body, probe.sign(body, key))
    assert setup[3].reconcile("op-1", "r1").state == "receipt_equivocation"

def test_unauthenticated_noise_does_not_override_valid_receipt(setup):
    append(setup, "r1")
    key, store, envelope, _adapter = setup
    body, _signature = probe.make_receipt(
        receipt_id="noise", operation_id="op-1", idempotency_key="idem-1",
        scope_fingerprint="scope-1", envelope=envelope, provider_key=key, outcome="rejected")
    store.append_receipt("noise", body, "0" * 64)
    assert setup[3].reconcile("op-1", "r1").state == "delivered_reconciled"

def test_receipt_replay_under_different_row_id_is_not_authenticated(setup):
    append(setup, "r1")
    _key, store, _envelope, _adapter = setup
    body, signature = store.connection.execute(
        "SELECT body, signature FROM receipts WHERE receipt_id='r1'").fetchone()
    store.append_receipt("r2", body, signature)
    assert setup[3].reconcile("op-1", "r2").state == "receipt_authentication_failed"


def test_authenticated_lone_surrogate_receipt_fails_closed_as_equivocation(setup):
    append(setup, "r1")
    key, store, _envelope, _adapter = setup
    body = (
        b'{"envelope_sha256":"' + b"a" * 64
        + b'","idempotency_key":"idem-1","operation_id":"op-1",'
        + b'"outcome":"accepted","receipt_id":"r2",'
        + b'"scope_fingerprint":"scope-\\ud800"}'
    )
    store.append_receipt("r2", body, probe.sign(body, key))
    decision = setup[3].reconcile("op-1", "r1")
    assert decision.state == "receipt_equivocation"
    assert decision.manual_review_required
    assert not decision.may_replay_same_key


def test_malformed_authenticated_receipt_with_mismatched_row_id_is_ignored(setup):
    append(setup, "r1")
    key, store, _envelope, _adapter = setup
    body = (
        b'{"envelope_sha256":"' + b"a" * 64
        + b'","idempotency_key":"idem-1","operation_id":"op-1",'
        + b'"outcome":"accepted","receipt_id":"r2\\ud800",'
        + b'"scope_fingerprint":"scope-1"}'
    )
    store.append_receipt("r2", body, probe.sign(body, key))
    decision = setup[3].reconcile("op-1", "r1")
    assert decision.state == "delivered_reconciled"
    assert decision.authenticated_receipt_count == 1

def test_missing_or_unrelated_operation_stays_unverified(setup):
    append(setup, "r1")
    assert setup[3].reconcile("missing", "r1").state == "receipt_unverified"
    assert setup[3].reconcile("op-1", "missing").state == "receipt_unverified"

@pytest.mark.parametrize("table", ["operations", "receipts"])
def test_evidence_log_rejects_update_and_delete(setup, table):
    append(setup, "r1")
    statement = (
        "UPDATE operations SET idempotency_key='changed'"
        if table == "operations"
        else "UPDATE receipts SET signature='changed'"
    )
    with pytest.raises(sqlite3.IntegrityError):
        setup[1].connection.execute(statement)
    with pytest.raises(sqlite3.IntegrityError):
        setup[1].connection.execute(f"DELETE FROM {table}")
