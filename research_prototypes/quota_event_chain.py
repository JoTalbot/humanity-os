"""Research helpers for independently anchored quota event-chain verification.

A hash chain detects edits relative to a digest retained outside the event
 database; without that independent anchor, a privileged writer can rewrite
 the whole chain and recompute every digest.
"""
from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

GENESIS_DIGEST = "0" * 64
_EVENT_FIELDS = (
    "sequence",
    "reservation_id",
    "idempotency_key",
    "scope",
    "amount",
    "state",
)
_HEX_DIGEST = re.compile(r"^[0-9a-f]{64}$")


@dataclass(frozen=True, slots=True)
class ChainVerification:
    """Separate verified history from the suffix not covered by the anchor."""

    terminal_sequence: int
    terminal_digest: str
    anchor_sequence: int
    anchor_digest: str
    unanchored_suffix_count: int

    @property
    def terminal_is_anchored(self) -> bool:
        """Whether the external checkpoint covers the complete verified chain."""
        return self.unanchored_suffix_count == 0


def _validate_event(event: Mapping[str, Any]) -> dict[str, Any]:
    if not isinstance(event, Mapping):
        raise TypeError("event must be a mapping")
    if set(event) != set(_EVENT_FIELDS):
        raise ValueError("invalid event fields")
    normalized = {field: event.get(field) for field in _EVENT_FIELDS}
    sequence = normalized["sequence"]
    if isinstance(sequence, bool) or not isinstance(sequence, int) or sequence < 1:
        raise ValueError("invalid event sequence")
    for field in ("reservation_id", "idempotency_key", "scope", "state"):
        value = normalized[field]
        if not isinstance(value, str) or not value:
            raise ValueError(f"invalid event {field}")
    amount = normalized["amount"]
    if isinstance(amount, bool) or not isinstance(amount, int) or amount <= 0:
        raise ValueError("invalid event amount")
    return normalized


def _digest(previous_digest: str, event: Mapping[str, Any]) -> str:
    if not isinstance(previous_digest, str) or not _HEX_DIGEST.fullmatch(previous_digest):
        raise ValueError("invalid previous digest")
    payload = json.dumps(
        _validate_event(event),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    ).encode("utf-8")
    return hashlib.sha256(bytes.fromhex(previous_digest) + payload).hexdigest()


def build_chain(events: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Return canonical event records with contiguous sequence and SHA-256 links."""
    records: list[dict[str, Any]] = []
    previous_digest = GENESIS_DIGEST
    expected_sequence = 1
    for raw_event in events:
        event = _validate_event(raw_event)
        if event["sequence"] != expected_sequence:
            raise ValueError("event sequence gap")
        digest = _digest(previous_digest, event)
        records.append(
            {
                **event,
                "previous_digest": previous_digest,
                "digest": digest,
            }
        )
        previous_digest = digest
        expected_sequence += 1
    return records


def verify_chain_report(
    records: Iterable[Mapping[str, Any]],
    *,
    anchor_sequence: int = 0,
    anchor_digest: str = GENESIS_DIGEST,
) -> ChainVerification:
    """Verify chain continuity and report exactly which suffix is anchored.

    The checkpoint must be retained outside the event database. Records after
    the checkpoint are checked for internal consistency, but remain provisional:
    a writer can replace that suffix and recompute its hashes without changing
    the independently retained checkpoint.
    """
    if (
        isinstance(anchor_sequence, bool)
        or not isinstance(anchor_sequence, int)
        or anchor_sequence < 0
    ):
        raise ValueError("invalid anchor sequence")
    if not isinstance(anchor_digest, str) or not _HEX_DIGEST.fullmatch(anchor_digest):
        raise ValueError("invalid anchor digest")
    if anchor_sequence == 0 and anchor_digest != GENESIS_DIGEST:
        raise ValueError("genesis anchor mismatch")

    previous_digest = GENESIS_DIGEST
    expected_sequence = 1
    observed_anchor = anchor_sequence == 0
    for record in records:
        event = _validate_event(
            {field: record.get(field) for field in _EVENT_FIELDS}
            if isinstance(record, Mapping)
            else record
        )
        if set(record) != {*_EVENT_FIELDS, "previous_digest", "digest"}:
            raise ValueError("invalid event record fields")
        if event["sequence"] != expected_sequence:
            raise ValueError("event sequence gap")
        if record.get("previous_digest") != previous_digest:
            raise ValueError("previous digest mismatch")
        digest = _digest(previous_digest, event)
        if record.get("digest") != digest:
            raise ValueError("event digest mismatch")
        previous_digest = digest
        if expected_sequence == anchor_sequence:
            if digest != anchor_digest:
                raise ValueError("trusted anchor mismatch")
            observed_anchor = True
        expected_sequence += 1

    if not observed_anchor:
        raise ValueError("trusted anchor is ahead of available history")
    terminal_sequence = expected_sequence - 1
    return ChainVerification(
        terminal_sequence=terminal_sequence,
        terminal_digest=previous_digest,
        anchor_sequence=anchor_sequence,
        anchor_digest=anchor_digest,
        unanchored_suffix_count=terminal_sequence - anchor_sequence,
    )


def verify_chain(
    records: Iterable[Mapping[str, Any]],
    *,
    anchor_sequence: int = 0,
    anchor_digest: str = GENESIS_DIGEST,
) -> tuple[int, str]:
    """Compatibility wrapper returning the terminal chain position and digest.

    The returned terminal digest is not independently trusted when it is beyond
    the supplied checkpoint. Use verify_chain_report() when that distinction
    matters; its terminal_is_anchored property is true only for a fully anchored
    chain.
    """
    report = verify_chain_report(
        records,
        anchor_sequence=anchor_sequence,
        anchor_digest=anchor_digest,
    )
    return report.terminal_sequence, report.terminal_digest
