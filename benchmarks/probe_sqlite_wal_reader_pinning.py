"""Measure how a long-lived SQLite WAL reader affects checkpoint progress.

This is an isolated synthetic probe. It never opens a project database.
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import statistics
import tempfile
import time
from pathlib import Path


def run_probe(seed_rows: int, batches: int, batch_size: int) -> dict[str, object]:
    with tempfile.TemporaryDirectory(prefix="humanity-os-wal-reader-") as directory:
        database = Path(directory) / "probe.sqlite3"
        writer = sqlite3.connect(database, timeout=5)
        reader: sqlite3.Connection | None = None
        try:
            writer.execute("PRAGMA journal_mode=WAL")
            writer.execute("PRAGMA wal_autocheckpoint=0")
            writer.execute(
                "CREATE TABLE records (id INTEGER PRIMARY KEY, payload BLOB NOT NULL)"
            )
            writer.executemany(
                "INSERT INTO records(payload) VALUES (?)",
                [(b"s" * 1024,) for _ in range(seed_rows)],
            )
            writer.commit()

            reader = sqlite3.connect(database, timeout=5)
            reader.execute("BEGIN")
            reader_snapshot_before = reader.execute(
                "SELECT COUNT(*) FROM records"
            ).fetchone()[0]

            commit_ms: list[float] = []
            for _ in range(batches):
                started = time.perf_counter()
                writer.executemany(
                    "INSERT INTO records(payload) VALUES (?)",
                    [(b"w" * 1024,) for _ in range(batch_size)],
                )
                writer.commit()
                commit_ms.append((time.perf_counter() - started) * 1000)

            wal_path = Path(f"{database}-wal")
            wal_bytes_before = wal_path.stat().st_size if wal_path.exists() else 0
            passive_checkpoint = writer.execute(
                "PRAGMA wal_checkpoint(PASSIVE)"
            ).fetchone()
            wal_bytes_after_passive = (
                wal_path.stat().st_size if wal_path.exists() else 0
            )
            reader_snapshot_during = reader.execute(
                "SELECT COUNT(*) FROM records"
            ).fetchone()[0]

            reader.execute("COMMIT")
            truncate_checkpoint = writer.execute(
                "PRAGMA wal_checkpoint(TRUNCATE)"
            ).fetchone()
            wal_bytes_after_release = (
                wal_path.stat().st_size if wal_path.exists() else 0
            )
            final_rows = writer.execute(
                "SELECT COUNT(*) FROM records"
            ).fetchone()[0]

            ordered = sorted(commit_ms)
            p95_index = max(0, min(len(ordered) - 1, int(0.95 * (len(ordered) - 1))))
            return {
                "seed_rows": seed_rows,
                "writer_batches": batches,
                "batch_size": batch_size,
                "reader_snapshot_before": reader_snapshot_before,
                "reader_snapshot_during": reader_snapshot_during,
                "final_rows": final_rows,
                "wal_bytes_before_checkpoint": wal_bytes_before,
                "wal_bytes_after_passive": wal_bytes_after_passive,
                "passive_checkpoint_tuple": passive_checkpoint,
                "truncate_checkpoint_tuple": truncate_checkpoint,
                "wal_bytes_after_reader_release": wal_bytes_after_release,
                "writer_commit_ms_p50": round(statistics.median(commit_ms), 3),
                "writer_commit_ms_p95": round(ordered[p95_index], 3),
            }
        finally:
            if reader is not None:
                reader.close()
            writer.close()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed-rows", type=int, default=5000)
    parser.add_argument("--batches", type=int, default=20)
    parser.add_argument("--batch-size", type=int, default=250)
    args = parser.parse_args()
    if min(args.seed_rows, args.batches, args.batch_size) < 1:
        parser.error("all workload sizes must be positive")
    print(
        json.dumps(
            run_probe(args.seed_rows, args.batches, args.batch_size),
            indent=2,
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    main()
