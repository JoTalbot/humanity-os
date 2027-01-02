"""Probe SQLite WAL checkpoint starvation caused by a pinned read snapshot.

Uses only the Python standard library. This is a diagnostic benchmark, not a
production tuning recommendation.
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import tempfile
import time
from pathlib import Path


def checkpoint(connection: sqlite3.Connection, mode: str) -> dict[str, int]:
    busy, log_frames, checkpointed_frames = connection.execute(
        f"PRAGMA wal_checkpoint({mode})"
    ).fetchone()
    return {
        "busy": int(busy),
        "log_frames": int(log_frames),
        "checkpointed_frames": int(checkpointed_frames),
    }


def wal_bytes(database: Path) -> int:
    wal = Path(f"{database}-wal")
    return wal.stat().st_size if wal.exists() else 0


def run_case(*, hold_reader: bool, batches: int, rows_per_batch: int) -> dict:
    with tempfile.TemporaryDirectory(prefix="humanity-os-wal-") as directory:
        database = Path(directory) / "probe.sqlite3"
        writer = sqlite3.connect(database, timeout=5.0)
        writer.execute("PRAGMA journal_mode=WAL")
        writer.execute("PRAGMA synchronous=NORMAL")
        writer.execute("PRAGMA wal_autocheckpoint=0")
        writer.execute(
            "CREATE TABLE events (id INTEGER PRIMARY KEY, payload BLOB NOT NULL)"
        )
        writer.commit()

        reader = sqlite3.connect(database, timeout=5.0)
        reader.execute("BEGIN")
        reader.execute("SELECT COUNT(*) FROM events").fetchone()

        batch_durations_ms: list[float] = []
        for batch in range(batches):
            started = time.perf_counter()
            writer.execute("BEGIN IMMEDIATE")
            rows = [
                (f"batch={batch};row={row}".encode() * 32,)
                for row in range(rows_per_batch)
            ]
            writer.executemany("INSERT INTO events(payload) VALUES (?)", rows)
            writer.commit()
            batch_durations_ms.append((time.perf_counter() - started) * 1000)

        reader_snapshot_count = reader.execute(
            "SELECT COUNT(*) FROM events"
        ).fetchone()[0]
        if not hold_reader:
            reader.commit()
            reader.close()

        wal_size_before_passive_checkpoint = wal_bytes(database)
        passive_checkpoint = checkpoint(writer, "PASSIVE")
        wal_size_after_passive_checkpoint = wal_bytes(database)
        if hold_reader:
            reader.commit()
            reader.close()
        truncate_checkpoint = checkpoint(writer, "TRUNCATE")
        wal_size_after_truncate = wal_bytes(database)
        final_count = writer.execute("SELECT COUNT(*) FROM events").fetchone()[0]
        writer.close()

        ordered = sorted(batch_durations_ms)
        return {
            "reader_held_during_writes": hold_reader,
            "batches": batches,
            "rows_per_batch": rows_per_batch,
            "reader_snapshot_count": reader_snapshot_count,
            "final_row_count": final_count,
            "wal_bytes_before_passive_checkpoint": wal_size_before_passive_checkpoint,
            "passive_checkpoint": passive_checkpoint,
            "wal_bytes_after_passive_checkpoint": wal_size_after_passive_checkpoint,
            "truncate_checkpoint_after_reader_release": truncate_checkpoint,
            "wal_bytes_after_truncate": wal_size_after_truncate,
            "writer_batch_ms_p50": round(ordered[len(ordered) // 2], 3),
            "writer_batch_ms_max": round(max(batch_durations_ms), 3),
        }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--batches", type=int, default=40)
    parser.add_argument("--rows-per-batch", type=int, default=100)
    args = parser.parse_args()
    if args.batches < 1 or args.rows_per_batch < 1:
        parser.error("batches and rows-per-batch must be positive")

    print(
        json.dumps(
            {
                "sqlite_version": sqlite3.sqlite_version,
                "held_reader": run_case(
                    hold_reader=True,
                    batches=args.batches,
                    rows_per_batch=args.rows_per_batch,
                ),
                "reader_released_before_checkpoint": run_case(
                    hold_reader=False,
                    batches=args.batches,
                    rows_per_batch=args.rows_per_batch,
                ),
            },
            indent=2,
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    main()
