"""Measure SQLite WAL auto-checkpoint behavior with and without a pinned reader.

Run from the repository root:
    python benchmarks/probe_sqlite_wal_autocheckpoint.py --repeats 5

The probe uses only disposable temporary databases and the Python standard library.
It never opens the application's configured database or changes application policy.
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import tempfile
from pathlib import Path


def _wal_bytes(database: Path) -> int:
    wal_path = Path(f"{database}-wal")
    return wal_path.stat().st_size if wal_path.exists() else 0


def run_scenario(
    *,
    hold_reader: bool,
    batches: int,
    rows_per_batch: int,
    payload_bytes: int,
    autocheckpoint_pages: int,
) -> dict[str, object]:
    with tempfile.TemporaryDirectory(prefix="humanity-wal-autocheckpoint-") as temporary:
        database = Path(temporary) / "probe.sqlite3"
        writer = sqlite3.connect(database, timeout=5.0)
        writer.execute("PRAGMA journal_mode=WAL")
        writer.execute("PRAGMA synchronous=NORMAL")
        writer.execute(f"PRAGMA wal_autocheckpoint={autocheckpoint_pages}")
        writer.execute(
            "CREATE TABLE sample (id INTEGER PRIMARY KEY, payload BLOB NOT NULL)"
        )
        writer.commit()
        writer.execute("PRAGMA wal_checkpoint(TRUNCATE)")

        reader = sqlite3.connect(database, timeout=5.0)
        if hold_reader:
            reader.execute("BEGIN")
            reader.execute("SELECT COUNT(*) FROM sample").fetchone()

        payload = b"x" * payload_bytes
        expected_rows = batches * rows_per_batch
        peak_wal_bytes = 0
        for _ in range(batches):
            writer.executemany(
                "INSERT INTO sample(payload) VALUES (?)",
                ((payload,) for _ in range(rows_per_batch)),
            )
            writer.commit()
            peak_wal_bytes = max(peak_wal_bytes, _wal_bytes(database))

        checkpoint_while_reader_open = tuple(
            writer.execute("PRAGMA wal_checkpoint(PASSIVE)").fetchone()
        )
        wal_bytes_before_release = _wal_bytes(database)

        reader.rollback()
        reader.close()
        checkpoint_after_release = tuple(
            writer.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
        )
        wal_bytes_after_truncate = _wal_bytes(database)
        actual_rows = writer.execute("SELECT COUNT(*) FROM sample").fetchone()[0]
        writer.close()

        if actual_rows != expected_rows:
            raise RuntimeError(
                f"row-count mismatch: expected {expected_rows}, got {actual_rows}"
            )
        if checkpoint_after_release != (0, 0, 0):
            raise RuntimeError(
                f"TRUNCATE checkpoint did not complete: {checkpoint_after_release}"
            )
        if wal_bytes_after_truncate != 0:
            raise RuntimeError(
                f"WAL was not truncated: {wal_bytes_after_truncate} bytes remain"
            )

        return {
            "pinned_reader": hold_reader,
            "rows_verified": actual_rows,
            "batches": batches,
            "rows_per_batch": rows_per_batch,
            "payload_bytes": payload_bytes,
            "autocheckpoint_pages": autocheckpoint_pages,
            "peak_wal_bytes": peak_wal_bytes,
            "wal_bytes_before_reader_release": wal_bytes_before_release,
            "checkpoint_while_reader_open": checkpoint_while_reader_open,
            "checkpoint_after_reader_release": checkpoint_after_release,
            "wal_bytes_after_truncate": wal_bytes_after_truncate,
        }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repeats", type=int, default=5)
    parser.add_argument("--batches", type=int, default=120)
    parser.add_argument("--rows-per-batch", type=int, default=20)
    parser.add_argument("--payload-bytes", type=int, default=2048)
    parser.add_argument("--autocheckpoint-pages", type=int, default=50)
    args = parser.parse_args()
    if min(
        args.repeats,
        args.batches,
        args.rows_per_batch,
        args.payload_bytes,
        args.autocheckpoint_pages,
    ) < 1:
        parser.error("all numeric arguments must be positive")

    observations = {
        "idle_reader": [
            run_scenario(
                hold_reader=False,
                batches=args.batches,
                rows_per_batch=args.rows_per_batch,
                payload_bytes=args.payload_bytes,
                autocheckpoint_pages=args.autocheckpoint_pages,
            )
            for _ in range(args.repeats)
        ],
        "pinned_reader": [
            run_scenario(
                hold_reader=True,
                batches=args.batches,
                rows_per_batch=args.rows_per_batch,
                payload_bytes=args.payload_bytes,
                autocheckpoint_pages=args.autocheckpoint_pages,
            )
            for _ in range(args.repeats)
        ],
    }
    print(
        json.dumps(
            {
                "sqlite_version": sqlite3.sqlite_version,
                "repeats_per_scenario": args.repeats,
                "observations": observations,
                "interpretation": (
                    "synthetic temporary-database result; WAL bytes are allocation "
                    "size, while checkpoint tuples report frame progress"
                ),
            },
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
