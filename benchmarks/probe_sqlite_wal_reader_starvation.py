"""Probe WAL growth when automatic checkpoints meet a pinned reader.

Run: python benchmarks/probe_sqlite_wal_reader_starvation.py
Only the Python standard library is required.
"""
from __future__ import annotations

import json
import os
import sqlite3
import tempfile
from pathlib import Path


def run_probe(*, batches: int = 6, rows_per_batch: int = 32) -> dict[str, object]:
    if batches < 2 or rows_per_batch < 1:
        raise ValueError("batches must be >= 2 and rows_per_batch must be >= 1")

    with tempfile.TemporaryDirectory(prefix="sqlite-wal-reader-starvation-") as directory:
        database = Path(directory) / "probe.sqlite"
        writer = sqlite3.connect(database, timeout=0)
        writer.execute("PRAGMA journal_mode=WAL")
        writer.execute("PRAGMA wal_autocheckpoint=8")
        writer.execute("CREATE TABLE payload (value BLOB NOT NULL)")
        writer.commit()

        reader = sqlite3.connect(database, timeout=0)
        reader.execute("BEGIN")
        reader.execute("SELECT count(*) FROM payload").fetchone()

        wal_path = Path(f"{database}-wal")
        wal_sizes: list[int] = []
        checkpoint_progress: list[dict[str, int]] = []
        for _ in range(batches):
            writer.executemany(
                "INSERT INTO payload VALUES (?)",
                [(b"x" * 4096,) for _ in range(rows_per_batch)],
            )
            writer.commit()
            wal_sizes.append(os.path.getsize(wal_path) if wal_path.exists() else 0)
            busy, log_frames, checkpointed_frames = writer.execute(
                "PRAGMA wal_checkpoint(PASSIVE)"
            ).fetchone()
            checkpoint_progress.append(
                {
                    "busy": busy,
                    "log_frames": log_frames,
                    "checkpointed_frames": checkpointed_frames,
                }
            )

        reader_autocheckpoint_pages = reader.execute(
            "PRAGMA wal_autocheckpoint"
        ).fetchone()[0]
        reader.rollback()
        reader.close()
        checkpoint = writer.execute("PRAGMA wal_checkpoint(PASSIVE)").fetchone()
        result = {
            "sqlite_version": sqlite3.sqlite_version,
            "writer_autocheckpoint_pages": writer.execute(
                "PRAGMA wal_autocheckpoint"
            ).fetchone()[0],
            "reader_autocheckpoint_pages": reader_autocheckpoint_pages,
            "reader_pinned_during_writes": True,
            "wal_bytes_after_each_batch": wal_sizes,
            "passive_checkpoint_after_each_batch_while_reader_pinned": (
                checkpoint_progress
            ),
            "wal_checkpoint_after_reader_release": {
                "busy": checkpoint[0],
                "log_frames": checkpoint[1],
                "checkpointed_frames": checkpoint[2],
            },
        }
        writer.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        result["wal_bytes_after_truncate"] = (
            os.path.getsize(wal_path) if wal_path.exists() else 0
        )
        writer.close()
        return result


if __name__ == "__main__":
    print(json.dumps(run_probe(), indent=2, sort_keys=True))
