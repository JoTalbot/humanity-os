"""Model receiver receipt-retention boundaries for ambiguous Outbox outcomes.

Synthetic, dependency-free policy probe. It never contacts a provider or production store.
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass


@dataclass(frozen=True)
class RetentionPolicy:
    retry_window_seconds: int
    recovery_outage_seconds: int
    operator_reconciliation_seconds: int
    clock_skew_margin_seconds: int
    provider_retention_seconds: int

    def __post_init__(self) -> None:
        values = (
            self.retry_window_seconds,
            self.recovery_outage_seconds,
            self.operator_reconciliation_seconds,
            self.clock_skew_margin_seconds,
            self.provider_retention_seconds,
        )
        if any(not isinstance(value, int) or isinstance(value, bool) for value in values):
            raise TypeError("retention durations must be integers, not booleans")
        if any(value < 0 for value in values):
            raise ValueError("retention durations cannot be negative")
        if self.provider_retention_seconds < 1:
            raise ValueError("provider retention must be positive")

    @property
    def required_retention_seconds(self) -> int:
        # Conservative serial upper bound; deployments may substitute a proven
        # tighter bound only when their retry/outage/operator windows overlap.
        return (
            self.retry_window_seconds
            + self.recovery_outage_seconds
            + self.operator_reconciliation_seconds
            + self.clock_skew_margin_seconds
        )

    @property
    def sufficient(self) -> bool:
        return self.provider_retention_seconds >= self.required_retention_seconds


@dataclass(frozen=True)
class Resolution:
    state: str
    may_replay: bool
    manual_review_required: bool


def classify_lookup(
    *,
    lookup: str,
    receipt_matches: bool | None,
    elapsed_since_acceptance_upper_bound: int,
    policy: RetentionPolicy,
) -> Resolution:
    """Classify evidence without ever replaying an ambiguous operation."""
    if (
        not isinstance(elapsed_since_acceptance_upper_bound, int)
        or isinstance(elapsed_since_acceptance_upper_bound, bool)
        or elapsed_since_acceptance_upper_bound < 0
    ):
        raise ValueError("elapsed age must be a non-negative integer")

    if lookup == "unavailable":
        if receipt_matches is not None:
            raise ValueError("unavailable lookup cannot carry a receipt match result")
        return Resolution("unknown_lookup_unavailable", False, True)

    if lookup == "found":
        if not isinstance(receipt_matches, bool):
            raise ValueError("found lookup requires an explicit receipt match result")
        if receipt_matches:
            return Resolution("delivered_reconciled", False, False)
        return Resolution("receipt_conflict", False, True)

    if lookup != "not_found" or receipt_matches is not None:
        raise ValueError("lookup must be found, not_found, or unavailable")

    age = elapsed_since_acceptance_upper_bound
    if age >= policy.required_retention_seconds:
        return Resolution("expired_unknown", False, True)
    if age >= policy.provider_retention_seconds:
        return Resolution("retention_gap", False, True)
    return Resolution("not_found_still_ambiguous", False, True)


def run() -> None:
    policy = RetentionPolicy(
        retry_window_seconds=24 * 60 * 60,
        recovery_outage_seconds=6 * 60 * 60,
        operator_reconciliation_seconds=24 * 60 * 60,
        clock_skew_margin_seconds=60 * 60,
        provider_retention_seconds=55 * 60 * 60,
    )
    assert policy.required_retention_seconds == 55 * 60 * 60
    assert policy.sufficient
    assert classify_lookup(
        lookup="not_found",
        receipt_matches=None,
        elapsed_since_acceptance_upper_bound=policy.provider_retention_seconds - 1,
        policy=policy,
    ).state == "not_found_still_ambiguous"
    assert classify_lookup(
        lookup="not_found",
        receipt_matches=None,
        elapsed_since_acceptance_upper_bound=policy.provider_retention_seconds,
        policy=policy,
    ).state == "expired_unknown"
    print("PASS: retention horizon and fail-closed receipt classification")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    run()


if __name__ == "__main__":
    main()
