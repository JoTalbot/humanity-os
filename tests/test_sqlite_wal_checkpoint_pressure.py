"""Contract checks for the WAL checkpoint-pressure research probe."""
from __future__ import annotations

import pytest

from benchmarks.probe_sqlite_wal_checkpoint_pressure import run_probe


def test_long_reader_blocks_truncate_until_snapshot_is_released() -> None:
    result = run_probe(writer_batches=3, batch_size=12, payload_bytes=32)

    assert result["result"] == "PASS"
    assert result["reader_snapshot_rows"] == 12
    assert result["final_rows"] == 48
    assert result["pinned_checkpoint"]["busy"] != 0
    assert result["released_checkpoint"]["busy"] == 0
    assert result["reader_release_unblocked_truncate"] is True


@pytest.mark.parametrize(
    ("writer_batches", "batch_size", "payload_bytes"),
    [(0, 1, 1), (1, 0, 1), (1, 1, 0)],
)
def test_probe_rejects_non_positive_workload(
    writer_batches: int, batch_size: int, payload_bytes: int
) -> None:
    with pytest.raises(ValueError, match="must be positive"):
        run_probe(
            writer_batches=writer_batches,
            batch_size=batch_size,
            payload_bytes=payload_bytes,
        )
