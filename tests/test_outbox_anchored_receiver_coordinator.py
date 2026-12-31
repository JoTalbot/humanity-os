"""Cross-store crash-window tests for the research coordinator."""
from __future__ import annotations

import pytest

from research_prototypes.outbox_anchored_receiver_coordinator import (
    AnchoredReceiverCoordinator,
    ProtocolConflict,
)
from research_prototypes.outbox_bound_evidence_finality import classify_negative_lookup
from research_prototypes.outbox_durable_attempt_journal import SQLiteAttemptJournal
from research_prototypes.outbox_external_anchor import AnchorConflict, InMemoryMonotonicAnchor
from research_prototypes.outbox_fake_receiver import (
    SQLiteFakeReceiver,
    canonical_request_digest,
)

KEY = b"anchored-coordinator-research-key"


def _coordinator(tmp_path, *, fail_at=None):
    journal = SQLiteAttemptJournal(
        tmp_path / "journal.sqlite", signing_key=KEY
    )
    receiver = SQLiteFakeReceiver(tmp_path / "receiver.sqlite")
    anchor = InMemoryMonotonicAnchor()

    def failpoint(name):
        if name == fail_at:
            raise RuntimeError(f"injected:{name}")

    coordinator = AnchoredReceiverCoordinator(
        journal=journal,
        anchor=anchor,
        receiver=receiver,
        failpoint=failpoint if fail_at else None,
    )
    coordinator.create_operation(
        operation_id="operation-1",
        idempotency_key="same-key",
        scope_fingerprint="payments:create",
    )
    return journal, receiver, anchor, coordinator


def _dispatch(coordinator, *, request=None):
    return coordinator.dispatch_once(
        operation_id="operation-1",
        request=request if request is not None else {"amount": 17, "currency": "USD"},
        capability_revision="fake-provider-v1",
        transmitted_at_lower_epoch_seconds=100,
        transmitted_at_upper_epoch_seconds=101,
        max_inflight_commit_delay_seconds=5,
        max_replication_lag_seconds=3,
        clock_uncertainty_seconds=1,
        safety_margin_seconds=1,
    )


@pytest.mark.parametrize(
    "fail_at",
    [
        "after_request_binding",
        "after_local_prepare",
        "after_anchor_advance",
        "after_local_confirmation",
        "before_receiver",
        "after_receiver_commit",
    ],
)
def test_every_cross_store_crash_window_recovers_without_duplicate_effect(
    tmp_path, fail_at
):
    journal, receiver, anchor, coordinator = _coordinator(
        tmp_path, fail_at=fail_at
    )
    try:
        with pytest.raises(RuntimeError, match=f"injected:{fail_at}"):
            _dispatch(coordinator)

        # Reopen both local SQLite files to model process restart. The anchor
        # object is retained as the abstract independent authority.
        receiver.close()
        journal.close()
        journal = SQLiteAttemptJournal(
            tmp_path / "journal.sqlite", signing_key=KEY
        )
        receiver = SQLiteFakeReceiver(tmp_path / "receiver.sqlite")
        restarted = AnchoredReceiverCoordinator(
            journal=journal, anchor=anchor, receiver=receiver
        )
        with pytest.raises(ProtocolConflict, match="request_payload_mismatch"):
            _dispatch(restarted, request={"amount": 18, "currency": "USD"})
        assert receiver.effect_count() == (1 if fail_at == "after_receiver_commit" else 0)

        recovered = _dispatch(restarted)
        assert recovered.attempt_index == 0
        history = journal.load_history("operation-1")
        assert history.records[0].request_digest == canonical_request_digest(
            {"amount": 17, "currency": "USD"}
        )
        assert anchor.read("operation-1").attempt_count == 1
        assert receiver.effect_count() == 1

        replay = _dispatch(restarted)
        assert replay.receiver.replayed
        assert replay.receiver.effect_id == recovered.receiver.effect_id
        assert receiver.effect_count() == 1
    finally:
        receiver.close()
        journal.close()


