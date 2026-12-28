from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from threading import Barrier

import pytest

from research_prototypes.quota_anchor_quorum import (
    AnchorSnapshot,
    OperationConflict,
    QuorumAnchor,
    QuorumCertificate,
    QuorumUnavailable,
    WitnessAck,
)


WITNESSES = ("w1", "w2", "w3")
GENESIS = AnchorSnapshot(0, "0" * 64, 0)


def test_majority_advance_returns_verifiable_certificate():
    cluster = QuorumAnchor(WITNESSES, authority_id="research-cluster", trust_epoch=0)

    certificate = cluster.advance(
        operation_id="publish-1",
        expected=GENESIS,
        new_sequence=10,
        new_digest="a" * 64,
    )

    assert certificate.snapshot == AnchorSnapshot(10, "a" * 64, 1)
    assert len(certificate.acknowledgements) == 3
    assert cluster.verify_certificate(certificate)


def test_exact_retry_recovers_lost_response_without_double_advance():
    cluster = QuorumAnchor(WITNESSES, authority_id="research-cluster", trust_epoch=0)
    first = cluster.advance(
        operation_id="publish-1",
        expected=GENESIS,
        new_sequence=10,
        new_digest="a" * 64,
        available=("w1", "w2"),
    )

    retry = cluster.advance(
        operation_id="publish-1",
        expected=GENESIS,
        new_sequence=10,
        new_digest="a" * 64,
        available=("w1", "w2", "w3"),
    )

    assert retry.snapshot == first.snapshot
    assert retry.snapshot.revision == 1
    assert cluster.read_committed().snapshot == retry.snapshot


def test_partial_write_below_quorum_is_not_a_committed_anchor():
    cluster = QuorumAnchor(WITNESSES, authority_id="research-cluster", trust_epoch=0)

    with pytest.raises(QuorumUnavailable, match="1/2"):
        cluster.advance(
            operation_id="partial",
            expected=GENESIS,
            new_sequence=10,
            new_digest="a" * 64,
            available=("w1",),
        )

    committed = cluster.read_committed()
    assert committed.snapshot == GENESIS
    assert committed.operation_id is None


def test_retry_after_partial_write_can_complete_same_operation():
    cluster = QuorumAnchor(WITNESSES, authority_id="research-cluster", trust_epoch=0)

    with pytest.raises(QuorumUnavailable):
        cluster.advance(
            operation_id="publish-1",
            expected=GENESIS,
            new_sequence=10,
            new_digest="a" * 64,
            available=("w1",),
        )

    completed = cluster.advance(
        operation_id="publish-1",
        expected=GENESIS,
        new_sequence=10,
        new_digest="a" * 64,
        available=("w1", "w2"),
    )

    assert len(completed.acknowledgements) == 2
    assert cluster.read_committed().snapshot == completed.snapshot


def test_competing_operation_cannot_overwrite_majority_accepted_state():
    cluster = QuorumAnchor(WITNESSES, authority_id="research-cluster", trust_epoch=0)
    winner = cluster.advance(
        operation_id="winner",
        expected=GENESIS,
        new_sequence=10,
        new_digest="a" * 64,
        available=("w1", "w2"),
    )

    with pytest.raises(QuorumUnavailable):
        cluster.advance(
            operation_id="loser",
            expected=GENESIS,
            new_sequence=11,
            new_digest="b" * 64,
        )

    assert cluster.read_committed().snapshot == winner.snapshot


def test_partial_operation_loses_when_another_operation_wins_other_majority():
    cluster = QuorumAnchor(WITNESSES, authority_id="research-cluster", trust_epoch=0)

    with pytest.raises(QuorumUnavailable):
        cluster.advance(
            operation_id="partial-a",
            expected=GENESIS,
            new_sequence=10,
            new_digest="a" * 64,
            available=("w1",),
        )

    winner = cluster.advance(
        operation_id="operation-b",
        expected=GENESIS,
        new_sequence=12,
        new_digest="b" * 64,
        available=("w2", "w3"),
    )

    with pytest.raises(QuorumUnavailable):
        cluster.advance(
            operation_id="partial-a",
            expected=GENESIS,
            new_sequence=10,
            new_digest="a" * 64,
            available=("w1", "w2", "w3"),
        )

    assert cluster.read_committed().snapshot == winner.snapshot
    assert cluster.read_committed().operation_id == "operation-b"


