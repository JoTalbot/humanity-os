"""Research planner for paged checkpoint persistence and external publication.

This is a pure recovery model. It performs no page verification, local I/O,
anchor RPC, locking, or durable transaction; adapters must enforce those
boundaries and pass evidence from one consistent local snapshot.
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass

_HEX = re.compile(r"^[0-9a-f]{64}$")
_ZERO = "0" * 64


@dataclass(frozen=True, slots=True)
class Anchor:
    sequence: int
    chain_digest: str
    semantic_digest: str
    revision: int
    metadata_digest: str = _ZERO


@dataclass(frozen=True, slots=True)
class PageCheckpoint:
    sequence: int
    chain_digest: str
    semantic_digest: str
    cursor: str
    snapshot_id: str
    prefix_sequence: int
    prefix_digest: str
    page_validated: bool
    persisted_atomically: bool


@dataclass(frozen=True, slots=True)
class PublicationIntent:
    operation_id: str
    expected: Anchor
    target_sequence: int
    target_chain_digest: str
    target_semantic_digest: str
    target_cursor: str
    target_snapshot_id: str


@dataclass(frozen=True, slots=True)
class PublicationPlan:
    action: str
    reason: str


def _digest(value: object) -> bool:
    return isinstance(value, str) and _HEX.fullmatch(value) is not None


def checkpoint_metadata_digest(cursor: str, snapshot_id: str) -> str:
    """Return a domain-separated digest binding the exact cursor and snapshot."""
    cursor_bytes = cursor.encode("utf-8")
    snapshot_bytes = snapshot_id.encode("utf-8")
    payload = (
        b"humanity-os/quota-checkpoint-metadata/v1\\0"
        + len(cursor_bytes).to_bytes(8, "big")
        + cursor_bytes
        + len(snapshot_bytes).to_bytes(8, "big")
        + snapshot_bytes
    )
    return hashlib.sha256(payload).hexdigest()


def _valid_anchor(value: object) -> bool:
    return (
        isinstance(value, Anchor)
        and type(value.sequence) is int
        and value.sequence >= 0
        and _digest(value.chain_digest)
        and _digest(value.semantic_digest)
        and _digest(value.metadata_digest)
        and type(value.revision) is int
        and value.revision >= 0
        and (
            value.sequence != 0
            or (
                value.chain_digest == _ZERO
                and value.semantic_digest == _ZERO
                and value.metadata_digest == _ZERO
                and value.revision == 0
            )
        )
    )


def _valid_candidate(value: object) -> bool:
    return (
        isinstance(value, PageCheckpoint)
        and type(value.sequence) is int
        and value.sequence > 0
        and _digest(value.chain_digest)
        and _digest(value.semantic_digest)
        and isinstance(value.cursor, str)
        and bool(value.cursor)
        and isinstance(value.snapshot_id, str)
        and bool(value.snapshot_id)
        and type(value.prefix_sequence) is int
        and value.prefix_sequence >= 0
        and _digest(value.prefix_digest)
        and type(value.page_validated) is bool
        and type(value.persisted_atomically) is bool
        and value.sequence > value.prefix_sequence
    )


def plan_checkpoint_publication(
    *,
    anchor: Anchor,
    candidate: PageCheckpoint | None,
    pending: PublicationIntent | None,
    anchor_operation_id: str | None = None,
) -> PublicationPlan:
    """Plan safe recovery after a page/checkpoint/anchor publication crash.

    The caller must verify the page chain and semantic state against the same
    SQLite read snapshot identified by candidate.snapshot_id. The cursor,
    checkpoint tuple, and persisted marker must be committed atomically.
    """
    if not _valid_anchor(anchor):
        raise ValueError("invalid anchor")
    if anchor_operation_id is not None and (
        not isinstance(anchor_operation_id, str) or not anchor_operation_id
    ):
        raise ValueError("invalid anchor operation receipt")

    if candidate is not None and not _valid_candidate(candidate):
        raise ValueError("invalid page checkpoint")

    if pending is None:
        if candidate is None:
            if anchor.sequence != 0:
                return PublicationPlan(
                    "fail_closed_anchor_without_checkpoint",
                    "trusted anchor is ahead of the restored local checkpoint; possible backup rollback",
                )
            return PublicationPlan("verify_next_page", "genesis anchor has no durable page checkpoint")
        if not candidate.persisted_atomically:
            return PublicationPlan(
                "fail_closed_partial_persist",
                "cursor and checkpoint were not durably committed together",
            )
        if not candidate.page_validated:
            return PublicationPlan("discard_candidate", "page validation was not completed")
        if candidate.sequence < anchor.sequence:
            return PublicationPlan(
                "fail_closed_stale_candidate",
                "restored local checkpoint predates the trusted anchor; possible backup rollback",
            )
        if candidate.sequence == anchor.sequence:
            if (
                candidate.chain_digest != anchor.chain_digest
                or candidate.semantic_digest != anchor.semantic_digest
                or anchor.metadata_digest
                != checkpoint_metadata_digest(candidate.cursor, candidate.snapshot_id)
            ):
                return PublicationPlan(
                    "fail_closed_local_anchor_conflict",
                    "restored local checkpoint does not match the trusted anchor",
                )
            return PublicationPlan(
                "verify_next_page",
                "local checkpoint matches the trusted anchor and no publication is pending",
            )
        if (
            candidate.prefix_sequence != anchor.sequence
            or candidate.prefix_digest != anchor.chain_digest
        ):
            return PublicationPlan(
                "fail_closed_prefix_conflict",
                "candidate page does not extend the current trusted anchor",
            )
        return PublicationPlan(
            "persist_prepare_intent",
            "validated checkpoint is durable; persist operation-bound intent before anchor CAS",
        )

    if (
        not isinstance(pending, PublicationIntent)
        or not isinstance(pending.operation_id, str)
        or not pending.operation_id
        or not _valid_anchor(pending.expected)
        or type(pending.target_sequence) is not int
        or pending.target_sequence <= pending.expected.sequence
        or not _digest(pending.target_chain_digest)
        or not _digest(pending.target_semantic_digest)
        or not isinstance(pending.target_cursor, str)
        or not pending.target_cursor
        or not isinstance(pending.target_snapshot_id, str)
        or not pending.target_snapshot_id
    ):
        raise ValueError("invalid publication intent")

    target_is_anchor = (
        anchor.sequence == pending.target_sequence
        and anchor.chain_digest == pending.target_chain_digest
        and anchor.semantic_digest == pending.target_semantic_digest
        and anchor.revision == pending.expected.revision + 1
        and anchor.metadata_digest
        == checkpoint_metadata_digest(pending.target_cursor, pending.target_snapshot_id)
    )
    if target_is_anchor:
        if (
            candidate is None
            or not candidate.persisted_atomically
            or not candidate.page_validated
        ):
            return PublicationPlan(
                "fail_closed_anchor_without_checkpoint",
                "external anchor advanced but durable validated local checkpoint is unavailable",
            )
        if (
            candidate.sequence != pending.target_sequence
            or candidate.chain_digest != pending.target_chain_digest
            or candidate.semantic_digest != pending.target_semantic_digest
            or candidate.prefix_sequence != pending.expected.sequence
            or candidate.prefix_digest != pending.expected.chain_digest
            or candidate.cursor != pending.target_cursor
            or candidate.snapshot_id != pending.target_snapshot_id
        ):
            return PublicationPlan(
                "fail_closed_local_target_conflict",
                "durable local checkpoint differs from finalized external anchor",
            )
        if anchor_operation_id != pending.operation_id:
            return PublicationPlan(
                "fail_closed_receipt_conflict",
                "anchor receipt does not identify this publication operation",
            )
        return PublicationPlan("complete", "anchor publication is durably acknowledged")

    if anchor != pending.expected:
        return PublicationPlan(
            "fail_closed_anchor_conflict",
            "anchor changed since the durable publication intent",
        )
    if candidate is None or not candidate.persisted_atomically:
        return PublicationPlan(
            "fail_closed_missing_checkpoint",
            "publication intent exists without its atomically persisted checkpoint",
        )
    if not candidate.page_validated:
        return PublicationPlan(
            "fail_closed_unvalidated_page",
            "publication intent cannot authorize an unvalidated page",
        )
    if (
        candidate.sequence != pending.target_sequence
        or candidate.chain_digest != pending.target_chain_digest
        or candidate.semantic_digest != pending.target_semantic_digest
        or candidate.prefix_sequence != pending.expected.sequence
        or candidate.prefix_digest != pending.expected.chain_digest
        or candidate.cursor != pending.target_cursor
        or candidate.snapshot_id != pending.target_snapshot_id
    ):
        return PublicationPlan(
            "fail_closed_candidate_conflict",
            "persisted page checkpoint does not match the prepared target and prefix",
        )
    return PublicationPlan(
        "publish_anchor_cas",
        "durable validated checkpoint and operation intent agree; retry idempotent anchor CAS",
    )
