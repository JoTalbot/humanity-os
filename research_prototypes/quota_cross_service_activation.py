"""Executable in-memory model of cross-service recovery activation.

This is a deterministic protocol probe, not durable storage, cryptography,
distributed consensus, or a production adapter. Store objects represent
independently persisted services and can be retained across coordinator restart.
"""
from __future__ import annotations

from dataclasses import dataclass
from threading import RLock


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
class Prepared:
    activation: Activation


@dataclass(frozen=True, slots=True)
class WitnessReceipt:
    transition_id: str
    activation: Activation
    witness_revision: int


class ExternalWitness:
    """Linearizable-CAS-shaped witness with durable idempotency in this model."""

    def __init__(self, *, head: str, revision: int = 0):
        if not isinstance(head, str) or not head:
            raise ValueError("invalid witness head")
        if isinstance(revision, bool) or not isinstance(revision, int) or revision < 0:
            raise ValueError("invalid witness revision")
        self.head = head
        self.revision = revision
        self._receipts: dict[str, WitnessReceipt] = {}
        self._lock = RLock()

    def compare_and_swap(self, activation: Activation) -> WitnessReceipt:
        activation.validate()
        with self._lock:
            prior = self._receipts.get(activation.transition_id)
            if prior is not None:
                if prior.activation != activation:
                    raise ValueError("witness transition id conflict")
                return prior
            if activation.predecessor != self.head:
                raise ValueError("witness predecessor mismatch")
            self.revision += 1
            self.head = activation.target
            receipt = WitnessReceipt(
                activation.transition_id, activation, self.revision
            )
            self._receipts[activation.transition_id] = receipt
            return receipt

    def query(self, transition_id: str) -> WitnessReceipt | None:
        with self._lock:
            return self._receipts.get(transition_id)


class ActivationRegistry:
    """Registry journal; PREPARED is never an active epoch."""

    def __init__(self, *, active_epoch: int, active_configuration: str):
        if isinstance(active_epoch, bool) or not isinstance(active_epoch, int) or active_epoch < 0:
            raise ValueError("invalid active epoch")
        if not isinstance(active_configuration, str) or not active_configuration:
            raise ValueError("invalid active configuration")
        self.active_epoch = active_epoch
        self.active_configuration = active_configuration
        self._prepared: dict[str, Prepared] = {}
        self._committed: dict[str, WitnessReceipt] = {}
        self._lock = RLock()

    def prepare(self, activation: Activation) -> Prepared:
        activation.validate()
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
            if activation.source_epoch != self.active_epoch:
                raise ValueError("registry source epoch mismatch")
            self._prepared[activation.transition_id] = Prepared(activation)
            return self._prepared[activation.transition_id]

    def commit(self, receipt: WitnessReceipt, witness: ExternalWitness) -> int:
        """Activate only when the supplied witness retains this exact receipt."""
        if not isinstance(receipt, WitnessReceipt) or not isinstance(
            witness, ExternalWitness
        ):
            raise ValueError("invalid witness receipt")
        if (
            not isinstance(receipt.transition_id, str)
            or not receipt.transition_id
            or isinstance(receipt.witness_revision, bool)
            or not isinstance(receipt.witness_revision, int)
            or receipt.witness_revision < 1
        ):
            raise ValueError("invalid witness receipt")
        try:
            receipt.activation.validate()
        except (AttributeError, TypeError, ValueError):
            raise ValueError("invalid witness receipt") from None
        if receipt.transition_id != receipt.activation.transition_id:
            raise ValueError("invalid witness receipt")
        # A dataclass-shaped receipt is caller-constructible. Require a matching
        # record from the independently retained witness before registry commit.
        if witness.query(receipt.transition_id) != receipt:
            raise ValueError("receipt is not present in external witness")
        with self._lock:
            prior = self._committed.get(receipt.transition_id)
            if prior is not None:
                if prior != receipt:
                    raise ValueError("committed receipt conflict")
                return self.active_epoch
            prepared = self._prepared.get(receipt.transition_id)
            if prepared is None or prepared.activation != receipt.activation:
                raise ValueError("receipt does not match prepared intent")
            activation = prepared.activation
            if activation.source_epoch != self.active_epoch:
                raise ValueError("registry source epoch mismatch")
            self.active_epoch = activation.target_epoch
            self.active_configuration = activation.target
            self._committed[receipt.transition_id] = receipt
            del self._prepared[receipt.transition_id]
            return self.active_epoch

    def recover(self, witness: ExternalWitness, transition_id: str) -> int | None:
        """Finish only from the witness's exact durable receipt; ambiguity stays pending."""
        with self._lock:
            if transition_id in self._committed:
                return self.active_epoch
            if transition_id not in self._prepared:
                return None
        receipt = witness.query(transition_id)
        if receipt is None:
            return None
        return self.commit(receipt, witness)

    def is_prepared(self, transition_id: str) -> bool:
        return transition_id in self._prepared

    def is_committed(self, transition_id: str) -> bool:
        return transition_id in self._committed


def activate(registry: ActivationRegistry, witness: ExternalWitness,
             activation: Activation, *, stop_after: str | None = None) -> int | None:
    """Run one phase at a time; stop_after simulates process death after a boundary."""
    registry.prepare(activation)
    if stop_after == "prepare":
        return None
    receipt = witness.compare_and_swap(activation)
    if stop_after == "witness":
        return None
    return registry.commit(receipt, witness)
