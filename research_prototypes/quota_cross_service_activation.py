"""Executable in-memory model of cross-service recovery activation.

This is a deterministic protocol probe, not durable storage, cryptography,
distributed consensus, or a production adapter. The intent archive and witness
are independently retained trust-boundary models; their Python objects are not
security credentials.
"""
from __future__ import annotations

from dataclasses import dataclass
from threading import RLock


def _validate_transition_id(transition_id: object) -> None:
    if not isinstance(transition_id, str) or not transition_id:
        raise ValueError("invalid transition id")


@dataclass(frozen=True, slots=True)
class Activation:
    transition_id: str
    certificate_digest: str
    source_epoch: int
    target_epoch: int
    predecessor: str
    target: str

    def validate(self) -> None:
        if not isinstance(self.transition_id, str) or not self.transition_id:
            raise ValueError("invalid transition id")
        for value in (self.certificate_digest, self.predecessor, self.target):
            if not isinstance(value, str) or not value:
                raise ValueError("invalid activation digest")
        for value in (self.source_epoch, self.target_epoch):
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise ValueError("invalid activation epoch")
        if self.target_epoch != self.source_epoch + 1:
            raise ValueError("activation epoch must advance exactly once")


@dataclass(frozen=True, slots=True)
class AuthorizedIntent:
    activation: Activation
    authority_epoch: int


@dataclass(frozen=True, slots=True)
class Prepared:
    activation: Activation


@dataclass(frozen=True, slots=True)
class WitnessReceipt:
    transition_id: str
    activation: Activation
    witness_revision: int


class IntentArchive:
    """Independently retained archive of intents accepted by a trusted issuer.

    record_authorized() represents an authenticated authority boundary. The
    in-memory implementation does not implement signatures or access control.
    The authority epoch is pinned at construction; rotation requires a new
    archive instance and an explicit external migration protocol.
    """

    def __init__(self, *, authority_epoch: int = 1):
        if isinstance(authority_epoch, bool) or not isinstance(authority_epoch, int) or authority_epoch < 0:
            raise ValueError("invalid authority epoch")
        self._authority_epoch = authority_epoch
        self._intents: dict[str, AuthorizedIntent] = {}
        self._lock = RLock()

    @property
    def active_epoch(self) -> int:
        return self._active_epoch

    @property
    def active_configuration(self) -> str:
        return self._active_configuration

    @property
    def authority_epoch(self) -> int:
        return self._authority_epoch

    def record_authorized(self, activation: Activation) -> AuthorizedIntent:
        activation.validate()
        with self._lock:
            prior = self._intents.get(activation.transition_id)
            candidate = AuthorizedIntent(activation, self.authority_epoch)
            if prior is not None:
                if prior != candidate:
                    raise ValueError("archive transition id conflict")
                return prior
            self._intents[activation.transition_id] = candidate
            return candidate

    def query(self, transition_id: str) -> AuthorizedIntent | None:
        _validate_transition_id(transition_id)
        with self._lock:
            return self._intents.get(transition_id)


class ExternalWitness:
    """Linearizable-CAS-shaped witness with idempotency in this model."""

    def __init__(self, *, head: str, revision: int = 0):
        if not isinstance(head, str) or not head:
            raise ValueError("invalid witness head")
        if isinstance(revision, bool) or not isinstance(revision, int) or revision < 0:
            raise ValueError("invalid witness revision")
        self._head = head
        self._revision = revision
        self._receipts: dict[str, WitnessReceipt] = {}
        self._lock = RLock()

    @property
    def head(self) -> str:
        return self._head

    @property
    def revision(self) -> int:
        return self._revision

    def compare_and_swap(self, activation: Activation) -> WitnessReceipt:
        activation.validate()
        with self._lock:
            prior = self._receipts.get(activation.transition_id)
            if prior is not None:
                if prior.activation != activation:
                    raise ValueError("witness transition id conflict")
                return prior
            if activation.predecessor != self._head:
                raise ValueError("witness predecessor mismatch")
            self._revision += 1
            self._head = activation.target
            receipt = WitnessReceipt(activation.transition_id, activation, self._revision)
            self._receipts[activation.transition_id] = receipt
            return receipt

    def query(self, transition_id: str) -> WitnessReceipt | None:
        _validate_transition_id(transition_id)
        with self._lock:
            return self._receipts.get(transition_id)


