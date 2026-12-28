"""Study how staggered reader snapshots constrain SQLite WAL checkpoints.

Synthetic stdlib-only experiment. Uses a disposable temporary database; it never
opens a HUMANITY OS workspace. Run:
    python benchmarks/probe_sqlite_wal_multi_reader.py --readers 3 --rows-per-stage 2000 --trials 5
"""
from __future__ import annotations

import argparse
import json
import multiprocessing
import sqlite3
import statistics
import tempfile
import time
from pathlib import Path
from typing import Any


def _hold_reader(database: str, ready: Any, release: Any, result: Any) -> None:
    connection = sqlite3.connect(database, timeout=10.0)
    try:
        connection.execute("BEGIN")
        snapshot_rows = connection.execute("SELECT COUNT(*) FROM sample").fetchone()[0]
        result.put({"snapshot_rows": snapshot_rows})
        ready.set()
        # The parent owns reader lifetime; no child-side timeout can invalidate a pin.
        release.wait()
    finally:
        connection.rollback()
        connection.close()


def _checkpoint(connection: sqlite3.Connection, database: Path, readers: list[Any],
                released_count: int, phase: str) -> dict[str, Any]:
    alive = [index for index, process in enumerate(readers) if process.is_alive()]
    if len(alive) != len(readers) - released_count:
        raise RuntimeError(
            f"reader lifetime mismatch before {phase}: expected "
            f"{len(readers) - released_count} alive, found {len(alive)}"
        )
    started = time.perf_counter_ns()
    result = connection.execute("PRAGMA wal_checkpoint(PASSIVE)").fetchone()
    elapsed_ms = (time.perf_counter_ns() - started) / 1_000_000
    wal_path = Path(f"{database}-wal")
    return {
        "phase": phase,
        "released_readers": released_count,
        "alive_reader_indexes": alive,
        "busy": result[0],
        "log_frames": result[1],
        "checkpointed_frames": result[2],
        "wal_bytes": wal_path.stat().st_size if wal_path.exists() else 0,
        "checkpoint_elapsed_ms": round(elapsed_ms, 3),
    }


