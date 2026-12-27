"""Compare strict-generation and integrity-epoch admission under identical load.

Research-only SQLite experiment. It measures Python-observed wall latency and
SQLite lock failures; it is not a production benchmark or security proof.
"""
from __future__ import annotations

import argparse
import json
import pathlib
import sqlite3
import statistics
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import closing
from typing import Any

from benchmarks.prototype_admission_audit_write_amplification import (
    AuditUnavailable as StrictAuditUnavailable,
)
from benchmarks.prototype_admission_audit_write_amplification import admit as strict_admit
from benchmarks.prototype_admission_audit_write_amplification import full_audit
from benchmarks.prototype_admission_audit_write_amplification import initialize as initialize_strict
from benchmarks.prototype_integrity_epoch_admission import AuditUnavailable as EpochAuditUnavailable
from benchmarks.prototype_integrity_epoch_admission import admit as epoch_admit
from benchmarks.prototype_integrity_epoch_admission import admit_verified as verified_admit
from benchmarks.prototype_integrity_epoch_admission import audit as epoch_audit
from benchmarks.prototype_integrity_epoch_admission import initialize as initialize_epoch


def _percentile(values: list[float], percentile: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, int((len(ordered) - 1) * percentile + 0.999999)))
    return round(ordered[index], 3)


def _busy(error: BaseException) -> bool:
    return isinstance(error, sqlite3.OperationalError) and (
        "locked" in str(error).lower() or "busy" in str(error).lower()
    )


def _run_mode(mode: str, path: pathlib.Path, *, requests: int, workers: int,
              max_retries: int) -> dict[str, Any]:
    if mode == "strict":
        initialize_strict(path)

        def audit_call(stamp: int) -> None:
            full_audit(path, now=stamp)

        def reserve(stamp: int) -> None:
            strict_admit(path, amount=1, now=stamp, max_age_seconds=3600)
    else:
        initialize_epoch(path)
        with closing(sqlite3.connect(str(path))) as db:
            db.execute("PRAGMA journal_mode = WAL")

        def audit_call(stamp: int) -> None:
            epoch_audit(path, now=stamp)

        def reserve(stamp: int) -> None:
            admission = verified_admit if mode == "verified" else epoch_admit
            admission(path, amount=1, now=stamp, max_age_seconds=3600,
                      limit=requests + 1)

    latencies: list[float] = []
    failures: list[str] = []
    retries = 0
    generation_reaudit_retries = 0
    busy_retries = 0
    busy_failures = 0
    audit_count = 0
    audit_seconds = 0.0
    lock = threading.Lock()

    def measured_audit(stamp: int) -> None:
        nonlocal audit_count, audit_seconds
        begin_audit = time.perf_counter()
        try:
            audit_call(stamp)
        finally:
            elapsed_audit = time.perf_counter() - begin_audit
            with lock:
                audit_count += 1
                audit_seconds += elapsed_audit

    # Include the epoch mode's mandatory initial full audit in total runtime,
    # just as strict mode includes its per-attempt audits.
    started = time.perf_counter()
    if mode in ("epoch", "verified"):
        measured_audit(100)

    def task(index: int) -> None:
        nonlocal retries, generation_reaudit_retries, busy_retries, busy_failures
        stamp = 101 + index
        begin = time.perf_counter()
        for attempt in range(max_retries + 1):
            try:
                if mode == "strict":
                    measured_audit(stamp)
                reserve(stamp)
                elapsed = (time.perf_counter() - begin) * 1000
                with lock:
                    latencies.append(elapsed)
                return
            except (StrictAuditUnavailable, EpochAuditUnavailable) as error:
                if mode != "strict" or str(error) != "audit_generation_changed":
                    with lock:
                        failures.append(type(error).__name__ + ":" + str(error))
                    return
                if attempt < max_retries:
                    with lock:
                        retries += 1
                        generation_reaudit_retries += 1
                    continue
                with lock:
                    failures.append(type(error).__name__ + ":" + str(error))
                return
            except (sqlite3.OperationalError, sqlite3.IntegrityError, ValueError) as error:
                if _busy(error):
                    if attempt < max_retries:
                        with lock:
                            retries += 1
                            busy_retries += 1
                        continue
                    with lock:
                        busy_failures += 1
                        failures.append(type(error).__name__ + ":" + str(error))
                    return
                with lock:
                    failures.append(type(error).__name__ + ":" + str(error))
                return
        with lock:
            failures.append("retry_exhausted")

    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(task, i) for i in range(requests)]
        for future in as_completed(futures):
            future.result()
    duration = time.perf_counter() - started

    if mode == "strict":
        with closing(sqlite3.connect(str(path))) as db:
            admitted = int(db.execute("SELECT COUNT(*) FROM reservation").fetchone()[0])
            wal_path = pathlib.Path(str(path) + "-wal")
    else:
        with closing(sqlite3.connect(str(path))) as db:
            admitted = int(db.execute("SELECT COUNT(*) FROM reservations").fetchone()[0])
            wal_path = pathlib.Path(str(path) + "-wal")
    return {
        "mode": mode,
        "requested": requests,
        "admitted": admitted,
        "failures": len(failures),
        "failure_samples": failures[:5],
        "workers": workers,
        "duration_seconds": round(duration, 4),
        "throughput_admissions_per_second": round(admitted / duration, 2) if duration else 0.0,
        "admission_latency_ms": {
            "p50": _percentile(latencies, 0.50),
            "p95": _percentile(latencies, 0.95),
            "p99": _percentile(latencies, 0.99),
        },
        "mean_latency_ms": round(statistics.fmean(latencies), 3) if latencies else 0.0,
        "retry_count": retries,
        "generation_reaudit_retry_count": generation_reaudit_retries,
        "sqlite_busy_retry_count": busy_retries,
        "sqlite_busy_failure_count": busy_failures,
        "full_audit_count": audit_count,
        "full_audit_duration_ms_total": round(audit_seconds * 1000, 3),
        "residual_wal_bytes_after_connections_close": (
            wal_path.stat().st_size if wal_path.exists() else 0
        ),
    }


