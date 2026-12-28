"""Model negative-lookup finality across immutable, per-attempt bounds.

Synthetic, dependency-free policy probe. It never contacts a provider or production store.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass


@dataclass(frozen=True)
class AttemptWindow:
    """Conservative age and receiver bounds for one persisted transmission."""

    age_lower_bound_seconds: int
    max_inflight_commit_delay_seconds: int
    max_replication_lag_seconds: int
    clock_uncertainty_seconds: int
    safety_margin_seconds: int


@dataclass(frozen=True)
class Decision:
    state: str
    may_replay_same_key: bool
    blocking_attempt_indexes: tuple[int, ...]
    remaining_wait_seconds: int
    maximum_required_age_seconds: int


def _require_duration(name: str, value: int) -> None:
    if not isinstance(value, int) or isinstance(value, bool):
        raise TypeError(f"{name} must be an integer")
    if value < 0:
        raise ValueError(f"{name} cannot be negative")


def classify_attempts(
    attempts: tuple[AttemptWindow, ...],
    *,
    age_upper_bound_since_first_attempt_seconds: int,
    minimum_receipt_retention_seconds: int,
) -> Decision:
    """Fail closed until every persisted attempt is beyond its own finality bound.

    Each attempt keeps the capability/clock bounds that applied when it was
    transmitted. A later retry cannot shorten an earlier attempt's deadline.
    """
    if not isinstance(attempts, tuple) or not attempts:
        raise ValueError("at least one immutable attempt window is required")
    _require_duration(
        "age_upper_bound_since_first_attempt_seconds",
        age_upper_bound_since_first_attempt_seconds,
    )
    _require_duration(
        "minimum_receipt_retention_seconds", minimum_receipt_retention_seconds
    )
    if minimum_receipt_retention_seconds == 0:
        raise ValueError("minimum receipt retention must be positive")

    blocking: list[int] = []
    remaining_wait = 0
    maximum_required_age = 0

    for index, attempt in enumerate(attempts):
        if not isinstance(attempt, AttemptWindow):
            raise TypeError("attempts must contain AttemptWindow values")
        fields = {
            "age_lower_bound_seconds": attempt.age_lower_bound_seconds,
            "max_inflight_commit_delay_seconds": attempt.max_inflight_commit_delay_seconds,
            "max_replication_lag_seconds": attempt.max_replication_lag_seconds,
            "clock_uncertainty_seconds": attempt.clock_uncertainty_seconds,
            "safety_margin_seconds": attempt.safety_margin_seconds,
        }
        for name, value in fields.items():
            _require_duration(name, value)

        required_age = (
            attempt.max_inflight_commit_delay_seconds
            + attempt.max_replication_lag_seconds
            + attempt.clock_uncertainty_seconds
            + attempt.safety_margin_seconds
        )
        maximum_required_age = max(maximum_required_age, required_age)
        wait = max(0, required_age - attempt.age_lower_bound_seconds)
        if wait:
            blocking.append(index)
            remaining_wait = max(remaining_wait, wait)

    if blocking:
        return Decision(
            "negative_not_final",
            False,
            tuple(blocking),
            remaining_wait,
            maximum_required_age,
        )

    if age_upper_bound_since_first_attempt_seconds >= minimum_receipt_retention_seconds:
        return Decision("negative_after_retention", False, (), 0, maximum_required_age)

    return Decision("proven_not_applied", True, (), 0, maximum_required_age)


def run_scenarios() -> None:
    earlier = AttemptWindow(20, 30, 2, 1, 1)
    later = AttemptWindow(9, 2, 1, 1, 1)
    decision = classify_attempts(
        (earlier, later),
        age_upper_bound_since_first_attempt_seconds=25,
        minimum_receipt_retention_seconds=100,
    )
    assert decision.state == "negative_not_final"
    assert decision.blocking_attempt_indexes == (0,)
    assert decision.remaining_wait_seconds == 13

    final = classify_attempts(
        (AttemptWindow(34, 30, 2, 1, 1), AttemptWindow(20, 2, 1, 1, 1)),
        age_upper_bound_since_first_attempt_seconds=40,
        minimum_receipt_retention_seconds=100,
    )
    assert final.state == "proven_not_applied"
    assert final.may_replay_same_key

    expired = classify_attempts(
        (AttemptWindow(34, 30, 2, 1, 1),),
        age_upper_bound_since_first_attempt_seconds=100,
        minimum_receipt_retention_seconds=100,
    )
    assert expired.state == "negative_after_retention"
    assert not expired.may_replay_same_key


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    run_scenarios()
    print("PASS: per-attempt finality and earliest-receipt retention scenarios")


if __name__ == "__main__":
    main()
