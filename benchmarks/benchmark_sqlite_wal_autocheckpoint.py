#!/usr/bin/env python3
"""Measure SQLite WAL auto-checkpoint effects with and without a pinned reader.

This is an isolated, file-backed stdlib probe. It does not use HUMANITY OS
stores, production data, or claim production latency/durability characteristics.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import platform
import sqlite3
import statistics
import tempfile
import time
from pathlib import Path


def percentile(values: list[float], fraction: float) -> float:
    if not values:
        raise ValueError("percentile requires at least one sample")
    ordered = sorted(values)
    index = max(0, min(len(ordered) - 1, math.ceil(fraction * len(ordered)) - 1))
    return ordered[index]


def summarize(samples_ms: list[float]) -> dict[str, float]:
    return {
        "p50_ms": round(percentile(samples_ms, 0.50), 4),
        "p95_ms": round(percentile(samples_ms, 0.95), 4),
        "p99_ms": round(percentile(samples_ms, 0.99), 4),
        "mean_ms": round(statistics.fmean(samples_ms), 4),
        "max_ms": round(max(samples_ms), 4),
    }


def run_case(root: Path, threshold: int, pinned_reader: bool, repeats: int,
             transactions: int, rows_per_transaction: int, payload_bytes: int) -> dict:
    repeat_summaries: list[dict] = []
    all_samples: list[float] = []
    max_wal_bytes = 0
    max_db_bytes = 0
    max_combined_bytes = 0
    checkpoint_results: list[dict] = []
    snapshot_stable = True
    final_rows_seen = 0
    final_wal_bytes_before_truncate = 0

    for repeat in range(repeats):
        db_path = root / f"t{threshold}-reader{int(pinned_reader)}-r{repeat}.sqlite"
        writer = sqlite3.connect(db_path, timeout=15.0)
        writer.execute("PRAGMA journal_mode=WAL")
        writer.execute("PRAGMA synchronous=NORMAL")
        writer.execute("PRAGMA busy_timeout=15000")
        writer.execute(f"PRAGMA wal_autocheckpoint={threshold}")
        writer.execute("CREATE TABLE events (id INTEGER PRIMARY KEY, payload BLOB NOT NULL)")
        writer.commit()

        reader = None
        initial_reader_count = 0
        if pinned_reader:
            reader = sqlite3.connect(db_path, timeout=15.0)
            reader.execute("PRAGMA busy_timeout=15000")
            reader.execute("BEGIN")
            initial_reader_count = reader.execute("SELECT count(*) FROM events").fetchone()[0]

        samples: list[float] = []
        payload = b"x" * payload_bytes
        next_id = 1
        for _ in range(transactions):
            start = time.perf_counter_ns()
            writer.execute("BEGIN IMMEDIATE")
            writer.executemany(
                "INSERT INTO events(id, payload) VALUES (?, ?)",
                ((next_id + offset, payload) for offset in range(rows_per_transaction)),
            )
            writer.commit()
            elapsed_ms = (time.perf_counter_ns() - start) / 1_000_000
            samples.append(elapsed_ms)
            next_id += rows_per_transaction

            wal_path = Path(f"{db_path}-wal")
            wal_bytes = wal_path.stat().st_size if wal_path.exists() else 0
            db_bytes = db_path.stat().st_size
            max_wal_bytes = max(max_wal_bytes, wal_bytes)
            max_db_bytes = max(max_db_bytes, db_bytes)
            max_combined_bytes = max(max_combined_bytes, wal_bytes + db_bytes)

        if reader is not None:
            observed = reader.execute("SELECT count(*) FROM events").fetchone()[0]
            snapshot_stable = snapshot_stable and observed == initial_reader_count
            reader.rollback()
            reader.close()

        wal_path = Path(f"{db_path}-wal")
        final_wal_bytes_before_truncate = wal_path.stat().st_size if wal_path.exists() else 0
        checkpoint = writer.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
        checkpoint_results.append({
            "busy": checkpoint[0],
            "log_frames": checkpoint[1],
            "checkpointed_frames": checkpoint[2],
        })
        final_rows_seen = writer.execute("SELECT count(*) FROM events").fetchone()[0]
        writer.close()
        all_samples.extend(samples)
        repeat_summaries.append(summarize(samples))

    expected_rows = transactions * rows_per_transaction
    if final_rows_seen != expected_rows:
        raise AssertionError(f"row mismatch: expected {expected_rows}, got {final_rows_seen}")
    if pinned_reader and not snapshot_stable:
        raise AssertionError("pinned reader snapshot changed while writer committed")
    if any(item["busy"] != 0 for item in checkpoint_results):
        raise AssertionError(f"TRUNCATE checkpoint busy: {checkpoint_results}")

    return {
        "autocheckpoint_pages": threshold,
        "pinned_reader": pinned_reader,
        "transactions_per_repeat": transactions,
        "rows_per_transaction": rows_per_transaction,
        "payload_bytes": payload_bytes,
        "samples": len(all_samples),
        "latency": summarize(all_samples),
        "repeat_latency": repeat_summaries,
        "max_wal_bytes_observed": max_wal_bytes,
        "max_db_bytes_observed": max_db_bytes,
        "max_combined_db_wal_bytes_observed": max_combined_bytes,
        "final_wal_bytes_before_truncate_last_repeat": final_wal_bytes_before_truncate,
        "pinned_reader_snapshot_stable": snapshot_stable if pinned_reader else None,
        "final_rows": final_rows_seen,
        "truncate_checkpoints": checkpoint_results,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--thresholds", default="0,100,1000,5000",
                        help="comma-separated wal_autocheckpoint page thresholds; 0 disables auto-checkpoint")
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--transactions", type=int, default=120)
    parser.add_argument("--rows-per-transaction", type=int, default=8)
    parser.add_argument("--payload-bytes", type=int, default=4096)
    args = parser.parse_args()
    thresholds = [int(item) for item in args.thresholds.split(",")]
    if not thresholds or any(item < 0 for item in thresholds):
        parser.error("thresholds must be non-negative integers (0 disables auto-checkpoint)")
    if min(args.repeats, args.transactions, args.rows_per_transaction, args.payload_bytes) <= 0:
        parser.error("all workload dimensions must be positive")

    results = []
    with tempfile.TemporaryDirectory(prefix="humanity-wal-auto-") as temp:
        root = Path(temp)
        for threshold in thresholds:
            for pinned in (False, True):
                results.append(run_case(root, threshold, pinned, args.repeats,
                                        args.transactions, args.rows_per_transaction,
                                        args.payload_bytes))
    print(json.dumps({
        "environment": {
            "python": platform.python_version(),
            "sqlite": sqlite3.sqlite_version,
            "platform": platform.platform(),
            "pid": os.getpid(),
        },
        "method": "file-backed SQLite WAL; synchronous=NORMAL; one writer connection; optional pinned read transaction; per-transaction BEGIN IMMEDIATE + inserts + COMMIT; final TRUNCATE checkpoint",
        "results": results,
        "evidence_boundary": "synthetic local microbenchmark; process-level reader pin only; not HUMANITY OS application traffic, power-loss testing, durability validation, or a production SLO measurement",
    }, indent=2))


if __name__ == "__main__":
    main()
