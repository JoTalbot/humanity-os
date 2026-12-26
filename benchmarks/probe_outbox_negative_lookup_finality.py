"""Model when a receiver's negative lookup is final enough to permit retry.

Synthetic, dependency-free policy probe. It never contacts a provider or production store.
"""
from __future__ import annotations

import argparse
import hashlib
import hmac
import json
from dataclasses import dataclass
from enum import StrEnum


class Consistency(StrEnum):
    LINEARIZABLE = "linearizable"
    BOUNDED_STALENESS = "bounded_staleness"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class ReceiptAttestation:
    """Signed claim emitted only by the trusted receipt adapter boundary."""

    idempotency_key: str
    scope_fingerprint: str
    envelope_sha256: str
    receipt_sha256: str
    receipt_id: str
    signature: str


def _attestation_message(attestation: ReceiptAttestation) -> bytes:
    fields = (
        attestation.idempotency_key,
        attestation.scope_fingerprint,
        attestation.envelope_sha256,
        attestation.receipt_sha256,
        attestation.receipt_id,
    )
    return json.dumps(fields, ensure_ascii=True, separators=(",", ":")).encode("ascii")


class ReceiptAttestationVerifier:
    """Verifies adapter attestations; its key must remain inside trusted runtime wiring."""

    def __init__(self, key: bytes) -> None:
        if not isinstance(key, bytes) or len(key) < 32:
            raise ValueError("attestation key must contain at least 32 bytes")
        self._key = key

    def verify(self, attestation: ReceiptAttestation) -> bool:
        if not isinstance(attestation, ReceiptAttestation):
            return False
        values = (
            attestation.idempotency_key,
            attestation.scope_fingerprint,
            attestation.receipt_id,
        )
        if any(not isinstance(value, str) or not value for value in values):
            return False
        digests = (attestation.envelope_sha256, attestation.receipt_sha256)
        if any(
            not isinstance(value, str)
            or len(value) != 64
            or any(char not in "0123456789abcdef" for char in value)
            for value in digests
        ):
            return False
        if (
            not isinstance(attestation.signature, str)
            or len(attestation.signature) != 64
            or any(char not in "0123456789abcdef" for char in attestation.signature)
        ):
            return False
        expected = hmac.new(self._key, _attestation_message(attestation), hashlib.sha256).hexdigest()
        return hmac.compare_digest(expected, attestation.signature)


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
    persisted_idempotency_key: str | None = None
    lookup_idempotency_key: str | None = None
    persisted_scope_fingerprint: str | None = None
    lookup_scope_fingerprint: str | None = None
    receipt_attestation: ReceiptAttestation | None = None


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


def classify_lookup(
    evidence: LookupEvidence,
    *,
    receipt_verifier: ReceiptAttestationVerifier | None = None,
) -> Decision:
    """Fail closed unless evidence is authoritative, final, and unexpired."""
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

    # Positive receipts need a signed adapter attestation. Caller-supplied
    # digest equality is not provenance and must never authorize reconciliation.
    if evidence.result == "exact_receipt":
        identity = (
            evidence.persisted_idempotency_key,
            evidence.lookup_idempotency_key,
            evidence.persisted_scope_fingerprint,
            evidence.lookup_scope_fingerprint,
        )
        if any(not isinstance(value, str) or not value for value in identity):
            return Decision("receipt_unverified", False, True, None)
        if (
            evidence.persisted_idempotency_key != evidence.lookup_idempotency_key
            or evidence.persisted_scope_fingerprint != evidence.lookup_scope_fingerprint
        ):
            return Decision("receipt_unverified", False, True, None)
        attestation = evidence.receipt_attestation
        if (
            not isinstance(attestation, ReceiptAttestation)
            or not isinstance(receipt_verifier, ReceiptAttestationVerifier)
        ):
            return Decision("receipt_unverified", False, True, None)
        if (
            attestation.idempotency_key != evidence.persisted_idempotency_key
            or attestation.scope_fingerprint != evidence.persisted_scope_fingerprint
            or not receipt_verifier.verify(attestation)
        ):
            return Decision("receipt_unverified", False, True, None)
        if attestation.envelope_sha256 != attestation.receipt_sha256:
            return Decision("receipt_payload_mismatch", False, True, None)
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
        LookupEvidence(**{**base.__dict__, "age_lower_bound_seconds": 16})
    ).state == "negative_not_final"
    assert classify_lookup(
        LookupEvidence(**{**base.__dict__, "age_upper_bound_seconds": 100})
    ).state == "negative_after_retention"
    assert classify_lookup(
        LookupEvidence(**{**base.__dict__, "consistency": Consistency.UNKNOWN})
    ).state == "negative_not_authoritative"
    assert classify_lookup(
        LookupEvidence(**{**base.__dict__, "minimum_receipt_retention_seconds": None})
    ).state == "receipt_retention_unknown"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    run_scenarios()
    print("PASS: negative lookup finality, retention and fail-closed scenarios")


if __name__ == "__main__":
    main()
