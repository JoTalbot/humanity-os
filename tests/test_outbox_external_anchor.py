"""Protocol-state tests for the synthetic external anchor model."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from threading import Event, Lock

import pytest

from research_prototypes.outbox_external_anchor import (
    AnchorConflict,
    InMemoryMonotonicAnchor,
    RequestIdConflict,
)

HEAD_A = "a" * 64
HEAD_B = "b" * 64


def _anchor() -> InMemoryMonotonicAnchor:
    anchor = InMemoryMonotonicAnchor()
    anchor.create(
        operation_id="op-1",
        idempotency_key_fingerprint="key-fingerprint",
        scope_fingerprint="scope-a",
    )
    return anchor


def _advance(anchor: InMemoryMonotonicAnchor, *, request_id: str = "req-1"):
    return anchor.advance(
        operation_id="op-1",
        expected_generation=0,
        expected_count=0,
        expected_head="",
        new_count=1,
        new_head=HEAD_A,
        request_id=request_id,
    )


def test_compare_and_advance_is_monotonic_and_atomic() -> None:
    anchor = _anchor()
    result = _advance(anchor)
    assert result.state.generation == 1
    assert result.state.attempt_count == 1
    assert result.state.chain_head == HEAD_A
    assert not result.replayed_request
    assert anchor.read("op-1") == result.state


def test_lost_response_retry_returns_original_outcome_without_double_advance() -> None:
    anchor = _anchor()
    committed = _advance(anchor)
    # Simulate the caller losing the response after the authority committed.
    retried = _advance(anchor)
    assert retried.replayed_request
    assert retried.state == committed.state
    assert anchor.read("op-1").generation == 1


def test_same_request_id_with_different_payload_fails_closed() -> None:
    anchor = _anchor()
    _advance(anchor)
    with pytest.raises(RequestIdConflict, match="request_id_payload_mismatch"):
        anchor.advance(
            operation_id="op-1",
            expected_generation=0,
            expected_count=0,
            expected_head="",
            new_count=1,
            new_head=HEAD_B,
            request_id="req-1",
        )


def test_stale_writer_and_generation_regression_are_rejected() -> None:
    anchor = _anchor()
    _advance(anchor)
    with pytest.raises(AnchorConflict, match="compare_and_advance_conflict"):
        anchor.advance(
            operation_id="op-1",
            expected_generation=0,
            expected_count=0,
            expected_head="",
            new_count=1,
            new_head=HEAD_B,
            request_id="stale-writer",
        )


def test_count_must_advance_exactly_once() -> None:
    anchor = _anchor()
    with pytest.raises(AnchorConflict, match="attempt_count_must_advance_by_one"):
        anchor.advance(
            operation_id="op-1",
            expected_generation=0,
            expected_count=0,
            expected_head="",
            new_count=2,
            new_head=HEAD_A,
            request_id="skip-count",
        )


def test_duplicate_operation_creation_is_rejected() -> None:
    anchor = _anchor()
    with pytest.raises(AnchorConflict, match="operation_already_exists"):
        anchor.create(
            operation_id="op-1",
            idempotency_key_fingerprint="other-key",
            scope_fingerprint="scope-a",
        )


def test_competing_writers_cannot_both_commit_from_the_same_expected_tuple(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    anchor = _anchor()
    first_read = Event()
    second_read = Event()
    second_started = Event()
    release_first = Event()
    read_count = 0
    read_count_lock = Lock()
    original_read = anchor.read

    def controlled_read(operation_id: str):
        nonlocal read_count
        with read_count_lock:
            read_count += 1
            ordinal = read_count
        if ordinal == 1:
            first_read.set()
            if not release_first.wait(timeout=3):
                raise TimeoutError("test did not release first writer")
        elif ordinal == 2:
            second_read.set()
        return original_read(operation_id)

    monkeypatch.setattr(anchor, "read", controlled_read)

    def advance_second():
        second_started.set()
        return anchor.advance(
            operation_id="op-1",
            expected_generation=0,
            expected_count=0,
            expected_head="",
            new_count=1,
            new_head=HEAD_B,
            request_id="req-second",
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(_advance, anchor, request_id="req-first")
        assert first_read.wait(timeout=2)
        second = pool.submit(advance_second)
        try:
            assert second_started.wait(timeout=2)
            # The first transition is deliberately paused after reading the
            # expected tuple. The second must not reach its own read until the
            # first has atomically stored state and its request result.
            assert not second_read.wait(timeout=0.1)
        finally:
            release_first.set()

        committed = first.result(timeout=2)
        with pytest.raises(AnchorConflict, match="compare_and_advance_conflict"):
            second.result(timeout=2)

    assert committed.state.generation == 1
    assert committed.state.attempt_count == 1
    assert committed.state.chain_head == HEAD_A
    assert anchor.read("op-1") == committed.state
