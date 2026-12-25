from __future__ import annotations

import pathlib
import runpy

PROBE = runpy.run_path(
    str(
        pathlib.Path(__file__).parents[1]
        / "benchmarks"
        / "probe_outbox_kill_escalation.py"
    )
)


def test_sigterm_ignoring_children_are_killed_and_reaped():
    result = PROBE["run_probe"](rounds=3, terminate_timeout=0.05, kill_timeout=1.0)
    assert result == {
        "rounds": 3,
        "completed": 3,
        "kill_escalations": 3,
        "children_before": 0,
        "children_after": 0,
    }


def test_cleanup_timeouts_must_be_positive():
    try:
        PROBE["stop_and_reap"](None, terminate_timeout=0)
    except ValueError as error:
        assert "positive" in str(error)
    else:
        raise AssertionError("zero timeout was accepted")
