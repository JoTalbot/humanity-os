"""Ambiguous-response recovery tests for the research SQLite witness.

These tests model a committed CAS whose response is lost. They do not model
network consistency or an independent remote authority.
"""
from __future__ import annotations

import sqlite3

import pytest

from research_prototypes.outbox_sqlite_witness import (
    SQLiteFakeWitness,
    WitnessIntegrityError,
    WitnessRequestEquivocation,
    WitnessTuple,
)


def _successor(current: WitnessTuple, head: str) -> WitnessTuple:
    return WitnessTuple(
        incarnation_id=current.incarnation_id,
        epoch=current.epoch,
        generation=current.generation + 1,
        attempt_count=current.attempt_count + 1,
        chain_head=head,
    )


def test_lost_commit_response_resolves_by_replaying_same_request_after_restart(
    tmp_path,
) -> None:
    path = tmp_path / "lost-response.sqlite"
    request = {
        "operation_id": "op-ambiguous",
        "request_id": "stable-request-1",
        "payload_digest": "payload-sha256-a",
    }
    with SQLiteFakeWitness(path) as anchor:
        initial = anchor.create_operation(
            operation_id=request["operation_id"], incarnation_id="authority-a"
        )
        successor = _successor(initial, "a" * 64)
        committed = anchor.advance(
            operation_id=request["operation_id"],
            expected=initial,
            next_value=successor,
            request_id=request["request_id"],
            payload_digest=request["payload_digest"],
        )
        assert committed.replayed is False
        # Simulate transport failure after the transaction committed: caller
        # observes only a timeout, not the committed result.
        with pytest.raises(TimeoutError):
            raise TimeoutError("response_lost_after_commit")

    with SQLiteFakeWitness(path) as recovered_anchor:
        replay = recovered_anchor.advance(
            operation_id=request["operation_id"],
            expected=initial,
            next_value=successor,
            request_id=request["request_id"],
            payload_digest=request["payload_digest"],
        )
        assert replay.replayed is True
        assert replay == type(replay)(
            request_id=committed.request_id,
            request_digest=committed.request_digest,
            previous=committed.previous,
            current=committed.current,
            replayed=True,
        )
        assert recovered_anchor.read(request["operation_id"]) == successor


def test_lost_response_retry_with_changed_payload_is_equivocation(tmp_path) -> None:
    path = tmp_path / "lost-response-equivocation.sqlite"
    with SQLiteFakeWitness(path) as anchor:
        initial = anchor.create_operation(
            operation_id="op-equivocation", incarnation_id="authority-a"
        )
        successor = _successor(initial, "b" * 64)
        anchor.advance(
            operation_id="op-equivocation",
            expected=initial,
            next_value=successor,
            request_id="stable-request",
            payload_digest="original-payload",
        )

    with SQLiteFakeWitness(path) as recovered_anchor:
        with pytest.raises(
            WitnessRequestEquivocation,
            match="witness_request_payload_mismatch",
        ):
            recovered_anchor.advance(
                operation_id="op-equivocation",
                expected=initial,
                next_value=successor,
                request_id="stable-request",
                payload_digest="changed-payload",
            )
        assert recovered_anchor.read("op-equivocation") == successor
        assert not recovered_anchor._connection.in_transaction


def test_missing_request_result_after_ambiguous_commit_fails_closed(tmp_path) -> None:
    path = tmp_path / "missing-request-result.sqlite"
    with SQLiteFakeWitness(path) as anchor:
        initial = anchor.create_operation(
            operation_id="op-missing-result", incarnation_id="authority-a"
        )
        successor = _successor(initial, "c" * 64)
        anchor.advance(
            operation_id="op-missing-result",
            expected=initial,
            next_value=successor,
            request_id="stable-request",
            payload_digest="payload",
        )

    # Simulate an incomplete restore that retained current state but lost the
    # request-result row. This is corruption, not evidence the CAS did not run.
    with sqlite3.connect(path) as external:
        external.execute("DROP TRIGGER witness_requests_no_delete")
        external.execute(
            "DELETE FROM witness_requests WHERE operation_id = ? AND request_id = ?",
            ("op-missing-result", "stable-request"),
        )

    with pytest.raises(
        WitnessIntegrityError, match="witness_request_count_mismatch"
    ):
        SQLiteFakeWitness(path)
