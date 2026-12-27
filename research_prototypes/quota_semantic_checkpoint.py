"""Research-only semantic checkpoint creation and suffix replay helpers.

The caller must obtain all anchor values from a trusted external source and
verify the cryptographic event-chain suffix independently. This module checks
semantic continuity only; it does not authenticate anchors or hash-chain data.
"""
from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable, Mapping
from typing import Any

from research_prototypes.quota_event_semantics import audit_quota_event_semantics

_VERSION = 1
_STATES = {"held", "committed", "release_pending", "released"}
_EVENT_FIELDS = {
    "sequence",
    "reservation_id",
    "idempotency_key",
    "scope",
    "amount",
    "state",
}
_ALLOWED_NEXT = {
    "held": "committed",
    "committed": "release_pending",
    "release_pending": "released",
}


def _canonical_digest(value: Any) -> str:
    encoded = json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=True
    ).encode("ascii")
    return hashlib.sha256(encoded).hexdigest()


def _make_checkpoint(
    sequence: int, chain_digest: str, reservations: Mapping[str, tuple[str, str, int, str]]
) -> dict[str, Any]:
    rows = [
        [reservation_id, key, scope, amount, state]
        for reservation_id, (key, scope, amount, state) in sorted(reservations.items())
    ]
    payload = {
        "version": _VERSION,
        "sequence": sequence,
        "chain_digest": chain_digest.lower(),
        "reservations": rows,
    }
    return {**payload, "state_digest": _canonical_digest(payload)}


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
    return _make_checkpoint(len(materialized), chain_digest, latest)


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


def replay_semantic_suffix(
    checkpoint: Mapping[str, Any],
    suffix_events: Iterable[Mapping[str, Any]],
    *,
    anchored_sequence: int,
    anchored_chain_digest: str,
    anchored_state_digest: str,
    final_chain_digest: str,
) -> dict[str, Any]:
    """Apply a verified suffix to an anchored checkpoint and return a new snapshot.

    The caller must verify the suffix hash chain and supply its resulting digest.
    Empty suffixes are allowed and preserve the state while advancing no sequence.
    """
    payload = validate_semantic_checkpoint(
        checkpoint,
        anchored_sequence=anchored_sequence,
        anchored_chain_digest=anchored_chain_digest,
        anchored_state_digest=anchored_state_digest,
    )
    if not isinstance(final_chain_digest, str) or len(final_chain_digest) != 64:
        raise ValueError("final_chain_digest must be a SHA-256 hex digest")
    try:
        bytes.fromhex(final_chain_digest)
    except ValueError as exc:
        raise ValueError("final_chain_digest must be a SHA-256 hex digest") from exc

    suffix = list(suffix_events)
    if not suffix and final_chain_digest.lower() != anchored_chain_digest.lower():
        raise ValueError("empty suffix cannot change the chain digest")

    reservations: dict[str, tuple[str, str, int, str]] = {
        row[0]: (row[1], row[2], row[3], row[4])
        for row in payload["reservations"]
    }
    owners = {key: reservation_id for reservation_id, (key, _, _, _) in reservations.items()}
    expected_sequence = anchored_sequence + 1

    for event in suffix:
        if not isinstance(event, Mapping) or set(event) != _EVENT_FIELDS:
            raise ValueError("invalid semantic event fields")
        sequence = event["sequence"]
        if (
            isinstance(sequence, bool)
            or not isinstance(sequence, int)
            or sequence != expected_sequence
        ):
            raise ValueError("semantic event sequence gap")
        reservation_id = event["reservation_id"]
        key = event["idempotency_key"]
        scope = event["scope"]
        amount = event["amount"]
        state = event["state"]
        if any(not isinstance(item, str) or not item for item in (reservation_id, key, scope)):
            raise ValueError("invalid semantic event identity")
        if isinstance(amount, bool) or not isinstance(amount, int) or amount <= 0:
            raise ValueError("invalid semantic event amount")
        if not isinstance(state, str) or state not in _STATES:
            raise ValueError("invalid semantic event state")

        owner = owners.get(key)
        if owner is not None and owner != reservation_id:
            raise ValueError("idempotency key reused by another reservation")
        previous = reservations.get(reservation_id)
        if previous is None:
            if state != "held":
                raise ValueError("reservation must begin in held state")
            owners[key] = reservation_id
        else:
            old_key, old_scope, old_amount, old_state = previous
            if (key, scope, amount) != (old_key, old_scope, old_amount):
                raise ValueError("reservation identity fields changed")
            if _ALLOWED_NEXT.get(old_state) != state:
                raise ValueError("invalid reservation state transition")
        reservations[reservation_id] = (key, scope, amount, state)
        expected_sequence += 1

    new_sequence = expected_sequence - 1
    return _make_checkpoint(new_sequence, final_chain_digest, reservations)