def test_anchor_ahead_of_empty_local_history_fails_closed(tmp_path):
    journal, receiver, anchor, coordinator = _coordinator(tmp_path)
    try:
        prepared = journal.append_attempt(
            operation_id="operation-1",
            capability_revision="fake-provider-v1",
            transmitted_at_lower_epoch_seconds=100,
            transmitted_at_upper_epoch_seconds=101,
            max_inflight_commit_delay_seconds=5,
            max_replication_lag_seconds=3,
            clock_uncertainty_seconds=1,
            safety_margin_seconds=1,
        )
        history = journal.load_history("operation-1")
        anchor.advance(
            operation_id="operation-1",
            expected_generation=0,
            expected_count=0,
            expected_head="",
            new_count=1,
            new_head=history.chain_head,
            request_id="operation-1:0",
        )
        # Coordinated local rollback: delete row and restore local count/head.
        connection = journal._connection
        connection.execute("BEGIN IMMEDIATE")
        connection.execute(
            "DELETE FROM outbox_attempt_records WHERE operation_id = ?",
            ("operation-1",),
        )
        connection.execute(
            """
            UPDATE outbox_attempt_operations
            SET attempt_count = 0, chain_head = ''
            WHERE operation_id = ?
            """,
            ("operation-1",),
        )
        connection.commit()

        with pytest.raises(
            ProtocolConflict, match="anchor_ahead_of_empty_local_history"
        ):
            _dispatch(coordinator)
        assert receiver.effect_count() == 0
        assert anchor.read("operation-1").chain_head == history.chain_head
        assert prepared.attempt_index == 0
    finally:
        receiver.close()
        journal.close()


def test_changed_payload_after_receiver_commit_is_rejected(tmp_path):
    journal, receiver, anchor, coordinator = _coordinator(tmp_path)
    try:
        result = _dispatch(coordinator)
        with pytest.raises(ProtocolConflict, match="request_payload_mismatch"):
            coordinator.dispatch_once(
                operation_id="operation-1",
                request={"amount": 18, "currency": "USD"},
                capability_revision="fake-provider-v1",
                transmitted_at_lower_epoch_seconds=100,
                transmitted_at_upper_epoch_seconds=101,
                max_inflight_commit_delay_seconds=5,
                max_replication_lag_seconds=3,
                clock_uncertainty_seconds=1,
                safety_margin_seconds=1,
            )
        assert receiver.effect_count() == 1
        assert anchor.read("operation-1").chain_head == result.chain_head
    finally:
        receiver.close()
        journal.close()



def test_interrupted_operation_creation_resumes_without_identity_change(tmp_path):
    journal = SQLiteAttemptJournal(tmp_path / "journal.sqlite", signing_key=KEY)
    receiver = SQLiteFakeReceiver(tmp_path / "receiver.sqlite")
    anchor = InMemoryMonotonicAnchor()

    def fail_after_journal_create(name):
        if name == "after_journal_operation_create":
            raise RuntimeError("injected:after_journal_operation_create")

    interrupted = AnchoredReceiverCoordinator(
        journal=journal, anchor=anchor, receiver=receiver,
        failpoint=fail_after_journal_create,
    )
    try:
        with pytest.raises(RuntimeError, match="injected:after_journal_operation_create"):
            interrupted.create_operation(
                operation_id="operation-1",
                idempotency_key="same-key",
                scope_fingerprint="payments:create",
            )
        assert journal.load_history("operation-1").valid
        with pytest.raises(AnchorConflict, match="operation_not_found"):
            anchor.read("operation-1")

        journal.close()
        journal = SQLiteAttemptJournal(tmp_path / "journal.sqlite", signing_key=KEY)
        resumed = AnchoredReceiverCoordinator(
            journal=journal, anchor=anchor, receiver=receiver
        )
        resumed.create_operation(
            operation_id="operation-1",
            idempotency_key="same-key",
            scope_fingerprint="payments:create",
        )
        result = _dispatch(resumed)
        assert result.attempt_index == 0
        assert receiver.effect_count() == 1
    finally:
        receiver.close()
        journal.close()


