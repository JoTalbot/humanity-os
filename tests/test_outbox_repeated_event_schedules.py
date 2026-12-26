from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

MODULE_PATH = (
    Path(__file__).parents[1]
    / "benchmarks"
    / "probe_outbox_repeated_event_schedules.py"
)
SPEC = importlib.util.spec_from_file_location(
    "outbox_repeated_event_schedules", MODULE_PATH
)
assert SPEC and SPEC.loader
MODULE = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = MODULE
SPEC.loader.exec_module(MODULE)


def test_multiset_enumerator_counts_duplicate_events_once() -> None:
    events = ("claim", "claim", "revoke", "expire")
    schedules = list(MODULE.unique_schedules(events))
    assert len(schedules) == 12
    assert len(set(schedules)) == 12
    assert MODULE.expected_schedule_count(events) == 12


def test_duplicate_claim_and_duplicate_receipt_are_idempotent() -> None:
    model = MODULE.Model()
    model.apply("claim_1")
    model.apply("claim_1")
    model.apply("success_1")
    model.apply("success_1")
    assert model.attempts[1] is MODULE.AttemptState.DELIVERED
    assert model.idempotent_events["claim_1"] == 1
    assert model.idempotent_events["delivered_1"] == 1
    assert model.rejected_events["claim_1"] == 0


def test_duplicate_retry_claim_is_idempotent_without_changing_attempt_state() -> None:
    model = MODULE.Model()
    model.apply("claim_1")
    model.apply("failure_1")
    model.apply("claim_2")
    model.apply("claim_2")
    assert model.attempts[2] is MODULE.AttemptState.CLAIMED
    assert model.idempotent_events["claim_2"] == 1
    assert model.rejected_events["claim_2"] == 0


def test_repeated_claim_after_initial_rejection_is_not_idempotent() -> None:
    model = MODULE.Model()
    model.apply("revoke")
    model.apply("claim_1")
    model.apply("claim_1")
    assert 1 not in model.attempts
    assert model.idempotent_events["claim_1"] == 0
    assert model.rejected_events["claim_1"] == 2


def test_retry_requires_definitive_failure_and_fresh_authorization() -> None:
    model = MODULE.Model()
    model.apply("claim_1")
    model.apply("failure_1")
    model.apply("claim_2")
    assert model.attempts[2] is MODULE.AttemptState.CLAIMED

    expired = MODULE.Model()
    expired.apply("claim_1")
    expired.apply("failure_1")
    expired.apply("expire")
    expired.apply("claim_2")
    assert 2 not in expired.attempts


def test_revoke_and_expiry_have_distinct_effects_on_inflight_attempt() -> None:
    revoked = MODULE.Model()
    revoked.apply("claim_1")
    revoked.apply("revoke")
    assert revoked.attempts[1] is MODULE.AttemptState.UNKNOWN
    revoked.apply("success_1")
    assert revoked.attempts[1] is MODULE.AttemptState.DELIVERED
    revoked.apply("claim_2")
    assert 2 not in revoked.attempts

    expired = MODULE.Model()
    expired.apply("claim_1")
    expired.apply("expire")
    assert expired.attempts[1] is MODULE.AttemptState.CLAIMED
    expired.apply("success_1")
    assert expired.attempts[1] is MODULE.AttemptState.DELIVERED


def test_old_attempt_outcome_cannot_mutate_retry_attempt() -> None:
    model = MODULE.Model()
    model.apply("claim_1")
    model.apply("failure_1")
    model.apply("claim_2")
    model.apply("success_1")
    assert model.attempts[1] is MODULE.AttemptState.FAILED
    assert model.attempts[2] is MODULE.AttemptState.CLAIMED
    model.apply("success_2")
    assert model.attempts[2] is MODULE.AttemptState.DELIVERED


def test_exhaustive_schedule_count_and_invariants() -> None:
    result = MODULE.run_probe()
    assert result["unique_schedules"] == 90_720
    assert result["expected_unique_schedules"] == 90_720
    assert result["final_state_count"] > 1
    assert result["retry_attempt_schedules"] > 0
    assert result["expiry_after_claim_schedules"] > 0
