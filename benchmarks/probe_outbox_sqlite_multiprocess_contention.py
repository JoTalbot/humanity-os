"""Multiprocess SQLite contention probe for research-only Outbox claim design.

Uses a disposable schema and independent writer connections. It does not model
production authorization, parent lifecycle, audit events, or provider delivery.
"""
from __future__ import annotations

import argparse
import multiprocessing
import pathlib
import queue
import sqlite3
import tempfile
import time
from typing import Any

MAX_OPERATIONS = 100_000
MAX_WORKERS = 16
MAX_BATCH_SIZE = 256
MAX_BUSY_RETRIES = 100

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


def _claim_worker(
    database: str,
    worker_id: str,
    batch_size: int,
    busy_timeout_ms: int,
    start_barrier: Any,
    result_queue: Any,
) -> None:
    result: dict[str, Any] = {
        "worker_id": worker_id,
        "claimed": 0,
        "transactions": 0,
        "empty_polls": 0,
        "busy_retries": 0,
        "lock_wait_seconds": 0.0,
        "error": None,
    }
    connection: sqlite3.Connection | None = None
    try:
        connection = sqlite3.connect(
            database, timeout=busy_timeout_ms / 1000
        )
        connection.execute(f"PRAGMA busy_timeout = {busy_timeout_ms}")
        start_barrier.wait(timeout=30)
        consecutive_busy = 0
        while True:
            lock_started = time.perf_counter()
            try:
                connection.execute("BEGIN IMMEDIATE")
            except sqlite3.OperationalError as exc:
                result["lock_wait_seconds"] += time.perf_counter() - lock_started
                message = str(exc).lower()
                if "locked" not in message and "busy" not in message:
                    raise
                result["busy_retries"] += 1
                consecutive_busy += 1
                if consecutive_busy > MAX_BUSY_RETRIES:
                    raise RuntimeError(
                        "SQLite writer lock retry budget exhausted"
                    ) from exc
                time.sleep(min(0.001 * consecutive_busy, 0.025))
                continue
            result["lock_wait_seconds"] += time.perf_counter() - lock_started
            consecutive_busy = 0
            rows = connection.execute(
                "SELECT id FROM operation "
                "WHERE workspace_id = 'workspace-1' AND state = 'pending' "
                "ORDER BY id LIMIT ?",
                (batch_size,),
            ).fetchall()
            operation_ids = [int(row[0]) for row in rows]
            if not operation_ids:
                connection.rollback()
                result["empty_polls"] += 1
                break
            placeholders = ",".join("?" for _ in operation_ids)
            updated = connection.execute(
                "UPDATE operation SET state = 'claimed', claimed_by = ? "
                "WHERE workspace_id = 'workspace-1' AND state = 'pending' "
                f"AND id IN ({placeholders})",
                (worker_id, *operation_ids),
            )
            if updated.rowcount != len(operation_ids):
                raise AssertionError(
                    f"claim row-count mismatch: selected {len(operation_ids)}, "
                    f"updated {updated.rowcount}"
                )
            connection.commit()
            result["claimed"] += len(operation_ids)
            result["transactions"] += 1
    except (sqlite3.Error, AssertionError, RuntimeError, OSError) as exc:
        if connection is not None:
            connection.rollback()
        result["error"] = f"{type(exc).__name__}: {exc}"
    finally:
        if connection is not None:
            connection.close()
        result_queue.put(result)



def _join_workers_until_deadline(
    workers: list[multiprocessing.Process],
    deadline: float,
) -> None:
    """Join all workers against one shared monotonic scenario deadline."""
    for worker in workers:
        worker.join(timeout=max(0.0, deadline - time.monotonic()))


def _terminate_workers_with_escalation(
    workers: list[multiprocessing.Process],
    termination_grace_seconds: float = 2.0,
    kill_grace_seconds: float = 2.0,
) -> list[str]:
    """Stop remaining children with bounded TERM/KILL waits; return survivors."""
    remaining = [worker for worker in workers if worker.is_alive()]
    for worker in remaining:
        worker.terminate()

    term_deadline = time.monotonic() + termination_grace_seconds
    for worker in remaining:
        worker.join(timeout=max(0.0, term_deadline - time.monotonic()))

    remaining = [worker for worker in remaining if worker.is_alive()]
    for worker in remaining:
        worker.kill()

    kill_deadline = time.monotonic() + kill_grace_seconds
    for worker in remaining:
        worker.join(timeout=max(0.0, kill_deadline - time.monotonic()))

    return [worker.name for worker in workers if worker.is_alive()]

def _start_workers(
    workers: list[multiprocessing.Process],
) -> None:
    """Start children atomically from the parent's cleanup perspective.

    If a later Process.start() fails, every earlier child is terminated and
    reaped before the startup error escapes to the caller.
    """
    started: list[multiprocessing.Process] = []
    try:
        for worker in workers:
            worker.start()
            started.append(worker)
    except (OSError, RuntimeError, ValueError) as exc:
        survivors = _terminate_workers_with_escalation(started)
        for worker in started:
            if not worker.is_alive():
                worker.close()
        if survivors:
            raise RuntimeError(
                "workers survived cleanup after partial startup failure: "
                f"{survivors}"
            ) from exc
        raise


