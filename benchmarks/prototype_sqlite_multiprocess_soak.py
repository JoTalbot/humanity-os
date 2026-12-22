"""Research-only multi-process SQLite contention soak probe.

Uses disposable databases and independent processes; not a production benchmark.
"""
from __future__ import annotations

import argparse
import json
import math
import multiprocessing
import platform
import queue
import sqlite3
import statistics
import tempfile
import time
from contextlib import closing
from pathlib import Path

CHECKPOINTS = ("NONE", "PASSIVE", "FULL", "RESTART", "TRUNCATE")


def percentile(values: list[float], fraction: float) -> float:
    if not values:
        raise ValueError("percentile requires samples")
    if not 0 < fraction <= 1:
        raise ValueError("fraction must be in (0, 1]")
    return sorted(values)[math.ceil(fraction * len(values)) - 1]


def validate_config(
    readers: int,
    writers: int,
    operations: int,
    hold_ms: float,
    page_size: int,
    busy_timeout_ms: int,
    timeout_s: float,
    checkpoint_policy: str,
) -> None:
    if not 1 <= readers <= 16 or not 1 <= writers <= 8:
        raise ValueError("readers must be 1..16 and writers 1..8")
    if not 1 <= operations <= 5000:
        raise ValueError("operations must be 1..5000")
    if not 0 <= hold_ms <= 100:
        raise ValueError("hold-ms must be 0..100")
    if page_size not in (512, 1024, 2048, 4096, 8192, 16384, 32768, 65536):
        raise ValueError("unsupported SQLite page size")
    if not 1 <= busy_timeout_ms <= 30000:
        raise ValueError("busy-timeout-ms must be 1..30000")
    if not 1 <= timeout_s <= 300:
        raise ValueError("timeout-s must be 1..300")
    if checkpoint_policy not in CHECKPOINTS:
        raise ValueError(f"checkpoint-policy must be one of {CHECKPOINTS}")


def _connect(path: str, busy_timeout_ms: int) -> sqlite3.Connection:
    db = sqlite3.connect(path, timeout=busy_timeout_ms / 1000)
    db.execute(f"PRAGMA busy_timeout = {busy_timeout_ms}")
    return db


def _worker(
    role: str,
    worker_id: int,
    path: str,
    start_event,
    results,
    operations: int,
    hold_ms: float,
    busy_timeout_ms: int,
) -> None:
    latencies: list[float] = []
    busy_errors = 0
    completed = 0
    observed: list[int] = []
    try:
        db = _connect(path, busy_timeout_ms)
        try:
            start_event.wait()
            if role == "writer":
                for _ in range(operations):
                    tick = time.perf_counter_ns()
                    try:
                        db.execute("BEGIN IMMEDIATE")
                        db.execute("UPDATE counter SET value = value + 1 WHERE id = 1")
                        if hold_ms:
                            time.sleep(hold_ms / 1000)
                        db.commit()
                        completed += 1
                        latencies.append((time.perf_counter_ns() - tick) / 1e6)
                    except sqlite3.OperationalError as exc:
                        db.rollback()
                        if "locked" not in str(exc).lower() and "busy" not in str(exc).lower():
                            raise
                        busy_errors += 1
            else:
                for _ in range(operations * 2):
                    tick = time.perf_counter_ns()
                    try:
                        row = db.execute("SELECT value FROM counter WHERE id = 1").fetchone()
                        observed.append(int(row[0]))
                        completed += 1
                        latencies.append((time.perf_counter_ns() - tick) / 1e6)
                    except sqlite3.OperationalError as exc:
                        if "locked" not in str(exc).lower() and "busy" not in str(exc).lower():
                            raise
                        busy_errors += 1
        finally:
            db.close()
        results.put({
            "worker": f"{role}-{worker_id}",
            "completed": completed,
            "busy_errors": busy_errors,
            "latencies_ms": latencies,
            "observed_min": min(observed) if observed else None,
            "observed_max": max(observed) if observed else None,
        })
    except BaseException as exc:
        results.put({
            "worker": f"{role}-{worker_id}",
            "error": f"{type(exc).__name__}: {exc}",
            "completed": completed,
            "busy_errors": busy_errors,
            "latencies_ms": latencies,
        })


