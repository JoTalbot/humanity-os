"""Adversarial tests for the abstract dual-majority reconfiguration model."""
import pytest

from research_prototypes.reconfiguration_state import (
    Configuration,
    JointCertificate,
    Phase,
    ReconfigurationError,
    ReconfigurationState,
)


@pytest.fixture
def configurations():
    old = Configuration("cfg-old", 4, frozenset({"a", "b", "c", "d", "e"}), 3)
    new = Configuration("cfg-new", 5, frozenset({"c", "d", "e", "f", "g"}), 3)
    return old, new


def certificate(old, new, transition_id, action, signers=None):
    return JointCertificate(
        old.config_id,
        new.config_id,
        old.epoch,
        new.epoch,
        transition_id,
        action,
        frozenset(signers if signers is not None else {"c", "d", "e"}),
    )


def test_proposal_does_not_change_active_quorum_rule(configurations):
    old, new = configurations
    state = ReconfigurationState(old)
    state.propose(new, "tx-1")
    assert state.phase is Phase.STABLE
    assert state.active == old
    state.accept_vote(epoch=old.epoch, config_id=old.config_id)
    with pytest.raises(ReconfigurationError):
        state.accept_vote(epoch=new.epoch, config_id=new.config_id)


def test_joint_activation_requires_dual_majority_and_bound_certificate(configurations):
    old, new = configurations
    state = ReconfigurationState(old)
    state.propose(new, "tx-1")
    insufficient = certificate(old, new, "tx-1", "enter_joint", {"a", "b", "c"})
    with pytest.raises(ReconfigurationError, match="new-configuration"):
        state.enter_joint(insufficient)
    wrong_transition = certificate(old, new, "tx-other", "enter_joint")
    with pytest.raises(ReconfigurationError, match="binding"):
        state.enter_joint(wrong_transition)
    state.enter_joint(certificate(old, new, "tx-1", "enter_joint"))
    assert state.phase is Phase.JOINT
    assert state.highest_epoch == new.epoch


def test_joint_phase_rejects_old_only_and_new_only_votes(configurations):
    old, new = configurations
    state = ReconfigurationState(old)
    state.propose(new, "tx-1")
    state.enter_joint(certificate(old, new, "tx-1", "enter_joint"))
    with pytest.raises(ReconfigurationError):
        state.accept_vote(epoch=old.epoch, config_id=old.config_id)
    with pytest.raises(ReconfigurationError):
        state.accept_vote(epoch=new.epoch, config_id="cfg-unrelated")
    state.accept_vote(epoch=new.epoch, config_id="joint:tx-1")


def test_finalization_is_joint_authorized_and_fences_old_epoch(configurations):
    old, new = configurations
    state = ReconfigurationState(old)
    state.propose(new, "tx-1")
    with pytest.raises(ReconfigurationError):
        state.finalize(certificate(old, new, "tx-1", "finalize"))
    state.enter_joint(certificate(old, new, "tx-1", "enter_joint"))
    with pytest.raises(ReconfigurationError):
        state.finalize(certificate(old, new, "tx-1", "abort"))
    state.finalize(certificate(old, new, "tx-1", "finalize"))
    assert state.phase is Phase.STABLE
    assert state.active == new
    with pytest.raises(ReconfigurationError, match="stale"):
        state.accept_vote(epoch=old.epoch, config_id=old.config_id)
    state.accept_vote(epoch=new.epoch, config_id=new.config_id)


def test_abort_requires_joint_certificate_and_never_reuses_epoch(configurations):
    old, new = configurations
    state = ReconfigurationState(old)
    state.propose(new, "tx-1")
    with pytest.raises(ReconfigurationError):
        state.abort(certificate(old, new, "tx-1", "abort"))
    state.enter_joint(certificate(old, new, "tx-1", "enter_joint"))
    state.abort(certificate(old, new, "tx-1", "abort"))
    assert state.phase is Phase.STABLE
    assert state.active == Configuration(old.config_id, new.epoch, old.members, old.quorum)
    assert state.highest_epoch == new.epoch
    with pytest.raises(ReconfigurationError, match="stale"):
        state.accept_vote(epoch=old.epoch, config_id=old.config_id)
    state.accept_vote(epoch=new.epoch, config_id=old.config_id)
    with pytest.raises(ReconfigurationError):
        state.propose(Configuration("cfg-third", 5, frozenset({"x"}), 1), "tx-2")
    state.propose(Configuration("cfg-third", 6, frozenset({"x"}), 1), "tx-3")


def test_restart_preserves_joint_phase_and_rejects_rollback(configurations):
    old, new = configurations
    state = ReconfigurationState(old)
    state.propose(new, "tx-1")
    state.enter_joint(certificate(old, new, "tx-1", "enter_joint"))
    recovered = ReconfigurationState.recover(
        state.snapshot(), trusted_snapshot=state.snapshot()
    )
    assert recovered.phase is Phase.JOINT
    assert recovered.target == new
    with pytest.raises(ReconfigurationError):
        recovered.accept_vote(epoch=old.epoch, config_id=old.config_id)
    stale_snapshot = type(state.snapshot())(
        phase=Phase.STABLE,
        active=old,
        target=None,
        transition_id=None,
        highest_epoch=old.epoch,
    )
    with pytest.raises(ReconfigurationError, match="external trusted anchor"):
        ReconfigurationState.recover(
            stale_snapshot, trusted_snapshot=state.snapshot()
        )


def test_certificate_cannot_be_replayed_across_actions_or_configs(configurations):
    old, new = configurations
    state = ReconfigurationState(old)
    state.propose(new, "tx-1")
    state.enter_joint(certificate(old, new, "tx-1", "enter_joint"))
    forged = JointCertificate(
        old.config_id,
        "cfg-other",
        old.epoch,
        new.epoch,
        "tx-1",
        "finalize",
        frozenset({"c", "d", "e"}),
    )
    with pytest.raises(ReconfigurationError, match="binding"):
        state.finalize(forged)


def test_joint_certificate_rejects_signers_outside_union(configurations):
    old, new = configurations
    state = ReconfigurationState(old)
    state.propose(new, "tx-1")
    cert = certificate(old, new, "tx-1", "enter_joint", {"c", "d", "e", "intruder"})
    with pytest.raises(ReconfigurationError, match="non-member"):
        state.enter_joint(cert)


@pytest.mark.parametrize(
    "target",
    [
        Configuration("same-epoch", 4, frozenset({"x"}), 1),
        Configuration("empty-ish", 5, frozenset({"x"}), 1),
    ],
)
def test_target_epoch_must_advance(configurations, target):
    old, _ = configurations
    state = ReconfigurationState(old)
    if target.config_id == "empty-ish":
        target = Configuration("same-config", 5, old.members, 1)
    else:
        target = Configuration(target.config_id, target.epoch, target.members, 1)
    if target.epoch <= old.epoch:
        with pytest.raises(ReconfigurationError):
            state.propose(target, "tx-1")


def test_recovery_rejects_joint_target_reusing_active_configuration_id(configurations):
    old, new = configurations
    snapshot_type = type(ReconfigurationState(old).snapshot())
    malformed = snapshot_type(
        phase=Phase.JOINT,
        active=old,
        target=Configuration(old.config_id, new.epoch, new.members, new.quorum),
        transition_id="tx-reused-config",
        highest_epoch=new.epoch,
    )
    # Even an exact byte-for-byte trusted-anchor match must satisfy the model's
    # semantic transition invariants; trust does not make an impossible state valid.
    with pytest.raises(ReconfigurationError, match="new configuration identity"):
        ReconfigurationState.recover(malformed, trusted_snapshot=malformed)
