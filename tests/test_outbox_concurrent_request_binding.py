"""Concurrent request-binding race tests for the research coordinator."""
from __future__ import annotations

import json
import threading
from concurrent.futures import ThreadPoolExecutor

from research_prototypes.outbox_anchored_receiver_coordinator import (
    AnchoredReceiverCoordinator,
    ProtocolConflict,
)
from research_prototypes.outbox_durable_attempt_journal import SQLiteAttemptJournal
from research_prototypes.outbox_external_anchor import InMemoryMonotonicAnchor
from research_prototypes.outbox_fake_receiver import SQLiteFakeReceiver, canonical_request_digest

KEY = b"anchored-coordinator-research-key"


def _dispatch(coordinator, request):
    return coordinator.dispatch_once(
        operation_id="operation-race",
        request=request,
        capability_revision="fake-provider-v1",
        transmitted_at_lower_epoch_seconds=100,
        transmitted_at_upper_epoch_seconds=101,
        max_inflight_commit_delay_seconds=5,
        max_replication_lag_seconds=3,
        clock_uncertainty_seconds=1,
        safety_margin_seconds=1,
    )


def test_concurrent_different_requests_bind_exactly_one_payload(tmp_path):
    """A losing request must not reach the receiver or replace the winner."""
    journal_path = tmp_path / "journal.sqlite"
    receiver_path = tmp_path / "receiver.sqlite"
    anchor = InMemoryMonotonicAnchor()

    initial_journal = SQLiteAttemptJournal(journal_path, signing_key=KEY)
    initial_receiver = SQLiteFakeReceiver(receiver_path)
    try:
        initial = AnchoredReceiverCoordinator(
            journal=initial_journal, anchor=anchor, receiver=initial_receiver
        )
        initial.create_operation(
            operation_id="operation-race",
            idempotency_key="stable-key",
            scope_fingerprint="payments:create",
        )
    finally:
        initial_receiver.close()
        initial_journal.close()

    barrier = threading.Barrier(2)

    def run(request):
        journal = SQLiteAttemptJournal(journal_path, signing_key=KEY)
        receiver = SQLiteFakeReceiver(receiver_path)
        try:
            original_bind = journal.bind_request_digest

            def synchronized_bind(operation_id, request_digest):
                barrier.wait(timeout=10)
                return original_bind(operation_id, request_digest)

            journal.bind_request_digest = synchronized_bind
            coordinator = AnchoredReceiverCoordinator(
                journal=journal, anchor=anchor, receiver=receiver
            )
            try:
                result = _dispatch(coordinator, request)
                return ("committed", request, result)
            except ProtocolConflict as exc:
                return ("rejected", request, str(exc))
        finally:
            receiver.close()
            journal.close()

    requests = [
        {"amount": 17, "currency": "USD"},
        {"amount": 29, "currency": "USD"},
    ]
    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(run, requests))

    committed = [item for item in outcomes if item[0] == "committed"]
    rejected = [item for item in outcomes if item[0] == "rejected"]
    assert len(committed) == 1
    assert len(rejected) == 1
    assert rejected[0][2] == "request_payload_mismatch"

    winner_request = committed[0][1]
    winner_digest = canonical_request_digest(winner_request)
    with SQLiteAttemptJournal(journal_path, signing_key=KEY) as journal:
        history = journal.load_history("operation-race")
        assert history.valid
        assert history.attempt_count == 1
        assert history.records[0].request_digest == winner_digest

    with SQLiteFakeReceiver(receiver_path) as receiver:
        assert receiver.effect_count() == 1
        persisted = receiver.inspect_effect(
            scope="payments:create", idempotency_key="stable-key"
        )
        assert persisted is not None
        persisted_digest, persisted_payload = persisted
        assert persisted_digest == winner_digest
        assert json.loads(persisted_payload) == winner_request


def _bind_request_in_process(journal_path, request_digest, barrier, results):
    journal = SQLiteAttemptJournal(journal_path, signing_key=KEY)
    try:
        barrier.wait(timeout=15)
        try:
            journal.bind_request_digest("operation-process-race", request_digest)
        except ValueError as exc:
            results.put(("rejected", str(exc)))
        else:
            results.put(("bound", request_digest))
    finally:
        journal.close()


def test_concurrent_different_requests_bind_exactly_one_payload_across_processes(
    tmp_path,
):
    """Independent processes serialize the immutable request-binding CAS."""
    import multiprocessing

    journal_path = tmp_path / "journal-process.sqlite"
    with SQLiteAttemptJournal(journal_path, signing_key=KEY) as journal:
        journal.create_operation(
            "operation-process-race",
            "stable-process-key",
            "payments:create",
        )

    context = multiprocessing.get_context("spawn")
    barrier = context.Barrier(2)
    results = context.Queue()
    digests = [
        canonical_request_digest({"amount": 17, "currency": "USD"}),
        canonical_request_digest({"amount": 29, "currency": "USD"}),
    ]
    processes = [
        context.Process(
            target=_bind_request_in_process,
            args=(str(journal_path), digest, barrier, results),
        )
        for digest in digests
    ]
    for process in processes:
        process.start()
    for process in processes:
        process.join(timeout=25)
    for process in processes:
        if process.is_alive():
            process.terminate()
            process.join(timeout=5)
        assert process.exitcode == 0

    outcomes = [results.get(timeout=5) for _ in processes]
    assert sorted(outcome[0] for outcome in outcomes) == ["bound", "rejected"]
    assert [outcome[1] for outcome in outcomes if outcome[0] == "rejected"] == [
        "request_payload_mismatch"
    ]

    winner_digest = next(value for kind, value in outcomes if kind == "bound")
    loser_digest = next(
        digest for digest in digests if digest != winner_digest
    )
    with SQLiteAttemptJournal(journal_path, signing_key=KEY) as journal:
        journal.bind_request_digest("operation-process-race", winner_digest)
        try:
            journal.bind_request_digest("operation-process-race", loser_digest)
        except ValueError as exc:
            assert str(exc) == "request_payload_mismatch"
        else:
            raise AssertionError("a different payload replaced the process winner")

