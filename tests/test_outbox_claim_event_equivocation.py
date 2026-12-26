from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

MODULE_PATH = (
    Path(__file__).parents[1]
    / "benchmarks"
    / "probe_outbox_claim_event_equivocation.py"
)
SPEC = importlib.util.spec_from_file_location(
    "outbox_claim_event_equivocation", MODULE_PATH
)
assert SPEC and SPEC.loader
MODULE = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = MODULE
SPEC.loader.exec_module(MODULE)


def test_exact_redelivery_is_idempotent_even_after_revocation() -> None:
    ledger = MODULE.ClaimLedger()
    event = MODULE.sample_envelope()
    assert ledger.claim(event) == "accepted"
    ledger.revoke()
    assert ledger.attempts[event.attempt_id] is MODULE.AttemptState.UNKNOWN
    assert ledger.claim(event) == "idempotent"
    assert ledger.attempts[event.attempt_id] is MODULE.AttemptState.UNKNOWN


def test_same_event_id_with_changed_immutable_fields_is_equivocation() -> None:
    fields = (
        {"attempt_id": "attempt-002"},
        {"operation_id": "operation-002"},
        {"operation_version": 4},
        {"workspace_id": "workspace-002"},
        {"payload_sha256": "c" * 64},
        {"authorization_revision": "approval-rev-8"},
        {"claim_token_digest": "d" * 64},
    )
    for changed in fields:
        ledger = MODULE.ClaimLedger()
        original = MODULE.sample_envelope()
        assert ledger.claim(original) == "accepted"
        assert ledger.claim(MODULE.sample_envelope(**changed)) == "event_equivocation"
        assert ledger.attempts == {original.attempt_id: MODULE.AttemptState.CLAIMED}
        assert len(ledger.accepted_event_fingerprints) == 1


def test_distinct_event_id_cannot_rebind_existing_attempt() -> None:
    ledger = MODULE.ClaimLedger()
    assert ledger.claim(MODULE.sample_envelope()) == "accepted"
    result = ledger.claim(MODULE.sample_envelope(event_id="evt-002"))
    assert result == "attempt_already_bound"
    assert len(ledger.attempts) == 1
    assert len(ledger.accepted_event_fingerprints) == 1


def test_canonical_fingerprint_is_independent_of_mapping_order() -> None:
    event = MODULE.sample_envelope()
    reordered = MODULE.ClaimEnvelope(
        claim_token_digest=event.claim_token_digest,
        workspace_id=event.workspace_id,
        payload_sha256=event.payload_sha256,
        operation_version=event.operation_version,
        operation_id=event.operation_id,
        attempt_id=event.attempt_id,
        event_id=event.event_id,
        authorization_revision=event.authorization_revision,
    )
    assert event.canonical_bytes() == reordered.canonical_bytes()
    assert event.fingerprint() == reordered.fingerprint()


def test_malformed_digest_and_boolean_version_fail_closed() -> None:
    malformed_digest = MODULE.sample_envelope(payload_sha256="not-a-digest")
    boolean_version = MODULE.sample_envelope(operation_version=True)
    for event in (malformed_digest, boolean_version):
        ledger = MODULE.ClaimLedger()
        assert ledger.claim(event) == "malformed"
        assert not ledger.attempts
        assert not ledger.accepted_event_fingerprints


def test_rejected_claim_is_not_promoted_by_duplicate_delivery() -> None:
    ledger = MODULE.ClaimLedger()
    ledger.revoke()
    event = MODULE.sample_envelope()
    assert ledger.claim(event) == "not_authorized"
    assert ledger.claim(event) == "not_authorized"
    assert not ledger.attempts
    assert not ledger.accepted_event_fingerprints


def test_bounded_probe_exercises_all_equivocation_dimensions() -> None:
    result = MODULE.run_probe()
    assert result == {
        "scenarios": 9,
        "equivocation_rejected": 7,
        "exact_redelivery_idempotent": 1,
        "distinct_event_same_attempt_rejected": 1,
    }



def test_malformed_runtime_types_fail_closed_before_hash_or_lookup() -> None:
    malformed_events = (
        MODULE.sample_envelope(event_id=[]),
        MODULE.sample_envelope(attempt_id={}),
        MODULE.sample_envelope(operation_id=None),
        MODULE.sample_envelope(workspace_id=7),
        MODULE.sample_envelope(payload_sha256=[]),
        MODULE.sample_envelope(authorization_revision=False),
        MODULE.sample_envelope(claim_token_digest=None),
    )
    for event in malformed_events:
        ledger = MODULE.ClaimLedger()
        before = (
            dict(ledger.accepted_event_fingerprints),
            dict(ledger.attempt_event_ids),
            dict(ledger.attempt_envelopes),
            dict(ledger.attempts),
        )
        assert ledger.claim(event) == "malformed"
        after = (
            ledger.accepted_event_fingerprints,
            ledger.attempt_event_ids,
            ledger.attempt_envelopes,
            ledger.attempts,
        )
        assert after == before
        assert ledger.rejected_claims == 1


def test_non_envelope_input_fails_closed() -> None:
    ledger = MODULE.ClaimLedger()
    assert ledger.claim(None) == "malformed"  # type: ignore[arg-type]
    assert not ledger.accepted_event_fingerprints
    assert not ledger.attempt_event_ids
    assert not ledger.attempts


def test_lone_surrogate_strings_fail_closed_before_fingerprinting() -> None:
    fields = (
        "event_id",
        "attempt_id",
        "operation_id",
        "workspace_id",
        "payload_sha256",
        "authorization_revision",
        "claim_token_digest",
    )
    for field in fields:
        ledger = MODULE.ClaimLedger()
        event = MODULE.sample_envelope(**{field: "invalid-\ud800"})
        before = (
            dict(ledger.accepted_event_fingerprints),
            dict(ledger.attempt_event_ids),
            dict(ledger.attempt_envelopes),
            dict(ledger.attempts),
        )
        assert ledger.claim(event) == "malformed"
        assert (
            ledger.accepted_event_fingerprints,
            ledger.attempt_event_ids,
            ledger.attempt_envelopes,
            ledger.attempts,
        ) == before
        assert ledger.rejected_claims == 1


def test_operation_version_must_be_a_positive_javascript_safe_integer() -> None:
    maximum = (1 << 53) - 1
    valid = MODULE.sample_envelope(operation_version=maximum)
    assert valid.is_well_formed()

    invalid_values = (0, -1, maximum + 1, True, 1.0, "3", None)
    for value in invalid_values:
        ledger = MODULE.ClaimLedger()
        event = MODULE.sample_envelope(operation_version=value)
        before = (
            dict(ledger.accepted_event_fingerprints),
            dict(ledger.attempt_event_ids),
            dict(ledger.attempt_envelopes),
            dict(ledger.attempts),
        )
        assert ledger.claim(event) == "malformed"
        assert (
            ledger.accepted_event_fingerprints,
            ledger.attempt_event_ids,
            ledger.attempt_envelopes,
            ledger.attempts,
        ) == before
        assert ledger.rejected_claims == 1
