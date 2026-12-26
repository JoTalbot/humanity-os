"""Concurrent-writer benchmark for the SQLite snapshot admission prototypes.

Each worker owns a store instance and therefore opens independent SQLite
connections per operation. The benchmark measures lock contention as well as
end-to-end reserve latency; it is synthetic and same-host only.
"""
from __future__ import annotations

import argparse
import json
import platform
import sqlite3
import statistics
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier

from benchmarks.prototype_sqlite_expiry_bucket_admission import (
    BucketLimits,
    SQLiteExpiryBucketAdmission,
)
from benchmarks.prototype_sqlite_snapshot_admission import (
    QuotaLimits,
    SQLiteSnapshotAdmission,
)

_ROWS = 1
_ID_BYTES = 16
_NOW = 1_000_000


def _percentile(values: list[float], fraction: float) -> float:
    ordered = sorted(values)
    if not ordered:
        return 0.0
    index = max(0, min(len(ordered) - 1, int(len(ordered) * fraction + 0.999999) - 1))
    return ordered[index]


def _limits(capacity: int) -> tuple[QuotaLimits, BucketLimits]:
    values = {
        "global_snapshots": capacity,
        "principal_snapshots": capacity,
        "global_rows": capacity * _ROWS,
        "principal_rows": capacity * _ROWS,
        "global_id_bytes": capacity * _ID_BYTES,
        "principal_id_bytes": capacity * _ID_BYTES,
    }
    return QuotaLimits(**values), BucketLimits(**values)


def _run_workers(
    stores: list[object], *, operations: int, timeout: float
) -> dict[str, object]:
    barrier = Barrier(len(stores))

    def worker(worker_id: int, store: object) -> list[tuple[float, str]]:
        samples = []
        barrier.wait()
        for index in range(operations):
            started = time.perf_counter()
            try:
                store.reserve(
                    f"principal-{worker_id % 4}",
                    rows=_ROWS,
                    id_bytes=_ID_BYTES,
                    now=_NOW,
                    expires_at=_NOW + 600,
                )
                outcome = "ok"
            except sqlite3.OperationalError as exc:
                message = str(exc).lower()
                if "locked" in message or "busy" in message:
                    outcome = "busy"
                else:
                    outcome = "error"
            except Exception:
                outcome = "error"
            samples.append(((time.perf_counter() - started) * 1000, outcome))
        return samples

    with ThreadPoolExecutor(max_workers=len(stores)) as executor:
        batches = list(
            executor.map(
                lambda item: worker(item[0], item[1]), enumerate(stores)
            )
        )

    flattened = [sample for batch in batches for sample in batch]
    latencies = [sample[0] for sample in flattened]
    outcomes = [sample[1] for sample in flattened]
    return {
        "workers": len(stores),
        "operations_per_worker": operations,
        "attempts": len(flattened),
        "successful": outcomes.count("ok"),
        "sqlite_busy": outcomes.count("busy"),
        "other_errors": outcomes.count("error"),
        "latency_ms": {
            "p50": round(statistics.median(latencies), 4) if latencies else 0,
            "p95": round(_percentile(latencies, 0.95), 4),
            "p99": round(_percentile(latencies, 0.99), 4),
            "max": round(max(latencies), 4) if latencies else 0,
        },
        "timeout_seconds": timeout,
    }


def _run_design(
    database: Path,
    *,
    design: str,
    workers: int,
    operations: int,
    timeout: float,
) -> dict[str, object]:
    capacity = workers * operations + 1
    scan_limits, bucket_limits = _limits(capacity)
    if design == "reservation_scan":
        stores = [
            SQLiteSnapshotAdmission(database, scan_limits, timeout=timeout)
            for _ in range(workers)
        ]
    else:
        stores = [
            SQLiteExpiryBucketAdmission(database, bucket_limits, timeout=timeout)
            for _ in range(workers)
        ]
    result = _run_workers(stores, operations=operations, timeout=timeout)
    observer = stores[0]
    usage = observer.usage(now=_NOW)
    expected = {
        "snapshots": result["successful"],
        "rows": result["successful"] * _ROWS,
        "id_bytes": result["successful"] * _ID_BYTES,
    }
    result["accounting_exact"] = usage == expected
    result["usage"] = usage
    if design == "ttl_bucket":
        audit = observer.audit_consistency()
        result["audit_exact"] = audit["reservations"] == result["successful"]
        result["audit"] = audit

