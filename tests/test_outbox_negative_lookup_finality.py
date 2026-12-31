"""Regression tests for the synthetic receiver negative-lookup finality probe."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

_PATH = (
    Path(__file__).resolve().parents[1]
    / "benchmarks"
    / "probe_outbox_negative_lookup_finality.py"
)

_SPEC = importlib.util.spec_from_file_location(
    "outbox_negative_lookup_finality_probe", _PATH
)

assert _SPEC is not None and _SPEC.loader is not None

probe = importlib.util.module_from_spec(_SPEC)

sys.modules[_SPEC.name] = probe

_SPEC.loader.exec_module(probe)

Consistency = probe.Consistency

LookupEvidence = probe.LookupEvidence

classify_lookup = probe.classify_lookup

@pytest.fixture
def evidence() -> LookupEvidence:
    return LookupEvidence(
        result="not_found",
        authenticated=True,
        persisted_idempotency_key="idem-001",
        queried_idempotency_key="idem-001",
        persisted_scope_fingerprint="sha256:scope-a",
        lookup_scope_fingerprint="sha256:scope-a",
        consistency=Consistency.BOUNDED_STALENESS,
        age_lower_bound_seconds=20,
        age_upper_bound_seconds=25,
        max_inflight_commit_delay_seconds=5,
        max_replication_lag_seconds=7,
        clock_uncertainty_seconds=2,
        safety_margin_seconds=3,
        minimum_receipt_retention_seconds=100,
    )

def test_negative_lookup_is_final_only_after_all_bounded_delays(
    evidence: LookupEvidence,
) -> None:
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

def test_receipt_must_still_be_inside_minimum_retention(
    evidence: LookupEvidence,
) -> None:
    decision = classify_lookup(
        LookupEvidence(**{**evidence.__dict__, "age_upper_bound_seconds": 100})
    )
    assert decision.state == "negative_after_retention"
    assert not decision.may_replay_same_key


def test_later_retry_keeps_negative_lookup_non_final_until_its_horizon(
    evidence: LookupEvidence,
) -> None:
    # Attempt 1 at t=0; same-key retry at t=11; lookup at t=12.
    # The first attempt is 12s old, but the retry may still commit at t=16.
    decision = classify_lookup(
        LookupEvidence(
            **{
                **evidence.__dict__,
                "age_lower_bound_seconds": 12,
                "age_upper_bound_seconds": 12,
                "latest_attempt_age_lower_bound_seconds": 1,
                "transmission_attempt_count": 2,
                "max_inflight_commit_delay_seconds": 5,
                "max_replication_lag_seconds": 3,
                "clock_uncertainty_seconds": 1,
                "safety_margin_seconds": 1,
                "minimum_receipt_retention_seconds": 60,
            }
        )
    )
    assert decision.state == "negative_not_final"
    assert decision.finality_horizon_seconds == 10
    assert not decision.may_replay_same_key


def test_missing_latest_attempt_age_fails_closed_for_retries(
    evidence: LookupEvidence,
) -> None:
    decision = classify_lookup(
        LookupEvidence(**{**evidence.__dict__, "transmission_attempt_count": 2})
    )
    assert decision.state == "negative_not_final"
    assert not decision.may_replay_same_key


def test_retry_finality_and_first_attempt_retention_use_separate_origins(
    evidence: LookupEvidence,
) -> None:
    # At t=21, attempt 2 (sent at t=11) has aged 10s and clears H_final=10.
    # The first attempt is still only 21s old, safely inside 60s retention.
    final = classify_lookup(
        LookupEvidence(
            **{
                **evidence.__dict__,
                "age_lower_bound_seconds": 21,
                "age_upper_bound_seconds": 21,
                "latest_attempt_age_lower_bound_seconds": 10,
                "transmission_attempt_count": 2,
                "max_inflight_commit_delay_seconds": 5,
                "max_replication_lag_seconds": 3,
                "clock_uncertainty_seconds": 1,
                "safety_margin_seconds": 1,
                "minimum_receipt_retention_seconds": 60,
            }
        )
    )
    assert final.state == "proven_not_applied"
    assert final.may_replay_same_key

    # At the original first-attempt retention cutoff, finality is not enough.
    expired = classify_lookup(
        LookupEvidence(
            **{
                **evidence.__dict__,
                "age_lower_bound_seconds": 60,
                "age_upper_bound_seconds": 60,
                "latest_attempt_age_lower_bound_seconds": 49,
                "transmission_attempt_count": 2,
                "max_inflight_commit_delay_seconds": 5,
                "max_replication_lag_seconds": 3,
                "clock_uncertainty_seconds": 1,
                "safety_margin_seconds": 1,
                "minimum_receipt_retention_seconds": 60,
            }
        )
    )
    assert expired.state == "negative_after_retention"
    assert not expired.may_replay_same_key


def test_retry_attempt_count_must_be_positive(evidence: LookupEvidence) -> None:
    with pytest.raises(ValueError, match="attempt count must be positive"):
        classify_lookup(
            LookupEvidence(**{**evidence.__dict__, "transmission_attempt_count": 0})
        )

def test_unknown_consistency_never_authorizes_replay(evidence: LookupEvidence) -> None:
    decision = classify_lookup(
        LookupEvidence(**{**evidence.__dict__, "consistency": Consistency.UNKNOWN})
    )
    assert decision.state == "negative_not_authoritative"
    assert not decision.may_replay_same_key

def test_missing_receipt_retention_never_authorizes_replay(
    evidence: LookupEvidence,
) -> None:
    decision = classify_lookup(
        LookupEvidence(
            **{**evidence.__dict__, "minimum_receipt_retention_seconds": None}
        )
    )
    assert decision.state == "receipt_retention_unknown"
    assert not decision.may_replay_same_key

@pytest.mark.parametrize(
    ("result", "expected"),
    [
        ("conflicting_receipt", "receipt_conflict"),
        ("unavailable", "lookup_unavailable"),
    ],
)
def test_non_negative_lookup_outcomes_fail_closed(
    evidence: LookupEvidence,
    result: str,
    expected: str,
) -> None:
    decision = classify_lookup(
        LookupEvidence(**{**evidence.__dict__, "result": result})
    )
    assert decision.state == expected
    assert not decision.may_replay_same_key

def test_exact_receipt_reconciles_even_when_negative_consistency_is_unknown(
    evidence: LookupEvidence,
) -> None:
    decision = classify_lookup(
        LookupEvidence(
            **{
                **evidence.__dict__,
                "result": "exact_receipt",
                "consistency": Consistency.UNKNOWN,
                "minimum_receipt_retention_seconds": None,
            }
        )
    )
    assert decision.state == "receipt_unverified"
    assert not decision.may_replay_same_key
    assert decision.manual_review_required

@pytest.mark.parametrize(
    ("expected_digest", "observed_digest", "expected_state"),
    [
        (None, "a" * 64, "receipt_unverified"),
        ("a" * 64, None, "receipt_unverified"),
        ("a" * 64, "b" * 64, "receipt_payload_mismatch"),
        ("not-a-sha256", "not-a-sha256", "receipt_unverified"),
    ],
)
def test_exact_receipt_rejects_missing_malformed_or_mismatching_digests(
    evidence: LookupEvidence,
    expected_digest: str | None,
    observed_digest: str | None,
    expected_state: str,
) -> None:
    decision = classify_lookup(
        LookupEvidence(
            **{
                **evidence.__dict__,
                "result": "exact_receipt",
                "consistency": Consistency.UNKNOWN,
                "minimum_receipt_retention_seconds": None,
                "expected_envelope_sha256": expected_digest,
                "observed_receipt_sha256": observed_digest,
            }
        )
    )
    assert decision.state == expected_state
    assert not decision.may_replay_same_key
    assert decision.manual_review_required

def test_caller_controlled_matching_digests_do_not_reconcile_receipt(
    evidence: LookupEvidence,
) -> None:
    # An attacker/caller can populate both ordinary dataclass fields with any
    # matching 64-hex value. The probe has no trusted adapter or byte provenance.
    arbitrary_digest = "a" * 64
    decision = classify_lookup(
        LookupEvidence(
            **{
                **evidence.__dict__,
                "result": "exact_receipt",
                "expected_envelope_sha256": arbitrary_digest,
                "observed_receipt_sha256": arbitrary_digest,
            }
        )
    )
    assert decision.state == "receipt_digest_match_unverified"
    assert not decision.may_replay_same_key
    assert decision.manual_review_required

def test_conflicting_receipt_is_not_gated_by_negative_consistency(
    evidence: LookupEvidence,
) -> None:
    decision = classify_lookup(
        LookupEvidence(
            **{
                **evidence.__dict__,
                "result": "conflicting_receipt",
                "consistency": Consistency.UNKNOWN,
            }
        )
    )
    assert decision.state == "receipt_conflict"
    assert not decision.may_replay_same_key
    assert decision.manual_review_required

def test_linearizable_lookup_cannot_claim_replication_lag(
    evidence: LookupEvidence,
) -> None:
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

def test_unauthenticated_lookup_never_authorizes_replay(
    evidence: LookupEvidence,
) -> None:
    decision = classify_lookup(
        LookupEvidence(**{**evidence.__dict__, "authenticated": False})
    )
    assert decision.state == "lookup_unauthenticated"
    assert not decision.may_replay_same_key

@pytest.mark.parametrize(
    ("field", "value", "expected"),
    [
        ("persisted_idempotency_key", None, "lookup_key_unbound"),
        ("queried_idempotency_key", None, "lookup_key_unbound"),
        ("queried_idempotency_key", "idem-other", "lookup_key_mismatch"),
        ("persisted_scope_fingerprint", None, "lookup_scope_unbound"),
        ("lookup_scope_fingerprint", None, "lookup_scope_unbound"),
        ("lookup_scope_fingerprint", "sha256:scope-other", "lookup_scope_mismatch"),
    ],
)
def test_lookup_must_bind_exact_persisted_key_and_scope(
    evidence: LookupEvidence,
    field: str,
    value: str | None,
    expected: str,
) -> None:
    decision = classify_lookup(LookupEvidence(**{**evidence.__dict__, field: value}))
    assert decision.state == expected
    assert not decision.may_replay_same_key
    assert decision.manual_review_required

def test_positive_receipt_still_requires_exact_key_and_scope_binding(
    evidence: LookupEvidence,
) -> None:
    decision = classify_lookup(
        LookupEvidence(
            **{
                **evidence.__dict__,
                "result": "exact_receipt",
                "queried_idempotency_key": "idem-other",
            }
        )
    )
    assert decision.state == "lookup_key_mismatch"
    assert not decision.may_replay_same_key

def test_unknown_consistency_value_fails_closed(evidence: LookupEvidence) -> None:
    decision = classify_lookup(
        LookupEvidence(**{**evidence.__dict__, "consistency": "linearizable"})
    )
    assert decision.state == "negative_not_authoritative"
    assert not decision.may_replay_same_key


@pytest.mark.parametrize(
    ("latest_age", "first_age", "expected"),
    [
        (9, 25, "negative_not_final"),
        (10, 25, "proven_not_applied"),
        (10, 60, "negative_after_retention"),
    ],
)
def test_three_attempts_keep_latest_finality_and_first_retention_origins(
    evidence: LookupEvidence,
    latest_age: int,
    first_age: int,
    expected: str,
) -> None:
    # Attempts at t=0, t=7 and t=15; lookup at t=25.
    # The latest transmission's age controls finality (H_final=10s),
    # while the first transmission's age controls receipt retention (60s).
    decision = classify_lookup(
        LookupEvidence(
            **{
                **evidence.__dict__,
                "age_lower_bound_seconds": first_age,
                "age_upper_bound_seconds": first_age,
                "latest_attempt_age_lower_bound_seconds": latest_age,
                "transmission_attempt_count": 3,
                "max_inflight_commit_delay_seconds": 5,
                "max_replication_lag_seconds": 3,
                "clock_uncertainty_seconds": 1,
                "safety_margin_seconds": 1,
                "minimum_receipt_retention_seconds": 60,
            }
        )
    )
    assert decision.state == expected
    assert decision.may_replay_same_key is (expected == "proven_not_applied")


def test_independent_age_intervals_may_have_ordered_actual_ages(
    evidence: LookupEvidence,
) -> None:
    # First-attempt age is in [10, 20]; the latest-attempt lower bound is 11.
    # These bounds overlap and admit a valid realization (for example, 15s
    # since attempt 1 and 11s since attempt 2). Comparing lower bounds alone
    # would incorrectly reject this evidence even though the finality horizon
    # and first-attempt retention conditions both hold.
    decision = classify_lookup(
        LookupEvidence(
            **{
                **evidence.__dict__,
                "age_lower_bound_seconds": 10,
                "age_upper_bound_seconds": 20,
                "latest_attempt_age_lower_bound_seconds": 11,
                "transmission_attempt_count": 2,
                "max_inflight_commit_delay_seconds": 5,
                "max_replication_lag_seconds": 3,
                "clock_uncertainty_seconds": 1,
                "safety_margin_seconds": 1,
                "minimum_receipt_retention_seconds": 60,
            }
        )
    )
    assert decision.state == "proven_not_applied"
    assert decision.may_replay_same_key
