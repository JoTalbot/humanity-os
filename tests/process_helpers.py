"""Bounded cleanup helpers for multiprocessing regressions."""

from __future__ import annotations


def join_or_terminate_processes(*processes) -> None:
    """Join workers, then terminate and kill any child that does not exit."""
    for process in processes:
        if process.pid is None:
            continue
        process.join(timeout=10)
        if process.is_alive():
            process.terminate()
            process.join(timeout=5)
        if process.is_alive():
            process.kill()
            process.join(timeout=5)