def _start_processes(processes, started_processes) -> None:
    """Track each child immediately after a successful start for partial-start cleanup."""
    for process in processes:
        process.start()
        started_processes.append(process)


def _stop_processes(
    processes,
    terminate_timeout_s: float = 1.0,
    kill_timeout_s: float = 1.0,
) -> list[str]:
    """Escalate child cleanup and return workers whose exit could not be confirmed."""
    for process in processes:
        try:
            if process.is_alive():
                process.terminate()
        except Exception:
            pass

    terminate_deadline = time.monotonic() + terminate_timeout_s
    for process in processes:
        try:
            process.join(max(0.0, terminate_deadline - time.monotonic()))
        except Exception:
            pass

    for process in processes:
        try:
            if process.is_alive():
                process.kill()
        except Exception:
            pass

    kill_deadline = time.monotonic() + kill_timeout_s
    for process in processes:
        try:
            process.join(max(0.0, kill_deadline - time.monotonic()))
        except Exception:
            pass

    # A bounded join is only a wait attempt; verify that every child actually exited.
    survivors: list[str] = []
    for process in processes:
        label = str(getattr(process, "name", type(process).__name__))
        try:
            if process.is_alive():
                survivors.append(label)
        except Exception as exc:
            survivors.append(f"{label} (liveness unknown: {type(exc).__name__})")
    return survivors


def _validate_checkpoint_invariants(stable: bool, truncate: tuple[int, ...]) -> None:
    """Require a stable pinned snapshot and a fully successful zero-frame truncate."""
    if not stable or tuple(truncate) != (0, 0, 0):
        raise AssertionError("pinned snapshot or post-release checkpoint invariant failed")


def _collect_worker_results(results, worker_count: int, deadline: float) -> list[dict[str, object]]:
    """Drain large queue messages before joining workers, avoiding feeder/join deadlock."""
    messages: list[dict[str, object]] = []
    for _ in range(worker_count):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise RuntimeError("worker result collection exceeded the shared deadline")
        try:
            messages.append(results.get(timeout=remaining))
        except queue.Empty as exc:
            raise RuntimeError("timed out waiting for worker result messages") from exc
    return messages


def _summary(samples: list[float]) -> dict[str, float | int]:
    if not samples:
        return {"count": 0}
    return {
        "count": len(samples),
        "p50_ms": round(statistics.median(samples), 4),
        "p95_ms": round(percentile(samples, 0.95), 4),
        "p99_ms": round(percentile(samples, 0.99), 4),
        "max_ms": round(max(samples), 4),
    }


