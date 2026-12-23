"""Synthetic asyncio admission-control benchmark for model-provider workloads.

Run with:
    python benchmarks/benchmark_model_gateway_admission.py --requests 200
"""
from __future__ import annotations

import argparse
import asyncio
import json
import math
import random
import statistics
import time
from collections.abc import Sequence


def percentile(values: Sequence[float], fraction: float) -> float:
    ordered = sorted(values)
    if not ordered:
        return 0.0
    index = max(0, min(len(ordered) - 1, math.ceil(fraction * len(ordered)) - 1))
    return ordered[index]


async def run_scenario(
    *,
    delays_ms: Sequence[float],
    limit: int | None,
) -> dict[str, object]:
    semaphore = asyncio.Semaphore(limit) if limit is not None else None
    active = 0
    peak_active = 0
    latencies_ms: list[float] = []
    queue_wait_ms: list[float] = []

    async def request(service_ms: float) -> None:
        nonlocal active, peak_active
        created_at = time.perf_counter()
        if semaphore is not None:
            await semaphore.acquire()
        acquired_at = time.perf_counter()
        queue_wait_ms.append((acquired_at - created_at) * 1_000)
        active += 1
        peak_active = max(peak_active, active)
        try:
            await asyncio.sleep(service_ms / 1_000)
        finally:
            active -= 1
            if semaphore is not None:
                semaphore.release()
        latencies_ms.append((time.perf_counter() - created_at) * 1_000)

    started_at = time.perf_counter()
    await asyncio.gather(*(request(delay) for delay in delays_ms))
    elapsed_seconds = time.perf_counter() - started_at

    return {
        "limit": limit if limit is not None else "unbounded",
        "requests": len(delays_ms),
        "max_in_flight": peak_active,
        "elapsed_seconds": round(elapsed_seconds, 4),
        "throughput_requests_per_second": round(len(delays_ms) / elapsed_seconds, 2),
        "latency_p50_ms": round(statistics.median(latencies_ms), 2),
        "latency_p95_ms": round(percentile(latencies_ms, 0.95), 2),
        "queue_wait_p95_ms": round(percentile(queue_wait_ms, 0.95), 2),
    }


async def benchmark(
    *,
    request_count: int,
    base_ms: float,
    jitter_ms: float,
    tail_probability: float,
    tail_ms: float,
    seed: int,
    limits: Sequence[int | None],
) -> dict[str, object]:
    rng = random.Random(seed)
    delays_ms = [
        base_ms
        + rng.expovariate(1 / max(jitter_ms, 0.001))
        + (tail_ms if rng.random() < tail_probability else 0)
        for _ in range(request_count)
    ]
    scenarios = [
        await run_scenario(delays_ms=delays_ms, limit=limit)
        for limit in limits
    ]
    return {
        "benchmark": "model-gateway-admission-control",
        "runtime": "asyncio synthetic provider; no network calls",
        "seed": seed,
        "workload": {
            "requests": request_count,
            "base_service_ms": base_ms,
            "exponential_jitter_mean_ms": jitter_ms,
            "tail_probability": tail_probability,
            "tail_extra_ms": tail_ms,
        },
        "scenarios": scenarios,
        "interpretation": (
            "A semaphore bounds active work but creates queueing delay. "
            "Choose limits only from measured provider capacity, timeout budgets, "
            "fairness requirements, and production telemetry."
        ),
    }


def parse_limits(value: str) -> list[int | None]:
    limits: list[int | None] = []
    for item in value.split(","):
        normalized = item.strip().lower()
        if normalized == "unbounded":
            limits.append(None)
            continue
        try:
            limit = int(normalized)
        except ValueError as exc:
            raise argparse.ArgumentTypeError(
                "limits must be comma-separated positive integers or 'unbounded'"
            ) from exc
        if limit < 1:
            raise argparse.ArgumentTypeError("numeric limits must be positive")
        limits.append(limit)
    if not limits:
        raise argparse.ArgumentTypeError("at least one limit is required")
    if len({str(limit) for limit in limits}) != len(limits):
        raise argparse.ArgumentTypeError("limits must be unique")
    return limits


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--requests", type=int, default=200)
    parser.add_argument("--base-ms", type=float, default=20.0)
    parser.add_argument("--jitter-ms", type=float, default=15.0)
    parser.add_argument("--tail-probability", type=float, default=0.05)
    parser.add_argument("--tail-ms", type=float, default=250.0)
    parser.add_argument("--seed", type=int, default=20261223)
    parser.add_argument(
        "--limits",
        type=parse_limits,
        default=parse_limits("unbounded,1,4,8,16"),
    )
    args = parser.parse_args()
    if args.requests < 1:
        parser.error("--requests must be positive")
    if args.base_ms < 0 or args.jitter_ms < 0 or args.tail_ms < 0:
        parser.error("service-time parameters must be non-negative")
    if not 0 <= args.tail_probability <= 1:
        parser.error("--tail-probability must be between 0 and 1")

    result = asyncio.run(
        benchmark(
            request_count=args.requests,
            base_ms=args.base_ms,
            jitter_ms=args.jitter_ms,
            tail_probability=args.tail_probability,
            tail_ms=args.tail_ms,
            seed=args.seed,
            limits=args.limits,
        )
    )
    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
