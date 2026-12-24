"""Synthetic probe: synchronous SQLite lock waits inside an asyncio event loop.

This models the SQLite busy-wait boundary, not the FastAPI application itself.
Run: python benchmarks/probe_sqlite_lock_event_loop.py
"""
from __future__ import annotations

import asyncio
import itertools
import json
import os
import sqlite3
import statistics
import tempfile
import threading
import time
from pathlib import Path


def run_case(*, offload: bool, hold_seconds: float, busy_timeout: float) -> dict:
    async def scenario() -> dict:
        descriptor, filename = tempfile.mkstemp(prefix="humanity-lock-", suffix=".db")
        os.close(descriptor)
        database = Path(filename)
        with sqlite3.connect(database) as connection:
            connection.execute("CREATE TABLE IF NOT EXISTS writes(value INTEGER)")

        lock_ready = threading.Event()

        def hold_writer_lock() -> None:
            with sqlite3.connect(database, timeout=2) as connection:
                connection.execute("BEGIN IMMEDIATE")
                lock_ready.set()
                time.sleep(hold_seconds)
                connection.rollback()

        holder = threading.Thread(target=hold_writer_lock, name="sqlite-lock-holder")
        holder.start()
        if not lock_ready.wait(timeout=2):
            raise RuntimeError("lock holder did not acquire BEGIN IMMEDIATE")

        ticks: list[float] = []

        async def ticker() -> None:
            started = time.perf_counter()
            while time.perf_counter() - started < hold_seconds + 0.16:
                ticks.append(time.perf_counter())
                await asyncio.sleep(0.005)

        def write_once() -> None:
            with sqlite3.connect(database, timeout=busy_timeout) as connection:
                connection.execute("INSERT INTO writes(value) VALUES (1)")

        async def contended_write() -> float:
            await asyncio.sleep(0.025)
            started = time.perf_counter()
            if offload:
                await asyncio.to_thread(write_once)
            else:
                write_once()
            return time.perf_counter() - started

        ticker_task = asyncio.create_task(ticker())
        write_task = asyncio.create_task(contended_write())
        try:
            write_wait = await write_task
            await ticker_task
        finally:
            holder.join(timeout=2)
            if holder.is_alive():
                raise RuntimeError("lock holder did not terminate")
            database.unlink(missing_ok=True)

        gaps_ms = [(right - left) * 1000 for left, right in itertools.pairwise(ticks)]
        if not gaps_ms:
            raise RuntimeError("ticker produced insufficient samples")
        return {
            "offload_to_thread": offload,
            "write_wait_ms": round(write_wait * 1000, 2),
            "ticker_samples": len(ticks),
            "max_ticker_gap_ms": round(max(gaps_ms), 2),
            "p95_ticker_gap_ms": round(
                sorted(gaps_ms)[max(0, int(0.95 * (len(gaps_ms) - 1)))], 2
            ),
        }

    return asyncio.run(scenario())


def main() -> None:
    repeats = 5
    hold_seconds = 0.18
    busy_timeout = 0.8
    results = [
        run_case(offload=offload, hold_seconds=hold_seconds, busy_timeout=busy_timeout)
        for offload in (False, True)
        for _ in range(repeats)
    ]
    summary = {}
    for offload in (False, True):
        samples = [item for item in results if item["offload_to_thread"] is offload]
        summary["thread_offload" if offload else "direct_sync"] = {
            "median_write_wait_ms": round(
                statistics.median(item["write_wait_ms"] for item in samples), 2
            ),
            "median_max_ticker_gap_ms": round(
                statistics.median(item["max_ticker_gap_ms"] for item in samples), 2
            ),
            "median_ticker_samples": round(
                statistics.median(item["ticker_samples"] for item in samples), 1
            ),
        }
    print(json.dumps({
        "probe": "sqlite_lock_event_loop_blocking",
        "python": os.sys.version.split()[0],
        "sqlite": sqlite3.sqlite_version,
        "repeats_per_mode": repeats,
        "lock_hold_seconds": hold_seconds,
        "busy_timeout_seconds": busy_timeout,
        "summary": summary,
        "runs": results,
        "limits": [
            "Synthetic single-process asyncio + SQLite contention model.",
            "Does not invoke FastAPI, HUMANITY OS stores, or production routes.",
            "Does not recommend a specific thread-pool size or production timeout.",
        ],
    }, indent=2))


if __name__ == "__main__":
    main()
