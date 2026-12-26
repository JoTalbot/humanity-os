"""Multi-process SQLite Outbox claim contention probe.

Uses a disposable schema and independent processes/connections. It is not the
application's production Outbox store and does not model leases or delivery.
"""
from __future__ import annotations

import argparse
import multiprocessing
import pathlib
import queue
import sqlite3
import tempfile
import time

MAX_OPERATIONS = 20_000
MAX_WORKERS = 16
MAX_BATCH_SIZE = 256
MAX_BUSY_RETRIES = 100

SCHEMA = """
CREATE TABLE operation (
    id INTEGER PRIMARY KEY,
    state TEXT NOT NULL CHECK (state IN ('pending', 'claimed')),
    claimed_by TEXT
);
CREATE INDEX operation_pending_order ON operation(state, id);
"""


def connect(database: str | pathlib.Path, busy_timeout_ms: int) -> sqlite3.Connection:
    connection = sqlite3.connect(str(database), timeout=busy_timeout_ms / 1000)
    connection.execute(f"PRAGMA busy_timeout = {busy_timeout_ms}")
    return connection


def initialize(
    database: str | pathlib.Path, operation_count: int, journal_mode: str
) -> None:
    with connect(database, 10_000) as connection:
        mode = connection.execute(
            f"PRAGMA journal_mode = {journal_mode}"
        ).fetchone()[0]
        if mode.lower() != journal_mode.lower():
            raise RuntimeError(f"requested {journal_mode}, SQLite selected {mode}")
        connection.executescript(SCHEMA)
        connection.executemany(
            "INSERT INTO operation(state) VALUES ('pending')",
            [()] * operation_count,
        )


def _worker(
    database: str,
    worker_id: str,
    batch_size: int,
    busy_timeout_ms: int,
    result_queue,
    start_barrier,
) -> None:
    claimed_ids: list[int] = []
    transactions = 0
    empty_polls = 0
    busy_retries = 0
    started = time.perf_counter()
    connection: sqlite3.Connection | None = None
    try:
        connection = connect(database, busy_timeout_ms)
        start_barrier.wait(timeout=30)
        while True:
            try:
                connection.execute("BEGIN IMMEDIATE")
            except sqlite3.OperationalError as error:
                if "locked" not in str(error).lower():
                    raise
                busy_retries += 1
                if busy_retries > MAX_BUSY_RETRIES:
                    raise RuntimeError("SQLite busy retry budget exhausted") from error
                time.sleep(min(0.001 * busy_retries, 0.05))
                continue

            try:
                rows = connection.execute(
                    "SELECT id FROM operation WHERE state = 'pending' "
                    "ORDER BY id LIMIT ?",
                    (batch_size,),
                ).fetchall()
                operation_ids = [int(row[0]) for row in rows]
                if not operation_ids:
                    connection.rollback()
                    empty_polls += 1
                    break

                placeholders = ",".join("?" for _ in operation_ids)
                updated = connection.execute(
                    "UPDATE operation SET state = 'claimed', claimed_by = ? "
                    f"WHERE state = 'pending' AND id IN ({placeholders})",
                    (worker_id, *operation_ids),
                )
                if updated.rowcount != len(operation_ids):
                    raise AssertionError(
                        f"claim row-count mismatch: expected {len(operation_ids)}, "
                        f"updated {updated.rowcount}"
                    )
                connection.commit()
                claimed_ids.extend(operation_ids)
                transactions += 1
            except Exception:
                connection.rollback()
                raise
    except Exception as error:  # noqa: BLE001 - relay every worker failure to the parent process
        result_queue.put({"worker_id": worker_id, "error": repr(error)})
        return
    finally:
        if connection is not None:
            connection.close()

    result_queue.put(
        {
            "worker_id": worker_id,
            "claimed_ids": claimed_ids,
            "transaction_count": transactions,
            "empty_polls": empty_polls,
            "busy_retries": busy_retries,
            "elapsed_seconds": time.perf_counter() - started,
        }
    )


