from dataclasses import replace

import pytest

from research_prototypes.quota_cross_service_activation import (
    Activation,
    ActivationRegistry,
    ExternalWitness,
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


def _services():
    return ActivationRegistry(active_epoch=4, active_configuration="cfg-4"), ExternalWitness(head="head-4")


def test_prepare_does_not_activate_epoch():
    registry, witness = _services()
    assert activate(registry, witness, _activation(), stop_after="prepare") is None
    assert registry.active_epoch == 4
    assert registry.is_prepared("rollover-5")
    assert witness.head == "head-4"


def test_crash_after_prepare_recovers_by_retrying_same_cas():
    registry, witness = _services()
    activate(registry, witness, _activation(), stop_after="prepare")
    assert registry.recover(witness, "rollover-5") is None
    assert activate(registry, witness, _activation()) == 5
    assert registry.is_committed("rollover-5")


def test_lost_witness_response_recovers_from_receipt():
    registry, witness = _services()
    activate(registry, witness, _activation(), stop_after="witness")
    assert registry.active_epoch == 4
    assert witness.head == "head-5"
    assert registry.recover(witness, "rollover-5") == 5
    assert registry.recover(witness, "rollover-5") == 5


def test_exact_witness_retry_returns_original_receipt():
    _, witness = _services()
    activation = _activation()
    first = witness.compare_and_swap(activation)
    assert witness.compare_and_swap(activation) == first
    assert witness.revision == 1


def test_transition_id_reuse_with_different_payload_fails_closed():
    _, witness = _services()
    witness.compare_and_swap(_activation())
    with pytest.raises(ValueError, match="transition id conflict"):
        witness.compare_and_swap(_activation(target="attacker-head"))


def test_competing_activations_from_one_predecessor_have_one_winner():
    registry, witness = _services()
    first = _activation()
    second = _activation(transition_id="other", target="head-other")
    registry.prepare(first)
    registry.prepare(second)
    receipt = witness.compare_and_swap(first)
    registry.commit(receipt, witness)
    with pytest.raises(ValueError, match="predecessor mismatch"):
        witness.compare_and_swap(second)
    assert registry.active_epoch == 5
    assert not registry.is_committed("other")


def test_unavailable_or_unknown_witness_receipt_keeps_intent_pending():
    registry, witness = _services()
    activate(registry, witness, _activation(), stop_after="prepare")
    assert registry.recover(witness, "rollover-5") is None
    assert registry.is_prepared("rollover-5")
    assert registry.active_epoch == 4


def test_receipt_must_match_exact_prepared_intent():
    registry, witness = _services()
    activation = _activation()
    registry.prepare(activation)
    receipt = witness.compare_and_swap(activation)
    forged = replace(receipt, activation=replace(activation, target="other"))
    with pytest.raises(ValueError, match="not present in external witness"):
        registry.commit(forged, witness)
    assert registry.active_epoch == 4


def test_registry_rejects_structurally_valid_but_unissued_receipt():
    registry, witness = _services()
    activation = _activation()
    registry.prepare(activation)
    forged = WitnessReceipt("rollover-5", activation, 1)

    with pytest.raises(ValueError, match="not present in external witness"):
        registry.commit(forged, witness)

    assert registry.active_epoch == 4
    assert registry.active_configuration == "cfg-4"
    assert registry.is_prepared("rollover-5")
    assert witness.head == "head-4"
    assert witness.revision == 0


def test_registry_rejects_receipt_from_another_witness():
    registry, witness = _services()
    activation = _activation()
    registry.prepare(activation)
    other_witness = ExternalWitness(head="head-4")
    foreign_receipt = other_witness.compare_and_swap(activation)

    with pytest.raises(ValueError, match="not present in external witness"):
        registry.commit(foreign_receipt, witness)

    assert registry.active_epoch == 4
    assert witness.head == "head-4"


def test_registry_rejects_stale_source_epoch_before_prepare():
    registry, _ = _services()
    with pytest.raises(ValueError, match="source epoch"):
        registry.prepare(_activation(source_epoch=3, target_epoch=4))


def test_invalid_bool_epoch_is_not_accepted_as_integer():
    registry, witness = _services()
    with pytest.raises(ValueError, match="invalid activation epoch"):
        activate(registry, witness, _activation(target_epoch=True))


@pytest.mark.parametrize("revision", [0, -1, True, "1"])
def test_registry_rejects_invalid_witness_receipt_revision(revision):
    registry, witness = _services()
    activation = _activation()
    registry.prepare(activation)
    receipt = witness.compare_and_swap(activation)
    forged = replace(receipt, witness_revision=revision)
    with pytest.raises(ValueError, match="invalid witness receipt"):
        registry.commit(forged, witness)
    assert registry.active_epoch == 4
    assert registry.is_prepared("rollover-5")


def test_registry_rejects_receipt_with_mismatched_transition_identity():
    registry, witness = _services()
    activation = _activation()
    registry.prepare(activation)
    receipt = witness.compare_and_swap(activation)
    forged = replace(receipt, transition_id="different-id")
    with pytest.raises(ValueError, match="invalid witness receipt"):
        registry.commit(forged, witness)
    assert registry.active_epoch == 4


def test_retry_after_registry_commit_response_loss_is_idempotent():
    registry, witness = _services()
    activation = _activation()
    first_result = activate(registry, witness, activation)
    assert first_result == 5

    # Simulate the caller losing the response after the registry's durable
    # commit: replay the same operation against the retained service records.
    retry_result = activate(registry, witness, activation)
    assert retry_result == 5
    assert registry.active_epoch == 5
    assert registry.active_configuration == "head-5"
    assert registry.is_committed("rollover-5")
    assert witness.revision == 1


def test_restored_registry_without_intent_does_not_trust_or_rewind_witness_receipt():
    # The witness survives independently, but the restored registry snapshot
    # has lost both PREPARED and COMMITTED transition records.
    _, witness = _services()
    activation = _activation()
    witness_receipt = witness.compare_and_swap(activation)
    assert witness_receipt.witness_revision == 1
    assert witness.head == "head-5"

    restored_registry = ActivationRegistry(
        active_epoch=4, active_configuration="cfg-4"
    )
    assert restored_registry.recover(witness, "rollover-5") is None
    assert restored_registry.active_epoch == 4
    assert restored_registry.active_configuration == "cfg-4"
    assert not restored_registry.is_prepared("rollover-5")
    assert not restored_registry.is_committed("rollover-5")

    # A new transition based on the stale registry/witness predecessor cannot
    # overwrite the independently advanced witness.
    competing = _activation(
        transition_id="replacement-transition", target="replacement-head"
    )
    restored_registry.prepare(competing)
    with pytest.raises(ValueError, match="predecessor mismatch"):
        witness.compare_and_swap(competing)
    assert restored_registry.active_epoch == 4
    assert witness.head == "head-5"
    assert witness.query("rollover-5") == witness_receipt
