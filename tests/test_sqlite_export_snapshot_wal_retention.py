"""Focused invariants for export-like WAL snapshot retention probe."""
from __future__ import annotations

import pytest

from benchmarks.probe_sqlite_export_snapshot_wal_retention import run_case, run_probe


def test_held_export_snapshot_remains_consistent_and_wal_is_reclaimed() -> None:
    held = run_case(
        hold_snapshot_during_writes=True, batches=2,
        rows_per_batch=3, payload_bytes=32,
    )
    control = run_case(
        hold_snapshot_during_writes=False, batches=2,
        rows_per_batch=3, payload_bytes=32,
    )

    expected_snapshot = {
        name: 0 for name in ("knowledge", "knowledge_revisions", "decisions")
    }
    expected_current = {
        name: 6 for name in ("knowledge", "knowledge_revisions", "decisions")
    }
    assert held["snapshot_counts"] == expected_snapshot
    assert held["snapshot_counts_after_writes"] == expected_snapshot
    pinned_truncate = held["truncate_while_snapshot_held"]
    assert pinned_truncate is not None
    assert pinned_truncate[0] == 1  # reader pins frames needed by TRUNCATE
    assert pinned_truncate[1] > pinned_truncate[2]
    assert control["truncate_while_snapshot_held"] is None
    assert held["current_counts"] == expected_current
    assert held["final_truncate_checkpoint"] == [0, 0, 0]
    assert held["final_wal_bytes"] == 0
    assert control["snapshot_counts_after_writes"] is None
    assert control["current_counts"] == expected_current
    assert control["final_truncate_checkpoint"] == [0, 0, 0]


def test_probe_rejects_non_positive_workload_dimensions() -> None:
    with pytest.raises(ValueError, match="workload_dimensions_must_be_positive"):
        run_case(hold_snapshot_during_writes=True, batches=0)


def test_probe_reports_both_scenarios() -> None:
    result = run_probe(batches=1, rows_per_batch=2, payload_bytes=8)
    assert result["result"] == "CHARACTERIZATION"
    assert result["held_snapshot"]["reader_held_during_writes"] is True
    assert result["released_snapshot_control"]["reader_held_during_writes"] is False
