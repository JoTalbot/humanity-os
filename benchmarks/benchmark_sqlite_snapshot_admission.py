"""Synthetic contention benchmark for the SQLite snapshot admission prototype.

Run with:
    python benchmarks/benchmark_sqlite_snapshot_admission.py
This measures one local database shared by independent OS processes. It is not
a production capacity or multi-host benchmark.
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
from contextlib import closing
from multiprocessing import get_context
from pathlib import Path
from queue import Empty

from benchmarks.prototype_sqlite_snapshot_admission import (
    QuotaLimits,
    SQLiteSnapshotAdmission,
)


def _nearest_rank(values: list[float], percentile: float) -> float:
    ordered = sorted(values)
    index = max(0, min(len(ordered) - 1, int(len(ordered) * percentile + 0.999999) - 1))
    return ordered[index]


def _worker(
    database: str,
    worker_id: int,
    operations: int,
    timeout: float,
    limits: QuotaLimits,
    barrier: object,
    results: object,
) -> None:
    samples: list[float] = []
    failures: list[str] = []
    worker_error = None
    try:
        store = SQLiteSnapshotAdmission(database, limits, timeout=timeout)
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
            except Exception as error:  # noqa: BLE001 - collect worker failures
                failures.append(type(error).__name__ + ":" + str(error))
            else:
                samples.append((time.perf_counter() - started) * 1000)
    except Exception as error:  # noqa: BLE001 - relay worker failures to the parent
        worker_error = type(error).__name__ + ":" + str(error)
    results.put(
        {
            "worker_id": worker_id,
            "latencies_ms": samples,
            "failures": failures,
            "worker_error": worker_error,
        }
    )


def run_benchmark(
    workers: int, operations: int, timeout: float, journal_mode: str
) -> dict[str, object]:
    # Validate here as well as in the CLI: this function is imported directly
    # by tests and may be called by other benchmark orchestration code.
    if type(workers) is not int or not 1 <= workers <= 32:
        raise ValueError("invalid_workers")
    if type(operations) is not int or not 1 <= operations <= 10_000:
        raise ValueError("invalid_operations")
    if type(timeout) not in (int, float):
        raise ValueError("invalid_timeout")
    try:
        normalized_timeout = float(timeout)
    except (OverflowError, ValueError):
        raise ValueError("invalid_timeout") from None
    if not math.isfinite(normalized_timeout) or normalized_timeout <= 0:
        raise ValueError("invalid_timeout")
    if type(journal_mode) is not str or journal_mode.lower() not in ("delete", "wal"):
        raise ValueError("invalid_journal_mode")
    journal_mode = journal_mode.lower()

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
                args=(str(database), worker, operations, timeout, limits, barrier, results),
            )
            for worker in range(workers)
        ]
        started = time.perf_counter()
        for process in processes:
            process.start()
        worker_results = []
        deadline = time.monotonic() + max(120, min(1800, operations * workers * 2))
        all_workers_dead_since = None
        while len(worker_results) < workers and time.monotonic() < deadline:
            try:
                worker_results.append(results.get(timeout=0.25))
                all_workers_dead_since = None
            except Empty:
                if all(not process.is_alive() for process in processes):
                    if all_workers_dead_since is None:
                        all_workers_dead_since = time.monotonic()
                    elif time.monotonic() - all_workers_dead_since >= 2:
                        break

        process_exit_codes = []
        workers_stopped = True
        for process in processes:
            process.join(timeout=5)
            if process.is_alive():
                process.terminate()
                process.join(timeout=5)
            process_exit_codes.append(process.exitcode)
            if process.is_alive():
                workers_stopped = False
        elapsed = time.perf_counter() - started

        latencies = [
            sample for result in worker_results for sample in result["latencies_ms"]
        ]
        failures = [
            failure for result in worker_results for failure in result["failures"]
        ]
        worker_errors = [
            result["worker_error"]
            for result in worker_results
            if result["worker_error"] is not None
        ]
        # Never inspect/checkpoint SQLite while an unreaped worker may still
        # be writing. A missing exit code is also a failed worker completion.
        process_failures = [
            code for code in process_exit_codes if code != 0
        ] + ([None] if not workers_stopped else [])
        if workers_stopped:
            wal_path = Path(str(database) + "-wal")
            wal_bytes_before_checkpoint = (
                wal_path.stat().st_size if wal_path.exists() else 0
            )
            checkpoint = keeper.execute(
                "PRAGMA wal_checkpoint(TRUNCATE)"
            ).fetchone()
            journal_integrity = keeper.execute(
                "PRAGMA integrity_check"
            ).fetchone()[0]
            persisted = keeper.execute(
                "SELECT COUNT(*), COALESCE(SUM(rows), 0), COALESCE(SUM(id_bytes), 0) "
                "FROM snapshot_admission_reservations"
            ).fetchone()
            wal_bytes_after_checkpoint = (
                wal_path.stat().st_size if wal_path.exists() else 0
            )
        else:
            # Do not query or checkpoint a database that may still have a writer.
            checkpoint = None
            journal_integrity = "not_checked_worker_alive"
            persisted = None
            wal_bytes_before_checkpoint = None
            wal_bytes_after_checkpoint = None
        keeper.close()

        attempted = workers * operations
        accepted = len(latencies)
        persistence_matches = (
            workers_stopped
            and persisted == (accepted, accepted * 10, accepted * 100)
        )
        all_attempts_accepted = (
            accepted == attempted
            and not failures
            and not worker_errors
            and not process_failures
            and len(worker_results) == workers
        )
        consistent = persistence_matches and journal_integrity == "ok"
        benchmark_passed = all_attempts_accepted and consistent

        return {
            "result": "PASS" if benchmark_passed else "DEGRADED",
            "python": platform.python_version(),
            "platform": platform.platform(),
            "sqlite_version": sqlite3.sqlite_version,
            "journal_mode": actual_mode,
            "workers": workers,
            "operations_per_worker": operations,
            "attempted_reservations": attempted,
            "accepted_reservations": accepted,
            "sqlite_or_other_failures": (
                len(failures) + len(worker_errors) + len(process_failures)
            ),
            "failure_examples": failures[:5],
            "worker_errors": worker_errors[:5],
            "process_exit_codes": process_exit_codes,
            "missing_worker_results": workers - len(worker_results),
            "consistency_checks": {
                "persisted_totals_match_accepted": persistence_matches,
                "integrity_check_ok": journal_integrity == "ok",
                "all_attempts_accepted": all_attempts_accepted,
            },
            "elapsed_seconds": round(elapsed, 6),
            "throughput_reservations_per_second": round(len(latencies) / elapsed, 2),
            "latency_ms": {
                "p50": round(statistics.median(latencies), 4) if latencies else None,
                "p95_nearest_rank": round(_nearest_rank(latencies, 0.95), 4) if latencies else None,
                "max": round(max(latencies), 4) if latencies else None,
            },
            "persisted_reservations": persisted[0] if persisted else None,
            "persisted_rows": persisted[1] if persisted else None,
            "persisted_id_bytes": persisted[2] if persisted else None,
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
    if not math.isfinite(args.timeout) or args.timeout <= 0:
        parser.error("--timeout must be finite and positive")
    reports = [
        run_benchmark(workers, args.operations, args.timeout, args.journal_mode)
        for workers in args.workers
    ]
    print(json.dumps({"runs": reports}, indent=2))


if __name__ == "__main__":
    main()
