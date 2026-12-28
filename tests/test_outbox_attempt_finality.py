"""Regressions for per-attempt negative-lookup finality."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

_PATH = (
    Path(__file__).resolve().parents[1]
    / "benchmarks"
    / "probe_outbox_attempt_finality.py"
)
_SPEC = importlib.util.spec_from_file_location("outbox_attempt_finality_probe", _PATH)
assert _SPEC is not None and _SPEC.loader is not None
probe = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = probe
_SPEC.loader.exec_module(probe)

AttemptWindow = probe.AttemptWindow
classify_attempts = probe.classify_attempts


def test_older_attempt_with_longer_bound_blocks_newer_retry() -> None:
    decision = classify_attempts(
        (
            AttemptWindow(20, 30, 2, 1, 1),
            AttemptWindow(9, 2, 1, 1, 1),
        ),
        age_upper_bound_since_first_attempt_seconds=25,
        minimum_receipt_retention_seconds=100,
    )
    assert decision.state == "negative_not_final"
    assert decision.blocking_attempt_indexes == (0,)
    assert decision.remaining_wait_seconds == 14
    assert not decision.may_replay_same_key


def test_all_attempts_must_clear_their_own_immutable_bounds() -> None:
    decision = classify_attempts(
        (
            AttemptWindow(34, 30, 2, 1, 1),
            AttemptWindow(20, 2, 1, 1, 1),
        ),
        age_upper_bound_since_first_attempt_seconds=40,
        minimum_receipt_retention_seconds=100,
    )
    assert decision.state == "proven_not_applied"
    assert decision.may_replay_same_key
    assert decision.blocking_attempt_indexes == ()


def test_retention_is_measured_from_the_earliest_attempt() -> None:
    decision = classify_attempts(
        (AttemptWindow(34, 30, 2, 1, 1),),
        age_upper_bound_since_first_attempt_seconds=100,
        minimum_receipt_retention_seconds=100,
    )
    assert decision.state == "negative_after_retention"
    assert not decision.may_replay_same_key


def test_no_attempts_is_rejected() -> None:
    with pytest.raises(ValueError, match="at least one"):
        classify_attempts(
            (),
            age_upper_bound_since_first_attempt_seconds=0,
            minimum_receipt_retention_seconds=10,
        )


@pytest.mark.parametrize(
    ("field", "value", "error"),
    [
        ("age_lower_bound_seconds", True, TypeError),
        ("max_inflight_commit_delay_seconds", -1, ValueError),
        ("max_replication_lag_seconds", 1.5, TypeError),
    ],
)
def test_invalid_attempt_bounds_fail_closed(
    field: str, value: object, error: type[Exception]
) -> None:
    attempt = AttemptWindow(10, 1, 1, 1, 1)
    values = {**attempt.__dict__, field: value}
    with pytest.raises(error):
        classify_attempts(
            (AttemptWindow(**values),),
            age_upper_bound_since_first_attempt_seconds=20,
            minimum_receipt_retention_seconds=100,
        )
