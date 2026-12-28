"""Probe SQLite online-backup consistency and writer contention under WAL load.

Run with: python benchmarks/probe_sqlite_backup_writer_contention.py
This is a synthetic local-filesystem experiment, not a production workload test.
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import statistics
import tempfile
import threading
import time
from contextlib import closing
from pathlib import Path


def percentile(values: list[float], fraction: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, int((len(ordered) - 1) * fraction)))
    return ordered[index]


def create_database(path: Path, seed_rows: int, payload_bytes: int) -> None:
    payload = "s" * payload_bytes
    with closing(sqlite3.connect(path, timeout=30)) as connection, connection:
        connection.execute("PRAGMA journal_mode=WAL")
        connection.execute("PRAGMA synchronous=NORMAL")
        connection.execute(
            "CREATE TABLE batches (batch_id INTEGER PRIMARY KEY, expected_rows INTEGER NOT NULL)"
        )
        connection.execute(
            "CREATE TABLE records (batch_id INTEGER NOT NULL, ordinal INTEGER NOT NULL, "
            "payload TEXT NOT NULL, PRIMARY KEY(batch_id, ordinal), "
            "FOREIGN KEY(batch_id) REFERENCES batches(batch_id))"
        )
        connection.execute("PRAGMA foreign_keys=ON")
        connection.execute("INSERT INTO batches VALUES (0, ?)", (seed_rows,))
        connection.executemany(
            "INSERT INTO records VALUES (0, ?, ?)",
            ((ordinal, payload) for ordinal in range(seed_rows)),
        )


def run_probe(
    *,
    writer_batches: int,
    batch_size: int,
    payload_bytes: int,
    seed_rows: int,
    pages_per_step: int,
    backup_sleep: float,
    writer_delay: float,
) -> dict[str, object]:
    with tempfile.TemporaryDirectory(prefix="humanity-os-backup-probe-") as temporary:
        root = Path(temporary)
        source_path = root / "source.sqlite"
        backup_path = root / "snapshot.sqlite"
        create_database(source_path, seed_rows, payload_bytes)

        first_commit = threading.Event()
        writer_finished = threading.Event()
        writer_errors: list[str] = []
        writer_latencies: list[float] = []
        payload = "w" * payload_bytes

        def writer() -> None:
            try:
                with closing(sqlite3.connect(source_path, timeout=30)) as connection:
                    connection.execute("PRAGMA foreign_keys=ON")
                    connection.execute("PRAGMA busy_timeout=30000")
                    for batch_id in range(1, writer_batches + 1):
                        started = time.perf_counter()
                        with connection:
                            connection.execute(
                                "INSERT INTO batches(batch_id, expected_rows) VALUES (?, ?)",
                                (batch_id, batch_size),
                            )
                            connection.executemany(
                                "INSERT INTO records(batch_id, ordinal, payload) VALUES (?, ?, ?)",
                                ((batch_id, ordinal, payload) for ordinal in range(batch_size)),
                            )
                        writer_latencies.append(time.perf_counter() - started)
                        first_commit.set()
                        time.sleep(writer_delay)
            except Exception as error:  # noqa: BLE001 - surface thread failures to the parent
                writer_errors.append(f"{type(error).__name__}: {error}")
                first_commit.set()
            finally:
                writer_finished.set()

        worker = threading.Thread(target=writer, name="sqlite-backup-probe-writer")
        worker.start()
        if not first_commit.wait(timeout=30):
            raise TimeoutError("writer did not complete its first transaction")

        backup_started = time.perf_counter()
        with closing(sqlite3.connect(source_path, timeout=30)) as source, closing(
            sqlite3.connect(backup_path, timeout=30)
        ) as target:
            source.execute("PRAGMA busy_timeout=30000")
            source.backup(target, pages=pages_per_step, sleep=backup_sleep)
            integrity = target.execute("PRAGMA integrity_check").fetchone()[0]
            snapshot_batches = target.execute(
                "SELECT batch_id, expected_rows FROM batches ORDER BY batch_id"
            ).fetchall()
            snapshot_counts = dict(
                target.execute(
                    "SELECT batch_id, COUNT(*) FROM records GROUP BY batch_id"
                ).fetchall()
            )
            snapshot_rows = target.execute("SELECT COUNT(*) FROM records").fetchone()[0]
        backup_seconds = time.perf_counter() - backup_started
        writer_finished_at_backup_return = writer_finished.is_set()
        worker.join(timeout=60)
        if worker.is_alive():
            raise TimeoutError("writer thread did not finish")
        if writer_errors:
            raise RuntimeError("; ".join(writer_errors))
        if integrity != "ok":
            raise AssertionError(f"snapshot integrity_check returned {integrity!r}")

        incomplete = [
            {"batch_id": batch_id, "expected": expected, "actual": snapshot_counts.get(batch_id, 0)}
            for batch_id, expected in snapshot_batches
            if snapshot_counts.get(batch_id, 0) != expected
        ]
        if incomplete:
            raise AssertionError(f"snapshot contains partial transactions: {incomplete[:5]}")
        if len(snapshot_counts) != len(snapshot_batches):
            raise AssertionError("snapshot contains records without a corresponding batch marker")

        with closing(sqlite3.connect(source_path)) as final:
            final_rows = final.execute("SELECT COUNT(*) FROM records").fetchone()[0]
            final_batches = final.execute("SELECT COUNT(*) FROM batches").fetchone()[0]
            page_count = final.execute("PRAGMA page_count").fetchone()[0]
            page_size = final.execute("PRAGMA page_size").fetchone()[0]

        latencies_ms = [latency * 1000 for latency in writer_latencies]
        return {
            "result": "PASS",
            "sqlite_version": sqlite3.sqlite_version,
            "journal_mode": "WAL",
            "seed_rows": seed_rows,
            "writer_batches": writer_batches,
            "batch_size": batch_size,
            "payload_bytes": payload_bytes,
            "pages_per_backup_step": pages_per_step,
            "backup_sleep_seconds": backup_sleep,
            "writer_delay_seconds": writer_delay,
            "database_size_bytes_estimate": page_count * page_size,
            "backup_seconds": round(backup_seconds, 6),
            "snapshot_rows": snapshot_rows,
            "snapshot_batches": len(snapshot_batches),
            "final_rows": final_rows,
            "final_batches": final_batches,
            "writer_commit_latency_ms": {
                "count": len(latencies_ms),
                "median": round(statistics.median(latencies_ms), 3) if latencies_ms else 0.0,
                "p95": round(percentile(latencies_ms, 0.95), 3),
                "max": round(max(latencies_ms), 3) if latencies_ms else 0.0,
            },
            "snapshot_is_consistent_transaction_boundary": True,
            "writer_finished_before_backup_return": writer_finished_at_backup_return,
        }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--writer-batches", type=int, default=200)
    parser.add_argument("--batch-size", type=int, default=100)
    parser.add_argument("--payload-bytes", type=int, default=1024)
    parser.add_argument("--seed-rows", type=int, default=8000)
    parser.add_argument("--pages-per-step", type=int, default=-1)
    parser.add_argument("--backup-sleep", type=float, default=0.001)
    parser.add_argument("--writer-delay", type=float, default=0.01)
    args = parser.parse_args()
    if min(args.writer_batches, args.batch_size, args.payload_bytes, args.seed_rows) < 1:
        parser.error("workload integer parameters must be positive")
    if args.pages_per_step == 0 or args.pages_per_step < -1:
        parser.error("--pages-per-step must be -1 (single step) or a positive page count")
    if args.backup_sleep < 0 or args.writer_delay < 0:
        parser.error("sleep/delay parameters must be non-negative")
    result = run_probe(
        writer_batches=args.writer_batches,
        batch_size=args.batch_size,
        payload_bytes=args.payload_bytes,
        seed_rows=args.seed_rows,
        pages_per_step=args.pages_per_step,
        backup_sleep=args.backup_sleep,
        writer_delay=args.writer_delay,
    )
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
