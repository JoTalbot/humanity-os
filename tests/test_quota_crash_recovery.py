from __future__ import annotations

import pytest

from research_prototypes.quota_crash_recovery import (
    AnchorSnapshot,
    PendingAdvance,
    plan_crash_recovery,
)

GENESIS = AnchorSnapshot(0, "0" * 64, 0)
PENDING = PendingAdvance("op-1", GENESIS, 1, "a" * 64)


@pytest.mark.parametrize(
    ("local_sequence", "local_digest", "action"),
    [
        (0, "0" * 64, "await_sqlite_commit"),
        (1, "a" * 64, "finalize_anchor_cas"),
        (1, "b" * 64, "fail_closed_pending_conflict"),
    ],
)
def test_recovery_before_and_after_sqlite_commit(local_sequence, local_digest, action):
    plan = plan_crash_recovery(
        local_sequence=local_sequence,
        local_digest=local_digest,
        anchor=GENESIS,
        pending=PENDING,
        local_digest_at_checkpoint=(
            "a" * 64 if local_sequence > PENDING.target_sequence else None
        ),
    )
    assert plan.action == action


def test_lost_anchor_response_is_idempotently_recognized():
    committed = AnchorSnapshot(1, "a" * 64, 1)
    plan = plan_crash_recovery(
        local_sequence=1,
        local_digest="a" * 64,
        anchor=committed,
        pending=PENDING,
        anchor_operation_id="op-1",
    )
    assert plan.action == "complete"


def test_anchor_ahead_of_database_fails_closed():
    committed = AnchorSnapshot(1, "a" * 64, 1)
    plan = plan_crash_recovery(
        local_sequence=0,
        local_digest="0" * 64,
        anchor=committed,
        pending=PENDING,
    )
    assert plan.action == "fail_closed_rollback"


def test_unprepared_suffix_is_never_promoted_automatically():
    plan = plan_crash_recovery(
        local_sequence=1,
        local_digest="a" * 64,
        anchor=GENESIS,
        pending=None,
        local_digest_at_checkpoint="0" * 64,
    )
    assert plan.action == "verify_provisional_suffix"


def test_pending_prepare_cannot_override_a_competing_anchor_update():
    competing = AnchorSnapshot(1, "b" * 64, 1)
    plan = plan_crash_recovery(
        local_sequence=1,
        local_digest="a" * 64,
        anchor=competing,
        pending=PENDING,
    )
    assert plan.action == "fail_closed_pending_conflict"


@pytest.mark.parametrize(
    "snapshot",
    [
        AnchorSnapshot(True, "0" * 64, 0),
        AnchorSnapshot(0, "0" * 64, True),
        AnchorSnapshot(-1, "0" * 64, 0),
    ],
)
def test_invalid_anchor_snapshots_are_rejected(snapshot):
    with pytest.raises(ValueError, match="invalid anchor snapshot"):
        plan_crash_recovery(
            local_sequence=0,
            local_digest="0" * 64,
            anchor=snapshot,
            pending=None,
        )


def test_rows_after_committed_anchor_require_proof_of_anchor_prefix():
    committed = AnchorSnapshot(1, "a" * 64, 1)
    plan = plan_crash_recovery(
        local_sequence=2,
        local_digest="c" * 64,
        anchor=committed,
        pending=PENDING,
    )
    assert plan.action == "fail_closed_pending_conflict"


def test_rows_after_committed_anchor_remain_provisional_with_verified_prefix():
    committed = AnchorSnapshot(1, "a" * 64, 1)
    plan = plan_crash_recovery(
        local_sequence=2,
        local_digest="c" * 64,
        anchor=committed,
        pending=PENDING,
        local_digest_at_checkpoint="a" * 64,
        anchor_operation_id="op-1",
    )
    assert plan.action == "verify_provisional_suffix"


def test_finalized_target_with_unexpected_anchor_revision_fails_closed():
    inconsistent = AnchorSnapshot(1, "a" * 64, 2)
    plan = plan_crash_recovery(
        local_sequence=1,
        local_digest="a" * 64,
        anchor=inconsistent,
        pending=PENDING,
    )
    assert plan.action == "fail_closed_pending_conflict"


@pytest.mark.parametrize(
    ("anchor", "pending"),
    [
        (AnchorSnapshot(0, "f" * 64, 0), None),
        (GENESIS, PendingAdvance("op-2", AnchorSnapshot(0, "f" * 64, 0), 1, "a" * 64)),
    ],
)
def test_non_genesis_digest_at_zero_sequence_is_rejected(anchor, pending):
    with pytest.raises(ValueError):
        plan_crash_recovery(
            local_sequence=0,
            local_digest="0" * 64,
            anchor=anchor,
            pending=pending,
        )


