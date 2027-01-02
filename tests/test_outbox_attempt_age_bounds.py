"""Tests for conservative age-bound derivation from durable attempt windows."""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

_PATH = (
    Path(__file__).resolve().parents[1]
    / "benchmarks"
    / "derive_outbox_attempt_age_bounds.py"
)
_SPEC = importlib.util.spec_from_file_location("attempt_age_bounds_probe", _PATH)
assert _SPEC is not None and _SPEC.loader is not None
probe = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = probe
_SPEC.loader.exec_module(probe)
TransmissionWindow = probe.TransmissionWindow
derive_attempt_age_bounds = probe.derive_attempt_age_bounds


def test_two_attempt_windows_keep_separate_age_origins() -> None:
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


def test_single_attempt_uses_same_origin_for_both_decisions() -> None:
    result = derive_attempt_age_bounds(
        now_earliest_ns=50,
        now_latest_ns=55,
        attempts=(TransmissionWindow(1, 10, 12),),
    )
    assert result.first_attempt_age_lower_bound_ns == 38
    assert result.first_attempt_age_upper_bound_ns == 45
    assert result.latest_attempt_age_lower_bound_ns == 38


@pytest.mark.parametrize(
    "kwargs",
    [
        {
            "now_earliest_ns": 5,
            "now_latest_ns": 4,
            "attempts": (TransmissionWindow(1, 0, 1),),
        },
        {"now_earliest_ns": 5, "now_latest_ns": 5, "attempts": ()},
        {
            "now_earliest_ns": 5,
            "now_latest_ns": 5,
            "attempts": (TransmissionWindow(2, 0, 1),),
        },
        {
            "now_earliest_ns": 5,
            "now_latest_ns": 5,
            "attempts": (TransmissionWindow(1, 3, 2),),
        },
        {
            "now_earliest_ns": 5,
            "now_latest_ns": 5,
            "attempts": (TransmissionWindow(1, 0, 6),),
        },
    ],
)
def test_invalid_or_unprovable_windows_fail_closed(kwargs: dict[str, object]) -> None:
    with pytest.raises(ValueError):
        derive_attempt_age_bounds(**kwargs)


def test_attempt_windows_must_be_non_decreasing() -> None:
    with pytest.raises(ValueError, match="nondecreasing"):
        derive_attempt_age_bounds(
            now_earliest_ns=30,
            now_latest_ns=30,
            attempts=(
                TransmissionWindow(1, 0, 10),
                TransmissionWindow(2, 5, 9),
            ),
        )


def test_boolean_timestamp_is_not_accepted_as_integer() -> None:
    with pytest.raises(TypeError, match="integer"):
        derive_attempt_age_bounds(
            now_earliest_ns=True,
            now_latest_ns=5,
            attempts=(TransmissionWindow(1, 0, 1),),
        )


def test_latest_attempt_age_is_not_older_than_first_attempt_age() -> None:
    result = derive_attempt_age_bounds(
        now_earliest_ns=100,
        now_latest_ns=110,
        attempts=(
            TransmissionWindow(1, 0, 5),
            TransmissionWindow(2, 40, 50),
            TransmissionWindow(3, 70, 80),
        ),
    )
    assert (
        result.latest_attempt_age_lower_bound_ns
        <= result.first_attempt_age_lower_bound_ns
    )
