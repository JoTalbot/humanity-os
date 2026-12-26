from __future__ import annotations

import sqlite3

import pytest

from benchmarks.probe_outbox_receiver_crash_recovery import (
    LookupUnavailable,
    PayloadConflict,
    enqueue,
    initialize,
    mark_claimed,
    receiver_accept,
    record_unknown,
    recover_from_receiver,
    snapshot,
)


def test_receiver_commit_is_reconciled_without_second_side_effect(tmp_path):
    sender = tmp_path / "sender.sqlite"
    receiver = tmp_path / "receiver.sqlite"
    initialize(sender, receiver)
    payload = {"action": "notify", "body": "hello"}
    digest = enqueue(sender, "op-1", "key-1", payload)
    key, claimed_digest = mark_claimed(sender, "op-1")
    assert claimed_digest == digest

    receipt = receiver_accept(receiver, key, digest)
    record_unknown(sender, "op-1")
    assert snapshot(sender, "op-1")["operation"][0] == "unknown"

    assert recover_from_receiver(sender, receiver, "op-1")
    assert not recover_from_receiver(sender, receiver, "op-1")
    assert snapshot(sender, "op-1")["operation"] == (
        "delivered", key, digest, receipt
    )
    assert receiver_accept(receiver, key, digest) == receipt


def test_receiver_key_payload_drift_is_rejected(tmp_path):
    receiver = tmp_path / "receiver.sqlite"
    sender = tmp_path / "sender.sqlite"
    initialize(sender, receiver)
    digest = enqueue(sender, "op-1", "key-1", {"body": "first"})
    receiver_accept(receiver, "key-1", digest)
    with pytest.raises(PayloadConflict):
        receiver_accept(receiver, "key-1", "different-digest")


def test_absent_or_unavailable_receiver_evidence_stays_unknown(tmp_path):
    sender = tmp_path / "sender.sqlite"
    receiver = tmp_path / "receiver.sqlite"
    initialize(sender, receiver)
    enqueue(sender, "op-1", "key-1", {"body": "hello"})
    mark_claimed(sender, "op-1")
    record_unknown(sender, "op-1")

    assert not recover_from_receiver(sender, receiver, "op-1")
    with pytest.raises(LookupUnavailable):
        recover_from_receiver(sender, receiver, "op-1", lookup_available=False)
    assert snapshot(sender, "op-1")["operation"][0] == "unknown"
    with sqlite3.connect(sender) as db:
        assert db.execute(
            "SELECT COUNT(*) FROM events WHERE operation_id='op-1'"
        ).fetchone()[0] == 3
