from dataclasses import replace

import pytest

from research_prototypes.quota_cross_service_activation import (
    Activation,
    ActivationRegistry,
    ExternalWitness,
    IntentArchive,
    WitnessReceipt,
    activate,
)


def _activation(**changes):
    value = Activation(
        transition_id="rollover-5",
        certificate_digest="a" * 64,
        source_epoch=4,
        target_epoch=5,
        predecessor="head-4",
        target="head-5",
    )
    return replace(value, **changes)


def _services(*, authority_epoch=1):
    return (
        ActivationRegistry(
            active_epoch=4, active_configuration="head-4",
            authority_epoch=authority_epoch,
        ),
        ExternalWitness(head="head-4"),
        IntentArchive(authority_epoch=authority_epoch),
    )


def test_prepare_does_not_activate_epoch():
    registry, witness, archive = _services()
    assert activate(registry, witness, archive, _activation(), stop_after="prepare") is None
    assert registry.active_epoch == 4
    assert registry.is_prepared("rollover-5")
    assert witness.head == "head-4"


def test_crash_after_prepare_recovers_by_retrying_same_cas():
    registry, witness, archive = _services()
    activate(registry, witness, archive, _activation(), stop_after="prepare")
    assert registry.recover(witness, archive, "rollover-5") is None
    assert activate(registry, witness, archive, _activation()) == 5
    assert registry.is_committed("rollover-5")


def test_lost_witness_response_recovers_from_receipt_and_archived_intent():
    registry, witness, archive = _services()
    activate(registry, witness, archive, _activation(), stop_after="witness")
    assert registry.active_epoch == 4
    assert witness.head == "head-5"
    assert registry.recover(witness, archive, "rollover-5") == 5
    assert registry.recover(witness, archive, "rollover-5") == 5


def test_exact_witness_retry_returns_original_receipt():
    _, witness, _ = _services()
    activation = _activation()
    first = witness.compare_and_swap(activation)
    assert witness.compare_and_swap(activation) == first
    assert witness.revision == 1


def test_transition_id_reuse_with_different_payload_fails_closed():
    _, witness, _ = _services()
    witness.compare_and_swap(_activation())
    with pytest.raises(ValueError, match="transition id conflict"):
        witness.compare_and_swap(_activation(target="attacker-head"))


def test_competing_activations_from_one_predecessor_have_one_winner():
    registry, witness, archive = _services()
    first = _activation()
    second = _activation(transition_id="other", target="head-other")
    archive.record_authorized(first)
    archive.record_authorized(second)
    registry.prepare(first, archive)
    registry.prepare(second, archive)
    receipt = witness.compare_and_swap(first)
    registry.commit(receipt, witness)
    with pytest.raises(ValueError, match="predecessor mismatch"):
        witness.compare_and_swap(second)
    assert registry.active_epoch == 5
    assert not registry.is_committed("other")


def test_unknown_witness_receipt_keeps_intent_pending():
    registry, witness, archive = _services()
    activate(registry, witness, archive, _activation(), stop_after="prepare")
    assert registry.recover(witness, archive, "rollover-5") is None
    assert registry.is_prepared("rollover-5")
    assert registry.active_epoch == 4


def test_receipt_must_match_exact_prepared_intent():
    registry, witness, archive = _services()
    activation = _activation()
    archive.record_authorized(activation)
    registry.prepare(activation, archive)
    receipt = witness.compare_and_swap(activation)
    forged = replace(receipt, activation=replace(activation, target="other"))
    with pytest.raises(ValueError, match="not present in external witness"):
        registry.commit(forged, witness)
    assert registry.active_epoch == 4


def test_registry_rejects_structurally_valid_but_unissued_receipt():
    registry, witness, archive = _services()
    activation = _activation()
    archive.record_authorized(activation)
    registry.prepare(activation, archive)
    forged = WitnessReceipt("rollover-5", activation, 1)
    with pytest.raises(ValueError, match="not present in external witness"):
        registry.commit(forged, witness)
    assert registry.active_epoch == 4
    assert registry.is_prepared("rollover-5")
    assert witness.head == "head-4"
    assert witness.revision == 0


