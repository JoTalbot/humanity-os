"""Conservative, stdlib-only model for provider idempotency retry deadlines.

This is a research probe, not production dispatcher code. Run:
    python benchmarks/probe_outbox_retry_clock.py
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import Enum


class Decision(str, Enum):
    ALLOW = "allow"
    STOP_EXPIRED = "stop_expired"
    STOP_UNKNOWN = "stop_unknown"
    STOP_CLOCK = "stop_clock"


@dataclass(frozen=True)
class Capability:
    retention_lower_bound: timedelta | None
    safety_margin: timedelta
    max_clock_skew: timedelta | None


@dataclass(frozen=True)
class Evidence:
    first_submission_at: datetime | None
    persisted_deadline: datetime | None
    last_observed_utc: datetime | None


def decide_retry(capability: Capability, evidence: Evidence, now_utc: datetime) -> Decision:
    """Return ALLOW only when a retry is conservatively inside the verified horizon.

    first_submission_at must be durably recorded before the first network attempt.
    persisted_deadline must be immutable and no later than
    first_submission_at + retention_lower_bound - safety_margin - max_clock_skew.
    """
    if not _is_aware(now_utc):
        return Decision.STOP_CLOCK
    if (
        capability.retention_lower_bound is None
        or capability.max_clock_skew is None
        or evidence.first_submission_at is None
        or evidence.persisted_deadline is None
        or evidence.last_observed_utc is None
    ):
        return Decision.STOP_UNKNOWN
    if (
        capability.safety_margin < timedelta(0)
        or capability.max_clock_skew < timedelta(0)
        or capability.retention_lower_bound
        <= capability.safety_margin + capability.max_clock_skew
    ):
        return Decision.STOP_UNKNOWN

    timestamps = (
        evidence.first_submission_at,
        evidence.persisted_deadline,
        evidence.last_observed_utc,
    )
    if any(not _is_aware(ts) for ts in timestamps):
        return Decision.STOP_CLOCK

    # The submitting host may be ahead of true UTC by max_clock_skew.
    # Subtract that uncertainty from the provider horizon before persisting D.
    latest_safe_deadline = (
        evidence.first_submission_at
        + capability.retention_lower_bound
        - capability.safety_margin
        - capability.max_clock_skew
    )
    if evidence.persisted_deadline > latest_safe_deadline:
        return Decision.STOP_UNKNOWN

    high_water = evidence.last_observed_utc
    if now_utc < high_water - capability.max_clock_skew:
        return Decision.STOP_CLOCK

    # The retrying host may be behind true UTC by max_clock_skew. The durable
    # high-water mark prevents a tolerated local rollback from extending time.
    effective_now_upper_bound = max(now_utc, high_water) + capability.max_clock_skew
    if effective_now_upper_bound >= evidence.persisted_deadline:
        return Decision.STOP_EXPIRED
    return Decision.ALLOW


def _is_aware(value: datetime) -> bool:
    return value.tzinfo is not None and value.utcoffset() is not None


def self_test() -> None:
    first = datetime(2026, 12, 25, 12, 0, tzinfo=UTC)
    capability = Capability(
        retention_lower_bound=timedelta(hours=24),
        safety_margin=timedelta(minutes=10),
        max_clock_skew=timedelta(minutes=2),
    )
    deadline = first + timedelta(hours=23, minutes=48)
    evidence = Evidence(first, deadline, first)

    cases = {
        "inside_horizon": (capability, evidence, first + timedelta(hours=1), Decision.ALLOW),
        "conservative_boundary": (
            capability, evidence, deadline - capability.max_clock_skew, Decision.STOP_EXPIRED
        ),
        "unknown_retention": (
            Capability(None, capability.safety_margin, capability.max_clock_skew),
            evidence, first + timedelta(hours=1), Decision.STOP_UNKNOWN
        ),
        "missing_deadline": (
            capability, Evidence(first, None, first), first + timedelta(hours=1),
            Decision.STOP_UNKNOWN
        ),
        "missing_high_water_fails_closed": (
            capability, Evidence(first, deadline, None), first + timedelta(hours=1),
            Decision.STOP_UNKNOWN
        ),
        "backward_jump_beyond_bound": (
            capability,
            Evidence(first, deadline, first + timedelta(hours=2)),
            first,
            Decision.STOP_CLOCK,
        ),
        "forward_jump_fails_closed": (
            capability, evidence, first + timedelta(hours=23, minutes=47),
            Decision.STOP_EXPIRED
        ),
        "naive_clock_fails_closed": (
            capability, evidence, datetime(2026, 12, 25, 13, 0), Decision.STOP_CLOCK
        ),
        "deadline_later_than_skew_adjusted_capability": (
            capability,
            Evidence(first, first + timedelta(hours=23, minutes=49), first),
            first + timedelta(hours=1),
            Decision.STOP_UNKNOWN,
        ),
        "submission_clock_ahead_by_max_skew_is_accounted_for": (
            capability,
            Evidence(
                first,
                first + timedelta(hours=23, minutes=48),
                first,
            ),
            first + timedelta(hours=1),
            Decision.ALLOW,
        ),
        "negative_clock_skew_rejected": (
            Capability(capability.retention_lower_bound, capability.safety_margin, -timedelta(seconds=1)),
            evidence,
            first + timedelta(hours=1),
            Decision.STOP_UNKNOWN,
        ),
        "negative_safety_margin_rejected": (
            Capability(capability.retention_lower_bound, -timedelta(seconds=1), capability.max_clock_skew),
            evidence,
            first + timedelta(hours=1),
            Decision.STOP_UNKNOWN,
        ),
        "retention_consumed_by_uncertainty": (
            Capability(timedelta(minutes=2), timedelta(minutes=1), timedelta(minutes=1)),
            evidence,
            first + timedelta(hours=1),
            Decision.STOP_UNKNOWN,
        ),
    }
    for name, (cap, ev, now, expected) in cases.items():
        actual = decide_retry(cap, ev, now)
        assert actual is expected, f"{name}: expected {expected}, got {actual}"
    print(f"PASS: {len(cases)} deterministic retry-clock cases")


if __name__ == "__main__":
    self_test()
