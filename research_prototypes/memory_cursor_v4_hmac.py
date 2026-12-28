"""Research-only HMAC-authenticated Memory cursor v4 reference prototype.

Not imported by application code. Uses stdlib only and keeps authorization
predicates outside the cursor mechanism.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
from collections.abc import Mapping
from typing import Any

_CURSOR_VERSION = 4
_MAX_TOKEN_LENGTH = 8192
_REQUIRED_FIELDS = {
    "v", "kid", "timestamp", "record_id", "workspace_id", "principal_id",
    "collection", "status",
}


def _canonical_json(payload: dict[str, Any]) -> bytes:
    return json.dumps(
        payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    ).encode("utf-8")


def _b64encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _b64decode(segment: str) -> bytes:
    if not segment or any(char not in
            "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_"
            for char in segment):
        raise ValueError("invalid cursor")
    padded = segment + "=" * (-len(segment) % 4)
    return base64.b64decode(padded, altchars=b"-_", validate=True)


def _reject_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("invalid cursor")
        result[key] = value
    return result


def _validate_key(key: bytes) -> None:
    if not isinstance(key, bytes) or len(key) < 32:
        raise ValueError("cursor signing key must contain at least 32 bytes")


def normalize_status(status: str | None) -> str | None:
    if status is None:
        return None
    if not isinstance(status, str):
        raise TypeError("status must be a string or None")
    normalized = status.strip().casefold()
    return normalized or None


def encode_cursor(
    *,
    timestamp: str,
    record_id: str,
    workspace_id: str,
    principal_id: str,
    collection: str,
    status: str | None,
    key_id: str,
    signing_key: bytes,
) -> str:
    """Return a v4 cursor authenticated over every canonical payload field."""
    _validate_key(signing_key)
    if not key_id or not isinstance(key_id, str):
        raise ValueError("key_id must be a non-empty string")
    for name, value in (
        ("timestamp", timestamp), ("record_id", record_id),
        ("workspace_id", workspace_id), ("principal_id", principal_id),
        ("collection", collection),
    ):
        if not isinstance(value, str) or not value:
            raise ValueError(f"{name} must be a non-empty string")
    if collection != collection.strip():
        raise ValueError("collection must be canonical")

    payload = {
        "v": _CURSOR_VERSION,
        "kid": key_id,
        "timestamp": timestamp,
        "record_id": record_id,
        "workspace_id": workspace_id,
        "principal_id": principal_id,
        "collection": collection,
        "status": normalize_status(status),
    }
    raw = _canonical_json(payload)
    signature = hmac.new(signing_key, raw, hashlib.sha256).digest()
    return f"{_b64encode(raw)}.{_b64encode(signature)}"


def decode_cursor(
    token: str,
    *,
    workspace_id: str,
    principal_id: str,
    collection: str,
    status: str | None,
    keyring: Mapping[str, bytes],
) -> dict[str, Any]:
    """Verify signature in constant time, then enforce complete query scope."""
    try:
        if not isinstance(token, str) or len(token) > _MAX_TOKEN_LENGTH:
            raise ValueError("invalid cursor")
        parts = token.split(".")
        if len(parts) != 2:
            raise ValueError("invalid cursor")
        raw = _b64decode(parts[0])
        supplied_signature = _b64decode(parts[1])
        payload = json.loads(
            raw.decode("utf-8"), object_pairs_hook=_reject_duplicate_keys
        )
        if not isinstance(payload, dict) or set(payload) != _REQUIRED_FIELDS:
            raise ValueError("invalid cursor")
        if type(payload.get("v")) is not int or payload["v"] != _CURSOR_VERSION:
            raise ValueError("invalid cursor")
        # Validate the complete payload shape before using any field. A valid
        # MAC is not a substitute for structural validation (for example, a
        # signer bug must not turn a non-string collection into AttributeError).
        key_id = payload.get("kid")
        if not isinstance(key_id, str) or not key_id or key_id not in keyring:
            raise ValueError("invalid cursor")
        for name in (
            "timestamp", "record_id", "workspace_id", "principal_id", "collection"
        ):
            value = payload.get(name)
            if not isinstance(value, str) or not value:
                raise ValueError("invalid cursor")
        if payload["collection"] != payload["collection"].strip():
            raise ValueError("invalid cursor")
        payload_status = payload.get("status")
        if payload_status is not None and (
            not isinstance(payload_status, str)
            or payload_status != normalize_status(payload_status)
        ):
            raise ValueError("invalid cursor")

        signing_key = keyring[key_id]
        _validate_key(signing_key)
        expected_signature = hmac.new(signing_key, raw, hashlib.sha256).digest()
        if not hmac.compare_digest(supplied_signature, expected_signature):
            raise ValueError("invalid cursor")

        expected_scope = {
            "workspace_id": workspace_id,
            "principal_id": principal_id,
            "collection": collection,
            "status": normalize_status(status),
        }
        if any(payload.get(name) != value for name, value in expected_scope.items()):
            raise ValueError("invalid cursor")
        return payload
    except (KeyError, TypeError, UnicodeError, json.JSONDecodeError, ValueError) as exc:
        raise ValueError("invalid cursor") from exc
