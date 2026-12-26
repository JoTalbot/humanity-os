"""Regression tests for the synthetic receiver negative-lookup finality probe."""
from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

_PROBE_PATH = (
    Path(__file__).resolve().parents[1]
    / "benchmarks"
    / "probe_outbox_negative_lookup_finality.py"
)
_SPEC = importlib.util.spec_from_file_location(
    "outbox_negative_lookup_finality_probe",
    _PROBE_PATH,
)
if _SPEC is None or _SPEC.loader is None:
    raise ImportError(f"cannot load research probe at {_PROBE_PATH}")
_PROBE = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_PROBE)

Consistency = _PROBE.Consistency
LookupEvidence = _PROBE.LookupEvidence
classify_lookup = _PROBE.classify_lookup


@pytest.fixture
def evidence() -> LookupEvidence:
    return LookupEvidence(
        result="not_found",
        authenticated=True,
        scope_matches=True,
        consistency=Consistency.BOUNDED_STALENESS,
        age_lower_bound_seconds=20,
        age_upper_bound_seconds=25,
        max_inflight_commit_delay_seconds=5,
        max_replication_lag_seconds=7,
        clock_uncertainty_seconds=2,
        safety_margin_seconds=3,
        minimum_receipt_retention_seconds=100,
    )


def test_negative_lookup_is_final_only_after_all_bounded_delays(evidence: LookupEvidence) -> None:
    decision = classify_lookup(evidence)
    assert decision.state == "proven_not_applied"
    assert decision.finality_horizon_seconds == 17
    assert decision.may_replay_same_key
    assert not decision.manual_review_required


def test_age_lower_bound_must_reach_finality_horizon(evidence: LookupEvidence) -> None:
    decision = classify_lookup(
        LookupEvidence(**{**evidence.__dict__, "age_lower_bound_seconds": 16})
    )
    assert decision.state == "negative_not_final"
    assert not decision.may_replay_same_key


def test_receipt_must_still_be_inside_minimum_retention(evidence: LookupEvidence) -> None:
    decision = classify_lookup(
        LookupEvidence(**{**evidence.__dict__, "age_upper_bound_seconds": 100})
    )
    assert decision.state == "negative_after_retention"
    assert not decision.may_replay_same_key


def test_unknown_consistency_never_authorizes_replay(evidence: LookupEvidence) -> None:
    decision = classify_lookup(
        LookupEvidence(**{**evidence.__dict__, "consistency": Consistency.UNKNOWN})
    )
    assert decision.state == "negative_not_authoritative"
    assert not decision.may_replay_same_key


def test_missing_receipt_retention_never_authorizes_replay(evidence: LookupEvidence) -> None:
    decision = classify_lookup(
        LookupEvidence(**{**evidence.__dict__, "minimum_receipt_retention_seconds": None})
    )
    assert decision.state == "receipt_retention_unknown"
    assert not decision.may_replay_same_key


@pytest.mark.parametrize(
    "consistency",
    [Consistency.UNKNOWN, "unrecognized-consistency"],
)
def test_exact_receipt_reconciles_without_negative_consistency_metadata(
    evidence: LookupEvidence,
    consistency: object,
) -> None:
    decision = classify_lookup(
        LookupEvidence(
            **{
                **evidence.__dict__,
                "result": "exact_receipt",
                "consistency": consistency,
                "minimum_receipt_retention_seconds": None,
            }
        )
    )
    assert decision.state == "delivered_reconciled"
    assert not decision.may_replay_same_key
    assert not decision.manual_review_required


def test_exact_receipt_still_requires_authentication(evidence: LookupEvidence) -> None:
    decision = classify_lookup(
        LookupEvidence(
            **{
                **evidence.__dict__,
                "result": "exact_receipt",
                "authenticated": False,
                "consistency": Consistency.UNKNOWN,
            }
        )
    )
    assert decision.state == "lookup_unauthenticated"
    assert decision.manual_review_required


def test_exact_receipt_still_requires_exact_scope(evidence: LookupEvidence) -> None:
    decision = classify_lookup(
        LookupEvidence(
            **{
                **evidence.__dict__,
                "result": "exact_receipt",
                "scope_matches": False,
                "consistency": Consistency.UNKNOWN,
            }
        )
    )
    assert decision.state == "lookup_scope_mismatch"
    assert decision.manual_review_required


@pytest.mark.parametrize(
    ("result", "expected"),
    [
        ("conflicting_receipt", "receipt_conflict"),
        ("unavailable", "lookup_unavailable"),
    ],
)
def test_other_receipt_outcomes_fail_closed_with_unknown_consistency(
    evidence: LookupEvidence,
    result: str,
    expected: str,
) -> None:
    decision = classify_lookup(
        LookupEvidence(
            **{
                **evidence.__dict__,
                "result": result,
                "consistency": Consistency.UNKNOWN,
            }
        )
    )
    assert decision.state == expected
    assert not decision.may_replay_same_key


def test_linearizable_lookup_cannot_claim_replication_lag(evidence: LookupEvidence) -> None:
    invalid = LookupEvidence(
        **{
            **evidence.__dict__,
            "consistency": Consistency.LINEARIZABLE,
            "max_replication_lag_seconds": 1,
        }
    )
    with pytest.raises(ValueError, match="cannot declare replication lag"):
        classify_lookup(invalid)


@pytest.mark.parametrize(
    ("field", "value", "error"),
    [
        ("age_lower_bound_seconds", -1, ValueError),
        ("age_upper_bound_seconds", 1.5, TypeError),
        ("clock_uncertainty_seconds", True, TypeError),
        ("minimum_receipt_retention_seconds", 0, ValueError),
    ],
)
def test_invalid_bounds_and_durations_are_rejected(
    evidence: LookupEvidence,
    field: str,
    value: object,
    error: type[Exception],
) -> None:
    with pytest.raises(error):
        classify_lookup(LookupEvidence(**{**evidence.__dict__, field: value}))


def test_unauthenticated_lookup_never_authorizes_replay(evidence: LookupEvidence) -> None:
    decision = classify_lookup(
        LookupEvidence(**{**evidence.__dict__, "authenticated": False})
    )
    assert decision.state == "lookup_unauthenticated"
    assert not decision.may_replay_same_key


def test_wrong_provider_scope_never_authorizes_replay(evidence: LookupEvidence) -> None:
    decision = classify_lookup(
        LookupEvidence(**{**evidence.__dict__, "scope_matches": False})
    )
    assert decision.state == "lookup_scope_mismatch"
    assert not decision.may_replay_same_key


def test_unknown_consistency_value_fails_closed(evidence: LookupEvidence) -> None:
    decision = classify_lookup(
        LookupEvidence(**{**evidence.__dict__, "consistency": "linearizable"})
    )
    assert decision.state == "negative_not_authoritative"
    assert not decision.may_replay_same_key
