from dataclasses import replace
from threading import Barrier, Event, Thread

import pytest

from research_prototypes.quota_rollback_witness import (
    DurableAnchor,
    WitnessRecord,
    compare_anchor_to_witness,
)
from research_prototypes.quota_recovery_authority import (
    RecoveryEpochRegistry,
    RecoveryAck,
    RecoveryIntent,
    RecoveryQuorum,
)

OLD_CONFIG = "a" * 64
NEW_CONFIG = "b" * 64
CHECKPOINT = "c" * 64


def _intent(*, continuity="unknown"):
    values = (None, None, None) if continuity == "unknown" else (12, 7, CHECKPOINT)
    return RecoveryIntent(
        source_authority_id="quota-cluster",
        source_configuration_digest=OLD_CONFIG,
        prior_trust_epoch=4,
        new_trust_epoch=5,
        new_configuration_digest=NEW_CONFIG,
        transition_id="incident-2026-12",
        continuity=continuity,
        checkpoint_sequence=values[0],
        checkpoint_revision=values[1],
        checkpoint_digest=values[2],
    )


def _authority():
    return RecoveryQuorum(("recovery-a", "recovery-b", "recovery-c"),
                          authority_id="independent-dr")


def _registry(authority=None):
    authority = authority or _authority()
    return RecoveryEpochRegistry(
        source_authority_id="quota-cluster",
        source_configuration_digest=OLD_CONFIG,
        active_epoch=4,
        recovery_authority_id=authority.authority_id,
        recovery_configuration_digest=authority.configuration_digest,
    )


def test_rollover_is_authorized_without_old_quorum_and_binds_new_configuration():
    authority = _authority()
    intent = _intent()
    certificate = authority.authorize(intent)
    registry = _registry(authority)

    assert registry.activate(certificate, authority) == 5
    assert registry.new_configuration_digest == NEW_CONFIG
    assert registry.activate(certificate, authority) == 5


def test_independent_recovery_authority_requires_its_own_majority():
    authority = _authority()
    with pytest.raises(ValueError, match="quorum unavailable"):
        authority.authorize(_intent(), available=("recovery-a", "recovery-c")[:1])


def test_wrong_source_identity_or_configuration_cannot_activate():
    authority = _authority()
    certificate = authority.authorize(_intent())
    wrong = RecoveryEpochRegistry(
        source_authority_id="other-cluster",
        source_configuration_digest=OLD_CONFIG,
        active_epoch=4,
        recovery_authority_id=authority.authority_id,
        recovery_configuration_digest=authority.configuration_digest,
    )
    with pytest.raises(ValueError, match="does not match"):
        wrong.activate(certificate, authority)


def test_same_epoch_cannot_activate_two_new_configurations():
    authority = _authority()
    registry = _registry(authority)
    first = authority.authorize(_intent())
    registry.activate(first, authority)

    second_intent = replace(
        _intent(), transition_id="second", new_configuration_digest="d" * 64
    )
    second = authority.authorize(second_intent)
    with pytest.raises(ValueError, match="source epoch"):
        registry.activate(second, authority)


def test_unknown_continuity_cannot_claim_old_checkpoint():
    with pytest.raises(ValueError, match="cannot claim"):
        RecoveryQuorum(("a", "b", "c"), authority_id="dr").authorize(
            replace(_intent(), checkpoint_digest=CHECKPOINT)
        )


def test_preserved_continuity_requires_valid_checkpoint():
    authority = _authority()
    malformed = replace(
        _intent(continuity="preserved"), checkpoint_revision=99
    )
    with pytest.raises(ValueError, match="checkpoint"):
        authority.authorize(malformed)


def test_conflicting_transition_id_is_rejected():
    authority = _authority()
    authority.authorize(_intent())
    conflict = replace(_intent(), new_configuration_digest="d" * 64)
    with pytest.raises(ValueError, match="transition id conflict"):
        authority.authorize(conflict)


def test_certificate_is_bound_to_independent_authority():
    authority = _authority()
    certificate = authority.authorize(_intent())
    other = RecoveryQuorum(("recovery-a", "recovery-b", "recovery-c"),
                           authority_id="different-dr")
    with pytest.raises(ValueError, match="domain mismatch"):
        _registry(authority).activate(certificate, other)


def test_recovery_certificate_requires_exact_current_majority_record():
    authority = _authority()
    certificate = authority.authorize(_intent())
    forged = replace(certificate, acknowledgements=certificate.acknowledgements[:1])
    with pytest.raises(ValueError, match="not current"):
        _registry(authority).activate(forged, authority)


