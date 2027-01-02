"""Research-only semantic audit for quota authority event histories.

Hash-chain verification proves byte-level continuity, not that a validly
hashed history follows the quota reservation state machine. This module checks
the latter independently and performs no persistence or admission decisions.
"""
from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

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
_STATES = {*_ALLOWED_NEXT, "released"}


@dataclass(frozen=True, slots=True)
class SemanticAuditReport:
    """Summary of a fully valid event history."""

    event_count: int
    reservation_count: int
    final_states: tuple[tuple[str, str], ...]


def _audit_quota_event_semantics_with_state(
    events: Iterable[Mapping[str, Any]],
) -> tuple[SemanticAuditReport, dict[str, tuple[str, str, int, str]]]:
    """Validate contiguous events and immutable reservation lifecycle fields.

    Input records are event payloads (the six fields hashed by the event-chain
    prototype), not hash-chain envelopes. Call only after cryptographic chain
    verification when both integrity and semantic validity are required.
    """
    reservations: dict[str, tuple[str, str, int, str]] = {}
    idempotency_owners: dict[str, str] = {}
    expected_sequence = 1
    event_count = 0

    for event in events:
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
        idempotency_key = event["idempotency_key"]
        scope = event["scope"]
        amount = event["amount"]
        state = event["state"]
        for name, value in (
            ("reservation_id", reservation_id),
            ("idempotency_key", idempotency_key),
            ("scope", scope),
        ):
            if not isinstance(value, str) or not value:
                raise ValueError(f"invalid semantic event {name}")
        if isinstance(amount, bool) or not isinstance(amount, int) or amount <= 0:
            raise ValueError("invalid semantic event amount")
        if not isinstance(state, str) or state not in _STATES:
            raise ValueError("invalid semantic event state")

        owner = idempotency_owners.get(idempotency_key)
        if owner is not None and owner != reservation_id:
            raise ValueError("idempotency key reused by another reservation")

        previous = reservations.get(reservation_id)
        if previous is None:
            if state != "held":
                raise ValueError("reservation must begin in held state")
            idempotency_owners[idempotency_key] = reservation_id
        else:
            old_key, old_scope, old_amount, old_state = previous
            if (idempotency_key, scope, amount) != (old_key, old_scope, old_amount):
                raise ValueError("reservation identity fields changed")
            if _ALLOWED_NEXT.get(old_state) != state:
                raise ValueError("invalid reservation state transition")

        reservations[reservation_id] = (
            idempotency_key,
            scope,
            amount,
            state,
        )
        expected_sequence += 1
        event_count += 1

    report = SemanticAuditReport(
        event_count=event_count,
        reservation_count=len(reservations),
        final_states=tuple(
            sorted(
                (reservation_id, value[3])
                for reservation_id, value in reservations.items()
            )
        ),
    )
    return report, reservations


def audit_quota_event_semantics(
    events: Iterable[Mapping[str, Any]],
) -> SemanticAuditReport:
    """Validate a history and return its public summary without retaining events."""
    report, _ = _audit_quota_event_semantics_with_state(events)
    return report
