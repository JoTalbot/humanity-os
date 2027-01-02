"""Crash-window tests for the prepared external-checkpoint protocol model."""
from dataclasses import replace

import pytest

from research_prototypes.checkpoint_transaction import (
    AnchorUnavailableError,
    ExternalAnchor,
    acknowledge,
    apply_pending_ledger,
    checkpoint_for,
    committed_receipt,
    finalize,
    prepare,
    recover_pending,
    resolve_operation,
)
from research_prototypes.durable_vote_ledger import (
    DurableVoteLedger,
    StaleRecoveryError,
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
    prepared = prepare(anchor, base, target, "op-1", expected_revision=0)

    recovered_anchor, recovered_ledger, receipt = recover_pending(prepared, base)

    assert recovered_ledger == target
    assert recovered_anchor.committed == checkpoint_for(target)
    acknowledge(recovered_anchor, receipt)


def test_crash_after_ledger_write_before_anchor_commit_is_completed():
    base, target, anchor = _states()
    prepared = prepare(anchor, base, target, "op-2", expected_revision=0)
    persisted = apply_pending_ledger(prepared, base)

    recovered_anchor, recovered_ledger, receipt = recover_pending(
        prepared, persisted
    )

    assert recovered_ledger == target
    assert recovered_anchor.pending is None
    acknowledge(recovered_anchor, receipt)


def test_recovery_rejects_ledger_that_is_neither_base_nor_target():
    base, target, anchor = _states()
    prepared = prepare(anchor, base, target, "op-3", expected_revision=0)
    divergent = DurableVoteLedger()
    divergent.persist_vote("cfg-x", 9, "other-slot", "other-vote")

    with pytest.raises(StaleRecoveryError, match="neither"):
        apply_pending_ledger(prepared, divergent.snapshot())


def test_anchor_cannot_prepare_a_second_operation_while_one_is_pending():
    base, target, anchor = _states()
    prepared = prepare(anchor, base, target, "op-4", expected_revision=0)

    with pytest.raises(StaleRecoveryError, match="pending"):
        prepare(
            prepared, base, target, "op-5", expected_revision=prepared.revision
        )


def test_finalize_refuses_to_advance_anchor_before_target_is_durable():
    base, target, anchor = _states()
    prepared = prepare(anchor, base, target, "op-6", expected_revision=0)

    with pytest.raises(StaleRecoveryError, match="not durably present"):
        finalize(prepared, base, expected_revision=prepared.revision)


def test_receipt_cannot_be_acknowledged_until_anchor_commit_finishes():
    base, target, anchor = _states()
    prepared = prepare(anchor, base, target, "op-7", expected_revision=0)
    persisted = apply_pending_ledger(prepared, base)
    committed, receipt = finalize(
        prepared, persisted, expected_revision=prepared.revision
    )

    acknowledge(committed, receipt)
    with pytest.raises(StaleRecoveryError):
        acknowledge(prepared, receipt)


def test_lost_ack_after_commit_can_be_recovered_idempotently():
    base, target, anchor = _states()
    prepared = prepare(anchor, base, target, "op-8", expected_revision=0)
    persisted = apply_pending_ledger(prepared, base)
    committed, original_receipt = finalize(
        prepared, persisted, expected_revision=prepared.revision
    )

    retried_receipt = committed_receipt(committed, "op-8")
    assert retried_receipt == original_receipt
    acknowledge(committed, retried_receipt)

    with pytest.raises(StaleRecoveryError):
        committed_receipt(committed, "unknown-op")


def test_stale_concurrent_writer_loses_anchor_compare_and_swap():
    base, target, anchor = _states()
    prepared = prepare(anchor, base, target, "op-cas", expected_revision=0)
    persisted = apply_pending_ledger(prepared, base)
    committed, _receipt = finalize(
        prepared, persisted, expected_revision=prepared.revision
    )

    with pytest.raises(StaleRecoveryError, match="compare-and-swap"):
        prepare(
            committed, target, target, "stale-writer", expected_revision=0
        )


def test_partial_ledger_write_is_not_mistaken_for_base_or_target():
    base, target, anchor = _states()
    prepared = prepare(anchor, base, target, "op-partial", expected_revision=0)
    partial = type(target)(
        generation=target.generation,
        votes=target.votes[:-1],
        high_water_epochs=target.high_water_epochs,
    )

    with pytest.raises(StaleRecoveryError, match="neither"):
        apply_pending_ledger(prepared, partial)


def test_timeout_after_prepare_is_resolved_as_prepared_not_retried():
    base, target, anchor = _states()
    prepared = prepare(anchor, base, target, "op-timeout-prepare", expected_revision=0)

    # The caller lost the PREPARE response; the durable anchor resolves it.
    assert resolve_operation(prepared, "op-timeout-prepare") == "prepared"
    with pytest.raises(StaleRecoveryError, match="pending"):
        prepare(
            prepared, base, target, "op-timeout-prepare",
            expected_revision=prepared.revision,
        )


def test_timeout_after_commit_returns_original_receipt():
    base, target, anchor = _states()
    prepared = prepare(anchor, base, target, "op-timeout-commit", expected_revision=0)
    persisted = apply_pending_ledger(prepared, base)
    committed, original = finalize(
        prepared, persisted, expected_revision=prepared.revision
    )

    assert resolve_operation(committed, "op-timeout-commit") == original


def test_old_committed_operation_remains_resolvable_after_newer_commit():
    base, target, anchor = _states()
    prepared1 = prepare(anchor, base, target, "op-old", expected_revision=0)
    committed1, _ = finalize(
        prepared1, apply_pending_ledger(prepared1, base),
        expected_revision=prepared1.revision,
    )
    ledger2 = DurableVoteLedger.recover(
        target, trusted_checkpoint=checkpoint_for(target)
    )
    ledger2.persist_vote("cfg-a", 2, "slot-2", "vote-b")
    target2 = ledger2.snapshot()
    prepared2 = prepare(
        committed1, target, target2, "op-new", expected_revision=committed1.revision
    )
    committed2, _ = finalize(
        prepared2, apply_pending_ledger(prepared2, target),
        expected_revision=prepared2.revision,
    )

    old_receipt = committed2.committed_operations[0]
    assert resolve_operation(committed2, "op-old") == old_receipt
    assert committed_receipt(committed2, "op-old") == old_receipt
    acknowledge(committed2, old_receipt)
    assert resolve_operation(committed2, "op-new") == (
        committed2.committed_operations[-1]
    )


def test_unavailable_anchor_read_is_unknown_not_not_found():
    with pytest.raises(AnchorUnavailableError, match="outcome is unknown"):
        resolve_operation(None, "op-unknown")


def test_committed_operation_id_cannot_be_reused():
    base, target, anchor = _states()
    prepared = prepare(anchor, base, target, "op-once", expected_revision=0)
    committed, _ = finalize(
        prepared, apply_pending_ledger(prepared, base),
        expected_revision=prepared.revision,
    )

    with pytest.raises(StaleRecoveryError, match="already committed"):
        prepare(
            committed, target, target, "op-once",
            expected_revision=committed.revision,
        )


def test_readable_anchor_without_operation_returns_not_found():
    _base, _target, anchor = _states()

    assert resolve_operation(anchor, "never-submitted") == "not_found"


def test_operation_id_must_be_a_non_empty_string():
    base, target, anchor = _states()

    with pytest.raises(ValueError, match="non-empty string"):
        prepare(anchor, base, target, 17, expected_revision=0)

    with pytest.raises(ValueError, match="non-empty string"):
        resolve_operation(anchor, "")


def test_partition_after_prepare_keeps_outcome_unknown_until_anchor_read_returns():
    base, target, anchor = _states()
    durable_prepared = prepare(
        anchor, base, target, "op-partition-prepare", expected_revision=0
    )

    # A network partition hides the durable PREPARE result from the caller.
    with pytest.raises(AnchorUnavailableError, match="outcome is unknown"):
        resolve_operation(None, "op-partition-prepare")

    assert resolve_operation(durable_prepared, "op-partition-prepare") == "prepared"


def test_partition_after_commit_does_not_cause_duplicate_operation():
    base, target, anchor = _states()
    prepared = prepare(anchor, base, target, "op-partition-commit", expected_revision=0)
    durable_commit, receipt = finalize(
        prepared, apply_pending_ledger(prepared, base),
        expected_revision=prepared.revision,
    )

    # The commit response is lost and the anchor is unreachable temporarily.
    with pytest.raises(AnchorUnavailableError, match="outcome is unknown"):
        resolve_operation(None, "op-partition-commit")

    assert resolve_operation(durable_commit, "op-partition-commit") == receipt
    with pytest.raises(StaleRecoveryError, match="already committed"):
        prepare(
            durable_commit, target, target, "op-partition-commit",
            expected_revision=durable_commit.revision,
        )


def test_recovery_rejects_pending_intent_detached_from_committed_anchor():
    base, target, anchor = _states()
    prepared = prepare(anchor, base, target, "op-anchor-drift", expected_revision=0)
    corrupted_anchor = replace(prepared, committed=checkpoint_for(target))

    with pytest.raises(StaleRecoveryError, match="prepared base does not match"):
        apply_pending_ledger(corrupted_anchor, base)

    with pytest.raises(StaleRecoveryError, match="prepared base does not match"):
        finalize(
            corrupted_anchor, target,
            expected_revision=corrupted_anchor.revision,
        )



def test_prepare_rejects_semantically_invalid_target_snapshot():
    base, _target, anchor = _states()
    malformed_target = type(base)(generation=1, votes=(), high_water_epochs=())

    with pytest.raises(ValueError, match="generation"):
        prepare(
            anchor, base, malformed_target, "op-invalid-target", expected_revision=0
        )


def test_prepare_rejects_semantically_invalid_base_snapshot():
    _base, target, _anchor = _states()
    malformed_base = type(target)(
        generation=0, votes=target.votes, high_water_epochs=target.high_water_epochs
    )
    anchor = ExternalAnchor(committed=checkpoint_for(malformed_base))

    with pytest.raises(ValueError, match="generation"):
        prepare(anchor, malformed_base, target, "op-invalid-base", expected_revision=0)


def test_finalize_rejects_bool_as_expected_revision():
    base, target, anchor = _states()
    prepared = prepare(anchor, base, target, "op-bool-revision", expected_revision=0)
    persisted = apply_pending_ledger(prepared, base)

    with pytest.raises(ValueError, match="expected_revision"):
        finalize(prepared, persisted, expected_revision=True)


def test_prepare_rejects_bool_anchor_revision():
    base, target, anchor = _states()
    malformed_anchor = replace(anchor, revision=False)

    with pytest.raises(ValueError, match="anchor revision"):
        prepare(malformed_anchor, base, target, "op-bool-anchor", expected_revision=0)
