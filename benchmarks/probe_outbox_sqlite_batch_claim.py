"""SQLite microbenchmark for amortizing Outbox claim transactions.

This disposable schema is not the application's Outbox store. It measures
single-process local SQLite transaction batching only; it does not model
provider calls, multiprocess contention, or production throughput.
"""
from __future__ import annotations

import argparse
import math
import pathlib
import sqlite3
import tempfile
import time

MAX_OPERATIONS = 100_000
MAX_BATCH_SIZE = 256

SCHEMA = """
CREATE TABLE operation (
    id INTEGER PRIMARY KEY,
    workspace_id TEXT NOT NULL,
    state TEXT NOT NULL CHECK (state IN ('pending', 'claimed')),
    claimed_by TEXT
);
CREATE INDEX operation_pending_order
    ON operation(workspace_id, state, id);
"""


def connect(database: str | pathlib.Path) -> sqlite3.Connection:
    connection = sqlite3.connect(str(database), timeout=10)
    connection.execute("PRAGMA busy_timeout = 10000")
    return connection


def initialize(database: str | pathlib.Path, operation_count: int) -> None:
    with connect(database) as connection:
        connection.executescript(SCHEMA)
        connection.executemany(
            "INSERT INTO operation(workspace_id, state) VALUES (?, 'pending')",
            [("workspace-1",)] * operation_count,
        )


def claim_batch(
    connection: sqlite3.Connection, *, workspace_id: str, worker_id: str, limit: int
) -> list[int]:
    """Atomically claim up to limit oldest pending rows for one workspace."""
    connection.execute("BEGIN IMMEDIATE")
    try:
        rows = connection.execute(
            "SELECT id FROM operation "
            "WHERE workspace_id = ? AND state = 'pending' "
            "ORDER BY id LIMIT ?",
            (workspace_id, limit),
        ).fetchall()
        operation_ids = [int(row[0]) for row in rows]
        if not operation_ids:
            connection.rollback()
            return []
        placeholders = ",".join("?" for _ in operation_ids)
        updated = connection.execute(
            "UPDATE operation SET state = 'claimed', claimed_by = ? "
            f"WHERE workspace_id = ? AND state = 'pending' "
            f"AND id IN ({placeholders})",
            (worker_id, workspace_id, *operation_ids),
        )
        if updated.rowcount != len(operation_ids):
            raise AssertionError(
                f"claim row-count mismatch: expected {len(operation_ids)}, "
                f"updated {updated.rowcount}"
            )
        connection.commit()
        return operation_ids
    except Exception:
        connection.rollback()
        raise


def run_scenario(
    operation_count: int = 1_000, batch_size: int = 32
) -> dict[str, int | float]:
    if not 1 <= operation_count <= MAX_OPERATIONS:
        raise ValueError(f"operation_count must be in [1, {MAX_OPERATIONS}]")
    if not 1 <= batch_size <= MAX_BATCH_SIZE:
        raise ValueError(f"batch_size must be in [1, {MAX_BATCH_SIZE}]")

    with tempfile.TemporaryDirectory(prefix="outbox-batch-claim-") as directory:
        database = pathlib.Path(directory) / "probe.sqlite"
        initialize(database, operation_count)
        connection = connect(database)
        claimed_ids: list[int] = []
        transactions = 0
        polls = 0
        started = time.perf_counter()
        try:
            while True:
                polls += 1
                batch = claim_batch(
                    connection,
                    workspace_id="workspace-1",
                    worker_id="research-probe",
                    limit=batch_size,
                )
                if not batch:
                    break
                transactions += 1
                claimed_ids.extend(batch)
            elapsed = time.perf_counter() - started
            remaining = int(
                connection.execute(
                    "SELECT COUNT(*) FROM operation WHERE state = 'pending'"
                ).fetchone()[0]
            )
            claimed_rows = int(
                connection.execute(
                    "SELECT COUNT(*) FROM operation "
                    "WHERE workspace_id = 'workspace-1' AND state = 'claimed'"
                ).fetchone()[0]
            )
        finally:
            connection.close()

    expected_transactions = math.ceil(operation_count / batch_size)
    if len(claimed_ids) != operation_count or len(set(claimed_ids)) != operation_count:
        raise AssertionError("claim set is incomplete or contains duplicate IDs")
    if remaining != 0 or claimed_rows != operation_count:
        raise AssertionError("durable row counts do not match claimed IDs")
    if transactions != expected_transactions:
        raise AssertionError(
            (
                "expected "
                f"{expected_transactions} productive transactions, "
                f"got {transactions}"
            )
        )

    return {
        "operation_count": operation_count,
        "batch_size": batch_size,
        "claimed_count": len(claimed_ids),
        "transaction_count": transactions,
        "empty_polls": polls - transactions,
        "remaining_pending": remaining,
        "elapsed_seconds": elapsed,
        "operations_per_second": operation_count / elapsed if elapsed else 0.0,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--operations", type=int, default=1_000)
    parser.add_argument("--batch-sizes", type=int, nargs="+", default=[1, 8, 32, 128])
    args = parser.parse_args()
    for batch_size in args.batch_sizes:
        print(run_scenario(args.operations, batch_size))


if __name__ == "__main__":
    main()
