"""Paired end-to-end reserve benchmark for SQLite admission prototypes.

This compares the reservation-row scan with TTL-bucket accounting using
independently seeded file-backed databases. It measures the full reserve call,
including connection setup, BEGIN IMMEDIATE, accounting, and insertion.

Run:
    python benchmarks/benchmark_sqlite_expiry_bucket_admission.py

This is a same-host synthetic benchmark, not a production capacity claim.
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

from benchmarks.prototype_sqlite_expiry_bucket_admission import (
    BucketLimits,
    SQLiteExpiryBucketAdmission,
)
from benchmarks.prototype_sqlite_snapshot_admission import (
    QuotaLimits,
    SQLiteSnapshotAdmission,
)

_ROWS_PER_RESERVATION = 1
_ID_BYTES_PER_RESERVATION = 16
_PRINCIPAL = "benchmark-principal"


def _percentile(values: list[float], fraction: float) -> float:
    ordered = sorted(values)
    if not ordered:
        return 0.0
    index = max(0, min(len(ordered) - 1, int(len(ordered) * fraction + 0.999999) - 1))
    return ordered[index]


def _limits(reservations: int, repeats: int) -> tuple[QuotaLimits, BucketLimits]:
    maximum = reservations + repeats + 1
    values = {
        "global_snapshots": maximum,
        "principal_snapshots": maximum,
        "global_rows": maximum * _ROWS_PER_RESERVATION,
        "principal_rows": maximum * _ROWS_PER_RESERVATION,
        "global_id_bytes": maximum * _ID_BYTES_PER_RESERVATION,
        "principal_id_bytes": maximum * _ID_BYTES_PER_RESERVATION,
    }
    return QuotaLimits(**values), BucketLimits(**values)


def _seed_scan_database(database: Path, reservations: int, now: int) -> None:
    with sqlite3.connect(database) as connection:
        connection.executemany(
            """
            INSERT INTO snapshot_admission_reservations
                (token, principal_id, rows, id_bytes, expires_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                (f"seed-{index}", _PRINCIPAL, _ROWS_PER_RESERVATION,
                 _ID_BYTES_PER_RESERVATION, now + 600)
                for index in range(reservations)
            ),
        )


def _seed_bucket_database(database: Path, reservations: int, now: int) -> None:
    with sqlite3.connect(database) as connection:
        connection.executemany(
            """
            INSERT INTO snapshot_bucket_reservations
                (token, principal_id, rows, id_bytes, expires_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                (f"seed-{index}", _PRINCIPAL, _ROWS_PER_RESERVATION,
                 _ID_BYTES_PER_RESERVATION, now + 600)
                for index in range(reservations)
            ),
        )
        bucket_rows = [
            ("g", now + 600, reservations, reservations,
             reservations * _ID_BYTES_PER_RESERVATION),
            ("p:" + _PRINCIPAL, now + 600, reservations, reservations,
             reservations * _ID_BYTES_PER_RESERVATION),
        ]
        # The admission prototype verifies the primary ledger against an
        # independently maintained guard ledger on every bounded read. Seed
        # both copies so the benchmark starts from a valid, equivalent state.
        for table in (
            "snapshot_quota_buckets",
            "snapshot_quota_bucket_guards",
        ):
            connection.executemany(
                f"""
                INSERT INTO {table}
                    (scope, expires_at, snapshots, rows, id_bytes)
                VALUES (?, ?, ?, ?, ?)
                """,
                bucket_rows,
            )
        connection.execute(
            "INSERT INTO snapshot_bucket_clock (singleton, last_now) VALUES (1, ?)",
            (now,),
        )


def _measure_reserve(store: object, now: int, repeats: int) -> list[float]:
    samples = []
    for index in range(repeats):
        started = time.perf_counter()
        store.reserve(
            _PRINCIPAL,
            rows=_ROWS_PER_RESERVATION,
            id_bytes=_ID_BYTES_PER_RESERVATION,
            now=now,
            expires_at=now + 600,
        )
        samples.append((time.perf_counter() - started) * 1000)
    return samples


def run_case(reservations: int, repeats: int) -> dict[str, object]:
    if type(reservations) is not int or not 1 <= reservations <= 1_000_000:
        raise ValueError("reservations must be between 1 and 1000000")
    if type(repeats) is not int or not 1 <= repeats <= 100:
        raise ValueError("repeats must be between 1 and 100")
    now = 1_000_000
    scan_limits, bucket_limits = _limits(reservations, repeats)
    with tempfile.TemporaryDirectory(prefix="sqlite-admission-paired-") as directory:
        root = Path(directory)
        scan_path = root / "scan.sqlite3"
        bucket_path = root / "bucket.sqlite3"
        scan_store = SQLiteSnapshotAdmission(scan_path, scan_limits)
        bucket_store = SQLiteExpiryBucketAdmission(bucket_path, bucket_limits)
        _seed_scan_database(scan_path, reservations, now)
        _seed_bucket_database(bucket_path, reservations, now)
        # Fail before timing if the preseeded source and both aggregate copies
        # are not an exact representation of the same active reservations.
        bucket_store.audit_consistency()

        scan_samples = _measure_reserve(scan_store, now, repeats)
        bucket_samples = _measure_reserve(bucket_store, now, repeats)
        expected = {
            "snapshots": reservations + repeats,
            "rows": (reservations + repeats) * _ROWS_PER_RESERVATION,
            "id_bytes": (reservations + repeats) * _ID_BYTES_PER_RESERVATION,
        }
        scan_exact = scan_store.usage(now=now) == expected
        bucket_exact = bucket_store.usage(now=now) == expected
        scan_median = statistics.median(scan_samples)
        bucket_median = statistics.median(bucket_samples)
        return {
            "active_reservations": reservations,
            "measured_reserves": repeats,
            "exact_totals_match": scan_exact and bucket_exact,
            "expected_totals": expected,
            "reservation_scan_ms": {
                "p50": round(scan_median, 4),
                "p95": round(_percentile(scan_samples, 0.95), 4),
            },
            "ttl_bucket_ms": {
                "p50": round(bucket_median, 4),
                "p95": round(_percentile(bucket_samples, 0.95), 4),
            },
            "median_speedup": (
                round(scan_median / bucket_median, 3) if bucket_median else None
            ),
        }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--reservations", nargs="+", type=int, default=[1_000, 10_000, 100_000]
    )
    parser.add_argument("--repeats", type=int, default=9)
    args = parser.parse_args()
    if not args.reservations or any(
        value < 1 or value > 1_000_000 for value in args.reservations
    ):
        parser.error("--reservations values must be between 1 and 1000000")
    if not 1 <= args.repeats <= 100:
        parser.error("--repeats must be between 1 and 100")
    cases = [run_case(value, args.repeats) for value in args.reservations]
    exact = all(case["exact_totals_match"] for case in cases)
    print(json.dumps({
        "environment": {
            "python": platform.python_version(),
            "platform": platform.platform(),
            "sqlite": sqlite3.sqlite_version,
        },
        "method": (
            "paired file-backed full reserve() calls; preseeded equal ledgers; "
            "single process; no competing writers"
        ),
        "limitations": [
            "same-host synthetic benchmark; no production capacity claim",
            "no multi-process contention, lock-wait, or SQLITE_BUSY measurement",
            "no WAL growth, checkpoint, crash-recovery, or filesystem durability test",
            "database creation and initial seeding are excluded from timed samples",
            "one principal and one expiry second; results isolate active-ledger scaling",
        ],
        "cases": cases,
        "all_totals_exact": exact,
    }, indent=2))
    if not exact:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