def test_read_requires_a_majority_of_the_same_exact_state():
    cluster = QuorumAnchor(WITNESSES, authority_id="research-cluster", trust_epoch=0)
    cluster.advance(
        operation_id="publish-1",
        expected=GENESIS,
        new_sequence=10,
        new_digest="a" * 64,
        available=("w1", "w2"),
    )

    with pytest.raises(QuorumUnavailable):
        cluster.read_committed(available=("w1", "w3"))


def test_quorum_read_fails_closed_when_only_minority_is_available():
    cluster = QuorumAnchor(WITNESSES, authority_id="research-cluster", trust_epoch=0)

    with pytest.raises(QuorumUnavailable):
        cluster.read_committed(available=("w1",))


@pytest.mark.parametrize("quorum", [True, False, 2.0, "2"])
def test_quorum_rejects_non_integer_values(quorum):
    with pytest.raises(ValueError, match="integer strict majority"):
        QuorumAnchor(WITNESSES, quorum=quorum, authority_id="research-cluster", trust_epoch=0)


def test_quorum_must_be_strict_majority_and_witness_ids_unique():
    with pytest.raises(ValueError, match="strict majority"):
        QuorumAnchor(WITNESSES, quorum=1, authority_id="research-cluster", trust_epoch=0)
    with pytest.raises(ValueError, match="unique"):
        QuorumAnchor(("w1", "w1", "w2"), authority_id="research-cluster", trust_epoch=0)


def test_certificate_rejects_duplicate_or_unknown_witness_ids():
    cluster = QuorumAnchor(WITNESSES, authority_id="research-cluster", trust_epoch=0)
    certificate = cluster.advance(
        operation_id="publish-1",
        expected=GENESIS,
        new_sequence=10,
        new_digest="a" * 64,
    )

    duplicate = certificate.__class__(
        certificate.operation_id,
        certificate.snapshot,
        (
            certificate.acknowledgements[0],
            certificate.acknowledgements[0],
        ),
        certificate.authority_id,
        certificate.configuration_digest,
    )
    unknown_ack = certificate.acknowledgements[0].__class__(
        "outsider", "publish-1", certificate.snapshot, cluster.authority_id,
        cluster.configuration_digest
    )
    unknown = certificate.__class__(
        certificate.operation_id,
        certificate.snapshot,
        (unknown_ack, certificate.acknowledgements[1]),
        certificate.authority_id,
        certificate.configuration_digest,
    )

    assert not cluster.verify_certificate(duplicate)
    assert not cluster.verify_certificate(unknown)


def test_operation_id_conflict_on_minority_does_not_block_another_majority():
    cluster = QuorumAnchor(WITNESSES, authority_id="research-cluster", trust_epoch=0)

    with pytest.raises(QuorumUnavailable):
        cluster.advance(
            operation_id="same-id",
            expected=GENESIS,
            new_sequence=10,
            new_digest="a" * 64,
            available=("w1",),
        )

    committed = cluster.advance(
        operation_id="same-id",
        expected=GENESIS,
        new_sequence=11,
        new_digest="b" * 64,
        available=("w1", "w2", "w3"),
    )

    assert committed.snapshot == AnchorSnapshot(11, "b" * 64, 1)
    assert cluster.read_committed().snapshot == committed.snapshot
    with pytest.raises(OperationConflict):
        cluster.advance(
            operation_id="same-id",
            expected=GENESIS,
            new_sequence=10,
            new_digest="a" * 64,
            available=("w1", "w2", "w3"),
        )


