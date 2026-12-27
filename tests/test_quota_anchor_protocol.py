from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest

from research_prototypes.quota_anchor_protocol import (
    AnchorConflict,
    AnchorSnapshot,
    InMemoryMonotonicAnchor,
    reconcile_local_history,
)


def test_anchor_advances_with_compare_and_swap():
    anchor = InMemoryMonotonicAnchor()
    genesis = anchor.snapshot

    advanced = anchor.compare_and_swap(
        operation_id="append-1",
        expected=genesis,
        new_sequence=3,
        new_digest="a" * 64,
    )

    assert advanced == AnchorSnapshot(3, "a" * 64, 1)


def test_exact_retry_after_lost_response_is_idempotent():
    anchor = InMemoryMonotonicAnchor()
    genesis = anchor.snapshot
    first = anchor.compare_and_swap(
        operation_id="append-1",
        expected=genesis,
        new_sequence=2,
        new_digest="b" * 64,
    )

    retried = anchor.compare_and_swap(
        operation_id="append-1",
        expected=genesis,
        new_sequence=2,
        new_digest="b" * 64,
    )

    assert retried == first
    assert retried.revision == 1


def test_operation_id_cannot_be_reused_for_a_different_target():
    anchor = InMemoryMonotonicAnchor()
    genesis = anchor.snapshot
    anchor.compare_and_swap(
        operation_id="append-1",
        expected=genesis,
        new_sequence=2,
        new_digest="b" * 64,
    )

    with pytest.raises(AnchorConflict, match="operation id reused"):
        anchor.compare_and_swap(
            operation_id="append-1",
            expected=genesis,
            new_sequence=3,
            new_digest="c" * 64,
        )


def test_different_operation_cannot_claim_same_target_after_lost_response():
    anchor = InMemoryMonotonicAnchor()
    stale = anchor.snapshot
    anchor.compare_and_swap(
        operation_id="append-1",
        expected=stale,
        new_sequence=2,
        new_digest="b" * 64,
    )

    with pytest.raises(AnchorConflict, match="stale anchor snapshot"):
        anchor.compare_and_swap(
            operation_id="append-2",
            expected=stale,
            new_sequence=2,
            new_digest="b" * 64,
        )


def test_exact_retry_returns_original_receipt_after_later_advance():
    anchor = InMemoryMonotonicAnchor()
    genesis = anchor.snapshot
    first = anchor.compare_and_swap(
        operation_id="append-1",
        expected=genesis,
        new_sequence=2,
        new_digest="b" * 64,
    )
    second = anchor.compare_and_swap(
        operation_id="append-2",
        expected=first,
        new_sequence=4,
        new_digest="c" * 64,
    )

    retried = anchor.compare_and_swap(
        operation_id="append-1",
        expected=genesis,
        new_sequence=2,
        new_digest="b" * 64,
    )

    assert retried == first
    assert anchor.snapshot == second


def test_competing_writer_with_stale_snapshot_loses():
    anchor = InMemoryMonotonicAnchor()
    stale = anchor.snapshot
    anchor.compare_and_swap(
        operation_id="append-1",
        expected=stale,
        new_sequence=4,
        new_digest="c" * 64,
    )

    with pytest.raises(AnchorConflict, match="stale anchor snapshot"):
        anchor.compare_and_swap(
            operation_id="append-2",
            expected=stale,
            new_sequence=5,
            new_digest="d" * 64,
        )


@pytest.mark.parametrize("operation_id", ["", None, 7])
def test_compare_and_swap_rejects_invalid_operation_id(operation_id):
    anchor = InMemoryMonotonicAnchor()

    with pytest.raises(ValueError, match="invalid anchor operation id"):
        anchor.compare_and_swap(
            operation_id=operation_id,
            expected=anchor.snapshot,
            new_sequence=1,
            new_digest="a" * 64,
        )

    assert anchor.snapshot == AnchorSnapshot(0, "0" * 64, 0)


def test_anchor_cannot_move_backwards_or_repeat_position_with_new_digest():
    anchor = InMemoryMonotonicAnchor(3, "a" * 64)
    expected = anchor.snapshot

    with pytest.raises(AnchorConflict, match="monotonically"):
        anchor.compare_and_swap(
            operation_id="backwards",
            expected=expected,
            new_sequence=2,
            new_digest="b" * 64,
        )
    with pytest.raises(AnchorConflict, match="monotonically"):
        anchor.compare_and_swap(
            operation_id="same-sequence",
            expected=expected,
            new_sequence=3,
            new_digest="b" * 64,
        )


@pytest.mark.parametrize(
    ("local_sequence", "local_digest", "status", "suffix"),
    [
        (2, "a" * 64, "rollback_detected", 0),
        (3, "b" * 64, "anchor_conflict", 0),
        (3, "a" * 64, "fully_anchored", 0),
        (7, "c" * 64, "provisional_suffix", 4),
    ],
)
def test_reconciliation_classifies_rollback_fork_and_suffix(
    local_sequence, local_digest, status, suffix
):
    anchor = AnchorSnapshot(3, "a" * 64, 1)

    result = reconcile_local_history(
        local_sequence=local_sequence,
        local_digest=local_digest,
        anchor=anchor,
        local_digest_at_checkpoint=(anchor.digest if local_sequence > anchor.sequence else None),
    )

    assert result.status == status
    assert result.provisional_suffix_count == suffix


