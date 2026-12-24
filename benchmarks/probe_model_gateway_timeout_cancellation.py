#!/usr/bin/env python3
"""Probe asyncio.wait_for when a provider suppresses task cancellation.

Run with: python benchmarks/probe_model_gateway_timeout_cancellation.py
This is a synthetic event-loop experiment, not a provider or production benchmark.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import time
from typing import Any


async def cooperative_provider() -> str:
    await asyncio.sleep(60)
    return "unexpected"


async def cancellation_suppressing_provider(
    cancellation_seen: asyncio.Event, release: asyncio.Event
) -> str:
    try:
        await asyncio.sleep(60)
    except asyncio.CancelledError:
        cancellation_seen.set()
        # Deliberately violate the usual cancellation-cooperation expectation.
        await release.wait()
        return "late-result-after-cancellation"


async def run_probe(timeout_seconds: float, release_delay: float) -> dict[str, Any]:
    cooperative_started = time.perf_counter()
    try:
        await asyncio.wait_for(cooperative_provider(), timeout=timeout_seconds)
    except TimeoutError:
        cooperative_elapsed = time.perf_counter() - cooperative_started
    else:
        raise AssertionError("cooperative provider unexpectedly completed")

    cancellation_seen = asyncio.Event()
    release = asyncio.Event()
    started = time.perf_counter()
    task = asyncio.create_task(
        asyncio.wait_for(
            cancellation_suppressing_provider(cancellation_seen, release),
            timeout=timeout_seconds,
        )
    )

    await asyncio.wait_for(cancellation_seen.wait(), timeout=1.0)
    await asyncio.sleep(release_delay)
    pending_after_timeout = not task.done()
    elapsed_before_release = time.perf_counter() - started
    release.set()
    late_result = await asyncio.wait_for(task, timeout=1.0)
    total_elapsed = time.perf_counter() - started

    assert pending_after_timeout, "wait_for unexpectedly completed before provider released"
    assert late_result == "late-result-after-cancellation"
    assert total_elapsed >= timeout_seconds + release_delay * 0.8

    return {
        "cooperative": {
            "timeout_seconds": timeout_seconds,
            "elapsed_seconds": round(cooperative_elapsed, 6),
            "timed_out": True,
        },
        "cancellation_suppressed": {
            "timeout_seconds": timeout_seconds,
            "release_delay_seconds": release_delay,
            "pending_after_timeout": pending_after_timeout,
            "elapsed_before_release_seconds": round(elapsed_before_release, 6),
            "total_elapsed_seconds": round(total_elapsed, 6),
            "wait_for_returned": late_result,
        },
        "interpretation": (
            "asyncio.wait_for requests cancellation at its deadline but waits for "
            "the wrapped coroutine to finish cancellation; a coroutine that suppresses "
            "CancelledError can delay completion and even return a late result."
        ),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--timeout", type=float, default=0.05)
    parser.add_argument("--release-delay", type=float, default=0.10)
    args = parser.parse_args()
    if not 0.001 <= args.timeout <= 1.0:
        parser.error("--timeout must be between 0.001 and 1.0 seconds")
    if not 0.01 <= args.release_delay <= 2.0:
        parser.error("--release-delay must be between 0.01 and 2.0 seconds")
    print(json.dumps(asyncio.run(run_probe(args.timeout, args.release_delay)), indent=2))


if __name__ == "__main__":
    main()
