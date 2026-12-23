"""Probe asyncio timeout behavior when a provider suppresses cancellation.

Research-only: no network, provider SDK, or HUMANITY OS runtime is invoked.
"""
from __future__ import annotations

import asyncio
import time


class CancellationResistantProvider:
    """Synthetic provider that takes time to finish after cancellation."""

    def __init__(self, cancellation_cleanup_seconds: float) -> None:
        self.cancellation_cleanup_seconds = cancellation_cleanup_seconds

    async def generate(self) -> str:
        try:
            await asyncio.sleep(30)
        except asyncio.CancelledError:
            # Simulate an SDK/native transport that performs asynchronous cleanup
            # before acknowledging cancellation. Returning also demonstrates that
            # cancellation can be suppressed by user/provider code.
            await asyncio.sleep(self.cancellation_cleanup_seconds)
            return "late-result-after-cancellation"
        raise AssertionError("synthetic provider unexpectedly completed normally")


async def probe_wait_for(timeout_seconds: float, cleanup_seconds: float) -> float:
    provider = CancellationResistantProvider(cleanup_seconds)
    started = time.monotonic()
    result = await asyncio.wait_for(provider.generate(), timeout=timeout_seconds)
    elapsed = time.monotonic() - started
    if result != "late-result-after-cancellation":
        raise AssertionError("wait_for probe did not observe the late provider result")
    if elapsed < timeout_seconds + cleanup_seconds * 0.7:
        raise AssertionError("wait_for unexpectedly returned before cancellation cleanup")
    print(
        "wait_for: configured_deadline={:.3f}s observed_return={:.3f}s result={!r}".format(
            timeout_seconds, elapsed, result
        )
    )
    return elapsed


async def probe_wait_deadline(timeout_seconds: float, cleanup_seconds: float) -> tuple[float, float]:
    provider = CancellationResistantProvider(cleanup_seconds)
    task = asyncio.create_task(provider.generate(), name="synthetic-provider")
    started = time.monotonic()
    done, pending = await asyncio.wait({task}, timeout=timeout_seconds)
    caller_elapsed = time.monotonic() - started
    if done or task not in pending:
        raise AssertionError("provider should still be pending at the request deadline")

    # The caller can observe its deadline promptly, but the task still owns work.
    # Keep a strong reference and await its cleanup rather than detaching it.
    task.cancel()
    cleanup_started = time.monotonic()
    result = await task
    cleanup_elapsed = time.monotonic() - cleanup_started
    if result != "late-result-after-cancellation":
        raise AssertionError("cleanup probe did not observe the late provider result")
    if caller_elapsed > timeout_seconds * 3:
        raise AssertionError("caller deadline observation was unexpectedly delayed")
    if cleanup_elapsed < cleanup_seconds * 0.7:
        raise AssertionError("provider cleanup was not observed")
    print(
        "wait+cancel: caller_deadline={:.3f}s caller_return={:.3f}s "
        "cleanup_wait={:.3f}s (task retained until settled)".format(
            timeout_seconds, caller_elapsed, cleanup_elapsed
        )
    )
    return caller_elapsed, cleanup_elapsed


async def main() -> None:
    timeout_seconds = 0.05
    cleanup_seconds = 0.20
    wait_for_elapsed = await probe_wait_for(timeout_seconds, cleanup_seconds)
    caller_elapsed, cleanup_elapsed = await probe_wait_deadline(
        timeout_seconds, cleanup_seconds
    )
    if wait_for_elapsed <= timeout_seconds * 2:
        raise AssertionError("expected wait_for cancellation acknowledgement to exceed deadline")
    if caller_elapsed >= wait_for_elapsed:
        raise AssertionError("deadline observer did not return before wait_for")
    print("PASS: timeout is cooperative; request deadline and task cleanup are separate")


if __name__ == "__main__":
    asyncio.run(main())
