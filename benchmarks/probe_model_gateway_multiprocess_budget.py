"""Compare process-local and cross-process provider concurrency budgets.

Research-only synthetic probe. It does not invoke HUMANITY OS or a real provider.
"""
from __future__ import annotations

import argparse
import asyncio
import multiprocessing as mp
import time
from multiprocessing.sharedctypes import Synchronized
from multiprocessing.synchronize import Barrier, BoundedSemaphore


def update_peak(active: Synchronized, peak: Synchronized) -> None:
    with active.get_lock():
        active.value += 1
        current = active.value
    with peak.get_lock():
        peak.value = max(peak.value, current)


def decrement(active: Synchronized) -> None:
    with active.get_lock():
        active.value -= 1


async def worker_run(
    requests: int,
    local_capacity: int,
    service_ms: float,
    barrier: Barrier,
    active: Synchronized,
    peak: Synchronized,
    completed: Synchronized,
    shared_budget: BoundedSemaphore | None,
) -> None:
    local_slots = asyncio.Semaphore(local_capacity)
    await asyncio.to_thread(barrier.wait, 15)

    async def one() -> None:
        async with local_slots:
            acquired_shared = False
            try:
                if shared_budget is not None:
                    await asyncio.to_thread(shared_budget.acquire)
                    acquired_shared = True
                update_peak(active, peak)
                try:
                    await asyncio.sleep(service_ms / 1000)
                    with completed.get_lock():
                        completed.value += 1
                finally:
                    decrement(active)
            finally:
                if acquired_shared and shared_budget is not None:
                    shared_budget.release()

    await asyncio.gather(*(one() for _ in range(requests)))


def worker_entry(
    requests: int,
    local_capacity: int,
    service_ms: float,
    barrier: Barrier,
    active: Synchronized,
    peak: Synchronized,
    completed: Synchronized,
    shared_budget: BoundedSemaphore | None,
) -> None:
    asyncio.run(
        worker_run(
            requests,
            local_capacity,
            service_ms,
            barrier,
            active,
            peak,
            completed,
            shared_budget,
        )
    )


def run_scenario(
    ctx: mp.context.BaseContext,
    *,
    workers: int,
    requests_per_worker: int,
    local_capacity: int,
    service_ms: float,
    global_capacity: int | None,
) -> tuple[int, float]:
    active = ctx.Value("i", 0)
    peak = ctx.Value("i", 0)
    completed = ctx.Value("i", 0)
    barrier = ctx.Barrier(workers)
    shared_budget = (
        ctx.BoundedSemaphore(global_capacity) if global_capacity is not None else None
    )
    processes = [
        ctx.Process(
            target=worker_entry,
            args=(
                requests_per_worker,
                local_capacity,
                service_ms,
                barrier,
                active,
                peak,
                completed,
                shared_budget,
            ),
            name=f"provider-worker-{worker_id}",
        )
        for worker_id in range(workers)
    ]
    started = time.perf_counter()
    for process in processes:
        process.start()
    join_timeout = max(
        30.0, workers * requests_per_worker * service_ms / 1000 * 4
    )
    for process in processes:
        process.join(timeout=join_timeout)
    elapsed_ms = (time.perf_counter() - started) * 1000

    alive = [process.name for process in processes if process.is_alive()]
    if alive:
        for process in processes:
            if process.is_alive():
                process.terminate()
                process.join()
        raise RuntimeError(f"workers failed to finish: {alive}")

    failed = [
        (process.name, process.exitcode)
        for process in processes
        if process.exitcode != 0
    ]
    if failed:
        raise RuntimeError(f"worker process failures: {failed}")

    expected = workers * requests_per_worker
    if completed.value != expected or active.value != 0:
        raise AssertionError(
            f"accounting mismatch: completed={completed.value}/{expected}, "
            f"active={active.value}"
        )
    return peak.value, elapsed_ms


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--requests-per-worker", type=int, default=32)
    parser.add_argument("--local-capacity", type=int, default=4)
    parser.add_argument("--global-capacity", type=int, default=4)
    parser.add_argument("--service-ms", type=float, default=25.0)
    args = parser.parse_args()
    if min(
        args.workers,
        args.requests_per_worker,
        args.local_capacity,
        args.global_capacity,
    ) < 1:
        parser.error(
            "workers, requests-per-worker, local-capacity and global-capacity "
            "must be positive"
        )
    if args.service_ms <= 0:
        parser.error("service-ms must be positive")

    ctx = mp.get_context("spawn")
    local_peak, local_elapsed = run_scenario(
        ctx,
        workers=args.workers,
        requests_per_worker=args.requests_per_worker,
        local_capacity=args.local_capacity,
        service_ms=args.service_ms,
        global_capacity=None,
    )
    shared_peak, shared_elapsed = run_scenario(
        ctx,
        workers=args.workers,
        requests_per_worker=args.requests_per_worker,
        local_capacity=args.local_capacity,
        service_ms=args.service_ms,
        global_capacity=args.global_capacity,
    )
    local_theoretical = args.workers * args.local_capacity
    assert local_peak <= local_theoretical
    assert shared_peak <= args.global_capacity
    print(
        f"process-local workers={args.workers} "
        f"per_worker_cap={args.local_capacity} "
        f"theoretical_global_cap={local_theoretical} "
        f"observed_global_peak={local_peak} wall_ms={local_elapsed:.2f}"
    )
    print(
        f"shared-budget workers={args.workers} "
        f"global_cap={args.global_capacity} "
        f"observed_global_peak={shared_peak} wall_ms={shared_elapsed:.2f}"
    )
    print("PASS: all requests completed; no active work leaked; concurrency bounds held")


if __name__ == "__main__":
    main()
