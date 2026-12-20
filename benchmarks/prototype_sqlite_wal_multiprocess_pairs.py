"""Randomized paired WAL checkpoint experiment with two writer processes.

Each pair compares a no-reader control with a pinned-snapshot case. Two writer
processes commit independently to the same WAL database. This is a local
contention fixture, not a production capacity benchmark.
"""
from __future__ import annotations

import json
import multiprocessing as mp
import queue
import random
import sqlite3
import statistics
import tempfile
import time
from pathlib import Path
from typing import Any

TRIALS = 5
WRITER_PROCESSES = 2
COMMITS_PER_WRITER = 64
SEED = 20261220


def writer_worker(
    database: str, worker_id: int, start_event: Any, release_event: Any, result_queue: Any
) -> None:
    connection = sqlite3.connect(database, timeout=15)
    connection.execute("PRAGMA busy_timeout=15000")
    connection.execute("PRAGMA wal_autocheckpoint=0")
    latencies: list[float] = []
    start_event.wait()
    try:
        for sequence in range(COMMITS_PER_WRITER):
            started = time.perf_counter()
            connection.execute(
                "INSERT INTO events(writer_id, sequence, payload) VALUES (?, ?, ?)",
                (worker_id, sequence, f"writer-{worker_id}-{sequence}"),
            )
            connection.commit()
            latencies.append((time.perf_counter() - started) * 1000)
        result_queue.put({"worker_id": worker_id, "latencies_ms": latencies, "error": None})
        release_event.wait(timeout=45)
    except sqlite3.Error as exc:
        result_queue.put({"worker_id": worker_id, "latencies_ms": latencies, "error": repr(exc)})
        release_event.wait(timeout=45)
    finally:
        connection.close()


def percentile(values: list[float], fraction: float) -> float:
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, int((len(ordered) - 1) * fraction + 0.5)))
    return ordered[index]


def collect_worker_results(
    processes: list[mp.Process], result_queue: Any, timeout_seconds: float = 45
) -> list[dict[str, Any]]:
    """Collect one result per worker while detecting early exits and timeouts."""
    deadline = time.monotonic() + timeout_seconds
    results: list[dict[str, Any]] = []
    worker_ids: set[int] = set()
    while len(results) < len(processes):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError(
                f"timed out waiting for writer results: {len(results)}/{len(processes)}"
            )
        try:
            result = result_queue.get(timeout=min(0.25, remaining))
        except queue.Empty:
            exited = [process for process in processes if process.exitcode is not None]
            if exited and len(results) < len(processes):
                statuses = [(process.pid, process.exitcode) for process in exited]
                raise RuntimeError(
                    f"writer exited before publishing a result; received "
                    f"{len(results)}/{len(processes)} results; exits={statuses}"
                )
            continue
        worker_id = result.get("worker_id")
        if worker_id in worker_ids:
            raise RuntimeError(f"duplicate result from writer {worker_id}")
        worker_ids.add(worker_id)
        results.append(result)
    return results


def stop_workers(processes: list[mp.Process], release_event: Any) -> None:
    """Release workers, then terminate any process that ignores the grace period."""
    release_event.set()
    for process in processes:
        process.join(timeout=5)
        if process.is_alive():
            process.terminate()
            process.join(timeout=5)
        if process.is_alive():
            process.kill()
            process.join(timeout=5)


