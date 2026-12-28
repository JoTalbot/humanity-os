"""Regression contract for staggered SQLite WAL readers and checkpoints."""
from __future__ import annotations

from benchmarks.probe_sqlite_wal_multi_reader_starvation import run_probe


def test_staggered_readers_block_truncate_until_the_last_reader_exits():
    result = run_probe()

    assert result["result"] == "PASS"
    assert result["reader_processes_distinct"] is True
    assert result["reader_one_snapshot"] == "generation-1"
    assert result["reader_two_snapshot"] == "generation-2"

    both = result["with_both_readers"]
    assert both["busy"] == 1
    assert both["checkpointed_frames"] < both["log_frames"]

    oldest_exited = result["after_oldest_reader_exits"]
    assert oldest_exited["busy"] == 1
    assert oldest_exited["checkpointed_frames"] < oldest_exited["log_frames"]

    passive = result["passive_with_newer_reader"]
    assert passive["busy"] == 0
    assert passive["checkpointed_frames"] < passive["log_frames"]
    assert passive["wal_bytes"] > 0

    final = result["after_all_readers_exit"]
    assert final["busy"] == 0
    assert final["log_frames"] == 0
    assert final["checkpointed_frames"] == 0
    assert final["wal_bytes"] == 0
