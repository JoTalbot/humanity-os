from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

_PATH = (
    Path(__file__).resolve().parents[1]
    / "benchmarks"
    / "probe_outbox_receiver_scope.py"
)
_SPEC = importlib.util.spec_from_file_location("outbox_receiver_scope_probe", _PATH)
assert _SPEC is not None and _SPEC.loader is not None
probe = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(probe)


def initialized(tmp_path):
    sender = tmp_path / "sender.sqlite"
    receiver = tmp_path / "receiver.sqlite"
    probe.initialize(sender, receiver)
    return sender, receiver


def test_same_key_is_isolated_by_tenant_and_provider_account(tmp_path):
    sender, receiver = initialized(tmp_path)
    a = probe.sample_envelope()
    b = probe.sample_envelope(tenant="tenant-B")
    c = probe.sample_envelope(provider_account="account-B")
    d = probe.sample_envelope(provider="other-provider")
    for operation_id, envelope in (("op-a", a), ("op-b", b), ("op-c", c), ("op-d", d)):
        probe.enqueue(sender, operation_id, envelope)

    receipt_a = probe.receiver_accept(receiver, a)
    receipt_b = probe.receiver_accept(receiver, b)
    receipt_c = probe.receiver_accept(receiver, c)
    receipt_d = probe.receiver_accept(receiver, d)

    assert len({receipt_a, receipt_b, receipt_c, receipt_d}) == 4
    assert probe.receiver_accept(receiver, a) == receipt_a
    assert probe.receiver_accept(receiver, b) == receipt_b


@pytest.mark.parametrize(
    "change",
    (
        {"tenant": "tenant-B"},
        {"provider_account": "account-B"},
        {"destination": "channel-8"},
        {"operation": "message.delete"},
        {"schema_version": 2},
        {"payload": {"text": "changed", "priority": 2}},
    ),
)
def test_digest_binds_scope_and_semantics(change):
    original = probe.sample_envelope()
    changed = probe.sample_envelope(**change)
    assert probe.envelope_digest(original) != probe.envelope_digest(changed)


def test_same_scoped_key_with_different_envelope_is_rejected(tmp_path):
    _, receiver = initialized(tmp_path)
    original = probe.sample_envelope()
    probe.receiver_accept(receiver, original)

    with pytest.raises(probe.ReceiptConflict, match="different envelope"):
        probe.receiver_accept(
            receiver, probe.sample_envelope(payload={"text": "tampered"})
        )


def test_foreign_tenant_receipt_cannot_reconcile_sender_operation(tmp_path):
    sender, receiver = initialized(tmp_path)
    original = probe.sample_envelope()
    probe.enqueue(sender, "op-1", original)
    probe.mark_claimed(sender, "op-1")
    probe.mark_unknown(sender, "op-1")

    probe.receiver_accept(receiver, probe.sample_envelope(tenant="tenant-B"))

    assert not probe.recover(sender, receiver, "op-1")
    assert probe.snapshot(sender, "op-1")[0][0] == "unknown"


def test_exact_scope_receipt_reconciles_once_without_replay(tmp_path):
    sender, receiver = initialized(tmp_path)
    original = probe.sample_envelope()
    digest = probe.enqueue(sender, "op-1", original)
    probe.mark_claimed(sender, "op-1")
    receipt = probe.receiver_accept(receiver, original)
    probe.mark_unknown(sender, "op-1")

    assert probe.recover(sender, receiver, "op-1")
    assert not probe.recover(sender, receiver, "op-1")
    assert probe.snapshot(sender, "op-1") == (
        ("delivered", digest, receipt),
        ("enqueued", "claimed", "unknown", "reconciled"),
        "ok",
    )


def test_non_finite_payload_values_are_rejected():
    with pytest.raises(ValueError, match="Out of range float values"):
        probe.envelope_digest(probe.sample_envelope(payload={"value": float("nan")}))


def test_boolean_schema_version_is_rejected():
    with pytest.raises(ValueError, match="positive integer"):
        probe.envelope_digest(probe.sample_envelope(schema_version=True))
