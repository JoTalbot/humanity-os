#!/usr/bin/env python3
"""Measure event-loop heartbeat delay for inline vs thread-offloaded subprocess waits.

This is a standard-library-only scheduling probe. It does not import the app,
start FastAPI, invoke bubblewrap, parse documents, or measure production latency.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import subprocess
import sys
import time


def blocking_worker_wait(seconds: float) -> None:
    """Stand in for Popen.communicate(timeout=...) in the parser call path."""
    subprocess.run(
        [sys.executable, "-c", "import time; time.sleep(float(__import__('sys').argv[1]))", str(seconds)],
        check=True,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


async def measure(*, offload: bool, seconds: float, interval: float) -> dict[str, float | str]:
    loop = asyncio.get_running_loop()
    delays: list[float] = []
    stop_at = loop.time() + seconds + 0.15

    async def heartbeat() -> None:
        expected = loop.time() + interval
        while loop.time() < stop_at:
            await asyncio.sleep(max(0.0, expected - loop.time()))
            now = loop.time()
            delays.append(max(0.0, now - expected))
            expected += interval

    task = asyncio.create_task(heartbeat())
    await asyncio.sleep(0)
    started = time.perf_counter()
    if offload:
        await asyncio.to_thread(blocking_worker_wait, seconds)
    else:
        blocking_worker_wait(seconds)
    elapsed = time.perf_counter() - started
    await task
    return {
        "mode": "thread_offloaded" if offload else "inline_blocking",
        "operation_seconds": round(elapsed, 6),
        "max_heartbeat_delay_seconds": round(max(delays, default=0.0), 6),
        "p95_heartbeat_delay_seconds": round(
            sorted(delays)[min(len(delays) - 1, int(len(delays) * 0.95))]
            if delays else 0.0,
            6,
        ),
    }


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seconds", type=float, default=0.20)
    parser.add_argument("--interval-ms", type=float, default=5.0)
    args = parser.parse_args()
    if not 0.02 <= args.seconds <= 5.0 or not 1.0 <= args.interval_ms <= 100.0:
        parser.error("seconds must be 0.02..5 and interval-ms must be 1..100")
    interval = args.interval_ms / 1000.0
    results = [
        await measure(offload=False, seconds=args.seconds, interval=interval),
        await measure(offload=True, seconds=args.seconds, interval=interval),
    ]
    print(json.dumps({
        "probe": "synthetic_event_loop_blocking_wait",
        "heartbeat_interval_seconds": interval,
        "results": results,
        "interpretation": (
            "Compare scheduling delay only. This does not model parser CPU, "
            "memory, SQLite contention, ASGI server concurrency, or production load."
        ),
    }, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
