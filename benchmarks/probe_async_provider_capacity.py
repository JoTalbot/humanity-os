#!/usr/bin/env python3
"""Synthetic probe: caller deadlines must not release provider capacity early.

The caller deadline includes both admission wait and provider wait. This models
provider work that remains active after its caller stops waiting. It is not a
production SDK benchmark or a ModelGateway integration test.
"""
from __future__ import annotations

import argparse
import asyncio
from dataclasses import dataclass


@dataclass
class Observation:
    max_active: int = 0
    active: int = 0
    completed: int = 0


async def provider_call(delay: float, observation: Observation) -> None:
    observation.active += 1
    observation.max_active = max(observation.max_active, observation.active)
    try:
        await asyncio.sleep(delay)
    finally:
        observation.active -= 1
        observation.completed += 1


async def unsafe_caller_owned_slot(
    semaphore: asyncio.Semaphore,
    observation: Observation,
    delay: float,
    deadline: float,
) -> asyncio.Task[None] | None:
    """Incorrectly release the permit when the caller's deadline expires."""
    loop = asyncio.get_running_loop()
    deadline_at = loop.time() + deadline
    try:
        await asyncio.wait_for(semaphore.acquire(), timeout=deadline)
    except TimeoutError:
        return None

    try:
        task = asyncio.create_task(provider_call(delay, observation))
        remaining = max(0.0, deadline_at - loop.time())
        done, _ = await asyncio.wait({task}, timeout=remaining)
        if task in done:
            await task
            return None
        # The caller returns and releases the permit while provider work lives.
        return task
    finally:
        semaphore.release()


async def safe_task_owned_slot(
    semaphore: asyncio.Semaphore,
    observation: Observation,
    delay: float,
    deadline: float,
    retained: set[asyncio.Task[None]],
) -> bool:
    """Apply one deadline to admission and provider wait; task owns the permit."""
    loop = asyncio.get_running_loop()
    deadline_at = loop.time() + deadline
    try:
        await asyncio.wait_for(semaphore.acquire(), timeout=deadline)
    except TimeoutError:
        # No provider task was started and no permit was acquired.
        return False

    task = asyncio.create_task(provider_call(delay, observation))
    retained.add(task)

    def release_when_finished(completed: asyncio.Task[None]) -> None:
        retained.discard(completed)
        semaphore.release()

    task.add_done_callback(release_when_finished)
    remaining = max(0.0, deadline_at - loop.time())
    done, _ = await asyncio.wait({task}, timeout=remaining)
    if task in done:
        await task
        return True

    # Caller deadline elapsed. Provider task remains owned, retained, and
    # consumes capacity until its actual completion.
    return False


async def run_case(delay: float, deadline: float) -> tuple[int, int, float]:
    unsafe_observation = Observation()
    unsafe_semaphore = asyncio.Semaphore(1)
    first = await unsafe_caller_owned_slot(
        unsafe_semaphore, unsafe_observation, delay, deadline
    )
    second = await unsafe_caller_owned_slot(
        unsafe_semaphore, unsafe_observation, delay, deadline
    )
    unsafe_pending = [task for task in (first, second) if task is not None]
    if unsafe_pending:
        await asyncio.gather(*unsafe_pending)

    safe_observation = Observation()
    safe_semaphore = asyncio.Semaphore(1)
    retained: set[asyncio.Task[None]] = set()

    first_started = asyncio.get_running_loop().time()
    first_finished = await safe_task_owned_slot(
        safe_semaphore, safe_observation, delay, deadline, retained
    )
    first_elapsed = asyncio.get_running_loop().time() - first_started

    second_started = asyncio.get_running_loop().time()
    second_finished = await safe_task_owned_slot(
        safe_semaphore, safe_observation, delay, deadline, retained
    )
    second_elapsed = asyncio.get_running_loop().time() - second_started

    # The first provider still owns the only permit. The second caller must
    # return at its own deadline without starting overlapping provider work.
    if second_finished:
        raise AssertionError("second caller unexpectedly entered provider work")
    if second_elapsed > deadline * 1.5 + 0.005:
        raise AssertionError(
            f"admission wait exceeded caller deadline: {second_elapsed:.4f}s"
        )
    if first_finished:
        raise AssertionError("provider should outlive the first caller deadline")

    if retained:
        await asyncio.gather(*tuple(retained))
    await asyncio.sleep(0)
    assert not retained
    assert safe_observation.completed == 1
    assert safe_observation.max_active == 1
    assert unsafe_observation.max_active == 2
    return unsafe_observation.max_active, safe_observation.max_active, second_elapsed


async def main(delay: float, deadline: float) -> None:
    if deadline <= 0 or delay <= 2 * deadline:
        raise ValueError("require provider delay > 2 * caller deadline > 0")
    unsafe_max, safe_max, second_elapsed = await run_case(delay, deadline)
    print(f"provider_delay_seconds={delay:.6f}")
    print(f"caller_deadline_seconds={deadline:.6f}")
    print(f"unsafe_caller_owned_max_active={unsafe_max}")
    print(f"safe_task_owned_max_active={safe_max}")
    print(f"second_safe_caller_elapsed_seconds={second_elapsed:.6f}")
    assert unsafe_max == 2
    assert safe_max == 1
    assert second_elapsed <= deadline * 1.5 + 0.005
    print("capacity_and_deadline_invariants=PASS")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--delay", type=float, default=0.08)
    parser.add_argument("--deadline", type=float, default=0.01)
    args = parser.parse_args()
    asyncio.run(main(args.delay, args.deadline))
