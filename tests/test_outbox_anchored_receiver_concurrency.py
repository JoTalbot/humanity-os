"""Concurrent first-dispatch tests for the anchored receiver prototype."""
from __future__ import annotations

import multiprocessing
import threading
from concurrent.futures import ThreadPoolExecutor

from research_prototypes.outbox_anchored_receiver_coordinator import (
    AnchoredReceiverCoordinator,
)
from research_prototypes.outbox_durable_attempt_journal import (
    AttemptConflict,
    SQLiteAttemptJournal,
)
from research_prototypes.outbox_external_anchor import InMemoryMonotonicAnchor
from research_prototypes.outbox_fake_receiver import SQLiteFakeReceiver

KEY = b"anchored-coordinator-research-key"


def _append_first_attempt_in_process(database: str, gate, results) -> None:
    """Compete for the same empty->one journal transition in an OS process."""
    try:
        with SQLiteAttemptJournal(database, signing_key=KEY) as journal:
            gate.wait(timeout=20)
            journal.append_attempt(
                operation_id="operation-process-race",
                capability_revision="fake-provider-v1",
                transmitted_at_lower_epoch_seconds=100,
                transmitted_at_upper_epoch_seconds=101,
                max_inflight_commit_delay_seconds=5,
                max_replication_lag_seconds=3,
                clock_uncertainty_seconds=1,
                safety_margin_seconds=1,
                expected_attempt_count=0,
            )
        results.put("committed")
    except AttemptConflict:
        results.put("conflict")
    except Exception as exc:  # noqa: BLE001 - report child-process failures to the parent
        # This is a process boundary: preserve diagnostics before the parent checks exitcode.
        results.put(f"error:{type(exc).__name__}:{exc}")


def test_multiprocess_journal_cas_allows_exactly_one_first_attempt(tmp_path):
    """SQLite CAS is process-safe; this does not model a shared remote anchor."""
    database = tmp_path / "multiprocess-journal.sqlite"
    with SQLiteAttemptJournal(database, signing_key=KEY) as journal:
        journal.create_operation(
            "operation-process-race", "same-key", "payments:create"
        )

    context = multiprocessing.get_context("spawn")
    worker_count = 4
    gate = context.Barrier(worker_count)
    results = context.Queue()
    workers = [
        context.Process(
            target=_append_first_attempt_in_process,
            args=(str(database), gate, results),
        )
        for _ in range(worker_count)
    ]
    for worker in workers:
        worker.start()
    outcomes = [results.get(timeout=30) for _ in workers]
    for worker in workers:
        worker.join(timeout=30)
        assert worker.exitcode == 0

    assert outcomes.count("committed") == 1
    assert outcomes.count("conflict") == worker_count - 1
    assert not any(outcome.startswith("error:") for outcome in outcomes)

    with SQLiteAttemptJournal(database, signing_key=KEY) as journal:
        history = journal.load_history("operation-process-race")
        assert history.valid
        assert history.attempt_count == 1
        assert len(history.records) == 1
        assert history.records[0].attempt_index == 0


def test_concurrent_first_dispatch_reuses_one_prepared_attempt(tmp_path):
    journal_path = tmp_path / "journal.sqlite"
    receiver_path = tmp_path / "receiver.sqlite"
    anchor = InMemoryMonotonicAnchor()

    # Initialize all shared schema and create the operation before racing.
    journal = SQLiteAttemptJournal(journal_path, signing_key=KEY)
    receiver = SQLiteFakeReceiver(receiver_path)
    try:
        coordinator = AnchoredReceiverCoordinator(
            journal=journal, anchor=anchor, receiver=receiver
        )
        coordinator.create_operation(
            operation_id="operation-1",
            idempotency_key="same-key",
            scope_fingerprint="payments:create",
        )
    finally:
        receiver.close()
        journal.close()

    # Force both coordinators to observe the same generation-zero tuple.
    gate = threading.Barrier(2)
    gate_lock = threading.Lock()
    gated_threads = set()
    original_read = anchor.read

    def gated_read(operation_id):
        state = original_read(operation_id)
        thread_id = threading.get_ident()
        with gate_lock:
            first_read = thread_id not in gated_threads
            gated_threads.add(thread_id)
        if first_read:
            gate.wait(timeout=10)
        return state

    anchor.read = gated_read

    def dispatch():
        local_journal = SQLiteAttemptJournal(journal_path, signing_key=KEY)
        local_receiver = SQLiteFakeReceiver(receiver_path)
        try:
            local_coordinator = AnchoredReceiverCoordinator(
                journal=local_journal, anchor=anchor, receiver=local_receiver
            )
            return local_coordinator.dispatch_once(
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
        finally:
            local_receiver.close()
            local_journal.close()

    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            first, second = list(pool.map(lambda _: dispatch(), range(2)))
    finally:
        anchor.read = original_read

    assert first.receiver.effect_id == second.receiver.effect_id
    assert {first.attempt_index, second.attempt_index} == {0}
    assert anchor.read("operation-1").attempt_count == 1
    assert anchor.read("operation-1").chain_head == first.chain_head

    with SQLiteAttemptJournal(journal_path, signing_key=KEY) as final_journal:
        history = final_journal.load_history("operation-1")
        assert history.valid
        assert history.attempt_count == 1
        assert len(history.records) == 1
        assert history.records[0].attempt_index == 0

    with SQLiteFakeReceiver(receiver_path) as final_receiver:
        assert final_receiver.effect_count() == 1