def run_comparison(*, requests: int = 40, workers: int = 4,
                   max_retries: int = 100) -> dict[str, Any]:
    if type(requests) is not int or not 1 <= requests <= 1000:
        raise ValueError("requests must be between 1 and 1000")
    if type(workers) is not int or not 1 <= workers <= 32:
        raise ValueError("workers must be between 1 and 32")
    if type(max_retries) is not int or not 0 <= max_retries <= 1000:
        raise ValueError("max_retries must be between 0 and 1000")
    with tempfile.TemporaryDirectory(prefix="admission-audit-compare-") as directory:
        root = pathlib.Path(directory)
        strict = _run_mode("strict", root / "strict.sqlite", requests=requests,
                           workers=workers, max_retries=max_retries)
        epoch = _run_mode("epoch", root / "epoch.sqlite", requests=requests,
                          workers=workers, max_retries=max_retries)
        verified = _run_mode("verified", root / "verified.sqlite", requests=requests,
                             workers=workers, max_retries=max_retries)
    return {
        "classification": "synthetic_research_only_not_production_evidence",
        "workload": {"requests": requests, "workers": workers, "amount_per_request": 1},
        "results": [strict, epoch, verified],
        "interpretation": (
            "Compare correctness and failure counts before throughput. Strict mode "
            "performs a full audit before each attempt; epoch mode audits once and "
            "trusts the derived aggregate; verified mode recomputes source usage "
            "inside each admission transaction and therefore performs O(n) reads. "
            "All modes are synthetic and none models an independent trust anchor "
            "or production storage topology."
        ),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--requests", type=int, default=40)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--max-retries", type=int, default=100)
    args = parser.parse_args()
    try:
        print(json.dumps(run_comparison(requests=args.requests, workers=args.workers,
                                        max_retries=args.max_retries), indent=2))
    except (OSError, sqlite3.Error, ValueError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
