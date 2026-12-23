#!/usr/bin/env python3
"""Probe asyncio timeout behavior when a provider suppresses cancellation.

This is a synthetic compatibility check for ModelGateway's wait_for boundary,
not a production provider or transport benchmark.
"""
from __future__ import annotations

import argparse
import asyncio


async def cancellation_resistant_provider(delay: float) -> str:
    try:
        await asyncio.sleep(delay)
    except asyncio.CancelledError:
        # Simulate an adapter/SDK coroutine that cannot stop its underlying
        # operation immediately and returns after receiving cancellation.
        await asyncio.sleep(delay / 4)
        return "late-provider-result"
    return "normal-provider-result"


async def wait_for_case(delay: float, timeout: float) -> tuple[str, float]:
    started = asyncio.get_running_loop().time()
    result = await asyncio.wait_for(
        cancellation_resistant_provider(delay), timeout=timeout
    )
    return result, asyncio.get_running_loop().time() - started


async def retained_task_case(
    delay: float, timeout: float
) -> tuple[bool, float, set[asyncio.Task[str]]]:
    loop = asyncio.get_running_loop()
    started = loop.time()
    task = asyncio.create_task(cancellation_resistant_provider(delay))
    retained: set[asyncio.Task[str]] = {task}
    task.add_done_callback(retained.discard)
    done, _ = await asyncio.wait({task}, timeout=timeout)
    elapsed = loop.time() - started
    if done:
        await task
        return False, elapsed, retained
    # Caller deadline expires, but the provider task remains strongly owned.
    return True, elapsed, retained


async def run(delay: float, timeout: float) -> None:
    if timeout <= 0 or delay <= timeout:
        raise ValueError("require provider delay > timeout > 0")

    result, wait_for_elapsed = await wait_for_case(delay, timeout)
    if result != "late-provider-result":
        raise AssertionError(f"expected late result, got {result!r}")
    if wait_for_elapsed <= timeout:
        raise AssertionError("wait_for unexpectedly returned at the deadline")

    timed_out, retained_elapsed, retained = await retained_task_case(
        delay, timeout
    )
    if not timed_out:
        raise AssertionError("retained-task caller should time out")
    if retained_elapsed > timeout * 1.5 + 0.005:
        raise AssertionError("retained-task caller exceeded deadline tolerance")
    if len(retained) != 1:
        raise AssertionError("provider task should remain retained after timeout")

    await asyncio.gather(*tuple(retained))
    await asyncio.sleep(0)
    if retained:
        raise AssertionError("completed provider task was not released")

    print(f"configured_timeout_seconds={timeout:.6f}")
    print(f"wait_for_elapsed_seconds={wait_for_elapsed:.6f}")
    print(f"wait_for_result={result}")
    print(f"retained_task_caller_elapsed_seconds={retained_elapsed:.6f}")
    print("provider_task_retained_after_caller_timeout=true")
    print("retained_task_cleanup=PASS")
    print("cancellation_deadline_invariant=PASS")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--delay", type=float, default=0.08)
    parser.add_argument("--timeout", type=float, default=0.01)
    args = parser.parse_args()
    asyncio.run(run(args.delay, args.timeout))


if __name__ == "__main__":
    main()
