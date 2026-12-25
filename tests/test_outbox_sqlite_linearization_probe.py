from __future__ import annotations

import runpy
from pathlib import Path


PROBE = runpy.run_path(
    str(Path(__file__).parents[1] / "benchmarks" / "probe_outbox_sqlite_linearization.py")
)


def test_sqlite_probe_covers_both_serialized_orders():
    traces = PROBE["run_probe"]()
    assert len(traces) == 2
    assert "revoke -> claim" in traces[0]
    assert "claim -> revoke" in traces[1]


def test_process_race_preserves_linearization_invariant():
    result = PROBE["run_contention"](rounds=3)
    assert result["rounds"] == 3
    assert result["claim_wins"] + result["revoke_wins"] == 3
