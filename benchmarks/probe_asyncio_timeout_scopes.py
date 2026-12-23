"""Compare asyncio.timeout scopes with TaskGroup ownership.

Research-only: synthetic provider, no network or HUMANITY OS runtime.
Run with: python benchmarks/probe_asyncio_timeout_scopes.py
"""
from __future__ import annotations

import asyncio
import time


class CancellationResistantProvider:
    """Synthetic provider that suppresses cancellation during async cleanup."""

    def __init__(self, cleanup_seconds: float) -> None:
        self.cleanup_seconds = cleanup_seconds

    async def generate(self) -> str:
        try:
            await asyncio.sleep(30)
        except asyncio.CancelledError:
            await asyncio.sleep(self.cleanup_seconds)
            return "late-result-after-cancellation"
        raise AssertionError("provider unexpectedly completed normally")


async def probe_timeout_scope(
    deadline_seconds: float, cleanup_seconds: float
) -> tuple[float, str]:
    """Show that a coroutine can suppress the timeout scope's cancellation."""
    started = time.monotonic()
    async with asyncio.timeout(deadline_seconds):
        result = await CancellationResistantProvider(cleanup_seconds).generate()
    elapsed = time.monotonic() - started
    if result != "late-result-after-cancellation":
        raise AssertionError("expected the provider's late result")
    if elapsed < deadline_seconds + cleanup_seconds * 0.7:
        raise AssertionError("timeout scope returned before provider cleanup")
    return elapsed, result


async def probe_task_group(
    deadline_seconds: float, cleanup_seconds: float
) -> tuple[float, str]:
    """Show structured ownership: timeout is raised after child cleanup."""
    started = time.monotonic()
    try:
        async with asyncio.timeout(deadline_seconds):
            async with asyncio.TaskGroup() as group:
                group.create_task(
                    CancellationResistantProvider(cleanup_seconds).generate(),
                    name="synthetic-provider",
                )
                await asyncio.sleep(30)
    except TimeoutError:
        outcome = "TimeoutError"
    else:
        raise AssertionError("expected the enclosing timeout to expire")
    elapsed = time.monotonic() - started
    if elapsed < deadline_seconds + cleanup_seconds * 0.7:
        raise AssertionError("TaskGroup exited before child cleanup completed")
    return elapsed, outcome


async def main() -> None:
    deadline_seconds = 0.05
    cleanup_seconds = 0.20
    scope_elapsed, scope_outcome = await probe_timeout_scope(
        deadline_seconds, cleanup_seconds
    )
    group_elapsed, group_outcome = await probe_task_group(
        deadline_seconds, cleanup_seconds
    )
    print(
        "asyncio.timeout: "
        f"deadline={deadline_seconds:.3f}s elapsed={scope_elapsed:.3f}s "
        f"outcome={scope_outcome}"
    )
    print(
        "timeout + TaskGroup: "
        f"deadline={deadline_seconds:.3f}s elapsed={group_elapsed:.3f}s "
        f"outcome={group_outcome}"
    )
    print(
        "PASS: timeout scopes request cancellation; TaskGroup retains child "
        "ownership and waits for cleanup."
    )


if __name__ == "__main__":
    asyncio.run(main())
