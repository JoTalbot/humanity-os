"""Derive conservative attempt-age bounds from durable send-start windows."""
from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass


@dataclass(frozen=True)
class TransmissionWindow:
    attempt_number: int
    earliest_ns: int
    latest_ns: int


@dataclass(frozen=True)
class AttemptAgeBounds:
    first_attempt_age_lower_bound_ns: int
    first_attempt_age_upper_bound_ns: int
    latest_attempt_age_lower_bound_ns: int


def _integer(name: str, value: int) -> None:
    if not isinstance(value, int) or isinstance(value, bool):
        raise TypeError(f"{name} must be an integer")


def derive_attempt_age_bounds(
    *,
    now_earliest_ns: int,
    now_latest_ns: int,
    attempts: Iterable[TransmissionWindow],
) -> AttemptAgeBounds:
    """Compute conservative age bounds in one monotonic clock domain."""
    _integer("now_earliest_ns", now_earliest_ns)
    _integer("now_latest_ns", now_latest_ns)
    if now_earliest_ns < 0 or now_latest_ns < 0:
        raise ValueError("current-time bounds cannot be negative")
    if now_latest_ns < now_earliest_ns:
        raise ValueError("current-time interval must satisfy earliest <= latest")

    windows = tuple(attempts)
    if not windows:
        raise ValueError("at least one transmission attempt is required")

    previous = None
    for index, window in enumerate(windows, start=1):
        if not isinstance(window, TransmissionWindow):
            raise TypeError("attempts must contain TransmissionWindow values")
        _integer("attempt_number", window.attempt_number)
        _integer("earliest_ns", window.earliest_ns)
        _integer("latest_ns", window.latest_ns)
        if window.attempt_number != index:
            raise ValueError("attempt numbers must be contiguous and start at one")
        if window.earliest_ns < 0 or window.latest_ns < 0:
            raise ValueError("transmission-time bounds cannot be negative")
        if window.latest_ns < window.earliest_ns:
            raise ValueError("transmission interval must satisfy earliest <= latest")
        if previous is not None and (
            window.earliest_ns < previous.earliest_ns
            or window.latest_ns < previous.latest_ns
        ):
            raise ValueError("attempt transmission windows must be nondecreasing")
        previous = window

    first = windows[0]
    latest_possible_send_ns = max(window.latest_ns for window in windows)
    if latest_possible_send_ns > now_earliest_ns:
        raise ValueError("latest possible transmission is after earliest current time")
    if first.earliest_ns > now_latest_ns:
        raise ValueError("first possible transmission is after latest current time")

    first_lower = now_earliest_ns - first.latest_ns
    first_upper = now_latest_ns - first.earliest_ns
    latest_lower = now_earliest_ns - latest_possible_send_ns
    if first_lower > first_upper:
        raise ValueError("derived first-attempt age interval is inconsistent")
    if latest_lower > first_lower:
        raise ValueError("latest-attempt age cannot exceed first-attempt age")

    return AttemptAgeBounds(first_lower, first_upper, latest_lower)


def main() -> None:
    result = derive_attempt_age_bounds(
        now_earliest_ns=21_000_000_000,
        now_latest_ns=21_200_000_000,
        attempts=(
            TransmissionWindow(1, 0, 100_000_000),
            TransmissionWindow(2, 10_000_000_000, 10_200_000_000),
        ),
    )
    assert result.first_attempt_age_lower_bound_ns == 20_900_000_000
    assert result.first_attempt_age_upper_bound_ns == 21_200_000_000
    assert result.latest_attempt_age_lower_bound_ns == 10_800_000_000
    print("PASS: conservative first/latest attempt age bounds")


if __name__ == "__main__":
    main()
