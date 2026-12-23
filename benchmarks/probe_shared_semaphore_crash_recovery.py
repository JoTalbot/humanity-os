"""Demonstrate permit leakage when a process dies inside a shared semaphore.

Research-only multiprocessing probe. It does not import HUMANITY OS.
"""
from __future__ import annotations

import multiprocessing as mp
import time


def hold_permit(budget: mp.synchronize.BoundedSemaphore, acquired: mp.synchronize.Event) -> None:
    budget.acquire()
    acquired.set()
    while True:
        time.sleep(1)


def run_crash_scenario(ctx: mp.context.BaseContext) -> tuple[bool, int]:
    budget = ctx.BoundedSemaphore(1)
    acquired = ctx.Event()
    worker = ctx.Process(target=hold_permit, args=(budget, acquired), name="permit-holder")
    worker.start()
    try:
        if not acquired.wait(timeout=5):
            raise RuntimeError("worker did not acquire the permit")
        worker.terminate()
        worker.join(timeout=5)
        if worker.is_alive():
            worker.kill()
            worker.join(timeout=5)
        if worker.is_alive():
            raise RuntimeError("worker could not be reaped")
        if worker.exitcode == 0:
            raise AssertionError("terminated worker unexpectedly exited cleanly")
        replacement_acquired = budget.acquire(timeout=0.25)
        if replacement_acquired:
            budget.release()
        return replacement_acquired, worker.exitcode
    finally:
        if worker.is_alive():
            worker.kill()
            worker.join(timeout=5)


def run_normal_release(ctx: mp.context.BaseContext) -> bool:
    budget = ctx.BoundedSemaphore(1)
    budget.acquire()
    budget.release()
    return budget.acquire(timeout=0.25)


def main() -> None:
    ctx = mp.get_context("spawn")
    normal_reacquire = run_normal_release(ctx)
    crash_reacquire, exitcode = run_crash_scenario(ctx)
    print(f"normal_release_reacquire={normal_reacquire}")
    print(f"terminated_worker_exitcode={exitcode}")
    print(f"crash_recovery_reacquire={crash_reacquire}")
    if not normal_reacquire:
        raise AssertionError("normal release did not return capacity")
    if crash_reacquire:
        raise AssertionError("expected the killed holder to leak its semaphore permit")
    print("PASS: normal release recovers; abrupt process death strands the raw semaphore permit")


if __name__ == "__main__":
    main()
