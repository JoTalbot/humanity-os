"""Protocol-state tests for the synthetic external anchor model."""
from __future__ import annotations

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
