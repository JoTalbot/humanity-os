"""Deterministic contract tests for staggered SQLite WAL reader snapshots."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from benchmarks.probe_sqlite_wal_staggered_readers import run_probe


def test_staggered_reader_snapshots_release_oldest_first() -> None:
    result = run_probe(readers=3, rows_per_stage=40, payload_bytes=32)
    assert result["distinct_reader_processes"] is True
    assert result["wal_autocheckpoint"] == 0
    assert result["reader_snapshots"] == [40, 80, 120]
    assert len(result["checkpoint_samples"]) == 3
    assert [sample["alive_reader_indexes"] for sample in result["checkpoint_samples"]] == [
        [0, 1, 2], [1, 2], [2]
    ]
    counts = [sample["checkpointed_frames"] for sample in result["checkpoint_samples"]]
    assert counts == sorted(counts)
    assert result["final_rows"] == result["expected_final_rows"] == 160
    assert result["truncate_busy"] == 0
    assert result["truncate_log_frames"] == 0
    assert result["truncate_checkpointed_frames"] == 0
    assert result["final_wal_bytes"] == 0


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"readers": True}, "readers must be an integer"),
        ({"readers": 1}, "readers must be an integer"),
        ({"readers": 9}, "readers must be an integer"),
        ({"rows_per_stage": False}, "rows_per_stage must be a positive integer"),
        ({"rows_per_stage": 0}, "rows_per_stage must be a positive integer"),
        ({"payload_bytes": True}, "payload_bytes must be an integer"),
        ({"payload_bytes": 0}, "payload_bytes must be an integer"),
        ({"payload_bytes": 4097}, "payload_bytes must be an integer"),
    ],
)
def test_probe_rejects_invalid_bounds(kwargs: dict[str, object], message: str) -> None:
    with pytest.raises(ValueError, match=message):
        run_probe(**kwargs)


def test_probe_cli_emits_json() -> None:
    script = (
        Path(__file__).resolve().parents[1]
        / "benchmarks"
        / "probe_sqlite_wal_staggered_readers.py"
    )
    completed = subprocess.run(
        [sys.executable, str(script), "--readers", "2", "--rows-per-stage", "12"],
        check=True,
        capture_output=True,
        text=True,
        timeout=20,
    )
    result = json.loads(completed.stdout)
    assert result["reader_snapshots"] == [12, 24]
    assert len(result["checkpoint_samples"]) == 2
