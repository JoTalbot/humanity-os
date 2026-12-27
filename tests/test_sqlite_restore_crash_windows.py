"""Regression contract for abrupt process termination around SQLite restore replace."""
from __future__ import annotations

from benchmarks.probe_sqlite_restore_crash_windows import run_probe


def test_restore_process_crash_windows_preserve_old_or_new_database_and_safety_copy() -> None:
    result = run_probe()

    assert result["result"] == "PASS"
    assert result["before_replace"]["active_titles"] == ["old-generation"]
    assert result["before_replace"]["integrity_check"] == "ok"
    assert result["before_replace"]["safety_backup_record_count"] == 1
    assert result["before_replace"]["safety_backup_titles"] == ["old-generation"]
    assert result["before_replace"]["abandoned_stage_count"] == 1
    assert result["after_replace"]["active_titles"] == ["new-generation"]
    assert result["after_replace"]["integrity_check"] == "ok"
    assert result["after_replace"]["safety_backup_record_count"] == 1
    assert result["after_replace"]["safety_backup_titles"] == ["old-generation"]
    assert result["after_replace"]["abandoned_stage_count"] == 0
