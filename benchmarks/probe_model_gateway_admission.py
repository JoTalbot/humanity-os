"""Dependency-free burst probe for model-provider admission-control strategies.

This synthetic capacity experiment compares unbounded dispatch, semaphore
throttling, and bounded non-blocking admission. It is not a production load test.
"""
from __future__ import annotations

import argparse
import asyncio
import statistics
import time
from dataclasses import dataclass


@dataclass
class Metrics:
    accepted: int = 0
    rejected: int = 0
    completed: int = 0
    active: int = 0
    peak_active: int = 0
    peak_waiters: int = 0
    peak_queue: int = 0
    latencies_ms: list[float] | None = None

    def __post_init__(self) -> None:
        self.latencies_ms = []


async def provider_call(service_ms: float, metrics: Metrics) -> None:
    metrics.active += 1
    metrics.peak_active = max(metrics.peak_active, metrics.active)
    try:
        await asyncio.sleep(service_ms / 1000)
    finally:
        metrics.active -= 1
        metrics.completed += 1


async def run_unbounded(requests: int, service_ms: float) -> Metrics:
    metrics = Metrics(accepted=requests)

    async def one() -> None:
        started = time.perf_counter()
        await provider_call(service_ms, metrics)
        metrics.latencies_ms.append((time.perf_counter() - started) * 1000)

    await asyncio.gather(*(one() for _ in range(requests)))
    return metrics


async def run_semaphore(requests: int, concurrency: int, service_ms: float) -> Metrics:
    metrics = Metrics(accepted=requests)
    semaphore = asyncio.Semaphore(concurrency)
    waiting = 0

    async def one() -> None:
        nonlocal waiting
        started = time.perf_counter()
        waiting += 1
        metrics.peak_waiters = max(metrics.peak_waiters, max(0, waiting - concurrency))
        try:
            async with semaphore:
                waiting -= 1
                await provider_call(service_ms, metrics)
        finally:
            if waiting > 0 and semaphore.locked():
                waiting -= 1
        metrics.latencies_ms.append((time.perf_counter() - started) * 1000)

    await asyncio.gather(*(one() for _ in range(requests)))
    return metrics


async def run_bounded_admission(
    requests: int, concurrency: int, queue_capacity: int, service_ms: float
) -> Metrics:
    metrics = Metrics()
    queue: asyncio.Queue[tuple[int, float] | None] = asyncio.Queue(maxsize=queue_capacity)

    async def worker() -> None:
        while True:
            item = await queue.get()
            try:
                if item is None:
                    return
                _, started = item
                await provider_call(service_ms, metrics)
                metrics.latencies_ms.append((time.perf_counter() - started) * 1000)
            finally:
                queue.task_done()

    workers = [asyncio.create_task(worker()) for _ in range(concurrency)]
    # Simultaneous burst: reject immediately once active workers plus the
    # bounded waiting queue are occupied; do not create per-request waiters.
    for request_id in range(requests):
        started = time.perf_counter()
        try:
            queue.put_nowait((request_id, started))
            metrics.accepted += 1
            metrics.peak_queue = max(metrics.peak_queue, queue.qsize())
        except asyncio.QueueFull:
            metrics.rejected += 1
        await asyncio.sleep(0)
    await queue.join()
    for _ in workers:
        await queue.put(None)
    await asyncio.gather(*workers)
    return metrics


def summarize(name: str, metrics: Metrics, elapsed_ms: float) -> str:
    values = sorted(metrics.latencies_ms or [])
    p95 = values[min(len(values) - 1, int(len(values) * 0.95))] if values else 0.0
    mean = statistics.fmean(values) if values else 0.0
    return (
        f"{name:18} accepted={metrics.accepted:5} rejected={metrics.rejected:5} "
        f"completed={metrics.completed:5} peak_provider={metrics.peak_active:5} "
        f"peak_waiters={metrics.peak_waiters:5} peak_queue={metrics.peak_queue:5} "
        f"mean_ms={mean:8.2f} p95_ms={p95:8.2f} wall_ms={elapsed_ms:8.2f}"
    )


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--requests", type=int, default=256)
    parser.add_argument("--concurrency", type=int, default=8)
    parser.add_argument("--queue-capacity", type=int, default=16)
    parser.add_argument("--service-ms", type=float, default=20.0)
    args = parser.parse_args()
    if (
        args.requests < 1
        or args.concurrency < 1
        or args.queue_capacity < 1
        or args.service_ms < 0
    ):
        parser.error(
            "requests, concurrency and queue-capacity must be positive; "
            "service-ms must be non-negative"
        )

    strategies = (
        ("unbounded", lambda: run_unbounded(args.requests, args.service_ms)),
        (
            "semaphore",
            lambda: run_semaphore(args.requests, args.concurrency, args.service_ms),
        ),
        (
            "bounded-admission",
            lambda: run_bounded_admission(
                args.requests, args.concurrency, args.queue_capacity, args.service_ms
            ),
        ),
    )
    for name, run in strategies:
        started = time.perf_counter()
        metrics = await run()
        elapsed_ms = (time.perf_counter() - started) * 1000
        print(summarize(name, metrics, elapsed_ms))


if __name__ == "__main__":
    asyncio.run(main())