def test_operation_creation_rejects_conflicting_existing_anchor(tmp_path):
    journal = SQLiteAttemptJournal(tmp_path / "journal.sqlite", signing_key=KEY)
    receiver = SQLiteFakeReceiver(tmp_path / "receiver.sqlite")
    anchor = InMemoryMonotonicAnchor()
    anchor.create(
        operation_id="operation-1",
        idempotency_key_fingerprint="0" * 64,
        scope_fingerprint="payments:create",
    )
    coordinator = AnchoredReceiverCoordinator(
        journal=journal, anchor=anchor, receiver=receiver
    )
    try:
        with pytest.raises(
            ProtocolConflict, match="anchor_operation_identity_or_state_mismatch"
        ):
            coordinator.create_operation(
                operation_id="operation-1",
                idempotency_key="same-key",
                scope_fingerprint="payments:create",
            )
        assert journal.load_history("operation-1").valid
        assert receiver.effect_count() == 0
        assert anchor.read("operation-1").idempotency_key_fingerprint == "0" * 64
    finally:
        receiver.close()
        journal.close()

def test_multiple_attempt_history_requires_reconciliation_before_receiver_call(tmp_path):
    journal, receiver, anchor, coordinator = _coordinator(tmp_path)
    try:
        request = {"amount": 17, "currency": "USD"}
        digest = canonical_request_digest(request)
        coordinator._bind_request("operation-1", digest)
        first = journal.append_attempt(
            operation_id="operation-1",
            capability_revision="fake-provider-v1",
            transmitted_at_lower_epoch_seconds=100,
            transmitted_at_upper_epoch_seconds=101,
            max_inflight_commit_delay_seconds=5,
            max_replication_lag_seconds=3,
            clock_uncertainty_seconds=1,
            safety_margin_seconds=1,
            request_digest=digest,
            expected_attempt_count=0,
        )
        second = journal.append_attempt(
            operation_id="operation-1",
            capability_revision="fake-provider-v1",
            transmitted_at_lower_epoch_seconds=111,
            transmitted_at_upper_epoch_seconds=112,
            max_inflight_commit_delay_seconds=5,
            max_replication_lag_seconds=3,
            clock_uncertainty_seconds=1,
            safety_margin_seconds=1,
            request_digest=digest,
            expected_attempt_count=1,
        )

        with pytest.raises(
            ProtocolConflict, match="multiple_attempts_require_provider_reconciliation"
        ):
            _dispatch(coordinator, request=request)

        history = journal.load_history("operation-1")
        assert history.valid
        assert history.attempt_count == 2
        assert [record.attempt_index for record in history.records] == [0, 1]
        assert first.attempt_index == 0
        assert second.attempt_index == 1
        assert anchor.read("operation-1").attempt_count == 0
        assert receiver.effect_count() == 0
    finally:
        receiver.close()
        journal.close()


def test_multiple_attempt_history_survives_journal_reopen_and_recomputes_finality(tmp_path):
    """Persisted count/head, not a caller default, gates finality after restart."""
    database = tmp_path / "journal.sqlite"
    journal = SQLiteAttemptJournal(database, signing_key=KEY)
    receiver = SQLiteFakeReceiver(tmp_path / "receiver.sqlite")
    anchor = InMemoryMonotonicAnchor()
    coordinator = AnchoredReceiverCoordinator(journal=journal, anchor=anchor, receiver=receiver)
    request = {"amount": 17, "currency": "USD"}
    digest = canonical_request_digest(request)
    try:
        coordinator.create_operation(operation_id="operation-1", idempotency_key="same-key", scope_fingerprint="payments:create")
        coordinator._bind_request("operation-1", digest)
        first = journal.append_attempt(operation_id="operation-1", capability_revision="fake-provider-v1", transmitted_at_lower_epoch_seconds=100, transmitted_at_upper_epoch_seconds=101, max_inflight_commit_delay_seconds=5, max_replication_lag_seconds=3, clock_uncertainty_seconds=1, safety_margin_seconds=1, request_digest=digest, expected_attempt_count=0)
        second = journal.append_attempt(operation_id="operation-1", capability_revision="fake-provider-v1", transmitted_at_lower_epoch_seconds=111, transmitted_at_upper_epoch_seconds=112, max_inflight_commit_delay_seconds=5, max_replication_lag_seconds=3, clock_uncertainty_seconds=1, safety_margin_seconds=1, request_digest=digest, expected_attempt_count=1)
        expected_head = journal.load_history("operation-1").chain_head
        assert expected_head
        journal.close()
        journal = SQLiteAttemptJournal(database, signing_key=KEY)
        recovered = journal.load_history("operation-1")
        assert recovered.valid and recovered.attempt_count == 2
        assert recovered.chain_head == expected_head
        assert [record.attempt_index for record in recovered.records] == [0, 1]
        assert recovered.records == (first, second)
        decision = classify_negative_lookup(recovered.records, signing_key=KEY, expected_operation_id="operation-1", expected_idempotency_key="same-key", expected_scope_fingerprint="payments:create", expected_attempt_count=recovered.attempt_count, expected_chain_head=recovered.chain_head, lookup_time_lower_epoch_seconds=122, lookup_time_upper_epoch_seconds=123, minimum_receipt_retention_seconds=60)
        assert decision.state == "proven_not_applied" and decision.may_replay_same_key
        restarted = AnchoredReceiverCoordinator(journal=journal, anchor=anchor, receiver=receiver)
        with pytest.raises(ProtocolConflict, match="multiple_attempts_require_provider_reconciliation"):
            _dispatch(restarted, request=request)
        assert receiver.effect_count() == 0
    finally:
        receiver.close()
        journal.close()