def test_registry_rejects_receipt_from_another_witness():
    registry, witness, archive = _services()
    activation = _activation()
    archive.record_authorized(activation)
    registry.prepare(activation, archive)
    other_witness = ExternalWitness(head="head-4")
    foreign_receipt = other_witness.compare_and_swap(activation)
    with pytest.raises(ValueError, match="not present in external witness"):
        registry.commit(foreign_receipt, witness)
    assert registry.active_epoch == 4
    assert witness.head == "head-4"


def test_registry_rejects_stale_source_epoch_before_prepare():
    registry, _, archive = _services()
    stale = _activation(source_epoch=3, target_epoch=4)
    archive.record_authorized(stale)
    with pytest.raises(ValueError, match="source epoch"):
        registry.prepare(stale, archive)


def test_invalid_bool_epoch_is_not_accepted_as_integer():
    registry, witness, archive = _services()
    with pytest.raises(ValueError, match="invalid activation epoch"):
        activate(registry, witness, archive, _activation(target_epoch=True))


@pytest.mark.parametrize("revision", [0, -1, True, "1"])
def test_registry_rejects_invalid_witness_receipt_revision(revision):
    registry, witness, archive = _services()
    activation = _activation()
    archive.record_authorized(activation)
    registry.prepare(activation, archive)
    receipt = witness.compare_and_swap(activation)
    forged = replace(receipt, witness_revision=revision)
    with pytest.raises(ValueError, match="invalid witness receipt"):
        registry.commit(forged, witness)
    assert registry.active_epoch == 4
    assert registry.is_prepared("rollover-5")


def test_registry_rejects_receipt_with_mismatched_transition_identity():
    registry, witness, archive = _services()
    activation = _activation()
    archive.record_authorized(activation)
    registry.prepare(activation, archive)
    receipt = witness.compare_and_swap(activation)
    forged = replace(receipt, transition_id="different-id")
    with pytest.raises(ValueError, match="invalid witness receipt"):
        registry.commit(forged, witness)
    assert registry.active_epoch == 4


def test_retry_after_registry_commit_response_loss_is_idempotent():
    registry, witness, archive = _services()
    activation = _activation()
    assert activate(registry, witness, archive, activation) == 5
    assert activate(registry, witness, archive, activation) == 5
    assert registry.active_epoch == 5
    assert registry.active_configuration == "head-5"
    assert registry.is_committed("rollover-5")
    assert witness.revision == 1


def test_restored_registry_recovers_only_from_archived_authorized_intent_and_receipt():
    _, witness, archive = _services()
    activation = _activation()
    archive.record_authorized(activation)
    witness_receipt = witness.compare_and_swap(activation)

    restored_registry = ActivationRegistry(
        active_epoch=4, active_configuration="head-4", authority_epoch=1
    )
    assert restored_registry.recover(witness, archive, "rollover-5") == 5
    assert restored_registry.active_epoch == 5
    assert restored_registry.active_configuration == "head-5"
    assert restored_registry.is_committed("rollover-5")
    assert witness.query("rollover-5") == witness_receipt


def test_restored_registry_refuses_receipt_without_archived_intent():
    _, witness, _ = _services()
    activation = _activation()
    witness.compare_and_swap(activation)
    empty_archive = IntentArchive(authority_epoch=1)
    restored = ActivationRegistry(active_epoch=4, active_configuration="head-4")

    assert restored.recover(witness, empty_archive, "rollover-5") is None
    assert restored.active_epoch == 4
    assert not restored.is_prepared("rollover-5")