def test_concurrent_competing_publishers_never_both_commit():
    cluster = QuorumAnchor(WITNESSES, authority_id="research-cluster", trust_epoch=0)
    start = Barrier(2)

    def publish(operation_id: str, sequence: int, digest: str):
        start.wait()
        try:
            return cluster.advance(
                operation_id=operation_id,
                expected=GENESIS,
                new_sequence=sequence,
                new_digest=digest,
            )
        except QuorumUnavailable:
            return None

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(
            executor.map(
                lambda item: publish(*item),
                (
                    ("publisher-a", 10, "a" * 64),
                    ("publisher-b", 11, "b" * 64),
                ),
            )
        )

    committed = [result for result in results if result is not None]
    assert len(committed) <= 1

    if committed:
        assert cluster.verify_certificate(committed[0])
        assert cluster.read_committed().snapshot == committed[0].snapshot
    else:
        # Interleaved per-witness CAS may leave a split minority; safety wins
        # over availability and no state is promoted without a majority.
        with pytest.raises(QuorumUnavailable):
            cluster.read_committed()


def test_stale_witness_cannot_rejoin_by_counting_it_as_a_current_replica():
    cluster = QuorumAnchor(WITNESSES, authority_id="research-cluster", trust_epoch=0)
    committed = cluster.advance(
        operation_id="publish-1",
        expected=GENESIS,
        new_sequence=10,
        new_digest="a" * 64,
        available=("w1", "w2"),
    )

    # w3 missed the committed revision. The live majority remains readable,
    # but pairing one current witness with the stale replica is not a quorum.
    # The failed attempt may have advanced w1 alone. Neither pair now
    # contains a majority of one exact state, so recovery stops everywhere.
    assert cluster.read_committed(available=("w1", "w2")).snapshot == (
        committed.snapshot
    )
    with pytest.raises(QuorumUnavailable):
        cluster.read_committed(available=("w1", "w3"))

    # A subsequent CAS cannot silently repair w3: w1 advances, while w3
    # rejects the stale predecessor. No majority certificate is produced.
    with pytest.raises(QuorumUnavailable):
        cluster.advance(
            operation_id="publish-2",
            expected=committed.snapshot,
            new_sequence=20,
            new_digest="b" * 64,
            available=("w1", "w3"),
        )

    # The attempted repair advanced w1 alone before w3 rejected the stale
    # predecessor. The former w1/w2 majority is therefore no longer an exact
    # majority; every two-member read must fail closed until reconciliation.
    for available in (("w1", "w2"), ("w1", "w3"), ("w2", "w3")):
        with pytest.raises(QuorumUnavailable):
            cluster.read_committed(available=available)


def test_loss_of_committed_majority_never_falls_back_to_stale_genesis():
    cluster = QuorumAnchor(WITNESSES, authority_id="research-cluster", trust_epoch=0)
    committed = cluster.advance(
        operation_id="publish-1",
        expected=GENESIS,
        new_sequence=10,
        new_digest="a" * 64,
        available=("w1", "w2"),
    )

    # Only the witness that missed the commit remains reachable. Its genesis
    # state is not evidence that the committed revision never existed.
    with pytest.raises(QuorumUnavailable):
        cluster.read_committed(available=("w3",))

    # A recovery writer must not initialize a new history from that stale
    # replica or publish a competing successor from its old predecessor.
    with pytest.raises(QuorumUnavailable):
        cluster.advance(
            operation_id="recovery-from-stale",
            expected=GENESIS,
            new_sequence=20,
            new_digest="b" * 64,
            available=("w3",),
        )

    # The actual majority state remains intact when its members return.
    assert cluster.read_committed(available=("w1", "w2")).snapshot == (
        committed.snapshot
    )


@pytest.mark.parametrize(
    "available",
    [
        ("w1", []),
        ("w1", {}),
        ("w1", 7),
        ("w1", "unknown"),
        ("w1", "w1"),
        ["w1", "w2"],
    ],
)
@pytest.mark.parametrize("operation", ["advance", "read_committed"])
def test_malformed_available_witness_selector_fails_closed(
    available, operation
):
    cluster = QuorumAnchor(WITNESSES, authority_id="research-cluster", trust_epoch=0)

    with pytest.raises(ValueError, match="invalid available witness set"):
        if operation == "advance":
            cluster.advance(
                operation_id="publish-1",
                expected=GENESIS,
                new_sequence=10,
                new_digest="a" * 64,
                available=available,
            )
        else:
            cluster.read_committed(available=available)

    # Invalid selectors must be rejected before any witness is mutated.
    assert cluster.read_committed().snapshot == GENESIS


