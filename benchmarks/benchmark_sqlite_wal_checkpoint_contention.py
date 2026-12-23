#!/usr/bin/env python3
"""Measure SQLite WAL PASSIVE checkpoint contention with overlapping readers.

Uses a temporary local database and threads with independent SQLite connections.
This is a research probe, not HUMANITY OS production traffic or a durability test.
"""
from __future__ import annotations

import argparse
import json
import math
import sqlite3
import statistics
import tempfile
import threading
import time
from pathlib import Path


def percentile(values: list[float], fraction: float) -> float:
    ordered = sorted(values)
    return ordered[max(0, min(len(ordered) - 1, math.ceil(fraction * len(ordered)) - 1))]


def connect(path: Path) -> sqlite3.Connection:
    db = sqlite3.connect(path, timeout=10)
    db.execute("PRAGMA busy_timeout=10000")
    return db


def reader(path: Path, ready: threading.Barrier, release: threading.Event,
           errors: list[str]) -> None:
    db = connect(path)
    try:
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        db.execute("SELECT count(*) FROM events").fetchone()
        ready.wait(timeout=15)
        if not release.wait(60):
            raise TimeoutError("reader release timeout")
        db.rollback()
    except Exception as exc:
        errors.append(f"reader: {type(exc).__name__}: {exc}")
    finally:
        db.close()


def writer(path: Path, transactions: int, payload_bytes: int,
           started: threading.Event, finished: threading.Event,
           samples: list[float], errors: list[str]) -> None:
    db = connect(path)
    payload = b"x" * payload_bytes
    try:
        started.wait(timeout=15)
        for tx in range(transactions):
            begin = time.perf_counter_ns()
            db.execute("BEGIN IMMEDIATE")
            db.execute("INSERT INTO events(payload) VALUES (?)", (payload,))
            db.commit()
            samples.append((time.perf_counter_ns() - begin) / 1_000_000)
    except Exception as exc:
        errors.append(f"writer: {type(exc).__name__}: {exc}")
    finally:
        finished.set()
        db.close()


def checkpoint_observer(path: Path, interval_ms: int, started: threading.Event,
                         finished: threading.Event, samples: list[dict],
                         errors: list[str]) -> None:
    db = connect(path)
    try:
        started.wait(timeout=15)
        while not finished.is_set():
            begin = time.perf_counter_ns()
            busy, log_frames, checkpointed = db.execute(
                "PRAGMA wal_checkpoint(PASSIVE)"
            ).fetchone()
            samples.append({
                "busy": busy,
                "log_frames": log_frames,
                "checkpointed_frames": checkpointed,
                "remaining_frames": max(0, log_frames - checkpointed),
                "elapsed_ms": round((time.perf_counter_ns() - begin) / 1_000_000, 4),
            })
            finished.wait(interval_ms / 1000)
    except Exception as exc:
        errors.append(f"checkpoint: {type(exc).__name__}: {exc}")
    finally:
        db.close()


def run(readers: int, transactions: int, payload_bytes: int,
        interval_ms: int) -> dict:
    with tempfile.TemporaryDirectory(prefix="humanity-wal-contention-") as temp:
        path = Path(temp) / "contention.sqlite"
        setup = connect(path)
        setup.execute("PRAGMA journal_mode=WAL")
        setup.execute("PRAGMA synchronous=NORMAL")
        setup.execute("PRAGMA wal_autocheckpoint=0")
        setup.execute("CREATE TABLE events (id INTEGER PRIMARY KEY, payload BLOB NOT NULL)")
        setup.commit()
        setup.close()

        ready = threading.Barrier(readers + 1)
        release = threading.Event()
        started, finished = threading.Event(), threading.Event()
        errors: list[str] = []
        commit_ms: list[float] = []
        checkpoints: list[dict] = []
        reader_threads = [
            threading.Thread(target=reader, args=(path, ready, release, errors))
            for _ in range(readers)
        ]
        for thread in reader_threads:
            thread.start()
        ready.wait(timeout=15)

        writer_thread = threading.Thread(
            target=writer,
            args=(path, transactions, payload_bytes, started, finished, commit_ms, errors),
        )
        checkpoint_thread = threading.Thread(
            target=checkpoint_observer,
            args=(path, interval_ms, started, finished, checkpoints, errors),
        )
        writer_thread.start()
        checkpoint_thread.start()
        begin = time.perf_counter()
        started.set()
        writer_thread.join(timeout=60)
        if writer_thread.is_alive():
            errors.append("writer: timeout after 60 seconds")
            finished.set()
        checkpoint_thread.join(timeout=15)
        release.set()
        for thread in reader_threads:
            thread.join(timeout=15)

        verify = connect(path)
        rows = verify.execute("SELECT count(*) FROM events").fetchone()[0]
        final_busy, final_log, final_checkpointed = verify.execute(
            "PRAGMA wal_checkpoint(TRUNCATE)"
        ).fetchone()
        verify.close()
        if rows != transactions:
            errors.append(f"row count mismatch: {rows} != {transactions}")
        if len(commit_ms) != transactions:
            errors.append(f"commit sample mismatch: {len(commit_ms)} != {transactions}")
        if errors:
            raise RuntimeError("; ".join(errors))
        return {
            "readers": readers,
            "transactions": transactions,
            "payload_bytes": payload_bytes,
            "writer_elapsed_seconds": round(time.perf_counter() - begin, 4),
            "commit_latency_ms": {
                "p50": round(percentile(commit_ms, .50), 4),
                "p95": round(percentile(commit_ms, .95), 4),
                "p99": round(percentile(commit_ms, .99), 4),
                "mean": round(statistics.fmean(commit_ms), 4),
                "max": round(max(commit_ms), 4),
            },
            "passive_checkpoint_samples": len(checkpoints),
            "passive_busy_samples": sum(s["busy"] != 0 for s in checkpoints),
            "max_remaining_frames": max((s["remaining_frames"] for s in checkpoints), default=0),
            "max_checkpoint_elapsed_ms": max((s["elapsed_ms"] for s in checkpoints), default=0),
            "reader_snapshot_count": readers,
            "final_rows": rows,
            "final_truncate": {
                "busy": final_busy,
                "log_frames": final_log,
                "checkpointed_frames": final_checkpointed,
            },
        }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--readers", type=int, default=3)
    parser.add_argument("--transactions", type=int, default=5000)
    parser.add_argument("--payload-bytes", type=int, default=256)
    parser.add_argument("--poll-interval-ms", type=int, default=10)
    args = parser.parse_args()
    if (args.readers <= 0 or args.transactions <= 0 or args.payload_bytes <= 0
            or args.poll_interval_ms <= 0):
        parser.error("all workload dimensions must be positive")
    print(json.dumps({
        "python_sqlite": sqlite3.sqlite_version,
        "method": "threaded independent connections; pinned read snapshots; concurrent PASSIVE observer; final TRUNCATE",
        "evidence_boundary": "synthetic local probe; not production SLO, crash recovery, or durability evidence",
        "result": run(args.readers, args.transactions, args.payload_bytes, args.poll_interval_ms),
    }, indent=2))


if __name__ == "__main__":
    main()
