"""Measure WAL retention while an export-like SQLite read snapshot is held.

Run: python benchmarks/probe_sqlite_export_snapshot_wal_retention.py
This is a synthetic mechanism probe, not a production SLO.
"""
from __future__ import annotations

import argparse
import json
import pathlib
import sqlite3
import tempfile
import time
from typing import Any


TABLES = ("knowledge", "knowledge_revisions", "decisions")


def _wal_bytes(path: pathlib.Path) -> int:
    return path.stat().st_size if path.exists() else 0


def _checkpoint(connection: sqlite3.Connection, wal_path: pathlib.Path) -> dict[str, int]:
    row = connection.execute("PRAGMA wal_checkpoint(PASSIVE)").fetchone()
    if row is None or len(row) != 3:
        raise RuntimeError("checkpoint returned an invalid status row")
    busy, log_frames, checkpointed_frames = map(int, row)
    return {
        "busy": busy,
        "log_frames": log_frames,
        "checkpointed_frames": checkpointed_frames,
        "uncheckpointed_frames": max(0, log_frames - checkpointed_frames),
        "wal_bytes": _wal_bytes(wal_path),
    }


def run_case(*, hold_snapshot_during_writes: bool, batches: int = 5,
             rows_per_batch: int = 100, payload_bytes: int = 256) -> dict[str, object]:
    """Compare a held export snapshot with a released-before-write control."""
    if batches < 1 or rows_per_batch < 1 or payload_bytes < 1:
        raise ValueError("workload_dimensions_must_be_positive")

    with tempfile.TemporaryDirectory(prefix="sqlite-export-wal-retention-") as directory:
        database = pathlib.Path(directory) / "workspace.sqlite"
        wal_path = pathlib.Path(f"{database}-wal")
        writer = sqlite3.connect(database, timeout=5.0)
        reader: sqlite3.Connection | None = None
        try:
            writer.execute("PRAGMA journal_mode=WAL")
            writer.execute("PRAGMA wal_autocheckpoint=0")
            for table in TABLES:
                writer.execute(
                    f"CREATE TABLE {table} (id INTEGER PRIMARY KEY, payload BLOB NOT NULL)"
                )
            writer.commit()
            writer.execute("PRAGMA wal_checkpoint(TRUNCATE)")

            reader = sqlite3.connect(database, timeout=5.0)
            reader.execute("PRAGMA wal_autocheckpoint=0")
            reader.execute("BEGIN")
            # Like export_workspace, the first schema/data reads establish one
            # snapshot, then multiple table scans consume that same snapshot.
            snapshot_counts = {
                table: int(reader.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])
                for table in TABLES
            }
            if not hold_snapshot_during_writes:
                reader.commit()
                reader.close()
                reader = None

            payload = b"x" * payload_bytes
            commit_latencies_ms: list[float] = []
            checkpoints: list[dict[str, int]] = []
            for _ in range(batches):
                started = time.perf_counter_ns()
                writer.execute("BEGIN IMMEDIATE")
                for table in TABLES:
                    writer.executemany(
                        f"INSERT INTO {table}(payload) VALUES (?)",
                        [(payload,) for _ in range(rows_per_batch)],
                    )
                writer.commit()
                commit_latencies_ms.append((time.perf_counter_ns() - started) / 1_000_000)
                checkpoints.append(_checkpoint(writer, wal_path))

            pinned_counts_after_writes = None
            truncate_while_snapshot_held = None
            if reader is not None:
                # TRUNCATE cannot discard frames still needed by the pinned
                # reader. Record the busy tuple before releasing that snapshot.
                pinned_truncate_row = writer.execute(
                    "PRAGMA wal_checkpoint(TRUNCATE)"
                ).fetchone()
                if pinned_truncate_row is None or len(pinned_truncate_row) != 3:
                    raise RuntimeError("pinned truncate checkpoint returned an invalid status row")
                truncate_while_snapshot_held = list(map(int, pinned_truncate_row))
                pinned_counts_after_writes = {
                    table: int(reader.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])
                    for table in TABLES
                }
                reader.commit()
                reader.close()
                reader = None

            final_checkpoint = writer.execute(
                "PRAGMA wal_checkpoint(TRUNCATE)"
            ).fetchone()
            if final_checkpoint is None or len(final_checkpoint) != 3:
                raise RuntimeError("final checkpoint returned an invalid status row")
            final_checkpoint_tuple = list(map(int, final_checkpoint))
            final_wal_bytes = _wal_bytes(wal_path)
            current_counts = {
                table: int(writer.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])
                for table in TABLES
            }
            return {
                "reader_held_during_writes": hold_snapshot_during_writes,
                "batches": batches,
                "rows_per_table_per_batch": rows_per_batch,
                "payload_bytes": payload_bytes,
                "snapshot_counts": snapshot_counts,
                "snapshot_counts_after_writes": pinned_counts_after_writes,
                "truncate_while_snapshot_held": truncate_while_snapshot_held,
                "current_counts": current_counts,
                "commit_latency_ms": commit_latencies_ms,
                "checkpoint_observations": checkpoints,
                "max_wal_bytes": max((item["wal_bytes"] for item in checkpoints), default=0),
                "max_uncheckpointed_frames": max(
                    (item["uncheckpointed_frames"] for item in checkpoints), default=0
                ),
                "final_truncate_checkpoint": final_checkpoint_tuple,
                "final_wal_bytes": final_wal_bytes,
                "sqlite_version": sqlite3.sqlite_version,
            }
        finally:
            if reader is not None:
                reader.rollback()
                reader.close()
            writer.close()


def run_probe(*, batches: int = 5, rows_per_batch: int = 100,
              payload_bytes: int = 256) -> dict[str, Any]:
    return {
        "benchmark": "sqlite-export-snapshot-wal-retention",
        "result": "CHARACTERIZATION",
        "sqlite_version": sqlite3.sqlite_version,
        "held_snapshot": run_case(
            hold_snapshot_during_writes=True, batches=batches,
            rows_per_batch=rows_per_batch, payload_bytes=payload_bytes,
        ),
        "released_snapshot_control": run_case(
            hold_snapshot_during_writes=False, batches=batches,
            rows_per_batch=rows_per_batch, payload_bytes=payload_bytes,
        ),
        "interpretation": (
            "Synthetic export-like snapshot retention only; compare frame progress "
            "and WAL bytes with the same SQLite runtime and workload."
        ),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--batches", type=int, default=5)
    parser.add_argument("--rows-per-batch", type=int, default=100)
    parser.add_argument("--payload-bytes", type=int, default=256)
    args = parser.parse_args()
    print(json.dumps(run_probe(
        batches=args.batches, rows_per_batch=args.rows_per_batch,
        payload_bytes=args.payload_bytes,
    ), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
