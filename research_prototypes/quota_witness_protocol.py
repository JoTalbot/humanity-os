"""Stateful adversarial model for a monotonic checkpoint witness.

This model makes the witness API's decision rules executable. The boolean
receipt-authentication and quorum inputs are adapter assertions, not proofs;
the model has no network, persistence, cryptography, or consensus implementation.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from research_prototypes.quota_rollback_witness import (
    WitnessRecord,
    _validate,
)


@dataclass(frozen=True, slots=True)
class WitnessOperation:
    operation_id: str
    expected: WitnessRecord
    target: WitnessRecord
    receipt_id: str
    fencing_epoch: int


@dataclass(slots=True)
class WitnessLedger:
    """In-memory model of one serialized witness leader and its durable log."""

    current: WitnessRecord
    fencing_epoch: int = 0
    operations: dict[str, tuple[WitnessRecord, WitnessRecord, str, int]] = field(
        default_factory=dict
    )

    def __post_init__(self) -> None:
        _validate(self.current)
        if type(self.fencing_epoch) is not int or self.fencing_epoch < 0:
            raise ValueError("invalid fencing epoch")



def register_fencing_epoch(
    ledger: WitnessLedger,
    new_epoch: int,
    *,
    quorum_available: bool,
    epoch_authorized: bool,
) -> str:
    """Register a strictly newer leader epoch at the witness trust boundary."""
    if (
        type(new_epoch) is not int
        or new_epoch < 0
        or type(quorum_available) is not bool
        or type(epoch_authorized) is not bool
    ):
        raise ValueError("invalid fencing registration")
    if not quorum_available:
        return "witness_quorum_unavailable"
    if not epoch_authorized:
        return "fail_closed_unauthorized_fencing_epoch"
    if new_epoch <= ledger.fencing_epoch:
        return "fail_closed_nonmonotonic_fencing_epoch"
    ledger.fencing_epoch = new_epoch
    return "fencing_epoch_registered"


def advance_witness(
    ledger: WitnessLedger,
    operation: WitnessOperation,
    *,
    quorum_available: bool,
    receipt_authenticated: bool,
) -> str:
    """Classify/apply one serialized CAS; rejected transitions leave state intact."""
    _validate(operation.expected)
    _validate(operation.target)
    if (
        not isinstance(operation.operation_id, str)
        or not operation.operation_id
        or not isinstance(operation.receipt_id, str)
        or not operation.receipt_id
        or type(operation.fencing_epoch) is not int
        or operation.fencing_epoch < 0
        or type(quorum_available) is not bool
        or type(receipt_authenticated) is not bool
    ):
        raise ValueError("invalid witness operation")

    if not quorum_available:
        return "witness_quorum_unavailable"
    if not receipt_authenticated:
        return "fail_closed_unauthenticated_receipt"

    prior = ledger.operations.get(operation.operation_id)
    fingerprint = (
        operation.expected,
        operation.target,
        operation.receipt_id,
        operation.fencing_epoch,
    )
    if prior is not None:
        if prior == fingerprint:
            return "witness_already_committed"
        return "fail_closed_operation_id_conflict"

    if operation.fencing_epoch < ledger.fencing_epoch:
        return "fail_closed_stale_fencing_epoch"
    if operation.fencing_epoch > ledger.fencing_epoch:
        return "fail_closed_unregistered_fencing_epoch"
    if operation.expected != ledger.current:
        return "fail_closed_stale_predecessor"
    if operation.receipt_id != operation.target.receipt_id:
        return "fail_closed_receipt_target_mismatch"
    if (
        operation.target.revision != ledger.current.revision + 1
        or operation.target.sequence <= ledger.current.sequence
    ):
        return "fail_closed_nonmonotonic_target"

    ledger.current = operation.target
    ledger.operations[operation.operation_id] = fingerprint
    return "witness_advanced"