def run_round(
    journal_mode: str,
    readers: int,
    writers: int,
    operations: int,
    hold_ms: float,
    page_size: int,
    busy_timeout_ms: int,
    timeout_s: float,
    checkpoint_policy: str,
) -> dict[str, object]:
    ctx = multiprocessing.get_context("spawn")
    with tempfile.TemporaryDirectory(prefix="humanity-sqlite-multiprocess-") as directory:
        path = Path(directory) / "soak.sqlite3"
        with closing(sqlite3.connect(path)) as db:
            db.execute(f"PRAGMA page_size = {page_size}")
            db.execute("VACUUM")
            mode = db.execute(f"PRAGMA journal_mode = {journal_mode}").fetchone()[0]
            if mode.lower() != journal_mode.lower():
                raise RuntimeError(f"requested {journal_mode}, got {mode}")
            actual_page_size = int(db.execute("PRAGMA page_size").fetchone()[0])
            if actual_page_size != page_size:
                raise RuntimeError(f"requested page size {page_size}, got {actual_page_size}")
            db.execute("CREATE TABLE counter (id INTEGER PRIMARY KEY, value INTEGER NOT NULL)")
            db.execute("INSERT INTO counter VALUES (1, 0)")
            db.commit()

        start_event = ctx.Event()
        results = ctx.Queue()
        processes = []
        for role, count in (("reader", readers), ("writer", writers)):
            for worker_id in range(count):
                process = ctx.Process(
                    target=_worker,
                    args=(
                        role, worker_id, str(path), start_event, results,
                        operations, hold_ms, busy_timeout_ms,
                    ),
                    name=f"sqlite-soak-{role}-{worker_id}",
                )
                processes.append(process)
        deadline = time.monotonic() + timeout_s
        started_processes = []
        try:
            # Keep startup inside the guarded lifecycle: a later start() can fail after earlier
            # children exist. Track each successful start so cleanup never touches unstarted
            # Process objects and cannot leave children blocked on the start gate.
            _start_processes(processes, started_processes)
            start_event.set()

            # Drain each potentially large payload while children are alive. Joining first can
            # deadlock when a child queue feeder blocks flushing a message into a full pipe.
            messages = _collect_worker_results(results, len(started_processes), deadline)
            for process in started_processes:
                process.join(max(0.0, deadline - time.monotonic()))
            alive = [process.name for process in started_processes if process.is_alive()]
            if alive:
                raise RuntimeError(f"worker processes exceeded {timeout_s}s: {alive}")
            failed = [
                (process.name, process.exitcode)
                for process in started_processes
                if process.exitcode != 0
            ]
            if failed:
                raise RuntimeError(f"worker processes exited abnormally: {failed}")
        except BaseException as exc:
            survivors = _stop_processes(started_processes)
            if survivors:
                exc.add_note(
                    "Worker cleanup could not confirm exit for: " + ", ".join(survivors)
                )
            raise
        finally:
            results.close()
            results.join_thread()
        errors = [message for message in messages if "error" in message]
        if errors:
            raise RuntimeError(f"worker failures: {errors}")

        with sqlite3.connect(path) as db:
            final_value = int(db.execute("SELECT value FROM counter WHERE id = 1").fetchone()[0])
        writer_commits = sum(
            int(message["completed"]) for message in messages
            if str(message["worker"]).startswith("writer-")
        )
        if final_value != writer_commits:
            raise AssertionError(f"counter {final_value} != reported commits {writer_commits}")

        read_samples = [
            value for message in messages
            if str(message["worker"]).startswith("reader-")
            for value in message["latencies_ms"]
        ]
        write_samples = [
            value for message in messages
            if str(message["worker"]).startswith("writer-")
            for value in message["latencies_ms"]
        ]
        report: dict[str, object] = {
            "journal_mode": journal_mode,
            "readers": readers,
            "writers": writers,
            "operations_per_worker": operations,
            "hold_ms": hold_ms,
            "page_size": page_size,
            "busy_timeout_ms": busy_timeout_ms,
            "reader_latency": _summary(read_samples),
            "writer_transaction_latency": _summary(write_samples),
            "reader_operations": sum(
                int(message["completed"]) for message in messages
                if str(message["worker"]).startswith("reader-")
            ),
            "writer_commits": writer_commits,
            "busy_errors": sum(int(message["busy_errors"]) for message in messages),
            "final_counter": final_value,
            "worker_exit_codes": [process.exitcode for process in processes],
        }
        if journal_mode == "WAL" and checkpoint_policy != "NONE":
            reader = _connect(str(path), busy_timeout_ms)
            try:
                reader.execute("BEGIN")
                pinned = int(reader.execute("SELECT value FROM counter WHERE id=1").fetchone()[0])
                with closing(_connect(str(path), busy_timeout_ms)) as writer:
                    for _ in range(8):
                        writer.execute("UPDATE counter SET value=value+1 WHERE id=1")
                        writer.commit()
                with closing(_connect(str(path), busy_timeout_ms)) as checkpoint:
                    checkpoint_result = tuple(
                        int(value) for value in checkpoint.execute(
                            f"PRAGMA wal_checkpoint({checkpoint_policy})"
                        ).fetchone()
                    )
                stable = int(reader.execute("SELECT value FROM counter WHERE id=1").fetchone()[0]) == pinned
                reader.rollback()
            finally:
                reader.close()
            with closing(_connect(str(path), busy_timeout_ms)) as checkpoint:
                truncate = tuple(
                    int(value) for value in checkpoint.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
                )
            report["checkpoint_probe"] = {
                "policy": checkpoint_policy,
                "pinned_snapshot_stable": stable,
                "checkpoint_result": checkpoint_result,
                "post_release_truncate": truncate,
            }
            _validate_checkpoint_invariants(stable, truncate)
        return report


