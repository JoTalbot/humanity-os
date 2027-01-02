"""Executable model of dual-majority membership reconfiguration.

This is a deterministic state-machine model, not a consensus implementation.
Certificates are abstract signer sets; cryptographic authentication, replicated
log commitment, and durable storage are outside this model.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class Phase(str, Enum):
    STABLE = "stable"
    JOINT = "joint"


class ReconfigurationError(ValueError):
    """A transition or certificate violates the modeled safety contract."""


@dataclass(frozen=True, slots=True)
class Configuration:
    config_id: str
    epoch: int
    members: frozenset[str]
    quorum: int

    def __post_init__(self) -> None:
        if not isinstance(self.config_id, str) or not self.config_id:
            raise ValueError("config_id must be non-empty")
        if type(self.epoch) is not int or self.epoch < 0:
            raise ValueError("epoch must be a non-negative integer")
        if not isinstance(self.members, frozenset) or not self.members:
            raise ValueError("members must be a non-empty frozenset")
        if any(not isinstance(member, str) or not member for member in self.members):
            raise ValueError("member identities must be non-empty strings")
        if type(self.quorum) is not int or not 1 <= self.quorum <= len(self.members):
            raise ValueError("quorum must be within membership size")


@dataclass(frozen=True, slots=True)
class JointCertificate:
    """Abstract dual-majority certificate bound to one transition and action."""

    old_config_id: str
    new_config_id: str
    old_epoch: int
    new_epoch: int
    transition_id: str
    action: str
    signers: frozenset[str]


@dataclass(frozen=True, slots=True)
class ReconfigurationSnapshot:
    phase: Phase
    active: Configuration
    target: Configuration | None = None
    transition_id: str | None = None
    highest_epoch: int = 0


class ReconfigurationState:
    """Model the STABLE -> JOINT -> STABLE activation protocol."""

    def __init__(self, active: Configuration) -> None:
        if not isinstance(active, Configuration):
            raise TypeError("active must be a Configuration")
        self._phase = Phase.STABLE
        self._active = active
        self._target: Configuration | None = None
        self._transition_id: str | None = None
        self._highest_epoch = active.epoch

    @property
    def phase(self) -> Phase:
        return self._phase

    @property
    def active(self) -> Configuration:
        return self._active

    @property
    def target(self) -> Configuration | None:
        return self._target

    @property
    def highest_epoch(self) -> int:
        return self._highest_epoch

    def propose(self, target: Configuration, transition_id: str) -> None:
        """Record intent only; the active quorum rule does not change."""
        if self._phase is not Phase.STABLE:
            raise ReconfigurationError("a transition is already active")
        if not isinstance(target, Configuration):
            raise TypeError("target must be a Configuration")
        if target.epoch <= self._highest_epoch:
            raise ReconfigurationError("target epoch must exceed the durable high-water epoch")
        if target.config_id == self._active.config_id:
            raise ReconfigurationError("target configuration must have a new identity")
        if not isinstance(transition_id, str) or not transition_id:
            raise ValueError("transition_id must be non-empty")
        self._target = target
        self._transition_id = transition_id

    def enter_joint(self, certificate: JointCertificate) -> None:
        """Activate joint quorum rules only after a matching dual-majority cert."""
        self._require_pending()
        self._validate_certificate(certificate, action="enter_joint")
        self._phase = Phase.JOINT
        self._highest_epoch = self._target.epoch  # type: ignore[union-attr]

    def finalize(self, certificate: JointCertificate) -> None:
        """Activate the new stable configuration after a joint decision."""
        if self._phase is not Phase.JOINT:
            raise ReconfigurationError("finalization requires committed JOINT state")
        self._require_pending()
        self._validate_certificate(certificate, action="finalize")
        self._active = self._target  # type: ignore[assignment]
        self._target = None
        self._transition_id = None
        self._phase = Phase.STABLE

    def abort(self, certificate: JointCertificate) -> None:
        """Abort only through an explicit dual-majority decision while JOINT."""
        if self._phase is not Phase.JOINT:
            raise ReconfigurationError("abort requires committed JOINT state")
        self._require_pending()
        self._validate_certificate(certificate, action="abort")
        # Re-enter old membership under the consumed epoch; never un-fence old leaders.
        old = self._active
        new = self._target
        assert new is not None
        self._active = Configuration(old.config_id, new.epoch, old.members, old.quorum)
        self._target = None
        self._transition_id = None
        self._phase = Phase.STABLE

    def accept_vote(self, *, epoch: int, config_id: str) -> None:
        """Reject stale epochs and any configuration not active for this phase."""
        if type(epoch) is not int or epoch < 0:
            raise ReconfigurationError("vote epoch must be a non-negative integer")
        if epoch < self._highest_epoch:
            raise ReconfigurationError("stale epoch is fenced")
        if self._phase is Phase.STABLE:
            if config_id != self._active.config_id or epoch != self._active.epoch:
                raise ReconfigurationError("vote does not match active stable configuration")
            return
        assert self._target is not None
        joint_id = f"joint:{self._transition_id}"
        if epoch != self._target.epoch or config_id != joint_id:
            raise ReconfigurationError("vote is not bound to the active joint configuration")

    def snapshot(self) -> ReconfigurationSnapshot:
        return ReconfigurationSnapshot(
            phase=self._phase,
            active=self._active,
            target=self._target,
            transition_id=self._transition_id,
            highest_epoch=self._highest_epoch,
        )

    @classmethod
    def recover(
        cls,
        snapshot: ReconfigurationSnapshot,
        *,
        trusted_snapshot: ReconfigurationSnapshot,
    ) -> ReconfigurationState:
        """Restore only the exact state committed by an external trusted anchor."""
        if not isinstance(snapshot, ReconfigurationSnapshot):
            raise TypeError("snapshot must be a ReconfigurationSnapshot")
        if not isinstance(trusted_snapshot, ReconfigurationSnapshot):
            raise TypeError("trusted_snapshot must be a ReconfigurationSnapshot")
        if snapshot != trusted_snapshot:
            raise ReconfigurationError("snapshot does not match external trusted anchor")
        if not isinstance(snapshot.phase, Phase):
            raise ReconfigurationError("invalid phase")
        if not isinstance(snapshot.active, Configuration):
            raise ReconfigurationError("invalid active configuration")
        if type(snapshot.highest_epoch) is not int or snapshot.highest_epoch < snapshot.active.epoch:
            raise ReconfigurationError("invalid epoch high-water mark")
        if snapshot.phase is Phase.STABLE:
            if snapshot.target is not None or snapshot.transition_id is not None:
                raise ReconfigurationError("stable snapshot cannot retain pending transition")
            if snapshot.highest_epoch != snapshot.active.epoch:
                raise ReconfigurationError("stable active epoch must equal epoch high-water mark")
        else:
            if not isinstance(snapshot.target, Configuration):
                raise ReconfigurationError("joint snapshot requires target configuration")
            if snapshot.target.config_id == snapshot.active.config_id:
                raise ReconfigurationError("joint target must have a new configuration identity")
            if not isinstance(snapshot.transition_id, str) or not snapshot.transition_id:
                raise ReconfigurationError("joint snapshot requires transition ID")
            if snapshot.target.epoch != snapshot.highest_epoch:
                raise ReconfigurationError("joint target epoch must equal high-water epoch")
            if snapshot.target.epoch <= snapshot.active.epoch:
                raise ReconfigurationError("joint target epoch must advance")
        state = cls(snapshot.active)
        state._phase = snapshot.phase
        state._target = snapshot.target
        state._transition_id = snapshot.transition_id
        state._highest_epoch = snapshot.highest_epoch
        return state

    def _require_pending(self) -> None:
        if self._target is None or self._transition_id is None:
            raise ReconfigurationError("no pending transition")

    def _validate_certificate(self, cert: JointCertificate, *, action: str) -> None:
        old = self._active
        new = self._target
        assert new is not None
        if not isinstance(cert, JointCertificate):
            raise TypeError("certificate must be a JointCertificate")
        expected = (
            old.config_id,
            new.config_id,
            old.epoch,
            new.epoch,
            self._transition_id,
            action,
        )
        actual = (
            cert.old_config_id,
            cert.new_config_id,
            cert.old_epoch,
            cert.new_epoch,
            cert.transition_id,
            cert.action,
        )
        if actual != expected:
            raise ReconfigurationError("certificate binding does not match transition/action")
        if not isinstance(cert.signers, frozenset):
            raise ReconfigurationError("certificate signers must be a frozenset")
        if not cert.signers <= old.members | new.members:
            raise ReconfigurationError("certificate contains a non-member signer")
        if len(cert.signers & old.members) < old.quorum:
            raise ReconfigurationError("certificate lacks old-configuration quorum")
        if len(cert.signers & new.members) < new.quorum:
            raise ReconfigurationError("certificate lacks new-configuration quorum")
