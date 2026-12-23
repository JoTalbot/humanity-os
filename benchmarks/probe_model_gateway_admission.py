"""Dependency-free burst probe for model-provider admission-control strategies.

This synthetic capacity experiment compares unbounded dispatch, semaphore
throttling, and bounded non-blocking admission. It is not a production load test.
"""
from __future__ import annotations

import argparse
import asyncio
import math
import statistics
import time
from dataclasses import dataclass, field


@dataclass
class Metrics:
    accepted: int = 0
    rejected: int = 0
    completed: int = 0
    failed: int = 0
    cancelled: int = 0
    active: int = 0
    peak_active: int = 0
    peak_waiters: int = 0
    peak_queue: int = 0
    outstanding: int = 0
    peak_outstanding: int = 0
    latencies_ms: list[float] = field(default_factory=list)


async def provider_call(
    service_ms: float, metrics: Metrics, *, fail: bool = False
) -> None:
    metrics.active += 1
    metrics.peak_active = max(metrics.peak_active, metrics.active)
    try:
        await asyncio.sleep(service_ms / 1000)
        if fail:
            raise RuntimeError("synthetic provider failure")
    except asyncio.CancelledError:
        metrics.cancelled += 1
        raise
    except RuntimeError:
        metrics.failed += 1
    else:
        metrics.completed += 1
    finally:
        metrics.active -= 1


async def run_unbounded(
    requests: int, service_ms: float, fail_every: int
) -> Metrics:
    metrics = Metrics(accepted=requests)

    async def one(request_id: int) -> None:
        started = time.perf_counter()
        should_fail = bool(fail_every and (request_id + 1) % fail_every == 0)
        await provider_call(service_ms, metrics, fail=should_fail)
        metrics.latencies_ms.append((time.perf_counter() - started) * 1000)

    await asyncio.gather(*(one(i) for i in range(requests)))
    return metrics


async def run_semaphore(
    requests: int, concurrency: int, service_ms: float, fail_every: int
) -> Metrics:
    metrics = Metrics(accepted=requests)
    semaphore = asyncio.Semaphore(concurrency)
    waiting = 0

    async def one(request_id: int) -> None:
        nonlocal waiting
        started = time.perf_counter()
        waiting += 1
        metrics.peak_waiters = max(metrics.peak_waiters, max(0, waiting - concurrency))
        queued = True
        try:
            await semaphore.acquire()
            waiting -= 1
            queued = False
            try:
                should_fail = bool(
                    fail_every and (request_id + 1) % fail_every == 0
                )
                await provider_call(service_ms, metrics, fail=should_fail)
            finally:
                semaphore.release()
        finally:
            if queued:
                waiting -= 1
        metrics.latencies_ms.append((time.perf_counter() - started) * 1000)

    await asyncio.gather(*(one(i) for i in range(requests)))
    return metrics


async def run_bounded_admission(
    requests: int,
    concurrency: int,
    queue_capacity: int,
    service_ms: float,
    fail_every: int,
) -> Metrics:
    metrics = Metrics()
    queue: asyncio.Queue[tuple[int, float] | None] = asyncio.Queue(
        maxsize=queue_capacity
    )

    async def worker() -> None:
        while True:
            item = await queue.get()
            try:
                if item is None:
                    return
                request_id, started = item
                should_fail = bool(
                    fail_every and (request_id + 1) % fail_every == 0
                )
                await provider_call(service_ms, metrics, fail=should_fail)
                metrics.latencies_ms.append((time.perf_counter() - started) * 1000)
            finally:
                if item is not None:
                    metrics.outstanding -= 1
                # Provider exceptions are accounted inside provider_call, so a
                # single failed request cannot silently kill a queue worker.
                queue.task_done()

    workers = [asyncio.create_task(worker()) for _ in range(concurrency)]
    # Simultaneous burst: reject immediately once active workers plus the
    # bounded waiting queue are occupied; do not create per-request waiters.
    for request_id in range(requests):
        started = time.perf_counter()
        try:
            queue.put_nowait((request_id, started))
            metrics.accepted += 1
            metrics.outstanding += 1
            metrics.peak_outstanding = max(
                metrics.peak_outstanding, metrics.outstanding
            )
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
    values = sorted(metrics.latencies_ms)
    p95_index = max(0, math.ceil(0.95 * len(values)) - 1) if values else 0
    p95 = values[p95_index] if values else 0.0
    mean = statistics.fmean(values) if values else 0.0
    return (
        f"{name:18} accepted={metrics.accepted:5} rejected={metrics.rejected:5} "
        f"completed={metrics.completed:5} failed={metrics.failed:5} "
        f"cancelled={metrics.cancelled:5} peak_provider={metrics.peak_active:5} "
        f"peak_outstanding={metrics.peak_outstanding:5} "
        f"peak_waiters={metrics.peak_waiters:5} peak_queue={metrics.peak_queue:5} "
        f"mean_ms={mean:8.2f} p95_ms={p95:8.2f} wall_ms={elapsed_ms:8.2f}"
    )


def assert_invariants(
    name: str, metrics: Metrics, *, max_active: int, max_waiters: int | None = None
) -> None:
    assert metrics.active == 0, f"{name}: active provider calls leaked"
    accounted = metrics.completed + metrics.failed + metrics.cancelled
    assert accounted == metrics.accepted, (
        f"{name}: accepted={metrics.accepted}, accounted={accounted}"
    )
    assert metrics.peak_active <= max_active, f"{name}: provider concurrency exceeded"
    if max_waiters is not None:
        assert metrics.peak_waiters <= max_waiters, f"{name}: waiter count exceeded"


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--requests", type=int, default=256)
    parser.add_argument("--concurrency", type=int, default=8)
    parser.add_argument("--queue-capacity", type=int, default=16)
    parser.add_argument("--service-ms", type=float, default=20.0)
    parser.add_argument(
        "--fail-every",
        type=int,
        default=0,
        help="inject a synthetic provider failure for every Nth request (0 disables)",
    )
    args = parser.parse_args()
    if (
        args.requests < 1
        or args.concurrency < 1
        or args.queue_capacity < 1
        or args.service_ms < 0
        or args.fail_every < 0
    ):
        parser.error(
            "requests, concurrency and queue-capacity must be positive; "
            "service-ms and fail-every must be non-negative"
        )

    strategies = (
        (
            "unbounded",
            lambda: run_unbounded(args.requests, args.service_ms, args.fail_every),
        ),
        (
            "semaphore",
            lambda: run_semaphore(
                args.requests, args.concurrency, args.service_ms, args.fail_every
            ),
        ),
        (
            "bounded-admission",
            lambda: run_bounded_admission(
                args.requests,
                args.concurrency,
                args.queue_capacity,
                args.service_ms,
                args.fail_every,
            ),
        ),
    )
    for name, run in strategies:
        started = time.perf_counter()
        metrics = await run()
        elapsed_ms = (time.perf_counter() - started) * 1000
        if name == "bounded-admission":
            assert metrics.peak_outstanding <= args.concurrency + args.queue_capacity
            assert metrics.outstanding == 0
            assert_invariants(name, metrics, max_active=args.concurrency)
        elif name == "semaphore":
            assert_invariants(
                name,
                metrics,
                max_active=args.concurrency,
                max_waiters=max(0, args.requests - args.concurrency),
            )
        else:
            assert_invariants(name, metrics, max_active=args.requests)
        print(summarize(name, metrics, elapsed_ms))


if __name__ == "__main__":
    asyncio.run(main())