def test_anchor_rejects_malformed_genesis_and_digest():
    with pytest.raises(ValueError, match="genesis anchor mismatch"):
        InMemoryMonotonicAnchor(0, "f" * 64)
    with pytest.raises(ValueError, match="invalid anchor digest"):
        InMemoryMonotonicAnchor(1, "not-a-digest")


@pytest.mark.parametrize("revision", [-1, True, 1.5])
def test_reconciliation_rejects_malformed_anchor_revision(revision):
    anchor = AnchorSnapshot(3, "a" * 64, revision)

    with pytest.raises(ValueError, match="invalid anchor revision"):
        reconcile_local_history(
            local_sequence=3,
            local_digest="a" * 64,
            anchor=anchor,
        )


@pytest.mark.parametrize("revision", [-1, True, 1.5])
def test_compare_and_swap_rejects_malformed_expected_revision(revision):
    anchor = InMemoryMonotonicAnchor()
    malformed = AnchorSnapshot(0, "0" * 64, revision)

    with pytest.raises(ValueError, match="invalid anchor revision"):
        anchor.compare_and_swap(
            operation_id="append-1",
            expected=malformed,
            new_sequence=1,
            new_digest="b" * 64,
        )

    assert anchor.snapshot == AnchorSnapshot(0, "0" * 64, 0)


@pytest.mark.parametrize("operation", ["compare_and_swap", "reconcile"])
def test_snapshot_rejects_non_genesis_digest_at_sequence_zero(operation):
    malformed = AnchorSnapshot(0, "f" * 64, 0)

    with pytest.raises(ValueError, match="genesis anchor mismatch"):
        if operation == "compare_and_swap":
            InMemoryMonotonicAnchor().compare_and_swap(
                operation_id="append-1",
                expected=malformed,
                new_sequence=1,
                new_digest="b" * 64,
            )
        else:
            reconcile_local_history(
                local_sequence=0,
                local_digest="0" * 64,
                anchor=malformed,
            )


@pytest.mark.parametrize("operation", ["compare_and_swap", "reconcile"])
def test_genesis_snapshot_requires_zero_revision(operation):
    malformed = AnchorSnapshot(0, "0" * 64, 1)

    with pytest.raises(ValueError, match="genesis anchor revision mismatch"):
        if operation == "compare_and_swap":
            InMemoryMonotonicAnchor().compare_and_swap(
                operation_id="append-1",
                expected=malformed,
                new_sequence=1,
                new_digest="b" * 64,
            )
        else:
            reconcile_local_history(
                local_sequence=0,
                local_digest="0" * 64,
                anchor=malformed,
            )


def test_local_empty_history_requires_genesis_digest():
    with pytest.raises(ValueError, match="genesis anchor mismatch"):
        reconcile_local_history(
            local_sequence=0,
            local_digest="f" * 64,
            anchor=AnchorSnapshot(1, "a" * 64, 1),
        )



def test_concurrent_compare_and_swap_allows_only_one_stale_snapshot_winner():
    anchor = InMemoryMonotonicAnchor()
    expected = anchor.snapshot
    barrier = Barrier(2)

    def advance(index):
        barrier.wait()
        try:
            return anchor.compare_and_swap(
                operation_id=f"racing-operation-{index}",
                expected=expected,
                new_sequence=index + 2,
                new_digest=chr(ord("a") + index) * 64,
            )
        except AnchorConflict:
            return "conflict"

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(advance, (0, 1)))

    assert sum(result != "conflict" for result in results) == 1
    assert sum(result == "conflict" for result in results) == 1
    assert anchor.snapshot.revision == 1
    assert anchor.snapshot.sequence in {2, 3}


@pytest.mark.parametrize("checkpoint_digest", [None, "b" * 64])
def test_reconciliation_rejects_unproven_or_forked_anchor_prefix(checkpoint_digest):
    anchor = AnchorSnapshot(3, "a" * 64, 1)
    result = reconcile_local_history(
        local_sequence=7,
        local_digest="c" * 64,
        anchor=anchor,
        local_digest_at_checkpoint=checkpoint_digest,
    )

    assert result.status == "anchor_conflict"
    assert result.provisional_suffix_count == 0


def test_reconciliation_accepts_suffix_only_with_verified_anchor_prefix():
    anchor = AnchorSnapshot(3, "a" * 64, 1)
    result = reconcile_local_history(
        local_sequence=7,
        local_digest="c" * 64,
        anchor=anchor,
        local_digest_at_checkpoint=anchor.digest,
    )

    assert result.status == "provisional_suffix"
    assert result.provisional_suffix_count == 4
