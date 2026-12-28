"""Independent disaster-recovery authority model for trust-epoch rollover.

The model deliberately does not call or depend on the failed old quorum.
Its acknowledgements are structural crash-fault evidence, not signatures.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import re
from threading import RLock

from research_prototypes.quota_rollback_witness import (
    DurableAnchor,
    WitnessRecord,
    compare_anchor_to_witness,
)

_HEX = re.compile(r"^[0-9a-f]{64}$")
ZERO = "0" * 64


def _digest(value: object) -> bool:
    return isinstance(value, str) and _HEX.fullmatch(value) is not None


@dataclass(frozen=True, slots=True)
class RecoveryIntent:
    source_authority_id: str
    source_configuration_digest: str
    prior_trust_epoch: int
    new_trust_epoch: int
    new_configuration_digest: str
    transition_id: str
    continuity: str
    checkpoint_sequence: int | None
    checkpoint_revision: int | None
    checkpoint_digest: str | None


@dataclass(frozen=True, slots=True)
class RecoveryAck:
    witness_id: str
    sequence: int
    intent_digest: str


@dataclass(frozen=True, slots=True)
class RecoveryCertificate:
    authority_id: str
    configuration_digest: str
    sequence: int
    intent: RecoveryIntent
    intent_digest: str
    acknowledgements: tuple[RecoveryAck, ...]


def _validate_intent(intent: RecoveryIntent) -> None:
    if not isinstance(intent, RecoveryIntent):
        raise ValueError("invalid recovery intent")
    for value in (
        intent.source_authority_id,
        intent.transition_id,
    ):
        if not isinstance(value, str) or not value:
            raise ValueError("invalid recovery identity")
    if not _digest(intent.source_configuration_digest):
        raise ValueError("invalid source configuration digest")
    if not _digest(intent.new_configuration_digest):
        raise ValueError("invalid new configuration digest")
    for value in (intent.prior_trust_epoch, intent.new_trust_epoch):
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise ValueError("invalid recovery epoch")
    if intent.new_trust_epoch != intent.prior_trust_epoch + 1:
        raise ValueError("recovery epoch must advance exactly once")
    if intent.continuity == "unknown":
        if any(value is not None for value in (
            intent.checkpoint_sequence,
            intent.checkpoint_revision,
            intent.checkpoint_digest,
        )):
            raise ValueError("unknown continuity cannot claim a checkpoint")
    elif intent.continuity == "preserved":
        if (
            isinstance(intent.checkpoint_sequence, bool)
            or not isinstance(intent.checkpoint_sequence, int)
            or intent.checkpoint_sequence < 0
            or isinstance(intent.checkpoint_revision, bool)
            or not isinstance(intent.checkpoint_revision, int)
            or intent.checkpoint_revision < 0
            or not _digest(intent.checkpoint_digest)
        ):
            raise ValueError("preserved continuity requires a valid checkpoint")
        if intent.checkpoint_sequence == 0:
            if intent.checkpoint_revision != 0 or intent.checkpoint_digest != ZERO:
                raise ValueError("invalid genesis checkpoint")
        elif not 0 < intent.checkpoint_revision <= intent.checkpoint_sequence:
            raise ValueError("invalid checkpoint sequence/revision")
    else:
        raise ValueError("continuity must be preserved or unknown")


def _intent_digest(intent: RecoveryIntent) -> str:
    _validate_intent(intent)
    payload = {
        "checkpoint_digest": intent.checkpoint_digest,
        "checkpoint_revision": intent.checkpoint_revision,
        "checkpoint_sequence": intent.checkpoint_sequence,
        "continuity": intent.continuity,
        "new_configuration_digest": intent.new_configuration_digest,
        "new_trust_epoch": intent.new_trust_epoch,
        "prior_trust_epoch": intent.prior_trust_epoch,
        "source_authority_id": intent.source_authority_id,
        "source_configuration_digest": intent.source_configuration_digest,
        "transition_id": intent.transition_id,
        "type": "independent-recovery-rollover-v1",
    }
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


class RecoveryQuorum:
    """Independent majority authority; no reference to the old quorum exists."""

    def __init__(self, witness_ids: tuple[str, ...], *, authority_id: str):
        if (
            not isinstance(witness_ids, tuple)
            or len(witness_ids) < 3
            or any(not isinstance(item, str) or not item for item in witness_ids)
            or len(set(witness_ids)) != len(witness_ids)
        ):
            raise ValueError("recovery witnesses must be unique named members")
        if not isinstance(authority_id, str) or not authority_id:
            raise ValueError("recovery authority id is required")
        self._witness_ids = witness_ids
        self._authority_id = authority_id
        self._quorum = len(witness_ids) // 2 + 1
        self._configuration_digest = hashlib.sha256(
            json.dumps(
                {"authority_id": authority_id, "witness_ids": sorted(witness_ids)},
                sort_keys=True, separators=(",", ":"),
            ).encode()
        ).hexdigest()
        self._states = {item: (0, ZERO) for item in witness_ids}
        self._receipts: dict[str, RecoveryCertificate] = {}
        self._lock = RLock()

    @property
    def witness_ids(self) -> tuple[str, ...]:
        return self._witness_ids

    @property
    def authority_id(self) -> str:
        return self._authority_id

    @property
    def quorum(self) -> int:
        return self._quorum

    @property
    def configuration_digest(self) -> str:
        return self._configuration_digest

    def _validated_witness_state(self, witness_id: str) -> tuple[int, str]:
        state = self._states.get(witness_id)
        if not isinstance(state, tuple) or len(state) != 2:
            raise ValueError("invalid recovery witness state")
        sequence, digest = state
        if (
            isinstance(sequence, bool)
            or not isinstance(sequence, int)
            or sequence < 0
            or not _digest(digest)
        ):
            raise ValueError("invalid recovery witness state")
        return sequence, digest

    def authorize(
        self, intent: RecoveryIntent, *, available: tuple[str, ...] | None = None
    ) -> RecoveryCertificate:
        # The predecessor check, witness updates, and retained receipt form one
        # local state transition. Without this lock, concurrent callers could
        # both validate the same predecessor and overwrite one another's acks.
        with self._lock:
            return self._authorize_locked(intent, available=available)

    def _authorize_locked(
        self, intent: RecoveryIntent, *, available: tuple[str, ...] | None = None
    ) -> RecoveryCertificate:
        _validate_intent(intent)
        digest = _intent_digest(intent)
        prior = self._receipts.get(intent.transition_id)
        if prior is not None:
            if prior.intent != intent:
                raise ValueError("recovery transition id conflict")
            return prior
        selected = self.witness_ids if available is None else available
        if (
            not isinstance(selected, tuple)
            or any(not isinstance(item, str) or item not in self._states for item in selected)
            or len(set(selected)) != len(selected)
        ):
            raise ValueError("invalid recovery witness selector")
        if len(selected) < self.quorum:
            raise ValueError("independent recovery quorum unavailable")
        # Do not let bool-as-int or malformed mutable records become a
        # predecessor. Validate before deriving the next sequence or mutating
        # any witness.
        predecessors = {self._validated_witness_state(item) for item in selected}
        if len(predecessors) != 1:
            raise ValueError("recovery quorum predecessor mismatch")
        predecessor_sequence, _ = next(iter(predecessors))
        sequence = predecessor_sequence + 1
        acknowledgements = []
        for member in selected:
            self._states[member] = (sequence, digest)
            acknowledgements.append(RecoveryAck(member, sequence, digest))
        certificate = RecoveryCertificate(
            self.authority_id, self.configuration_digest, sequence,
            intent, digest, tuple(acknowledgements),
        )
        self._receipts[intent.transition_id] = certificate
        return certificate

    def verify_current(self, certificate: RecoveryCertificate) -> bool:
        """Validate a certificate against one consistent local authority state."""
        with self._lock:
            return self._verify_current_locked(certificate)

    def _verify_current_locked(self, certificate: RecoveryCertificate) -> bool:
        """Validate certificate shape before equality, hashing, or state lookup."""
        if not isinstance(certificate, RecoveryCertificate):
            return False
        if (
            certificate.authority_id != self.authority_id
            or certificate.configuration_digest != self.configuration_digest
            or isinstance(certificate.sequence, bool)
            or not isinstance(certificate.sequence, int)
            or certificate.sequence < 1
            or not _digest(certificate.intent_digest)
            or not isinstance(certificate.acknowledgements, tuple)
        ):
            return False
        try:
            _validate_intent(certificate.intent)
            expected = _intent_digest(certificate.intent)
        except (TypeError, ValueError):
            return False
        if expected != certificate.intent_digest:
            return False

        # Validate each record before building a set or indexing the witness
        # map. Reconstructed dataclasses can contain unhashable or wrong-typed
        # fields even though the normal constructor annotations look strict.
        members: list[str] = []
        for ack in certificate.acknowledgements:
            if not isinstance(ack, RecoveryAck):
                return False
            if (
                not isinstance(ack.witness_id, str)
                or not ack.witness_id
                or ack.witness_id not in self._states
                or isinstance(ack.sequence, bool)
                or not isinstance(ack.sequence, int)
                or ack.sequence != certificate.sequence
                or not _digest(ack.intent_digest)
                or ack.intent_digest != certificate.intent_digest
            ):
                return False
            members.append(ack.witness_id)

        if len(members) < self.quorum or len(members) != len(set(members)):
            return False
        if certificate != self._receipts.get(certificate.intent.transition_id):
            return False
        try:
            current_states = {
                ack.witness_id: self._validated_witness_state(ack.witness_id)
                for ack in certificate.acknowledgements
            }
        except ValueError:
            return False
        return all(
            current_states[ack.witness_id]
            == (certificate.sequence, certificate.intent_digest)
            for ack in certificate.acknowledgements
        )


class RecoveryEpochRegistry:
    """Local activation gate pinned to the expected old authority/configuration."""

    def __init__(
        self, *, source_authority_id: str, source_configuration_digest: str,
        active_epoch: int,
        recovery_authority_id: str,
        recovery_configuration_digest: str,
    ):
        if not isinstance(source_authority_id, str) or not source_authority_id:
            raise ValueError("source authority id is required")
        if not _digest(source_configuration_digest):
            raise ValueError("source configuration digest is invalid")
        if isinstance(active_epoch, bool) or not isinstance(active_epoch, int) or active_epoch < 0:
            raise ValueError("active epoch is invalid")
        if not isinstance(recovery_authority_id, str) or not recovery_authority_id:
            raise ValueError("recovery authority id is required")
        if not _digest(recovery_configuration_digest):
            raise ValueError("recovery configuration digest is invalid")
        self._source_authority_id = source_authority_id
        self._source_configuration_digest = source_configuration_digest
        self._recovery_authority_id = recovery_authority_id
        self._recovery_configuration_digest = recovery_configuration_digest
        self._active_epoch = active_epoch
        self._new_configuration_digest: str | None = None
        self._receipts: dict[str, RecoveryCertificate] = {}
        self._lock = RLock()

    @property
    def source_authority_id(self) -> str:
        return self._source_authority_id

    @property
    def source_configuration_digest(self) -> str:
        return self._source_configuration_digest

    @property
    def recovery_authority_id(self) -> str:
        return self._recovery_authority_id

    @property
    def recovery_configuration_digest(self) -> str:
        return self._recovery_configuration_digest

    @property
    def active_epoch(self) -> int:
        return self._active_epoch

    @property
    def new_configuration_digest(self) -> str | None:
        return self._new_configuration_digest

    def activate(
        self, certificate: RecoveryCertificate, recovery_quorum: RecoveryQuorum
    ) -> int:
        with self._lock:
            return self._activate_locked(certificate, recovery_quorum)

    def _activate_locked(
        self, certificate: RecoveryCertificate, recovery_quorum: RecoveryQuorum
    ) -> int:
        if not isinstance(recovery_quorum, RecoveryQuorum):
            raise ValueError("independent recovery quorum is required")
        if (
            recovery_quorum.authority_id != self.recovery_authority_id
            or recovery_quorum.configuration_digest != self.recovery_configuration_digest
        ):
            raise ValueError("recovery authority domain mismatch")

        # Keep the authority state stable from certificate verification through
        # registry mutation. Calling verify_current() alone releases the
        # authority lock before activation commits, leaving a TOCTOU window in
        # which a competing authorization can supersede the certificate.
        with recovery_quorum._lock:
            if not recovery_quorum._verify_current_locked(certificate):
                raise ValueError("independent recovery certificate is not current")
            return self._commit_verified_activation(certificate)

    def activate_with_external_checkpoint(
        self,
        certificate: RecoveryCertificate,
        recovery_quorum: RecoveryQuorum,
        external_witness: WitnessRecord,
    ) -> int:
        """Require an out-of-domain monotonic head as part of activation.

        The caller supplies a read from the independently administered
        witness. The comparison is performed while both local model locks are
        held, before any epoch/configuration/receipt mutation. This models the
        mandatory gate; it does not make the read+write cross-service atomic.
        """
        with self._lock:
            if not isinstance(recovery_quorum, RecoveryQuorum):
                raise ValueError("independent recovery quorum is required")
            if (
                recovery_quorum.authority_id != self.recovery_authority_id
                or recovery_quorum.configuration_digest
                != self.recovery_configuration_digest
            ):
                raise ValueError("recovery authority domain mismatch")
            if not isinstance(certificate, RecoveryCertificate):
                raise ValueError("independent recovery certificate is not current")

            with recovery_quorum._lock:
                if not recovery_quorum._verify_current_locked(certificate):
                    raise ValueError("independent recovery certificate is not current")
                expected = DurableAnchor(
                    sequence=certificate.sequence,
                    revision=certificate.sequence,
                    digest=certificate.intent_digest,
                    receipt_id=certificate.intent.transition_id,
                )
                classification = compare_anchor_to_witness(expected, external_witness)
                if classification != "anchor_matches_witness":
                    raise ValueError(classification)
                return self._commit_verified_activation(certificate)

    def _commit_verified_activation(
        self, certificate: RecoveryCertificate
    ) -> int:

        intent = certificate.intent
        prior = self._receipts.get(intent.transition_id)
        if prior is not None:
            if prior != certificate:
                raise ValueError("recovery transition id conflict")
            return self.active_epoch
        if (
            intent.source_authority_id != self.source_authority_id
            or intent.source_configuration_digest != self.source_configuration_digest
            or intent.prior_trust_epoch != self.active_epoch
            or intent.new_trust_epoch != self.active_epoch + 1
        ):
            raise ValueError("recovery intent does not match active source epoch")
        if self.new_configuration_digest is not None:
            raise ValueError("new recovery configuration already activated")
        self._active_epoch = intent.new_trust_epoch
        self._new_configuration_digest = intent.new_configuration_digest
        self._receipts[intent.transition_id] = certificate
        return self.active_epoch
