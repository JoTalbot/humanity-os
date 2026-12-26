"""Focused regressions for the paired SQLite admission benchmark."""
from __future__ import annotations

import pytest

from benchmarks.benchmark_sqlite_expiry_bucket_admission import run_case


def test_paired_reserve_benchmark_preserves_exact_accounting() -> None:
    result = run_case(10, 2)

    assert result["exact_totals_match"] is True
    assert result["expected_totals"] == {
        "snapshots": 12,
        "rows": 12,
        "id_bytes": 192,
    }
    assert result["reservation_scan_ms"]["p50"] >= 0
    assert result["ttl_bucket_ms"]["p50"] >= 0


@pytest.mark.parametrize(
    ("reservations", "repeats"),
    [
        (0, 1),
        (1_000_001, 1),
        (True, 1),
        (1, 0),
        (1, 101),
        (1, True),
    ],
)
def test_paired_reserve_benchmark_rejects_invalid_bounds(
    reservations: int, repeats: int
) -> None:
    with pytest.raises(ValueError):
        run_case(reservations, repeats)
