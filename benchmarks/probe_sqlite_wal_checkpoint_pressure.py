"""Probe WAL checkpoint progress while a long-lived reader pins a snapshot.

Run with: python benchmarks/probe_sqlite_wal_checkpoint_pressure.py
This is a synthetic local-filesystem experiment, not a production workload test.
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path


def run_probe(*, writer_batches: int = 20, batch_size: int = 100, payload_bytes: int = 512) -> dict[str, object]:
    if min(writer_batches, batch_size, payload_bytes) < 1:
        raise ValueError("writer_batches, batch_size, and payload_bytes must be positive")

    with tempfile.TemporaryDirectory(prefix="humanity-os-wal-checkpoint-") as temporary:
        database = Path(temporary) / "probe.sqlite"
        payload = "x" * payload_bytes
        with closing(sqlite3.connect(database)) as setup, setup:
            setup.execute("PRAGMA journal_mode=WAL")
            setup.execute("PRAGMA wal_autocheckpoint=0")
            setup.execute("CREATE TABLE records (id INTEGER PRIMARY KEY, payload TEXT NOT NULL)")
            setup.executemany(
                "INSERT INTO records(payload) VALUES (?)",
                ((payload,) for _ in range(batch_size)),
            )

        reader = sqlite3.connect(database, isolation_level=None, timeout=5)
        reader.execute("BEGIN")
        pinned_count = reader.execute("SELECT COUNT(*) FROM records").fetchone()[0]

        with closing(sqlite3.connect(database, timeout=5)) as writer:
            writer.execute("PRAGMA busy_timeout=5000")
            for _ in range(writer_batches):
                with writer:
                    writer.executemany(
                        "INSERT INTO records(payload) VALUES (?)",
                        ((payload,) for _ in range(batch_size)),
                    )

        wal_path = Path(f"{database}-wal")
        wal_bytes_before = wal_path.stat().st_size if wal_path.exists() else 0
        with closing(sqlite3.connect(database, timeout=5)) as checkpoint:
            checkpoint.execute("PRAGMA busy_timeout=5000")
            pinned_checkpoint = tuple(checkpoint.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone())

        reader.execute("ROLLBACK")
        reader.close()

        with closing(sqlite3.connect(database, timeout=5)) as checkpoint:
            released_checkpoint = tuple(
                checkpoint.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
            )
            final_count = checkpoint.execute("SELECT COUNT(*) FROM records").fetchone()[0]

        if pinned_count != batch_size:
            raise AssertionError(f"reader snapshot changed unexpectedly: {pinned_count}")
        if pinned_checkpoint[0] == 0:
            raise AssertionError(
                "TRUNCATE checkpoint unexpectedly completed while the read snapshot was pinned"
            )
        if released_checkpoint[0] != 0:
            raise AssertionError(f"checkpoint did not complete after reader release: {released_checkpoint}")
        expected_count = batch_size * (writer_batches + 1)
        if final_count != expected_count:
            raise AssertionError(f"row count mismatch: expected {expected_count}, got {final_count}")

        return {
            "result": "PASS",
            "sqlite_version": sqlite3.sqlite_version,
            "journal_mode": "WAL",
            "writer_batches": writer_batches,
            "batch_size": batch_size,
            "payload_bytes": payload_bytes,
            "reader_snapshot_rows": pinned_count,
            "final_rows": final_count,
            "wal_bytes_before_checkpoint": wal_bytes_before,
            "pinned_checkpoint": {
                "busy": pinned_checkpoint[0],
                "log_frames": pinned_checkpoint[1],
                "checkpointed_frames": pinned_checkpoint[2],
            },
            "released_checkpoint": {
                "busy": released_checkpoint[0],
                "log_frames": released_checkpoint[1],
                "checkpointed_frames": released_checkpoint[2],
            },
            "reader_release_unblocked_truncate": True,
        }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--writer-batches", type=int, default=20)
    parser.add_argument("--batch-size", type=int, default=100)
    parser.add_argument("--payload-bytes", type=int, default=512)
    args = parser.parse_args()
    try:
        result = run_probe(
            writer_batches=args.writer_batches,
            batch_size=args.batch_size,
            payload_bytes=args.payload_bytes,
        )
    except ValueError as error:
        parser.error(str(error))
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
