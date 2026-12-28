"""Contract checks for the backup-reader validation-cost research probe."""
from __future__ import annotations

from benchmarks.probe_sqlite_backup_reader_validation_cost import measure


def test_reader_validation_probe_reports_consistent_nonnegative_measurements():
    result = measure(1)

    assert result["requested_mib"] == 1
    assert result["generation_bytes"] >= 1024 * 1024
    assert result["rows"] == 1
    assert result["raw_open_seconds"] >= 0
    assert result["validated_open_seconds"] >= 0
