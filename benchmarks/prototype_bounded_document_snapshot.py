"""Research-only bounded snapshot pagination contract.

This probe models a server-side immutable ordered ID list plus signed cursors.
It intentionally does not read or mutate Humanity OS production stores.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import secrets
from dataclasses import dataclass

MAX_SNAPSHOT_ROWS = 10_000
MAX_SNAPSHOT_ID_BYTES = 1_048_576
MAX_PAGE_SIZE = 100
MAX_TTL_SECONDS = 900


@dataclass(frozen=True)
class SnapshotManifest:
    snapshot_id: str
    workspace_id: str
    principal_id: str
    filter_digest: str
    membership_digest: str
    expires_at: int
    resource_ids: tuple[str, ...]


def _exact_text(value: object, field: str, limit: int = 256) -> str:
    if type(value) is not str or not value or len(value) > limit:
        raise ValueError(f"invalid_{field}")
    try:
        value.encode("utf-8")
    except UnicodeEncodeError as error:
        raise ValueError(f"invalid_{field}") from error
    return value


def _scope_digest(workspace_id: str, principal_id: str, filter_fingerprint: str) -> str:
    payload = json.dumps(
        [workspace_id, principal_id, filter_fingerprint],
        ensure_ascii=False,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def create_snapshot(
    resource_ids: list[str] | tuple[str, ...],
    *,
    workspace_id: str,
    principal_id: str,
    filter_fingerprint: str,
    now: int,
    ttl_seconds: int = 300,
    snapshot_id: str | None = None,
) -> SnapshotManifest:
    """Freeze ordered resource membership, not resource contents or permissions."""
    workspace_id = _exact_text(workspace_id, "workspace")
    principal_id = _exact_text(principal_id, "principal")
    filter_fingerprint = _exact_text(filter_fingerprint, "filter", 512)
    if type(now) is not int or now < 0:
        raise ValueError("invalid_now")
    if type(ttl_seconds) is not int or not 1 <= ttl_seconds <= MAX_TTL_SECONDS:
        raise ValueError("invalid_ttl")
    if type(resource_ids) not in (list, tuple) or len(resource_ids) > MAX_SNAPSHOT_ROWS:
        raise ValueError("snapshot_row_limit")
    ids = tuple(_exact_text(item, "resource_id") for item in resource_ids)
    if len(set(ids)) != len(ids):
        raise ValueError("duplicate_resource_id")
    id_payload_bytes = sum(len(item.encode("utf-8")) for item in ids)
    if id_payload_bytes > MAX_SNAPSHOT_ID_BYTES:
        raise ValueError("snapshot_id_bytes_limit")
    if snapshot_id is None:
        snapshot_id = secrets.token_urlsafe(18)
    snapshot_id = _exact_text(snapshot_id, "snapshot_id", 128)
    membership_payload = json.dumps(ids, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    membership_digest = hashlib.sha256(membership_payload).hexdigest()
    return SnapshotManifest(
        snapshot_id=snapshot_id,
        workspace_id=workspace_id,
        principal_id=principal_id,
        filter_digest=_scope_digest(workspace_id, principal_id, filter_fingerprint),
        membership_digest=membership_digest,
        expires_at=now + ttl_seconds,
        resource_ids=ids,
    )


def _sign(payload: bytes, key: bytes) -> str:
    return hmac.new(key, payload, hashlib.sha256).hexdigest()


def _encode_cursor(manifest: SnapshotManifest, offset: int, key: bytes) -> str:
    payload = json.dumps(
        {
            "exp": manifest.expires_at,
            "membership": manifest.membership_digest,
            "offset": offset,
            "scope": manifest.filter_digest,
            "sid": manifest.snapshot_id,
            "v": 1,
        },
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return payload.hex() + "." + _sign(payload, key)


def _decode_cursor(token: str, key: bytes) -> dict[str, object]:
    if type(token) is not str or len(token) > 2048 or token.count(".") != 1:
        raise ValueError("invalid_cursor")
    body, signature = token.split(".", 1)
    try:
        payload = bytes.fromhex(body)
        signature_bytes = bytes.fromhex(signature)
    except ValueError as error:
        raise ValueError("invalid_cursor") from error
    if len(signature_bytes) != hashlib.sha256().digest_size or signature_bytes.hex() != signature:
        raise ValueError("invalid_cursor_signature")
    expected_signature = hmac.new(key, payload, hashlib.sha256).digest()
    if not hmac.compare_digest(expected_signature, signature_bytes):
        raise ValueError("invalid_cursor_signature")
    try:
        decoded = json.loads(payload)
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ValueError("invalid_cursor") from error
    if type(decoded) is not dict or set(decoded) != {"exp", "membership", "offset", "scope", "sid", "v"}:
        raise ValueError("invalid_cursor")
    if (
        type(decoded["exp"]) is not int
        or type(decoded["offset"]) is not int
        or type(decoded["v"]) is not int
        or decoded["v"] != 1
        or type(decoded["membership"]) is not str
        or type(decoded["scope"]) is not str
        or type(decoded["sid"]) is not str
        or decoded["offset"] < 0
    ):
        raise ValueError("invalid_cursor")
    return decoded


def read_snapshot_page(
    manifest: SnapshotManifest,
    *,
    workspace_id: str,
    principal_id: str,
    filter_fingerprint: str,
    now: int,
    currently_visible_ids: set[str] | frozenset[str],
    key: bytes,
    page_size: int = 50,
    cursor: str | None = None,
) -> tuple[list[str], str | None]:
    """Read a stable ID window while rechecking current visibility on every page.

    The cursor advances across raw snapshot membership, not visible results. A
    page may therefore be empty while its cursor is non-null; clients MUST keep
    requesting pages until the cursor is null, regardless of item count.
    """
    if type(key) is not bytes or len(key) < 32:
        raise ValueError("invalid_signing_key")
    if type(page_size) is not int or not 1 <= page_size <= MAX_PAGE_SIZE:
        raise ValueError("invalid_page_size")
    if type(now) is not int or now < 0:
        raise ValueError("invalid_now")
    if type(currently_visible_ids) not in (set, frozenset):
        raise ValueError("invalid_visibility_set")
    if any(type(item) is not str for item in currently_visible_ids):
        raise ValueError("invalid_visibility_set")
    workspace_id = _exact_text(workspace_id, "workspace")
    principal_id = _exact_text(principal_id, "principal")
    filter_fingerprint = _exact_text(filter_fingerprint, "filter", 512)
    scope = _scope_digest(workspace_id, principal_id, filter_fingerprint)
    if (
        workspace_id != manifest.workspace_id
        or principal_id != manifest.principal_id
        or scope != manifest.filter_digest
    ):
        raise ValueError("snapshot_scope_mismatch")
    if now >= manifest.expires_at:
        raise ValueError("snapshot_expired")

    offset = 0
    if cursor is not None:
        decoded = _decode_cursor(cursor, key)
        if (
            decoded["sid"] != manifest.snapshot_id
            or decoded["membership"] != manifest.membership_digest
            or decoded["scope"] != manifest.filter_digest
            or decoded["exp"] != manifest.expires_at
        ):
            raise ValueError("cursor_snapshot_mismatch")
        if now >= decoded["exp"]:
            raise ValueError("snapshot_expired")
        offset = decoded["offset"]
    if offset > len(manifest.resource_ids):
        raise ValueError("cursor_out_of_range")

    end = min(offset + page_size, len(manifest.resource_ids))
    visible = [
        resource_id
        for resource_id in manifest.resource_ids[offset:end]
        if resource_id in currently_visible_ids
    ]
    next_cursor = _encode_cursor(manifest, end, key) if end < len(manifest.resource_ids) else None
    return visible, next_cursor
