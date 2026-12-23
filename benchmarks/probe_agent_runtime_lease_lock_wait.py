#!/usr/bin/env python3
"""Measure lease TTL consumed while AgentRuntimeStore waits for SQLite's writer lock."""
from __future__ import annotations

import sqlite3
import tempfile
import threading
import time
from datetime import UTC, datetime
from pathlib import Path

from humanity_os.agent_runtime import AgentRuntimeStore


class ObservedConnection:
    """Forward a sqlite connection while recording the BEGIN IMMEDIATE boundary."""

    def __init__(self, connection: sqlite3.Connection, attempted: threading.Event):
        self._connection = connection
        self._attempted = attempted

    def __enter__(self):
        self._connection.__enter__()
        return self

    def __exit__(self, exc_type, exc, traceback):
        return self._connection.__exit__(exc_type, exc, traceback)

    def execute(self, sql: str, parameters=()):
        if sql.strip().upper() == "BEGIN IMMEDIATE":
            self._attempted.set()
        return self._connection.execute(sql, parameters)

    def __getattr__(self, name: str):
        return getattr(self._connection, name)


def main() -> int:
    lease_seconds = 2.0
    lock_hold_seconds = 0.4
    with tempfile.TemporaryDirectory() as directory:
        database = Path(directory) / "agent-runtime.sqlite3"
        store = AgentRuntimeStore(
            database, worker_id="lease-owner", lease_duration_seconds=lease_seconds
        )
        started_at = datetime.now(UTC)
        run_id = store.start_run(
            "researcher", "documents.search", "a" * 64, now=started_at
        )

        blocker = sqlite3.connect(database, timeout=10)
        blocker.execute("BEGIN IMMEDIATE")
        begin_attempted = threading.Event()
        observed: dict[str, object] = {}
        errors: list[BaseException] = []
        original_connect = store._connect

        def observed_connect() -> ObservedConnection:
            return ObservedConnection(original_connect(), begin_attempted)

        store._connect = observed_connect

        def renew_under_lock() -> None:
            try:
                with store.owned_lease_transaction(run_id) as connection:
                    acquired_at = datetime.now(UTC)
                    row = connection.execute(
                        "SELECT lease_expires_at FROM agent_runs WHERE id = ?",
                        (run_id,),
                    ).fetchone()
                    observed["acquired_at"] = acquired_at
                    observed["lease_expires_at"] = datetime.fromisoformat(
                        row["lease_expires_at"]
                    )
            except BaseException as exc:
                errors.append(exc)

        worker = threading.Thread(target=renew_under_lock, name="lease-lock-wait-probe")
        worker.start()
        if not begin_attempted.wait(5):
            blocker.rollback()
            blocker.close()
            raise TimeoutError("worker did not reach BEGIN IMMEDIATE")
        time.sleep(lock_hold_seconds)
        blocker.commit()
        blocker.close()
        worker.join(5)
        if worker.is_alive():
            raise TimeoutError("lease transaction did not finish")
        if errors:
            raise errors[0]

        acquired_at = observed["acquired_at"]
        expiry = observed["lease_expires_at"]
        assert isinstance(acquired_at, datetime)
        assert isinstance(expiry, datetime)
        remaining = (expiry - acquired_at).total_seconds()
        ttl_loss = lease_seconds - remaining
        assert remaining > 0, f"lease unexpectedly expired before lock release: {remaining:.3f}s"
        assert ttl_loss >= lock_hold_seconds * 0.70, (
            f"expected pre-lock timestamp loss >= {lock_hold_seconds * 0.70:.3f}s; "
            f"observed {ttl_loss:.3f}s"
        )
        print("PASS: AgentRuntimeStore.owned_lease_transaction renewed from a pre-lock timestamp")
        print(f"configured_ttl_seconds={lease_seconds:.3f}")
        print(f"writer_lock_hold_seconds={lock_hold_seconds:.3f}")
        print(f"ttl_remaining_after_lock={remaining:.3f}")
        print(f"ttl_consumed_while_waiting={ttl_loss:.3f}")
        print("scope=production method, local SQLite file, independent connections, one process")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
