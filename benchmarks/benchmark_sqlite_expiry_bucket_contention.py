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
        result["audit_exact"] = observer.audit_consistency() == {
            "reservations": result["successful"],
            "buckets": len({
                ("g", _NOW + 600),
                *(
                    ("p:principal-" + str(index % 4), _NOW + 600)
                    for index in range(workers * operations)
                    if index < result["successful"]
                ),
            }),
        }
    return result


def run_case(
    *, workers: int = 4, operations: int = 25, timeout: float = 0.02
) -> dict[str, object]:
    if type(workers) is not int or not 2 <= workers <= 32:
        raise ValueError("workers must be between 2 and 32")
    if type(operations) is not int or not 1 <= operations <= 500:
        raise ValueError("operations must be between 1 and 500")
    if type(timeout) not in (int, float) or not 0.001 <= timeout <= 5:
        raise ValueError("timeout must be between 0.001 and 5 seconds")

    with tempfile.TemporaryDirectory(prefix="sqlite-admission-contention-") as directory:
        root = Path(directory)
        scan = _run_design(
            root / "scan.sqlite3", design="reservation_scan", workers=workers,
            operations=operations, timeout=float(timeout),
        )
        bucket = _run_design(
            root / "bucket.sqlite3", design="ttl_bucket", workers=workers,
            operations=operations, timeout=float(timeout),
        )
    return {
        "workers": workers,
        "operations_per_worker": operations,
        "reservation_scan": scan,
        "ttl_bucket": bucket,
        "all_accounting_exact": (
            scan["accounting_exact"] and bucket["accounting_exact"]
            and scan["other_errors"] == 0 and bucket["other_errors"] == 0
            and bucket.get("audit_exact", False)
        ),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--operations", type=int, default=25)
    parser.add_argument("--timeout", type=float, default=0.02)
    args = parser.parse_args()
    try:
        result = run_case(
            workers=args.workers, operations=args.operations, timeout=args.timeout
        )
    except ValueError as exc:
        parser.error(str(exc))
    result["environment"] = {
        "python": platform.python_version(),
        "platform": platform.platform(),
        "sqlite": sqlite3.sqlite_version,
    }
    result["method"] = (
        "same-host concurrent threads; independent SQLite connections; "
        "simultaneous worker start; reserve-only workload"
    )
    result["limitations"] = [
        "synthetic thread contention, not a multi-host or production workload",
        "no held-reader WAL checkpoint or crash-recovery experiment",
        "no release workload; only successful reservations are accounted",
        "results depend on filesystem, scheduler, SQLite build, and timeout",
    ]
    print(json.dumps(result, indent=2))
    if not result["all_accounting_exact"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