def test_restored_registry_refuses_archive_intent_without_witness_receipt():
    _, _, archive = _services()
    activation = _activation()
    archive.record_authorized(activation)
    restored = ActivationRegistry(active_epoch=4, active_configuration="head-4")

    assert restored.recover(ExternalWitness(head="head-4"), archive, "rollover-5") is None
    assert restored.active_epoch == 4
    assert not restored.is_prepared("rollover-5")


def test_restored_registry_refuses_intent_from_different_authority_epoch():
    _, witness, archive = _services(authority_epoch=2)
    activation = _activation()
    archive.record_authorized(activation)
    witness.compare_and_swap(activation)
    restored = ActivationRegistry(
        active_epoch=4, active_configuration="head-4", authority_epoch=3
    )

    assert restored.recover(witness, archive, "rollover-5") is None
    assert restored.active_epoch == 4
    assert not restored.is_prepared("rollover-5")


def test_restored_registry_refuses_archive_witness_payload_mismatch():
    _, witness, archive = _services()
    archived = _activation()
    archive.record_authorized(archived)
    witness.compare_and_swap(_activation(target="different-target"))
    restored = ActivationRegistry(active_epoch=4, active_configuration="head-4")

    assert restored.recover(witness, archive, "rollover-5") is None
    assert restored.active_epoch == 4
    assert not restored.is_prepared("rollover-5")


def test_restored_registry_without_matching_source_epoch_does_not_reconstruct():
    _, witness, archive = _services()
    activation = _activation()
    archive.record_authorized(activation)
    witness.compare_and_swap(activation)
    stale_registry = ActivationRegistry(
        active_epoch=3, active_configuration="older-head", authority_epoch=1
    )

    assert stale_registry.recover(witness, archive, "rollover-5") is None
    assert stale_registry.active_epoch == 3
    assert not stale_registry.is_prepared("rollover-5")


def test_registry_rejects_unarchived_activation_before_prepare():
    registry, _, archive = _services()
    with pytest.raises(ValueError, match="not authorized"):
        registry.prepare(_activation(), archive)
    assert registry.active_epoch == 4
    assert not registry.is_prepared("rollover-5")

@pytest.mark.parametrize("transition_id", [None, "", [], {}, 1, True])
def test_lookup_and_recovery_reject_malformed_transition_ids(transition_id):
    registry, witness, archive = _services()

    with pytest.raises(ValueError, match="invalid transition id"):
        archive.query(transition_id)
    with pytest.raises(ValueError, match="invalid transition id"):
        witness.query(transition_id)
    with pytest.raises(ValueError, match="invalid transition id"):
        registry.recover(witness, archive, transition_id)
    with pytest.raises(ValueError, match="invalid transition id"):
        registry.is_prepared(transition_id)
    with pytest.raises(ValueError, match="invalid transition id"):
        registry.is_committed(transition_id)

    assert registry.active_epoch == 4
    assert witness.revision == 0
    assert witness.head == "head-4"


def test_authority_epoch_is_pinned_for_archive_and_registry_lifetime():
    registry, _, archive = _services()

    with pytest.raises(AttributeError):
        archive.authority_epoch = 2
    with pytest.raises(AttributeError):
        registry.authority_epoch = 2

    assert archive.authority_epoch == 1
    assert registry.authority_epoch == 1
    assert archive.query("rollover-5") is None
    assert not registry.is_prepared("rollover-5")


def test_witness_and_registry_state_are_read_only_through_public_attributes():
    registry, witness, _ = _services()

    for name, value in (
        ("head", "forged-head"),
        ("revision", 99),
    ):
        with pytest.raises(AttributeError):
            setattr(witness, name, value)

    for name, value in (
        ("active_epoch", 99),
        ("active_configuration", "forged-configuration"),
    ):
        with pytest.raises(AttributeError):
            setattr(registry, name, value)

    assert witness.head == "head-4"
    assert witness.revision == 0
    assert registry.active_epoch == 4
    assert registry.active_configuration == "head-4"
    assert activate(registry, witness, _services()[2], _activation()) == 5
    assert witness.head == "head-5"
    assert witness.revision == 1
