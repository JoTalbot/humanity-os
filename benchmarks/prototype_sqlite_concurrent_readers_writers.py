#!/usr/bin/env python3
"""Research-only SQLite concurrent reader/writer and WAL checkpoint probe.

Uses a disposable database. It is not a production workload or API benchmark.
"""
from __future__ import annotations

import argparse
import json
import math
import platform
import sqlite3
import statistics
import tempfile
import threading
import time
from contextlib import closing
from pathlib import Path

READERS = 4
READS_PER_READER = 40
WRITES = 30


def connect(path: Path, timeout: float = 2.0) -> sqlite3.Connection:
    db = sqlite3.connect(path, timeout=timeout)
    db.execute("PRAGMA busy_timeout = 2000")
    return db


def percentile(values: list[float], fraction: float) -> float:
    """Return the nearest-rank percentile (1-based rank = ceil(p * n))."""
    if not values:
        raise ValueError("percentile requires at least one sample")
    if not 0 < fraction <= 1:
        raise ValueError("fraction must be in the interval (0, 1]")
    ordered = sorted(values)
    return ordered[math.ceil(fraction * len(ordered)) - 1]


def setup(path: Path, journal_mode: str) -> None:
    with closing(connect(path)) as db:
        mode = db.execute(f"PRAGMA journal_mode = {journal_mode}").fetchone()[0]
        if mode.lower() != journal_mode.lower():
            raise RuntimeError(f"requested {journal_mode}, got {mode}")
        db.execute("CREATE TABLE counter (id INTEGER PRIMARY KEY, value INTEGER NOT NULL)")
        db.execute("INSERT INTO counter VALUES (1, 0)")
        db.execute("CREATE TABLE payload (id INTEGER PRIMARY KEY, value TEXT NOT NULL)")
        db.executemany(
            "INSERT INTO payload(value) VALUES (?)",
            ((f"payload-{i:06d}-" + "x" * 256,) for i in range(2000)),
        )
        db.commit()


def concurrent_round(path: Path, reader_connect=connect) -> dict[str, object]:
    start = threading.Barrier(READERS + 1)
    errors: list[str] = []
    read_latencies: list[float] = []
    write_latencies: list[float] = []
    observed: list[int] = []
    lock = threading.Lock()

    def record_worker_error(worker: str, exc: BaseException) -> None:
        # Record the triggering failure before abort wakes peers. This keeps
        # the actionable setup/SQL error first instead of a racing
        # BrokenBarrierError from another worker.
        with lock:
            errors.append(f"{worker}: {type(exc).__name__}: {exc}")
        start.abort()

    def reader() -> None:
        local_latencies: list[float] = []
        local_observed: list[int] = []
        try:
            with closing(reader_connect(path)) as db:
                start.wait(timeout=5)
                for _ in range(READS_PER_READER):
                    tick = time.perf_counter_ns()
                    row = db.execute(
                        "SELECT c.value, SUM(length(p.value)) "
                        "FROM counter c CROSS JOIN payload p WHERE c.id=1"
                    ).fetchone()
                    local_latencies.append((time.perf_counter_ns() - tick) / 1e6)
                    local_observed.append(int(row[0]))
            with lock:
                read_latencies.extend(local_latencies)
                observed.extend(local_observed)
        except BaseException as exc:
            record_worker_error("reader", exc)

    def writer() -> None:
        try:
            start.wait(timeout=5)
            with closing(connect(path)) as db:
                for _ in range(WRITES):
                    tick = time.perf_counter_ns()
                    db.execute("UPDATE counter SET value = value + 1 WHERE id=1")
                    db.commit()
                    write_latencies.append((time.perf_counter_ns() - tick) / 1e6)
        except BaseException as exc:
            record_worker_error("writer", exc)

    threads = [
        threading.Thread(target=reader, name=f"sqlite-probe-reader-{i}", daemon=True)
        for i in range(READERS)
    ]
    threads.append(threading.Thread(target=writer, name="sqlite-probe-writer", daemon=True))
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    alive = [thread.name for thread in threads if thread.is_alive()]
    if alive:
        raise RuntimeError(f"worker threads timed out: {alive}")
    if errors:
        raise RuntimeError("; ".join(errors))
    with closing(connect(path)) as db:
        final_value = int(db.execute("SELECT value FROM counter WHERE id=1").fetchone()[0])
    if final_value != WRITES:
        raise AssertionError(f"lost/extra writes: expected {WRITES}, got {final_value}")
    if len(read_latencies) != READERS * READS_PER_READER:
        raise AssertionError("reader sample count mismatch")
    return {
        "read_samples": len(read_latencies),
        "write_commits": len(write_latencies),
        "read_ms": {
            "p50": round(statistics.median(read_latencies), 4),
            "p95": round(percentile(read_latencies, .95), 4),
            "p99": round(percentile(read_latencies, .99), 4),
        },
        "write_commit_ms": {
            "p50": round(statistics.median(write_latencies), 4),
            "p95": round(percentile(write_latencies, .95), 4),
            "p99": round(percentile(write_latencies, .99), 4),
        },
        "observed_counter_min": min(observed),
        "observed_counter_max": max(observed),
        "final_counter": final_value,
    }


