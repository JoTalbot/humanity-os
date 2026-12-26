#!/usr/bin/env python3
"""Measure how SQLite lock waits delay a cooperative heartbeat thread shutdown.

This is a standard-library analogue of AgentRuntime's Event.set() + Thread.join()
pattern and sqlite3.connect(timeout=10). It does not import or execute production code.
"""
from __future__ import annotations

import argparse
import sqlite3
import tempfile
import threading
import time
from pathlib import Path


def run_case(lock_hold: float, timeout: float) -> tuple[float, bool]:
    with tempfile.TemporaryDirectory() as directory:
        database = Path(directory) / "probe.sqlite3"
        with sqlite3.connect(database) as connection:
            connection.execute("CREATE TABLE heartbeat (value INTEGER NOT NULL)")
            connection.execute("INSERT INTO heartbeat VALUES (0)")

        lock_connection = sqlite3.connect(database, timeout=timeout)
        lock_connection.execute("BEGIN IMMEDIATE")
        attempted = threading.Event()
        stop = threading.Event()
        errors: list[str] = []

        def heartbeat() -> None:
            if stop.wait(0.01):
                return
            try:
                with sqlite3.connect(database, timeout=timeout) as connection:
                    attempted.set()
                    connection.execute("UPDATE heartbeat SET value = value + 1")
            except sqlite3.Error as exc:
                errors.append(type(exc).__name__)

        worker = threading.Thread(target=heartbeat, daemon=True)
        worker.start()
        if not attempted.wait(2):
            lock_connection.rollback()
            raise RuntimeError("heartbeat did not reach the SQLite write attempt")

        stop.set()
        started = time.perf_counter()
        if lock_hold:
            time.sleep(lock_hold)
        lock_connection.commit()
        worker.join(timeout=timeout + 1)
        elapsed = time.perf_counter() - started
        if worker.is_alive():
            raise RuntimeError("heartbeat did not stop within the expected bound")
        lock_connection.close()
        return elapsed, bool(errors)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--lock-holds", default="0,0.1,0.5,1.0")
    parser.add_argument("--sqlite-timeout", type=float, default=10.0)
    args = parser.parse_args()
    holds = [float(value) for value in args.lock_holds.split(",")]
    print("lock_hold_s,shutdown_join_s,sqlite_error")
    for hold in holds:
        elapsed, failed = run_case(hold, args.sqlite_timeout)
        print(f"{hold:.3f},{elapsed:.6f},{str(failed).lower()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
