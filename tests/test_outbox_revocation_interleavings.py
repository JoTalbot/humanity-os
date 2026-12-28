"""Regressions for the finite-order Outbox revocation probe."""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

_PATH = (
    Path(__file__).resolve().parents[1]
    / "benchmarks"
    / "probe_outbox_revocation_interleavings.py"
)
_SPEC = importlib.util.spec_from_file_location("outbox_revocation_interleavings", _PATH)
assert _SPEC is not None and _SPEC.loader is not None
probe = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = probe
_SPEC.loader.exec_module(probe)


def test_all_serialized_event_orders_preserve_safety_invariants() -> None:
    result = probe.run_probe()
    assert result["schedules"] == 40320
    assert result["distinct_final_states"] >= 2
    assert result["schedules_with_accepted_outcome"] > 0
    assert result["rejected_outcome_events"] > 0
    assert result["schedules_with_expired_evidence_after_claim"] > 0


def test_revocation_before_claim_prevents_claim() -> None:
    state = probe.State()
    probe.apply(state, "revoke")
    probe.apply(state, "claim")
    probe.apply(state, "claim_retry")
    assert state.state == "pending"
    assert state.claim_count == 0
    assert state.capability_active is False


def test_evidence_expiry_before_claim_prevents_claim_without_revoking_capability() -> None:
    state = probe.State()
    probe.apply(state, "expire")
    probe.apply(state, "claim")
    probe.apply(state, "claim_retry")
    assert state.state == "pending"
    assert state.claim_count == 0
    assert state.evidence_valid is False
    assert state.capability_active is True


def test_evidence_expiry_after_claim_does_not_revoke_inflight_attempt() -> None:
    state = probe.State()
    for event in ("claim", "expire"):
        probe.apply(state, event)
        probe.check_invariants(state)
    assert state.state == "claimed"
    assert state.capability_active is True
    assert state.evidence_valid is False

    probe.apply(state, "late_success")
    probe.check_invariants(state)
    assert state.state == "delivered"
    assert state.accepted_outcomes == {"delivered"}
    assert state.claim_count == 1


def test_late_outcome_after_revocation_reconciles_original_attempt_only() -> None:
    state = probe.State()
    for event in ("claim", "revoke", "late_success", "duplicate_success"):
        probe.apply(state, event)
        probe.check_invariants(state)
    assert state.state == "delivered"
    assert state.claim_count == 1
    assert state.accepted_outcomes == {"delivered"}
    assert "duplicate_outcome_noop" in state.audit
    assert state.rejected_outcomes == 0


def test_wrong_attempt_and_conflicting_outcome_are_rejected() -> None:
    state = probe.State()
    for event in (
        "claim",
        "revoke",
        "wrong_attempt_success",
        "late_success",
        "late_failure",
    ):
        probe.apply(state, event)
        probe.check_invariants(state)
    assert state.state == "delivered"
    assert state.accepted_outcomes == {"delivered"}
    assert state.rejected_outcomes == 2
