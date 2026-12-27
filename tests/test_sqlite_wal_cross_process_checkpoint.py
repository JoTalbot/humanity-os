"""Contract test for cross-process SQLite WAL checkpoint blocking."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path


def test_reader_in_another_process_blocks_truncate_checkpoint() -> None:
    script = (
        Path(__file__).resolve().parents[1]
        / "benchmarks"
        / "probe_sqlite_wal_cross_process_checkpoint.py"
    )
    completed = subprocess.run(
        [sys.executable, str(script)],
        check=True,
        capture_output=True,
        text=True,
        timeout=20,
    )
    result = json.loads(completed.stdout)
    assert result["reader_process_distinct"] is True
    assert result["reader_snapshot"] == "seed-2"
    assert result["writer_snapshot"] == "new-generation"
    assert result["first_busy"] == 1
    assert result["first_log_frames"] > result["first_checkpointed_frames"]
    assert result["wal_preserved_during_busy"] is True
    assert result["retry_busy"] == 0
    assert result["retry_log_frames"] == 0
    assert result["retry_checkpointed_frames"] == 0
    assert result["wal_truncated_after_reader_exit"] is True
