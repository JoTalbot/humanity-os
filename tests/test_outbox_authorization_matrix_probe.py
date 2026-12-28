from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

MODULE_PATH = Path(__file__).parents[1] / "benchmarks" / "probe_outbox_authorization_matrix.py"
SPEC = importlib.util.spec_from_file_location("outbox_authorization_matrix", MODULE_PATH)
assert SPEC and SPEC.loader
MODULE = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = MODULE
SPEC.loader.exec_module(MODULE)


def test_valid_exact_scope_claim_is_accepted():
    model, scope = MODULE.build_valid_model()
    assert model.claim("attempt-1", 150, scope)
    assert model.claim_count == 1


def test_runtime_scope_mismatches_fail_closed():
    model, scope = MODULE.build_valid_model()
    mismatches = (
        MODULE.Scope(
            "provider-b", scope.api_version, scope.endpoint, scope.account, scope.region, scope.side_effect
        ),
        MODULE.Scope(
            scope.provider, "v2", scope.endpoint, scope.account, scope.region, scope.side_effect
        ),
        MODULE.Scope(
            scope.provider, scope.api_version, scope.endpoint, "merchant-2", scope.region, scope.side_effect
        ),
        MODULE.Scope(
            scope.provider, scope.api_version, scope.endpoint, scope.account, "us-east", scope.side_effect
        ),
        MODULE.Scope(
            scope.provider, scope.api_version, "/refund", scope.account, scope.region, scope.side_effect
        ),
        MODULE.Scope(
            scope.provider, scope.api_version, scope.endpoint, scope.account, scope.region, "refund"
        ),
    )
    for candidate in mismatches:
        assert not model.claim("attempt-1", 150, candidate)
    assert model.claim_count == 0


def test_approval_scope_must_match_evidence_and_runtime_scope():
    model, scope = MODULE.build_valid_model()
    wrong_scope = MODULE.Scope(
        scope.provider, "v2", scope.endpoint, scope.account, scope.region, scope.side_effect
    )
    model.approval = MODULE.Approval(
        "approval-wrong-scope", model.evidence.digest, wrong_scope, 110, 190, 0
    )
    assert not model.claim("attempt-1", 150, scope)
    assert model.claim_count == 0


def test_evidence_and_approval_use_half_open_validity_intervals():
    for now in (99, 100, 109, 110, 189, 190, 199, 200):
        candidate, candidate_scope = MODULE.build_valid_model()
        assert candidate.claim("attempt-1", now, candidate_scope) is (110 <= now < 190)


def test_stale_evidence_digest_and_stale_revocation_sequence_reject_claim():
    model, scope = MODULE.build_valid_model()
    model.approval = MODULE.Approval(
        "approval-stale", "sha256:old", scope, 110, 190, 0
    )
    assert not model.claim("attempt-1", 150, scope)
    model, scope = MODULE.build_valid_model()
    model.revoke()
    assert not model.claim("attempt-1", 150, scope)


def test_repeated_revocation_is_idempotent():
    model, _ = MODULE.build_valid_model()
    model.revoke()
    model.revoke()
    assert model.revocation_seq == 1
    assert not model.capability_active


def test_evidence_refresh_requires_new_matching_approval():
    model, scope = MODULE.build_valid_model()
    model.revoke()
    refreshed = MODULE.Evidence("evidence-2", "sha256:e2", scope, 120, 240)
    model.refresh_evidence(refreshed)
    assert not model.claim("attempt-2", 150, scope)
    model.approve(MODULE.Approval("approval-2", refreshed.digest, scope, 130, 230, 1))
    assert model.claim("attempt-2", 150, scope)


def test_late_outcome_requires_original_attempt_and_exact_claimed_scope():
    model, scope = MODULE.build_valid_model()
    assert model.claim("attempt-1", 150, scope)
    model.revoke()
    wrong_scope = MODULE.Scope(
        scope.provider, scope.api_version, scope.endpoint, "other", scope.region, scope.side_effect
    )
    assert not model.record_late_outcome("attempt-1", wrong_scope, delivered=True)
    assert model.operation is MODULE.Operation.UNKNOWN
    assert not model.record_late_outcome("attempt-2", scope, delivered=True)
    assert model.record_late_outcome("attempt-1", scope, delivered=True)
    assert model.operation is MODULE.Operation.DELIVERED
    assert not model.claim("attempt-2", 150, scope)