def test_mixed_recovery_predecessors_fail_without_partial_mutation():
    authority = _authority()
    first = _intent()
    authority.authorize(first, available=("recovery-a", "recovery-b"))
    before = dict(authority._states)

    second = replace(first, transition_id="second", new_configuration_digest="d" * 64)
    with pytest.raises(ValueError, match="predecessor mismatch"):
        authority.authorize(second, available=("recovery-a", "recovery-c"))
    assert authority._states == before

    certificate = authority.authorize(second, available=("recovery-a", "recovery-b"))
    assert authority.verify_current(certificate)


def test_historical_recovery_retry_is_not_a_current_head_read():
    authority = _authority()
    first_intent = _intent()
    first = authority.authorize(first_intent)

    second_intent = replace(
        first_intent,
        transition_id="second",
        new_configuration_digest="d" * 64,
    )
    second = authority.authorize(second_intent)

    # Exact retry reports the durable operation receipt, not current state.
    assert authority.authorize(first_intent) == first
    assert not authority.verify_current(first)
    assert authority.verify_current(second)
    assert second.sequence == first.sequence + 1


def test_current_verifier_rejects_boolean_witness_sequence():
    authority = _authority()
    certificate = authority.authorize(_intent())

    # bool is an int subclass in Python, and tuple equality treats True == 1.
    # A structurally corrupted witness must not make a sequence-1 certificate
    # appear current.
    authority._states["recovery-a"] = (True, certificate.intent_digest)
    assert authority.verify_current(certificate) is False


def test_authorize_rejects_malformed_predecessor_without_partial_mutation():
    authority = _authority()
    authority.authorize(_intent())
    before_receipts = dict(authority._receipts)
    before_states = dict(authority._states)
    for member in authority.witness_ids:
        authority._states[member] = (True, before_states[member][1])

    corrupted_states = dict(authority._states)
    next_intent = replace(
        _intent(),
        transition_id="after-corrupt-state",
        new_configuration_digest="d" * 64,
    )
    with pytest.raises(ValueError, match="invalid recovery witness state"):
        authority.authorize(next_intent)
    assert authority._states == corrupted_states
    assert authority._receipts == before_receipts


def test_retry_does_not_repair_an_unavailable_recovery_witness():
    authority = _authority()
    first = _intent()
    certificate = authority.authorize(
        first, available=("recovery-a", "recovery-b")
    )
    stale_state = authority._states["recovery-c"]
    assert stale_state == (0, "0" * 64)

    # A lost-response retry is idempotent evidence of the original commit.
    # It is not a catch-up operation for members absent from that commit.
    assert authority.authorize(first) == certificate
    assert authority._states["recovery-c"] == stale_state

    second = replace(first, transition_id="second", new_configuration_digest="d" * 64)
    with pytest.raises(ValueError, match="predecessor mismatch"):
        authority.authorize(second)

    # The exact committed majority can continue, while the stale member
    # remains excluded pending an explicit, separately specified rejoin flow.
    next_certificate = authority.authorize(
        second, available=("recovery-a", "recovery-b")
    )
    assert authority.verify_current(next_certificate)
    assert authority._states["recovery-c"] == stale_state


def test_registry_rejects_missing_recovery_quorum():
    authority = _authority()
    certificate = authority.authorize(_intent())
    with pytest.raises(ValueError, match="recovery quorum is required"):
        _registry().activate(certificate, None)


@pytest.mark.parametrize(
    "malformation",
    [
        "non_record_ack",
        "list_ack_container",
        "unhashable_member",
        "boolean_ack_sequence",
        "bad_ack_digest",
        "boolean_certificate_sequence",
    ],
)
def test_recovery_certificate_verifier_rejects_malformed_shapes(malformation):
    authority = _authority()
    valid = authority.authorize(_intent())
    acknowledgements = valid.acknowledgements
    if malformation == "non_record_ack":
        candidate = replace(valid, acknowledgements=(object(), *acknowledgements[1:]))
    elif malformation == "list_ack_container":
        candidate = replace(valid, acknowledgements=list(acknowledgements))
    elif malformation == "unhashable_member":
        forged = RecoveryAck([], valid.sequence, valid.intent_digest)
        candidate = replace(valid, acknowledgements=(forged, *acknowledgements[1:]))
    elif malformation == "boolean_ack_sequence":
        forged = replace(acknowledgements[0], sequence=True)
        candidate = replace(valid, acknowledgements=(forged, *acknowledgements[1:]))
    elif malformation == "bad_ack_digest":
        forged = replace(acknowledgements[0], intent_digest="not-a-digest")
        candidate = replace(valid, acknowledgements=(forged, *acknowledgements[1:]))
    else:
        candidate = replace(valid, sequence=True)

    assert authority.verify_current(candidate) is False



