"""Compare asyncio.wait_for and asyncio.timeout with cancellation-suppressing providers.

Run with: python benchmarks/probe_model_gateway_timeout_cancellation.py
This is a synthetic event-loop experiment, not a provider or production benchmark.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import time
from collections.abc import Awaitable, Callable
from typing import Any

TimeoutMode = str
ProviderCall = Callable[[], Awaitable[str]]


async def cooperative_provider() -> str:
    await asyncio.sleep(60)
    return "unexpected"


async def _call_with_timeout(
    mode: TimeoutMode, provider: ProviderCall, timeout_seconds: float
) -> str:
    if mode == "wait_for":
        return await asyncio.wait_for(provider(), timeout=timeout_seconds)
    if mode == "timeout_context":
        async with asyncio.timeout(timeout_seconds):
            return await provider()
    raise ValueError(f"Unknown timeout mode: {mode}")


async def _probe_cooperative(mode: TimeoutMode, timeout_seconds: float) -> dict[str, Any]:
    started = time.perf_counter()
    try:
        await _call_with_timeout(mode, cooperative_provider, timeout_seconds)
    except TimeoutError:
        elapsed = time.perf_counter() - started
    else:
        raise AssertionError(f"{mode} did not time out a cooperative provider")
    return {
        "timeout_seconds": timeout_seconds,
        "elapsed_seconds": round(elapsed, 6),
        "timed_out": True,
    }


async def _probe_suppressed_cancellation(
    mode: TimeoutMode, timeout_seconds: float, release_delay: float
) -> dict[str, Any]:
    cancellation_seen = asyncio.Event()
    release = asyncio.Event()

    async def provider() -> str:
        try:
            await asyncio.sleep(60)
        except asyncio.CancelledError:
            cancellation_seen.set()
            # Deliberately violate the usual cancellation-cooperation expectation.
            await release.wait()
            return "late-result-after-cancellation"

    started = time.perf_counter()
    task = asyncio.create_task(
        _call_with_timeout(mode, provider, timeout_seconds)
    )
    try:
        await asyncio.wait_for(
            cancellation_seen.wait(), timeout=max(1.0, timeout_seconds * 10)
        )
        await asyncio.sleep(release_delay)
        pending_after_timeout = not task.done()
        elapsed_before_release = time.perf_counter() - started
        release.set()
        late_result = await asyncio.wait_for(task, timeout=1.0)
        total_elapsed = time.perf_counter() - started
    finally:
        release.set()
        if not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    assert pending_after_timeout, f"{mode} unexpectedly completed before provider release"
    assert late_result == "late-result-after-cancellation"
    assert total_elapsed >= timeout_seconds + release_delay * 0.8

    return {
        "timeout_seconds": timeout_seconds,
        "release_delay_seconds": release_delay,
        "pending_after_timeout": pending_after_timeout,
        "elapsed_before_release_seconds": round(elapsed_before_release, 6),
        "total_elapsed_seconds": round(total_elapsed, 6),
        "returned": late_result,
    }


async def run_probe(timeout_seconds: float, release_delay: float) -> dict[str, Any]:
    results: dict[str, Any] = {}
    for mode in ("wait_for", "timeout_context"):
        results[mode] = {
            "cooperative": await _probe_cooperative(mode, timeout_seconds),
            "cancellation_suppressed": await _probe_suppressed_cancellation(
                mode, timeout_seconds, release_delay
            ),
        }

    return {
        "timeout_seconds": timeout_seconds,
        "release_delay_seconds": release_delay,
        "wrappers": results,
        "interpretation": (
            "Both asyncio.wait_for and asyncio.timeout request cancellation but cannot "
            "force-stop a coroutine that catches CancelledError and continues. Both "
            "remain pending beyond the deadline and can return a late result."
        ),
        "scope": "Synthetic asyncio event-loop behavior; no provider or production server.",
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
