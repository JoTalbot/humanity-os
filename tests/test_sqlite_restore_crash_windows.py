"""Regression contract for abrupt process termination around SQLite restore replace."""
from __future__ import annotations

from benchmarks.probe_sqlite_restore_crash_windows import run_probe


def test_restore_process_crash_windows_preserve_old_or_new_database_and_safety_copy() -> None:
    result = run_probe()

    assert result["result"] == "PASS"
    assert set(result) == {
        "after_checkpoint",
        "after_sidecar_cleanup",
        "before_replace",
        "after_replace",
        "after_staged_initialise",
        "result",
    }
    for phase in ("after_checkpoint", "after_sidecar_cleanup", "before_replace", "after_staged_initialise"):
        assert result[phase]["active_titles"] == ["old-generation"]
        assert result[phase]["expected_title"] == "old-generation"
        assert result[phase]["abandoned_stage_count"] == 1
        assert result[phase]["integrity_check"] == "ok"
    for phase in ("after_replace",):
        assert result[phase]["active_titles"] == ["new-generation"]
        assert result[phase]["expected_title"] == "new-generation"
        assert result[phase]["abandoned_stage_count"] == 0
        assert result[phase]["integrity_check"] == "ok"
    for observation in result.values():
        if isinstance(observation, dict):
            assert observation["safety_backup_record_count"] == 1
            assert observation["safety_backup_titles"] == ["old-generation"]
