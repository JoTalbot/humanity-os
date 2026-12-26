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
_SPEC = importlib.util.spec_from_file_location("outbox_negative_lookup_finality_probe", _PATH)
assert _SPEC is not None and _SPEC.loader is not None
probe = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = probe
_SPEC.loader.exec_module(probe)

Consistency = probe.Consistency
DigestSource = probe.DigestSource
LookupEvidence = probe.LookupEvidence
classify_lookup = probe.classify_lookup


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
        expected_envelope_sha256="a" * 64,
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
    decision = classify_lookup(LookupEvidence(**{**evidence.__dict__, "result": result}))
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
                "expected_envelope_digest_source": (
                    DigestSource.PERSISTED_IMMUTABLE_ENVELOPE
                ),
                "observed_receipt_digest_source": (
                    DigestSource.AUTHENTICATED_EXACT_SCOPE_RECEIPT
                ),
                "consistency": Consistency.UNKNOWN,
                "observed_receipt_sha256": "a" * 64,
                "minimum_receipt_retention_seconds": None,
            }
        )
    )
    assert decision.state == "delivered_reconciled"
    assert not decision.may_replay_same_key
    assert not decision.manual_review_required



def test_exact_receipt_requires_matching_immutable_envelope_digest(
    evidence: LookupEvidence,
) -> None:
    decision = classify_lookup(
        LookupEvidence(
            **{
                **evidence.__dict__,
                "result": "exact_receipt",
                "expected_envelope_digest_source": (
                    DigestSource.PERSISTED_IMMUTABLE_ENVELOPE
                ),
                "observed_receipt_digest_source": (
                    DigestSource.AUTHENTICATED_EXACT_SCOPE_RECEIPT
                ),
                "observed_receipt_sha256": "a" * 64,
            }
        )
    )
    assert decision.state == "delivered_reconciled"
    assert not decision.may_replay_same_key
    assert not decision.manual_review_required


def test_exact_receipt_rejects_untrusted_digest_provenance(
    evidence: LookupEvidence,
) -> None:
    decision = classify_lookup(
        LookupEvidence(
            **{
                **evidence.__dict__,
                "result": "exact_receipt",
                "observed_receipt_sha256": "a" * 64,
                "expected_envelope_digest_source": (
                    DigestSource.PERSISTED_IMMUTABLE_ENVELOPE
                ),
                # The receipt digest is not marked as coming from the trusted,
                # authenticated exact-scope receipt adapter.
                "observed_receipt_digest_source": None,
            }
        )
    )
    assert decision.state == "receipt_digest_untrusted"
    assert not decision.may_replay_same_key
    assert decision.manual_review_required


def test_exact_receipt_missing_expected_envelope_digest_requires_review(
    evidence: LookupEvidence,
) -> None:
    decision = classify_lookup(
        LookupEvidence(
            **{
                **evidence.__dict__,
                "result": "exact_receipt",
                "expected_envelope_sha256": None,
                "observed_receipt_sha256": "a" * 64,
            }
        )
    )
    assert decision.state == "receipt_digest_missing"
    assert not decision.may_replay_same_key
    assert decision.manual_review_required


@pytest.mark.parametrize(
    ("observed", "expected_state"),
    [
        ("b" * 64, "receipt_conflict"),
        (None, "receipt_digest_missing"),
    ],
)
def test_exact_receipt_digest_mismatch_or_absence_never_reconciles(
    evidence: LookupEvidence,
    observed: str | None,
    expected_state: str,
) -> None:
    decision = classify_lookup(
        LookupEvidence(
            **{
                **evidence.__dict__,
                "result": "exact_receipt",
                "expected_envelope_digest_source": (
                    DigestSource.PERSISTED_IMMUTABLE_ENVELOPE
                ),
                "observed_receipt_digest_source": (
                    DigestSource.AUTHENTICATED_EXACT_SCOPE_RECEIPT
                ),
                "observed_receipt_sha256": observed,
            }
        )
    )
    assert decision.state == expected_state
    assert not decision.may_replay_same_key
    assert decision.manual_review_required


def test_exact_receipt_rejects_malformed_digest(evidence: LookupEvidence) -> None:
    with pytest.raises(ValueError, match="64-character SHA-256"):
        classify_lookup(
            LookupEvidence(
                **{
                    **evidence.__dict__,
                    "result": "exact_receipt",
                "expected_envelope_digest_source": (
                    DigestSource.PERSISTED_IMMUTABLE_ENVELOPE
                ),
                "observed_receipt_digest_source": (
                    DigestSource.AUTHENTICATED_EXACT_SCOPE_RECEIPT
                ),
                    "observed_receipt_sha256": "not-a-digest",
                }
            )
        )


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
