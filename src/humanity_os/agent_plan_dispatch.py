"""Fail-closed validation for future outbox dispatch integrations.

This module prepares an immutable, auditable dispatch description only. It
contains no adapter registry, network client, callback, or delivery method.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any


class OutboxDispatchClaimInvalid(ValueError):
    """Raised when a claimed outbox operation cannot be safely described."""


@dataclass(frozen=True, slots=True)
class OutboxDispatchEnvelope:
    """Immutable description of a live claim; never performs delivery."""

    operation_id: str
    idempotency_key: str
    payload_digest: str
    payload_json: str
    worker_id: str
    claim_token: str
    claim_expires_at: str
    dispatch_enabled: bool = False

    @property
    def payload(self) -> Any:
        """Return a fresh JSON value so callers cannot mutate the envelope."""
        return json.loads(self.payload_json)


def prepare_outbox_dispatch(
    operation: dict,
    *,
    worker_id: str,
    claim_token: str,
    now: datetime | None = None,
) -> OutboxDispatchEnvelope:
    """Validate a live worker claim and return a non-executable envelope.

    The explicit false dispatch flag is part of the contract. Consumers must
    not infer permission to invoke an adapter from successful validation.
    """
    if not isinstance(operation, dict):
        raise TypeError("Outbox operation must be an object")
    if not isinstance(worker_id, str) or not worker_id.strip():
        raise OutboxDispatchClaimInvalid("A worker identity is required")
    if worker_id != worker_id.strip():
        raise OutboxDispatchClaimInvalid("Worker identity must be trimmed")
    if not isinstance(claim_token, str) or not claim_token.strip():
        raise OutboxDispatchClaimInvalid("A claim token is required")
    if claim_token != claim_token.strip():
        raise OutboxDispatchClaimInvalid("Claim token must be trimmed")
    if operation.get("status") != "claimed":
        raise OutboxDispatchClaimInvalid("Only claimed operations can be prepared")
    if operation.get("claim_worker_id") != worker_id:
        raise OutboxDispatchClaimInvalid("Claim belongs to another worker")
    if operation.get("claim_token") != claim_token:
        raise OutboxDispatchClaimInvalid("Claim token does not match")
    expires_raw = operation.get("claim_expires_at")
    if not isinstance(expires_raw, str):
        raise OutboxDispatchClaimInvalid("Claim expiry is missing")
    try:
        expires_at = datetime.fromisoformat(expires_raw)
    except ValueError as exc:
        raise OutboxDispatchClaimInvalid("Claim expiry is invalid") from exc
    if now is not None and not isinstance(now, datetime):
        raise TypeError("Dispatch validation time must be a datetime")
    current = now if now is not None else datetime.now(UTC)
    if current.tzinfo is None or current.utcoffset() is None:
        raise ValueError("Dispatch validation timestamps must include a timezone")
    if expires_at.tzinfo is None or expires_at.utcoffset() is None:
        raise OutboxDispatchClaimInvalid("Claim expiry must include a timezone")
    if expires_at.astimezone(UTC) <= current.astimezone(UTC):
        raise OutboxDispatchClaimInvalid("Claim has expired")
    payload = operation.get("payload")
    try:
        payload_json = json.dumps(
            payload, sort_keys=True, separators=(",", ":"),
            ensure_ascii=False, allow_nan=False,
        )
    except (TypeError, ValueError) as exc:
        raise OutboxDispatchClaimInvalid("Claim payload must be finite JSON data") from exc
    digest = hashlib.sha256(payload_json.encode("utf-8")).hexdigest()
    if operation.get("payload_digest") != digest:
        raise OutboxDispatchClaimInvalid("Claim payload digest does not match")
    operation_id = operation.get("id")
    idempotency_key = operation.get("idempotency_key")
    if not isinstance(operation_id, str) or not operation_id.strip():
        raise OutboxDispatchClaimInvalid("Operation identity is missing")
    if operation_id != operation_id.strip():
        raise OutboxDispatchClaimInvalid("Operation identity must be trimmed")
    if not isinstance(idempotency_key, str) or not idempotency_key.strip():
        raise OutboxDispatchClaimInvalid("Idempotency key is missing")
    if idempotency_key != idempotency_key.strip():
        raise OutboxDispatchClaimInvalid("Idempotency key must be trimmed")
    return OutboxDispatchEnvelope(
        operation_id=operation_id,
        idempotency_key=idempotency_key,
        payload_digest=digest,
        payload_json=payload_json,
        worker_id=worker_id,
        claim_token=claim_token,
        claim_expires_at=expires_at.astimezone(UTC).isoformat(),
    )


__all__ = [
    "OutboxDispatchClaimInvalid",
    "OutboxDispatchEnvelope",
    "prepare_outbox_dispatch",
]
