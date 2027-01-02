"""Research-only SQLite writer-lock fairness probe.

Run: python benchmarks/probe_sqlite_writer_fairness.py
Uses a disposable temporary WAL database; never opens application data.
"""
from __future__ import annotations

import argparse
import json
import random
import sqlite3
import tempfile
import threading
import time
from pathlib import Path


def is_busy_error(error: sqlite3.OperationalError) -> bool:
    """Match the primary SQLITE_BUSY code, including extended BUSY variants."""
    code = getattr(error, "sqlite_errorcode", None)
    return isinstance(code, int) and (code & 0xFF) == sqlite3.SQLITE_BUSY


def percentile(values: list[float], fraction: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = min(len(ordered) - 1, int((len(ordered) - 1) * fraction))
    return ordered[index]


def run_probe(
    *, workers: int, transactions: int, hold_ms: float, seed: int
) -> dict[str, object]:
    with tempfile.TemporaryDirectory(prefix="sqlite-writer-fairness-") as directory:
        database = Path(directory) / "fairness.sqlite"
        setup = sqlite3.connect(database, timeout=0)
        setup.execute("PRAGMA journal_mode=WAL")
        setup.execute("CREATE TABLE counter (value INTEGER NOT NULL)")
        setup.execute("INSERT INTO counter VALUES (0)")
        setup.commit()
        setup.close()

        barrier = threading.Barrier(workers + 1)
        results: list[dict[str, object] | None] = [None] * workers
        failures: list[str] = []
        failure_lock = threading.Lock()

        def worker(worker_id: int) -> None:
            rng = random.Random(seed + worker_id)
            connection = sqlite3.connect(database, timeout=0)
            busy_count = 0
            acquisition_waits: list[float] = []
            transaction_times: list[float] = []
            acquired = 0
            barrier.wait()
            try:
                for _ in range(transactions):
                    started = time.monotonic()
                    delay = 0.0005
                    for attempt in range(1000):
                        if time.monotonic() - started >= 5.0:
                            raise TimeoutError("writer admission retry budget exhausted")
                        try:
                            connection.execute("BEGIN IMMEDIATE")
                            break
                        except sqlite3.OperationalError as error:
                            if not is_busy_error(error):
                                raise
                            busy_count += 1
                            remaining = 5.0 - (time.monotonic() - started)
                            if remaining <= 0 or attempt == 999:
                                raise TimeoutError("writer admission retry budget exhausted")
                            wait = min(delay * rng.uniform(0.5, 1.5), remaining)
                            time.sleep(wait)
                            delay = min(delay * 1.7, 0.02)
                    else:
                        raise TimeoutError("writer admission retry budget exhausted")

                    acquired_at = time.monotonic()
                    acquisition_waits.append((acquired_at - started) * 1000)
                    if hold_ms:
                        time.sleep(hold_ms / 1000)
                    connection.execute("UPDATE counter SET value = value + 1")
                    connection.commit()
                    acquired += 1
                    transaction_times.append((time.monotonic() - acquired_at) * 1000)
                results[worker_id] = {
                    "worker": worker_id,
                    "transactions": acquired,
                    "busy_retries": busy_count,
                    "acquisition_wait_ms_p50": round(percentile(acquisition_waits, 0.50), 3),
                    "acquisition_wait_ms_p95": round(percentile(acquisition_waits, 0.95), 3),
                    "acquisition_wait_ms_max": round(max(acquisition_waits, default=0.0), 3),
                    "transaction_ms_p50": round(percentile(transaction_times, 0.50), 3),
                    "transaction_ms_p95": round(percentile(transaction_times, 0.95), 3),
                    "transaction_ms_max": round(max(transaction_times, default=0.0), 3),
                }
            except (sqlite3.Error, TimeoutError, RuntimeError) as error:
                with failure_lock:
                    failures.append(
                        f"worker {worker_id}: {type(error).__name__}: {error}"
                    )
            finally:
                connection.close()

        threads = [
            threading.Thread(target=worker, args=(worker_id,), daemon=True)
            for worker_id in range(workers)
        ]
        for thread in threads:
            thread.start()
        started = time.monotonic()
        barrier.wait()
        for thread in threads:
            thread.join()
        elapsed = time.monotonic() - started

        per_worker = [item for item in results if item is not None]
        counts = [int(item["transactions"]) for item in per_worker]
        total = sum(counts)
        fairness = (
            (total * total) / (workers * sum(value * value for value in counts))
            if counts and any(counts)
            else 0.0
        )
        check = sqlite3.connect(database, timeout=0)
        final_value = check.execute("SELECT value FROM counter").fetchone()[0]
        check.close()
        return {
            "benchmark": "sqlite-writer-lock-fairness",
            "research_only": True,
            "sqlite_version": sqlite3.sqlite_version,
            "parameters": {
                "workers": workers,
                "transactions_per_worker": transactions,
                "hold_ms": hold_ms,
                "seed": seed,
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
    parser.add_argument("--workers", type=int, default=6)
    parser.add_argument("--transactions", type=int, default=100)
    parser.add_argument("--hold-ms", type=float, default=0.25)
    parser.add_argument("--seed", type=int, default=17)
    args = parser.parse_args()
    if args.workers < 2 or args.workers > 32:
        parser.error("--workers must be between 2 and 32")
    if args.transactions < 1 or args.transactions > 10000:
        parser.error("--transactions must be between 1 and 10000")
    if not 0 <= args.hold_ms <= 100:
        parser.error("--hold-ms must be between 0 and 100")

    report = run_probe(
        workers=args.workers,
        transactions=args.transactions,
        hold_ms=args.hold_ms,
        seed=args.seed,
    )
    print(json.dumps(report, indent=2, sort_keys=True))
    if report["failures"] or report["completed_transactions"] != report["expected_transactions"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
