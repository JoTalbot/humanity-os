"""Synthetic asyncio benchmark for provider request/token rate budgets.

This is a research model, not a production limiter or provider integration.
Run with: python benchmarks/benchmark_model_gateway_token_budget.py
"""
from __future__ import annotations

import argparse
import asyncio
import json
import math
import random
import statistics
import time
from collections import deque
from dataclasses import dataclass
from typing import Sequence


@dataclass(frozen=True)
class WorkItem:
    estimated_tokens: int
    service_ms: float


class TokenBucket:
    def __init__(self, *, rate_per_second: float, capacity: float) -> None:
        if not math.isfinite(rate_per_second) or rate_per_second <= 0:
            raise ValueError("rate_per_second must be finite and positive")
        if not math.isfinite(capacity) or capacity <= 0:
            raise ValueError("capacity must be finite and positive")
        self.rate = rate_per_second
        self.capacity = capacity
        self.tokens = capacity
        self.updated_at = time.perf_counter()

    def refill(self, now: float) -> None:
        elapsed = max(0.0, now - self.updated_at)
        self.tokens = min(self.capacity, self.tokens + elapsed * self.rate)
        self.updated_at = now

    def wait_for(self, amount: float) -> float:
        return max(0.0, amount - self.tokens) / self.rate

    def consume(self, amount: float) -> None:
        if amount > self.tokens + 1e-9:
            raise RuntimeError("token bucket underflow")
        self.tokens = max(0.0, self.tokens - amount)


class AdmissionController:
    """FIFO admission requiring concurrency, request, and token capacity."""

    def __init__(
        self,
        *,
        concurrency: int,
        request_rate: float | None,
        request_burst: float | None,
        token_rate: float | None,
        token_burst: float | None,
    ) -> None:
        if concurrency < 1:
            raise ValueError("concurrency must be positive")
        self.concurrency = concurrency
        self.request_bucket = (
            TokenBucket(rate_per_second=request_rate, capacity=request_burst)
            if request_rate is not None and request_burst is not None
            else None
        )
        self.token_bucket = (
            TokenBucket(rate_per_second=token_rate, capacity=token_burst)
            if token_rate is not None and token_burst is not None
            else None
        )
        self.condition = asyncio.Condition()
        self.waiters: deque[object] = deque()
        self.active = 0
        self.peak_active = 0
        self.peak_waiters = 0
        self.admissions: list[tuple[float, int]] = []

    async def acquire(self, estimated_tokens: int) -> float:
        if estimated_tokens < 1:
            raise ValueError("estimated_tokens must be positive")
        if self.token_bucket and estimated_tokens > self.token_bucket.capacity:
            raise ValueError("request token estimate exceeds token-bucket burst capacity")

        queued_at = time.perf_counter()
        ticket = object()
        async with self.condition:
            self.waiters.append(ticket)
            self.peak_waiters = max(self.peak_waiters, len(self.waiters))
            try:
                while True:
                    now = time.perf_counter()
                    if self.request_bucket:
                        self.request_bucket.refill(now)
                    if self.token_bucket:
                        self.token_bucket.refill(now)

                    is_head = self.waiters[0] is ticket
                    has_request = (
                        self.request_bucket is None
                        or self.request_bucket.tokens >= 1.0
                    )
                    has_tokens = (
                        self.token_bucket is None
                        or self.token_bucket.tokens >= estimated_tokens
                    )
                    if is_head and self.active < self.concurrency and has_request and has_tokens:
                        self.waiters.popleft()
                        if self.request_bucket:
                            self.request_bucket.consume(1.0)
                        if self.token_bucket:
                            self.token_bucket.consume(float(estimated_tokens))
                        self.active += 1
                        self.peak_active = max(self.peak_active, self.active)
                        self.admissions.append((now, estimated_tokens))
                        self.condition.notify_all()
                        return now - queued_at

                    timeout: float | None = None
                    if is_head and self.active < self.concurrency:
                        waits = [0.0]
                        if self.request_bucket and not has_request:
                            waits.append(self.request_bucket.wait_for(1.0))
                        if self.token_bucket and not has_tokens:
                            waits.append(self.token_bucket.wait_for(float(estimated_tokens)))
                        timeout = max(waits)

                    try:
                        await asyncio.wait_for(self.condition.wait(), timeout=timeout)
                    except TimeoutError:
                        # A bucket may have refilled; re-check all constraints.
                        pass
            except BaseException:
                try:
                    self.waiters.remove(ticket)
                except ValueError:
                    pass
                self.condition.notify_all()
                raise

    async def release(self) -> None:
        async with self.condition:
            if self.active < 1:
                raise RuntimeError("admission release without an active permit")
            self.active -= 1
            self.condition.notify_all()


