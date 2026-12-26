from __future__ import annotations

import importlib.util
from pathlib import Path
import sqlite3

import pytest


_PROBE_PATH = (
    Path(__file__).resolve().parents[1]
    / "benchmarks"
    / "probe_outbox_receiver_crash_recovery.py"
)
_PROBE_SPEC = importlib.util.spec_from_file_location(
    "outbox_receiver_crash_recovery_probe", _PROBE_PATH
)
assert _PROBE_SPEC is not None and _PROBE_SPEC.loader is not None
probe = importlib.util.module_from_spec(_PROBE_SPEC)
_PROBE_SPEC.loader.exec_module(probe)


def test_receiver_commit_is_reconciled_without_second_side_effect(tmp_path):
    sender = tmp_path / "sender.sqlite"
    receiver = tmp_path / "receiver.sqlite"
    probe.initialize(sender, receiver)
    payload = {"action": "notify", "body": "hello"}
    digest = probe.enqueue(sender, "op-1", "key-1", payload)
    key, claimed_digest = probe.mark_claimed(sender, "op-1")
    assert claimed_digest == digest

    receipt = probe.receiver_accept(receiver, key, digest)
    probe.record_unknown(sender, "op-1")
    assert probe.snapshot(sender, "op-1")["operation"][0] == "unknown"

    assert probe.recover_from_receiver(sender, receiver, "op-1")
    assert not probe.recover_from_receiver(sender, receiver, "op-1")
    assert probe.snapshot(sender, "op-1")["operation"] == (
        "delivered", key, digest, receipt
    )
    assert probe.receiver_accept(receiver, key, digest) == receipt


def test_receiver_key_payload_drift_is_rejected(tmp_path):
    receiver = tmp_path / "receiver.sqlite"
    sender = tmp_path / "sender.sqlite"
    probe.initialize(sender, receiver)
    digest = probe.enqueue(sender, "op-1", "key-1", {"body": "first"})
    probe.receiver_accept(receiver, "key-1", digest)
    with pytest.raises(probe.PayloadConflict):
        probe.receiver_accept(receiver, "key-1", "different-digest")


def test_absent_or_unavailable_receiver_evidence_stays_unknown(tmp_path):
    sender = tmp_path / "sender.sqlite"
    receiver = tmp_path / "receiver.sqlite"
    probe.initialize(sender, receiver)
    probe.enqueue(sender, "op-1", "key-1", {"body": "hello"})
    probe.mark_claimed(sender, "op-1")
    probe.record_unknown(sender, "op-1")

    assert not probe.recover_from_receiver(sender, receiver, "op-1")
    with pytest.raises(probe.LookupUnavailable):
        probe.recover_from_receiver(
            sender, receiver, "op-1", lookup_available=False
        )
    assert probe.snapshot(sender, "op-1")["operation"][0] == "unknown"
    with sqlite3.connect(sender) as db:
        assert db.execute(
            "SELECT COUNT(*) FROM events WHERE operation_id='op-1'"
        ).fetchone()[0] == 3


@pytest.mark.parametrize(
    "statement",
    (
        "UPDATE events SET kind='tampered' WHERE operation_id='op-1'",
        "DELETE FROM events WHERE operation_id='op-1'",
    ),
)
def test_sender_event_log_rejects_mutation_and_deletion(tmp_path, statement):
    sender = tmp_path / "sender.sqlite"
    receiver = tmp_path / "receiver.sqlite"
    probe.initialize(sender, receiver)
    probe.enqueue(sender, "op-1", "key-1", {"body": "hello"})

    with sqlite3.connect(sender) as db, pytest.raises(
        sqlite3.IntegrityError, match="events are append-only"
    ):
        db.execute(statement)

    final = probe.snapshot(sender, "op-1")
    assert final["events"] == ["enqueued"]
    assert final["integrity"] == "ok"


@pytest.mark.parametrize(
    "statement",
    (
        "UPDATE receipts SET receipt='forged' WHERE idempotency_key='key-1'",
        "DELETE FROM receipts WHERE idempotency_key='key-1'",
    ),
)
def test_receiver_receipt_is_immutable_and_durable(tmp_path, statement):
    sender = tmp_path / "sender.sqlite"
    receiver = tmp_path / "receiver.sqlite"
    probe.initialize(sender, receiver)
    digest = probe.enqueue(sender, "op-1", "key-1", {"body": "hello"})
    receipt = probe.receiver_accept(receiver, "key-1", digest)

    with sqlite3.connect(receiver) as db, pytest.raises(
        sqlite3.IntegrityError, match="receiver receipts are immutable"
    ):
        db.execute(statement)

    with sqlite3.connect(receiver) as db:
        assert db.execute(
            "SELECT payload_digest, receipt FROM receipts WHERE idempotency_key=?",
            ("key-1",),
        ).fetchone() == (digest, receipt)
        assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
