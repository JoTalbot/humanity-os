"""Probe SQLite WAL checkpoint progress while a reader holds a snapshot.

This is a synthetic, stdlib-only diagnostic. It does not modify application code
or claim production performance. Run with:
    python benchmarks/probe_sqlite_wal_reader_contention.py --rows 20000
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import statistics
import tempfile
import time
from pathlib import Path


def percentile(values: list[float], fraction: float) -> float:
    ordered = sorted(values)
    if not ordered:
        return 0.0
    index = max(0, min(len(ordered) - 1, int((len(ordered) - 1) * fraction + 0.5)))
    return ordered[index]


def run_scenario(*, hold_reader: bool, rows: int, batch_size: int, payload_bytes: int) -> dict[str, object]:
    with tempfile.TemporaryDirectory(prefix="humanity-os-wal-probe-") as temporary:
        database = Path(temporary) / "probe.sqlite3"
        writer = sqlite3.connect(database, timeout=5.0)
        writer.execute("PRAGMA journal_mode=WAL")
        writer.execute("PRAGMA synchronous=NORMAL")
        writer.execute("CREATE TABLE sample (id INTEGER PRIMARY KEY, payload BLOB NOT NULL)")
        payload = b"x" * payload_bytes
        seed_rows = max(100, batch_size)
        writer.executemany(
            "INSERT INTO sample(payload) VALUES (?)",
            ((payload,) for _ in range(seed_rows)),
        )
        writer.commit()

        reader = sqlite3.connect(database, timeout=5.0)
        if hold_reader:
            reader.execute("BEGIN")
            reader.execute("SELECT COUNT(*) FROM sample").fetchone()

        latencies_ms: list[float] = []
        inserted = 0
        while inserted < rows:
            count = min(batch_size, rows - inserted)
            started = time.perf_counter_ns()
            writer.executemany(
                "INSERT INTO sample(payload) VALUES (?)",
                ((payload,) for _ in range(count)),
            )
            writer.commit()
            latencies_ms.append((time.perf_counter_ns() - started) / 1_000_000)
            inserted += count

        checkpoint_before_release = writer.execute("PRAGMA wal_checkpoint(PASSIVE)").fetchone()
        wal_path = Path(f"{database}-wal")
        wal_bytes_before_release = wal_path.stat().st_size if wal_path.exists() else 0

        reader.rollback()
        reader.close()
        checkpoint_after_release = writer.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
        total_rows = writer.execute("SELECT COUNT(*) FROM sample").fetchone()[0]
        writer.close()
        expected_rows = seed_rows + inserted
        if total_rows != expected_rows:
            raise RuntimeError(f"row-count mismatch: expected {expected_rows}, got {total_rows}")

        return {
            "reader_snapshot_held": hold_reader,
            "seed_rows": seed_rows,
            "written_rows": inserted,
            "total_rows_verified": total_rows,
            "write_batch_count": len(latencies_ms),
            "commit_latency_ms_p50": round(statistics.median(latencies_ms), 3),
            "commit_latency_ms_p95": round(percentile(latencies_ms, 0.95), 3),
            "wal_bytes_before_reader_release": wal_bytes_before_release,
            "passive_checkpoint_before_release": list(checkpoint_before_release or ()),
            "truncate_checkpoint_after_release": list(checkpoint_after_release or ()),
        }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rows", type=int, default=20_000, help="Rows inserted per scenario")
    parser.add_argument("--batch-size", type=int, default=1_000, help="Rows per committed batch")
    parser.add_argument("--payload-bytes", type=int, default=128, help="Payload size per row")
    args = parser.parse_args()
    if args.rows < 1 or args.batch_size < 1 or args.payload_bytes < 1:
        parser.error("--rows, --batch-size and --payload-bytes must all be positive")

    result = {
        "benchmark": "sqlite-wal-reader-contention",
        "sqlite_version": sqlite3.sqlite_version,
        "parameters": vars(args),
        "scenarios": [
            run_scenario(
                hold_reader=False,
                rows=args.rows,
                batch_size=args.batch_size,
                payload_bytes=args.payload_bytes,
            ),
            run_scenario(
                hold_reader=True,
                rows=args.rows,
                batch_size=args.batch_size,
                payload_bytes=args.payload_bytes,
            ),
        ],
        "interpretation": (
            "Compare checkpoint progress and WAL size while a read snapshot is pinned. "
            "Results are synthetic, local-filesystem observations, not production SLOs."
        ),
    }
    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
