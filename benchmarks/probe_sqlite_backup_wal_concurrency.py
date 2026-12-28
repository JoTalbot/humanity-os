#!/usr/bin/env python3
"""Probe online SQLite backup while independent WAL writers/checkpointers run."""

from __future__ import annotations

import argparse
import json
import os
import sqlite3
import tempfile
import threading
import time
from pathlib import Path


def run_trial(index: int, writer_batches: int, rows_per_batch: int) -> dict[str, object]:
    with tempfile.TemporaryDirectory(prefix="sqlite-backup-wal-") as directory:
        source_path = Path(directory) / "source.db"
        backup_path = Path(directory) / "backup.db"
        source = sqlite3.connect(source_path, timeout=5, isolation_level=None)
        source.execute("PRAGMA journal_mode=WAL")
        source.execute("PRAGMA wal_autocheckpoint=0")
        source.execute("CREATE TABLE records (id INTEGER PRIMARY KEY, payload BLOB NOT NULL)")
        payload = os.urandom(16_000)
        source.executemany("INSERT INTO records(payload) VALUES(?)", [(payload,)] * 120)

        stop = threading.Event()
        writer_stats = {"commits": 0, "errors": []}
        checkpoint_results: list[tuple[int, int, int]] = []

        def writer() -> None:
            connection = sqlite3.connect(source_path, timeout=5, isolation_level=None)
            try:
                for _batch in range(writer_batches):
                    if stop.is_set():
                        break
                    try:
                        connection.execute("BEGIN IMMEDIATE")
                        connection.executemany(
                            "INSERT INTO records(payload) VALUES(?)",
                            [(payload,)] * rows_per_batch,
                        )
                        connection.execute("COMMIT")
                        writer_stats["commits"] += 1
                    except Exception as exc:
                        writer_stats["errors"].append(repr(exc))
                        try:
                            connection.execute("ROLLBACK")
                        except sqlite3.Error:
                            pass
                    time.sleep(0.002)
            finally:
                connection.close()

        def checkpointer() -> None:
            connection = sqlite3.connect(source_path, timeout=5, isolation_level=None)
            try:
                while not stop.is_set():
                    try:
                        checkpoint_results.append(
                            tuple(connection.execute("PRAGMA wal_checkpoint(PASSIVE)").fetchone())
                        )
                    except sqlite3.Error as exc:
                        writer_stats["errors"].append(repr(exc))
                    time.sleep(0.002)
            finally:
                connection.close()

        writer_thread = threading.Thread(target=writer, name=f"writer-{index}")
        checkpoint_thread = threading.Thread(target=checkpointer, name=f"checkpoint-{index}")
        writer_thread.start()
        checkpoint_thread.start()
        destination = sqlite3.connect(backup_path, timeout=5, isolation_level=None)
        started = time.monotonic()
        backup_error = None
        try:
            source.backup(destination, pages=1, sleep=0.001)
        except sqlite3.Error as exc:
            backup_error = repr(exc)
        elapsed = time.monotonic() - started
        stop.set()
        writer_thread.join()
        checkpoint_thread.join()

        backup_rows = destination.execute("SELECT COUNT(*) FROM records").fetchone()[0]
        integrity = destination.execute("PRAGMA integrity_check").fetchone()[0]
        source_rows = source.execute("SELECT COUNT(*) FROM records").fetchone()[0]
        wal_path = Path(f"{source_path}-wal")
        result = {
            "trial": index,
            "sqlite_version": sqlite3.sqlite_version,
            "backup_error": backup_error,
            "elapsed_seconds": round(elapsed, 4),
            "writer_commits": writer_stats["commits"],
            "writer_errors": writer_stats["errors"],
            "checkpoint_samples": len(checkpoint_results),
            "checkpoint_busy_samples": sum(item[0] != 0 for item in checkpoint_results),
            "checkpoint_last": checkpoint_results[-1] if checkpoint_results else None,
            "backup_rows": backup_rows,
            "source_rows_after": source_rows,
            "backup_integrity": integrity,
            "wal_bytes_after": wal_path.stat().st_size if wal_path.exists() else 0,
        }
        destination.close()
        source.close()
        return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--trials", type=int, default=5)
    parser.add_argument("--writer-batches", type=int, default=20)
    parser.add_argument("--rows-per-batch", type=int, default=10)
    args = parser.parse_args()
    if args.trials < 1 or args.writer_batches < 1 or args.rows_per_batch < 1:
        parser.error("all numeric arguments must be positive")
    print(json.dumps([
        run_trial(i, args.writer_batches, args.rows_per_batch)
        for i in range(args.trials)
    ], indent=2))


if __name__ == "__main__":
    main()
