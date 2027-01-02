"""Measure WAL checkpoint progress with a pinned reader in another process.

Synthetic stdlib-only diagnostic. It uses a disposable temporary database and does
not open or modify a HUMANITY OS workspace. Run:
    python benchmarks/probe_sqlite_wal_multiprocess.py --rows 20000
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


def _hold_reader(database: str, ready: object, release: object, result: object) -> None:
    connection = sqlite3.connect(database, timeout=10.0)
    try:
        connection.execute("BEGIN")
        count = connection.execute("SELECT COUNT(*) FROM sample").fetchone()[0]
        result.put({"snapshot_rows": count})
        ready.set()
        # The parent owns the release event. An arbitrary child-side timeout could
        # expire during a large write workload and silently invalidate the pin.
        release.wait()
    finally:
        connection.rollback()
        connection.close()


def _percentile(values: list[float], fraction: float) -> float:
    ordered = sorted(values)
    if not ordered:
        return 0.0
    index = max(0, min(len(ordered) - 1, round((len(ordered) - 1) * fraction)))
    return ordered[index]


def run(rows: int, batch_size: int, payload_bytes: int) -> dict[str, object]:
    context = multiprocessing.get_context("spawn")
    with tempfile.TemporaryDirectory(prefix="humanity-os-wal-multiprocess-") as temporary:
        database = Path(temporary) / "probe.sqlite3"
        writer = sqlite3.connect(database, timeout=10.0)
        writer.execute("PRAGMA journal_mode=WAL")
        writer.execute("PRAGMA synchronous=NORMAL")
        wal_autocheckpoint_pages = writer.execute("PRAGMA wal_autocheckpoint").fetchone()[0]
        writer.execute("CREATE TABLE sample (id INTEGER PRIMARY KEY, payload BLOB NOT NULL)")
        payload = b"x" * payload_bytes
        seed_rows = max(100, batch_size)
        writer.executemany("INSERT INTO sample(payload) VALUES (?)", ((payload,) for _ in range(seed_rows)))
        writer.commit()
        writer.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()

        ready, release = context.Event(), context.Event()
        result = context.Queue()
        reader = context.Process(target=_hold_reader, args=(str(database), ready, release, result))
        reader.start()
        try:
            if not ready.wait(10.0):
                raise TimeoutError("reader process did not establish its snapshot")
            reader_snapshot = result.get(timeout=2.0)
            if reader_snapshot.get("snapshot_rows") != seed_rows:
                raise RuntimeError(
                    f"reader snapshot mismatch: expected {seed_rows}, "
                    f"got {reader_snapshot.get('snapshot_rows')}"
                )
            latencies: list[float] = []
            inserted = 0
            while inserted < rows:
                count = min(batch_size, rows - inserted)
                started = time.perf_counter_ns()
                writer.executemany("INSERT INTO sample(payload) VALUES (?)", ((payload,) for _ in range(count)))
                writer.commit()
                latencies.append((time.perf_counter_ns() - started) / 1_000_000)
                inserted += count

            # A child that exited unexpectedly must never be reported as a
            # pinned-reader checkpoint observation.
            if not reader.is_alive():
                raise RuntimeError("reader process exited before the pinned checkpoint observation")
            checkpoint_pinned = writer.execute("PRAGMA wal_checkpoint(PASSIVE)").fetchone()
            wal_path = Path(f"{database}-wal")
            wal_bytes_pinned = wal_path.stat().st_size if wal_path.exists() else 0
        finally:
            release.set()
            reader.join(timeout=10.0)
            if reader.is_alive():
                reader.terminate()
                reader.join()
            if reader.exitcode != 0:
                writer.close()
                raise RuntimeError(f"reader process failed with exit code {reader.exitcode}")

        checkpoint_released = writer.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
        total_rows = writer.execute("SELECT COUNT(*) FROM sample").fetchone()[0]
        writer.close()
        expected_rows = seed_rows + rows
        if total_rows != expected_rows:
            raise RuntimeError(f"row-count mismatch: expected {expected_rows}, got {total_rows}")

        return {
            "reader_process": "spawned child process",
            "reader_snapshot": reader_snapshot,
            "wal_autocheckpoint_pages": wal_autocheckpoint_pages,
            "seed_rows": seed_rows,
            "written_rows": rows,
            "total_rows_verified": total_rows,
            "write_batch_count": len(latencies),
            "commit_latency_ms_p50": round(statistics.median(latencies), 3),
            "commit_latency_ms_p95": round(_percentile(latencies, 0.95), 3),
            "wal_bytes_while_reader_pinned": wal_bytes_pinned,
            "passive_checkpoint_while_reader_pinned": list(checkpoint_pinned or ()),
            "truncate_checkpoint_after_reader_release": list(checkpoint_released or ()),
        }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rows", type=int, default=20_000)
    parser.add_argument("--batch-size", type=int, default=1_000)
    parser.add_argument("--payload-bytes", type=int, default=128)
    parser.add_argument("--trials", type=int, default=3)
    args = parser.parse_args()
    if min(args.rows, args.batch_size, args.payload_bytes, args.trials) < 1:
        parser.error("--rows, --batch-size, --payload-bytes and --trials must all be positive")
    trials = [run(args.rows, args.batch_size, args.payload_bytes) for _ in range(args.trials)]
    commit_p50 = [trial["commit_latency_ms_p50"] for trial in trials]
    commit_p95 = [trial["commit_latency_ms_p95"] for trial in trials]
    print(json.dumps({
        "benchmark": "sqlite-wal-multiprocess-reader-contention",
        "sqlite_version": sqlite3.sqlite_version,
        "parameters": vars(args),
        "trials": trials,
        "summary": {
            "trial_count": len(trials),
            "commit_latency_ms_p50_median_across_trials": round(statistics.median(commit_p50), 3),
            "commit_latency_ms_p95_median_across_trials": round(statistics.median(commit_p95), 3),
            "wal_bytes_pinned_median": int(statistics.median(
                trial["wal_bytes_while_reader_pinned"] for trial in trials
            )),
        },
        "interpretation": (
            "Synthetic cross-process snapshot/checkpoint observation only. Compare "
            "checkpoint frame counts, not WAL file size alone; retain per-trial output "
            "and repeat on the same host/filesystem before drawing conclusions."
        ),
    }, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
