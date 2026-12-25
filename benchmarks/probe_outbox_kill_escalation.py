"""Research probe for bounded cleanup when a child ignores SIGTERM.

This isolates process teardown behavior; it is not an Outbox runtime component.
"""
from __future__ import annotations

import argparse
import multiprocessing
import pathlib
import signal
import time


def _ignore_sigterm(ready) -> None:
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    ready.set()
    while True:
        time.sleep(0.05)


def stop_and_reap(
    process: multiprocessing.Process,
    *,
    terminate_timeout: float = 0.1,
    kill_timeout: float = 1.0,
) -> bool:
    """Stop a child with bounded TERM grace, then KILL if it remains alive.

    Returns True when escalation to kill() was required. A started child is
    always joined before this function returns; callers should still invoke it
    from a finally block.
    """
    if terminate_timeout <= 0 or kill_timeout <= 0:
        raise ValueError("cleanup timeouts must be positive")
    if process.pid is None:
        return False

    escalated = False
    if process.is_alive():
        process.terminate()
        process.join(timeout=terminate_timeout)
    if process.is_alive():
        escalated = True
        process.kill()
        process.join(timeout=kill_timeout)
    if process.is_alive():
        raise RuntimeError("child survived terminate/kill escalation")
    if process.exitcode is None:
        raise RuntimeError("child exit status unavailable after join")
    process.close()
    return escalated


def run_probe(
    rounds: int = 5,
    *,
    terminate_timeout: float = 0.1,
    kill_timeout: float = 1.0,
) -> dict[str, int]:
    if rounds < 1:
        raise ValueError("rounds must be positive")
    if terminate_timeout <= 0 or kill_timeout <= 0:
        raise ValueError("cleanup timeouts must be positive")

    context = multiprocessing.get_context("fork")
    before = {child.pid for child in multiprocessing.active_children()}
    escalations = 0
    completed = 0

    for _ in range(rounds):
        ready = context.Event()
        process = context.Process(target=_ignore_sigterm, args=(ready,))
        try:
            process.start()
            if not ready.wait(timeout=kill_timeout):
                raise TimeoutError("child did not install SIGTERM handler")
        finally:
            if process.pid is not None:
                if stop_and_reap(
                    process,
                    terminate_timeout=terminate_timeout,
                    kill_timeout=kill_timeout,
                ):
                    escalations += 1
                completed += 1

    after = {child.pid for child in multiprocessing.active_children()}
    if after != before:
        raise AssertionError(
            f"active child set changed: before={before}, after={after}"
        )
    return {
        "rounds": rounds,
        "completed": completed,
        "kill_escalations": escalations,
        "children_before": len(before),
        "children_after": len(after),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rounds", type=int, default=5)
    parser.add_argument("--terminate-timeout", type=float, default=0.1)
    parser.add_argument("--kill-timeout", type=float, default=1.0)
    args = parser.parse_args()
    print(
        run_probe(
            args.rounds,
            terminate_timeout=args.terminate_timeout,
            kill_timeout=args.kill_timeout,
        )
    )


if __name__ == "__main__":
    main()
