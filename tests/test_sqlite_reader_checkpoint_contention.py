"""Focused tests for the long-reader/checkpoint contention experiment."""
from __future__ import annotations

import sqlite3

import pytest

import benchmarks.benchmark_sqlite_reader_checkpoint_contention as benchmark


def test_reader_checkpoint_matrix_preserves_accounting() -> None:
    result = benchmark.run_case(workers=2, operations=2, timeout=0.02)

    assert result["benchmark_passed"] is True
    assert len(result["results"]) == 4
    for item in result["results"]:
        assert item["cleanup_errors"] == 0
        assert item["outcomes"]["errors"] == 0
        assert item["outcomes"]["attempts"] == (
            item["outcomes"]["reserved"]
            + item["outcomes"]["reserve_busy"]
            + item["outcomes"]["reserve_errors"]
        )
        assert item["outcomes"]["reserved"] == (
            item["outcomes"]["released"]
            + item["outcomes"]["release_busy"]
            + item["outcomes"]["release_errors"]
        )
        assert item["outcomes"]["errors"] == 0
        assert item["accounting_empty_after_cleanup"] is True
        assert item["reserve_latency_ms"]["p50"] >= 0
        assert item["release_latency_ms"]["p99"] >= 0
    wal = [item for item in result["results"] if item["journal_mode"] == "WAL"]
    assert all(item["checkpoint_while_reader_open"] is not None for item in wal)
    assert all(item["checkpoint_after_reader_close"] is not None for item in wal)


@pytest.mark.parametrize(
    ("workers", "operations", "timeout"),
    [
        (0, 1, 0.1),
        (17, 1, 0.1),
        (1, 0, 0.1),
        (1, 101, 0.1),
        (1, 1, 0),
        (1, 1, 5.1),
        (1, 1, 10**1000),
        (True, 1, 0.1),
        (1, True, 0.1),
        (1, 1, True),
    ],
)
def test_reader_checkpoint_benchmark_rejects_invalid_bounds(
    workers: int, operations: int, timeout: float
) -> None:
    with pytest.raises(ValueError):
        benchmark.run_case(workers=workers, operations=operations, timeout=timeout)


@pytest.mark.parametrize(
    ("error_code", "expected"),
    [
        (sqlite3.SQLITE_BUSY, True),
        (sqlite3.SQLITE_BUSY | (2 << 8), True),
        (sqlite3.SQLITE_LOCKED, False),
        (None, False),
    ],
)
def test_reader_checkpoint_busy_classification(
    error_code: int | None, expected: bool
) -> None:
    error = sqlite3.OperationalError("database is locked")
    if error_code is not None:
        error.sqlite_errorcode = error_code
    assert benchmark._is_busy(error) is expected


def test_percentile_empty_and_singleton() -> None:
    assert benchmark._percentile([], 0.95) == 0.0
    assert benchmark._percentile([4.0], 0.95) == 4.0
