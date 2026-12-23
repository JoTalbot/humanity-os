#!/usr/bin/env python3
"""Synthetic probe: caller deadlines must not release provider capacity early.

This models a provider call that remains active after its caller stops waiting.
It is not a production SDK benchmark or a ModelGateway integration test.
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
    semaphore: asyncio.Semaphore, observation: Observation, delay: float, deadline: float
) -> asyncio.Task[None] | None:
    async with semaphore:
        task = asyncio.create_task(provider_call(delay, observation))
        done, _ = await asyncio.wait({task}, timeout=deadline)
        if task in done:
            await task
            return None
        # Returning exits the context and releases the slot while provider_call
        # is still active. The task is returned only so the probe can clean it up.
        return task


async def safe_task_owned_slot(
    semaphore: asyncio.Semaphore,
    observation: Observation,
    delay: float,
    deadline: float,
    retained: set[asyncio.Task[None]],
) -> bool:
    await semaphore.acquire()
    task = asyncio.create_task(provider_call(delay, observation))
    retained.add(task)

    def release_when_finished(completed: asyncio.Task[None]) -> None:
        retained.discard(completed)
        semaphore.release()

    task.add_done_callback(release_when_finished)
    done, _ = await asyncio.wait({task}, timeout=deadline)
    if task in done:
        await task
        return True
    # Caller deadline elapsed. Provider task remains owned, retained, and
    # consumes capacity until its actual completion.
    return False


async def run_case(delay: float, deadline: float) -> tuple[int, int]:
    unsafe_observation = Observation()
    unsafe_semaphore = asyncio.Semaphore(1)
    first = await unsafe_caller_owned_slot(
        unsafe_semaphore, unsafe_observation, delay, deadline
    )
    second = await unsafe_caller_owned_slot(
        unsafe_semaphore, unsafe_observation, delay, deadline
    )
    pending = [task for task in (first, second) if task is not None]
    if pending:
        await asyncio.gather(*pending)

    safe_observation = Observation()
    safe_semaphore = asyncio.Semaphore(1)
    retained: set[asyncio.Task[None]] = set()
    await safe_task_owned_slot(
        safe_semaphore, safe_observation, delay, deadline, retained
    )
    await safe_task_owned_slot(
        safe_semaphore, safe_observation, delay, deadline, retained
    )
    # Wait for the final provider task and let its completion callback release
    # the permit and remove the strong reference before asserting cleanup.
    if retained:
        await asyncio.gather(*tuple(retained))
    await asyncio.sleep(0)
    await asyncio.sleep(0)
    assert not retained
    assert safe_observation.completed == 2
    assert safe_observation.max_active == 1
    return unsafe_observation.max_active, safe_observation.max_active


async def main(delay: float, deadline: float) -> None:
    if delay <= deadline or deadline <= 0:
        raise ValueError("require delay > deadline > 0 to expose the capacity race")
    unsafe_max, safe_max = await run_case(delay, deadline)
    print(f"provider_delay_seconds={delay:.6f}")
    print(f"caller_deadline_seconds={deadline:.6f}")
    print(f"unsafe_caller_owned_max_active={unsafe_max}")
    print(f"safe_task_owned_max_active={safe_max}")
    assert unsafe_max == 2
    assert safe_max == 1
    print("capacity_invariant=PASS")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--delay", type=float, default=0.08)
    parser.add_argument("--deadline", type=float, default=0.01)
    args = parser.parse_args()
    asyncio.run(main(args.delay, args.deadline))
