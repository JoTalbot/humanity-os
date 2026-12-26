"""Research-only validator for a narrowly scoped provider-consent envelope.

This module is a design probe. It is not wired into the API or runtime and does
not authenticate the envelope or prove that a human performed the consent action.
"""
from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Any

_HEX_256 = re.compile(r"^[0-9a-f]{64}$")
_NONCE = re.compile(r"^[A-Za-z0-9_-]{16,128}$")
_ALLOWED_DATA = frozenset({"user_query", "document_excerpt", "reasoning_context"})
_MAX_TTL_SECONDS = 900
_REQUIRED = frozenset(
    {
        "schema_version",
        "provider_id",
        "model_id",
        "purpose",
        "workspace_id",
        "principal_id",
        "policy_revision",
        "payload_sha256",
        "data_categories",
        "explicit_user_action",
        "issued_at",
        "expires_at",
        "nonce",
    }
)


def _timestamp(value: object) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        return None
    return parsed.astimezone(UTC)


def validate_consent_envelope(
    envelope: object, *, expected: dict[str, Any], now: datetime
) -> str:
    """Return 'allow' or a stable deny reason; never coerce consent values."""
    if not isinstance(envelope, dict) or frozenset(envelope) != _REQUIRED:
        return "deny_schema"
    if envelope["schema_version"] != "1":
        return "deny_version"
    if envelope["explicit_user_action"] is not True:
        return "deny_no_explicit_action"

    for field in (
        "provider_id",
        "model_id",
        "purpose",
        "workspace_id",
        "principal_id",
        "policy_revision",
        "payload_sha256",
    ):
        value = envelope[field]
        if not isinstance(value, str) or not value or value != expected.get(field):
            return "deny_scope_mismatch"

    digest = envelope["payload_sha256"]
    if not _HEX_256.fullmatch(digest):
        return "deny_digest"

    categories = envelope["data_categories"]
    if (
        not isinstance(categories, list)
        or not categories
        or any(not isinstance(item, str) or item not in _ALLOWED_DATA for item in categories)
        or len(set(categories)) != len(categories)
        or set(categories) != set(expected.get("data_categories", ()))
    ):
        return "deny_data_scope"

    nonce = envelope["nonce"]
    if not isinstance(nonce, str) or not _NONCE.fullmatch(nonce):
        return "deny_nonce"

    issued = _timestamp(envelope["issued_at"])
    expires = _timestamp(envelope["expires_at"])
    if issued is None or expires is None:
        return "deny_timestamp"
    if not isinstance(now, datetime) or now.tzinfo is None or now.utcoffset() is None:
        return "deny_clock"
    current = now.astimezone(UTC)
    if issued > current or expires <= current or expires <= issued:
        return "deny_expired_or_future"
    if (expires - issued).total_seconds() > _MAX_TTL_SECONDS:
        return "deny_ttl"
    return "allow"