def test_reopened_journal_rejects_partial_attempt_history_truncation(tmp_path):
    database = tmp_path / "journal.sqlite"
    journal, receiver, _anchor, coordinator = _coordinator(tmp_path)
    try:
        digest = canonical_request_digest({"amount": 17, "currency": "USD"})
        coordinator._bind_request("operation-1", digest)
        for index, sent_at in enumerate((100, 111)):
            journal.append_attempt(operation_id="operation-1", capability_revision="fake-provider-v1", transmitted_at_lower_epoch_seconds=sent_at, transmitted_at_upper_epoch_seconds=sent_at + 1, max_inflight_commit_delay_seconds=5, max_replication_lag_seconds=3, clock_uncertainty_seconds=1, safety_margin_seconds=1, request_digest=digest, expected_attempt_count=index)
        journal.close()
        journal = SQLiteAttemptJournal(database, signing_key=KEY)
        journal._connection.execute("DELETE FROM outbox_attempt_records WHERE operation_id = ? AND attempt_index = 1", ("operation-1",))
        journal.close()
        journal = SQLiteAttemptJournal(database, signing_key=KEY)
        recovered = journal.load_history("operation-1")
        assert not recovered.valid and recovered.reason == "attempt_count_mismatch"
        assert recovered.records == ()
    finally:
        receiver.close()
        journal.close()



def test_full_database_restore_behind_surviving_anchor_fails_closed(tmp_path):
    """A stale whole-file backup must not authorize a second receiver call."""
    import sqlite3

    database = tmp_path / "journal.sqlite"
    stale_backup = tmp_path / "journal-before-attempt.sqlite"
    journal, receiver, anchor, coordinator = _coordinator(tmp_path)
    try:
        # Capture a consistent pre-dispatch image of the entire SQLite DB,
        # including identity and request-binding tables.
        with sqlite3.connect(database) as source, sqlite3.connect(stale_backup) as target:
            source.backup(target)

        first = _dispatch(coordinator)
        assert receiver.effect_count() == 1
        assert anchor.read("operation-1").chain_head == first.chain_head

        # Simulate restoring the complete old DB while the independent anchor
        # and receiver retain their newer state.
        journal.close()
        with sqlite3.connect(stale_backup) as source, sqlite3.connect(database) as target:
            source.backup(target)
        journal = SQLiteAttemptJournal(database, signing_key=KEY)
        restarted = AnchoredReceiverCoordinator(
            journal=journal, anchor=anchor, receiver=receiver
        )

        receiver_calls = []
        original_apply = receiver.apply

        def track_apply(**kwargs):
            receiver_calls.append(kwargs)
            return original_apply(**kwargs)

        receiver.apply = track_apply
        with pytest.raises(
            ProtocolConflict, match="anchor_ahead_of_empty_local_history"
        ):
            _dispatch(restarted)

        assert receiver_calls == []
        assert receiver.effect_count() == 1
        assert anchor.read("operation-1").chain_head == first.chain_head
        assert journal.load_history("operation-1").attempt_count == 0
    finally:
        receiver.close()
        journal.close()


