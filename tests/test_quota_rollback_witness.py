"""Focused tests for an independently retained monotonic checkpoint witness."""
import pytest

from research_prototypes.quota_rollback_witness import (
    DurableAnchor,
    WitnessRecord,
    compare_anchor_to_witness,
)

_DIGEST_A = "a" * 64
_DIGEST_B = "b" * 64


@pytest.mark.parametrize(
    ("anchor", "witness", "expected"),
    [
        (
            DurableAnchor(0, 0, "0" * 64, "genesis"),
            WitnessRecord(0, 0, "0" * 64, "genesis"),
            "anchor_matches_witness",
        ),
        (
            DurableAnchor(10, 4, _DIGEST_A, "op-10"),
            WitnessRecord(10, 4, _DIGEST_A, "op-10"),
            "anchor_matches_witness",
        ),
        (
            DurableAnchor(0, 0, "0" * 64, "genesis"),
            WitnessRecord(10, 4, _DIGEST_A, "op-10"),
            "fail_closed_anchor_rollback",
        ),
        (
            DurableAnchor(11, 5, _DIGEST_B, "op-11"),
            WitnessRecord(10, 4, _DIGEST_A, "op-10"),
            "fail_closed_unwitnessed_advance",
        ),
        (
            DurableAnchor(10, 4, _DIGEST_B, "op-10"),
            WitnessRecord(10, 4, _DIGEST_A, "op-10"),
            "fail_closed_anchor_fork",
        ),
        (
            DurableAnchor(10, 4, _DIGEST_A, "other-op"),
            WitnessRecord(10, 4, _DIGEST_A, "op-10"),
            "fail_closed_anchor_fork",
        ),
    ],
)
def test_anchor_must_match_independent_witness(anchor, witness, expected):
    assert compare_anchor_to_witness(anchor, witness) == expected


@pytest.mark.parametrize(
    "record",
    [
        DurableAnchor(True, 1, _DIGEST_A, "op"),
        DurableAnchor(1, True, _DIGEST_A, "op"),
        DurableAnchor(-1, 1, _DIGEST_A, "op"),
        DurableAnchor(1, 1, "not-a-digest", "op"),
        DurableAnchor(0, 1, "0" * 64, "genesis"),
        DurableAnchor(0, 0, _DIGEST_A, "genesis"),
        DurableAnchor(1, 1, _DIGEST_A, "genesis"),
        WitnessRecord(0, 0, "0" * 64, ""),
    ],
)
def test_malformed_anchor_or_witness_fails_closed(record):
    anchor = (
        record
        if isinstance(record, DurableAnchor)
        else DurableAnchor(1, 1, _DIGEST_A, "op")
    )
    witness = (
        record
        if isinstance(record, WitnessRecord)
        else WitnessRecord(1, 1, _DIGEST_A, "op")
    )
    with pytest.raises(ValueError, match="invalid|genesis"):
        compare_anchor_to_witness(anchor, witness)


@pytest.mark.parametrize(
    ("anchor", "witness"),
    [
        (None, WitnessRecord(0, 0, "0" * 64, "genesis")),
        (DurableAnchor(0, 0, "0" * 64, "genesis"), object()),
        ({"sequence": 0}, WitnessRecord(0, 0, "0" * 64, "genesis")),
        (DurableAnchor(0, 0, "0" * 64, "genesis"), None),
    ],
)
def test_non_record_anchor_or_witness_fails_closed(anchor, witness):
    with pytest.raises(ValueError, match="invalid checkpoint witness record"):
        compare_anchor_to_witness(anchor, witness)
