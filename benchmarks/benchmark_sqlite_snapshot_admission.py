"""Synthetic contention benchmark for the SQLite snapshot admission prototype.

Run with:
    python benchmarks/benchmark_sqlite_snapshot_admission.py
This measures one local database shared by independent OS processes. It is not
a production capacity or multi-host benchmark.
"""
from __future__ import annotations

import argparse
import json
import platform
import sqlite3
import statistics
import tempfile
import time
from contextlib import closing
from multiprocessing import get_context
from pathlib import Path

from benchmarks.prototype_sqlite_snapshot_admission import (
    QuotaLimits,
    SQLiteSnapshotAdmission,
)


def _nearest_rank(values: list[float], percentile: float) -> float:
    ordered = sorted(values)
    index = max(0, min(len(ordered) - 1, int((len(ordered) * percentile + 0.999999)) - 1))
    return ordered[index]


def _worker(
    database: str,
    worker_id: int,
    operations: int,
    timeout: float,
    barrier: object,
    results: object,
) -> None:
    limits = QuotaLimits(
        global_snapshots=operations * 32,
        principal_snapshots=operations * 16,
        global_rows=operations * 32_000,
        principal_rows=operations * 16_000,
        global_id_bytes=operations * 3_200_000,
        principal_id_bytes=operations * 1_600_000,
    )
    store = SQLiteSnapshotAdmission(database, limits, timeout=timeout)
    samples: list[float] = []
    failures: list[str] = []
    barrier.wait(timeout=60)
    base_time = int(time.time())
    for _ in range(operations):
        started = time.perf_counter()
        try:
            store.reserve(
                f"worker-{worker_id}",
                rows=10,
                id_bytes=100,
                now=base_time,
                expires_at=base_time + 600,
            )
        except Exception as error:  # benchmark reports lock/IO errors, not just quota rejection
            failures.append(type(error).__name__ + ":" + str(error))
        else:
            samples.append((time.perf_counter() - started) * 1000)
    results.put({"latencies_ms": samples, "failures": failures})


def run_benchmark(
    workers: int, operations: int, timeout: float, journal_mode: str
) -> dict[str, object]:
    context = get_context("spawn")
    with tempfile.TemporaryDirectory(prefix="sqlite-admission-bench-") as directory:
        database = Path(directory) / "admission.sqlite3"
        limits = QuotaLimits(
            global_snapshots=workers * operations + 1,
            principal_snapshots=workers * operations + 1,
            global_rows=workers * operations * 10 + 1,
            principal_rows=workers * operations * 10 + 1,
            global_id_bytes=workers * operations * 100 + 1,
            principal_id_bytes=workers * operations * 100 + 1,
        )
        SQLiteSnapshotAdmission(database, limits, timeout=timeout)
        with closing(sqlite3.connect(database)) as connection:
            actual_mode = connection.execute(
                f"PRAGMA journal_mode={journal_mode.upper()}"
            ).fetchone()[0]
        keeper = sqlite3.connect(database, timeout=timeout)
        barrier = context.Barrier(workers)
        results = context.Queue()
        processes = [
            context.Process(
                target=_worker,
                args=(str(database), worker, operations, timeout, barrier, results),
            )
            for worker in range(workers)
        ]
        started = time.perf_counter()
        for process in processes:
            process.start()
        worker_results = [
            results.get(timeout=max(120, operations * workers * 2))
            for _ in processes
        ]
        for process in processes:
            process.join(timeout=max(120, operations * workers * 2))
            if process.is_alive():
                process.terminate()
                process.join(timeout=5)
                raise TimeoutError("benchmark_worker_timeout")
            if process.exitcode != 0:
                raise RuntimeError(f"benchmark_worker_exit:{process.exitcode}")
        elapsed = time.perf_counter() - started

        latencies = [
            sample for result in worker_results for sample in result["latencies_ms"]
        ]
        failures = [
            failure for result in worker_results for failure in result["failures"]
        ]
        wal_path = Path(str(database) + "-wal")
        wal_bytes_before_checkpoint = wal_path.stat().st_size if wal_path.exists() else 0
        checkpoint = keeper.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
        journal_integrity = keeper.execute("PRAGMA integrity_check").fetchone()[0]
        persisted = keeper.execute(
            "SELECT COUNT(*), COALESCE(SUM(rows), 0), COALESCE(SUM(id_bytes), 0) "
            "FROM snapshot_admission_reservations"
        ).fetchone()
        wal_bytes_after_checkpoint = wal_path.stat().st_size if wal_path.exists() else 0
        keeper.close()

        return {
            "result": "PASS" if not failures and journal_integrity == "ok" else "DEGRADED",
            "python": platform.python_version(),
            "platform": platform.platform(),
            "sqlite_version": sqlite3.sqlite_version,
            "journal_mode": actual_mode,
            "workers": workers,
            "operations_per_worker": operations,
            "attempted_reservations": workers * operations,
            "accepted_reservations": len(latencies),
            "sqlite_or_other_failures": len(failures),
            "failure_examples": failures[:5],
            "elapsed_seconds": round(elapsed, 6),
            "throughput_reservations_per_second": round(len(latencies) / elapsed, 2),
            "latency_ms": {
                "p50": round(statistics.median(latencies), 4) if latencies else None,
                "p95_nearest_rank": round(_nearest_rank(latencies, 0.95), 4) if latencies else None,
                "max": round(max(latencies), 4) if latencies else None,
            },
            "persisted_reservations": persisted[0],
            "persisted_rows": persisted[1],
            "persisted_id_bytes": persisted[2],
            "wal_bytes_before_truncate": wal_bytes_before_checkpoint,
            "wal_bytes_after_truncate": wal_bytes_after_checkpoint,
            "checkpoint_result": checkpoint,
            "integrity_check": journal_integrity,
            "limitations": [
                "single local filesystem and one SQLite database",
                "synthetic fixed-size reservations; no HTTP, ACL, or manifest payload work",
                "latency includes process scheduling and SQLite lock wait",
                "no power-loss, crash-recovery, multi-host, or production workload claim",
                "aggregate SUM queries scale with active reservation rows",
            ],
        }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workers", nargs="+", type=int, default=[1, 2, 4, 8])
    parser.add_argument("--operations", type=int, default=100)
    parser.add_argument("--timeout", type=float, default=5.0)
    parser.add_argument("--journal-mode", choices=("delete", "wal"), default="wal")
    args = parser.parse_args()
    if not args.workers or any(value < 1 or value > 32 for value in args.workers):
        parser.error("--workers values must be between 1 and 32")
    if not 1 <= args.operations <= 10_000:
        parser.error("--operations must be between 1 and 10000")
    if args.timeout <= 0:
        parser.error("--timeout must be positive")
    reports = [
        run_benchmark(workers, args.operations, args.timeout, args.journal_mode)
        for workers in args.workers
    ]
    print(json.dumps({"runs": reports}, indent=2))


if __name__ == "__main__":
    main()