def test_dispatch_uses_frozen_request_when_caller_mutates_nested_payload(tmp_path):
    journal = SQLiteAttemptJournal(tmp_path / "journal.sqlite", signing_key=KEY)
    receiver = SQLiteFakeReceiver(tmp_path / "receiver.sqlite")
    anchor = InMemoryMonotonicAnchor()
    request = {"amount": 17, "metadata": {"labels": ["original"]}}

    def mutate_after_binding(name):
        if name == "after_request_binding":
            request["amount"] = 99
            request["metadata"]["labels"].append("mutated")

    coordinator = AnchoredReceiverCoordinator(
        journal=journal,
        anchor=anchor,
        receiver=receiver,
        failpoint=mutate_after_binding,
    )
    coordinator.create_operation(
        operation_id="operation-1",
        idempotency_key="same-key",
        scope_fingerprint="payments:create",
    )
    try:
        result = _dispatch(coordinator, request=request)
        assert result.receiver.replayed is False
        assert receiver.effect_count() == 1

        history = journal.load_history("operation-1")
        original = {"amount": 17, "metadata": {"labels": ["original"]}}
        assert history.records[0].request_digest == canonical_request_digest(original)

        # A retry with the originally bound payload is a replay, while the
        # caller-mutated object cannot silently become the receiver's payload.
        coordinator.failpoint = None
        replay = _dispatch(coordinator, request=original)
        assert replay.receiver.replayed is True
        with pytest.raises(ProtocolConflict, match="request_payload_mismatch"):
            _dispatch(coordinator, request=request)
        assert receiver.effect_count() == 1
    finally:
        receiver.close()
        journal.close()


def test_concurrent_operation_creation_reuses_identical_winner(tmp_path):
    """A concurrent identical create is resumed, not surfaced as a DB error."""
    import threading
    from concurrent.futures import ThreadPoolExecutor

    database = tmp_path / "journal.sqlite"
    journal_a = SQLiteAttemptJournal(database, signing_key=KEY)
    journal_b = SQLiteAttemptJournal(database, signing_key=KEY)
    receiver = SQLiteFakeReceiver(tmp_path / "receiver.sqlite")
    anchor = InMemoryMonotonicAnchor()
    create_barrier = threading.Barrier(2)

    for journal in (journal_a, journal_b):
        original_create = journal.create_operation

        def synchronized_create(
            operation_id, idempotency_key, scope_fingerprint,
            *, _original=original_create,
        ):
            create_barrier.wait(timeout=5)
            return _original(operation_id, idempotency_key, scope_fingerprint)

        journal.create_operation = synchronized_create

    # The fake anchor is deliberately serialized here: this test targets the
    # SQLite operation-identity creation race, not anchor implementation
    # thread-safety.
    anchor_create_lock = threading.Lock()
    original_anchor_create = anchor.create

    def serialized_anchor_create(**kwargs):
        with anchor_create_lock:
            return original_anchor_create(**kwargs)

    anchor.create = serialized_anchor_create
    coordinators = (
        AnchoredReceiverCoordinator(journal=journal_a, anchor=anchor, receiver=receiver),
        AnchoredReceiverCoordinator(journal=journal_b, anchor=anchor, receiver=receiver),
    )

    try:
        with ThreadPoolExecutor(max_workers=2) as executor:
            futures = [
                executor.submit(
                    coordinator.create_operation,
                    operation_id="operation-1",
                    idempotency_key="same-key",
                    scope_fingerprint="payments:create",
                )
                for coordinator in coordinators
            ]
            for future in futures:
                future.result(timeout=10)

        for journal in (journal_a, journal_b):
            history = journal.load_history("operation-race")
            assert history.valid
            assert history.idempotency_key == "same-key"
            assert history.scope_fingerprint == "payments:create"
            assert history.attempt_count == 0
            assert history.records == ()
        state = anchor.read("operation-1")
        assert state.generation == 0
        assert state.attempt_count == 0
        assert state.chain_head == ""
        assert receiver.effect_count() == 0
    finally:
        receiver.close()
        journal_a.close()
        journal_b.close()



