"""Model when a receiver's negative lookup is final enough to permit retry.

Synthetic, dependency-free policy probe. It never contacts a provider or production store.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from enum import StrEnum

"""Model when a receiver's negative lookup is final enough to permit retry.

Synthetic, dependency-free policy probe. It never contacts a provider or
production store.
"""

class Consistency(StrEnum):
    LINEARIZABLE = "linearizable"
    BOUNDED_STALENESS = "bounded_staleness"
    UNKNOWN = "unknown"

@dataclass(frozen=True)
class LookupEvidence:
    result: str
    authenticated: bool
    persisted_idempotency_key: str | None
    queried_idempotency_key: str | None
    persisted_scope_fingerprint: str | None
    lookup_scope_fingerprint: str | None
    consistency: Consistency
    age_lower_bound_seconds: int
    age_upper_bound_seconds: int
    max_inflight_commit_delay_seconds: int
    max_replication_lag_seconds: int
    clock_uncertainty_seconds: int
    safety_margin_seconds: int
    minimum_receipt_retention_seconds: int | None
    # Age bounds are anchored to the earliest possible first transmission.
    # Retries must additionally provide the youngest possible age of the latest attempt.
    latest_attempt_age_lower_bound_seconds: int | None = None
    transmission_attempt_count: int = 1
    expected_envelope_sha256: str | None = None
    observed_receipt_sha256: str | None = None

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
        "transmission_attempt_count": evidence.transmission_attempt_count,
    }
    if evidence.latest_attempt_age_lower_bound_seconds is not None:
        durations["latest_attempt_age_lower_bound_seconds"] = (
            evidence.latest_attempt_age_lower_bound_seconds
        )
    for name, value in durations.items():
        _require_duration(name, value)

    if evidence.age_upper_bound_seconds < evidence.age_lower_bound_seconds:
        raise ValueError("age interval must satisfy 0 <= lower <= upper")
    if evidence.transmission_attempt_count < 1:
        raise ValueError("transmission attempt count must be positive")
    # The two lower bounds are independently conservative estimates. The
    # latest-attempt lower bound may exceed the first-attempt lower bound when
    # their uncertainty intervals differ; only the underlying (unknown) actual
    # ages must be ordered. Do not compare these lower bounds to each other.

    if evidence.minimum_receipt_retention_seconds is not None:
        _require_duration(
            "minimum_receipt_retention_seconds",
            evidence.minimum_receipt_retention_seconds,
        )
        if evidence.minimum_receipt_retention_seconds == 0:
            raise ValueError("minimum receipt retention must be positive")

    if not isinstance(evidence.authenticated, bool):
        raise TypeError("authentication evidence must be a boolean")
    if not evidence.authenticated:
        return Decision("lookup_unauthenticated", False, True, None)

    # Bind the lookup to the persisted operation using explicit identity evidence.
    key_values = (evidence.persisted_idempotency_key, evidence.queried_idempotency_key)
    if any(not isinstance(value, str) or not value for value in key_values):
        return Decision("lookup_key_unbound", False, True, None)
    if evidence.persisted_idempotency_key != evidence.queried_idempotency_key:
        return Decision("lookup_key_mismatch", False, True, None)

    scope_values = (evidence.persisted_scope_fingerprint, evidence.lookup_scope_fingerprint)
    if any(not isinstance(value, str) or not value for value in scope_values):
        return Decision("lookup_scope_unbound", False, True, None)
    if evidence.persisted_scope_fingerprint != evidence.lookup_scope_fingerprint:
        return Decision("lookup_scope_mismatch", False, True, None)

    # Positive receipt evidence is independent of the consistency guarantees
    # needed to interpret a negative lookup. Authenticate and scope-check first,
    # then reconcile a positive result before inspecting negative consistency.
    if evidence.result == "exact_receipt":
        # LookupEvidence is caller-constructed: these strings have no trusted
        # provenance binding them to persisted bytes or an authenticated receipt.
        # Equality is only an assertion, never sufficient reconciliation proof.
        expected = evidence.expected_envelope_sha256
        observed = evidence.observed_receipt_sha256
        valid_digests = all(
            isinstance(value, str)
            and len(value) == 64
            and all(char in "0123456789abcdef" for char in value)
            for value in (expected, observed)
        )
        if not valid_digests:
            return Decision("receipt_unverified", False, True, None)
        if expected != observed:
            return Decision("receipt_payload_mismatch", False, True, None)
        return Decision("receipt_digest_match_unverified", False, True, None)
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
    # A multi-attempt operation is final only when the youngest possible age
    # of its latest transmission clears the commit + visibility horizon. The
    # legacy age_lower_bound remains the first-attempt bound for retention and
    # single-attempt callers; it is not sufficient evidence for retries.
    if evidence.transmission_attempt_count > 1 and (
        evidence.latest_attempt_age_lower_bound_seconds is None
    ):
        return Decision("negative_not_final", False, True, finality_horizon)
    finality_age_lower_bound = (
        evidence.latest_attempt_age_lower_bound_seconds
        if evidence.latest_attempt_age_lower_bound_seconds is not None
        else evidence.age_lower_bound_seconds
    )
    if finality_age_lower_bound < finality_horizon:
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
        })
    ).state == "receipt_digest_match_unverified"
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

    # First attempt is old enough, but the same-key retry is still in flight.
    retry_in_flight = LookupEvidence(
        **{
            **base.__dict__,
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
    assert classify_lookup(retry_in_flight).state == "negative_not_final"
    assert not classify_lookup(retry_in_flight).may_replay_same_key

def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    run_scenarios()
    print("PASS: negative lookup finality, retention and fail-closed scenarios")

if __name__ == "__main__":
    main()
