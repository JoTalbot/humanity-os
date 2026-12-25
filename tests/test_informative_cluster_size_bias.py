"""Tests for informative cluster-size estimand diagnostics."""
from __future__ import annotations

import runpy
from pathlib import Path

import pytest


PROBE = runpy.run_path(
    str(
        Path(__file__).resolve().parents[1]
        / "benchmarks"
        / "probe_informative_cluster_size_bias.py"
    )
)
summarize_estimands = PROBE["summarize_estimands"]


def test_equal_cluster_and_observation_estimands_match_for_equal_sizes() -> None:
    result = summarize_estimands([(1, 10), (5, 10), (9, 10)])

    assert result["observation_weighted_rate"] == pytest.approx(0.5)
    assert result["equal_cluster_rate"] == pytest.approx(0.5)
    assert result["estimand_gap_observation_minus_cluster"] == pytest.approx(0.0)
    assert result["size_rate_correlation"] is None


def test_positive_size_rate_association_pushes_observation_weighted_rate_up() -> None:
    result = summarize_estimands([(1, 10), (5, 20), (90, 100)])

    assert result["size_rate_covariance"] > 0
    assert result["size_rate_correlation"] > 0
    assert result["observation_weighted_rate"] > result["equal_cluster_rate"]
    mean_size = result["observation_count"] / result["cluster_count"]
    assert result["estimand_gap_observation_minus_cluster"] == pytest.approx(
        result["size_rate_covariance"] / mean_size
    )


def test_negative_size_rate_association_pushes_observation_weighted_rate_down() -> None:
    result = summarize_estimands([(9, 10), (5, 20), (10, 100)])

    assert result["size_rate_covariance"] < 0
    assert result["size_rate_correlation"] < 0
    assert result["observation_weighted_rate"] < result["equal_cluster_rate"]


@pytest.mark.parametrize(
    "rows",
    [[], [(1, 1)], [(0, 0), (1, 1)], [(-1, 2), (1, 2)], [(3, 2), (1, 2)]],
)
def test_invalid_counts_are_rejected(rows: list[tuple[int, int]]) -> None:
    with pytest.raises(ValueError):
        summarize_estimands(rows)


@pytest.mark.parametrize("rows", [[(True, 2), (1, 2)], [(1.0, 2), (1, 2)], [(1, True), (1, 2)]])
def test_non_integer_counts_are_rejected(rows: list[tuple[int, int]]) -> None:
    with pytest.raises(TypeError):
        summarize_estimands(rows)


def test_cluster_rows_must_be_tuples() -> None:
    with pytest.raises(ValueError, match="tuple"):
        summarize_estimands([[1, 2], (1, 2)])
