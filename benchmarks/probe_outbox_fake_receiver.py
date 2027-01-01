"""Synthetic throughput/contention probe for the durable fake receiver.

Run from the repository root:
    python benchmarks/probe_outbox_fake_receiver.py --operations 2000 --workers 8

Results are descriptive local measurements, not CI thresholds or provider claims.
"""
from __future__ import annotations

import argparse
import json
import math
import statistics
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from research_prototypes.outbox_fake_receiver import SQLiteFakeReceiver


def percentile(values: list[float], fraction: float) -> float:
    """Return the nearest-rank percentile (p95 is rank ceil(0.95 * n))."""
    if not 0 <= fraction <= 1:
        raise ValueError("percentile_fraction_must_be_between_zero_and_one")
    ordered = sorted(values)
    if not ordered:
        return 0.0
    index = min(len(ordered) - 1, max(0, math.ceil(len(ordered) * fraction) - 1))
    return ordered[index]


def run_scenario(
    database: Path, *, scenario: str, operations: int, workers: int
) -> dict[str, object]:
    # Establish the persistent WAL mode and schema before concurrent workers
    # open their connections; benchmark timing excludes one-time setup.
    with SQLiteFakeReceiver(database):
        pass
    latencies: list[float] = []
    latency_lock = threading.Lock()
    started = time.perf_counter()

    def worker(worker_index: int) -> None:
        local_latencies = []
        # Each worker owns one persistent SQLite connection, matching the
        # connection lifetime of a long-running dispatcher worker.
        with SQLiteFakeReceiver(database) as receiver:
            for index in range(worker_index, operations, workers):
                if scenario == "hot-key":
                    key = "one-shared-idempotency-key"
                    request = {"amount": 17, "currency": "USD"}
                elif scenario == "mixed" and index % 10 == 0:
                    # 10% duplicate traffic on one hot key, 90% independent.
                    key = "mixed-hot-key"
                    request = {"amount": 17, "currency": "USD"}
                else:
                    prefix = "mixed" if scenario == "mixed" else "independent"
                    key = f"{prefix}-{index}"
                    request = {"amount": index, "currency": "USD"}

                before = time.perf_counter()
                receiver.apply(
                    scope="bench:payments:create",
                    idempotency_key=key,
                    request=request,
                )
                local_latencies.append(time.perf_counter() - before)

        with latency_lock:
            latencies.extend(local_latencies)

    with ThreadPoolExecutor(max_workers=workers) as pool:
        list(pool.map(worker, range(workers)))
    elapsed = time.perf_counter() - started

    with SQLiteFakeReceiver(database) as receiver:
        effects = receiver.effect_count()

    duplicate_count = (operations + 9) // 10 if scenario == "mixed" else 0
    expected_effects = (
        1 if scenario == "hot-key" else
        operations - duplicate_count + (1 if scenario == "mixed" else 0)
    )
    if effects != expected_effects:
        raise RuntimeError(
            f"effect_count_mismatch:{scenario}:expected={expected_effects}:observed={effects}"
        )
    return {
        "scenario": scenario,
        "operations": operations,
        "workers": workers,
        "elapsed_seconds": round(elapsed, 6),
        "operations_per_second": round(operations / elapsed, 2) if elapsed else 0,
        "latency_ms_p50": round(percentile(latencies, 0.50) * 1000, 3),
        "latency_ms_p95": round(percentile(latencies, 0.95) * 1000, 3),
        "latency_ms_mean": round(statistics.fmean(latencies) * 1000, 3),
        "committed_effects": effects,
        "expected_effects": expected_effects,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--operations", type=int, default=1000)
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument(
        "--scenario",
        choices=("independent", "hot-key", "mixed", "all"),
        default="all",
    )
    args = parser.parse_args()
    if args.operations < 1 or args.workers < 1:
        parser.error("--operations and --workers must be positive")

    scenarios = (
        ("independent", "hot-key", "mixed")
        if args.scenario == "all"
        else (args.scenario,)
    )
    results = []
    for scenario in scenarios:
        with tempfile.TemporaryDirectory(prefix="outbox-receiver-bench-") as tmp:
            results.append(
                run_scenario(
                    Path(tmp) / "receiver.sqlite",
                    scenario=scenario,
                    operations=args.operations,
                    workers=args.workers,
                )
            )
    print(json.dumps(results, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
