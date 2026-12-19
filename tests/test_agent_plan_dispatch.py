import hashlib
import json
from datetime import UTC, datetime

import pytest

from humanity_os.agent_plan_dispatch import (
    OutboxDispatchClaimInvalid,
    prepare_outbox_dispatch,
)


def _claimed_operation():
    payload = {"kind": "notification", "nested": {"value": 3}}
    payload_json = json.dumps(
        payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
        allow_nan=False,
    )
    return {
        "id": "operation-1",
        "idempotency_key": "once-1",
        "payload": payload,
        "payload_digest": hashlib.sha256(payload_json.encode("utf-8")).hexdigest(),
        "status": "claimed",
        "claim_worker_id": "dispatcher-a",
        "claim_token": "claim-secret",
        "claim_expires_at": "2026-12-19T12:01:00+00:00",
    }


def test_prepare_dispatch_returns_immutable_non_executable_envelope():
    now = datetime(2026, 12, 19, 12, 0, tzinfo=UTC)
    envelope = prepare_outbox_dispatch(
        _claimed_operation(), worker_id="dispatcher-a",
        claim_token="claim-secret", now=now,
    )

    assert envelope.operation_id == "operation-1"
    assert envelope.idempotency_key == "once-1"
    assert envelope.payload == {"kind": "notification", "nested": {"value": 3}}
    assert envelope.dispatch_enabled is False
    with pytest.raises(AttributeError):
        envelope.worker_id = "dispatcher-b"
    payload = envelope.payload
    payload["nested"]["value"] = 99
    assert envelope.payload["nested"]["value"] == 3


@pytest.mark.parametrize(
    ("changes", "worker", "token", "message"),
    [
        ({"status": "pending"}, "dispatcher-a", "claim-secret", "Only claimed"),
        ({}, "dispatcher-b", "claim-secret", "another worker"),
        ({}, "dispatcher-a", "wrong", "token does not match"),
        ({"claim_expires_at": "2026-12-19T11:59:59+00:00"},
         "dispatcher-a", "claim-secret", "expired"),
        ({"payload": {"tampered": True}},
         "dispatcher-a", "claim-secret", "digest does not match"),
        ({"claim_expires_at": "not-a-date"},
         "dispatcher-a", "claim-secret", "expiry is invalid"),
    ],
)
def test_prepare_dispatch_fails_closed(changes, worker, token, message):
    operation = {**_claimed_operation(), **changes}
    with pytest.raises(OutboxDispatchClaimInvalid, match=message):
        prepare_outbox_dispatch(
            operation, worker_id=worker, claim_token=token,
            now=datetime(2026, 12, 19, 12, 0, tzinfo=UTC),
        )


def test_prepare_dispatch_rejects_non_finite_payload():
    operation = _claimed_operation()
    operation["payload"] = {"value": float("nan")}
    with pytest.raises(OutboxDispatchClaimInvalid, match="finite JSON"):
        prepare_outbox_dispatch(
            operation, worker_id="dispatcher-a", claim_token="claim-secret",
            now=datetime(2026, 12, 19, 12, 0, tzinfo=UTC),
        )


def test_prepare_dispatch_rejects_non_datetime_validation_time():
    with pytest.raises(TypeError, match="must be a datetime"):
        prepare_outbox_dispatch(
            _claimed_operation(), worker_id="dispatcher-a",
            claim_token="claim-secret", now="2026-12-19T12:00:00+00:00",
        )


def test_prepare_dispatch_rejects_naive_validation_time():
    with pytest.raises(ValueError, match="timezone"):
        prepare_outbox_dispatch(
            _claimed_operation(), worker_id="dispatcher-a",
            claim_token="claim-secret", now=datetime(2026, 12, 19, 12, 0),
        )


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("id", " "),
        ("id", "\t\n"),
        ("id", "\v\f"),
        ("id", "\u00a0"),
        ("idempotency_key", " "),
        ("idempotency_key", "\t\n"),
        ("idempotency_key", "\v\f"),
        ("idempotency_key", "\u00a0"),
    ],
)
def test_prepare_dispatch_rejects_whitespace_only_operation_identity(field, value):
    operation = _claimed_operation()
    operation[field] = value

    with pytest.raises(OutboxDispatchClaimInvalid, match="missing"):
        prepare_outbox_dispatch(
            operation, worker_id="dispatcher-a", claim_token="claim-secret",
            now=datetime(2026, 12, 19, 12, 0, tzinfo=UTC),
        )


@pytest.mark.parametrize("claim_token", [" ", "\t\n", "\v\f", "\u00a0"])
def test_prepare_dispatch_rejects_whitespace_only_claim_token(claim_token):
    operation = _claimed_operation()
    operation["claim_token"] = claim_token

    with pytest.raises(OutboxDispatchClaimInvalid, match="claim token"):
        prepare_outbox_dispatch(
            operation, worker_id="dispatcher-a", claim_token=claim_token,
            now=datetime(2026, 12, 19, 12, 0, tzinfo=UTC),
        )


@pytest.mark.parametrize(
    ("field", "value", "worker", "token", "message"),
    [
        ("id", " operation-1 ", "dispatcher-a", "claim-secret", "Operation identity"),
        ("idempotency_key", " once-1 ", "dispatcher-a", "claim-secret", "Idempotency key"),
        ("claim_worker_id", " dispatcher-a ", " dispatcher-a ", "claim-secret", "Worker identity"),
        ("claim_token", " claim-secret ", "dispatcher-a", " claim-secret ", "Claim token"),
    ],
)
def test_prepare_dispatch_rejects_padded_identity_values(
    field, value, worker, token, message
):
    operation = _claimed_operation()
    operation[field] = value

    with pytest.raises(OutboxDispatchClaimInvalid, match=message):
        prepare_outbox_dispatch(
            operation, worker_id=worker, claim_token=token,
            now=datetime(2026, 12, 19, 12, 0, tzinfo=UTC),
        )


@pytest.mark.parametrize(
    "expiry",
    [
        "2026-12-19T12:00:00+00:00",
        "2026-12-19T14:00:00+02:00",
    ],
)
def test_prepare_dispatch_rejects_claim_expiring_at_validation_instant(expiry):
    operation = _claimed_operation()
    operation["claim_expires_at"] = expiry

    with pytest.raises(OutboxDispatchClaimInvalid, match="expired"):
        prepare_outbox_dispatch(
            operation,
            worker_id="dispatcher-a",
            claim_token="claim-secret",
            now=datetime(2026, 12, 19, 12, 0, tzinfo=UTC),
        )
