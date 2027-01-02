"""Expiry and replay-boundary tests for the research-only cursor v5."""
import pytest

from research_prototypes.memory_cursor_v5_expiring import decode_cursor, encode_cursor

KEY = b"k" * 32
RING = {"k1": KEY}


def token(**kwargs):
    values = {
        "timestamp": "2026-12-28T12:00:00Z",
        "record_id": "r1",
        "workspace_id": "w1",
        "principal_id": "p1",
        "collection": "proposals",
        "status": " Pending ",
        "key_id": "k1",
        "signing_key": KEY,
        "issued_at": 1000,
        "ttl_seconds": 300,
    }
    values.update(kwargs)
    return encode_cursor(**values)


def decode(value, **kwargs):
    scope = {
        "workspace_id": "w1",
        "principal_id": "p1",
        "collection": "proposals",
        "status": "pending",
        "keyring": RING,
        "now": 1100,
    }
    scope.update(kwargs)
    return decode_cursor(value, **scope)


def test_cursor_is_valid_inside_its_lifetime():
    assert decode(token())["exp"] == 1300


@pytest.mark.parametrize("now", [999, 1300, 999999])
def test_expired_or_not_yet_valid_cursor_is_rejected(now):
    with pytest.raises(ValueError, match="invalid cursor"):
        decode(token(), now=now)


def test_verifier_enforces_its_own_maximum_ttl():
    with pytest.raises(ValueError, match="invalid cursor"):
        decode(token(ttl_seconds=1200), max_ttl_seconds=900)


@pytest.mark.parametrize("ttl", [0, -1, 3601])
def test_issuer_rejects_invalid_lifetime(ttl):
    with pytest.raises(ValueError, match="invalid cursor"):
        token(ttl_seconds=ttl)


def test_issuer_rejects_payload_that_would_exceed_verifier_budget():
    with pytest.raises(ValueError, match="invalid cursor"):
        token(workspace_id="w" * 6000)


def test_scope_and_key_rotation_still_apply():
    with pytest.raises(ValueError, match="invalid cursor"):
        decode(token(), collection="memories")
    with pytest.raises(ValueError, match="invalid cursor"):
        decode(token(), keyring={})
