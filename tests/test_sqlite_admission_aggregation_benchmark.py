"""Focused input-contract tests for the SQLite aggregation benchmark."""
from __future__ import annotations

import pytest

from benchmarks.benchmark_sqlite_admission_aggregation import run_case


def test_aggregation_benchmark_reconciles_scan_and_bucket_totals() -> None:
    result = run_case(reservations=20, bucket_count=3, repeats=2)

    assert result["totals_match_exactly"] is True
    assert result["totals"] == {
        "snapshots": 20,
        "rows": sum(1 + index % 17 for index in range(20)),
        "id_bytes": sum(8 + index % 97 for index in range(20)),
    }
    assert result["configured_expiry_buckets"] == 3
    assert result["distinct_expiry_buckets"] == 3


def test_aggregation_benchmark_distinguishes_empty_configured_buckets() -> None:
    result = run_case(reservations=2, bucket_count=5, repeats=1)

    assert result["configured_expiry_buckets"] == 5
    assert result["distinct_expiry_buckets"] == 2
    assert result["totals_match_exactly"] is True


@pytest.mark.parametrize(
    ("reservations", "bucket_count", "repeats"),
    [
        (0, 1, 1),
        (1_000_001, 1, 1),
        (True, 1, 1),
        (1, 0, 1),
        (1, 901, 1),
        (1, False, 1),
        (1, 1, 0),
        (1, 1, 101),
        (1, 1, True),
        (1.5, 1, 1),
    ],
)
def test_aggregation_benchmark_rejects_invalid_public_api_bounds(
    reservations: int, bucket_count: int, repeats: int
) -> None:
    with pytest.raises(ValueError):
        run_case(reservations, bucket_count, repeats)
