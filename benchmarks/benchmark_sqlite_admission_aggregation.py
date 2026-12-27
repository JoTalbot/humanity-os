"""Paired SQLite aggregation microbenchmark: reservation scan vs TTL buckets.

Run:
    python benchmarks/benchmark_sqlite_admission_aggregation.py

This isolates accounting reads. It is not a reserve-path, contention, WAL,
crash-recovery, or production-capacity benchmark.
"""
from __future__ import annotations

import argparse
import json
import platform
import sqlite3
import statistics
import tempfile
import time
from pathlib import Path


def _percentile(values: list[float], fraction: float) -> float:
    ordered = sorted(values)
    index = max(0, min(len(ordered) - 1, int((len(ordered) * fraction + 0.999999)) - 1))
    return ordered[index]


def _measure(
    connection: sqlite3.Connection, query: str, repeats: int
) -> tuple[dict[str, int], list[float]]:
    samples: list[float] = []
    totals: dict[str, int] = {}
    for iteration in range(repeats + 1):
        started = time.perf_counter()
        totals = {"snapshots": 0, "rows": 0, "id_bytes": 0}
        for row in connection.execute(query):
            totals["snapshots"] += row[0] if len(row) == 4 else 0
            if len(row) == 4:
                totals["rows"] += row[1]
                totals["id_bytes"] += row[2]
            else:
                totals["snapshots"] += 1
                totals["rows"] += row[0]
                totals["id_bytes"] += row[1]
        elapsed_ms = (time.perf_counter() - started) * 1000
        if iteration:
            samples.append(elapsed_ms)
    return totals, samples


def run_case(reservations: int, bucket_count: int, repeats: int) -> dict[str, object]:
    """Compare exact totals and read latency for bounded benchmark inputs."""
    if type(reservations) is not int or not 1 <= reservations <= 1_000_000:
        raise ValueError("reservations must be between 1 and 1000000")
    if type(bucket_count) is not int or not 1 <= bucket_count <= 900:
        raise ValueError("bucket_count must be between 1 and 900")
    if type(repeats) is not int or not 1 <= repeats <= 100:
        raise ValueError("repeats must be between 1 and 100")
    now = 1_000_000
    with tempfile.TemporaryDirectory(
        prefix="sqlite-admission-aggregation-"
    ) as directory:
        database = Path(directory) / "aggregation.sqlite3"
        connection = sqlite3.connect(database)
        connection.execute("PRAGMA temp_store=MEMORY")
        connection.execute(
            """CREATE TABLE reservations (
                rows INTEGER NOT NULL, id_bytes INTEGER NOT NULL,
                expires_at INTEGER NOT NULL
            )"""
        )
        connection.execute(
            """CREATE TABLE buckets (
                snapshots INTEGER NOT NULL, rows INTEGER NOT NULL,
                id_bytes INTEGER NOT NULL, expires_at INTEGER NOT NULL
            )"""
        )
        per_bucket = [[0, 0, 0] for _ in range(bucket_count)]
        batch = []
        for index in range(reservations):
            rows = 1 + index % 17
            id_bytes = 8 + index % 97
            bucket = index % bucket_count
            per_bucket[bucket][0] += 1
            per_bucket[bucket][1] += rows
            per_bucket[bucket][2] += id_bytes
            batch.append((rows, id_bytes, now + 1 + bucket))
            if len(batch) >= 10_000:
                connection.executemany(
                    "INSERT INTO reservations VALUES (?, ?, ?)", batch
                )
                batch.clear()
        if batch:
            connection.executemany("INSERT INTO reservations VALUES (?, ?, ?)", batch)
        connection.executemany(
            "INSERT INTO buckets VALUES (?, ?, ?, ?)",
            [
                (snapshots, rows, id_bytes, now + 1 + index)
                for index, (snapshots, rows, id_bytes) in enumerate(per_bucket)
            ],
        )
        connection.commit()

        scan_totals, scan_samples = _measure(
            connection,
            "SELECT rows, id_bytes, expires_at FROM reservations WHERE expires_at > 0",
            repeats,
        )
        bucket_totals, bucket_samples = _measure(
            connection,
            """SELECT snapshots, rows, id_bytes, expires_at
            FROM buckets WHERE expires_at > 0""",
            repeats,
        )
        connection.close()
        exact = scan_totals == bucket_totals
        return {
            "reservations": reservations,
            "configured_expiry_buckets": bucket_count,
            # Empty configured buckets are storage capacity, not populated
            # expiry groups; report both to avoid overstating cardinality.
            "distinct_expiry_buckets": min(reservations, bucket_count),
            "totals_match_exactly": exact,
            "totals": scan_totals,
            "reservation_scan_ms": {
                "median": round(statistics.median(scan_samples), 4),
                "p95": round(_percentile(scan_samples, 0.95), 4),
            },
            "bucket_scan_ms": {
                "median": round(statistics.median(bucket_samples), 4),
                "p95": round(_percentile(bucket_samples, 0.95), 4),
            },
            "speedup_median": (
                round(
                    statistics.median(scan_samples)
                    / statistics.median(bucket_samples),
                    3,
                )
                if statistics.median(bucket_samples) else None
            ),
        }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--reservations", nargs="+", type=int,
        default=[1_000, 10_000, 100_000],
    )
    parser.add_argument("--buckets", nargs="+", type=int, default=[1, 10, 100, 900])
    parser.add_argument("--repeats", type=int, default=9)
    args = parser.parse_args()
    if not args.reservations or any(
        value < 1 or value > 1_000_000 for value in args.reservations
    ):
        parser.error("--reservations values must be between 1 and 1000000")
    if not args.buckets or any(value < 1 or value > 900 for value in args.buckets):
        parser.error("--buckets values must be between 1 and 900")
    if args.repeats < 1 or args.repeats > 100:
        parser.error("--repeats must be between 1 and 100")
    cases = [
        run_case(reservations, buckets, args.repeats)
        for reservations in args.reservations
        for buckets in args.buckets
    ]
    print(json.dumps({
        "environment": {
            "python": platform.python_version(),
            "platform": platform.platform(),
            "sqlite": sqlite3.sqlite_version,
        },
        "method": "in-process SQLite read-only aggregate scan; warm-up discarded",
        "limitations": [
            "isolates aggregation only; excludes BEGIN IMMEDIATE and writes",
            "synthetic uniform expiry distribution; no principal-scope skew",
            "does not measure write amplification, contention, WAL, or crash recovery",
            "results are local measurements, not production capacity claims",
        ],
        "cases": cases,
        "all_totals_exact": all(case["totals_match_exactly"] for case in cases),
    }, indent=2))
    if not all(case["totals_match_exactly"] for case in cases):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
