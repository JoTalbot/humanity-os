from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

_PATH = (
    Path(__file__).resolve().parents[1]
    / "benchmarks"
    / "probe_outbox_receipt_retention.py"
)

_SPEC = importlib.util.spec_from_file_location("outbox_receipt_retention_probe", _PATH)

assert _SPEC is not None and _SPEC.loader is not None

probe = importlib.util.module_from_spec(_SPEC)

sys.modules[_SPEC.name] = probe

_SPEC.loader.exec_module(probe)

def policy(**overrides):
    values = {
        "retry_window_seconds": 100,
        "recovery_outage_seconds": 50,
        "operator_reconciliation_seconds": 200,
        "clock_skew_margin_seconds": 10,
        "provider_retention_seconds": 360,
    }
    values.update(overrides)
    return probe.RetentionPolicy(**values)

def classify(*, lookup="not_found", match=None, age=0, upper=None, configured=None):
    return probe.classify_lookup(
        lookup=lookup,
        receipt_matches=match,
        elapsed_since_acceptance_lower_bound=age,
        elapsed_since_acceptance_upper_bound=age if upper is None else upper,
        policy=configured or policy(),
    )

def test_required_retention_is_conservative_sum_of_operational_windows():
    configured = policy()
    assert configured.required_retention_seconds == 360
    assert configured.sufficient

def test_insufficient_provider_retention_is_detected_only_after_definite_expiry():
    configured = policy(provider_retention_seconds=250)
    assert not configured.sufficient
    result = classify(age=250, upper=300, configured=configured)
    assert result.state == "retention_gap"
    assert not result.may_replay
    assert result.manual_review_required

def test_upper_bound_crossing_provider_retention_does_not_prove_retention_gap():
    configured = policy(provider_retention_seconds=250)
    result = classify(age=200, upper=300, configured=configured)
    assert result.state == "not_found_still_ambiguous"
    assert not result.may_replay
    assert result.manual_review_required

def test_not_found_inside_retention_remains_ambiguous():
    result = classify(age=359)
    assert result.state == "not_found_still_ambiguous"
    assert not result.may_replay
    assert result.manual_review_required

def test_upper_bound_crossing_required_horizon_does_not_prove_expiry():
    result = classify(age=300, upper=400)
    assert result.state == "not_found_still_ambiguous"
    assert not result.may_replay
    assert result.manual_review_required

def test_exact_lower_bound_at_required_horizon_is_definitely_expired():
    result = classify(age=360, upper=400)
    assert result.state == "expired_unknown"
    assert not result.may_replay
    assert result.manual_review_required

def test_expired_unknown_remains_fail_closed_even_with_sufficient_retention():
    result = classify(age=10_000)
    assert result.state == "expired_unknown"
    assert not result.may_replay

def test_matching_receipt_reconciles_original_operation():
    result = classify(lookup="found", match=True, age=10_000)
    assert result.state == "delivered_reconciled"
    assert not result.may_replay
    assert not result.manual_review_required

def test_mismatched_receipt_is_conflict_not_retry():
    result = classify(lookup="found", match=False)
    assert result.state == "receipt_conflict"
    assert not result.may_replay
    assert result.manual_review_required

def test_unavailable_lookup_never_authorizes_replay():
    result = classify(lookup="unavailable")
    assert result.state == "unknown_lookup_unavailable"
    assert not result.may_replay
    assert result.manual_review_required

@pytest.mark.parametrize(
    "kwargs",
    (
        {"lookup": "found", "match": None},
        {"lookup": "unavailable", "match": True},
        {"lookup": "unknown"},
        {"lookup": "not_found", "match": False},
    ),
)
def test_invalid_lookup_evidence_is_rejected(kwargs):
    with pytest.raises(ValueError):
        classify(**kwargs)

@pytest.mark.parametrize(
    "field",
    (
        "retry_window_seconds",
        "recovery_outage_seconds",
        "operator_reconciliation_seconds",
        "clock_skew_margin_seconds",
        "provider_retention_seconds",
    ),
)
def test_boolean_duration_is_not_accepted_as_integer(field):
    with pytest.raises(TypeError):
        policy(**{field: True})

@pytest.mark.parametrize("age,upper", ((-1, 0), (True, True), (10, 9), (1.5, 2)))
def test_invalid_elapsed_age_interval_is_rejected(age, upper):
    with pytest.raises(ValueError):
        classify(age=age, upper=upper)

def test_insufficient_provider_retention_is_detected():
    configured = policy(provider_retention_seconds=359)
    assert not configured.sufficient
    result = classify(age=359, configured=configured)
    assert result.state == "retention_gap"
    assert not result.may_replay
    assert result.manual_review_required

def test_exact_retention_boundary_is_expired_and_never_replayed():
    result = classify(age=360)
    assert result.state == "expired_unknown"
    assert not result.may_replay
    assert result.manual_review_required

@pytest.mark.parametrize("age", (-1, True, 1.5))
def test_invalid_elapsed_age_is_rejected(age):
    with pytest.raises(ValueError):
        classify(age=age)
