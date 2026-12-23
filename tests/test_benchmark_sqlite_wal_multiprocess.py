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
            "--poll-interval-ms",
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
    assert result["writer_commit_samples"] == {"0": 12_000, "1": 12_000}
    assert result["writer_result_batches"]["0"] >= 94
    assert result["writer_result_batches"]["1"] >= 94
    assert result["final_rows"] == 24_000
    assert result["reader_snapshots_stable"] is True
    assert result["checkpoint_samples"] == 1
    assert result["checkpoint_max_uncheckpointed_frames"] > 0
    assert result["final_truncate_checkpoint"]["busy"] == 0
    assert result["final_truncate_checkpoint"]["log_frames"] == 0