@pytest.mark.parametrize(
    "malformed",
    [
        "ack_type",
        "unhashable_witness_id",
        "ack_list",
        "operation_id",
        "snapshot",
        "missing_operation_id",
        "revision_exceeds_sequence",
    ],
)
def test_certificate_verification_fails_closed_on_malformed_shapes(malformed):
    cluster = QuorumAnchor(WITNESSES, authority_id="research-cluster", trust_epoch=0)
    valid = cluster.advance(
        operation_id="publish-1",
        expected=GENESIS,
        new_sequence=10,
        new_digest="a" * 64,
    )
    first = valid.acknowledgements[0]
    second = valid.acknowledgements[1]

    def malformed_certificate(operation_id, snapshot, acknowledgements):
        return QuorumCertificate(
            operation_id, snapshot, acknowledgements, cluster.authority_id,
            cluster.configuration_digest, cluster.trust_epoch,
        )

    if malformed == "ack_type":
        candidate = malformed_certificate(
            valid.operation_id, valid.snapshot, (object(), second)
        )
    elif malformed == "unhashable_witness_id":
        forged_shape = WitnessAck(
            [], "publish-1", valid.snapshot, cluster.authority_id,
            cluster.configuration_digest, cluster.trust_epoch,
        )
        candidate = malformed_certificate(
            valid.operation_id, valid.snapshot, (forged_shape, second)
        )
    elif malformed == "ack_list":
        candidate = malformed_certificate(
            valid.operation_id, valid.snapshot, [first, second]
        )
    elif malformed == "operation_id":
        candidate = malformed_certificate([], valid.snapshot, (first, second))
    elif malformed == "missing_operation_id":
        candidate = malformed_certificate(
            None,
            valid.snapshot,
            (
                WitnessAck(
                    "w1", "", valid.snapshot, cluster.authority_id,
                    cluster.configuration_digest, cluster.trust_epoch,
                ),
                WitnessAck(
                    "w2", "", valid.snapshot, cluster.authority_id,
                    cluster.configuration_digest, cluster.trust_epoch,
                ),
            ),
        )
    elif malformed == "revision_exceeds_sequence":
        impossible = AnchorSnapshot(1, "a" * 64, 2)
        candidate = malformed_certificate(
            "publish-1",
            impossible,
            (
                WitnessAck(
                    "w1", "publish-1", impossible, cluster.authority_id,
                    cluster.configuration_digest, cluster.trust_epoch,
                ),
                WitnessAck(
                    "w2", "publish-1", impossible, cluster.authority_id,
                    cluster.configuration_digest, cluster.trust_epoch,
                ),
            ),
        )
    else:
        invalid_snapshot = AnchorSnapshot([], "a" * 64, 1)
        candidate = malformed_certificate(
            valid.operation_id,
            invalid_snapshot,
            (
                WitnessAck(
                    "w1", "publish-1", invalid_snapshot, cluster.authority_id,
                    cluster.configuration_digest, cluster.trust_epoch,
                ),
                WitnessAck(
                    "w2", "publish-1", invalid_snapshot, cluster.authority_id,
                    cluster.configuration_digest, cluster.trust_epoch,
                ),
            ),
        )

    assert cluster.verify_certificate(candidate) is False



def test_retry_of_historical_operation_returns_receipt_not_current_head():
    cluster = QuorumAnchor(WITNESSES, authority_id="research-cluster", trust_epoch=0)
    first = cluster.advance(
        operation_id="publish-1",
        expected=GENESIS,
        new_sequence=10,
        new_digest="a" * 64,
    )
    second = cluster.advance(
        operation_id="publish-2",
        expected=first.snapshot,
        new_sequence=20,
        new_digest="b" * 64,
    )

    # An exact retry is an idempotent historical receipt. It is not a claim
    # that the receipt's snapshot is still the current committed head.
    retry = cluster.advance(
        operation_id="publish-1",
        expected=GENESIS,
        new_sequence=10,
        new_digest="a" * 64,
    )

    assert retry == first
    assert cluster.verify_certificate(retry)
    assert retry.snapshot != second.snapshot
    assert cluster.read_committed().snapshot == second.snapshot


