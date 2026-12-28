"""Crash-window tests for the prepared external-checkpoint protocol model."""
import pytest

from research_prototypes.durable_vote_ledger import (
    DurableVoteLedger,
    StaleRecoveryError,
)
from research_prototypes.checkpoint_transaction import (
    ExternalAnchor,
    acknowledge,
    apply_pending_ledger,
    checkpoint_for,
    committed_receipt,
    finalize,
    prepare,
    recover_pending,
)


def _states():
    ledger = DurableVoteLedger()
    base = ledger.snapshot()
    anchor = ExternalAnchor(committed=checkpoint_for(base))
    ledger.persist_vote("cfg-a", 2, "slot-1", "vote-a")
    target = ledger.snapshot()
    return base, target, anchor


def test_crash_after_prepare_before_ledger_write_is_completed_on_recovery():
    base, target, anchor = _states()
    prepared = prepare(anchor, base, target, "op-1")

    recovered_anchor, recovered_ledger, receipt = recover_pending(prepared, base)

    assert recovered_ledger == target
    assert recovered_anchor.committed == checkpoint_for(target)
    acknowledge(recovered_anchor, receipt)


def test_crash_after_ledger_write_before_anchor_commit_is_completed():
    base, target, anchor = _states()
    prepared = prepare(anchor, base, target, "op-2")
    persisted = apply_pending_ledger(prepared, base)

    recovered_anchor, recovered_ledger, receipt = recover_pending(
        prepared, persisted
    )

    assert recovered_ledger == target
    assert recovered_anchor.pending is None
    acknowledge(recovered_anchor, receipt)


def test_recovery_rejects_ledger_that_is_neither_base_nor_target():
    base, target, anchor = _states()
    prepared = prepare(anchor, base, target, "op-3")
    divergent = DurableVoteLedger()
    divergent.persist_vote("cfg-x", 9, "other-slot", "other-vote")

    with pytest.raises(StaleRecoveryError, match="neither"):
        apply_pending_ledger(prepared, divergent.snapshot())


def test_anchor_cannot_prepare_a_second_operation_while_one_is_pending():
    base, target, anchor = _states()
    prepared = prepare(anchor, base, target, "op-4")

    with pytest.raises(StaleRecoveryError, match="pending"):
        prepare(prepared, base, target, "op-5")


def test_finalize_refuses_to_advance_anchor_before_target_is_durable():
    base, target, anchor = _states()
    prepared = prepare(anchor, base, target, "op-6")

    with pytest.raises(StaleRecoveryError, match="not durably present"):
        finalize(prepared, base)


def test_receipt_cannot_be_acknowledged_until_anchor_commit_finishes():
    base, target, anchor = _states()
    prepared = prepare(anchor, base, target, "op-7")
    persisted = apply_pending_ledger(prepared, base)
    committed, receipt = finalize(prepared, persisted)

    acknowledge(committed, receipt)
    with pytest.raises(StaleRecoveryError):
        acknowledge(prepared, receipt)



def test_lost_ack_after_commit_can_be_recovered_idempotently():
    base, target, anchor = _states()
    prepared = prepare(anchor, base, target, "op-8")
    persisted = apply_pending_ledger(prepared, base)
    committed, original_receipt = finalize(prepared, persisted)

    retried_receipt = committed_receipt(committed, "op-8")
    assert retried_receipt == original_receipt
    acknowledge(committed, retried_receipt)

    with pytest.raises(StaleRecoveryError):
        committed_receipt(committed, "unknown-op")
