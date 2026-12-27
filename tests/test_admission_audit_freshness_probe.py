"""Contract tests for the research-only admission audit freshness gate."""
import pytest

from benchmarks.prototype_admission_audit_freshness import (
    AdmissionAuditFreshnessGate,
    AuditFreshnessPolicy,
    AuditUnavailable,
)


def gate(max_age=60):
    return AdmissionAuditFreshnessGate(AuditFreshnessPolicy(max_age))


def test_admission_fails_closed_until_first_successful_audit():
    candidate = gate()
    with pytest.raises(AuditUnavailable, match="audit_never_succeeded"):
        candidate.require_fresh(now=100)
    assert candidate.last_successful_audit is None


def test_freshness_boundary_is_inclusive():
    candidate = gate(max_age=60)
    candidate.record_success(now=100)
    candidate.require_fresh(now=160)
    with pytest.raises(AuditUnavailable, match="audit_stale"):
        candidate.require_fresh(now=161)


def test_failed_audit_does_not_refresh_success_timestamp():
    candidate = gate(max_age=10)
    candidate.record_success(now=100)
    # A failed/partial audit is represented by not calling record_success().
    with pytest.raises(AuditUnavailable, match="audit_stale"):
        candidate.require_fresh(now=111)
    assert candidate.last_successful_audit == 100


def test_successful_reaudit_restores_admission_gate():
    candidate = gate(max_age=10)
    candidate.record_success(now=100)
    with pytest.raises(AuditUnavailable, match="audit_stale"):
        candidate.require_fresh(now=111)
    candidate.record_success(now=112)
    candidate.require_fresh(now=122)


def test_clock_regression_fails_closed_without_rewriting_audit_time():
    candidate = gate()
    candidate.record_success(now=100)
    candidate.require_fresh(now=110)
    with pytest.raises(AuditUnavailable, match="audit_clock_regression"):
        candidate.require_fresh(now=109)
    assert candidate.last_successful_audit == 100
    assert candidate.last_observed_now == 110


@pytest.mark.parametrize("value", [True, -1, 1.5, "100", None])
def test_clock_rejects_non_exact_or_negative_integer(value):
    candidate = gate()
    with pytest.raises(ValueError, match="invalid_now"):
        candidate.record_success(now=value)


@pytest.mark.parametrize("value", [True, 0, -1, 1.5, "60", None])
def test_policy_rejects_invalid_max_age(value):
    with pytest.raises(ValueError, match="invalid_audit_max_age"):
        AuditFreshnessPolicy(value)
