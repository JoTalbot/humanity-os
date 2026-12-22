#!/usr/bin/env python3
"""Measure multi-process SQLite WAL writer contention and pinned-reader checkpoint progress.

This standard-library probe uses an isolated temporary database. It is not an
HUMANITY OS application workload or a production durability/performance test.
"""
from __future__ import annotations

import argparse
import json
import math
import multiprocessing as mp
import os
import platform
import sqlite3
import statistics
import tempfile
import time
from pathlib import Path


def percentile(values: list[float], fraction: float) -> float:
    ordered = sorted(values)
    if not ordered:
        raise ValueError("cannot summarize empty samples")
    return ordered[max(0, min(len(ordered) - 1, math.ceil(fraction * len(ordered)) - 1))]


def summarize(values: list[float]) -> dict[str, float]:
    return {
        "p50_ms": round(percentile(values, .50), 4),
        "p95_ms": round(percentile(values, .95), 4),
        "p99_ms": round(percentile(values, .99), 4),
        "mean_ms": round(statistics.fmean(values), 4),
        "max_ms": round(max(values), 4),
    }


def reader_worker(db_path: str, ready: mp.Queue, release: mp.Event) -> None:
    db = sqlite3.connect(db_path, timeout=15)
    db.execute("PRAGMA busy_timeout=15000")
    db.execute("PRAGMA query_only=ON")
    db.execute("BEGIN")
    initial = db.execute("SELECT count(*) FROM events").fetchone()[0]
    ready.put(initial)
    if not release.wait(90):
        raise TimeoutError("reader was not released")
    observed = db.execute("SELECT count(*) FROM events").fetchone()[0]
    db.rollback()
    db.close()
    if observed != initial:
        raise AssertionError(f"pinned snapshot changed: {initial} -> {observed}")


def writer_worker(db_path: str, writer_id: int, threshold: int, transactions: int,
                  rows_per_transaction: int, payload_bytes: int,
                  start: mp.Event, results: mp.Queue) -> None:
    db = sqlite3.connect(db_path, timeout=30)
    db.execute("PRAGMA busy_timeout=30000")
    db.execute("PRAGMA synchronous=NORMAL")
    db.execute(f"PRAGMA wal_autocheckpoint={threshold}")
    payload = bytes([65 + writer_id % 26]) * payload_bytes
    samples: list[float] = []
    base_id = writer_id * transactions * rows_per_transaction
    try:
        if not start.wait(90):
            raise TimeoutError("writer was not started")
        for tx in range(transactions):
            first = base_id + tx * rows_per_transaction + 1
            began = time.perf_counter_ns()
            db.execute("BEGIN IMMEDIATE")
            db.executemany(
                "INSERT INTO events(id, writer_id, payload) VALUES (?, ?, ?)",
                ((first + offset, writer_id, payload)
                 for offset in range(rows_per_transaction)),
            )
            db.commit()
            samples.append((time.perf_counter_ns() - began) / 1_000_000)
        results.put({"writer": writer_id, "samples_ms": samples, "error": None})
    except Exception as exc:
        results.put({"writer": writer_id, "samples_ms": samples,
                     "error": f"{type(exc).__name__}: {exc}"})
        raise
    finally:
        db.close()


