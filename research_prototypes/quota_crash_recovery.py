"""Crash-recovery decision model for SQLite plus an external quota anchor.

The model assumes a durable, authenticated prepare record in the anchor service.
It is a recovery planner only: it does not perform SQLite or network I/O.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

_HEX_DIGEST = re.compile(r"^[0-9a-f]{64}$")
_GENESIS_DIGEST = "0" * 64


@dataclass(frozen=True, slots=True)
class AnchorSnapshot:
    sequence: int
    digest: str
    revision: int


@dataclass(frozen=True, slots=True)
class PendingAdvance:
    operation_id: str
    expected: AnchorSnapshot
    target_sequence: int
    target_digest: str


@dataclass(frozen=True, slots=True)
class RecoveryPlan:
    action: str
    reason: str


def _valid_position(sequence: int, digest: str) -> bool:
    return (
        type(sequence) is int
        and sequence >= 0
        and isinstance(digest, str)
        and _HEX_DIGEST.fullmatch(digest) is not None
        and (sequence != 0 or digest == _GENESIS_DIGEST)
    )


def _valid_snapshot(value: AnchorSnapshot) -> bool:
    return (
        isinstance(value, AnchorSnapshot)
        and _valid_position(value.sequence, value.digest)
        and type(value.revision) is int
        and value.revision >= 0
        and (value.sequence != 0 or value.revision == 0)
    )


def plan_crash_recovery(
    *,
    local_sequence: int,
    local_digest: str,
    anchor: AnchorSnapshot,
    pending: PendingAdvance | None,
    local_digest_at_checkpoint: str | None = None,
    anchor_operation_id: str | None = None,
) -> RecoveryPlan:
    """Choose a fail-closed next action after an interrupted append protocol.

    A pending advance is assumed to be durable and authenticated by a separate
    anchor service. Never infer authorization from a locally supplied suffix.
    """
    if type(local_sequence) is not int or local_sequence < 0:
        raise ValueError("invalid local sequence")
    if not isinstance(local_digest, str) or not _HEX_DIGEST.fullmatch(local_digest):
        raise ValueError("invalid local digest")
    if local_sequence == 0 and local_digest != _GENESIS_DIGEST:
        raise ValueError("invalid local genesis position")
    if not _valid_snapshot(anchor):
        raise ValueError("invalid anchor snapshot")
    if local_digest_at_checkpoint is not None and (
        not isinstance(local_digest_at_checkpoint, str)
        or not _HEX_DIGEST.fullmatch(local_digest_at_checkpoint)
    ):
        raise ValueError("invalid local checkpoint digest")
    if anchor_operation_id is not None and (
        not isinstance(anchor_operation_id, str) or not anchor_operation_id
    ):
        raise ValueError("invalid anchor operation receipt")

    if pending is None:
        if local_sequence < anchor.sequence:
            return RecoveryPlan("fail_closed_rollback", "database is behind trusted anchor")
        if local_sequence == anchor.sequence:
            if local_digest != anchor.digest:
                return RecoveryPlan("fail_closed_conflict", "same sequence has different digest")
            return RecoveryPlan("complete", "database and anchor agree")
        if local_digest_at_checkpoint != anchor.digest:
            return RecoveryPlan(
                "fail_closed_conflict",
                "local history does not prove the trusted anchor prefix",
            )
        return RecoveryPlan("verify_provisional_suffix", "database has rows beyond trusted anchor")

    if (
        not isinstance(pending, PendingAdvance)
        or not isinstance(pending.operation_id, str)
        or not pending.operation_id
        or not _valid_snapshot(pending.expected)
        or type(pending.target_sequence) is not int
        or pending.target_sequence <= pending.expected.sequence
        or not isinstance(pending.target_digest, str)
        or not _HEX_DIGEST.fullmatch(pending.target_digest)
    ):
        raise ValueError("invalid pending advance")

    target_is_anchor = (
        anchor.sequence == pending.target_sequence
        and anchor.digest == pending.target_digest
        and anchor.revision == pending.expected.revision + 1
    )
    target_is_local = (
        local_sequence == pending.target_sequence
        and local_digest == pending.target_digest
    )
    if target_is_anchor:
        # Rollback is independently established by the trusted anchor being
        # ahead of SQLite; classify it before receipt validation so missing or
        # mismatched receipts cannot hide the stronger rollback signal.
        if local_sequence < anchor.sequence:
            return RecoveryPlan("fail_closed_rollback", "anchor advanced but database is behind")
        if anchor_operation_id != pending.operation_id:
            return RecoveryPlan(
                "fail_closed_pending_conflict",
                "anchor receipt does not prove the prepared operation",
            )
        if local_sequence == anchor.sequence and local_digest != anchor.digest:
            return RecoveryPlan("fail_closed_conflict", "database conflicts with finalized anchor")
        if local_sequence > anchor.sequence:
            if local_digest_at_checkpoint != anchor.digest:
                return RecoveryPlan(
                    "fail_closed_pending_conflict",
                    "local history does not prove the finalized anchor prefix",
                )
            return RecoveryPlan(
                "verify_provisional_suffix",
                "anchor CAS committed; later database rows remain provisional",
            )
        return RecoveryPlan("complete", "anchor CAS already committed; acknowledge idempotently")

    if anchor != pending.expected:
        return RecoveryPlan("fail_closed_pending_conflict", "anchor changed since durable prepare")

    # A durable prepare does not make stale or forked SQLite history safe.
    # First prove that the database still contains the expected anchor prefix.
    if local_sequence < pending.expected.sequence:
        return RecoveryPlan("fail_closed_rollback", "database is behind prepared anchor")
    if local_sequence == pending.expected.sequence:
        if local_digest != pending.expected.digest:
            return RecoveryPlan("fail_closed_pending_conflict", "database conflicts with prepared anchor")
    elif (
        pending.expected.sequence != 0
        and local_digest_at_checkpoint != pending.expected.digest
    ):
        return RecoveryPlan(
            "fail_closed_pending_conflict",
            "local history does not prove the prepared anchor prefix",
        )

    if local_sequence < pending.target_sequence:
        return RecoveryPlan("await_sqlite_commit", "prepare exists but target event is not durable")
    if local_sequence == pending.target_sequence:
        if target_is_local:
            return RecoveryPlan("finalize_anchor_cas", "SQLite committed; finalize prepared anchor")
        return RecoveryPlan("fail_closed_pending_conflict", "local target digest differs from prepare")
    if local_digest_at_checkpoint != pending.target_digest:
        return RecoveryPlan(
            "fail_closed_pending_conflict",
            "local history does not prove the prepared target prefix",
        )
    return RecoveryPlan(
        "finalize_then_reconcile_suffix",
        "prepared target is durable; verified later rows remain provisional until reconciliation",
    )