def checkpoint_probe(path: Path) -> dict[str, object]:
    reader = connect(path)
    try:
        reader.execute("BEGIN")
        pinned_value = int(reader.execute("SELECT value FROM counter WHERE id=1").fetchone()[0])
        with closing(connect(path)) as writer:
            for _ in range(12):
                writer.execute("UPDATE counter SET value = value + 1 WHERE id=1")
                writer.commit()
        wal_path = Path(f"{path}-wal")
        wal_bytes_pinned = wal_path.stat().st_size if wal_path.exists() else 0
        with closing(connect(path)) as checkpoint:
            passive = tuple(int(v) for v in checkpoint.execute("PRAGMA wal_checkpoint(PASSIVE)").fetchone())
        pinned_still_same = int(reader.execute("SELECT value FROM counter WHERE id=1").fetchone()[0]) == pinned_value
        reader.rollback()
    finally:
        reader.close()
    with closing(connect(path)) as checkpoint:
        truncate = tuple(int(v) for v in checkpoint.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone())
    wal_path = Path(f"{path}-wal")
    wal_bytes_after = wal_path.stat().st_size if wal_path.exists() else 0
    if not pinned_still_same:
        raise AssertionError("pinned WAL reader changed snapshot after writer commits")
    if truncate[1] != 0 or wal_bytes_after != 0:
        raise AssertionError(f"TRUNCATE did not reclaim WAL: {truncate}, {wal_bytes_after}")
    return {
        "pinned_snapshot_value": pinned_value,
        "pinned_snapshot_stable": pinned_still_same,
        "wal_bytes_before_passive": wal_bytes_pinned,
        "passive_checkpoint": passive,
        "truncate_after_release": truncate,
        "wal_bytes_after_release": wal_bytes_after,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--journal-mode", choices=("WAL", "DELETE"), default="WAL")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="humanity-sqlite-load-") as directory:
        path = Path(directory) / "probe.sqlite3"
        setup(path, args.journal_mode)
        report: dict[str, object] = {
            "environment": {
                "python": platform.python_version(),
                "sqlite": sqlite3.sqlite_version,
                "journal_mode": args.journal_mode,
                "readers": READERS,
                "reads_per_reader": READS_PER_READER,
                "writer_commits": WRITES,
            },
            "concurrent_round": concurrent_round(path),
        }
        if args.journal_mode == "WAL":
            report["checkpoint_probe"] = checkpoint_probe(path)
        report["limitations"] = [
            "Synthetic single-process workload and small schema; not production throughput.",
            "No ReasoningEngine orchestration, authorization predicates, network calls, or API stack.",
            "Timing depends on host scheduling, SQLite build, filesystem, and cache state.",
            "DELETE and WAL are separate runs; results must not be pooled.",
        ]
        print(json.dumps(report, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
