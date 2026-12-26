"""Correctness checks for the synthetic bounded-snapshot benchmark."""
import pytest

from benchmarks.benchmark_bounded_document_snapshot import benchmark_case, run_once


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


def test_benchmark_accepts_more_than_one_hundred_repetitions():
    result = benchmark_case(row_count=1, page_size=1, visibility_ratio=1.0, repeats=101)
    assert result["repeats"] == 101


@pytest.mark.parametrize("repeats", [0, 1_001, True])
def test_benchmark_rejects_invalid_repeat_counts(repeats):
    with pytest.raises(ValueError, match="repeats"):
        benchmark_case(row_count=1, page_size=1, visibility_ratio=1.0, repeats=repeats)
