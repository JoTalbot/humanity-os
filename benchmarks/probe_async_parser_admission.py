"""Synthetic probe for async parser offload, bounded admission, and cancellation.

This standard-library experiment models the blocking parser/store call with a
sleeping worker. It measures event-loop heartbeat lag and verifies that a
cancelled request does not release an admission slot while its thread continues.
It does not execute FastAPI, bubblewrap, SQLite, or real document parsing.
Run: python benchmarks/probe_async_parser_admission.py
"""
from __future__ import annotations

import argparse
import asyncio
import json
import threading
import time


class WorkerLoad:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.active = 0
        self.maximum = 0
        self.started = 0

    def parse(self, delay: float) -> int:
        with self.lock:
            self.active += 1
            self.started += 1
            self.maximum = max(self.maximum, self.active)
            sequence = self.started
        try:
            time.sleep(delay)
            return sequence
        finally:
            with self.lock:
                self.active -= 1


async def heartbeat(period: float, duration: float) -> list[float]:
    delays: list[float] = []
    deadline = time.monotonic() + duration
    target = time.monotonic() + period
    while target < deadline:
        await asyncio.sleep(max(0.0, target - time.monotonic()))
        now = time.monotonic()
        delays.append(max(0.0, now - target))
        target += period
    return delays


def percentile(values: list[float], fraction: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, round((len(ordered) - 1) * fraction))]


async def run_load(mode: str, requests: int, delay: float, period: float, capacity: int) -> dict:
    load = WorkerLoad()
    semaphore = asyncio.Semaphore(capacity) if mode == "bounded" else None

    async def request() -> int:
        if mode == "inline":
            return load.parse(delay)
        if semaphore is None:
            return await asyncio.to_thread(load.parse, delay)
        await semaphore.acquire()
        worker = asyncio.create_task(asyncio.to_thread(load.parse, delay))

        # Release only when the underlying thread has really returned. A cancelled
        # request must not make a still-running parser invisible to admission.
        def release_when_worker_finishes(done: asyncio.Task) -> None:
            semaphore.release()
            if not done.cancelled():
                done.exception()  # consume an exception if the awaiting request vanished

        worker.add_done_callback(release_when_worker_finishes)
        return await asyncio.shield(worker)

    started = time.monotonic()
    heartbeat_task = asyncio.create_task(heartbeat(period, delay * requests + 0.25))
    results = await asyncio.gather(*(request() for _ in range(requests)))
    delays = await heartbeat_task
    elapsed = time.monotonic() - started
    return {
        "mode": mode,
        "requests": requests,
        "workers_completed": len(results),
        "max_active_workers": load.maximum,
        "elapsed_seconds": round(elapsed, 4),
        "heartbeat_samples": len(delays),
        "heartbeat_lag_ms_p50": round(percentile(delays, .50) * 1000, 3),
        "heartbeat_lag_ms_p95": round(percentile(delays, .95) * 1000, 3),
        "heartbeat_lag_ms_max": round(max(delays, default=0.0) * 1000, 3),
    }


async def cancellation_invariant(capacity: int, delay: float) -> dict:
    load = WorkerLoad()
    semaphore = asyncio.Semaphore(capacity)
    release_events: list[float] = []

    async def bounded_worker() -> int:
        await semaphore.acquire()
        worker = asyncio.create_task(asyncio.to_thread(load.parse, delay))

        def finished(done: asyncio.Task) -> None:
            release_events.append(time.monotonic())
            semaphore.release()
            if not done.cancelled():
                done.exception()

        worker.add_done_callback(finished)
        return await asyncio.shield(worker)

    initial = [asyncio.create_task(bounded_worker()) for _ in range(capacity)]
    await asyncio.sleep(0.03)
    initial[0].cancel()
    try:
        await initial[0]
    except asyncio.CancelledError:
        pass
    overflow = asyncio.create_task(bounded_worker())
    await asyncio.sleep(0.03)
    active_after_cancel = load.active
    third_started_before_release = load.started > capacity
    await asyncio.gather(*initial[1:], overflow)
    return {
        "capacity": capacity,
        "max_active_workers": load.maximum,
        "active_workers_while_cancelled_thread_continues": active_after_cancel,
        "third_worker_started_before_a_slot_was_really_free": third_started_before_release,
        "worker_completion_releases": len(release_events),
        "invariant_passed": load.maximum <= capacity and not third_started_before_release,
    }


async def main_async(args: argparse.Namespace) -> None:
    results = [
        await run_load("inline", args.requests, args.parse_ms / 1000, args.heartbeat_ms / 1000, args.capacity),
        await run_load("unbounded", args.requests, args.parse_ms / 1000, args.heartbeat_ms / 1000, args.capacity),
        await run_load("bounded", args.requests, args.parse_ms / 1000, args.heartbeat_ms / 1000, args.capacity),
    ]
    cancellation = await cancellation_invariant(args.capacity, args.parse_ms / 1000)
    print(json.dumps({
        "benchmark": "async-parser-offload-admission-cancellation",
        "parameters": vars(args),
        "scenarios": results,
        "cancellation_invariant": cancellation,
        "interpretation": (
            "Synthetic scheduling evidence only. Inline blocking stalls the event loop; "
            "thread offload restores heartbeat scheduling; bounded admission caps active "
            "workers; cancellation does not free capacity until the thread exits. "
            "No ASGI, parser, memory, SQLite, or production SLO claim is made."
        ),
    }, indent=2, sort_keys=True))
    if not cancellation["invariant_passed"]:
        raise SystemExit("bounded cancellation invariant failed")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--requests", type=int, default=8)
    parser.add_argument("--parse-ms", type=int, default=120)
    parser.add_argument("--heartbeat-ms", type=int, default=5)
    parser.add_argument("--capacity", type=int, default=2)
    args = parser.parse_args()
    if min(args.requests, args.parse_ms, args.heartbeat_ms, args.capacity) < 1:
        parser.error("all arguments must be positive")
    if args.parse_ms < 100:
        parser.error("--parse-ms must be at least 100 for deterministic cancellation timing")
    if args.capacity >= args.requests:
        parser.error("capacity must be smaller than request count")
    asyncio.run(main_async(args))


if __name__ == "__main__":
    main()