def run_case(root: Path, pair: int, pinned: bool) -> dict[str, Any]:
    label = "pinned" if pinned else "control"
    database = root / f"pair-{pair}-{label}.db"
    setup = sqlite3.connect(database)
    mode = setup.execute("PRAGMA journal_mode=WAL").fetchone()[0]
    if str(mode).lower() != "wal":
        raise RuntimeError(f"WAL mode unavailable: {mode!r}")
    setup.execute("PRAGMA wal_autocheckpoint=0")
    setup.execute(
        "CREATE TABLE events (id INTEGER PRIMARY KEY, writer_id INTEGER, "
        "sequence INTEGER, payload TEXT NOT NULL)"
    )
    setup.commit()
    setup.close()

    checkpoint_connection = sqlite3.connect(database, timeout=15)
    checkpoint_connection.execute("PRAGMA busy_timeout=15000")
    checkpoint_connection.execute("PRAGMA wal_autocheckpoint=0")
    reader: sqlite3.Connection | None = None
    if pinned:
        reader = sqlite3.connect(database, timeout=15)
        reader.execute("PRAGMA query_only=ON")
        reader.execute("BEGIN")
        assert reader.execute("SELECT COUNT(*) FROM events").fetchone()[0] == 0

    context = mp.get_context("spawn")
    start_event = context.Event()
    release_event = context.Event()
    result_queue = context.Queue()
    processes = [
        context.Process(
            target=writer_worker,
            args=(str(database), worker_id, start_event, release_event, result_queue),
        )
        for worker_id in range(WRITER_PROCESSES)
    ]
    started_processes: list[mp.Process] = []
    try:
        for process in processes:
            process.start()
            started_processes.append(process)
        started = time.perf_counter()
        start_event.set()
        try:
            worker_results = collect_worker_results(started_processes, result_queue)
        except (RuntimeError, TimeoutError):
            stop_workers(started_processes, release_event)
            raise
        elapsed = time.perf_counter() - started
        errors = [item["error"] for item in worker_results if item["error"]]
        if errors:
            raise RuntimeError(f"writer worker errors: {errors}")
    except BaseException:
        stop_workers(started_processes, release_event)
        raise

    latencies = [value for item in worker_results for value in item["latencies_ms"]]
    expected_rows = WRITER_PROCESSES * COMMITS_PER_WRITER
    checkpoint_before_release = tuple(
        checkpoint_connection.execute("PRAGMA wal_checkpoint(PASSIVE)").fetchone()
    )
    wal_path = Path(f"{database}-wal")
    wal_bytes = wal_path.stat().st_size if wal_path.exists() else 0
    if reader is not None:
        assert reader.execute("SELECT COUNT(*) FROM events").fetchone()[0] == 0

    # Keep writer connections alive until checkpoint/WAL observations are captured.
    stop_workers(started_processes, release_event)
    for process in started_processes:
        if process.is_alive() or process.exitcode != 0:
            raise RuntimeError(f"writer process {process.pid} exited {process.exitcode}")
    result_queue.close()
    result_queue.join_thread()

    if reader is not None:
        reader.rollback()
        reader.close()
    recovery_started = time.perf_counter()
    truncate = tuple(
        checkpoint_connection.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
    )
    recovery_seconds = time.perf_counter() - recovery_started
    final_rows = checkpoint_connection.execute("SELECT COUNT(*) FROM events").fetchone()[0]
    checkpoint_connection.close()

    assert final_rows == expected_rows, (final_rows, expected_rows)
    assert truncate[1:] == (0, 0), truncate
    if pinned:
        assert checkpoint_before_release[2] == 0, checkpoint_before_release
    else:
        assert checkpoint_before_release[2] == checkpoint_before_release[1], checkpoint_before_release

    return {
        "pair": pair,
        "case": label,
        "writer_processes": WRITER_PROCESSES,
        "commits_per_writer": COMMITS_PER_WRITER,
        "total_commits": expected_rows,
        "writer_wall_seconds": round(elapsed, 6),
        "commit_latency_median_ms": round(statistics.median(latencies), 4),
        "commit_latency_p95_ms": round(percentile(latencies, 0.95), 4),
        "commit_latency_max_ms": round(max(latencies), 4),
        "checkpoint_before_release": checkpoint_before_release,
        "wal_bytes_before_release": wal_bytes,
        "truncate_after_release": truncate,
        "checkpoint_recovery_seconds": round(recovery_seconds, 6),
        "final_rows": final_rows,
    }


def main() -> None:
    rng = random.Random(SEED)
    results: list[dict[str, Any]] = []
    with tempfile.TemporaryDirectory(prefix="humanity-os-wal-multiprocess-") as tmp:
        root = Path(tmp)
        for pair in range(1, TRIALS + 1):
            order = [False, True]
            rng.shuffle(order)
            for pinned in order:
                results.append(run_case(root, pair, pinned))

    grouped = {
        name: [row for row in results if row["case"] == name]
        for name in ("control", "pinned")
    }
    summary = {}
    for name, rows in grouped.items():
        summary[name] = {
            "trials": len(rows),
            "median_commit_latency_ms": round(
                statistics.median(row["commit_latency_median_ms"] for row in rows), 4
            ),
            "median_p95_commit_latency_ms": round(
                statistics.median(row["commit_latency_p95_ms"] for row in rows), 4
            ),
            "median_writer_wall_seconds": round(
                statistics.median(row["writer_wall_seconds"] for row in rows), 6
            ),
            "median_wal_bytes": int(
                statistics.median(row["wal_bytes_before_release"] for row in rows)
            ),
            "checkpoint_tuples": [row["checkpoint_before_release"] for row in rows],
        }

    print("PASS: randomized paired multi-process WAL reader/control trials")
    print(json.dumps({
        "seed": SEED,
        "trials_per_case": TRIALS,
        "randomized_pair_order": True,
        "writer_processes": WRITER_PROCESSES,
        "commits_per_writer": COMMITS_PER_WRITER,
        "summary": summary,
        "results": results,
        "caveats": [
            "Two local writer processes and a tiny synthetic table do not model production workload.",
            "Randomized order reduces simple order bias but five pairs are not a statistical guarantee.",
            "Commit latency includes SQLite lock contention and host scheduling; do not infer causality from one run.",
            "WAL bytes and TRUNCATE timings are fixture- and environment-specific, not capacity or recovery SLOs.",
        ],
    }, indent=2))


if __name__ == "__main__":
    main()
