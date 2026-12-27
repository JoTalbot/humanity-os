"""Research-only authenticated semantic checkpoint helpers.

The external anchor is trusted to bind an event sequence to a chain digest.
This module binds a deterministic reservation-state snapshot to that same
anchor; it does not authenticate the anchor or implement suffix replay.
"""
from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable, Mapping
from typing import Any

from research_prototypes.quota_event_semantics import audit_quota_event_semantics

_VERSION = 1
_STATES = {"held", "committed", "release_pending", "released"}


def _canonical_digest(value: Any) -> str:
    encoded = json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=True
    ).encode("ascii")
    return hashlib.sha256(encoded).hexdigest()


def create_semantic_checkpoint(
    events: Iterable[Mapping[str, Any]], *, chain_digest: str
) -> dict[str, Any]:
    """Build a snapshot after auditing the complete event prefix."""
    if not isinstance(chain_digest, str) or len(chain_digest) != 64:
        raise ValueError("chain_digest must be a SHA-256 hex digest")
    try:
        bytes.fromhex(chain_digest)
    except ValueError as exc:
        raise ValueError("chain_digest must be a SHA-256 hex digest") from exc

    materialized = list(events)
    audit_quota_event_semantics(materialized)
    latest: dict[str, tuple[str, str, int, str]] = {}
    for event in materialized:
        latest[event["reservation_id"]] = (
            event["idempotency_key"],
            event["scope"],
            event["amount"],
            event["state"],
        )
    reservations = [
        [reservation_id, key, scope, amount, state]
        for reservation_id, (key, scope, amount, state) in sorted(latest.items())
    ]
    payload = {
        "version": _VERSION,
        "sequence": len(materialized),
        "chain_digest": chain_digest.lower(),
        "reservations": reservations,
    }
    return {**payload, "state_digest": _canonical_digest(payload)}


def validate_semantic_checkpoint(
    checkpoint: Mapping[str, Any],
    *,
    anchored_sequence: int,
    anchored_chain_digest: str,
    anchored_state_digest: str,
) -> dict[str, Any]:
    """Validate snapshot integrity and exact binding to a trusted external anchor."""
    if not isinstance(checkpoint, Mapping):
        raise ValueError("invalid semantic checkpoint")
    required = {
        "version",
        "sequence",
        "chain_digest",
        "reservations",
        "state_digest",
    }
    if set(checkpoint) != required:
        raise ValueError("invalid semantic checkpoint fields")
    version = checkpoint["version"]
    if isinstance(version, bool) or version != _VERSION:
        raise ValueError("unsupported semantic checkpoint version")

    sequence = checkpoint["sequence"]
    if (
        isinstance(sequence, bool)
        or not isinstance(sequence, int)
        or sequence < 0
        or isinstance(anchored_sequence, bool)
        or not isinstance(anchored_sequence, int)
        or anchored_sequence < 0
    ):
        raise ValueError("invalid semantic checkpoint sequence")
    if sequence != anchored_sequence:
        raise ValueError("semantic checkpoint sequence does not match anchor")

    digest = checkpoint["chain_digest"]
    if (
        not isinstance(digest, str)
        or digest != digest.lower()
        or len(digest) != 64
        or not isinstance(anchored_chain_digest, str)
        or digest != anchored_chain_digest.lower()
    ):
        raise ValueError("semantic checkpoint chain digest does not match anchor")
    try:
        bytes.fromhex(digest)
    except ValueError as exc:
        raise ValueError("invalid semantic checkpoint chain digest") from exc

    reservations = checkpoint["reservations"]
    if not isinstance(reservations, list):
        raise ValueError("invalid semantic checkpoint reservations")
    ids: set[str] = set()
    keys: set[str] = set()
    normalized: list[list[Any]] = []
    for row in reservations:
        if not isinstance(row, list) or len(row) != 5:
            raise ValueError("invalid semantic checkpoint reservation")
        reservation_id, key, scope, amount, state = row
        if any(
            not isinstance(item, str) or not item
            for item in (reservation_id, key, scope)
        ):
            raise ValueError("invalid semantic checkpoint identity")
        if reservation_id in ids or key in keys:
            raise ValueError("duplicate semantic checkpoint identity")
        if isinstance(amount, bool) or not isinstance(amount, int) or amount <= 0:
            raise ValueError("invalid semantic checkpoint amount")
        if not isinstance(state, str) or state not in _STATES:
            raise ValueError("invalid semantic checkpoint state")
        ids.add(reservation_id)
        keys.add(key)
        normalized.append([reservation_id, key, scope, amount, state])
    if normalized != sorted(normalized, key=lambda row: row[0]):
        raise ValueError("semantic checkpoint reservations are not canonical")

    payload = {
        "version": _VERSION,
        "sequence": sequence,
        "chain_digest": digest,
        "reservations": normalized,
    }
    state_digest = checkpoint["state_digest"]
    expected_state_digest = _canonical_digest(payload)
    if not isinstance(state_digest, str) or state_digest != expected_state_digest:
        raise ValueError("semantic checkpoint state digest mismatch")
    if (
        not isinstance(anchored_state_digest, str)
        or state_digest != anchored_state_digest
    ):
        raise ValueError("semantic checkpoint state digest does not match anchor")
    return payload
