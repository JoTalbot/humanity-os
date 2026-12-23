"""Deterministic research probe for clock-discontinuity-safe local leases.

This is a standalone design probe, not production lease code. It models a
single-host, same-boot lease using a monotonic deadline and boot identity.
"""
from dataclasses import dataclass
from enum import Enum


class LeaseDecision(str, Enum):
    LIVE = "live"
    EXPIRED = "expired"
    PREVIOUS_BOOT = "previous_boot"
    UNSUPPORTED_HOST = "unsupported_host"
    INDETERMINATE = "indeterminate_fail_closed"


@dataclass(frozen=True)
class Lease:
    host_id: str
    boot_id: str
    monotonic_expires_ns: int


def assess_lease(
    lease: Lease,
    *,
    host_id: str | None,
    boot_id: str | None,
    monotonic_now_ns: int,
) -> LeaseDecision:
    """Assess a local lease without consulting wall-clock time."""
    if not host_id or not boot_id:
        return LeaseDecision.INDETERMINATE
    if host_id != lease.host_id:
        return LeaseDecision.UNSUPPORTED_HOST
    if boot_id != lease.boot_id:
        # A process cannot survive a host reboot. A previous-boot lease is
        # therefore recoverable without comparing wall-clock timestamps.
        return LeaseDecision.PREVIOUS_BOOT
    if monotonic_now_ns >= lease.monotonic_expires_ns:
        return LeaseDecision.EXPIRED
    return LeaseDecision.LIVE


def run_probe() -> None:
    lease = Lease("host-A", "boot-1", 50_000_000_000)

    cases = [
        ("same boot, before deadline", dict(host_id="host-A", boot_id="boot-1", monotonic_now_ns=49_000_000_000), LeaseDecision.LIVE),
        ("same boot, exact deadline", dict(host_id="host-A", boot_id="boot-1", monotonic_now_ns=50_000_000_000), LeaseDecision.EXPIRED),
        ("same boot, after deadline", dict(host_id="host-A", boot_id="boot-1", monotonic_now_ns=51_000_000_000), LeaseDecision.EXPIRED),
        ("host reboot", dict(host_id="host-A", boot_id="boot-2", monotonic_now_ns=1), LeaseDecision.PREVIOUS_BOOT),
        ("different host", dict(host_id="host-B", boot_id="boot-1", monotonic_now_ns=1), LeaseDecision.UNSUPPORTED_HOST),
        ("missing boot identity", dict(host_id="host-A", boot_id=None, monotonic_now_ns=1), LeaseDecision.INDETERMINATE),
    ]
    for label, clock, expected in cases:
        actual = assess_lease(lease, **clock)
        assert actual is expected, (label, expected, actual)
        print(f"PASS {label}: {actual.value}")

    # Wall-clock jumps are intentionally absent from the decision function:
    # same-boot expiry depends only on monotonic time and boot identity.
    print("PASS wall-clock discontinuities cannot change same-boot decisions")


if __name__ == "__main__":
    run_probe()
