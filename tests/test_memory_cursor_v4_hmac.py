"""Security-boundary tests for the HMAC-authenticated cursor v4 prototype."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json

import pytest

from research_prototypes.memory_cursor_v4_hmac import decode_cursor, encode_cursor

KEY_A = b"a" * 32
KEY_B = b"b" * 32
KEYRING = {"key-a": KEY_A, "key-b": KEY_B}


def _cursor(*, key_id: str = "key-a", key: bytes = KEY_A) -> str:
    return encode_cursor(
        timestamp="2026-12-28T12:00:00+00:00",
        record_id="record-123",
        workspace_id="workspace-1",
        principal_id="principal-1",
        collection="proposals",
        status=" Pending_Review ",
        key_id=key_id,
        signing_key=key,
    )


def _decode(token: str, **overrides: object) -> dict[str, object]:
    scope: dict[str, object] = {
        "workspace_id": "workspace-1",
        "principal_id": "principal-1",
        "collection": "proposals",
        "status": "pending_review",
        "keyring": KEYRING,
    }
    scope.update(overrides)
    return decode_cursor(token, **scope)  # type: ignore[arg-type]


def test_v4_authenticates_complete_payload_and_normalizes_scope() -> None:
    decoded = _decode(_cursor())
    assert decoded["v"] == 4
    assert decoded["status"] == "pending_review"


@pytest.mark.parametrize(
    ("field", "replacement"),
    [
        ("timestamp", "2099-01-01T00:00:00+00:00"),
        ("record_id", "attacker-controlled-boundary"),
        ("workspace_id", "workspace-2"),
        ("principal_id", "principal-2"),
        ("collection", "memories"),
        ("status", "approved"),
    ],
)
def test_payload_tampering_or_scope_change_is_rejected(
    field: str, replacement: str
) -> None:
    token = _cursor()
    payload_segment, signature_segment = token.split(".")
    raw = base64.urlsafe_b64decode(
        payload_segment + "=" * (-len(payload_segment) % 4)
    )
    payload = json.loads(raw)
    payload[field] = replacement
    changed = base64.urlsafe_b64encode(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    ).decode().rstrip("=")
    with pytest.raises(ValueError, match="invalid cursor"):
        _decode(f"{changed}.{signature_segment}")


def test_key_rotation_accepts_old_key_only_while_retained() -> None:
    old_token = _cursor(key_id="key-a", key=KEY_A)
    assert _decode(old_token, keyring={"key-a": KEY_A})["kid"] == "key-a"
    with pytest.raises(ValueError, match="invalid cursor"):
        _decode(old_token, keyring={"key-b": KEY_B})


def test_signature_from_wrong_key_and_malformed_tokens_are_rejected() -> None:
    with pytest.raises(ValueError, match="invalid cursor"):
        _decode(_cursor(key_id="key-a", key=KEY_B))
    for token in ("", "not-a-token", "a.b.c", "!!!!.!!!!"):
        with pytest.raises(ValueError, match="invalid cursor"):
            _decode(token)


def test_signing_key_must_have_at_least_256_bits() -> None:
    with pytest.raises(ValueError, match="32 bytes"):
        encode_cursor(
            timestamp="now",
            record_id="r1",
            workspace_id="w1",
            principal_id="p1",
            collection="proposals",
            status=None,
            key_id="weak",
            signing_key=b"short",
        )

@pytest.mark.parametrize(
    ("scope", "value"),
    [
        ("collection", "memories"),
        ("status", "approved"),
        ("workspace_id", "workspace-2"),
        ("principal_id", "principal-2"),
    ],
)
def test_valid_signature_is_rejected_for_different_request_scope(
    scope: str, value: str
) -> None:
    with pytest.raises(ValueError, match="invalid cursor"):
        _decode(_cursor(), **{scope: value})


def test_new_key_can_issue_and_verify_rotated_cursor() -> None:
    token = _cursor(key_id="key-b", key=KEY_B)
    assert _decode(token)["kid"] == "key-b"

def _signed_payload(payload: dict[str, object]) -> str:
    raw = json.dumps(
        payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    ).encode("utf-8")
    signature = hmac.new(KEY_A, raw, hashlib.sha256).digest()
    payload_segment = base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")
    signature_segment = base64.urlsafe_b64encode(signature).decode("ascii").rstrip("=")
    return f"{payload_segment}.{signature_segment}"


@pytest.mark.parametrize(
    ("field", "replacement"),
    [
        ("kid", ""),
        ("timestamp", []),
        ("record_id", 7),
        ("workspace_id", None),
        ("principal_id", {}),
        ("collection", 42),
        ("status", []),
    ],
)
def test_even_validly_signed_payloads_require_strict_field_types(
    field: str, replacement: object
) -> None:
    token = _cursor()
    payload_segment = token.split(".")[0]
    raw = base64.urlsafe_b64decode(
        payload_segment + "=" * (-len(payload_segment) % 4)
    )
    payload = json.loads(raw)
    payload[field] = replacement

    with pytest.raises(ValueError, match="invalid cursor"):
        _decode(_signed_payload(payload))


def test_duplicate_json_keys_are_rejected_even_with_valid_signature() -> None:
    raw = (
        b'{"collection":"proposals","kid":"key-a","principal_id":"principal-1",'
        b'"record_id":"record-123","status":"pending_review",'
        b'"timestamp":"2026-12-28T12:00:00+00:00","v":4,"v":4,'
        b'"workspace_id":"workspace-1"}'
    )
    signature = hmac.new(KEY_A, raw, hashlib.sha256).digest()
    token = (
        base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")
        + "."
        + base64.urlsafe_b64encode(signature).decode("ascii").rstrip("=")
    )
    with pytest.raises(ValueError, match="invalid cursor"):
        _decode(token)

