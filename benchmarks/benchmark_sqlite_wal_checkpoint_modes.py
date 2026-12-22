#!/usr/bin/env python3
"""Probe SQLite WAL checkpoint modes while an old reader snapshot is pinned.

The harness is dependency-free and file-backed. It does not use HUMANITY OS
production stores or make durability/SLO claims.
"""
from __future__ import annotations

import argparse
import json
import math
import platform
import sqlite3
import statistics
import tempfile
import time
from pathlib import Path

MODES = ("PASSIVE", "FULL", "RESTART", "TRUNCATE")


def percentile(values: list[float], fraction: float) -> float:
    if not values:
        raise ValueError("percentile requires at least one sample")
    ordered = sorted(values)
    index = max(0, min(len(ordered) - 1, math.ceil(fraction * len(ordered)) - 1))
    return ordered[index]


def summarize(values: list[float]) -> dict[str, float]:
    return {
        "p50_ms": round(percentile(values, 0.50), 4),
        "p95_ms": round(percentile(values, 0.95), 4),
        "p99_ms": round(percentile(values, 0.99), 4),
        "max_ms": round(max(values), 4),
    }


def file_size(path: Path) -> int:
    return path.stat().st_size if path.exists() else 0


def run_case(
    root: Path,
    mode: str,
    pinned_reader: bool,
    repeat: int,
    transactions: int,
    rows_per_transaction: int,
    payload_bytes: int,
    busy_timeout_ms: int,
) -> dict:
    db_path = root / f"{mode.lower()}-reader{int(pinned_reader)}-r{repeat}.sqlite"
    writer = sqlite3.connect(db_path, timeout=busy_timeout_ms / 1000)
    writer.execute("PRAGMA journal_mode=WAL")
    writer.execute("PRAGMA synchronous=NORMAL")
    writer.execute(f"PRAGMA busy_timeout={busy_timeout_ms}")
    writer.execute("PRAGMA wal_autocheckpoint=0")
    writer.execute(
        "CREATE TABLE events (id INTEGER PRIMARY KEY, payload BLOB NOT NULL)"
    )
    writer.commit()

    reader = None
    initial_reader_count = None
    if pinned_reader:
        reader = sqlite3.connect(db_path, timeout=busy_timeout_ms / 1000)
        reader.execute(f"PRAGMA busy_timeout={busy_timeout_ms}")
        reader.execute("BEGIN")
        initial_reader_count = reader.execute(
            "SELECT count(*) FROM events"
        ).fetchone()[0]

    payload = b"x" * payload_bytes
    next_id = 1
    for _ in range(transactions):
        writer.execute("BEGIN IMMEDIATE")
        writer.executemany(
            "INSERT INTO events(id, payload) VALUES (?, ?)",
            ((next_id + offset, payload) for offset in range(rows_per_transaction)),
        )
        writer.commit()
        next_id += rows_per_transaction

    wal_path = Path(f"{db_path}-wal")
    wal_before = file_size(wal_path)
    start = time.perf_counter_ns()
    checkpoint = writer.execute(f"PRAGMA wal_checkpoint({mode})").fetchone()
    checkpoint_ms = (time.perf_counter_ns() - start) / 1_000_000
    wal_after = file_size(wal_path)

    snapshot_stable = None
    if reader is not None:
        observed = reader.execute("SELECT count(*) FROM events").fetchone()[0]
        snapshot_stable = observed == initial_reader_count
        reader.rollback()
        reader.close()

    final_checkpoint = writer.execute(
        "PRAGMA wal_checkpoint(TRUNCATE)"
    ).fetchone()
    final_rows = writer.execute("SELECT count(*) FROM events").fetchone()[0]
    writer.close()

    expected_rows = transactions * rows_per_transaction
    if final_rows != expected_rows:
        raise AssertionError(f"row mismatch: expected {expected_rows}, got {final_rows}")
    if pinned_reader and not snapshot_stable:
        raise AssertionError("pinned reader did not retain its original snapshot")
    if final_checkpoint[0] != 0:
        raise AssertionError(f"post-reader TRUNCATE remained busy: {final_checkpoint}")

    busy, log_frames, checkpointed_frames = checkpoint
    return {
        "mode": mode,
        "pinned_reader": pinned_reader,
        "repeat": repeat,
        "checkpoint_ms": round(checkpoint_ms, 4),
        "busy": busy,
        "log_frames": log_frames,
        "checkpointed_frames": checkpointed_frames,
        "fully_checkpointed": busy == 0 and checkpointed_frames >= log_frames,
        "wal_bytes_before": wal_before,
        "wal_bytes_after": wal_after,
        "snapshot_stable": snapshot_stable,
        "final_rows": final_rows,
        "post_release_truncate": {
            "busy": final_checkpoint[0],
            "log_frames": final_checkpoint[1],
            "checkpointed_frames": final_checkpoint[2],
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--transactions", type=int, default=80)
    parser.add_argument("--rows-per-transaction", type=int, default=8)
    parser.add_argument("--payload-bytes", type=int, default=4096)
    parser.add_argument("--busy-timeout-ms", type=int, default=100)
    args = parser.parse_args()
    if min(
        args.repeats,
        args.transactions,
        args.rows_per_transaction,
        args.payload_bytes,
        args.busy_timeout_ms,
    ) <= 0:
        parser.error("all workload dimensions and busy timeout must be positive")

    results = []
    with tempfile.TemporaryDirectory(prefix="humanity-wal-checkpoint-") as temp:
        root = Path(temp)
        for mode in MODES:
            for pinned in (False, True):
                for repeat in range(args.repeats):
                    results.append(
                        run_case(
                            root,
                            mode,
                            pinned,
                            repeat,
                            args.transactions,
                            args.rows_per_transaction,
                            args.payload_bytes,
                            args.busy_timeout_ms,
                        )
                    )

    summaries = {}
    for mode in MODES:
        for pinned in (False, True):
            key = f"{mode}:reader_pinned={str(pinned).lower()}"
            rows = [
                row for row in results
                if row["mode"] == mode and row["pinned_reader"] is pinned
            ]
            summaries[key] = {
                "checkpoint_latency": summarize(
                    [row["checkpoint_ms"] for row in rows]
                ),
                "fully_checkpointed_runs": sum(
                    row["fully_checkpointed"] for row in rows
                ),
                "runs": len(rows),
                "busy_results": [row["busy"] for row in rows],
                "frame_pairs": [
                    [row["log_frames"], row["checkpointed_frames"]]
                    for row in rows
                ],
            }

    print(json.dumps({
        "environment": {
            "python": platform.python_version(),
            "sqlite": sqlite3.sqlite_version,
            "platform": platform.platform(),
        },
        "method": (
            "file-backed WAL; wal_autocheckpoint=0; one writer; optional "
            "reader transaction pinned before writes; one checkpoint mode "
            "attempted before reader release; final TRUNCATE after release"
        ),
        "workload": {
            "repeats": args.repeats,
            "transactions": args.transactions,
            "rows_per_transaction": args.rows_per_transaction,
            "payload_bytes": args.payload_bytes,
            "busy_timeout_ms": args.busy_timeout_ms,
        },
        "summaries": summaries,
        "runs": results,
        "evidence_boundary": (
            "synthetic local single-process probe; not HUMANITY OS application "
            "traffic, production SLO, power-loss test, or durability proof"
        ),
    }, indent=2))


if __name__ == "__main__":
    main()
