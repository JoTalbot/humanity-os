"""Research-only reference prototype for query-bound Memory cursor v3.

This module is deliberately not imported by application code. It demonstrates
a deterministic query-scope digest and fail-closed cursor validation without
changing the production cursor format.
"""

from __future__ import annotations

import base64
import hashlib
import json
from typing import Any


_CURSOR_VERSION = 3


def normalize_status(status: str | None) -> str | None:
    """Normalize equivalent status filters into one stable representation."""
    if status is None:
        return None
    normalized = status.strip().casefold()
    return normalized or None


def query_scope_digest(collection: str, status: str | None) -> str:
    """Return a stable SHA-256 digest for the ordered-query identity."""
    if not collection or collection != collection.strip():
        raise ValueError("collection must be a non-empty canonical identifier")
    scope = {
        "collection": collection,
        "status": normalize_status(status),
    }
    canonical = json.dumps(scope, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def encode_cursor(
    *,
    timestamp: str,
    record_id: str,
    workspace_id: str,
    principal_id: str,
    collection: str,
    status: str | None,
) -> str:
    """Encode a v3 cursor carrying an explicit query-scope digest."""
    payload = {
        "v": _CURSOR_VERSION,
        "timestamp": timestamp,
        "record_id": record_id,
        "workspace_id": workspace_id,
        "principal_id": principal_id,
        "query_scope": query_scope_digest(collection, status),
    }
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def decode_cursor(
    token: str,
    *,
    workspace_id: str,
    principal_id: str,
    collection: str,
    status: str | None,
) -> dict[str, Any]:
    """Decode only when version, tenant, principal, and query scope all match."""
    try:
        padded = token + "=" * (-len(token) % 4)
        raw = base64.urlsafe_b64decode(padded.encode("ascii"))
        payload = json.loads(raw)
    except (ValueError, UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError("invalid cursor") from exc

    expected_scope = query_scope_digest(collection, status)
    if (
        not isinstance(payload, dict)
        or payload.get("v") != _CURSOR_VERSION
        or payload.get("workspace_id") != workspace_id
        or payload.get("principal_id") != principal_id
        or payload.get("query_scope") != expected_scope
        or not isinstance(payload.get("timestamp"), str)
        or not payload["timestamp"]
        or not isinstance(payload.get("record_id"), str)
        or not payload["record_id"]
    ):
        raise ValueError("invalid cursor")
    return payload
