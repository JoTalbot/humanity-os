from dataclasses import replace

import pytest

from research_prototypes.quota_anchor_quorum import QuorumAnchor
from research_prototypes.quota_trust_epoch_rollover import (
    TrustEpochRegistry,
    authorize_rollover,
)


WITNESSES = ("w1", "w2", "w3")


def _cluster(epoch=4):
    return QuorumAnchor(
        WITNESSES, authority_id="rollover-research", trust_epoch=epoch
    )


def test_rollover_requires_quorum_and_activates_next_epoch_idempotently():
    old = _cluster()
    authorization = authorize_rollover(
        old, transition_id="rotation-5", new_epoch=5
    )
    registry = TrustEpochRegistry(active_epoch=4)

    assert registry.activate(authorization, old) == 5
    assert registry.activate(authorization, old) == 5


def test_rollover_fails_closed_without_current_quorum_head():
    old = _cluster()
    authorization = authorize_rollover(
        old, transition_id="rotation-5", new_epoch=5
    )
    # Advance again: the old authorization is now historical, not current.
    old.advance(
        operation_id="ordinary-write",
        expected=old.read_committed().snapshot,
        new_sequence=99,
        new_digest="a" * 64,
    )
    registry = TrustEpochRegistry(active_epoch=4)
    with pytest.raises(ValueError, match="current quorum head"):
        registry.activate(authorization, old)


def test_rollover_rejects_tampered_intent_and_operation_binding():
    old = _cluster()
    authorization = authorize_rollover(
        old, transition_id="rotation-5", new_epoch=5
    )
    registry = TrustEpochRegistry(active_epoch=4)
    with pytest.raises(ValueError, match="intent digest mismatch"):
        registry.activate(
            replace(authorization, intent_digest="f" * 64), old
        )


def test_rollover_rejects_epoch_skip_and_invalid_epoch_values():
    old = _cluster()
    with pytest.raises(ValueError, match="exactly the next epoch"):
        authorize_rollover(old, transition_id="skip", new_epoch=6)
    for invalid in (True, -1, 1.5, "5"):
        with pytest.raises(ValueError, match="exactly the next epoch"):
            authorize_rollover(old, transition_id="invalid", new_epoch=invalid)


def test_registry_rejects_conflicting_reuse_of_transition_id():
    old = _cluster()
    authorization = authorize_rollover(
        old, transition_id="rotation-5", new_epoch=5
    )
    registry = TrustEpochRegistry(active_epoch=4)
    registry.activate(authorization, old)
    conflicting = replace(authorization, intent_digest="e" * 64)
    with pytest.raises(ValueError, match="transition id conflict"):
        registry.activate(conflicting, old)


def test_registry_rejects_unrelated_previous_epoch():
    old = _cluster()
    authorization = authorize_rollover(
        old, transition_id="rotation-5", new_epoch=5
    )
    registry = TrustEpochRegistry(active_epoch=3)
    with pytest.raises(ValueError, match="does not match previous quorum"):
        registry.activate(authorization, old)

def test_rollover_rejects_tampered_predecessor_and_operation_id():
    from research_prototypes.quota_anchor_quorum import AnchorSnapshot

    old = _cluster()
    authorization = authorize_rollover(
        old, transition_id="rotation-5", new_epoch=5
    )
    registry = TrustEpochRegistry(active_epoch=4)

    altered_predecessor = replace(
        authorization,
        expected=AnchorSnapshot(777, "f" * 64, 777),
    )
    with pytest.raises(ValueError, match="intent digest mismatch"):
        registry.activate(altered_predecessor, old)

    altered_certificate = replace(
        authorization.certificate, operation_id="ordinary-write"
    )
    altered_operation = replace(
        authorization, certificate=altered_certificate
    )
    with pytest.raises(ValueError, match="operation id mismatch"):
        registry.activate(altered_operation, old)
