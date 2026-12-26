from datetime import UTC, datetime, timedelta

import pytest

from benchmarks.prototype_provider_consent import validate_consent_envelope


NOW = datetime(2026, 12, 26, 14, 0, tzinfo=UTC)
EXPECTED = {
    "provider_id": "provider-a",
    "model_id": "model-a",
    "purpose": "answer_generation",
    "workspace_id": "workspace-1",
    "principal_id": "owner-1",
    "policy_revision": "policy-7",
    "payload_sha256": "a" * 64,
    "data_categories": ["user_query", "document_excerpt"],
}


def envelope():
    return {
        "schema_version": "1",
        **EXPECTED,
        "explicit_user_action": True,
        "issued_at": (NOW - timedelta(seconds=5)).isoformat(),
        "expires_at": (NOW + timedelta(minutes=5)).isoformat(),
        "nonce": "0123456789abcdef",
    }


def test_exact_scoped_unexpired_envelope_is_allowed():
    assert validate_consent_envelope(envelope(), expected=EXPECTED, now=NOW) == "allow"


@pytest.mark.parametrize("value", [False, 1, "true", None])
def test_consent_action_is_not_coerced(value):
    candidate = envelope()
    candidate["explicit_user_action"] = value
    assert validate_consent_envelope(candidate, expected=EXPECTED, now=NOW) == "deny_no_explicit_action"


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("provider_id", "provider-b"),
        ("model_id", "model-b"),
        ("workspace_id", "workspace-2"),
        ("principal_id", "owner-2"),
        ("policy_revision", "policy-8"),
        ("payload_sha256", "b" * 64),
    ],
)
def test_consent_is_bound_to_exact_scope(field, value):
    candidate = envelope()
    candidate[field] = value
    assert validate_consent_envelope(candidate, expected=EXPECTED, now=NOW) == "deny_scope_mismatch"


def test_unknown_fields_and_missing_fields_are_rejected():
    candidate = envelope()
    candidate["extra"] = "ignored?"
    assert validate_consent_envelope(candidate, expected=EXPECTED, now=NOW) == "deny_schema"
    del candidate["extra"]
    del candidate["nonce"]
    assert validate_consent_envelope(candidate, expected=EXPECTED, now=NOW) == "deny_schema"


def test_data_scope_cannot_be_widened_or_duplicated():
    candidate = envelope()
    candidate["data_categories"] = ["user_query", "document_excerpt", "reasoning_context"]
    assert validate_consent_envelope(candidate, expected=EXPECTED, now=NOW) == "deny_data_scope"
    candidate["data_categories"] = ["user_query", "user_query"]
    assert validate_consent_envelope(candidate, expected=EXPECTED, now=NOW) == "deny_data_scope"


def test_expired_future_and_overlong_grants_fail_closed():
    candidate = envelope()
    candidate["expires_at"] = (NOW - timedelta(seconds=1)).isoformat()
    assert validate_consent_envelope(candidate, expected=EXPECTED, now=NOW) == "deny_expired_or_future"
    candidate = envelope()
    candidate["issued_at"] = (NOW + timedelta(seconds=1)).isoformat()
    assert validate_consent_envelope(candidate, expected=EXPECTED, now=NOW) == "deny_expired_or_future"
    candidate = envelope()
    candidate["expires_at"] = (NOW + timedelta(minutes=16)).isoformat()
    assert validate_consent_envelope(candidate, expected=EXPECTED, now=NOW) == "deny_ttl"


def test_naive_timestamps_and_invalid_digest_fail_closed():
    candidate = envelope()
    candidate["issued_at"] = "2026-12-26T13:59:00"
    assert validate_consent_envelope(candidate, expected=EXPECTED, now=NOW) == "deny_timestamp"
    candidate = envelope()
    candidate["payload_sha256"] = "not-a-digest"
    expected = {**EXPECTED, "payload_sha256": "not-a-digest"}
    assert validate_consent_envelope(candidate, expected=expected, now=NOW) == "deny_digest"