def test_os_process_exit_after_coordinator_receiver_commit_replays_same_effect(
    tmp_path,
):
    """A real child-process exit after receiver COMMIT is recovered by retry."""
    import hashlib
    import subprocess
    import sys
    from pathlib import Path

    journal_path = tmp_path / "journal-process-crash.sqlite"
    receiver_path = tmp_path / "receiver-process-crash.sqlite"
    script = """
import os
import sys
from research_prototypes.outbox_anchored_receiver_coordinator import (
    AnchoredReceiverCoordinator,
)
from research_prototypes.outbox_durable_attempt_journal import SQLiteAttemptJournal
from research_prototypes.outbox_external_anchor import InMemoryMonotonicAnchor
from research_prototypes.outbox_fake_receiver import SQLiteFakeReceiver

def terminate_after_receiver_commit(name):
    if name == "after_receiver_commit":
        os._exit(79)

with SQLiteAttemptJournal(
    sys.argv[1], signing_key=b"anchored-coordinator-research-key"
) as journal:
    with SQLiteFakeReceiver(sys.argv[2]) as receiver:
        anchor = InMemoryMonotonicAnchor()
        coordinator = AnchoredReceiverCoordinator(
            journal=journal,
            anchor=anchor,
            receiver=receiver,
            failpoint=terminate_after_receiver_commit,
        )
        coordinator.create_operation(
            operation_id="operation-1",
            idempotency_key="same-key",
            scope_fingerprint="payments:create",
        )
        coordinator.dispatch_once(
            operation_id="operation-1",
            request={"amount": 17, "currency": "USD"},
            capability_revision="fake-provider-v1",
            transmitted_at_lower_epoch_seconds=100,
            transmitted_at_upper_epoch_seconds=101,
            max_inflight_commit_delay_seconds=5,
            max_replication_lag_seconds=3,
            clock_uncertainty_seconds=1,
            safety_margin_seconds=1,
        )
raise SystemExit(81)
"""
    completed = subprocess.run(
        [sys.executable, "-c", script, str(journal_path), str(receiver_path)],
        cwd=Path(__file__).resolve().parents[1],
        check=False,
    )
    assert completed.returncode == 79

    journal = SQLiteAttemptJournal(journal_path, signing_key=KEY)
    receiver = SQLiteFakeReceiver(receiver_path)
    anchor = InMemoryMonotonicAnchor()
    try:
        history = journal.load_history("operation-1")
        assert history.valid
        assert history.attempt_count == 1
        # The in-memory anchor is deliberately reconstructed from the
        # surviving journal tuple. This tests process death/replay across the
        # two SQLite files, not independent anchor durability or rollback.
        anchor.create(
            operation_id="operation-1",
            idempotency_key_fingerprint=hashlib.sha256(b"same-key").hexdigest(),
            scope_fingerprint="payments:create",
        )
        anchor.advance(
            operation_id="operation-1",
            expected_generation=0,
            expected_count=0,
            expected_head="",
            new_count=1,
            new_head=history.chain_head,
            request_id="operation-1:0",
        )
        restarted = AnchoredReceiverCoordinator(
            journal=journal, anchor=anchor, receiver=receiver
        )
        recovered = _dispatch(restarted)
        assert recovered.attempt_index == 0
        assert recovered.receiver.replayed
        assert receiver.effect_count() == 1
        replay = _dispatch(restarted)
        assert replay.receiver.replayed
        assert replay.receiver.effect_id == recovered.receiver.effect_id
        assert receiver.effect_count() == 1
    finally:
        receiver.close()
        journal.close()