async def run_scenario(
    items: Sequence[WorkItem],
    *,
    concurrency: int,
    request_rate: float | None,
    request_burst: float | None,
    token_rate: float | None,
    token_burst: float | None,
) -> dict[str, object]:
    controller = AdmissionController(
        concurrency=concurrency,
        request_rate=request_rate,
        request_burst=request_burst,
        token_rate=token_rate,
        token_burst=token_burst,
    )
    latencies: list[float] = []
    queue_waits: list[float] = []

    async def execute(item: WorkItem) -> None:
        created = time.perf_counter()
        wait = await controller.acquire(item.estimated_tokens)
        queue_waits.append(wait * 1_000)
        try:
            await asyncio.sleep(item.service_ms / 1_000)
        finally:
            await controller.release()
        latencies.append((time.perf_counter() - created) * 1_000)

    started = time.perf_counter()
    await asyncio.gather(*(execute(item) for item in items))
    elapsed = time.perf_counter() - started
    if controller.active != 0 or controller.waiters:
        raise AssertionError("admission controller did not drain")
    if controller.peak_active > concurrency:
        raise AssertionError("concurrency cap exceeded")

    return {
        "concurrency_cap": concurrency,
        "request_rate_per_second": request_rate,
        "request_burst": request_burst,
        "token_rate_per_second": token_rate,
        "token_burst": token_burst,
        "requests": len(items),
        "estimated_tokens_total": sum(item.estimated_tokens for item in items),
        "peak_active": controller.peak_active,
        "peak_waiters": controller.peak_waiters,
        "elapsed_seconds": round(elapsed, 4),
        "throughput_requests_per_second": round(len(items) / elapsed, 2),
        "queue_wait_p50_ms": round(statistics.median(queue_waits), 2),
        "queue_wait_p95_ms": round(percentile(queue_waits, 0.95), 2),
        "latency_p50_ms": round(statistics.median(latencies), 2),
        "latency_p95_ms": round(percentile(latencies, 0.95), 2),
        "admitted_requests": len(controller.admissions),
    }


def percentile(values: Sequence[float], fraction: float) -> float:
    ordered = sorted(values)
    if not ordered:
        return 0.0
    return ordered[max(0, min(len(ordered) - 1, math.ceil(fraction * len(ordered)) - 1))]


async def benchmark(*, count: int, seed: int, concurrency: int) -> dict[str, object]:
    rng = random.Random(seed)
    items = [
        WorkItem(
            estimated_tokens=rng.randint(100, 500),
            service_ms=rng.uniform(12.0, 40.0),
        )
        for _ in range(count)
    ]
    # Identical burst and service-time sequence in every scenario.
    scenarios = [
        ("concurrency_only", None, None, None, None),
        ("request_rate_only", 50.0, 8.0, None, None),
        ("token_rate_only", None, None, 8_000.0, 2_000.0),
        ("request_and_token_rate", 50.0, 8.0, 8_000.0, 2_000.0),
    ]
    results = []
    for name, request_rate, request_burst, token_rate, token_burst in scenarios:
        result = await run_scenario(
            items,
            concurrency=concurrency,
            request_rate=request_rate,
            request_burst=request_burst,
            token_rate=token_rate,
            token_burst=token_burst,
        )
        results.append({"scenario": name, **result})
    return {
        "benchmark": "model-gateway-request-and-token-budgets",
        "runtime": "synthetic asyncio provider; no network calls",
        "seed": seed,
        "workload": {
            "requests": count,
            "arrival_pattern": "simultaneous burst",
            "estimated_tokens_min": min(item.estimated_tokens for item in items),
            "estimated_tokens_max": max(item.estimated_tokens for item in items),
            "service_time_ms_min": round(min(item.service_ms for item in items), 2),
            "service_time_ms_max": round(max(item.service_ms for item in items), 2),
        },
        "scenarios": results,
        "interpretation": (
            "Concurrency limits active work; request and token buckets model separate "
            "provider quotas. Rate limits add queueing and burst capacity changes the "
            "initial admission window. Estimates are not provider-reported token usage."
        ),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--requests", type=int, default=48)
    parser.add_argument("--seed", type=int, default=20261223)
    parser.add_argument("--concurrency", type=int, default=8)
    args = parser.parse_args()
    if args.requests < 1 or args.concurrency < 1:
        parser.error("--requests and --concurrency must be positive")
    print(json.dumps(asyncio.run(benchmark(
        count=args.requests, seed=args.seed, concurrency=args.concurrency
    )), indent=2))


if __name__ == "__main__":
    main()
