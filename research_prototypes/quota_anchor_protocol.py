"""Research model for monotonic external quota-chain checkpoints.

This is an in-memory protocol model, not a durable anchor service. It makes
compare-and-swap, retry, and local-history reconciliation semantics explicit.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from threading import Lock

_HEX_DIGEST = re.compile(r"^[0-9a-f]{64}$")
_GENESIS_DIGEST = "0" * 64


class AnchorConflict(RuntimeError):
    """The caller's checkpoint view is stale or the proposed move is invalid."""


@dataclass(frozen=True, slots=True)
class AnchorSnapshot:
    sequence: int
    digest: str
    revision: int


@dataclass(frozen=True, slots=True)
class Reconciliation:
    status: str
    provisional_suffix_count: int


@dataclass(frozen=True, slots=True)
class _OperationReceipt:
    expected: AnchorSnapshot
    target_sequence: int
    target_digest: str
    result: AnchorSnapshot


def _validate_position(sequence: int, digest: str) -> None:
    if isinstance(sequence, bool) or not isinstance(sequence, int) or sequence < 0:
        raise ValueError("invalid anchor sequence")
    if not isinstance(digest, str) or not _HEX_DIGEST.fullmatch(digest):
        raise ValueError("invalid anchor digest")
    if sequence == 0 and digest != _GENESIS_DIGEST:
        raise ValueError("genesis anchor mismatch")


def _validate_snapshot(snapshot: AnchorSnapshot) -> None:
    if not isinstance(snapshot, AnchorSnapshot):
        raise TypeError("invalid anchor snapshot")
    _validate_position(snapshot.sequence, snapshot.digest)
    if (
        isinstance(snapshot.revision, bool)
        or not isinstance(snapshot.revision, int)
        or snapshot.revision < 0
    ):
        raise ValueError("invalid anchor revision")
    if snapshot.sequence == 0 and snapshot.revision != 0:
        raise ValueError("genesis anchor revision mismatch")


class InMemoryMonotonicAnchor:
    """Single-process CAS model for an independently retained checkpoint.

    Operation receipts are retained in memory to model durable idempotency
    records. A production implementation must persist both anchor state and
    receipts atomically outside the event database's writer trust domain, and
    authenticate who may advance the anchor.
    """

    def __init__(self, sequence: int = 0, digest: str = _GENESIS_DIGEST) -> None:
        _validate_position(sequence, digest)
        self._snapshot = AnchorSnapshot(sequence, digest, 0)
        self._receipts: dict[str, _OperationReceipt] = {}
        self._lock = Lock()

    @property
    def snapshot(self) -> AnchorSnapshot:
        with self._lock:
            return self._snapshot

    def compare_and_swap(
        self,
        *,
        operation_id: str,
        expected: AnchorSnapshot,
        new_sequence: int,
        new_digest: str,
    ) -> AnchorSnapshot:
        """Advance once; exact operation retries are idempotent.

        Reusing an operation ID with different inputs is a conflict. A different
        operation cannot claim another caller's successful target merely by
        presenting the same sequence/digest after losing a race.
        """
        if not isinstance(operation_id, str) or not operation_id:
            raise ValueError("invalid anchor operation id")
        _validate_snapshot(expected)
        _validate_position(new_sequence, new_digest)

        with self._lock:
            receipt = self._receipts.get(operation_id)
            if receipt is not None:
                if (
                    receipt.expected != expected
                    or receipt.target_sequence != new_sequence
                    or receipt.target_digest != new_digest
                ):
                    raise AnchorConflict("operation id reused with different target")
                return receipt.result

            if expected != self._snapshot:
                raise AnchorConflict("stale anchor snapshot")
            if new_sequence <= self._snapshot.sequence:
                raise AnchorConflict("anchor must advance monotonically")

            advanced = AnchorSnapshot(
                sequence=new_sequence,
                digest=new_digest,
                revision=self._snapshot.revision + 1,
            )
            self._snapshot = advanced
            self._receipts[operation_id] = _OperationReceipt(
                expected=expected,
                target_sequence=new_sequence,
                target_digest=new_digest,
                result=advanced,
            )
            return advanced


def reconcile_local_history(
    *,
    local_sequence: int,
    local_digest: str,
    anchor: AnchorSnapshot,
    local_digest_at_checkpoint: str | None = None,
) -> Reconciliation:
    """Classify local history, requiring proof of any anchored prefix."""
    _validate_position(local_sequence, local_digest)
    _validate_snapshot(anchor)
    if local_digest_at_checkpoint is not None and (
        not isinstance(local_digest_at_checkpoint, str)
        or not _HEX_DIGEST.fullmatch(local_digest_at_checkpoint)
    ):
        raise ValueError("invalid local checkpoint digest")

    if local_sequence < anchor.sequence:
        return Reconciliation("rollback_detected", 0)
    if local_sequence == anchor.sequence:
        if local_digest != anchor.digest:
            return Reconciliation("anchor_conflict", 0)
        return Reconciliation("fully_anchored", 0)
    if local_digest_at_checkpoint != anchor.digest:
        return Reconciliation("anchor_conflict", 0)
    return Reconciliation("provisional_suffix", local_sequence - anchor.sequence)
