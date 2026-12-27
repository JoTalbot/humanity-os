"""Cross-process contention probe for the external SQLite quota authority.

Runs independent spawned processes against one disposable authority database.
It measures serialized hold latency and verifies the authority's quota invariant;
it does not model network latency, replication, failover, or production traffic.
Run: python benchmarks/probe_external_quota_authority_contention.py
"""
from __future__ import annotations

import argparse
import json
import multiprocessing
import queue
import sqlite3
import statistics
import tempfile
import time
from pathlib import Path
from typing import Any

from research_prototypes.external_quota_authority import (
    QuotaExceeded,
    SQLiteQuotaAuthority,
)

MAX_WORKERS = 16
MAX_ATTEMPTS = 5_000
MAX_QUOTA = 1_000_000


def _worker(
    database: str,
    worker_id: int,
    attempts: int,
    amount: int,
    quota: int,
    mode: str,
    barrier: Any,
    output: Any,
) -> None:
    authority = SQLiteQuotaAuthority(database, {"global": quota})
    latencies: list[float] = []
    admitted = rejected = 0
    error: str | None = None
    try:
        barrier.wait(timeout=30)
        for index in range(attempts):
            key = (
                "shared-idempotency-key"
                if mode == "shared"
                else f"{worker_id}:{index}"
            )
            started = time.perf_counter_ns()
            try:
                authority.hold(key, "global", amount)
                admitted += 1
            except QuotaExceeded:
                rejected += 1
            latencies.append((time.perf_counter_ns() - started) / 1_000_000)
    except (OSError, RuntimeError, ValueError, sqlite3.Error) as exc:
        error = f"{type(exc).__name__}: {exc}"
    finally:
        output.put({
            "worker": worker_id,
            "admitted_calls": admitted,
            "quota_rejections": rejected,
            "latencies_ms": latencies,
            "error": error,
        })


def _percentile(values: list[float], fraction: float) -> float:
    ordered = sorted(values)
    if not ordered:
        return 0.0
    index = max(0, min(len(ordered) - 1, round((len(ordered) - 1) * fraction)))
    return ordered[index]


def run_scenario(
    workers: int = 4,
    attempts_per_worker: int = 100,
    amount: int = 1,
    quota: int = 100,
    mode: str = "unique",
) -> dict[str, Any]:
    if not 1 <= workers <= MAX_WORKERS:
        raise ValueError(f"workers must be in [1, {MAX_WORKERS}]")
    if not 1 <= attempts_per_worker <= MAX_ATTEMPTS:
        raise ValueError(f"attempts_per_worker must be in [1, {MAX_ATTEMPTS}]")
    if not 1 <= amount <= quota <= MAX_QUOTA:
        raise ValueError("require 1 <= amount <= quota <= MAX_QUOTA")
    if mode not in {"unique", "shared"}:
        raise ValueError("mode must be unique or shared")
    total_attempts = workers * attempts_per_worker
    if total_attempts > MAX_ATTEMPTS:
        raise ValueError(f"total attempts must not exceed {MAX_ATTEMPTS}")

    context = multiprocessing.get_context("spawn")
    with tempfile.TemporaryDirectory(prefix="quota-authority-contention-") as directory:
        database = Path(directory) / "authority.sqlite"
        authority = SQLiteQuotaAuthority(database, {"global": quota})
        barrier, output = context.Barrier(workers), context.Queue()
        processes = [
            context.Process(
                target=_worker,
                args=(
                    str(database),
                    worker_id,
                    attempts_per_worker,
                    amount,
                    quota,
                    mode,
                    barrier,
                    output,
                ),
            )
            for worker_id in range(workers)
        ]
        started = time.monotonic()
        for process in processes:
            process.start()

        # Drain worker results before joining: Queue's feeder thread can block
        # process shutdown when several large latency samples fill its pipe.
        deadline = started + 120
        results = []
        while len(results) < len(processes) and time.monotonic() < deadline:
            try:
                results.append(output.get(timeout=min(0.25, deadline - time.monotonic())))
            except queue.Empty:
                received_workers = {result["worker"] for result in results}
                missing_dead_workers = [
                    index
                    for index, process in enumerate(processes)
                    if not process.is_alive() and index not in received_workers
                ]
                if missing_dead_workers:
                    break

        for process in processes:
            process.join(max(0.0, deadline - time.monotonic()))
        timed_out = [process.name for process in processes if process.is_alive()]
        for process in processes:
            if process.is_alive():
                process.terminate()
        for process in processes:
            process.join(5)
            if process.is_alive() and hasattr(process, "kill"):
                process.kill()
                process.join(5)
        output.close()
        if timed_out:
            raise TimeoutError(f"workers exceeded 120-second deadline: {timed_out}")
        bad_exitcodes = [process.exitcode for process in processes if process.exitcode != 0]
        if bad_exitcodes:
            raise RuntimeError(f"worker exit codes: {bad_exitcodes}")
        if len(results) != len(processes):
            received_workers = {result["worker"] for result in results}
            missing_workers = sorted(set(range(len(processes))) - received_workers)
            raise RuntimeError(f"missing worker results: {missing_workers}")

        errors = [result["error"] for result in results if result["error"]]
        if errors:
            raise RuntimeError(f"worker errors: {errors}")
        latencies = [latency for result in results for latency in result["latencies_ms"]]
        expected_reservations = (
            1 if mode == "shared" else min(total_attempts, quota // amount)
        )
        if authority.used("global") != expected_reservations * amount:
            raise AssertionError(
                f"quota mismatch: expected {expected_reservations * amount}, "
                f"observed {authority.used('global')}"
            )
        with sqlite3.connect(database) as connection:
            reservation_count = connection.execute(
                "SELECT COUNT(*) FROM reservations"
            ).fetchone()[0]
        if reservation_count != expected_reservations:
            raise AssertionError(
                f"reservation count mismatch: expected {expected_reservations}, "
                f"observed {reservation_count}"
            )
        elapsed = time.monotonic() - started
        return {
            "mode": mode,
            "workers": workers,
            "attempts_per_worker": attempts_per_worker,
            "total_attempts": total_attempts,
            "amount": amount,
            "quota": quota,
            "elapsed_seconds": round(elapsed, 6),
            "operations_per_second": round(total_attempts / elapsed, 2),
            "hold_latency_ms_p50": round(statistics.median(latencies), 3),
            "hold_latency_ms_p95": round(_percentile(latencies, 0.95), 3),
            "admitted_calls": sum(result["admitted_calls"] for result in results),
            "quota_rejections": sum(result["quota_rejections"] for result in results),
            "durable_reservations": reservation_count,
            "authority_used": authority.used("global"),
            "quota_invariant": "PASS",
        }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--attempts-per-worker", type=int, default=100)
    parser.add_argument("--amount", type=int, default=1)
    parser.add_argument("--quota", type=int, default=100)
    parser.add_argument("--mode", choices=("unique", "shared"), default="unique")
    args = parser.parse_args()
    print(json.dumps({
        "benchmark": "external-sqlite-quota-authority-contention",
        "sqlite_version": sqlite3.sqlite_version,
        "scenario": run_scenario(**vars(args)),
        "interpretation": (
            "Synthetic same-host cross-process serialization probe. Compare unique-key "
            "quota saturation with shared-key idempotency replay; do not infer remote "
            "authority throughput or failover behavior from these measurements."
        ),
    }, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
