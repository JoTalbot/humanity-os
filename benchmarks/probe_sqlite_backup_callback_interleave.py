"""Deterministically interleave a WAL writer commit with SQLite online backup.

This is a research probe, not a production backup implementation or SLO test.
Run with: python benchmarks/probe_sqlite_backup_callback_interleave.py
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path
from typing import Any


def run_probe(
    *,
    seed_rows: int = 2_000,
    writer_rows: int = 200,
    payload_bytes: int = 256,
    pages_per_step: int = 1,
) -> dict[str, Any]:
    """Commit one complete writer batch from the backup progress callback."""
    for name, value in (
        ("seed_rows", seed_rows),
        ("writer_rows", writer_rows),
        ("payload_bytes", payload_bytes),
        ("pages_per_step", pages_per_step),
    ):
        if type(value) is not int or value < 1:
            raise ValueError(f"invalid_{name}")

    with tempfile.TemporaryDirectory(prefix="humanity-os-backup-callback-") as directory:
        root = Path(directory)
        source_path = root / "source.sqlite"
        backup_path = root / "snapshot.sqlite"
        payload = "s" * payload_bytes

        with closing(sqlite3.connect(source_path)) as database:
            database.execute("PRAGMA journal_mode = WAL")
            database.execute("PRAGMA foreign_keys = ON")
            database.executescript(
                """
                CREATE TABLE generation (
                    singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
                    value INTEGER NOT NULL CHECK (value >= 0)
                );
                INSERT INTO generation VALUES (1, 0);
                CREATE TABLE batches (
                    batch_id INTEGER PRIMARY KEY,
                    expected_rows INTEGER NOT NULL CHECK (expected_rows > 0)
                );
                CREATE TABLE records (
                    batch_id INTEGER NOT NULL REFERENCES batches(batch_id),
                    ordinal INTEGER NOT NULL,
                    payload TEXT NOT NULL,
                    PRIMARY KEY (batch_id, ordinal)
                );
                """
            )
            database.execute("INSERT INTO batches VALUES (0, ?)", (seed_rows,))
            database.executemany(
                "INSERT INTO records VALUES (0, ?, ?)",
                ((ordinal, payload) for ordinal in range(seed_rows)),
            )
            database.commit()

        with (
            closing(sqlite3.connect(source_path, timeout=10)) as source,
            closing(sqlite3.connect(source_path, timeout=10)) as writer,
            closing(sqlite3.connect(backup_path, timeout=10)) as target,
        ):
            source.execute("PRAGMA busy_timeout = 10000")
            writer.execute("PRAGMA busy_timeout = 10000")
            writer.execute("PRAGMA foreign_keys = ON")
            callback_count = 0
            writer_committed = False

            def progress(_status: int, _remaining: int, _total: int) -> None:
                nonlocal callback_count, writer_committed
                callback_count += 1
                if writer_committed:
                    return
                writer.execute("BEGIN IMMEDIATE")
                try:
                    writer.execute(
                        "INSERT INTO batches(batch_id, expected_rows) VALUES (1, ?)",
                        (writer_rows,),
                    )
                    writer.executemany(
                        "INSERT INTO records(batch_id, ordinal, payload) VALUES (1, ?, ?)",
                        ((ordinal, "w" * payload_bytes) for ordinal in range(writer_rows)),
                    )
                    writer.execute("UPDATE generation SET value = 1 WHERE singleton = 1")
                    writer.commit()
                    writer_committed = True
                except Exception:
                    writer.rollback()
                    raise

            source.backup(
                target,
                pages=pages_per_step,
                progress=progress,
                sleep=0.001,
            )
            integrity = target.execute("PRAGMA integrity_check").fetchone()[0]
            foreign_key_errors = target.execute("PRAGMA foreign_key_check").fetchall()
            snapshot_generation = target.execute(
                "SELECT value FROM generation WHERE singleton = 1"
            ).fetchone()[0]
            markers = dict(
                target.execute("SELECT batch_id, expected_rows FROM batches").fetchall()
            )
            counts = dict(
                target.execute(
                    "SELECT batch_id, COUNT(*) FROM records GROUP BY batch_id"
                ).fetchall()
            )

        if not writer_committed or callback_count < 1:
            raise AssertionError("writer_commit_was_not_interleaved")
        if integrity != "ok":
            raise AssertionError(f"integrity_check_failed:{integrity}")
        if foreign_key_errors:
            raise AssertionError(f"foreign_key_check_failed:{foreign_key_errors[:3]}")
        if set(markers) != set(counts):
            raise AssertionError("snapshot_batch_marker_record_mismatch")
        for batch_id, expected_rows in markers.items():
            if counts[batch_id] != expected_rows:
                raise AssertionError(f"partial_batch:{batch_id}")

        generation_matches = snapshot_generation == int(1 in markers)
        if not generation_matches:
            raise AssertionError("snapshot_generation_batch_parity_failed")

        return {
            "result": "PASS",
            "sqlite_version": sqlite3.sqlite_version,
            "journal_mode": "WAL",
            "seed_rows": seed_rows,
            "writer_rows": writer_rows,
            "payload_bytes": payload_bytes,
            "pages_per_step": pages_per_step,
            "backup_progress_callbacks": callback_count,
            "writer_commit_during_backup": writer_committed,
            "snapshot_generation": snapshot_generation,
            "snapshot_rows": sum(counts.values()),
            "snapshot_contains_interleaved_batch": 1 in markers,
            "snapshot_integrity_check": integrity,
            "snapshot_foreign_key_errors": len(foreign_key_errors),
            "transaction_boundary_invariant": True,
        }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed-rows", type=int, default=2_000)
    parser.add_argument("--writer-rows", type=int, default=200)
    parser.add_argument("--payload-bytes", type=int, default=256)
    parser.add_argument("--pages-per-step", type=int, default=1)
    args = parser.parse_args()
    try:
        result = run_probe(
            seed_rows=args.seed_rows,
            writer_rows=args.writer_rows,
            payload_bytes=args.payload_bytes,
            pages_per_step=args.pages_per_step,
        )
    except (AssertionError, OSError, sqlite3.Error, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
