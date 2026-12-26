"""Bounded multiset-schedule probe for repeated Outbox events.

Synthetic state-machine research only. No store, provider, or network is used.
"""
from __future__ import annotations

import argparse
from collections import Counter
from dataclasses import dataclass, field
from enum import StrEnum
from math import factorial


class AttemptState(StrEnum):
    CLAIMED = "claimed"
    UNKNOWN = "unknown"
    DELIVERED = "delivered"
    FAILED = "failed"


EVENTS = (
    "claim_1",
    "claim_1",  # duplicate claim delivery
    "revoke",
    "expire",
    "success_1",
    "success_1",  # duplicate receiver receipt
    "failure_1",  # conflicting terminal result for attempt 1
    "claim_2",    # retry, legal only after definitive failure of attempt 1
    "success_2",
)


@dataclass
class Model:
    capability_active: bool = True
    evidence_valid: bool = True
    revoked: bool = False
    attempts: dict[int, AttemptState] = field(default_factory=dict)
    claim_authorized: dict[int, bool] = field(default_factory=dict)
    rejected_events: Counter[str] = field(default_factory=Counter)
    idempotent_events: Counter[str] = field(default_factory=Counter)
    accepted_events: Counter[str] = field(default_factory=Counter)

    def _claim(self, attempt: int) -> None:
        prior = self.attempts.get(attempt)
        retry_eligible = attempt == 2 and self.attempts.get(1) is AttemptState.FAILED
        first_eligible = attempt == 1 and prior is None
        if not (first_eligible or retry_eligible):
            self.rejected_events[f"claim_{attempt}"] += 1
            return
        if not self.capability_active or not self.evidence_valid:
            self.rejected_events[f"claim_{attempt}"] += 1
            return
        self.attempts[attempt] = AttemptState.CLAIMED
        self.claim_authorized[attempt] = self.capability_active and self.evidence_valid
        self.accepted_events[f"claim_{attempt}"] += 1

    def _outcome(self, attempt: int, outcome: AttemptState) -> None:
        current = self.attempts.get(attempt)
        if current is outcome:
            self.idempotent_events[f"{outcome.value}_{attempt}"] += 1
            return
        if current not in (AttemptState.CLAIMED, AttemptState.UNKNOWN):
            self.rejected_events[f"{outcome.value}_{attempt}"] += 1
            return
        self.attempts[attempt] = outcome
        self.accepted_events[f"{outcome.value}_{attempt}"] += 1

    def apply(self, event: str) -> None:
        if event in ("claim_1", "claim_2"):
            self._claim(int(event[-1]))
        elif event == "revoke":
            self.revoked = True
            self.capability_active = False
            for attempt, state in tuple(self.attempts.items()):
                if state is AttemptState.CLAIMED:
                    self.attempts[attempt] = AttemptState.UNKNOWN
        elif event == "expire":
            # Evidence expiry blocks future claims but does not cancel in-flight work.
            self.evidence_valid = False
        elif event.startswith("success_"):
            self._outcome(int(event[-1]), AttemptState.DELIVERED)
        elif event.startswith("failure_"):
            self._outcome(int(event[-1]), AttemptState.FAILED)
        else:
            raise ValueError(f"unknown event: {event}")

        self.assert_invariants()

    def assert_invariants(self) -> None:
        assert len(self.attempts) <= 2
        assert all(self.claim_authorized.values())
        if 2 in self.attempts:
            assert self.attempts.get(1) is AttemptState.FAILED
        if self.revoked:
            assert not self.capability_active
        if not self.evidence_valid:
            # Expiry is not retroactive cancellation of an authorized attempt.
            assert all(
                self.claim_authorized[attempt]
                for attempt, state in self.attempts.items()
                if state in (AttemptState.CLAIMED, AttemptState.UNKNOWN,
                             AttemptState.DELIVERED, AttemptState.FAILED)
            )


def unique_schedules(events: tuple[str, ...] = EVENTS):
    """Yield each distinct permutation of a multiset exactly once."""
    counts = Counter(events)
    keys = tuple(sorted(counts))
    total = len(events)
    prefix: list[str] = []

    def visit():
        if len(prefix) == total:
            yield tuple(prefix)
            return
        for key in keys:
            if counts[key]:
                counts[key] -= 1
                prefix.append(key)
                yield from visit()
                prefix.pop()
                counts[key] += 1

    yield from visit()


def expected_schedule_count(events: tuple[str, ...] = EVENTS) -> int:
    counts = Counter(events)
    result = factorial(len(events))
    for count in counts.values():
        result //= factorial(count)
    return result


def run_probe() -> dict[str, object]:
    final_states: Counter[str] = Counter()
    totals: Counter[str] = Counter()
    schedules = 0

    for schedule in unique_schedules():
        model = Model()
        for event in schedule:
            before_attempts = dict(model.attempts)
            model.apply(event)
            totals["rejected_events"] += sum(model.rejected_events.values()) - totals.get("_rejected_seen", 0)
            totals["_rejected_seen"] = sum(model.rejected_events.values())
            if event == "expire" and before_attempts:
                totals["expiry_after_claim_schedules"] += 0  # counted once below per schedule
        if any(state in (AttemptState.CLAIMED, AttemptState.UNKNOWN,
                         AttemptState.DELIVERED, AttemptState.FAILED)
               for state in model.attempts.values()) and schedule.index("expire") > min(
                   (schedule.index(e) for e in ("claim_1", "claim_2") if e in schedule),
                   default=len(schedule),
               ):
            totals["expiry_after_claim_schedules"] += 1
        if 2 in model.attempts:
            totals["retry_attempt_schedules"] += 1
        if model.revoked and model.attempts:
            totals["revoked_after_claim_schedules"] += 1
        key = ",".join(f"{attempt}:{state.value}" for attempt, state in sorted(model.attempts.items())) or "no_attempt"
        final_states[key] += 1
        totals["idempotent_event_applications"] += sum(model.idempotent_events.values())
        totals["accepted_event_applications"] += sum(model.accepted_events.values())
        schedules += 1

    expected = expected_schedule_count()
    if schedules != expected:
        raise AssertionError(f"enumerated {schedules} schedules, expected {expected}")
    return {
        "events": len(EVENTS),
        "unique_schedules": schedules,
        "expected_unique_schedules": expected,
        "final_state_count": len(final_states),
        "final_states": dict(final_states),
        **{key: value for key, value in totals.items() if not key.startswith("_")},
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--summary", action="store_true", help="print aggregate JSON-like summary")
    args = parser.parse_args()
    result = run_probe()
    if args.summary:
        import json
        print(json.dumps(result, indent=2, sort_keys=True))
    else:
        print(f"Enumerated {result['unique_schedules']} distinct multiset schedules")
        print(f"Final states: {result['final_state_count']}")