def run(readers_count: int, rows_per_stage: int, batch_size: int,
        payload_bytes: int) -> dict[str, Any]:
    context = multiprocessing.get_context("spawn")
    with tempfile.TemporaryDirectory(prefix="humanity-os-wal-multi-reader-") as temporary:
        database = Path(temporary) / "probe.sqlite3"
        writer = sqlite3.connect(database, timeout=10.0)
        writer.execute("PRAGMA journal_mode=WAL")
        writer.execute("PRAGMA synchronous=NORMAL")
        # Disable only this connection's auto-checkpoint to isolate explicit
        # checkpoint observations from commit-triggered PASSIVE checkpoints.
        writer.execute("PRAGMA wal_autocheckpoint=0")
        autocheckpoint_pages = writer.execute("PRAGMA wal_autocheckpoint").fetchone()[0]
        writer.execute("CREATE TABLE sample (id INTEGER PRIMARY KEY, payload BLOB NOT NULL)")
        payload = b"x" * payload_bytes
        seed_rows = max(100, batch_size)
        writer.executemany(
            "INSERT INTO sample(payload) VALUES (?)", ((payload,) for _ in range(seed_rows))
        )
        writer.commit()
        writer.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()

        processes: list[Any] = []
        releases: list[Any] = []
        snapshots: list[dict[str, int]] = []
        write_latencies: list[float] = []
        inserted = 0
        expected_total = seed_rows + rows_per_stage * (readers_count + 1)

        def write_stage() -> None:
            nonlocal inserted
            remaining = rows_per_stage
            while remaining:
                count = min(batch_size, remaining)
                started = time.perf_counter_ns()
                writer.executemany(
                    "INSERT INTO sample(payload) VALUES (?)", ((payload,) for _ in range(count))
                )
                writer.commit()
                write_latencies.append((time.perf_counter_ns() - started) / 1_000_000)
                inserted += count
                remaining -= count

        try:
            for index in range(readers_count):
                ready, release = context.Event(), context.Event()
                result = context.Queue()
                process = context.Process(
                    target=_hold_reader,
                    args=(str(database), ready, release, result),
                )
                process.start()
                processes.append(process)
                releases.append(release)
                if not ready.wait(15.0):
                    raise TimeoutError(f"reader {index} did not establish its snapshot")
                snapshot = result.get(timeout=3.0)
                expected_snapshot = seed_rows + inserted
                if snapshot.get("snapshot_rows") != expected_snapshot:
                    raise RuntimeError(
                        f"reader {index} snapshot mismatch: expected {expected_snapshot}, "
                        f"got {snapshot.get('snapshot_rows')}"
                    )
                snapshots.append({"reader_index": index, **snapshot})
                write_stage()

            # Add a final write stage after the newest reader's snapshot.
            write_stage()
            observations = [
                _checkpoint(writer, database, processes, 0, "all_readers_pinned")
            ]

            # Release oldest snapshots first. Each remaining checkpoint records
            # how much further SQLite can advance with a younger oldest reader.
            for index, release in enumerate(releases):
                release.set()
                processes[index].join(timeout=10.0)
                if processes[index].is_alive():
                    raise TimeoutError(f"reader {index} did not exit after release")
                if processes[index].exitcode != 0:
                    raise RuntimeError(
                        f"reader {index} exited with code {processes[index].exitcode}"
                    )
                observations.append(
                    _checkpoint(writer, database, processes, index + 1,
                                f"after_releasing_reader_{index}")
                )
        finally:
            for release in releases:
                release.set()
            for process in processes:
                process.join(timeout=2.0)
                if process.is_alive():
                    process.terminate()
                    process.join()

        truncate = writer.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
        final_rows = writer.execute("SELECT COUNT(*) FROM sample").fetchone()[0]
        writer.close()
        if final_rows != expected_total:
            raise RuntimeError(
                f"row-count mismatch: expected {expected_total}, got {final_rows}"
            )

        return {
            "reader_processes": readers_count,
            "reader_snapshots": snapshots,
            "wal_autocheckpoint_pages": autocheckpoint_pages,
            "seed_rows": seed_rows,
            "rows_written_between_each_reader": rows_per_stage,
            "rows_written_after_newest_reader": rows_per_stage,
            "total_rows_verified": final_rows,
            "write_commit_count": len(write_latencies),
            "write_commit_latency_ms_p50": round(statistics.median(write_latencies), 3),
            "checkpoint_observations": observations,
            "truncate_checkpoint_after_all_readers_released": list(truncate or ()),
        }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--readers", type=int, default=3)
    parser.add_argument("--rows-per-stage", type=int, default=2000)
    parser.add_argument("--batch-size", type=int, default=250)
    parser.add_argument("--payload-bytes", type=int, default=128)
    parser.add_argument("--trials", type=int, default=3)
    args = parser.parse_args()
    if min(args.readers, args.rows_per_stage, args.batch_size,
           args.payload_bytes, args.trials) < 1:
        parser.error("all numeric parameters must be positive")

    trials = [
        run(args.readers, args.rows_per_stage, args.batch_size, args.payload_bytes)
        for _ in range(args.trials)
    ]
    checkpoint_elapsed = [
        observation["checkpoint_elapsed_ms"]
        for trial in trials
        for observation in trial["checkpoint_observations"]
    ]
    print(json.dumps({
        "benchmark": "sqlite-wal-staggered-multi-reader-checkpoint",
        "sqlite_version": sqlite3.sqlite_version,
        "parameters": vars(args),
        "trials": trials,
        "summary": {
            "trial_count": len(trials),
            "checkpoint_elapsed_ms_median": round(statistics.median(checkpoint_elapsed), 3),
            "checkpoint_observation_count": len(checkpoint_elapsed),
        },
        "interpretation": (
            "Synthetic staggered-snapshot experiment. Compare frame counts and reader "
            "release phases on the same SQLite build and filesystem; do not infer "
            "production limits or tune checkpoint settings from this probe alone."
        ),
    }, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
