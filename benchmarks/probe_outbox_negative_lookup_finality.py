"""Model when a receiver's negative lookup is final enough to permit retry.

Synthetic, dependency-free policy probe. It never contacts a provider or production store.
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
from enum import StrEnum


class Consistency(StrEnum):
    LINEARIZABLE = "linearizable"
    BOUNDED_STALENESS = "bounded_staleness"
    UNKNOWN = "unknown"


class DigestSource(StrEnum):
    """Trusted adapter provenance labels, not values inferred from receipt payloads."""

    PERSISTED_IMMUTABLE_ENVELOPE = "persisted_immutable_envelope"
    AUTHENTICATED_EXACT_SCOPE_RECEIPT = "authenticated_exact_scope_receipt"


@dataclass(frozen=True)
class LookupEvidence:
    result: str
    authenticated: bool
    scope_matches: bool
    consistency: Consistency
    age_lower_bound_seconds: int
    age_upper_bound_seconds: int
    max_inflight_commit_delay_seconds: int
    max_replication_lag_seconds: int
    clock_uncertainty_seconds: int
    safety_margin_seconds: int
    minimum_receipt_retention_seconds: int | None
    expected_envelope_sha256: str | None = None
    observed_receipt_sha256: str | None = None
    expected_envelope_digest_source: DigestSource | None = None
    observed_receipt_digest_source: DigestSource | None = None


@dataclass(frozen=True)
class Decision:
    state: str
    may_replay_same_key: bool
    manual_review_required: bool
    finality_horizon_seconds: int | None


def _require_duration(name: str, value: int) -> None:
    if not isinstance(value, int) or isinstance(value, bool):
        raise TypeError(f"{name} must be an integer")
    if value < 0:
        raise ValueError(f"{name} cannot be negative")


def classify_lookup(evidence: LookupEvidence) -> Decision:
    """Fail closed unless a negative lookup is authoritative, final, and unexpired."""
    durations = {
        "age_lower_bound_seconds": evidence.age_lower_bound_seconds,
        "age_upper_bound_seconds": evidence.age_upper_bound_seconds,
        "max_inflight_commit_delay_seconds": evidence.max_inflight_commit_delay_seconds,
        "max_replication_lag_seconds": evidence.max_replication_lag_seconds,
        "clock_uncertainty_seconds": evidence.clock_uncertainty_seconds,
        "safety_margin_seconds": evidence.safety_margin_seconds,
    }
    for name, value in durations.items():
        _require_duration(name, value)

    if evidence.age_upper_bound_seconds < evidence.age_lower_bound_seconds:
        raise ValueError("age interval must satisfy 0 <= lower <= upper")

    if evidence.minimum_receipt_retention_seconds is not None:
        _require_duration(
            "minimum_receipt_retention_seconds",
            evidence.minimum_receipt_retention_seconds,
        )
        if evidence.minimum_receipt_retention_seconds == 0:
            raise ValueError("minimum receipt retention must be positive")

    if not isinstance(evidence.authenticated, bool) or not isinstance(evidence.scope_matches, bool):
        raise TypeError("authentication and scope evidence must be booleans")
    if not evidence.authenticated:
        return Decision("lookup_unauthenticated", False, True, None)
    if not evidence.scope_matches:
        return Decision("lookup_scope_mismatch", False, True, None)

    # Positive receipt evidence is independent of the consistency guarantees
    # needed to interpret a negative lookup. Authenticate and scope-check first,
    # then reconcile a positive result before inspecting negative consistency.
    if evidence.result == "exact_receipt":
        expected = evidence.expected_envelope_sha256
        observed = evidence.observed_receipt_sha256
        if expected is None or observed is None:
            return Decision("receipt_digest_missing", False, True, None)
        if (
            evidence.expected_envelope_digest_source
            is not DigestSource.PERSISTED_IMMUTABLE_ENVELOPE
            or evidence.observed_receipt_digest_source
            is not DigestSource.AUTHENTICATED_EXACT_SCOPE_RECEIPT
        ):
            return Decision("receipt_digest_untrusted", False, True, None)
        if (
            not isinstance(expected, str)
            or not isinstance(observed, str)
            or len(expected) != 64
            or len(observed) != 64
            or any(char not in "0123456789abcdefABCDEF" for char in expected + observed)
        ):
            raise ValueError("receipt digests must be 64-character SHA-256 hex strings")
        if expected.lower() != observed.lower():
            return Decision("receipt_conflict", False, True, None)
        return Decision("delivered_reconciled", False, False, None)
    if evidence.result == "conflicting_receipt":
        return Decision("receipt_conflict", False, True, None)
    if evidence.result == "unavailable":
        return Decision("lookup_unavailable", False, True, None)
    if evidence.result != "not_found":
        raise ValueError(
            "result must be exact_receipt, conflicting_receipt, not_found, or unavailable"
        )

    if not isinstance(evidence.consistency, Consistency):
        return Decision("negative_not_authoritative", False, True, None)
    if evidence.consistency is Consistency.UNKNOWN:
        return Decision("negative_not_authoritative", False, True, None)
    if (
        evidence.consistency is Consistency.LINEARIZABLE
        and evidence.max_replication_lag_seconds != 0
    ):
        raise ValueError("linearizable lookup cannot declare replication lag")

    if evidence.minimum_receipt_retention_seconds is None:
        return Decision("receipt_retention_unknown", False, True, None)

    finality_horizon = (
        evidence.max_inflight_commit_delay_seconds
        + evidence.max_replication_lag_seconds
        + evidence.clock_uncertainty_seconds
        + evidence.safety_margin_seconds
    )
    if evidence.age_lower_bound_seconds < finality_horizon:
        return Decision("negative_not_final", False, True, finality_horizon)

    if (
        evidence.age_upper_bound_seconds
        >= evidence.minimum_receipt_retention_seconds
    ):
        return Decision("negative_after_retention", False, True, finality_horizon)

    return Decision("proven_not_applied", True, False, finality_horizon)


def run_scenarios() -> None:
    base = LookupEvidence(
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
    assert classify_lookup(base).state == "proven_not_applied"
    assert classify_lookup(base).may_replay_same_key

    assert classify_lookup(
        LookupEvidence(**{
            **base.__dict__,
            "age_lower_bound_seconds": 16,
            "age_upper_bound_seconds": 25,
        })
    ).state == "negative_not_final"
    assert classify_lookup(
        LookupEvidence(**{
            **base.__dict__,
            "age_lower_bound_seconds": 20,
            "age_upper_bound_seconds": 100,
        })
    ).state == "negative_after_retention"
    assert classify_lookup(
        LookupEvidence(**{
            **base.__dict__,
            "consistency": Consistency.UNKNOWN,
        })
    ).state == "negative_not_authoritative"
    assert classify_lookup(
        LookupEvidence(**{
            **base.__dict__,
            "minimum_receipt_retention_seconds": None,
        })
    ).state == "receipt_retention_unknown"
    assert classify_lookup(
        LookupEvidence(**{
            **base.__dict__,
            "result": "exact_receipt",
            "expected_envelope_sha256": "a" * 64,
            "observed_receipt_sha256": "a" * 64,
            "expected_envelope_digest_source": (
                DigestSource.PERSISTED_IMMUTABLE_ENVELOPE
            ),
            "observed_receipt_digest_source": (
                DigestSource.AUTHENTICATED_EXACT_SCOPE_RECEIPT
            ),
        })
    ).state == "delivered_reconciled"
    assert not classify_lookup(
        LookupEvidence(**{
            **base.__dict__,
            "result": "conflicting_receipt",
        })
    ).may_replay_same_key
    assert not classify_lookup(
        LookupEvidence(**{
            **base.__dict__,
            "result": "unavailable",
        })
    ).may_replay_same_key


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    run_scenarios()
    print("PASS: negative lookup finality, retention and fail-closed scenarios")


if __name__ == "__main__":
    main()
