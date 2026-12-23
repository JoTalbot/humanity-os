#!/usr/bin/env python3
"""Probe bounded parser admission and cancellation-safe thread offload.

Synthetic only: no FastAPI server, bubblewrap, parser, SQLite, or uploaded data.
"""
from __future__ import annotations

import asyncio
import json
import threading
import time
from collections.abc import Callable
from typing import Any


class Overloaded(RuntimeError):
    """Admission capacity is exhausted."""


class BoundedOffloader:
    """Bound active threads and accepted work; retain slots until threads finish."""

    def __init__(self, *, max_active: int, max_waiting: int) -> None:
        if max_active < 1 or max_waiting < 0:
            raise ValueError("invalid capacity")
        self._active = asyncio.Semaphore(max_active)
        self._capacity = max_active + max_waiting
        self._admission_lock = asyncio.Lock()
        self._admitted = 0

    async def run(self, fn: Callable[..., Any], *args: Any) -> Any:
        async with self._admission_lock:
            if self._admitted >= self._capacity:
                raise Overloaded("parser admission capacity exhausted")
            self._admitted += 1

        try:
            await self._active.acquire()
        except BaseException:
            await self._release_admission()
            raise

        worker = asyncio.create_task(asyncio.to_thread(fn, *args))

        def release_when_worker_finishes(task: asyncio.Task[Any]) -> None:
            # The request task may be cancelled while the thread keeps running.
            self._active.release()
            if not task.cancelled():
                try:
                    task.exception()  # consume detached failures after cancellation
                except BaseException:
                    pass
            asyncio.create_task(self._release_admission())

        worker.add_done_callback(release_when_worker_finishes)
        return await asyncio.shield(worker)

    async def _release_admission(self) -> None:
        async with self._admission_lock:
            self._admitted -= 1

    async def snapshot(self) -> int:
        async with self._admission_lock:
            return self._admitted


class Activity:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.active = 0
        self.high_water = 0
        self.started = threading.Event()

    def work(self, seconds: float) -> str:
        with self.lock:
            self.active += 1
            self.high_water = max(self.high_water, self.active)
            self.started.set()
        try:
            time.sleep(seconds)
            return "ok"
        finally:
            with self.lock:
                self.active -= 1


async def wait_for_event(event: threading.Event, timeout: float = 2.0) -> None:
    ready = await asyncio.to_thread(event.wait, timeout)
    if not ready:
        raise RuntimeError("worker did not start")


async def bounded_scenario() -> dict[str, Any]:
    offloader = BoundedOffloader(max_active=2, max_waiting=2)
    activity = Activity()
    requests = [
        asyncio.create_task(offloader.run(activity.work, 0.20))
        for _ in range(6)
    ]
    await wait_for_event(activity.started)
    await asyncio.sleep(0.025)
    requests[0].cancel()
    try:
        await requests[0]
    except asyncio.CancelledError:
        pass

    overflow_rejected = False
    try:
        await offloader.run(activity.work, 0.01)
    except Overloaded:
        overflow_rejected = True

    outcomes = await asyncio.gather(*requests[1:], return_exceptions=True)
    await asyncio.sleep(0.02)
    return {
        "max_active_configured": 2,
        "max_waiting_configured": 2,
        "accepted_initial_requests": 4,
        "overloaded_initial_requests": sum(isinstance(x, Overloaded) for x in outcomes),
        "cancelled_client": True,
        "new_request_rejected_while_cancelled_worker_still_running": overflow_rejected,
        "worker_concurrency_high_water": activity.high_water,
        "admission_slots_after_drain": await offloader.snapshot(),
    }


async def naive_cancellation_scenario() -> dict[str, Any]:
    semaphore = asyncio.Semaphore(1)
    activity = Activity()

    async def naive_call() -> str:
        async with semaphore:
            return await asyncio.to_thread(activity.work, 0.20)

    first = asyncio.create_task(naive_call())
    await wait_for_event(activity.started)
    await asyncio.sleep(0.025)
    first.cancel()
    try:
        await first
    except asyncio.CancelledError:
        pass
    second = asyncio.create_task(naive_call())
    await asyncio.sleep(0.04)
    await second
    return {
        "configured_semaphore_limit": 1,
        "worker_concurrency_high_water": activity.high_water,
        "oversubscription_observed": activity.high_water > 1,
    }


async def main() -> None:
    print(json.dumps({
        "probe": "bounded_parser_admission_cancellation",
        "synthetic_work_ms": 200,
        "naive_semaphore": await naive_cancellation_scenario(),
        "bounded_offloader": await bounded_scenario(),
        "evidence_boundary": (
            "Synthetic asyncio/thread scheduling only; not FastAPI, AnyIO, "
            "bubblewrap, parser memory, SQLite, or production load."
        ),
    }, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
