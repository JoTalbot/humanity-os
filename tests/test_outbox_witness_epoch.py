"""State-machine tests for the synthetic Outbox witness promotion model."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

import pytest

from research_prototypes.outbox_witness_epoch import (
    InMemoryWitness,
    PromotionConflict,
    PromotionRequestConflict,
)


def _witness() -> InMemoryWitness:
    return InMemoryWitness(incarnation_id="primary-a", epoch=4)


def _promote(witness: InMemoryWitness, *, request_id: str = "promotion-1"):
    return witness.promote(
        expected_incarnation_id="primary-a",
        expected_epoch=4,
        new_incarnation_id="primary-b",
        new_epoch=5,
        request_id=request_id,
        authorization_digest="sha256:approved-root-record",
    )


def test_promotion_requires_a_strictly_higher_epoch_and_new_incarnation() -> None:
    witness = _witness()
    with pytest.raises(PromotionConflict, match="promotion_epoch_must_increase"):
        witness.promote(
            expected_incarnation_id="primary-a",
            expected_epoch=4,
            new_incarnation_id="primary-b",
            new_epoch=4,
            request_id="same-epoch",
            authorization_digest="approved",
        )
    with pytest.raises(PromotionConflict, match="new_incarnation_must_differ"):
        witness.promote(
            expected_incarnation_id="primary-a",
            expected_epoch=4,
            new_incarnation_id="primary-a",
            new_epoch=5,
            request_id="same-incarnation",
            authorization_digest="approved",
        )
    assert witness.read().incarnation_id == "primary-a"
    assert witness.read().epoch == 4


def test_promotion_is_monotonic_and_rejects_old_authority_identity() -> None:
    witness = _witness()
    result = _promote(witness)
    assert result.identity.incarnation_id == "primary-b"
    assert result.identity.epoch == 5
    assert not result.replayed_request

    with pytest.raises(PromotionConflict, match="authority_incarnation_or_epoch_mismatch"):
        witness.require_current(incarnation_id="primary-a", epoch=4)
    witness.require_current(incarnation_id="primary-b", epoch=5)


def test_lost_promotion_response_replays_same_committed_result() -> None:
    witness = _witness()
    committed = _promote(witness)
    retried = _promote(witness)
    assert retried.replayed_request
    assert retried.identity == committed.identity
    assert witness.read() == committed.identity


def test_same_request_id_with_changed_promotion_payload_fails_closed() -> None:
    witness = _witness()
    _promote(witness)
    with pytest.raises(
        PromotionRequestConflict, match="promotion_request_payload_mismatch"
    ):
        witness.promote(
            expected_incarnation_id="primary-a",
            expected_epoch=4,
            new_incarnation_id="primary-c",
            new_epoch=6,
            request_id="promotion-1",
            authorization_digest="sha256:different-record",
        )


def test_two_competing_promotions_cannot_both_replace_the_same_authority() -> None:
    witness = _witness()

    def promote_to(incarnation: str, request_id: str):
        return witness.promote(
            expected_incarnation_id="primary-a",
            expected_epoch=4,
            new_incarnation_id=incarnation,
            new_epoch=5,
            request_id=request_id,
            authorization_digest=f"approved:{incarnation}",
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(promote_to, "primary-b", "request-b")
        second = pool.submit(promote_to, "primary-c", "request-c")
        outcomes = []
        for future in (first, second):
            try:
                outcomes.append(future.result(timeout=3))
            except PromotionConflict:
                outcomes.append(None)

    assert sum(result is not None for result in outcomes) == 1
    assert witness.read().epoch == 5
    assert witness.read().incarnation_id in {"primary-b", "primary-c"}


def test_invalid_epochs_and_empty_authorization_are_rejected() -> None:
    with pytest.raises(ValueError, match="epoch must be a non-negative integer"):
        InMemoryWitness(incarnation_id="primary-a", epoch=True)

    witness = _witness()
    with pytest.raises(ValueError, match="authorization_digest"):
        witness.promote(
            expected_incarnation_id="primary-a",
            expected_epoch=4,
            new_incarnation_id="primary-b",
            new_epoch=5,
            request_id="promotion-1",
            authorization_digest="",
        )
    assert witness.read().epoch == 4

def test_pre_promotion_request_replay_returns_original_result_after_later_promotion() -> None:
    witness = _witness()
    first = _promote(witness)

    second = witness.promote(
        expected_incarnation_id="primary-b",
        expected_epoch=5,
        new_incarnation_id="primary-c",
        new_epoch=6,
        request_id="promotion-2",
        authorization_digest="sha256:second-approved-root-record",
    )
    assert second.identity.incarnation_id == "primary-c"
    assert second.identity.epoch == 6

    delayed = _promote(witness)
    assert delayed.replayed_request
    assert delayed.identity == first.identity
    assert witness.read() == second.identity

