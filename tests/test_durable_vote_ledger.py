"""Crash-boundary regressions for durable vote ordering and recovery."""
import pytest

from research_prototypes.durable_vote_ledger import (
    ConflictingVoteError,
    DurableVoteLedger,
    LedgerSnapshot,
    StaleRecoveryError,
    VoteReceipt,
)


def test_acknowledgement_is_only_possible_after_durable_vote_write():
    ledger = DurableVoteLedger()
    receipt = ledger.persist_vote("cfg-a", 4, "proposal-1", "digest-a")
    ledger.acknowledge(receipt)
    with pytest.raises(ConflictingVoteError):
        ledger.persist_vote("cfg-a", 4, "proposal-1", "digest-b")


def test_crash_before_write_has_no_receipt_and_no_acknowledgement():
    ledger = DurableVoteLedger()
    before_write = ledger.snapshot()
    recovered = DurableVoteLedger.recover(
        before_write, trusted_generation=before_write.generation
    )
    forged_prewrite_receipt = VoteReceipt(
        "cfg-a", 4, "proposal-1", "digest-b", 1
    )
    with pytest.raises(StaleRecoveryError):
        recovered.acknowledge(forged_prewrite_receipt)
    receipt = recovered.persist_vote("cfg-a", 4, "proposal-1", "digest-b")
    recovered.acknowledge(receipt)
    assert recovered.generation == 1


def test_crash_after_write_before_ack_preserves_vote_and_retry_is_idempotent():
    ledger = DurableVoteLedger()
    receipt = ledger.persist_vote("cfg-a", 4, "proposal-1", "digest-a")
    crash_snapshot = ledger.snapshot()
    recovered = DurableVoteLedger.recover(
        crash_snapshot, trusted_generation=crash_snapshot.generation
    )
    recovered.acknowledge(receipt)
    retry = recovered.persist_vote("cfg-a", 4, "proposal-1", "digest-a")
    assert retry.durable_generation == receipt.durable_generation
    with pytest.raises(ConflictingVoteError):
        recovered.persist_vote("cfg-a", 4, "proposal-1", "digest-b")


def test_rollback_after_ack_is_detected_by_external_monotonic_anchor():
    ledger = DurableVoteLedger()
    old_snapshot = ledger.snapshot()
    receipt = ledger.persist_vote("cfg-a", 4, "proposal-1", "digest-a")
    ledger.acknowledge(receipt)
    with pytest.raises(StaleRecoveryError):
        DurableVoteLedger.recover(
            old_snapshot, trusted_generation=ledger.generation
        )


def test_stale_fencing_epoch_is_rejected_after_recovery():
    ledger = DurableVoteLedger()
    receipt = ledger.persist_vote("cfg-a", 9, "proposal-1", "digest-a")
    ledger.acknowledge(receipt)
    snapshot = ledger.snapshot()
    recovered = DurableVoteLedger.recover(
        snapshot, trusted_generation=snapshot.generation
    )
    with pytest.raises(StaleRecoveryError):
        recovered.persist_vote("cfg-a", 8, "proposal-2", "digest-b")


def test_configuration_namespaces_are_independent():
    ledger = DurableVoteLedger()
    a = ledger.persist_vote("cfg-a", 3, "slot", "digest-a")
    b = ledger.persist_vote("cfg-b", 3, "slot", "digest-b")
    ledger.acknowledge(a)
    ledger.acknowledge(b)
    assert ledger.generation == 2


@pytest.mark.parametrize(
    "kwargs",
    [
        {"configuration": "", "epoch": 1, "slot": "s", "digest": "d"},
        {"configuration": "c", "epoch": True, "slot": "s", "digest": "d"},
        {"configuration": "c", "epoch": -1, "slot": "s", "digest": "d"},
        {"configuration": "c", "epoch": 1, "slot": "", "digest": "d"},
        {"configuration": "c", "epoch": 1, "slot": "s", "digest": ""},
    ],
)
def test_malformed_vote_inputs_fail_closed(kwargs):
    with pytest.raises(ValueError):
        DurableVoteLedger().persist_vote(**kwargs)


@pytest.mark.parametrize(
    "snapshot",
    [
        LedgerSnapshot(True, (), ()),
        LedgerSnapshot(-1, (), ()),
        LedgerSnapshot(
            1,
            (("cfg-a", 4, "slot", "digest"), ("cfg-a", 4, "slot", "digest")),
            (("cfg-a", 4),),
        ),
        LedgerSnapshot(1, (("cfg-a", 4, "slot", "digest"),), ()),
        LedgerSnapshot(
            1,
            (("cfg-a", 4, "slot", "digest"),),
            (("cfg-a", 3),),
        ),
        LedgerSnapshot(
            0,
            (("cfg-a", 4, "slot", "digest"),),
            (("cfg-a", 4),),
        ),
        LedgerSnapshot(1, (("cfg-a", True, "slot", "digest"),), (("cfg-a", 1),)),
        LedgerSnapshot(1, (("cfg-a", 4, "slot", ""),), (("cfg-a", 4),)),
        LedgerSnapshot(
            1,
            (("cfg-a", 4, "slot", "digest"),),
            (("cfg-a", 4), ("cfg-a", 4)),
        ),
    ],
)
def test_recovery_rejects_malformed_or_inconsistent_snapshot(snapshot):
    with pytest.raises(ValueError):
        DurableVoteLedger.recover(snapshot, trusted_generation=0)


def test_recovery_rejects_wrong_snapshot_type():
    with pytest.raises(TypeError):
        DurableVoteLedger.recover(object(), trusted_generation=0)


def test_trusted_checkpoint_detects_same_generation_vote_substitution():
    ledger = DurableVoteLedger()
    ledger.persist_vote("cfg-a", 4, "proposal-1", "digest-a")
    snapshot = ledger.snapshot()
    checkpoint = ledger.trusted_checkpoint()

    recovered = DurableVoteLedger.recover(
        snapshot, trusted_checkpoint=checkpoint
    )
    assert recovered.snapshot() == snapshot

    substituted = LedgerSnapshot(
        snapshot.generation,
        (("cfg-a", 4, "proposal-1", "digest-b"),),
        snapshot.high_water_epochs,
    )
    with pytest.raises(StaleRecoveryError, match="contents"):
        DurableVoteLedger.recover(
            substituted, trusted_checkpoint=checkpoint
        )


def test_trusted_checkpoint_detects_same_generation_vote_deletion():
    ledger = DurableVoteLedger()
    ledger.persist_vote("cfg-a", 4, "proposal-1", "digest-a")
    snapshot = ledger.snapshot()
    checkpoint = ledger.trusted_checkpoint()
    deleted = LedgerSnapshot(snapshot.generation, (), ())

    with pytest.raises(StaleRecoveryError, match="contents"):
        DurableVoteLedger.recover(
            deleted, trusted_checkpoint=checkpoint
        )


def test_recovery_requires_generation_to_match_vote_count():
    inconsistent = LedgerSnapshot(
        2,
        (("cfg-a", 4, "proposal-1", "digest-a"),),
        (("cfg-a", 4),),
    )
    with pytest.raises(ValueError, match="generation"):
        DurableVoteLedger.recover(inconsistent, trusted_generation=1)


def test_recovery_requires_exactly_one_trusted_anchor():
    snapshot = DurableVoteLedger().snapshot()
    with pytest.raises(ValueError, match="exactly one"):
        DurableVoteLedger.recover(snapshot)
    with pytest.raises(ValueError, match="exactly one"):
        DurableVoteLedger.recover(
            snapshot, trusted_generation=0, trusted_checkpoint=None
        )
