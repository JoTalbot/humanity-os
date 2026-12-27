"""Contract test for the disposable SQLite restore/WAL sidecar probe."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path


def test_restore_probe_exposes_stale_wal_and_reader_blocked_checkpoint() -> None:
    script = (
        Path(__file__).resolve().parents[1]
        / "benchmarks"
        / "probe_sqlite_restore_stale_wal.py"
    )
    completed = subprocess.run(
        [sys.executable, str(script)],
        check=True,
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert json.loads(completed.stdout) == {
        "reader_blocked_checkpoint_rejected": True,
        "reader_blocked_wal_preserved": True,
        "safe_observed": "new-generation",
        "safe_sidecars_absent": True,
        "unsafe_observed": "old-generation",
        "unsafe_replayed_stale_wal": True,
    }
