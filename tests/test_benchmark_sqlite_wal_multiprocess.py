"""Regression coverage for bounded IPC in the SQLite WAL research harness."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path


def test_multiprocess_wal_probe_drains_large_writer_result_payloads() -> None:
    script = (
        Path(__file__).resolve().parents[1]
        / "benchmarks"
        / "benchmark_sqlite_wal_multiprocess.py"
    )
    completed = subprocess.run(
        [
            sys.executable,
            str(script),
            "--writers",
            "2",
            "--readers",
            "1",
            "--thresholds",
            "0",
            "--transactions",
            "12000",
            "--rows-per-transaction",
            "1",
            "--payload-bytes",
            "16",
            "--checkpoint-interval-ms",
            "1",
        ],
        check=True,
        capture_output=True,
        text=True,
        timeout=90,
    )
    report = json.loads(completed.stdout)
    result = report["results"][0]
    assert result["commit_samples"] == 24_000
    assert result["final_rows"] == 24_000
    assert result["reader_snapshots_stable"] is True
    assert result["reader_observations"] == [
        {
            "reader": 0,
            "initial_rows": 0,
            "observed_rows": 0,
            "stable": True,
            "error": None,
        }
    ]
    assert result["checkpoint_samples"] == 1
    assert result["final_truncate_checkpoint"]["busy"] == 0
