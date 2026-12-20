#!/usr/bin/env python3
"""Measure WAL checkpoint retention with staggered overlapping readers.

This is a deterministic SQLite lifecycle experiment, not a production load test.
"""
from __future__ import annotations

import sqlite3
import statistics
import tempfile
import time
from pathlib import Path


def open_reader(database: Path) -> tuple[sqlite3.Connection, int]:
    connection = sqlite3.connect(database, timeout=3)
    connection.execute("PRAGMA query_only = ON")
    connection.execute("BEGIN")
    snapshot_rows = connection.execute(
        "SELECT COUNT(*) FROM events"
    ).fetchone()[0]
    return connection, snapshot_rows


def commit_rows(
    writer: sqlite3.Connection, first: int, count: int
) -> list[float]:
    latencies_ms: list[float] = []
    for index in range(first, first + count):
        started = time.perf_counter()
        writer.execute(
            "INSERT INTO events(payload) VALUES (?)", (f"event-{index}",)
        )
        writer.commit()
        latencies_ms.append((time.perf_counter() - started) * 1000)
    return latencies_ms


def main() -> None:
    batch_size = 16
    with tempfile.TemporaryDirectory(prefix="humanity-os-wal-overlap-") as directory:
        database = Path(directory) / "overlapping-readers.db"
        setup = sqlite3.connect(database)
        mode = setup.execute("PRAGMA journal_mode=WAL").fetchone()[0]
        if str(mode).lower() != "wal":
            raise RuntimeError(f"WAL mode unavailable: {mode!r}")
        setup.execute(
            "CREATE TABLE events (id INTEGER PRIMARY KEY, payload TEXT NOT NULL)"
        )
        setup.commit()
        setup.close()

        writer = sqlite3.connect(database, timeout=3)
        oldest: sqlite3.Connection | None = None
        newer: sqlite3.Connection | None = None
        try:
            oldest, oldest_snapshot = open_reader(database)
            latency_samples = commit_rows(writer, 0, batch_size)

            newer, newer_snapshot = open_reader(database)
            latency_samples.extend(commit_rows(writer, batch_size, batch_size))

            both_active = writer.execute(
                "PRAGMA wal_checkpoint(PASSIVE)"
            ).fetchone()
            oldest_still_sees = oldest.execute(
                "SELECT COUNT(*) FROM events"
            ).fetchone()[0]
            newer_still_sees = newer.execute(
                "SELECT COUNT(*) FROM events"
            ).fetchone()[0]

            oldest.rollback()
            oldest.close()
            oldest = None
            newer_only = writer.execute(
                "PRAGMA wal_checkpoint(PASSIVE)"
            ).fetchone()

            latency_samples.extend(
                commit_rows(writer, 2 * batch_size, batch_size)
            )
            newer_after_writes = newer.execute(
                "SELECT COUNT(*) FROM events"
            ).fetchone()[0]
            newer_pins_tail = writer.execute(
                "PRAGMA wal_checkpoint(PASSIVE)"
            ).fetchone()

            wal_path = Path(f"{database}-wal")
            wal_bytes = wal_path.stat().st_size if wal_path.exists() else 0

            assert oldest_snapshot == 0
            assert newer_snapshot == batch_size
            assert oldest_still_sees == 0
            assert newer_still_sees == batch_size
            assert both_active[1] > both_active[2], both_active
            assert newer_only[2] > both_active[2], (both_active, newer_only)
            assert newer_only[1] > newer_only[2], newer_only
            assert newer_after_writes == batch_size
            assert newer_pins_tail[1] > newer_pins_tail[2], newer_pins_tail
            assert wal_bytes > 0

            newer.rollback()
            newer.close()
            newer = None
            released = writer.execute(
                "PRAGMA wal_checkpoint(TRUNCATE)"
            ).fetchone()
            assert released[1] == 0 and released[2] == 0, released

            fresh = sqlite3.connect(database)
            final_rows = fresh.execute(
                "SELECT COUNT(*) FROM events"
            ).fetchone()[0]
            fresh.close()
            assert final_rows == 3 * batch_size

            print(
                "PASS: oldest overlapping reader controls checkpoint floor; "
                "checkpoint advances after it exits, then completes after all readers exit"
            )
            print(
                f"reader_snapshots={oldest_snapshot},{newer_snapshot}; "
                f"committed_rows={final_rows}; "
                f"checkpoint_both_active(busy,log,checkpointed)={both_active}; "
                f"checkpoint_newer_only={newer_only}; "
                f"checkpoint_newer_pins_tail={newer_pins_tail}; "
                f"checkpoint_after_all_exit={released}; wal_bytes={wal_bytes}"
            )
            print(
                f"writer_commit_ms_median={statistics.median(latency_samples):.3f}; "
                f"writer_commit_ms_max={max(latency_samples):.3f}; "
                f"commits={len(latency_samples)}"
            )
        finally:
            if oldest is not None:
                oldest.close()
            if newer is not None:
                newer.close()
            writer.close()


if __name__ == "__main__":
    main()