def test_concurrent_recovery_authorizations_serialize_one_predecessor():
    authority = _authority()
    barrier = Barrier(2)
    outcomes = []

    intents = (
        _intent(),
        replace(
            _intent(),
            transition_id="concurrent-second",
            new_configuration_digest="d" * 64,
        ),
    )

    def publish(intent):
        barrier.wait()
        try:
            outcomes.append(("certificate", authority.authorize(intent)))
        except ValueError as exc:
            outcomes.append(("rejected", str(exc)))

    threads = [Thread(target=publish, args=(intent,)) for intent in intents]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=5)
        assert not thread.is_alive(), "recovery authorization deadlocked"

    accepted = [value for kind, value in outcomes if kind == "certificate"]
    rejected = [value for kind, value in outcomes if kind == "rejected"]
    assert len(accepted) == 1
    assert len(rejected) == 1
    assert "predecessor mismatch" in rejected[0]
    assert authority.verify_current(accepted[0])
    assert len(authority._receipts) == 1
    assert len({state for state in authority._states.values()}) == 1



def test_registry_rejects_unpinned_recovery_authority_domain():
    trusted = _authority()
    untrusted = RecoveryQuorum(
        ("recovery-a", "recovery-b", "recovery-c"),
        authority_id="attacker-controlled-dr",
    )
    certificate = untrusted.authorize(_intent())
    registry = _registry(trusted)

    with pytest.raises(ValueError, match="domain mismatch"):
        registry.activate(certificate, untrusted)
    assert registry.active_epoch == 4
    assert registry.new_configuration_digest is None
    assert registry._receipts == {}


def test_registry_requires_explicit_recovery_authority_pin():
    with pytest.raises(TypeError):
        RecoveryEpochRegistry(
            source_authority_id="quota-cluster",
            source_configuration_digest=OLD_CONFIG,
            active_epoch=4,
        )

@pytest.mark.parametrize(
    ("recovery_authority_id", "recovery_configuration_digest"),
    [
        ("", "e" * 64),
        ("trusted-dr", "not-a-digest"),
    ],
)
def test_registry_rejects_malformed_recovery_authority_pin(
    recovery_authority_id, recovery_configuration_digest
):
    with pytest.raises(ValueError):
        RecoveryEpochRegistry(
            source_authority_id="quota-cluster",
            source_configuration_digest=OLD_CONFIG,
            active_epoch=4,
            recovery_authority_id=recovery_authority_id,
            recovery_configuration_digest=recovery_configuration_digest,
        )

def test_registry_holds_quorum_lock_through_activation_commit(monkeypatch):
    authority = _authority()
    certificate = authority.authorize(_intent())
    registry = _registry(authority)
    verified = Event()
    allow_commit = Event()
    competing_advance_done = Event()
    outcomes = []

    original_verify = authority._verify_current_locked

    def paused_verify(candidate):
        result = original_verify(candidate)
        verified.set()
        assert allow_commit.wait(timeout=5), "activation was not released"
        return result

    monkeypatch.setattr(authority, "_verify_current_locked", paused_verify)

    def activate():
        try:
            outcomes.append(("activated", registry.activate(certificate, authority)))
        except Exception as exc:  # surfaced in the parent assertion below
            outcomes.append(("activation_error", exc))

    def compete():
        try:
            authority.authorize(
                replace(
                    _intent(),
                    transition_id="competing-after-verification",
                    new_configuration_digest="d" * 64,
                )
            )
        finally:
            competing_advance_done.set()

    activation_thread = Thread(target=activate)
    activation_thread.start()
    assert verified.wait(timeout=5), "activation did not verify its certificate"

    competing_thread = Thread(target=compete)
    competing_thread.start()
    assert not competing_advance_done.wait(timeout=0.05), (
        "competing authorization passed the verification/commit critical section"
    )

    allow_commit.set()
    activation_thread.join(timeout=5)
    competing_thread.join(timeout=5)
    assert not activation_thread.is_alive()
    assert not competing_thread.is_alive()
    assert outcomes == [("activated", 5)]
    assert registry.active_epoch == 5
    assert competing_advance_done.is_set()



