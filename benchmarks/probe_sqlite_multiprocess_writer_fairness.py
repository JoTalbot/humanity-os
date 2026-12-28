"""Research-only SQLite writer-admission probe using independent processes.

Run: python benchmarks/probe_sqlite_multiprocess_writer_fairness.py
Uses a disposable temporary WAL database; never opens application data.
"""
from __future__ import annotations

import argparse
import json
import multiprocessing
import random
import sqlite3
import tempfile
import time
from pathlib import Path
from queue import Empty


def is_busy_error(error: sqlite3.OperationalError) -> bool:
    """Match SQLITE_BUSY and extended BUSY result codes."""
    code = getattr(error, "sqlite_errorcode", None)
    return isinstance(code, int) and (code & 0xFF) == sqlite3.SQLITE_BUSY


def percentile(values: list[float], fraction: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = min(len(ordered) - 1, int((len(ordered) - 1) * fraction))
    return ordered[index]


def _process_worker(
    worker_id: int,
    database: str,
    transactions: int,
    hold_ms: float,
    seed: int,
    barrier: multiprocessing.synchronize.Barrier,
    results: multiprocessing.queues.Queue,
) -> None:
    """Worker entry point; every process owns its SQLite connection."""
    connection: sqlite3.Connection | None = None
    busy_count = 0
    acquired = 0
    waits: list[float] = []
    transaction_times: list[float] = []
    error_text: str | None = None
    try:
        connection = sqlite3.connect(database, timeout=0)
        barrier.wait(timeout=15)
        rng = random.Random(seed + worker_id)
        for _ in range(transactions):
            started = time.monotonic()
            delay = 0.0005
            for attempt in range(1000):
                elapsed = time.monotonic() - started
                remaining = 5.0 - elapsed
                if remaining <= 0:
                    raise TimeoutError("writer admission retry budget exhausted")
                try:
                    connection.execute("BEGIN IMMEDIATE")
                    break
                except sqlite3.OperationalError as error:
                    if not is_busy_error(error):
                        raise
                    busy_count += 1
                    if attempt == 999:
                        raise TimeoutError("writer admission retry attempts exhausted")
                    wait = min(delay * rng.uniform(0.5, 1.5), remaining)
                    time.sleep(wait)
                    delay = min(delay * 1.7, 0.02)
            else:
                raise TimeoutError("writer admission retry attempts exhausted")

            acquired_at = time.monotonic()
            waits.append((acquired_at - started) * 1000)
            if hold_ms:
                time.sleep(hold_ms / 1000)
            connection.execute("UPDATE counter SET value = value + 1")
            connection.commit()
            acquired += 1
            transaction_times.append((time.monotonic() - acquired_at) * 1000)
    except Exception as error:  # report child failures to the parent process
        error_text = f"{type(error).__name__}: {error}"
        if connection is not None and connection.in_transaction:
            connection.rollback()
    finally:
        if connection is not None:
            connection.close()
        results.put(
            {
                "worker": worker_id,
                "pid": multiprocessing.current_process().pid,
                "transactions": acquired,
                "busy_retries": busy_count,
                "acquisition_wait_ms_p50": round(percentile(waits, 0.50), 3),
                "acquisition_wait_ms_p95": round(percentile(waits, 0.95), 3),
                "acquisition_wait_ms_max": round(max(waits, default=0.0), 3),
                "transaction_ms_p50": round(percentile(transaction_times, 0.50), 3),
                "transaction_ms_p95": round(percentile(transaction_times, 0.95), 3),
                "error": error_text,
            }
        )


def run_probe(
    *, workers: int, transactions: int, hold_ms: float, seed: int,
    timeout_seconds: float,
) -> dict[str, object]:
    # spawn prevents child processes from inheriting an open SQLite connection.
    context = multiprocessing.get_context("spawn")
    with tempfile.TemporaryDirectory(prefix="sqlite-process-fairness-") as directory:
        database = Path(directory) / "fairness.sqlite"
        setup = sqlite3.connect(database, timeout=0)
        setup.execute("PRAGMA journal_mode=WAL")
        setup.execute("CREATE TABLE counter (value INTEGER NOT NULL)")
        setup.execute("INSERT INTO counter VALUES (0)")
        setup.commit()
        setup.close()

        barrier = context.Barrier(workers)
        results = context.Queue()
        processes = [
            context.Process(
                target=_process_worker,
                args=(worker_id, str(database), transactions, hold_ms, seed,
                      barrier, results),
                name=f"sqlite-writer-{worker_id}",
            )
            for worker_id in range(workers)
        ]
        started = time.monotonic()
        for process in processes:
            process.start()

        deadline = started + timeout_seconds
        for process in processes:
            process.join(max(0.0, deadline - time.monotonic()))

        timed_out: list[int] = []
        for process in processes:
            if process.is_alive():
                timed_out.append(process.pid or -1)
                process.terminate()
        for process in processes:
            process.join()

        per_worker: list[dict[str, object]] = []
        for _ in range(workers):
            try:
                per_worker.append(results.get(timeout=1))
            except Empty:
                break
        results.close()
        results.join_thread()
        elapsed = time.monotonic() - started

        check = sqlite3.connect(database, timeout=0)
        final_value = check.execute("SELECT value FROM counter").fetchone()[0]
        check.close()

        per_worker.sort(key=lambda item: int(item["worker"]))
        counts = [int(item["transactions"]) for item in per_worker]
        total = sum(counts)
        fairness = (
            total * total / (workers * sum(value * value for value in counts))
            if counts and any(counts)
            else 0.0
        )
        failures = [
            {"worker": item["worker"], "error": item["error"]}
            for item in per_worker if item["error"]
        ]
        if len(per_worker) != workers:
            failures.append(
                {"worker": None, "error": f"missing worker reports: {workers - len(per_worker)}"}
            )
        if timed_out:
            failures.append({"worker": None, "error": f"process timeout; terminated PIDs: {timed_out}"})

        return {
            "benchmark": "sqlite-multiprocess-writer-fairness",
            "research_only": True,
            "sqlite_version": sqlite3.sqlite_version,
            "python_version": __import__("platform").python_version(),
            "start_method": "spawn",
            "parameters": {
                "workers": workers,
                "transactions_per_worker": transactions,
                "hold_ms": hold_ms,
                "seed": seed,
                "timeout_seconds": timeout_seconds,
            },
            "elapsed_seconds": round(elapsed, 4),
            "completed_transactions": total,
            "expected_transactions": workers * transactions,
            "final_counter": final_value,
            "jain_fairness_index": round(fairness, 4),
            "workers": per_worker,
            "failures": failures,
        }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--transactions", type=int, default=100)
    parser.add_argument("--hold-ms", type=float, default=0.25)
    parser.add_argument("--seed", type=int, default=17)
    parser.add_argument("--timeout-seconds", type=float, default=60)
    args = parser.parse_args()
    if not 2 <= args.workers <= 16:
        parser.error("--workers must be between 2 and 16")
    if not 1 <= args.transactions <= 5000:
        parser.error("--transactions must be between 1 and 5000")
    if not 0 <= args.hold_ms <= 100:
        parser.error("--hold-ms must be between 0 and 100")
    if not 1 <= args.timeout_seconds <= 600:
        parser.error("--timeout-seconds must be between 1 and 600")

    report = run_probe(
        workers=args.workers,
        transactions=args.transactions,
        hold_ms=args.hold_ms,
        seed=args.seed,
        timeout_seconds=args.timeout_seconds,
    )
    print(json.dumps(report, indent=2, sort_keys=True))
    if report["failures"] or report["completed_transactions"] != report["expected_transactions"]:
        raise SystemExit(1)
    if report["final_counter"] != report["expected_transactions"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