def test_concurrent_dispatch_reconciles_same_anchor_cas_and_receiver_effect(tmp_path):
    """Two coordinators converge on one anchored attempt and one fake effect."""
    import threading
    from concurrent.futures import ThreadPoolExecutor

    journal_path = tmp_path / "journal-concurrent-dispatch.sqlite"
    receiver_path = tmp_path / "receiver-concurrent-dispatch.sqlite"
    journal_a = SQLiteAttemptJournal(journal_path, signing_key=KEY)
    journal_b = SQLiteAttemptJournal(journal_path, signing_key=KEY)
    receiver_a = SQLiteFakeReceiver(receiver_path)
    receiver_b = SQLiteFakeReceiver(receiver_path)
    anchor = InMemoryMonotonicAnchor()
    coordinator_a = AnchoredReceiverCoordinator(
        journal=journal_a, anchor=anchor, receiver=receiver_a
    )
    coordinator_a.create_operation(
        operation_id="operation-race",
        idempotency_key="same-key",
        scope_fingerprint="payments:create",
    )
    coordinator_b = AnchoredReceiverCoordinator(
        journal=journal_b, anchor=anchor, receiver=receiver_b
    )

    advance_barrier = threading.Barrier(2)
    original_advance = anchor.advance

    def synchronized_advance(**kwargs):
        # Both callers have prepared the same immutable journal record and
        # observed the same predecessor tuple before either CAS is applied.
        advance_barrier.wait(timeout=5)
        return original_advance(**kwargs)

    anchor.advance = synchronized_advance
    try:
        with ThreadPoolExecutor(max_workers=2) as executor:
            futures = [
                executor.submit(_dispatch, coordinator_a),
                executor.submit(_dispatch, coordinator_b),
            ]
            results = [future.result(timeout=15) for future in futures]

        assert {result.attempt_index for result in results} == {0}
        assert results[0].chain_head == results[1].chain_head
        assert results[0].receiver.effect_id == results[1].receiver.effect_id
        assert anchor.read("operation-race").attempt_count == 1
        assert anchor.read("operation-race").chain_head == results[0].chain_head
        assert receiver_a.effect_count() == 1
        assert receiver_b.effect_count() == 1
    finally:
        receiver_a.close()
        receiver_b.close()
        journal_a.close()
        journal_b.close()



def test_anchor_commit_with_lost_response_recovers_from_observed_success(tmp_path):
    """A CAS may commit even when its response is lost; retry must observe it."""
    journal, receiver, anchor, coordinator = _coordinator(tmp_path)
    original_advance = anchor.advance

    def commit_then_lose_response(**kwargs):
        original_advance(**kwargs)
        raise TimeoutError("anchor_response_lost_after_commit")

    anchor.advance = commit_then_lose_response
    try:
        with pytest.raises(TimeoutError, match="anchor_response_lost_after_commit"):
            _dispatch(coordinator)
        assert anchor.read("operation-1").attempt_count == 1
        assert receiver.effect_count() == 0

        receiver.close()
        journal.close()
        journal = SQLiteAttemptJournal(tmp_path / "journal.sqlite", signing_key=KEY)
        receiver = SQLiteFakeReceiver(tmp_path / "receiver.sqlite")
        recovered = AnchoredReceiverCoordinator(
            journal=journal, anchor=anchor, receiver=receiver
        )
        # The persisted anchor tuple is already the exact successor, so
        # recovery must confirm it rather than trying a second advancement.
        result = _dispatch(recovered)
        assert result.attempt_index == 0
        assert anchor.read("operation-1").attempt_count == 1
        assert receiver.effect_count() == 1
    finally:
        receiver.close()
        journal.close()


def test_anchor_timeout_before_commit_retries_same_cas_after_restart(tmp_path):
    """A timeout before commit leaves the predecessor and permits the same CAS."""
    journal, receiver, anchor, coordinator = _coordinator(tmp_path)
    original_advance = anchor.advance

    def lose_request_before_commit(**kwargs):
        raise TimeoutError("anchor_request_outcome_unknown")

    anchor.advance = lose_request_before_commit
    try:
        with pytest.raises(TimeoutError, match="anchor_request_outcome_unknown"):
            _dispatch(coordinator)
        assert anchor.read("operation-1").attempt_count == 0
        assert receiver.effect_count() == 0

        receiver.close()
        journal.close()
        journal = SQLiteAttemptJournal(tmp_path / "journal.sqlite", signing_key=KEY)
        receiver = SQLiteFakeReceiver(tmp_path / "receiver.sqlite")
        anchor.advance = original_advance
        recovered = AnchoredReceiverCoordinator(
            journal=journal, anchor=anchor, receiver=receiver
        )
        result = _dispatch(recovered)
        assert result.attempt_index == 0
        assert anchor.read("operation-1").attempt_count == 1
        assert receiver.effect_count() == 1
    finally:
        receiver.close()
        journal.close()
