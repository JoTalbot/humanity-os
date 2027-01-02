"""Execute the Memory cursor-scope probe and v3 reference prototype tests."""
from __future__ import annotations

import runpy
from pathlib import Path

import pytest

from research_prototypes.memory_cursor_v3_scope import decode_cursor, encode_cursor


def test_memory_cursor_filter_binding_probe_reproduces_both_mismatches() -> None:
    probe = (
        Path(__file__).resolve().parents[1]
        / "benchmarks"
        / "probe_memory_cursor_filter_binding.py"
    )
    namespace = runpy.run_path(str(probe), run_name="memory_cursor_filter_binding_probe")
    assert namespace["main"]() == 0


def _cursor() -> str:
    return encode_cursor(
        timestamp="2026-12-28T12:00:00+00:00",
        record_id="record-123",
        workspace_id="workspace-1",
        principal_id="principal-1",
        collection="proposals",
        status="pending_review",
    )


def test_v3_cursor_accepts_same_scope_and_normalized_status() -> None:
    payload = decode_cursor(
        _cursor(),
        workspace_id="workspace-1",
        principal_id="principal-1",
        collection="proposals",
        status=" PENDING_REVIEW ",
    )
    assert payload["v"] == 3
    assert payload["record_id"] == "record-123"


@pytest.mark.parametrize(
    ("overrides", "reason"),
    [
        ({"status": "approved"}, "status filter mismatch"),
        ({"collection": "memories", "status": "active"}, "collection mismatch"),
        ({"workspace_id": "workspace-2"}, "workspace mismatch"),
        ({"principal_id": "principal-2"}, "principal mismatch"),
    ],
)
def test_v3_cursor_rejects_scope_mismatch(overrides: dict[str, str], reason: str) -> None:
    del reason  # The parameter name documents the intended fail-closed dimension.
    arguments = {
        "workspace_id": "workspace-1",
        "principal_id": "principal-1",
        "collection": "proposals",
        "status": "pending_review",
    }
    arguments.update(overrides)
    with pytest.raises(ValueError, match="invalid cursor"):
        decode_cursor(_cursor(), **arguments)


def test_v3_cursor_rejects_legacy_version_and_malformed_token() -> None:
    import base64
    import json

    legacy = base64.urlsafe_b64encode(
        json.dumps(
            {
                "v": 2,
                "timestamp": "2026-12-28T12:00:00+00:00",
                "record_id": "record-123",
                "workspace_id": "workspace-1",
                "principal_id": "principal-1",
            }
        ).encode("utf-8")
    ).decode("ascii").rstrip("=")
    arguments = {
        "workspace_id": "workspace-1",
        "principal_id": "principal-1",
        "collection": "proposals",
        "status": "pending_review",
    }
    with pytest.raises(ValueError, match="invalid cursor"):
        decode_cursor(legacy, **arguments)
    with pytest.raises(ValueError, match="invalid cursor"):
        decode_cursor("not-a-cursor", **arguments)


def test_v3_scope_digest_does_not_claim_cursor_integrity() -> None:
    import base64
    import json

    token = _cursor()
    payload = json.loads(
        base64.urlsafe_b64decode(token + "=" * (-len(token) % 4))
    )
    payload["timestamp"] = "2099-01-01T00:00:00+00:00"
    payload["record_id"] = "caller-controlled-boundary"
    tampered = base64.urlsafe_b64encode(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).decode("ascii").rstrip("=")

    decoded = decode_cursor(
        tampered,
        workspace_id="workspace-1",
        principal_id="principal-1",
        collection="proposals",
        status="pending_review",
    )
    assert decoded["timestamp"] == "2099-01-01T00:00:00+00:00"
    assert decoded["record_id"] == "caller-controlled-boundary"
