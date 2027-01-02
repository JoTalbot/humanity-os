"""Crash-safe protocol model for an external recovery checkpoint.

The anchor stores a durable PREPARED intent before the vote ledger is changed.
Recovery either completes that exact intent or fails closed. This is a protocol
model, not a distributed transaction or a production storage implementation.
"""
from __future__ import annotations

from dataclasses import dataclass

from research_prototypes.durable_vote_ledger import (
    LedgerSnapshot,
    StaleRecoveryError,
    TrustedCheckpoint,
    _snapshot_digest,
)


@dataclass(frozen=True, slots=True)
class PendingIntent:
    operation_id: str
    base_snapshot: LedgerSnapshot
    target_snapshot: LedgerSnapshot


@dataclass(frozen=True, slots=True)
class ExternalAnchor:
    committed: TrustedCheckpoint
    pending: PendingIntent | None = None
    last_operation_id: str | None = None
    committed_operations: tuple[CommitReceipt, ...] = ()
    revision: int = 0


@dataclass(frozen=True, slots=True)
class CommitReceipt:
    operation_id: str
    checkpoint: TrustedCheckpoint


def checkpoint_for(snapshot: LedgerSnapshot) -> TrustedCheckpoint:
    return TrustedCheckpoint(snapshot.generation, _snapshot_digest(snapshot))


def _validate_snapshot(snapshot: LedgerSnapshot) -> None:
    """Reject malformed ledger state before it enters a trusted intent."""
    from research_prototypes.durable_vote_ledger import DurableVoteLedger

    DurableVoteLedger.recover(snapshot, trusted_generation=0)


def prepare(
    anchor: ExternalAnchor,
    base_snapshot: LedgerSnapshot,
    target_snapshot: LedgerSnapshot,
    operation_id: str,
    *,
    expected_revision: int,
) -> ExternalAnchor:
    """Durably record intent before writing the target ledger snapshot."""
    if not isinstance(operation_id, str) or not operation_id:
        raise ValueError("operation_id must be a non-empty string")
    if type(expected_revision) is not int or expected_revision < 0:
        raise ValueError("expected_revision must be a non-negative integer")
    if type(anchor.revision) is not int or anchor.revision < 0:
        raise ValueError("anchor revision must be a non-negative integer")
    if anchor.revision != expected_revision:
        raise StaleRecoveryError("anchor revision changed; compare-and-swap failed")
    _validate_snapshot(base_snapshot)
    _validate_snapshot(target_snapshot)
    if anchor.pending is not None:
        raise StaleRecoveryError("another checkpoint operation is pending")
    if any(item.operation_id == operation_id for item in anchor.committed_operations):
        raise StaleRecoveryError("operation_id was already committed")
    if checkpoint_for(base_snapshot) != anchor.committed:
        raise StaleRecoveryError("base snapshot does not match committed anchor")
    if target_snapshot.generation != base_snapshot.generation + 1:
        raise ValueError("target must advance exactly one ledger generation")
    return ExternalAnchor(
        committed=anchor.committed,
        pending=PendingIntent(operation_id, base_snapshot, target_snapshot),
        last_operation_id=anchor.last_operation_id,
        committed_operations=anchor.committed_operations,
        revision=anchor.revision + 1,
    )


def apply_pending_ledger(
    anchor: ExternalAnchor, current_snapshot: LedgerSnapshot
) -> LedgerSnapshot:
    """Idempotently apply a prepared target, rejecting unrelated ledger state."""
    intent = anchor.pending
    if intent is None:
        raise StaleRecoveryError("there is no prepared operation")
    if checkpoint_for(intent.base_snapshot) != anchor.committed:
        raise StaleRecoveryError("prepared base does not match committed anchor")
    if current_snapshot == intent.target_snapshot:
        return current_snapshot
    if current_snapshot != intent.base_snapshot:
        raise StaleRecoveryError("ledger is neither the prepared base nor target")
    return intent.target_snapshot


def finalize(
    anchor: ExternalAnchor,
    ledger_snapshot: LedgerSnapshot,
    *,
    expected_revision: int,
) -> tuple[ExternalAnchor, CommitReceipt]:
    """Advance the trusted anchor only after the target ledger is durable."""
    if type(expected_revision) is not int or expected_revision < 0:
        raise ValueError("expected_revision must be a non-negative integer")
    if type(anchor.revision) is not int or anchor.revision < 0:
        raise ValueError("anchor revision must be a non-negative integer")
    if anchor.revision != expected_revision:
        raise StaleRecoveryError("anchor revision changed; compare-and-swap failed")
    intent = anchor.pending
    if intent is None:
        raise StaleRecoveryError("there is no prepared operation")
    if checkpoint_for(intent.base_snapshot) != anchor.committed:
        raise StaleRecoveryError("prepared base does not match committed anchor")
    if ledger_snapshot != intent.target_snapshot:
        raise StaleRecoveryError("target ledger is not durably present")
    checkpoint = checkpoint_for(ledger_snapshot)
    committed = ExternalAnchor(
        committed=checkpoint,
        last_operation_id=intent.operation_id,
        committed_operations=anchor.committed_operations + (
            CommitReceipt(intent.operation_id, checkpoint),
        ),
        revision=anchor.revision + 1,
    )
    return committed, CommitReceipt(intent.operation_id, checkpoint)


def recover_pending(
    anchor: ExternalAnchor, ledger_snapshot: LedgerSnapshot
) -> tuple[ExternalAnchor, LedgerSnapshot, CommitReceipt]:
    """Complete a prepared operation after either modeled crash window."""
    target = apply_pending_ledger(anchor, ledger_snapshot)
    recovered_anchor, receipt = finalize(
        anchor, target, expected_revision=anchor.revision
    )
    return recovered_anchor, target, receipt


def acknowledge(
    anchor: ExternalAnchor, receipt: CommitReceipt
) -> None:
    """Acknowledge only a receipt whose checkpoint is externally committed."""
    if receipt not in anchor.committed_operations:
        raise StaleRecoveryError("checkpoint commit is not externally durable")


def committed_receipt(
    anchor: ExternalAnchor, operation_id: str
) -> CommitReceipt:
    """Recover a lost acknowledgement after the anchor commit already landed."""
    for receipt in reversed(anchor.committed_operations):
        if receipt.operation_id == operation_id:
            return receipt
    raise StaleRecoveryError("operation has no committed receipt")


class AnchorUnavailableError(RuntimeError):
    """The anchor cannot be read, so an operation outcome remains unknown."""


def resolve_operation(
    anchor: ExternalAnchor | None, operation_id: str
) -> str | CommitReceipt:
    """Resolve a timed-out request without blindly repeating its mutation.

    Returns "prepared" when the operation is durable but not committed,
    "not_found" when the readable anchor has no record, or the original
    receipt when committed. A missing anchor represents an unavailable read,
    not proof that the operation did not happen.
    """
    if not isinstance(operation_id, str) or not operation_id:
        raise ValueError("operation_id must be a non-empty string")
    if anchor is None:
        raise AnchorUnavailableError("anchor read unavailable; outcome is unknown")
    if anchor.pending is not None and anchor.pending.operation_id == operation_id:
        return "prepared"
    for receipt in reversed(anchor.committed_operations):
        if receipt.operation_id == operation_id:
            return receipt
    return "not_found"
