"""Exhaustive finite-order probe for Outbox revocation and late outcomes.

Synthetic, dependency-free model only. No provider or production store is contacted.
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass, field
from itertools import permutations


EVENTS = (
    "claim",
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
    state: str = "pending"
    attempt_id: str | None = None
    claim_token: str | None = None
    accepted_outcomes: set[str] = field(default_factory=set)
    rejected_outcomes: int = 0
    claim_count: int = 0
    audit: list[str] = field(default_factory=list)


def apply(state: State, event: str) -> None:
    """Apply one event; outcome identity is bound to attempt and token."""
    if event == "claim":
        if state.capability_active and state.state == "pending":
            state.claim_count += 1
            state.attempt_id = "attempt-1"
            state.claim_token = "token-1"
            state.state = "claimed"
            state.audit.append("claimed")
        return

    if event in {"revoke", "expire"}:
        state.capability_active = False
        if state.state == "claimed":
            state.state = "unknown"
            state.audit.append("unknown")
        state.audit.append(event)
        return

    if event == "wrong_attempt_success":
        state.rejected_outcomes += 1
        state.audit.append("rejected_wrong_attempt")
        return

    outcome = "delivered" if event in {"late_success", "duplicate_success"} else "failed"
    if (
        state.attempt_id != "attempt-1"
        or state.claim_token != "token-1"
        or state.state not in {"claimed", "unknown"}
    ):
        state.rejected_outcomes += 1
        state.audit.append("rejected_late_outcome")
        return

    if outcome in state.accepted_outcomes:
        state.audit.append("duplicate_outcome_noop")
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
    assert not (state.capability_active is False and state.state == "pending"
                and state.claim_count > 0), "revoked attempt was reset to pending"
    assert len(state.accepted_outcomes) <= 1, "conflicting terminal outcomes accepted"
    if state.state in {"delivered", "failed"}:
        assert state.attempt_id == "attempt-1"
        assert state.claim_token == "token-1"
    if state.state == "unknown":
        assert not state.capability_active
    if state.state in {"unknown", "delivered", "failed"}:
        assert state.claim_count == 1


def explore() -> dict[str, int]:
    """Enumerate all 7! event orders and check invariants after every event."""
    schedules = 0
    final_states: set[str] = set()
    for schedule in permutations(EVENTS):
        state = State()
        for event in schedule:
            apply(state, event)
            check_invariants(state)
        schedules += 1
        final_states.add(state.state)
    return {
        "schedules": schedules,
        "final_states": len(final_states),
        "rejected_outcomes_total": sum(
            _run(schedule).rejected_outcomes for schedule in ()
        ),
    }


def _run(schedule: tuple[str, ...]) -> State:
    state = State()
    for event in schedule:
        apply(state, event)
        check_invariants(state)
    return state


def run_probe() -> dict[str, int]:
    schedules = list(permutations(EVENTS))
    final_states = {_run(schedule).state for schedule in schedules}
    accepted = sum(bool(_run(schedule).accepted_outcomes) for schedule in schedules)
    rejected = sum(_run(schedule).rejected_outcomes for schedule in schedules)
    return {
        "schedules": len(schedules),
        "distinct_final_states": len(final_states),
        "schedules_with_accepted_outcome": accepted,
        "rejected_outcome_events": rejected,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    result = run_probe()
    assert result["schedules"] == 5040
    assert result["distinct_final_states"] >= 2
    print("PASS: " + ", ".join(f"{key}={value}" for key, value in result.items()))


if __name__ == "__main__":
    main()