def run_scenario(
    operation_count: int = 1_000,
    worker_count: int = 4,
    batch_size: int = 16,
    journal_mode: str = "WAL",
    busy_timeout_ms: int = 5_000,
) -> dict:
    if not 1 <= operation_count <= MAX_OPERATIONS:
        raise ValueError(f"operation_count must be in [1, {MAX_OPERATIONS}]")
    if not 1 <= worker_count <= MAX_WORKERS:
        raise ValueError(f"worker_count must be in [1, {MAX_WORKERS}]")
    if not 1 <= batch_size <= MAX_BATCH_SIZE:
        raise ValueError(f"batch_size must be in [1, {MAX_BATCH_SIZE}]")
    if journal_mode.upper() not in {"WAL", "DELETE"}:
        raise ValueError("journal_mode must be WAL or DELETE")
    if not 100 <= busy_timeout_ms <= 60_000:
        raise ValueError("busy_timeout_ms must be in [100, 60000]")

    with tempfile.TemporaryDirectory(prefix="outbox-multiprocess-") as directory:
        database = pathlib.Path(directory) / "probe.sqlite"
        initialize(database, operation_count, journal_mode.upper())
        context = multiprocessing.get_context("spawn")
        result_queue = context.Queue()
        start_barrier = context.Barrier(worker_count)
        processes = [
            context.Process(
                target=_worker,
                args=(
                    str(database),
                    f"worker-{index}",
                    batch_size,
                    busy_timeout_ms,
                    result_queue,
                    start_barrier,
                ),
            )
            for index in range(worker_count)
        ]
        started_processes = []
        worker_results = []
        try:
            for process in processes:
                process.start()
                started_processes.append(process)

            for _ in started_processes:
                worker_results.append(result_queue.get(timeout=90))
        except queue.Empty as error:
            raise RuntimeError("worker result timeout") from error
        finally:
            # A later Process.start() can fail after earlier children have
            # started. Only join/terminate children whose start succeeded.
            for process in started_processes:
                process.join(timeout=5)
                if process.is_alive():
                    process.terminate()
                    process.join(timeout=5)
            result_queue.close()

        failures = [result for result in worker_results if "error" in result]
        if failures:
            raise RuntimeError(f"worker failure: {failures}")
        if any(process.exitcode != 0 for process in started_processes):
            raise RuntimeError(
                f"worker process exit codes: {[p.exitcode for p in started_processes]}"
            )

        claimed_ids = [
            operation_id
            for result in worker_results
            for operation_id in result["claimed_ids"]
        ]
        with connect(database, busy_timeout_ms) as connection:
            remaining = int(
                connection.execute(
                    "SELECT COUNT(*) FROM operation WHERE state = 'pending'"
                ).fetchone()[0]
            )
            claimed_rows = int(
                connection.execute(
                    "SELECT COUNT(*) FROM operation WHERE state = 'claimed'"
                ).fetchone()[0]
            )
            durable_claims = int(
                connection.execute(
                    "SELECT COUNT(*) FROM operation WHERE claimed_by IS NOT NULL"
                ).fetchone()[0]
            )

    if len(claimed_ids) != operation_count or len(set(claimed_ids)) != operation_count:
        raise AssertionError("claims are incomplete or contain duplicate IDs")
    if remaining != 0 or claimed_rows != operation_count:
        raise AssertionError("durable row counts do not match claimed IDs")
    if durable_claims != operation_count:
        raise AssertionError("durable claimant count does not match operation count")

    counts = [len(result["claimed_ids"]) for result in worker_results]
    total_transactions = sum(result["transaction_count"] for result in worker_results)
    return {
        "operation_count": operation_count,
        "worker_count": worker_count,
        "batch_size": batch_size,
        "journal_mode": journal_mode.upper(),
        "claimed_count": len(claimed_ids),
        "transaction_count": total_transactions,
        "expected_min_transactions": (operation_count + batch_size - 1) // batch_size,
        "worker_claim_counts": counts,
        "worker_claim_count_spread": max(counts) - min(counts),
        "empty_polls": sum(result["empty_polls"] for result in worker_results),
        "busy_retries": sum(result["busy_retries"] for result in worker_results),
        "remaining_pending": remaining,
        "durable_claims": durable_claims,
        "max_worker_elapsed_seconds": max(
            result["elapsed_seconds"] for result in worker_results
        ),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--operations", type=int, default=1_000)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--batch-size", type=int, default=16)
    parser.add_argument("--journal-mode", choices=("WAL", "DELETE"), default="WAL")
    parser.add_argument("--busy-timeout-ms", type=int, default=5_000)
    args = parser.parse_args()
    print(
        run_scenario(
            args.operations,
            args.workers,
            args.batch_size,
            args.journal_mode,
            args.busy_timeout_ms,
        )
    )


if __name__ == "__main__":
    main()