@pytest.mark.parametrize(
    ("anchor", "pending"),
    [
        (AnchorSnapshot(0, "0" * 64, 1), None),
        (GENESIS, PendingAdvance("op-2", AnchorSnapshot(0, "0" * 64, 1), 1, "a" * 64)),
    ],
)
def test_genesis_anchor_requires_zero_revision(anchor, pending):
    with pytest.raises(ValueError):
        plan_crash_recovery(
            local_sequence=0,
            local_digest="0" * 64,
            anchor=anchor,
            pending=pending,
        )


def test_empty_local_history_requires_genesis_digest():
    with pytest.raises(ValueError, match="invalid local genesis position"):
        plan_crash_recovery(
            local_sequence=0,
            local_digest="f" * 64,
            anchor=GENESIS,
            pending=None,
        )




def test_pending_recovery_rejects_database_behind_prepared_anchor():
    trusted = AnchorSnapshot(5, "a" * 64, 2)
    pending = PendingAdvance("op-5", trusted, 6, "b" * 64)
    plan = plan_crash_recovery(
        local_sequence=4,
        local_digest="c" * 64,
        anchor=trusted,
        pending=pending,
    )
    assert plan.action == "fail_closed_rollback"


def test_pending_recovery_rejects_fork_at_prepared_anchor_sequence():
    trusted = AnchorSnapshot(5, "a" * 64, 2)
    pending = PendingAdvance("op-5", trusted, 6, "b" * 64)
    plan = plan_crash_recovery(
        local_sequence=5,
        local_digest="c" * 64,
        anchor=trusted,
        pending=pending,
    )
    assert plan.action == "fail_closed_pending_conflict"


@pytest.mark.parametrize(
    ("checkpoint_digest", "expected_action"),
    [
        (None, "fail_closed_pending_conflict"),
        ("c" * 64, "fail_closed_pending_conflict"),
        ("a" * 64, "await_sqlite_commit"),
    ],
)
def test_intermediate_pending_history_must_prove_prepared_anchor_prefix(
    checkpoint_digest, expected_action
):
    trusted = AnchorSnapshot(5, "a" * 64, 2)
    pending = PendingAdvance("op-5", trusted, 7, "b" * 64)
    plan = plan_crash_recovery(
        local_sequence=6,
        local_digest="d" * 64,
        anchor=trusted,
        pending=pending,
        local_digest_at_checkpoint=checkpoint_digest,
    )
    assert plan.action == expected_action


def test_pending_recovery_requires_verified_target_prefix_before_finalizing():
    plan = plan_crash_recovery(
        local_sequence=2,
        local_digest="c" * 64,
        anchor=GENESIS,
        pending=PENDING,
        local_digest_at_checkpoint="a" * 64,
    )
    assert plan.action == "finalize_then_reconcile_suffix"


@pytest.mark.parametrize("checkpoint_digest", [None, "b" * 64])
def test_pending_recovery_rejects_unproven_or_forked_target_prefix(checkpoint_digest):
    plan = plan_crash_recovery(
        local_sequence=2,
        local_digest="c" * 64,
        anchor=GENESIS,
        pending=PENDING,
        local_digest_at_checkpoint=checkpoint_digest,
    )
    assert plan.action == "fail_closed_pending_conflict"


@pytest.mark.parametrize("checkpoint_digest", [None, "f" * 64])
def test_unprepared_suffix_requires_proof_of_trusted_anchor_prefix(checkpoint_digest):
    plan = plan_crash_recovery(
        local_sequence=2,
        local_digest="c" * 64,
        anchor=GENESIS,
        pending=None,
        local_digest_at_checkpoint=checkpoint_digest,
    )
    assert plan.action == "fail_closed_conflict"


def test_finalized_anchor_suffix_requires_proof_of_anchor_prefix():
    committed = AnchorSnapshot(1, "a" * 64, 1)
    plan = plan_crash_recovery(
        local_sequence=2,
        local_digest="c" * 64,
        anchor=committed,
        pending=PENDING,
        local_digest_at_checkpoint="b" * 64,
    )
    assert plan.action == "fail_closed_pending_conflict"


@pytest.mark.parametrize("receipt_operation_id", [None, "op-other"])
def test_finalized_matching_position_requires_receipt_for_exact_operation(
    receipt_operation_id,
):
    committed = AnchorSnapshot(1, "a" * 64, 1)
    plan = plan_crash_recovery(
        local_sequence=1,
        local_digest="a" * 64,
        anchor=committed,
        pending=PENDING,
        anchor_operation_id=receipt_operation_id,
    )
    assert plan.action == "fail_closed_pending_conflict"
    assert plan.reason == "anchor receipt does not prove the prepared operation"


def test_finalized_matching_position_accepts_exact_operation_receipt():
    committed = AnchorSnapshot(1, "a" * 64, 1)
    plan = plan_crash_recovery(
        local_sequence=1,
        local_digest="a" * 64,
        anchor=committed,
        pending=PENDING,
        anchor_operation_id="op-1",
    )
    assert plan.action == "complete"
