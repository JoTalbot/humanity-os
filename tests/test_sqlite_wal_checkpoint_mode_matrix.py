"""Shape, snapshot-isolation, and cleanup invariants for WAL characterization."""
from __future__ import annotations

import pytest

from benchmarks.probe_sqlite_wal_checkpoint_mode_matrix import MODES, _checkpoint, run_probe


def test_checkpoint_mode_matrix_reports_each_mode_and_releases_wal() -> None:
    result = run_probe()

    assert result["result"] == "CHARACTERIZATION"
    assert result["sqlite_version"]
    assert [case["mode"] for case in result["cases"]] == list(MODES)

    for case in result["cases"]:
        assert case["pinned_snapshot_value"] == "before-reader"
        assert case["pinned_snapshot_value_after_checkpoint"] == "before-reader"
        assert case["writer_visible_rows"] == 65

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


def test_checkpoint_mode_rejects_untrusted_pragma_fragment(tmp_path) -> None:
    import sqlite3

    connection = sqlite3.connect(tmp_path / "probe.sqlite")
    try:
        with pytest.raises(ValueError, match="unsupported_checkpoint_mode"):
            _checkpoint(connection, "PASSIVE); DROP TABLE payload; --", tmp_path / "probe.sqlite-wal")
    finally:
        connection.close()
