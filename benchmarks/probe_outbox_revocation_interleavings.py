"""Exhaustive finite-order probe for Outbox revocation and late outcomes.

Synthetic, dependency-free model only. No provider or production store is contacted.
"""

from __future__ import annotations

import argparse

from dataclasses import dataclass, field
from itertools import permutations


EVENTS = (
    "claim",
    "claim_retry",
    "revoke",
    "expire",
    "late_success",
    "late_failure",
    "duplicate_success",
    "wrong_attempt_success",
)


@dataclass
class State:
    capability_active: bool = True
    evidence_valid: bool = True
    state: str = "pending"
    attempt_id: str | None = None
    claim_token: str | None = None
    accepted_outcomes: set[str] = field(default_factory=set)
    rejected_outcomes: int = 0
    claim_count: int = 0
    audit: list[str] = field(default_factory=list)


def apply(state: State, event: str) -> None:
    """Apply one event; capability, evidence, and attempt identity are distinct."""
    if event in {"claim", "claim_retry"}:
        if state.capability_active and state.evidence_valid and state.state == "pending":
            state.claim_count += 1
            state.attempt_id = "attempt-1"
            state.claim_token = "token-1"
            state.state = "claimed"
            state.audit.append("claimed")
        return

    if event == "revoke":
        state.capability_active = False
        if state.state == "claimed":
            state.state = "unknown"
            state.audit.append("unknown")
        state.audit.append("revoke")
        return

    if event == "expire":
        # Expiry invalidates evidence for future claims. It is not a capability
        # revocation and does not retroactively cancel an already-authorized claim.
        state.evidence_valid = False
        state.audit.append("expire")
        return

    outcome = "delivered" if event in {"late_success", "duplicate_success"} else "failed"
    if event == "wrong_attempt_success":
        state.rejected_outcomes += 1
        state.audit.append("rejected_wrong_attempt")
        return

    if state.attempt_id != "attempt-1" or state.claim_token != "token-1":
        state.rejected_outcomes += 1
        state.audit.append("rejected_late_outcome")
        return

    # A duplicate of the already accepted outcome remains idempotent even
    # after the operation has reached its terminal state.
    if outcome in state.accepted_outcomes:
        state.audit.append("duplicate_outcome_noop")
        return

    if state.state not in {"claimed", "unknown"}:
        state.rejected_outcomes += 1
        state.audit.append("rejected_late_outcome")
        return

    if state.accepted_outcomes:
        state.rejected_outcomes += 1
        state.audit.append("rejected_conflicting_outcome")
        return

    state.accepted_outcomes.add(outcome)
    state.state = outcome
    state.audit.append(outcome)


def check_invariants(state: State) -> None:
    """Safety properties that must hold after every serialized event."""
    assert state.claim_count <= 1, "one logical operation acquired multiple attempts"
    assert not (
        state.capability_active is False
        and state.state == "pending"
        and state.claim_count > 0
    ), "revoked attempt was reset to pending"
    assert len(state.accepted_outcomes) <= 1, "conflicting terminal outcomes accepted"
    if state.state in {"delivered", "failed"}:
        assert state.attempt_id == "attempt-1"
        assert state.claim_token == "token-1"
    if state.state == "unknown":
        assert not state.capability_active
    if state.state in {"unknown", "delivered", "failed"}:
        assert state.claim_count == 1
    if not state.evidence_valid and state.state == "pending":
        assert state.claim_count == 0, "expired evidence allowed a claim"


def _run(schedule: tuple[str, ...]) -> State:
    state = State()
    for event in schedule:
        apply(state, event)
        check_invariants(state)
    return state


def _has_expired_claim(schedule: tuple[str, ...]) -> bool:
    state = _run(schedule)
    return not state.evidence_valid and state.claim_count == 1

def run_probe() -> dict[str, int]:
    schedules = list(permutations(EVENTS))
    final_states = {_run(schedule).state for schedule in schedules}
    accepted = sum(bool(_run(schedule).accepted_outcomes) for schedule in schedules)
    rejected = sum(_run(schedule).rejected_outcomes for schedule in schedules)
    expired_claims = sum(
        _has_expired_claim(schedule) for schedule in schedules
    )
    return {
        "schedules": len(schedules),
        "distinct_final_states": len(final_states),
        "schedules_with_accepted_outcome": accepted,
        "rejected_outcome_events": rejected,
        "schedules_with_expired_evidence_after_claim": expired_claims,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    result = run_probe()
    assert result["schedules"] == 40320
    assert result["distinct_final_states"] >= 2
    print("PASS: " + ", ".join(f"{key}={value}" for key, value in result.items()))


if __name__ == "__main__":
    main()