class ActivationRegistry:
    """Registry journal; PREPARED is never an active epoch."""

    def __init__(self, *, active_epoch: int, active_configuration: str,
                 authority_epoch: int = 1):
        if isinstance(active_epoch, bool) or not isinstance(active_epoch, int) or active_epoch < 0:
            raise ValueError("invalid active epoch")
        if isinstance(authority_epoch, bool) or not isinstance(authority_epoch, int) or authority_epoch < 0:
            raise ValueError("invalid authority epoch")
        if not isinstance(active_configuration, str) or not active_configuration:
            raise ValueError("invalid active configuration")
        self._active_epoch = active_epoch
        self._active_configuration = active_configuration
        self._authority_epoch = authority_epoch
        self._prepared: dict[str, Prepared] = {}
        self._committed: dict[str, WitnessReceipt] = {}
        self._lock = RLock()

    @property
    def authority_epoch(self) -> int:
        return self._authority_epoch

    def prepare(self, activation: Activation, archive: IntentArchive) -> Prepared:
        activation.validate()
        if not isinstance(archive, IntentArchive):
            raise ValueError("trusted intent archive required")
        intent = archive.query(activation.transition_id)
        if intent != AuthorizedIntent(activation, self.authority_epoch):
            raise ValueError("activation is not authorized in pinned archive epoch")
        with self._lock:
            committed = self._committed.get(activation.transition_id)
            if committed is not None:
                if committed.activation != activation:
                    raise ValueError("registry transition id conflict")
                return Prepared(activation)
            prior = self._prepared.get(activation.transition_id)
            if prior is not None:
                if prior.activation != activation:
                    raise ValueError("registry transition id conflict")
                return prior
            if activation.source_epoch != self._active_epoch:
                raise ValueError("registry source epoch mismatch")
            self._prepared[activation.transition_id] = Prepared(activation)
            return self._prepared[activation.transition_id]

    def commit(self, receipt: WitnessReceipt, witness: ExternalWitness) -> int:
        """Activate only when the supplied witness retains this exact receipt."""
        if not isinstance(receipt, WitnessReceipt) or not isinstance(witness, ExternalWitness):
            raise ValueError("invalid witness receipt")
        if (not isinstance(receipt.transition_id, str) or not receipt.transition_id
                or isinstance(receipt.witness_revision, bool)
                or not isinstance(receipt.witness_revision, int)
                or receipt.witness_revision < 1):
            raise ValueError("invalid witness receipt")
        try:
            receipt.activation.validate()
        except (AttributeError, TypeError, ValueError):
            raise ValueError("invalid witness receipt") from None
        if receipt.transition_id != receipt.activation.transition_id:
            raise ValueError("invalid witness receipt")
        if witness.query(receipt.transition_id) != receipt:
            raise ValueError("receipt is not present in external witness")
        with self._lock:
            prior = self._committed.get(receipt.transition_id)
            if prior is not None:
                if prior != receipt:
                    raise ValueError("committed receipt conflict")
                return self._active_epoch
            prepared = self._prepared.get(receipt.transition_id)
            if prepared is None or prepared.activation != receipt.activation:
                raise ValueError("receipt does not match prepared intent")
            activation = prepared.activation
            if activation.source_epoch != self._active_epoch:
                raise ValueError("registry source epoch mismatch")
            self._active_epoch = activation.target_epoch
            self._active_configuration = activation.target
            self._committed[receipt.transition_id] = receipt
            del self._prepared[receipt.transition_id]
            return self._active_epoch

    def recover(self, witness: ExternalWitness, archive: IntentArchive,
                transition_id: str) -> int | None:
        """Rebuild PREPARED only from a pinned authorized intent plus exact witness receipt."""
        _validate_transition_id(transition_id)
        with self._lock:
            if transition_id in self._committed:
                return self._active_epoch
        intent = archive.query(transition_id)
        receipt = witness.query(transition_id)
        if intent is None or receipt is None:
            return None
        if intent.authority_epoch != self.authority_epoch:
            return None
        if intent.activation != receipt.activation:
            return None
        activation = intent.activation
        if activation.source_epoch != self._active_epoch:
            return None
        # Reconstruct only the exact archived, authority-epoch-pinned intent.
        with self._lock:
            existing = self._prepared.get(transition_id)
            if existing is not None and existing.activation != activation:
                raise ValueError("recovered intent conflicts with prepared state")
            self._prepared[transition_id] = Prepared(activation)
        return self.commit(receipt, witness)

    def is_prepared(self, transition_id: str) -> bool:
        _validate_transition_id(transition_id)
        with self._lock:
            return transition_id in self._prepared

    def is_committed(self, transition_id: str) -> bool:
        _validate_transition_id(transition_id)
        with self._lock:
            return transition_id in self._committed


def activate(registry: ActivationRegistry, witness: ExternalWitness,
             archive: IntentArchive, activation: Activation, *,
             stop_after: str | None = None) -> int | None:
    """Record authorized intent, prepare, CAS witness, and commit by phase."""
    archive.record_authorized(activation)
    registry.prepare(activation, archive)
    if stop_after == "prepare":
        return None
    receipt = witness.compare_and_swap(activation)
    if stop_after == "witness":
        return None
    return registry.commit(receipt, witness)
