"""Deterministic model probe for same-host, suspend-aware Agent Runtime leases.

This does not alter the host clock or access the production database. It compares
persisted UTC-wall-clock expiry with a boot-scoped CLOCK_BOOTTIME deadline.
"""

from __future__ import annotations

import json
import sys
import time
from dataclasses import dataclass
from pathlib import Path

NANOSECONDS = 1_000_000_000


@dataclass(frozen=True)
class ClockSnapshot:
    wall_ns: int
    boottime_ns: int
    boot_id: str


@dataclass(frozen=True)
class PersistedLease:
    boot_id: str
    expires_wall_ns: int
    expires_boottime_ns: int


def wall_clock_live(lease: PersistedLease, now: ClockSnapshot) -> bool:
    """Current production-style UTC expiry comparison."""
    return now.wall_ns < lease.expires_wall_ns


def boottime_lease_live(lease: PersistedLease, now: ClockSnapshot) -> bool:
    """Proposed same-boot deadline comparison; fail closed after reboot."""
    return (
        now.boot_id == lease.boot_id
        and now.boottime_ns < lease.expires_boottime_ns
    )


def run_model() -> dict[str, object]:
    ttl_ns = 60 * NANOSECONDS
    start = ClockSnapshot(
        wall_ns=1_800_000_000 * NANOSECONDS,
        boottime_ns=900_000 * NANOSECONDS,
        boot_id="boot-A",
    )
    lease = PersistedLease(
        boot_id=start.boot_id,
        expires_wall_ns=start.wall_ns + ttl_ns,
        expires_boottime_ns=start.boottime_ns + ttl_ns,
    )

    forward_step = ClockSnapshot(
        wall_ns=start.wall_ns + 3_600 * NANOSECONDS,
        boottime_ns=start.boottime_ns + NANOSECONDS,
        boot_id=start.boot_id,
    )
    backward_step_after_ttl = ClockSnapshot(
        wall_ns=start.wall_ns - 3_600 * NANOSECONDS,
        boottime_ns=start.boottime_ns + 61 * NANOSECONDS,
        boot_id=start.boot_id,
    )
    same_boot_restart = ClockSnapshot(
        wall_ns=start.wall_ns + 20 * NANOSECONDS,
        boottime_ns=start.boottime_ns + 20 * NANOSECONDS,
        boot_id=start.boot_id,
    )
    reboot = ClockSnapshot(
        wall_ns=start.wall_ns + 5 * NANOSECONDS,
        boottime_ns=5 * NANOSECONDS,
        boot_id="boot-B",
    )
    suspend_elapsed = ClockSnapshot(
        wall_ns=start.wall_ns + 60 * NANOSECONDS,
        boottime_ns=start.boottime_ns + 60 * NANOSECONDS,
        boot_id=start.boot_id,
    )

    scenarios = {
        "forward_wall_step_before_ttl": {
            "wall_clock_live": wall_clock_live(lease, forward_step),
            "boottime_live": boottime_lease_live(lease, forward_step),
            "expected": "wall clock expires early; boot-scoped deadline remains live",
        },
        "backward_wall_step_after_ttl": {
            "wall_clock_live": wall_clock_live(lease, backward_step_after_ttl),
            "boottime_live": boottime_lease_live(lease, backward_step_after_ttl),
            "expected": "wall clock extends lease; boot-scoped deadline expires",
        },
        "same_boot_process_restart": {
            "boottime_live": boottime_lease_live(lease, same_boot_restart),
            "expected": (
                "persisted deadline remains comparable across same-boot processes"
            ),
        },
        "host_reboot": {
            "boottime_live": boottime_lease_live(lease, reboot),
            "expected": "boot ID mismatch invalidates the old lease",
        },
        "suspend_time_elapsed": {
            "boottime_live": boottime_lease_live(lease, suspend_elapsed),
            "expected": (
                "CLOCK_BOOTTIME includes suspend; TTL elapses while host sleeps"
            ),
        },
    }

    assert scenarios["forward_wall_step_before_ttl"]["wall_clock_live"] is False
    assert scenarios["forward_wall_step_before_ttl"]["boottime_live"] is True
    assert scenarios["backward_wall_step_after_ttl"]["wall_clock_live"] is True
    assert scenarios["backward_wall_step_after_ttl"]["boottime_live"] is False
    assert scenarios["same_boot_process_restart"]["boottime_live"] is True
    assert scenarios["host_reboot"]["boottime_live"] is False
    assert scenarios["suspend_time_elapsed"]["boottime_live"] is False

    clock_available = hasattr(time, "CLOCK_BOOTTIME")
    live_clock = None
    if clock_available:
        live_clock = time.clock_gettime_ns(time.CLOCK_BOOTTIME)

    return {
        "probe": "deterministic_clock_model",
        "ttl_seconds": 60,
        "scenarios": scenarios,
        "host_clock": {
            "platform": sys.platform,
            "clock_boottime_available": clock_available,
            "clock_boottime_now_ns": live_clock,
            "boot_id_available": Path("/proc/sys/kernel/random/boot_id").is_file(),
        },
        "limitations": [
            "No production AgentRuntimeStore or SQLite transaction is invoked.",
            "No system clock is changed.",
            (
                "CLOCK_BOOTTIME is Linux-specific; "
                "other platforms need an explicit policy."
            ),
            (
                "Boot ID and monotonic deadline require "
                "schema/versioned migration before adoption."
            ),
        ],
    }


if __name__ == "__main__":
    print(json.dumps(run_model(), indent=2, sort_keys=True))
