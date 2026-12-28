"""Stateful adversarial model for a monotonic checkpoint witness.

This model makes the witness API's decision rules executable. The boolean
receipt-authentication and quorum inputs are adapter assertions, not proofs;
the model has no network, persistence, cryptography, or consensus implementation.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from threading import RLock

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
    _transition_lock: RLock = field(default_factory=RLock, init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        _validate(self.current)
        if type(self.fencing_epoch) is not int or self.fencing_epoch < 0:
            raise ValueError("invalid fencing epoch")
        if not isinstance(self.operations, dict):
            raise ValueError("invalid witness operation registry")
        for operation_id, fingerprint in self.operations.items():
            if (
                not isinstance(operation_id, str)
                or not operation_id
                or not isinstance(fingerprint, tuple)
                or len(fingerprint) != 4
            ):
                raise ValueError("invalid witness operation registry")
            expected, target, receipt_id, operation_epoch = fingerprint
            _validate(expected)
            _validate(target)
            if (
                not isinstance(receipt_id, str)
                or not receipt_id
                or receipt_id != target.receipt_id
                or type(operation_epoch) is not int
                or operation_epoch < 0
                or operation_epoch > self.fencing_epoch
                or target.revision != expected.revision + 1
                or target.sequence <= expected.sequence
                or target.revision > self.current.revision
                or target.sequence > self.current.sequence
            ):
                raise ValueError("invalid witness operation registry")
        _validate_operation_history(self.current, self.operations)


def register_fencing_epoch(
    ledger: WitnessLedger,
    new_epoch: int,
    *,
    quorum_available: bool,
    epoch_authorized: bool,
) -> str:
    """Serialize local model fencing registration; this is not distributed CAS."""
    with ledger._transition_lock:
        return _register_fencing_epoch_locked(
            ledger,
            new_epoch,
            quorum_available=quorum_available,
            epoch_authorized=epoch_authorized,
        )


def _register_fencing_epoch_locked(
    ledger: WitnessLedger,
    new_epoch: int,
    *,
    quorum_available: bool,
    epoch_authorized: bool,
) -> str:
    """Register a strictly newer leader epoch at the witness trust boundary."""
    _validate(ledger.current)
    if type(ledger.fencing_epoch) is not int or ledger.fencing_epoch < 0:
        raise ValueError("invalid fencing epoch")
    _validate_operation_history(ledger.current, ledger.operations)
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
    """Serialize local transitions; a production adapter still needs quorum CAS."""
    with ledger._transition_lock:
        return _advance_witness_locked(
            ledger,
            operation,
            quorum_available=quorum_available,
            receipt_authenticated=receipt_authenticated,
        )


def _advance_witness_locked(
    ledger: WitnessLedger,
    operation: WitnessOperation,
    *,
    quorum_available: bool,
    receipt_authenticated: bool,
) -> str:
    """Classify/apply one serialized CAS; rejected transitions leave state intact."""
    _validate(ledger.current)
    if type(ledger.fencing_epoch) is not int or ledger.fencing_epoch < 0:
        raise ValueError("invalid fencing epoch")
    _validate_operation_history(ledger.current, ledger.operations)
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
    if any(
        committed[2] == operation.receipt_id
        for committed in ledger.operations.values()
    ):
        return "fail_closed_receipt_reuse"
    if (
        operation.target.revision != ledger.current.revision + 1
        or operation.target.sequence <= ledger.current.sequence
    ):
        return "fail_closed_nonmonotonic_target"

    ledger.current = operation.target
    ledger.operations[operation.operation_id] = fingerprint
    return "witness_advanced"


def _validate_operation_history(
    current: WitnessRecord,
    operations: dict[str, tuple[WitnessRecord, WitnessRecord, str, int]],
) -> None:
    """Require every retained record to form one valid, complete chain."""
    if not isinstance(operations, dict):
        raise ValueError("invalid witness operation history")

    by_revision: dict[int, tuple[WitnessRecord, WitnessRecord, int]] = {}
    seen_receipts: set[str] = set()
    for operation_id, fingerprint in operations.items():
        if (
            not isinstance(operation_id, str)
            or not operation_id
            or not isinstance(fingerprint, tuple)
            or len(fingerprint) != 4
        ):
            raise ValueError("invalid witness operation history")
        expected, target, receipt_id, fencing_epoch = fingerprint
        try:
            _validate(expected)
            _validate(target)
        except (TypeError, ValueError, AttributeError) as exc:
            raise ValueError("invalid witness operation history") from exc
        if (
            type(fencing_epoch) is not int
            or fencing_epoch < 0
            or not isinstance(receipt_id, str)
            or not receipt_id
            or receipt_id in seen_receipts
            or receipt_id != target.receipt_id
            or target.revision != expected.revision + 1
            or target.sequence <= expected.sequence
            or target.revision in by_revision
        ):
            raise ValueError("invalid witness operation history")
        seen_receipts.add(receipt_id)
        by_revision[target.revision] = (expected, target, fencing_epoch)

    predecessor = WitnessRecord(0, 0, "0" * 64, "genesis")
    previous_fencing_epoch = 0
    for revision in sorted(by_revision):
        expected, target, fencing_epoch = by_revision[revision]
        if (
            revision != predecessor.revision + 1
            or expected != predecessor
            or fencing_epoch < previous_fencing_epoch
        ):
            raise ValueError("invalid witness operation history")
        predecessor = target
        previous_fencing_epoch = fencing_epoch

    if predecessor != current:
        raise ValueError("invalid witness operation history")


def snapshot_ledger(ledger: WitnessLedger) -> dict[str, object]:
    """Take a consistent local snapshot relative to model transitions."""
    with ledger._transition_lock:
        return _snapshot_ledger_locked(ledger)


def _snapshot_ledger_locked(ledger: WitnessLedger) -> dict[str, object]:
    """Export a JSON-compatible model snapshot; this is not durable storage."""
    _validate(ledger.current)
    if type(ledger.fencing_epoch) is not int or ledger.fencing_epoch < 0:
        raise ValueError("invalid fencing epoch")

    operations: dict[str, dict[str, object]] = {}
    for operation_id, fingerprint in ledger.operations.items():
        if (
            not isinstance(operation_id, str)
            or not operation_id
            or not isinstance(fingerprint, tuple)
            or len(fingerprint) != 4
        ):
            raise ValueError("invalid witness operation registry")
        expected, target, receipt_id, fencing_epoch = fingerprint
        _validate(expected)
        _validate(target)
        if (
            not isinstance(receipt_id, str)
            or not receipt_id
            or receipt_id != target.receipt_id
            or type(fencing_epoch) is not int
            or fencing_epoch < 0
            or fencing_epoch > ledger.fencing_epoch
            or target.revision != expected.revision + 1
            or target.sequence <= expected.sequence
            or target.revision > ledger.current.revision
            or target.sequence > ledger.current.sequence
        ):
            raise ValueError("invalid witness operation registry")
        operations[operation_id] = {
            "expected": _record_snapshot(expected),
            "target": _record_snapshot(target),
            "receipt_id": receipt_id,
            "fencing_epoch": fencing_epoch,
        }

    _validate_operation_history(ledger.current, ledger.operations)

    return {
        "schema_version": 1,
        "current": _record_snapshot(ledger.current),
        "fencing_epoch": ledger.fencing_epoch,
        "operations": operations,
    }


def _record_snapshot(record: WitnessRecord) -> dict[str, object]:
    return {
        "sequence": record.sequence,
        "revision": record.revision,
        "digest": record.digest,
        "receipt_id": record.receipt_id,
    }


def _record_from_snapshot(value: object) -> WitnessRecord:
    if not isinstance(value, dict) or set(value) != {
        "sequence",
        "revision",
        "digest",
        "receipt_id",
    }:
        raise ValueError("invalid witness snapshot record")
    record = WitnessRecord(
        sequence=value["sequence"],
        revision=value["revision"],
        digest=value["digest"],
        receipt_id=value["receipt_id"],
    )
    _validate(record)
    return record


def restore_ledger(snapshot: object) -> WitnessLedger:
    """Restore and structurally validate a model snapshot after simulated restart.

    The caller must obtain the snapshot from independently protected storage.
    This function provides no authenticity, atomic-write, or rollback proof.
    """
    if not isinstance(snapshot, dict) or set(snapshot) != {
        "schema_version",
        "current",
        "fencing_epoch",
        "operations",
    }:
        raise ValueError("invalid witness snapshot")
    if type(snapshot["schema_version"]) is not int or snapshot["schema_version"] != 1:
        raise ValueError("unsupported witness snapshot version")
    fencing_epoch = snapshot["fencing_epoch"]
    if type(fencing_epoch) is not int or fencing_epoch < 0:
        raise ValueError("invalid witness snapshot fencing epoch")
    raw_operations = snapshot["operations"]
    if not isinstance(raw_operations, dict):
        raise ValueError("invalid witness snapshot operation registry")

    current = _record_from_snapshot(snapshot["current"])
    operations: dict[str, tuple[WitnessRecord, WitnessRecord, str, int]] = {}
    for operation_id, raw in raw_operations.items():
        if (
            not isinstance(operation_id, str)
            or not operation_id
            or not isinstance(raw, dict)
            or set(raw) != {"expected", "target", "receipt_id", "fencing_epoch"}
        ):
            raise ValueError("invalid witness snapshot operation")
        expected = _record_from_snapshot(raw["expected"])
        target = _record_from_snapshot(raw["target"])
        receipt_id = raw["receipt_id"]
        operation_epoch = raw["fencing_epoch"]
        if (
            not isinstance(receipt_id, str)
            or not receipt_id
            or receipt_id != target.receipt_id
            or type(operation_epoch) is not int
            or operation_epoch < 0
            or operation_epoch > fencing_epoch
            or target.revision != expected.revision + 1
            or target.sequence <= expected.sequence
            or target.revision > current.revision
            or target.sequence > current.sequence
        ):
            raise ValueError("invalid witness snapshot operation")
        operations[operation_id] = (
            expected,
            target,
            receipt_id,
            operation_epoch,
        )

    _validate_operation_history(current, operations)

    return WitnessLedger(
        current=current,
        fencing_epoch=fencing_epoch,
        operations=operations,
    )
