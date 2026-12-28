"""Measure SQLite journal-mode behavior with a deliberately long reader.

Synthetic, same-host experiment. Each writer uses an independent prototype
store/connection; one pinned read transaction remains open during the workload.
No production capacity or multi-host claim is implied.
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

_NOW = 2_000_000
_ROWS = 1
_ID_BYTES = 16


def _percentile(values: list[float], fraction: float) -> float:
    ordered = sorted(values)
    if not ordered:
        return 0.0
    index = max(0, min(len(ordered) - 1, int(len(ordered) * fraction + 0.999999) - 1))
    return ordered[index]


def _is_busy(error: sqlite3.OperationalError) -> bool:
    code = getattr(error, "sqlite_errorcode", None)
    return type(code) is int and code & 0xFF == sqlite3.SQLITE_BUSY


def _latency_summary(values: list[float]) -> dict[str, float]:
    return {
        "p50": round(statistics.median(values), 4) if values else 0.0,
        "p95": round(_percentile(values, 0.95), 4),
        "p99": round(_percentile(values, 0.99), 4),
        "max": round(max(values), 4) if values else 0.0,
    }


def _make_stores(database: Path, design: str, workers: int, timeout: float) -> list[object]:
    capacity = workers * 100 + 1
    values = {
        "global_snapshots": capacity,
        "principal_snapshots": capacity,
        "global_rows": capacity * _ROWS,
        "principal_rows": capacity * _ROWS,
        "global_id_bytes": capacity * _ID_BYTES,
        "principal_id_bytes": capacity * _ID_BYTES,
    }
    if design == "reservation_scan":
        return [
            SQLiteSnapshotAdmission(database, QuotaLimits(**values), timeout=timeout)
            for _ in range(workers)
        ]
    if design == "ttl_bucket":
        return [
            SQLiteExpiryBucketAdmission(database, BucketLimits(**values), timeout=timeout)
            for _ in range(workers)
        ]
    raise ValueError("invalid_design")


def _checkpoint(database: Path) -> dict[str, int]:
    with sqlite3.connect(database, timeout=1.0) as connection:
        busy, log_frames, checkpointed_frames = connection.execute(
            "PRAGMA wal_checkpoint(PASSIVE)"
        ).fetchone()
    return {
        "busy": int(busy),
        "log_frames": int(log_frames),
        "checkpointed_frames": int(checkpointed_frames),
    }


def _run_design(
    database: Path, *, journal_mode: str, design: str,
    workers: int, operations: int, timeout: float,
) -> dict[str, object]:
    with sqlite3.connect(database, timeout=timeout) as connection:
        actual_mode = connection.execute(f"PRAGMA journal_mode={journal_mode}").fetchone()[0]
    if actual_mode.lower() != journal_mode.lower():
        raise RuntimeError(f"journal_mode_unavailable:{actual_mode}")

    stores = _make_stores(database, design, workers, timeout)
    reader = sqlite3.connect(database, timeout=timeout)
    reader.execute("BEGIN")
    # Establish a read snapshot before writers start; keep this transaction open
    # until all workers finish, so checkpoint/rollback-journal behavior is real.
    reader.execute("SELECT COUNT(*) FROM sqlite_master").fetchone()

    barrier = Barrier(workers)
    outstanding: list[str] = []

    def worker(worker_id: int, store: object) -> dict[str, object]:
        reserve_ms: list[float] = []
        release_ms: list[float] = []
        outcomes = {"reserved": 0, "released": 0, "reserve_busy": 0, "release_busy": 0, "reserve_errors": 0, "release_errors": 0}
        barrier.wait()
        for operation in range(operations):
            started = time.perf_counter()
            try:
                reservation = store.reserve(
                    f"reader-probe-{worker_id % 4}",
                    rows=_ROWS,
                    id_bytes=_ID_BYTES,
                    now=_NOW,
                    expires_at=_NOW + 600,
                )
                reserve_ms.append((time.perf_counter() - started) * 1000)
                outcomes["reserved"] += 1
            except sqlite3.OperationalError as exc:
                outcomes["reserve_busy" if _is_busy(exc) else "reserve_errors"] += 1
                continue
            except Exception:  # noqa: BLE001 - count every reserve failure
                outcomes["reserve_errors"] += 1
                continue

            started = time.perf_counter()
            try:
                if store.release(reservation.token):
                    release_ms.append((time.perf_counter() - started) * 1000)
                    outcomes["released"] += 1
                else:
                    outcomes["release_errors"] += 1
            except sqlite3.OperationalError as exc:
                outstanding.append(reservation.token)
                outcomes["release_busy" if _is_busy(exc) else "release_errors"] += 1
            except Exception:  # noqa: BLE001 - count every release failure
                outstanding.append(reservation.token)
                outcomes["release_errors"] += 1
        return {
            "reserve_ms": reserve_ms,
            "release_ms": release_ms,
            "outcomes": outcomes,
        }

    with ThreadPoolExecutor(max_workers=workers) as executor:
        worker_results = list(
            executor.map(lambda item: worker(item[0], item[1]), enumerate(stores))
        )

    reserve_samples = [v for result in worker_results for v in result["reserve_ms"]]
    release_samples = [v for result in worker_results for v in result["release_ms"]]
    totals = {
        key: sum(result["outcomes"][key] for result in worker_results)
        for key in ("reserved", "released", "reserve_busy", "release_busy", "reserve_errors", "release_errors")
    }
    wal_bytes = Path(str(database) + "-wal").stat().st_size if journal_mode == "WAL" and Path(str(database) + "-wal").exists() else 0
    checkpoint_during_reader = _checkpoint(database) if journal_mode == "WAL" else None

    reader.rollback()
    reader.close()

    cleanup_errors = 0
    for token in outstanding:
        try:
            stores[0].release(token)
        except Exception:  # noqa: BLE001 - cleanup must isolate failures
            cleanup_errors += 1
    usage = stores[0].usage(now=_NOW)
    audit = stores[0].audit_consistency() if design == "ttl_bucket" else None
    if journal_mode == "WAL":
        with sqlite3.connect(database, timeout=timeout) as connection:
            final_checkpoint = connection.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
        final_checkpoint_result = {
            "busy": int(final_checkpoint[0]),
            "log_frames": int(final_checkpoint[1]),
            "checkpointed_frames": int(final_checkpoint[2]),
        }
    else:
        final_checkpoint_result = None

    return {
        "journal_mode": actual_mode.upper(),
        "design": design,
        "workers": workers,
        "operations_per_worker": operations,
        "attempts": workers * operations,
        "outcomes": totals,
        "reserve_latency_ms": _latency_summary(reserve_samples),
        "release_latency_ms": _latency_summary(release_samples),
        "wal_bytes_while_reader_open": wal_bytes,
        "checkpoint_while_reader_open": checkpoint_during_reader,
        "checkpoint_after_reader_close": final_checkpoint_result,
        "cleanup_errors": cleanup_errors,
        "final_usage": usage,
        "bucket_audit": audit,
        "accounting_empty_after_cleanup": usage == {"snapshots": 0, "rows": 0, "id_bytes": 0},
    }


def run_case(*, workers: int = 4, operations: int = 10, timeout: float = 0.05) -> dict[str, object]:
    if type(workers) is not int or not 1 <= workers <= 16:
        raise ValueError("workers must be between 1 and 16")
    if type(operations) is not int or not 1 <= operations <= 100:
        raise ValueError("operations must be between 1 and 100")
    if type(timeout) not in (int, float) or type(timeout) is bool:
        raise ValueError("timeout must be finite and between 0.001 and 5 seconds")
    try:
        normalized_timeout = float(timeout)
    except (OverflowError, ValueError):
        raise ValueError("timeout must be finite and between 0.001 and 5 seconds") from None
    if not 0.001 <= normalized_timeout <= 5:
        raise ValueError("timeout must be finite and between 0.001 and 5 seconds")

    results = []
    with tempfile.TemporaryDirectory(prefix="sqlite-reader-checkpoint-") as directory:
        root = Path(directory)
        for mode in ("DELETE", "WAL"):
            for design in ("reservation_scan", "ttl_bucket"):
                path = root / f"{mode.lower()}-{design}.sqlite3"
                results.append(
                    _run_design(
                        path, journal_mode=mode, design=design,
                        workers=workers, operations=operations,
                        timeout=normalized_timeout,
                    )
                )
    for item in results:
        item["outcomes"]["attempts"] = item["attempts"]
        item["outcomes"]["errors"] = item["outcomes"]["reserve_errors"] + item["outcomes"]["release_errors"]
    passed = all(
        item["accounting_empty_after_cleanup"]
        and item["cleanup_errors"] == 0
        and item["outcomes"]["errors"] == 0
        and item["outcomes"]["attempts"] == (
            item["outcomes"]["reserved"] + item["outcomes"]["reserve_busy"] + item["outcomes"]["reserve_errors"]
        )
        and item["outcomes"]["reserved"] == (
            item["outcomes"]["released"] + item["outcomes"]["release_busy"] + item["outcomes"]["release_errors"]
        )
        for item in results
    )
    return {
        "environment": {
            "python": platform.python_version(),
            "platform": platform.platform(),
            "sqlite": sqlite3.sqlite_version,
        },
        "method": "paired journal-mode x admission-design test with a pinned read transaction and independent writer connections",
        "limitations": [
            "same-host synthetic thread workload; not multi-process or multi-host evidence",
            "one long reader is held for the entire short writer batch; not a checkpoint-starvation duration study",
            "small configurable workload; no production sizing or throughput claim",
        ],
        "results": results,
        "benchmark_passed": passed,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--operations", type=int, default=10)
    parser.add_argument("--timeout", type=float, default=0.05)
    args = parser.parse_args()
    result = run_case(workers=args.workers, operations=args.operations, timeout=args.timeout)
    print(json.dumps(result, indent=2, sort_keys=True))
    if not result["benchmark_passed"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
