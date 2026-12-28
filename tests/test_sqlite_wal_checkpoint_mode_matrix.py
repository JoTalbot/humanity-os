"""Shape and cleanup invariants for the WAL checkpoint-mode characterization."""
from __future__ import annotations

from benchmarks.probe_sqlite_wal_checkpoint_mode_matrix import MODES, run_probe


def test_checkpoint_mode_matrix_reports_each_mode_and_releases_wal() -> None:
    result = run_probe()

    assert result["result"] == "CHARACTERIZATION"
    assert result["sqlite_version"]
    assert [case["mode"] for case in result["cases"]] == list(MODES)

    for case in result["cases"]:
        assert case["pinned_snapshot_value"] == "before-reader"
        for stage in ("while_reader_pinned", "after_reader_release"):
            checkpoint = case[stage]
            assert checkpoint["busy"] in (0, 1)
            assert checkpoint["log_frames"] >= 0
            assert checkpoint["checkpointed_frames"] >= 0
            assert checkpoint["wal_bytes"] >= 0

        final = case["after_reader_release"]
        assert final["busy"] == 0
        assert final["log_frames"] == 0
        assert final["checkpointed_frames"] == 0
        assert final["wal_bytes"] == 0