def run_scenario(
    operation_count: int = 1_000,
    worker_count: int = 4,
    batch_size: int = 32,
    journal_mode: str = "WAL",
    busy_timeout_ms: int = 5_000,
) -> dict[str, Any]:
    if not 1 <= operation_count <= MAX_OPERATIONS:
        raise ValueError(f"operation_count must be in [1, {MAX_OPERATIONS}]")
    if not 1 <= worker_count <= MAX_WORKERS:
        raise ValueError(f"worker_count must be in [1, {MAX_WORKERS}]")
    if not 1 <= batch_size <= MAX_BATCH_SIZE:
        raise ValueError(f"batch_size must be in [1, {MAX_BATCH_SIZE}]")
    if journal_mode not in {"DELETE", "WAL"}:
        raise ValueError("journal_mode must be DELETE or WAL")
    if not 1 <= busy_timeout_ms <= 60_000:
        raise ValueError("busy_timeout_ms must be in [1, 60000]")

    context = multiprocessing.get_context("spawn")
    with tempfile.TemporaryDirectory(prefix="outbox-contention-") as directory:
        database = pathlib.Path(directory) / "probe.sqlite"
        with sqlite3.connect(database) as connection:
            effective_journal_mode = str(
                connection.execute(
                    f"PRAGMA journal_mode = {journal_mode}"
                ).fetchone()[0]
            ).upper()
            connection.executescript(SCHEMA)
            connection.executemany(
                "INSERT INTO operation(workspace_id, state) "
                "VALUES ('workspace-1', 'pending')",
                [()] * operation_count,
            )

        barrier = context.Barrier(worker_count)
        results = context.Queue()
        workers = [
            context.Process(
                target=_claim_worker,
                args=(
                    str(database),
                    f"worker-{index}",
                    batch_size,
                    busy_timeout_ms,
                    barrier,
                    results,
                ),
            )
            for index in range(worker_count)
        ]
        started = time.monotonic()
        try:
            _start_workers(workers)
        except (OSError, RuntimeError, ValueError):
            results.close()
            results.cancel_join_thread()
            raise
        deadline = started + 120
        _join_workers_until_deadline(workers, deadline)
        elapsed = time.monotonic() - started

        timed_out = [worker.name for worker in workers if worker.is_alive()]
        survivors = _terminate_workers_with_escalation(workers)
        if survivors:
            raise RuntimeError(
                "workers remained alive after bounded TERM/KILL cleanup: "
                f"{survivors}"
            )
        if timed_out:
            raise RuntimeError(
                f"workers exceeded 120-second scenario deadline: {timed_out}"
            )
        failed = [worker.exitcode for worker in workers if worker.exitcode != 0]
        if failed:
            raise RuntimeError(f"worker process exit codes: {failed}")

        worker_results = []
        for _ in workers:
            try:
                worker_results.append(results.get(timeout=5))
            except queue.Empty as exc:
                raise RuntimeError("worker exited without returning a result") from exc
        results.close()
        results.join_thread()
        for worker in workers:
            worker.close()

        errors = [item["error"] for item in worker_results if item["error"]]
        if errors:
            raise RuntimeError("; ".join(errors))
        with sqlite3.connect(database) as connection:
            claimed_count = int(
                connection.execute(
                    "SELECT COUNT(*) FROM operation WHERE state = 'claimed'"
                ).fetchone()[0]
            )
            pending_count = int(
                connection.execute(
                    "SELECT COUNT(*) FROM operation WHERE state = 'pending'"
                ).fetchone()[0]
            )
            distinct_claimants = int(
                connection.execute(
                    "SELECT COUNT(DISTINCT claimed_by) FROM operation "
                    "WHERE state = 'claimed'"
                ).fetchone()[0]
            )
            integrity = connection.execute("PRAGMA integrity_check").fetchone()[0]

    if claimed_count != operation_count or pending_count != 0:
        raise AssertionError(
            f"durable counts mismatch: claimed={claimed_count}, "
            f"pending={pending_count}, expected={operation_count}"
        )
    if integrity != "ok":
        raise AssertionError(f"SQLite integrity_check failed: {integrity}")
    if sum(item["claimed"] for item in worker_results) != operation_count:
        raise AssertionError("worker claim totals do not match durable row count")

    return {
        "operations": operation_count,
        "workers": worker_count,
        "batch_size": batch_size,
        "journal_mode": effective_journal_mode,
        "busy_timeout_ms": busy_timeout_ms,
        "claimed": claimed_count,
        "pending": pending_count,
        "distinct_claimants": distinct_claimants,
        "transactions": sum(item["transactions"] for item in worker_results),
        "empty_polls": sum(item["empty_polls"] for item in worker_results),
        "busy_retries": sum(item["busy_retries"] for item in worker_results),
        "lock_wait_seconds": round(
            sum(item["lock_wait_seconds"] for item in worker_results), 6
        ),
        "elapsed_seconds": round(elapsed, 6),
        "operations_per_second": round(operation_count / elapsed, 2) if elapsed else 0,
        "per_worker_claims": {
            item["worker_id"]: item["claimed"] for item in worker_results
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--operations", type=int, default=1_000)
    parser.add_argument("--workers", type=int, nargs="+", default=[1, 2, 4, 8])
    parser.add_argument("--batch-sizes", type=int, nargs="+", default=[1, 8, 32, 128])
    parser.add_argument(
        "--journal-modes",
        choices=["DELETE", "WAL"],
        nargs="+",
        default=["DELETE", "WAL"],
    )
    parser.add_argument("--busy-timeout-ms", type=int, default=5_000)
    args = parser.parse_args()
    for mode in args.journal_modes:
        for worker_count in args.workers:
            for batch_size in args.batch_sizes:
                print(
                    run_scenario(
                        args.operations,
                        worker_count,
                        batch_size,
                        mode,
                        args.busy_timeout_ms,
                    )
                )


if __name__ == "__main__":
    main()
