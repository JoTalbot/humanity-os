from __future__ import annotations

import importlib.util
from datetime import UTC, datetime
from pathlib import Path

MODULE_PATH = Path(__file__).parents[1] / "benchmarks" / "validate_outbox_capability_manifest.py"
SPEC = importlib.util.spec_from_file_location("outbox_capability_manifest", MODULE_PATH)
assert SPEC and SPEC.loader
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


def record(**overrides):
    value = {
        "provider": "ExamplePay",
        "api_version": "v1",
        "endpoint": "/v1/charges",
        "account_or_merchant": "merchant-test",
        "region": "region-a",
        "side_effect_type": "charge",
        "key_header": "Idempotency-Key",
        "max_key_length": 128,
        "key_charset": "ASCII",
        "retention_lower_bound_seconds": 86400,
        "safety_margin_seconds": 3600,
        "max_submission_clock_skew_seconds": 300,
        "same_key_same_request": "verified",
        "same_key_different_request": "verified",
        "concurrent_duplicate": "verified",
        "response_replay": "verified",
        "status_lookup": "unknown",
        "webhook_correlation": "documented",
        "evidence_refs": ["https://provider.invalid/idempotency"],
        "capability_state": "verified_sandbox",
        "owner_approval": False,
        "verified_at": "2026-12-25",
    }
    value.update(overrides)
    return value


def test_verified_sandbox_uses_retention_lower_bound_minus_margin():
    first = datetime(2026, 12, 25, 12, tzinfo=UTC)
    deadline = MODULE.automatic_retry_deadline(record(), first)
    assert deadline == datetime(2026, 12, 26, 10, 55, tzinfo=UTC)


def test_documented_capability_never_enables_automatic_retry():
    first = datetime(2026, 12, 25, 12, tzinfo=UTC)
    value = record(capability_state="documented")
    assert MODULE.validate(value) == []
    assert MODULE.automatic_retry_deadline(value, first) is None


def test_unknown_retention_never_enables_automatic_retry():
    first = datetime(2026, 12, 25, 12, tzinfo=UTC)
    value = record(retention_lower_bound_seconds=None)
    assert MODULE.validate(value) == []
    assert MODULE.automatic_retry_deadline(value, first) is None


def test_enabled_requires_explicit_owner_approval():
    errors = MODULE.validate(record(capability_state="enabled", owner_approval=False))
    assert any("owner_approval=true" in error for error in errors)


def test_malformed_state_type_fails_closed_without_crashing():
    errors = MODULE.validate(record(capability_state=[]))
    assert any("capability_state" in error for error in errors)


def test_margin_must_be_strictly_below_retention():
    errors = MODULE.validate(record(safety_margin_seconds=86400))
    assert any("safety margin" in error for error in errors)



def test_submission_clock_skew_is_subtracted_from_retry_horizon():
    first = datetime(2026, 12, 25, 12, tzinfo=UTC)
    deadline = MODULE.automatic_retry_deadline(record(), first)
    assert deadline == datetime(2026, 12, 26, 10, 55, tzinfo=UTC)


def test_naive_first_submission_timestamp_fails_closed():
    first = datetime(2026, 12, 25, 12)
    assert MODULE.automatic_retry_deadline(record(), first) is None


def test_submission_clock_skew_must_be_non_negative_integer():
    errors = MODULE.validate(record(max_submission_clock_skew_seconds=-1))
    assert any("max_submission_clock_skew_seconds" in error for error in errors)


def test_margin_plus_clock_skew_must_fit_inside_retention():
    errors = MODULE.validate(record(
        retention_lower_bound_seconds=3600,
        safety_margin_seconds=1800,
        max_submission_clock_skew_seconds=1800,
    ))
    assert any("clock skew" in error for error in errors)


def test_non_object_record_fails_closed():
    assert MODULE.validate([]) == ["record must be a JSON object"]

def test_not_applicable_is_an_explicit_capability_value():
    value = record(
        status_lookup="not_applicable",
        webhook_correlation="not_applicable",
    )
    assert MODULE.validate(value) == []


def test_verified_sandbox_accepts_explicitly_not_applicable_core_semantics():
    value = record(response_replay="not_applicable")
    assert MODULE.validate(value) == []
