"""Correctness checks for the synthetic bounded-snapshot benchmark."""
import math

import pytest

from benchmarks.benchmark_bounded_document_snapshot import (
    _percentile,
    benchmark_case,
    run_once,
)


def test_benchmark_traverses_all_visible_members_even_after_empty_pages():
    result = run_once(row_count=101, page_size=10, visibility_ratio=0.1)
    assert result["visible_count"] == 10
    assert result["page_count"] == 11
    assert result["id_payload_bytes"] > 0


def test_benchmark_case_reports_shape_without_timing_thresholds():
    result = benchmark_case(row_count=25, page_size=10, visibility_ratio=0.0, repeats=2)
    assert result["visible_count"] == 0
    assert result["page_count"] == 3
    assert result["empty_page_count"] == 3
    assert result["repeats"] == 2


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"row_count": 10_001, "page_size": 10, "visibility_ratio": 1.0}, "row_count"),
        ({"row_count": 10, "page_size": 0, "visibility_ratio": 1.0}, "page_size"),
        ({"row_count": 10, "page_size": 10, "visibility_ratio": 1.1}, "visibility_ratio"),
    ],
)
def test_benchmark_rejects_out_of_range_parameters(kwargs, message):
    with pytest.raises(ValueError, match=message):
        run_once(**kwargs)


@pytest.mark.parametrize("ratio", [math.nan, math.inf, -math.inf])
@pytest.mark.parametrize("runner", [run_once, benchmark_case])
def test_benchmark_rejects_non_finite_visibility_ratios(runner, ratio):
    with pytest.raises(ValueError, match="finite"):
        runner(row_count=10, page_size=5, visibility_ratio=ratio)


def test_benchmark_accepts_more_than_one_hundred_repetitions():
    result = benchmark_case(row_count=1, page_size=1, visibility_ratio=1.0, repeats=101)
    assert result["repeats"] == 101


@pytest.mark.parametrize("repeats", [0, 1_001, True])
def test_benchmark_rejects_invalid_repeat_counts(repeats):
    with pytest.raises(ValueError, match="repeats"):
        benchmark_case(row_count=1, page_size=1, visibility_ratio=1.0, repeats=repeats)


def test_percentile_uses_nearest_rank_for_small_and_large_samples():
    assert _percentile(list(range(1, 21)), 0.95) == 19
    assert _percentile(list(range(1, 101)), 0.95) == 95
    assert _percentile([], 0.95) == 0.0


@pytest.mark.parametrize("percentile", [True, -0.01, 1.01, 10**1000, math.nan, math.inf])
def test_percentile_rejects_invalid_quantiles(percentile):
    with pytest.raises(ValueError, match="percentile"):
        _percentile([1.0, 2.0], percentile)


@pytest.mark.parametrize("percentile", [True, -0.01, 1.01, 10**1000, math.nan, math.inf])
def test_percentile_rejects_invalid_quantiles_for_empty_samples(percentile):
    with pytest.raises(ValueError, match="percentile"):
        _percentile([], percentile)
