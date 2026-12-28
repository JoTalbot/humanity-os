"""Regression coverage for the standard-library SQLite backup churn probe."""
from __future__ import annotations

from benchmarks.probe_sqlite_online_backup_writer_churn import run_probe


def test_online_backup_remains_consistent_during_committed_wal_writes() -> None:
    result = run_probe(rows=1_000, pages=1, writer_commits=1)

    assert result["committed_writer_transactions"] == 1
    assert result["progress_callbacks"] > 0
    assert result["backup_integrity"] == "ok"
    assert result["backup_row_count_is_consistent"] is True
    assert result["backup_contains_all_pre_completion_commits"] is True
    assert result["seed_rows"] <= result["backup_rows"] <= result["source_rows_after_backup"]


def test_probe_rejects_invalid_workload_parameters() -> None:
    import pytest

    with pytest.raises(ValueError, match="rows/pages"):
        run_probe(rows=0)
    with pytest.raises(ValueError, match="rows/pages"):
        run_probe(pages=0)
    with pytest.raises(ValueError, match="writer_commits"):
        run_probe(writer_commits=-1)


def test_large_backup_batches_do_not_schedule_post_completion_writes() -> None:
    result = run_probe(rows=1_000, pages=16, writer_commits=1)

    assert result["committed_writer_transactions"] == 0
    assert result["backup_rows"] == result["seed_rows"]
    assert result["backup_contains_all_pre_completion_commits"] is True
