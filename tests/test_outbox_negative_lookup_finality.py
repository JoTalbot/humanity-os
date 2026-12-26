"""Regression tests for the synthetic receiver negative-lookup finality probe."""
from __future__ import annotations

import hashlib
import hmac
import importlib.util
import json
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
LookupEvidence = probe.LookupEvidence
ReceiptAttestation = probe.ReceiptAttestation
ReceiptAttestationVerifier = probe.ReceiptAttestationVerifier
classify_lookup = probe.classify_lookup

_ATTESTATION_KEY = b"synthetic-test-key-material-32-bytes!!"


def signed_attestation(
    *,
    key: str = "idem-001",
    scope: str = "sha256:scope-a",
    envelope_digest: str = "a" * 64,
    receipt_digest: str = "a" * 64,
    receipt_id: str = "receipt-001",
) -> ReceiptAttestation:
    unsigned = ReceiptAttestation(
        idempotency_key=key,
        scope_fingerprint=scope,
        envelope_sha256=envelope_digest,
        receipt_sha256=receipt_digest,
        receipt_id=receipt_id,
        signature="0" * 64,
    )
    signature = hmac.new(
        _ATTESTATION_KEY, probe._attestation_message(unsigned), hashlib.sha256
    ).hexdigest()
    return ReceiptAttestation(**{**unsigned.__dict__, "signature": signature})


@pytest.fixture
def verifier() -> ReceiptAttestationVerifier:
    return ReceiptAttestationVerifier(_ATTESTATION_KEY)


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
        persisted_idempotency_key="idem-001",
        lookup_idempotency_key="idem-001",
        persisted_scope_fingerprint="sha256:scope-a",
        lookup_scope_fingerprint="sha256:scope-a",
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
    [("conflicting_receipt", "receipt_conflict"), ("unavailable", "lookup_unavailable")],
)
def test_non_negative_lookup_outcomes_fail_closed(
    evidence: LookupEvidence, result: str, expected: str
) -> None:
    decision = classify_lookup(LookupEvidence(**{**evidence.__dict__, "result": result}))
    assert decision.state == expected
    assert not decision.may_replay_same_key


def test_signed_exact_receipt_reconciles_without_negative_lookup_metadata(
    evidence: LookupEvidence, verifier: ReceiptAttestationVerifier
) -> None:
    decision = classify_lookup(
        LookupEvidence(
            **{
                **evidence.__dict__,
                "result": "exact_receipt",
                "consistency": Consistency.UNKNOWN,
                "minimum_receipt_retention_seconds": None,
                "receipt_attestation": signed_attestation(),
            }
        ),
        receipt_verifier=verifier,
    )
    assert decision.state == "delivered_reconciled"
    assert not decision.may_replay_same_key
    assert not decision.manual_review_required


def test_caller_cannot_forge_matching_digests_without_adapter_signature(
    evidence: LookupEvidence, verifier: ReceiptAttestationVerifier
) -> None:
    forged = ReceiptAttestation(
        idempotency_key="idem-001",
        scope_fingerprint="sha256:scope-a",
        envelope_sha256="a" * 64,
        receipt_sha256="a" * 64,
        receipt_id="invented-receipt",
        signature="0" * 64,
    )
    decision = classify_lookup(
        LookupEvidence(**{**evidence.__dict__, "result": "exact_receipt",
                          "receipt_attestation": forged}),
        receipt_verifier=verifier,
    )
    assert decision.state == "receipt_unverified"
    assert decision.manual_review_required


@pytest.mark.parametrize(
    "attestation",
    [
        signed_attestation(key="different-key"),
        signed_attestation(scope="sha256:other-scope"),
        signed_attestation(envelope_digest="b" * 64, receipt_digest="b" * 64),
        signed_attestation(receipt_digest="b" * 64),
        signed_attestation(receipt_id=""),
    ],
)
def test_attestation_must_bind_key_scope_and_both_payload_digests(
    evidence: LookupEvidence,
    verifier: ReceiptAttestationVerifier,
    attestation: ReceiptAttestation,
) -> None:
    decision = classify_lookup(
        LookupEvidence(**{**evidence.__dict__, "result": "exact_receipt",
                          "receipt_attestation": attestation}),
        receipt_verifier=verifier,
    )
    if attestation.envelope_sha256 != attestation.receipt_sha256:
        assert decision.state == "receipt_payload_mismatch"
    elif attestation.idempotency_key != "idem-001" or attestation.scope_fingerprint != "sha256:scope-a" or not attestation.receipt_id:
        assert decision.state == "receipt_unverified"
    else:
        assert decision.state == "delivered_reconciled"


def test_missing_or_malformed_attestation_or_verifier_fails_closed(
    evidence: LookupEvidence, verifier: ReceiptAttestationVerifier
) -> None:
    exact = LookupEvidence(**{**evidence.__dict__, "result": "exact_receipt"})
    assert classify_lookup(exact).state == "receipt_unverified"
    signed = LookupEvidence(
        **{**exact.__dict__, "receipt_attestation": signed_attestation()}
    )
    assert classify_lookup(signed).state == "receipt_unverified"
    malformed = LookupEvidence(**{**exact.__dict__, "receipt_attestation": {"signature": "x"}})
    assert classify_lookup(malformed, receipt_verifier=verifier).state == "receipt_unverified"
    assert classify_lookup(
        LookupEvidence(**{**exact.__dict__, "receipt_attestation": signed_attestation()}),
        receipt_verifier=object(),
    ).state == "receipt_unverified"


def test_wrong_lookup_identity_fails_closed_even_with_valid_attestation(
    evidence: LookupEvidence, verifier: ReceiptAttestationVerifier
) -> None:
    decision = classify_lookup(
        LookupEvidence(
            **{
                **evidence.__dict__,
                "result": "exact_receipt",
                "lookup_idempotency_key": "other-key",
                "receipt_attestation": signed_attestation(),
            }
        ),
        receipt_verifier=verifier,
    )
    assert decision.state == "receipt_unverified"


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
    evidence: LookupEvidence, field: str, value: object, error: type[Exception]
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


def test_verifier_rejects_short_secret() -> None:
    with pytest.raises(ValueError, match="at least 32 bytes"):
        ReceiptAttestationVerifier(b"short")
