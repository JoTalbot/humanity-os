from __future__ import annotations

import pytest

from benchmarks import probe_outbox_idempotency_retention as probe


def test_exact_receipt_reconciles_inside_guaranteed_retention():
    receiver = probe.Receiver(100, probe.ReceiverPolicy.RETAIN_TOMBSTONE)
    receipt = receiver.accept("key-1", "digest-1", now=10)
    operation = probe.SenderOperation("key-1", "digest-1")

    assert probe.reconcile(
        operation, receiver, 50, guaranteed_retention_until=110
    )
    assert operation.state == "delivered"
    assert operation.receipt == receipt


def test_reconciliation_at_retention_boundary_fails_closed():
    receiver = probe.Receiver(100, probe.ReceiverPolicy.FORGET_AFTER_TTL)
    receiver.accept("key-1", "digest-1", now=10)
    operation = probe.SenderOperation("key-1", "digest-1")

    with pytest.raises(probe.RetentionExpired):
        probe.reconcile(
            operation, receiver, 110, guaranteed_retention_until=110
        )
    assert operation.state == "unknown"
    assert operation.receipt is None


def test_absent_receipt_inside_horizon_remains_unknown_without_replay():
    receiver = probe.Receiver(100, probe.ReceiverPolicy.FORGET_AFTER_TTL)
    operation = probe.SenderOperation("missing", "digest-1")

    assert not probe.reconcile(
        operation, receiver, 50, guaranteed_retention_until=110
    )
    assert operation.state == "unknown"


def test_digest_mismatch_never_reconciles():
    receiver = probe.Receiver(100, probe.ReceiverPolicy.RETAIN_TOMBSTONE)
    receiver.accept("key-1", "other-digest", now=10)
    operation = probe.SenderOperation("key-1", "expected-digest")

    with pytest.raises(probe.ReceiptConflict):
        probe.reconcile(
            operation, receiver, 50, guaranteed_retention_until=110
        )
    assert operation.state == "unknown"


def test_receiver_tombstone_policy_rejects_reuse_after_expiry():
    receiver = probe.Receiver(10, probe.ReceiverPolicy.RETAIN_TOMBSTONE)
    receiver.accept("key-1", "digest-1", now=0)

    with pytest.raises(probe.RetentionExpired):
        receiver.accept("key-1", "digest-1", now=10)


def test_receiver_forget_policy_can_accept_key_again_after_expiry():
    receiver = probe.Receiver(10, probe.ReceiverPolicy.FORGET_AFTER_TTL)
    first = receiver.accept("key-1", "digest-1", now=0)
    second = receiver.accept("key-1", "digest-1", now=10)

    assert first != second
    assert receiver.lookup("key-1", 10) is not None


@pytest.mark.parametrize("ttl", (0, -1, True, 1.5))
def test_invalid_retention_ttl_is_rejected(ttl):
    with pytest.raises(ValueError, match="ttl"):
        probe.Receiver(ttl, probe.ReceiverPolicy.RETAIN_TOMBSTONE)


def test_non_unknown_operation_cannot_be_reconciled():
    receiver = probe.Receiver(10, probe.ReceiverPolicy.RETAIN_TOMBSTONE)
    receiver.accept("key-1", "digest-1", now=0)
    operation = probe.SenderOperation("key-1", "digest-1", state="pending")

    assert not probe.reconcile(
        operation, receiver, 1, guaranteed_retention_until=10
    )
    assert operation.state == "pending"