def test_certificate_cannot_be_replayed_across_authority_domains():
    source = QuorumAnchor(WITNESSES, authority_id="tenant-a", trust_epoch=0)
    other = QuorumAnchor(WITNESSES, authority_id="tenant-b", trust_epoch=0)

    certificate = source.advance(
        operation_id="publish-1",
        expected=GENESIS,
        new_sequence=10,
        new_digest="a" * 64,
    )

    assert source.verify_certificate(certificate)
    assert not other.verify_certificate(certificate)


def test_certificate_and_acknowledgement_require_authority_identity():
    with pytest.raises(TypeError, match="authority_id"):
        WitnessAck("w1", "publish-1", GENESIS)
    with pytest.raises(TypeError, match="authority_id"):
        QuorumCertificate("publish-1", GENESIS, ())


def test_authority_id_is_required_for_every_quorum_domain():
    with pytest.raises(TypeError, match="authority_id"):
        QuorumAnchor(WITNESSES)


def test_authority_id_must_be_non_empty():
    with pytest.raises(ValueError, match="authority id"):
        QuorumAnchor(WITNESSES, authority_id="", trust_epoch=0)


def test_certificate_cannot_be_replayed_across_membership_configurations():
    source = QuorumAnchor(("w1", "w2", "w3"), authority_id="shared-authority", trust_epoch=0)
    other = QuorumAnchor(("w1", "w2", "w4"), authority_id="shared-authority", trust_epoch=0)

    certificate = source.advance(
        operation_id="publish-1",
        expected=GENESIS,
        new_sequence=10,
        new_digest="a" * 64,
        available=("w1", "w2"),
    )

    # The same two witness names and same authority ID are not enough:
    # the certificate must be scoped to the complete configured membership.
    assert source.verify_certificate(certificate)
    assert not other.verify_certificate(certificate)


def test_quorum_configuration_identity_and_membership_are_read_only():
    cluster = QuorumAnchor(
        WITNESSES, authority_id="research-cluster", trust_epoch=3
    )
    original = (
        cluster.witness_ids,
        cluster.quorum,
        cluster.authority_id,
        cluster.trust_epoch,
        cluster.configuration_digest,
    )

    for name, value in zip(
        (
            "witness_ids",
            "quorum",
            "authority_id",
            "trust_epoch",
            "configuration_digest",
        ),
        (
            ("attacker",),
            1,
            "attacker-authority",
            0,
            "f" * 64,
        ),
    ):
        with pytest.raises(AttributeError):
            setattr(cluster, name, value)

    assert (
        cluster.witness_ids,
        cluster.quorum,
        cluster.authority_id,
        cluster.trust_epoch,
        cluster.configuration_digest,
    ) == original

    certificate = cluster.advance(
        operation_id="immutable-config",
        expected=GENESIS,
        new_sequence=10,
        new_digest="a" * 64,
    )
    assert cluster.verify_current_certificate(certificate)


def test_configuration_digest_is_independent_of_member_order():
    source = QuorumAnchor(("w1", "w2", "w3"), authority_id="shared-authority", trust_epoch=0)
    reordered = QuorumAnchor(("w3", "w1", "w2"), authority_id="shared-authority", trust_epoch=0)

    certificate = source.advance(
        operation_id="publish-1",
        expected=GENESIS,
        new_sequence=10,
        new_digest="a" * 64,
        available=("w1", "w2"),
    )

    assert source.configuration_digest == reordered.configuration_digest
    assert reordered.verify_certificate(certificate)

