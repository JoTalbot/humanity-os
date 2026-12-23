#!/usr/bin/env python3
"""Synthetic SQLite WAL writer-contention probe; not a production benchmark."""
from __future__ import annotations

import argparse
import json
import statistics
import sqlite3
import sys
import tempfile
import threading
import time
from pathlib import Path


def percentile(values: list[float], fraction: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int((len(ordered) - 1) * fraction))]


def run_case(workers: int, operations: int, batch_size: int, busy_timeout_ms: int) -> dict:
    with tempfile.TemporaryDirectory(prefix="humanity-os-sqlite-probe-") as temp_dir:
        database = str(Path(temp_dir) / "probe.sqlite")
        connection = sqlite3.connect(database)
        connection.execute("PRAGMA journal_mode=WAL")
        connection.execute("PRAGMA synchronous=NORMAL")
        connection.execute(
            "CREATE TABLE events ("
            "id INTEGER PRIMARY KEY, worker INTEGER NOT NULL, payload TEXT NOT NULL)"
        )
        connection.commit()
        connection.close()

        barrier = threading.Barrier(workers)
        latencies: list[float] = []
        errors: list[str] = []
        result_lock = threading.Lock()

        def writer(worker_id: int) -> None:
            local_latencies: list[float] = []
            local_errors: list[str] = []
            db = sqlite3.connect(database, timeout=busy_timeout_ms / 1000)
            db.execute(f"PRAGMA busy_timeout={busy_timeout_ms}")
            try:
                barrier.wait()
                for _ in range(operations):
                    started = time.perf_counter()
                    try:
                        db.execute("BEGIN IMMEDIATE")
                        db.executemany(
                            "INSERT INTO events(worker, payload) VALUES (?, ?)",
                            [(worker_id, "x" * 256)] * batch_size,
                        )
                        db.commit()
                        local_latencies.append((time.perf_counter() - started) * 1000)
                    except sqlite3.Error as exc:
                        db.rollback()
                        local_errors.append(f"{type(exc).__name__}: {exc}")
            finally:
                db.close()
                with result_lock:
                    latencies.extend(local_latencies)
                    errors.extend(local_errors)

        threads = [threading.Thread(target=writer, args=(worker,)) for worker in range(workers)]
        started = time.perf_counter()
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        elapsed = time.perf_counter() - started

        check = sqlite3.connect(database)
        row_count = check.execute("SELECT COUNT(*) FROM events").fetchone()[0]
        check.close()

        expected_transactions = workers * operations
        expected_rows = expected_transactions * batch_size
        ordered = sorted(latencies)
        successful_transactions = len(ordered)
        row_count_matches = row_count == expected_rows
        case_ok = (
            not errors
            and successful_transactions == expected_transactions
            and row_count_matches
        )
        return {
            "workers": workers,
            "operations_per_worker": operations,
            "rows_per_transaction": batch_size,
            "busy_timeout_ms": busy_timeout_ms,
            "elapsed_seconds": round(elapsed, 6),
            "successful_transactions": successful_transactions,
            "expected_transactions": expected_transactions,
            "rows_written": row_count,
            "expected_rows": expected_rows,
            "throughput_transactions_per_second": round(successful_transactions / elapsed, 2),
            "throughput_rows_per_second": round(row_count / elapsed, 2),
            "latency_ms": {
                "p50": round(statistics.median(ordered), 3) if ordered else None,
                "p95": round(percentile(ordered, 0.95), 3) if ordered else None,
                "p99": round(percentile(ordered, 0.99), 3) if ordered else None,
                "max": round(max(ordered), 3) if ordered else None,
            },
            "errors": len(errors),
            "error_samples": errors[:3],
            "row_count_matches_expectation": row_count_matches,
            "ok": case_ok,
        }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workers", default="1,2,4,8")
    parser.add_argument("--operations", type=int, default=120)
    parser.add_argument("--batch-size", type=int, default=1)
    parser.add_argument("--busy-timeout-ms", type=int, default=10000)
    args = parser.parse_args()
    try:
        workers = [int(value) for value in args.workers.split(",")]
    except ValueError:
        parser.error("--workers must be a comma-separated list of integers")
    if not workers or any(value < 1 for value in workers):
        parser.error("--workers must contain positive integers")
    if args.operations < 1 or args.batch_size < 1 or args.busy_timeout_ms < 0:
        parser.error("operations/batch-size must be positive and busy-timeout-ms non-negative")

    results = [
        run_case(value, args.operations, args.batch_size, args.busy_timeout_ms)
        for value in workers
    ]
    report = {
        "probe": "synthetic-sqlite-wal-writer-contention",
        "python_sqlite_version": sqlite3.sqlite_version,
        "all_cases_ok": all(result["ok"] for result in results),
        "results": results,
    }
    print(json.dumps(report, indent=2))
    if not report["all_cases_ok"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
