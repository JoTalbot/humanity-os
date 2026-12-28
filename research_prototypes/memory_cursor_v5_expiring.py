"""Research-only expiring HMAC Memory cursor v5 reference.

Builds on v4 scope binding and authentication. Not wired into production.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
from collections.abc import Mapping
from typing import Any

_VERSION = 5
_MAX_TOKEN_LENGTH = 8192
_MAX_PAYLOAD_BYTES = 6000
_MAX_TTL_SECONDS = 3600
_FIELDS = {
    "v", "kid", "timestamp", "record_id", "workspace_id", "principal_id",
    "collection", "status", "iat", "exp",
}


def _b64encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _b64decode(segment: str) -> bytes:
    alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_"
    if not segment or any(char not in alphabet for char in segment):
        raise ValueError("invalid cursor")
    return base64.b64decode(segment + "=" * (-len(segment) % 4),
                             altchars=b"-_", validate=True)


def _pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("invalid cursor")
        result[key] = value
    return result


def _key(key: bytes) -> None:
    if not isinstance(key, bytes) or len(key) < 32:
        raise ValueError("cursor signing key must contain at least 32 bytes")


def _status(value: str | None) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError("invalid cursor")
    return value.strip().casefold() or None


def _canonical(payload: dict[str, Any]) -> bytes:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False).encode("utf-8")


def encode_cursor(*, timestamp: str, record_id: str, workspace_id: str,
                  principal_id: str, collection: str, status: str | None,
                  key_id: str, signing_key: bytes, issued_at: int,
                  ttl_seconds: int = 900) -> str:
    _key(signing_key)
    if not isinstance(key_id, str) or not key_id:
        raise ValueError("invalid cursor")
    for value in (timestamp, record_id, workspace_id, principal_id, collection):
        if not isinstance(value, str) or not value:
            raise ValueError("invalid cursor")
    if collection != collection.strip():
        raise ValueError("invalid cursor")
    if type(issued_at) is not int or type(ttl_seconds) is not int:
        raise ValueError("invalid cursor")
    if not 1 <= ttl_seconds <= _MAX_TTL_SECONDS:
        raise ValueError("invalid cursor")
    payload = {
        "v": _VERSION, "kid": key_id, "timestamp": timestamp,
        "record_id": record_id, "workspace_id": workspace_id,
        "principal_id": principal_id, "collection": collection,
        "status": _status(status), "iat": issued_at,
        "exp": issued_at + ttl_seconds,
    }
    raw = _canonical(payload)
    if len(raw) > _MAX_PAYLOAD_BYTES:
        raise ValueError("invalid cursor")
    signature = hmac.new(signing_key, raw, hashlib.sha256).digest()
    return f"{_b64encode(raw)}.{_b64encode(signature)}"


def decode_cursor(token: str, *, workspace_id: str, principal_id: str,
                  collection: str, status: str | None,
                  keyring: Mapping[str, bytes], now: int,
                  max_ttl_seconds: int = 900) -> dict[str, Any]:
    """Authenticate, scope-check, and enforce a bounded absolute lifetime."""
    try:
        if (not isinstance(token, str) or len(token) > _MAX_TOKEN_LENGTH
                or type(now) is not int
                or type(max_ttl_seconds) is not int
                or not 1 <= max_ttl_seconds <= _MAX_TTL_SECONDS):
            raise ValueError("invalid cursor")
        parts = token.split(".")
        if len(parts) != 2:
            raise ValueError("invalid cursor")
        raw, supplied = _b64decode(parts[0]), _b64decode(parts[1])
        if len(raw) > _MAX_PAYLOAD_BYTES:
            raise ValueError("invalid cursor")
        payload = json.loads(raw.decode("utf-8"), object_pairs_hook=_pairs)
        if not isinstance(payload, dict) or set(payload) != _FIELDS:
            raise ValueError("invalid cursor")
        if type(payload["v"]) is not int or payload["v"] != _VERSION:
            raise ValueError("invalid cursor")
        kid = payload["kid"]
        if not isinstance(kid, str) or not kid or kid not in keyring:
            raise ValueError("invalid cursor")
        for name in ("timestamp", "record_id", "workspace_id",
                     "principal_id", "collection"):
            if not isinstance(payload[name], str) or not payload[name]:
                raise ValueError("invalid cursor")
        if payload["collection"] != payload["collection"].strip():
            raise ValueError("invalid cursor")
        if payload["status"] is not None and (
                not isinstance(payload["status"], str)
                or payload["status"] != _status(payload["status"])):
            raise ValueError("invalid cursor")
        if (type(payload["iat"]) is not int or type(payload["exp"]) is not int
                or payload["exp"] <= payload["iat"]
                or payload["exp"] - payload["iat"] > max_ttl_seconds
                or payload["iat"] > now or now >= payload["exp"]):
            raise ValueError("invalid cursor")
        key = keyring[kid]
        _key(key)
        expected = hmac.new(key, raw, hashlib.sha256).digest()
        if not hmac.compare_digest(supplied, expected):
            raise ValueError("invalid cursor")
        expected_scope = {
            "workspace_id": workspace_id, "principal_id": principal_id,
            "collection": collection, "status": _status(status),
        }
        if any(payload[name] != value for name, value in expected_scope.items()):
            raise ValueError("invalid cursor")
        return payload
    except (KeyError, TypeError, UnicodeError, json.JSONDecodeError,
            ValueError) as exc:
        raise ValueError("invalid cursor") from exc