def test_full_recovery_authority_backup_restore_replays_superseded_authorization():
    authority = _authority()
    first = authority.authorize(_intent())

    # Capture a mutually consistent backup of every in-memory authority record.
    # The registry is also reconstructed below from its pre-activation state.
    backed_up_states = dict(authority._states)
    backed_up_receipts = dict(authority._receipts)

    later_intent = replace(_intent(), transition_id="later-transition")
    later = authority.authorize(later_intent)
    assert later.sequence == first.sequence + 1
    assert not authority.verify_current(first)

    # Keep a monotonic checkpoint in a separate restore domain. It records
    # the later authority head and is deliberately not part of the backup below.
    independent_checkpoint = WitnessRecord(
        later.sequence,
        later.sequence,
        later.intent_digest,
        later.intent.transition_id,
    )

    # Simulate restoring all recovery witnesses and the receipt ledger from the
    # same older backup. Local verification can no longer know that the later
    # authorization ever committed: the old authorization appears current again.
    authority._states = dict(backed_up_states)
    authority._receipts = dict(backed_up_receipts)
    assert authority.verify_current(first)

    # The independently retained checkpoint detects that restored authority
    # state is behind. Restoring this checkpoint too would erase the evidence.
    restored_anchor = DurableAnchor(
        first.sequence,
        first.sequence,
        first.intent_digest,
        first.intent.transition_id,
    )
    assert compare_anchor_to_witness(
        restored_anchor, independent_checkpoint
    ) == "fail_closed_anchor_rollback"

    # A registry restored to its pre-activation backup accepts that replay;
    # this confirms why the external comparison must gate activation itself.
    restored_registry = _registry(authority)
    assert restored_registry.activate(first, authority) == 5


def _external_head(certificate):
    return WitnessRecord(
        sequence=certificate.sequence,
        revision=certificate.sequence,
        digest=certificate.intent_digest,
        receipt_id=certificate.intent.transition_id,
    )


def test_activation_requires_matching_independent_checkpoint():
    authority = _authority()
    certificate = authority.authorize(_intent())
    registry = _registry(authority)

    assert registry.activate_with_external_checkpoint(
        certificate, authority, _external_head(certificate)
    ) == 5
    assert registry.new_configuration_digest == NEW_CONFIG


@pytest.mark.parametrize(
    ("witness", "classification"),
    [
        (
            WitnessRecord(0, 0, "0" * 64, "genesis"),
            "fail_closed_anchor_rollback",
        ),
        (
            WitnessRecord(2, 2, "d" * 64, "later-transition"),
            "fail_closed_unwitnessed_advance",
        ),
        (
            WitnessRecord(1, 1, "e" * 64, "different-transition"),
            "fail_closed_anchor_fork",
        ),
    ],
)
def test_external_checkpoint_mismatch_blocks_activation_without_mutation(
    witness, classification
):
    authority = _authority()
    certificate = authority.authorize(_intent())
    registry = _registry(authority)
    before = (
        registry.active_epoch,
        registry.new_configuration_digest,
        dict(registry._receipts),
    )

    with pytest.raises(ValueError, match=classification):
        registry.activate_with_external_checkpoint(
            certificate, authority, witness
        )

    assert (
        registry.active_epoch,
        registry.new_configuration_digest,
        registry._receipts,
    ) == before


def test_external_checkpoint_detects_coordinated_authority_rollback_at_activation():
    authority = _authority()
    first_intent = _intent()
    first = authority.authorize(first_intent)
    registry = _registry(authority)
    first_head = _external_head(first)

    # Preserve the newer head outside the recovery authority's restore domain.
    second_intent = replace(
        first_intent,
        transition_id="later-recovery",
        new_configuration_digest="d" * 64,
    )
    second = authority.authorize(second_intent)
    later_external_head = _external_head(second)
    assert not authority.verify_current(first)

    # Restore every local authority record to a mutually consistent older image.
    authority._states = {
        member: (first.sequence, first.intent_digest)
        for member in authority.witness_ids
    }
    authority._receipts = {first_intent.transition_id: first}
    assert authority.verify_current(first)
    assert first_head.sequence < later_external_head.sequence

    with pytest.raises(ValueError, match="fail_closed_anchor_rollback"):
        registry.activate_with_external_checkpoint(
            first, authority, later_external_head
        )
    assert registry.active_epoch == 4
    assert registry.new_configuration_digest is None
    assert registry._receipts == {}


def test_external_checkpoint_record_is_validated_before_activation():
    authority = _authority()
    certificate = authority.authorize(_intent())
    registry = _registry(authority)
    malformed = WitnessRecord(
        True, 1, certificate.intent_digest, certificate.intent.transition_id
    )

    with pytest.raises(ValueError, match="invalid checkpoint witness record"):
        registry.activate_with_external_checkpoint(
            certificate, authority, malformed
        )
    assert registry.active_epoch == 4
    assert registry._receipts == {}


