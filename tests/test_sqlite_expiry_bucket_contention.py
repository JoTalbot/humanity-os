"""Focused regressions for the concurrent SQLite admission benchmark."""
from __future__ import annotations

import sqlite3

import pytest

import benchmarks.benchmark_sqlite_expiry_bucket_contention as benchmark
from benchmarks.benchmark_sqlite_expiry_bucket_contention import run_case


def test_contention_benchmark_preserves_exact_accounting() -> None:
    result = run_case(workers=2, operations=3, timeout=1.0)

    assert result["all_accounting_exact"] is True
    assert result["benchmark_passed"] is True
    for design in ("reservation_scan", "ttl_bucket"):
        measured = result[design]
        assert measured["attempts"] == 6
        assert measured["successful"] + measured["sqlite_busy"] == 6
        assert measured["other_errors"] == 0
        assert measured["accounting_exact"] is True
        assert measured["latency_ms"]["p50"] >= 0
        assert measured["latency_ms"]["p95"] >= 0
        assert measured["latency_ms"]["p99"] >= 0


@pytest.mark.parametrize(
    ("workers", "operations", "timeout"),
    [
        (0, 1, 0.1),
        (33, 1, 0.1),
        (2, 0, 0.1),
        (2, 501, 0.1),
        (2, 1, 0),
        (2, 1, 5.1),
        (True, 1, 0.1),
        (2, True, 0.1),
        (2, 1, True),
    ],
)
def test_contention_benchmark_rejects_invalid_bounds(
    workers: int, operations: int, timeout: float
) -> None:
    with pytest.raises(ValueError):
        run_case(workers=workers, operations=operations, timeout=timeout)


@pytest.mark.parametrize(
    ("error_code", "expected"),
    [
        (sqlite3.SQLITE_BUSY, True),
        (sqlite3.SQLITE_BUSY | (2 << 8), True),
        (sqlite3.SQLITE_LOCKED, False),
        (None, False),
    ],
)
def test_contention_benchmark_classifies_busy_by_sqlite_code(
    error_code: int | None, expected: bool
) -> None:
    error = sqlite3.OperationalError("database is locked")
    if error_code is not None:
        error.sqlite_errorcode = error_code

    assert benchmark._is_sqlite_busy(error) is expected


def test_contention_benchmark_fails_on_unexpected_worker_errors(monkeypatch) -> None:
    def failed_design(*args, **kwargs):
        return {
            "attempts": 1,
            "successful": 0,
            "sqlite_busy": 0,
            "other_errors": 1,
            "accounting_exact": True,
            "audit_exact": True,
        }

    monkeypatch.setattr(benchmark, "_run_design", failed_design)
    result = benchmark.run_case(workers=1, operations=1, timeout=1.0)

    assert result["all_accounting_exact"] is True
    assert result["benchmark_passed"] is False
