"""Contract test for staggered cross-process SQLite WAL reader release."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path


def test_each_reader_must_exit_before_truncate_checkpoint_completes() -> None:
    script = (
        Path(__file__).resolve().parents[1]
        / "benchmarks"
        / "probe_sqlite_wal_two_reader_release.py"
    )
    completed = subprocess.run(
        [sys.executable, str(script)],
        check=True,
        capture_output=True,
        text=True,
        timeout=30,
    )
    result = json.loads(completed.stdout)
    assert result["reader_processes_distinct"] is True
    assert result["reader_snapshots"] == "generation-2,generation-2"
    assert result["initial_busy"] == 1
    assert result["initial_log_frames"] > result["initial_checkpointed_frames"]
    assert result["second_busy"] == 1
    assert result["second_log_frames"] > result["second_checkpointed_frames"]
    assert result["wal_preserved_after_one_exit"] is True
    assert result["final_busy"] == 0
    assert result["final_log_frames"] == 0
    assert result["final_checkpointed_frames"] == 0
    assert result["wal_truncated_after_all_exit"] is True