def test_external_checkpoint_gate_holds_quorum_lock_through_activation_commit(
    monkeypatch,
):
    authority = _authority()
    certificate = authority.authorize(_intent())
    registry = _registry(authority)
    comparison_started = Event()
    allow_commit = Event()
    competing_advance_done = Event()
    outcomes = []

    original_compare = compare_anchor_to_witness

    def paused_compare(anchor, witness):
        result = original_compare(anchor, witness)
        comparison_started.set()
        assert allow_commit.wait(timeout=5), "external checkpoint gate was not released"
        return result

    monkeypatch.setattr(
        "research_prototypes.quota_recovery_authority.compare_anchor_to_witness",
        paused_compare,
    )

    def activate():
        try:
            outcomes.append(
                (
                    "activated",
                    registry.activate_with_external_checkpoint(
                        certificate, authority, _external_head(certificate)
                    ),
                )
            )
        except Exception as exc:  # surfaced in the parent assertion below
            outcomes.append(("activation_error", exc))

    def compete():
        try:
            authority.authorize(
                replace(
                    _intent(),
                    transition_id="external-gate-competing-advance",
                    new_configuration_digest="d" * 64,
                )
            )
        finally:
            competing_advance_done.set()

    activation_thread = Thread(target=activate)
    activation_thread.start()
    assert comparison_started.wait(timeout=5), (
        "external checkpoint comparison was not reached"
    )

    competing_thread = Thread(target=compete)
    competing_thread.start()
    assert not competing_advance_done.wait(timeout=0.05), (
        "competing authorization passed the external-check/activation critical section"
    )

    allow_commit.set()
    activation_thread.join(timeout=5)
    competing_thread.join(timeout=5)
    assert not activation_thread.is_alive()
    assert not competing_thread.is_alive()
    assert outcomes == [("activated", 5)]
    assert registry.active_epoch == 5
    assert competing_advance_done.is_set()



def test_recovery_registry_trust_and_epoch_state_are_read_only():
    authority = _authority()
    certificate = authority.authorize(_intent())
    registry = _registry(authority)
    protected = {
        "source_authority_id": "attacker-cluster",
        "source_configuration_digest": "f" * 64,
        "recovery_authority_id": "attacker-recovery",
        "recovery_configuration_digest": "e" * 64,
        "active_epoch": 99,
        "new_configuration_digest": "d" * 64,
    }
    before = {
        "source_authority_id": registry.source_authority_id,
        "source_configuration_digest": registry.source_configuration_digest,
        "recovery_authority_id": registry.recovery_authority_id,
        "recovery_configuration_digest": registry.recovery_configuration_digest,
        "active_epoch": registry.active_epoch,
        "new_configuration_digest": registry.new_configuration_digest,
    }

    for attribute, value in protected.items():
        with pytest.raises(AttributeError):
            setattr(registry, attribute, value)

    assert {
        "source_authority_id": registry.source_authority_id,
        "source_configuration_digest": registry.source_configuration_digest,
        "recovery_authority_id": registry.recovery_authority_id,
        "recovery_configuration_digest": registry.recovery_configuration_digest,
        "active_epoch": registry.active_epoch,
        "new_configuration_digest": registry.new_configuration_digest,
    } == before

    assert registry.activate(certificate, authority) == 5
    assert registry.active_epoch == 5
    assert registry.new_configuration_digest == NEW_CONFIG



def test_recovery_quorum_identity_membership_and_threshold_are_read_only():
    authority = _authority()
    certificate = authority.authorize(_intent())
    registry = _registry(authority)
    before = {
        "witness_ids": authority.witness_ids,
        "authority_id": authority.authority_id,
        "quorum": authority.quorum,
        "configuration_digest": authority.configuration_digest,
    }
    attempted = {
        "witness_ids": ("attacker-a", "attacker-b", "attacker-c"),
        "authority_id": "attacker-controlled-dr",
        "quorum": 1,
        "configuration_digest": "f" * 64,
    }

    for attribute, value in attempted.items():
        with pytest.raises(AttributeError):
            setattr(authority, attribute, value)

    assert {
        "witness_ids": authority.witness_ids,
        "authority_id": authority.authority_id,
        "quorum": authority.quorum,
        "configuration_digest": authority.configuration_digest,
    } == before
    assert authority.verify_current(certificate)
    assert registry.activate(certificate, authority) == 5
