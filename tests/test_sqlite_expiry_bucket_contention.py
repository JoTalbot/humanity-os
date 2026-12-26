"""Focused regressions for the concurrent SQLite admission benchmark."""
from __future__ import annotations

import pytest

from benchmarks.benchmark_sqlite_expiry_bucket_contention import run_case


def test_contention_benchmark_preserves_exact_accounting() -> None:
    result = run_case(workers=2, operations=3, timeout=1.0)

    assert result["all_accounting_exact"] is True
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
        (1, 1, 0.1),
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