def run_case(root: Path, writers: int, readers: int, threshold: int,
             transactions: int, rows: int, payload_bytes: int,
             checkpoint_interval_ms: int) -> dict:
    path = root / f"writers-{writers}-readers-{readers}-threshold-{threshold}.sqlite"
    monitor = sqlite3.connect(path, timeout=15)
    monitor.execute("PRAGMA journal_mode=WAL")
    monitor.execute("PRAGMA synchronous=NORMAL")
    monitor.execute("PRAGMA wal_autocheckpoint=0")
    monitor.execute(
        "CREATE TABLE events (id INTEGER PRIMARY KEY, writer_id INTEGER NOT NULL, payload BLOB NOT NULL)"
    )
    monitor.commit()

    ctx = mp.get_context("spawn")
    ready, results = ctx.Queue(), ctx.Queue()
    release_readers, start_writers = ctx.Event(), ctx.Event()
    reader_procs = [
        ctx.Process(target=reader_worker, args=(str(path), ready, release_readers))
        for _ in range(readers)
    ]
    writer_procs = [
        ctx.Process(target=writer_worker,
                    args=(str(path), wid, threshold, transactions, rows,
                          payload_bytes, start_writers, results))
        for wid in range(writers)
    ]
    for proc in reader_procs + writer_procs:
        proc.start()

    writer_results = []
    checkpoint_samples = []
    wal_size_samples = []
    reader_initial_rows = []
    try:
        for _ in reader_procs:
            reader_initial_rows.append(ready.get(timeout=45))
        started_at = time.perf_counter()
        start_writers.set()
        wal_path = Path(f"{path}-wal")
        while any(proc.is_alive() for proc in writer_procs):
            # Observe the WAL sidecar only: running PASSIVE checkpoints here
            # would change the checkpoint progress being measured.
            wal_size_samples.append(wal_path.stat().st_size if wal_path.exists() else 0)
            time.sleep(checkpoint_interval_ms / 1000)
        for proc in writer_procs:
            proc.join(timeout=30)
        writer_results = [results.get(timeout=15) for _ in writer_procs]
        # Capture the terminal WAL size before the observational checkpoint;
        # periodic polling can otherwise miss the final writer-side growth.
        wal_size_samples.append(wal_path.stat().st_size if wal_path.exists() else 0)
        # Stop the writer-phase clock before the observational checkpoint.
        writer_phase_seconds = round(time.perf_counter() - started_at, 4)
        began = time.perf_counter_ns()
        busy, log_frames, checkpointed = monitor.execute(
            "PRAGMA wal_checkpoint(PASSIVE)"
        ).fetchone()
        checkpoint_samples.append({
            "busy": busy,
            "log_frames": log_frames,
            "checkpointed_frames": checkpointed,
            "elapsed_ms": round((time.perf_counter_ns() - began) / 1_000_000, 4),
        })
    finally:
        release_readers.set()
        for proc in reader_procs + writer_procs:
            proc.join(timeout=30)
            if proc.is_alive():
                proc.terminate()
                proc.join()

    exits = [(proc.pid, proc.exitcode) for proc in reader_procs + writer_procs
             if proc.exitcode != 0]
    errors = [item for item in writer_results if item["error"]]
    if exits or errors:
        raise RuntimeError(f"worker failures: exits={exits}, errors={errors}")

    samples = [value for item in writer_results for value in item["samples_ms"]]
    expected = writers * transactions * rows
    actual = monitor.execute("SELECT count(*) FROM events").fetchone()[0]
    if actual != expected or len(samples) != writers * transactions:
        raise AssertionError(f"write mismatch: rows={actual}/{expected}, commits={len(samples)}")
    wal_path = Path(f"{path}-wal")
    wal_before_truncate = wal_path.stat().st_size if wal_path.exists() else 0
    busy, log_frames, checkpointed = monitor.execute(
        "PRAGMA wal_checkpoint(TRUNCATE)"
    ).fetchone()
    monitor.close()
    if busy:
        raise AssertionError(f"final TRUNCATE checkpoint busy: {(busy, log_frames, checkpointed)}")

    return {
        "writers": writers,
        "readers": readers,
        "autocheckpoint_pages_per_writer": threshold,
        "transactions_per_writer": transactions,
        "rows_per_transaction": rows,
        "payload_bytes": payload_bytes,
        "commit_samples": len(samples),
        "commit_latency": summarize(samples),
        "reader_initial_rows": reader_initial_rows,
        "reader_snapshots_stable": True,
        "checkpoint_samples": len(checkpoint_samples),
        "checkpoint_busy_samples": sum(s["busy"] != 0 for s in checkpoint_samples),
        "checkpoint_max_log_frames": max((s["log_frames"] for s in checkpoint_samples), default=0),
        "checkpoint_max_uncheckpointed_frames": max(
            (s["log_frames"] - s["checkpointed_frames"] for s in checkpoint_samples), default=0
        ),
        "checkpoint_max_elapsed_ms": max((s["elapsed_ms"] for s in checkpoint_samples), default=0),
        "max_wal_bytes_during_writer_phase": max(wal_size_samples, default=0),
        "wal_bytes_before_final_truncate": wal_before_truncate,
        "final_rows": actual,
        "final_truncate_checkpoint": {
            "busy": busy, "log_frames": log_frames, "checkpointed_frames": checkpointed
        },
        "writer_phase_seconds": writer_phase_seconds,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--writers", type=int, default=3)
    parser.add_argument("--readers", type=int, default=2)
    parser.add_argument("--thresholds", default="0,100,1000")
    parser.add_argument("--transactions", type=int, default=100)
    parser.add_argument("--rows-per-transaction", type=int, default=4)
    parser.add_argument("--payload-bytes", type=int, default=2048)
    parser.add_argument("--checkpoint-interval-ms", type=int, default=10)
    args = parser.parse_args()
    thresholds = [int(value) for value in args.thresholds.split(",")]
    if (args.writers <= 0 or args.readers < 0 or args.transactions <= 0
            or args.rows_per_transaction <= 0 or args.payload_bytes <= 0
            or args.checkpoint_interval_ms <= 0 or not thresholds
            or any(value < 0 for value in thresholds)):
        parser.error("invalid workload dimensions or checkpoint thresholds")

    results = []
    with tempfile.TemporaryDirectory(prefix="humanity-wal-multiprocess-") as temp:
        for threshold in thresholds:
            results.append(run_case(
                Path(temp), args.writers, args.readers, threshold,
                args.transactions, args.rows_per_transaction, args.payload_bytes,
                args.checkpoint_interval_ms,
            ))
    print(json.dumps({
        "environment": {
            "python": platform.python_version(),
            "sqlite": sqlite3.sqlite_version,
            "platform": platform.platform(),
            "process_start_method": "spawn",
        },
        "method": (
            "file-backed SQLite WAL; independent writer processes and connections; "
            "query-only pinned reader processes; WAL sidecar size observation during writes; "
            "one PASSIVE checkpoint sample after writers finish while readers remain pinned; "
            "per-writer wal_autocheckpoint threshold; synchronous=NORMAL"
        ),
        "results": results,
        "evidence_boundary": (
            "synthetic local multiprocess probe; not HUMANITY OS store/API traffic, "
            "production SLO, durability/crash-recovery test, or WAL-policy recommendation"
        ),
    }, indent=2))


if __name__ == "__main__":
    main()