def _summarize_repeated_rounds(reports: list[dict[str, object]]) -> dict[str, object]:
    """Summarize run-level latency distributions without pooling operation samples."""
    if not reports:
        raise ValueError("at least one completed round is required")

    def summarize(metric: str) -> dict[str, dict[str, float | int]]:
        summaries = {}
        for key in ("p50_ms", "p95_ms", "p99_ms"):
            values = [
                float(report[metric][key])
                for report in reports
                if isinstance(report.get(metric), dict) and key in report[metric]
            ]
            summaries[key] = _summary(values)
        return summaries

    return {
        "rounds": len(reports),
        "reader_round_latency": summarize("reader_latency"),
        "writer_round_latency": summarize("writer_transaction_latency"),
        "total_reader_operations": sum(int(report["reader_operations"]) for report in reports),
        "total_writer_commits": sum(int(report["writer_commits"]) for report in reports),
        "total_busy_errors": sum(int(report["busy_errors"]) for report in reports),
        "final_counters": [int(report["final_counter"]) for report in reports],
    }


def run_repeated(
    journal_mode: str,
    rounds: int,
    readers: int,
    writers: int,
    operations: int,
    hold_ms: float,
    page_size: int,
    busy_timeout_ms: int,
    timeout_s: float,
    checkpoint_policy: str,
) -> tuple[list[dict[str, object]], dict[str, object]]:
    """Run isolated fixtures repeatedly and summarize run-level, not pooled, latency."""
    if not 1 <= rounds <= 20:
        raise ValueError("rounds must be 1..20")
    reports = [
        run_round(
            journal_mode,
            readers,
            writers,
            operations,
            hold_ms,
            page_size,
            busy_timeout_ms,
            timeout_s,
            checkpoint_policy,
        )
        for _ in range(rounds)
    ]
    return reports, _summarize_repeated_rounds(reports)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--journal-mode", choices=("WAL", "DELETE"), default="WAL")
    parser.add_argument(
        "--rounds",
        type=int,
        default=3,
        help="independent disposable-fixture repetitions (1..20)",
    )
    parser.add_argument("--readers", type=int, default=2)
    parser.add_argument("--writers", type=int, default=2)
    parser.add_argument("--operations", type=int, default=40)
    parser.add_argument("--hold-ms", type=float, default=1.0)
    parser.add_argument("--page-size", type=int, default=4096)
    parser.add_argument("--busy-timeout-ms", type=int, default=5000)
    parser.add_argument("--timeout-s", type=float, default=45.0)
    parser.add_argument("--checkpoint-policy", choices=CHECKPOINTS, default="PASSIVE")
    args = parser.parse_args()
    if not 1 <= args.rounds <= 20:
        parser.error("--rounds must be 1..20")
    validate_config(
        args.readers, args.writers, args.operations, args.hold_ms, args.page_size,
        args.busy_timeout_ms, args.timeout_s, args.checkpoint_policy,
    )
    round_results, aggregate = run_repeated(
        args.journal_mode, args.rounds, args.readers, args.writers, args.operations,
        args.hold_ms, args.page_size, args.busy_timeout_ms, args.timeout_s,
        args.checkpoint_policy,
    )
    report = {
        "environment": {
            "python": platform.python_version(),
            "sqlite": sqlite3.sqlite_version,
            "platform": platform.platform(),
            "multiprocessing_start_method": "spawn",
        },
        "round_results": round_results,
        "aggregate": aggregate,
        "limitations": [
            "Disposable single-host SQLite fixture; not production ReasoningEngine or API traffic.",
            "Process scheduling, filesystem cache, SQLite build, and host load affect timings.",
            "Busy errors are counted, not retried beyond SQLite busy_timeout.",
            "WAL checkpoint probe is a separate phase after concurrent workers exit.",
            "DELETE and WAL results must remain separate; no journal-mode default recommendation.",
        ],
    }
    print(json.dumps(report, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
