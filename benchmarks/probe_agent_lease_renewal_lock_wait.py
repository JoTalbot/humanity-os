"""Measure persisted lease time lost while SQLite blocks a renewal writer.

Research-only SQL-equivalent probe. It does not import or modify production code.
Run: python benchmarks/probe_agent_lease_renewal_lock_wait.py
"""
from __future__ import annotations

import json
import sqlite3
import tempfile
import threading
import time
from pathlib import Path


LEASE_SECONDS = 6.0
LOCK_WAITS_SECONDS = (0.0, 1.0, 4.0, 7.0)


def run_case(database: Path, lock_wait: float) -> dict[str, float | bool]:
    setup = sqlite3.connect(database, timeout=10)
    setup.execute("CREATE TABLE IF NOT EXISTS leases (id TEXT PRIMARY KEY, expires_at REAL NOT NULL)")
    started = time.time()
    setup.execute("INSERT OR REPLACE INTO leases(id, expires_at) VALUES ('run-1', ?)",
                  (started + LEASE_SECONDS,))
    setup.commit()
    setup.close()

    blocker = sqlite3.connect(database, timeout=10, isolation_level=None)
    blocker.execute("BEGIN IMMEDIATE")
    outcome: dict[str, float | bool] = {}
    ready = threading.Event()

    def renew() -> None:
        connection = sqlite3.connect(database, timeout=10, isolation_level=None)
        try:
            # Mirrors renew_run_lease(): wall-clock timestamps are computed
            # before the UPDATE obtains SQLite's writer lock.
            renewed_at = time.time()
            new_expiry = renewed_at + LEASE_SECONDS
            ready.set()
            before = time.monotonic()
            cursor = connection.execute(
                "UPDATE leases SET expires_at = ? WHERE id = 'run-1' AND expires_at > ?",
                (new_expiry, renewed_at),
            )
            elapsed = time.monotonic() - before
            persisted_expiry = connection.execute(
                "SELECT expires_at FROM leases WHERE id = 'run-1'"
            ).fetchone()[0]
            outcome.update(
                update_succeeded=cursor.rowcount == 1,
                lock_wait_observed_seconds=elapsed,
                remaining_lease_seconds=persisted_expiry - time.time(),
                expiry_is_already_past=persisted_expiry <= time.time(),
            )
        finally:
            connection.close()

    worker = threading.Thread(target=renew, daemon=True)
    worker.start()
    if not ready.wait(timeout=2):
        blocker.rollback()
        blocker.close()
        raise RuntimeError("renewal worker did not start")
    time.sleep(lock_wait)
    blocker.commit()
    blocker.close()
    worker.join(timeout=12)
    if worker.is_alive():
        raise RuntimeError("renewal worker exceeded SQLite busy timeout")
    return {
        "requested_lock_wait_seconds": lock_wait,
        **outcome,
    }


def main() -> None:
    with tempfile.TemporaryDirectory(prefix="agent-lease-lock-wait-") as directory:
        database = Path(directory) / "lease.sqlite3"
        results = [run_case(database, delay) for delay in LOCK_WAITS_SECONDS]
    print(json.dumps({
        "probe": "agent-lease-renewal-lock-wait",
        "lease_duration_seconds": LEASE_SECONDS,
        "sqlite_version": sqlite3.sqlite_version,
        "scenarios": results,
        "interpretation": (
            "A successful UPDATE is not proof that useful lease time remains: "
            "the SQL-equivalent timestamp is captured before writer-lock wait."
        ),
        "limits": [
            "SQL-equivalent model only; production AgentRuntimeStore was not invoked.",
            "Single local SQLite database and one competing writer.",
            "Wall-clock sleep and filesystem scheduling introduce measurement noise.",
            "No WAL, multi-process host, clock-step, crash, or production workload study.",
        ],
    }, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
