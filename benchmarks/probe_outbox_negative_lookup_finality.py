"""Model when a receiver's negative lookup is final enough to permit retry.

Synthetic, dependency-free policy probe. It never contacts a provider or production store.
"""
from __future__ import annotations

import argparse
import re
from dataclasses import dataclass
from enum import StrEnum


_SHA256_RE = re.compile(r"[0-9a-f]{64}")


class Consistency(StrEnum):
    LINEARIZABLE = "linearizable"
    BOUNDED_STALENESS = "bounded_staleness"
    UNKNOWN = "unknown"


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
    expected_envelope_digest: str | None = None
    observed_receipt_digest: str | None = None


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


def _valid_sha256_digest(value: object) -> bool:
    """Accept only the lowercase 64-hex representation used by this probe."""
    return isinstance(value, str) and _SHA256_RE.fullmatch(value) is not None


def classify_lookup(evidence: LookupEvidence) -> Decision:
    """Fail closed unless lookup evidence is authenticated and payload-bound."""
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
    # needed to interpret a negative lookup. Authenticate and scope-check first.
    if evidence.result == "exact_receipt":
        expected = evidence.expected_envelope_digest
        observed = evidence.observed_receipt_digest
        if not _valid_sha256_digest(expected) or not _valid_sha256_digest(observed):
            return Decision("receipt_digest_unverified", False, True, None)
        if expected != observed:
            return Decision("receipt_digest_mismatch", False, True, None)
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

    if evidence.age_upper_bound_seconds >= evidence.minimum_receipt_retention_seconds:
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

    digest = "a" * 64
    exact = LookupEvidence(
        **{
            **base.__dict__,
            "result": "exact_receipt",
            "expected_envelope_digest": digest,
            "observed_receipt_digest": digest,
        }
    )
    assert classify_lookup(exact).state == "delivered_reconciled"
    assert not classify_lookup(exact).may_replay_same_key
    assert classify_lookup(
        LookupEvidence(**{
            **exact.__dict__,
            "observed_receipt_digest": "b" * 64,
        })
    ).state == "receipt_digest_mismatch"
    assert classify_lookup(
        LookupEvidence(**{
            **exact.__dict__,
            "observed_receipt_digest": None,
        })
    ).state == "receipt_digest_unverified"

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
    print("PASS: negative lookup finality, retention and receipt digest scenarios")


if __name__ == "__main__":
    main()