def test_trust_epoch_is_part_of_the_configuration_and_certificate_domain():
    epoch_zero = QuorumAnchor(
        WITNESSES, authority_id="research-cluster", trust_epoch=0
    )
    epoch_one = QuorumAnchor(
        WITNESSES, authority_id="research-cluster", trust_epoch=1
    )

    certificate = epoch_zero.advance(
        operation_id="publish-1",
        expected=GENESIS,
        new_sequence=10,
        new_digest="a" * 64,
    )

    assert epoch_zero.verify_certificate(certificate)
    assert not epoch_one.verify_certificate(certificate)
    assert epoch_zero.configuration_digest != epoch_one.configuration_digest


@pytest.mark.parametrize("epoch", [True, False, -1, 1.0, "1"])
def test_trust_epoch_rejects_invalid_values(epoch):
    with pytest.raises(ValueError, match="trust epoch"):
        QuorumAnchor(
            WITNESSES, authority_id="research-cluster", trust_epoch=epoch
        )


def test_trust_epoch_is_required():
    with pytest.raises(TypeError, match="trust_epoch"):
        QuorumAnchor(WITNESSES, authority_id="research-cluster")

def test_certificate_and_acknowledgement_reject_boolean_trust_epochs():
    cluster = QuorumAnchor(
        WITNESSES, authority_id="research-cluster", trust_epoch=1
    )
    certificate = cluster.advance(
        operation_id="publish-1",
        expected=GENESIS,
        new_sequence=10,
        new_digest="a" * 64,
    )
    forged_ack = replace(certificate.acknowledgements[0], trust_epoch=True)
    forged_certificate = replace(
        certificate,
        acknowledgements=(forged_ack, *certificate.acknowledgements[1:]),
    )
    assert not cluster.verify_certificate(forged_certificate)

    forged_epoch = replace(certificate, trust_epoch=True)
    assert not cluster.verify_certificate(forged_epoch)




def test_restart_loses_witness_state_and_does_not_validate_freshness():
    cluster = QuorumAnchor(
        WITNESSES, authority_id="research-cluster", trust_epoch=0
    )
    committed = cluster.advance(
        operation_id="publish-before-restart",
        expected=GENESIS,
        new_sequence=10,
        new_digest="a" * 64,
    )

    # A new model instance recreates every witness at genesis. Matching
    # configuration metadata is enough for the shape-only verifier to accept
    # the old certificate; it does not prove that the restarted witnesses
    # retain, or currently endorse, that committed state.
    restarted = QuorumAnchor(
        WITNESSES, authority_id="research-cluster", trust_epoch=0
    )

    assert restarted.verify_certificate(committed)
    assert restarted.read_committed().snapshot == GENESIS
    assert restarted.read_committed().operation_id is None


def test_current_certificate_verification_requires_live_quorum_match():
    cluster = QuorumAnchor(WITNESSES, authority_id="research-cluster", trust_epoch=0)
    first = cluster.advance(
        operation_id="publish-1",
        expected=GENESIS,
        new_sequence=10,
        new_digest="a" * 64,
    )

    assert cluster.verify_current_certificate(first)

    second = cluster.advance(
        operation_id="publish-2",
        expected=first.snapshot,
        new_sequence=20,
        new_digest="b" * 64,
    )
    assert cluster.verify_certificate(first)  # shape remains valid
    assert not cluster.verify_current_certificate(first)
    assert cluster.verify_current_certificate(second)


def test_current_certificate_verification_fails_closed_without_live_majority():
    cluster = QuorumAnchor(WITNESSES, authority_id="research-cluster", trust_epoch=0)
    certificate = cluster.advance(
        operation_id="publish-1",
        expected=GENESIS,
        new_sequence=10,
        new_digest="a" * 64,
    )

    assert not cluster.verify_current_certificate(
        certificate, available=("w1",)
    )


def test_current_certificate_verification_rejects_old_certificate_after_restart():
    cluster = QuorumAnchor(WITNESSES, authority_id="research-cluster", trust_epoch=0)
    certificate = cluster.advance(
        operation_id="publish-before-restart",
        expected=GENESIS,
        new_sequence=10,
        new_digest="a" * 64,
    )
    restarted = QuorumAnchor(
        WITNESSES, authority_id="research-cluster", trust_epoch=0
    )

    assert restarted.verify_certificate(certificate)
    assert not restarted.verify_current_certificate(certificate)
