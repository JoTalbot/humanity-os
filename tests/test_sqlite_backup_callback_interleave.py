from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path


PROBE = (
    Path(__file__).resolve().parents[1]
    / "benchmarks"
    / "probe_sqlite_backup_callback_interleave.py"
)


def test_online_backup_preserves_transaction_boundary_during_writer_commit() -> None:
    for pages_per_step in (1, 8):
        completed = subprocess.run(
            [
                sys.executable,
                str(PROBE),
                "--seed-rows",
                "1200",
                "--writer-rows",
                "80",
                "--payload-bytes",
                "128",
                "--pages-per-step",
                str(pages_per_step),
            ],
            check=True,
            capture_output=True,
            text=True,
        )

        result = json.loads(completed.stdout)
        assert result["result"] == "PASS"
        assert result["backup_progress_callbacks"] >= 1
        assert result["writer_commit_during_backup"] is True
        assert result["snapshot_integrity_check"] == "ok"
        assert result["snapshot_foreign_key_errors"] == 0
        assert result["transaction_boundary_invariant"] is True
        assert result["snapshot_generation"] == int(
            result["snapshot_contains_interleaved_batch"]
        )
