"""Tests for the standalone cluster influence diagnostic."""
from __future__ import annotations

import runpy
from pathlib import Path

import pytest


PROBE = runpy.run_path(
    str(Path(__file__).resolve().parents[1] / "benchmarks" / "probe_cluster_influence_diagnostics.py")
)
summarize_clusters = PROBE["summarize_clusters"]


def test_balanced_clusters_have_full_effective_cluster_count() -> None:
    result = summarize_clusters([(8, 10)] * 10)

    assert result["pooled_rate"] == pytest.approx(0.8)
    assert result["effective_cluster_count_kish"] == pytest.approx(10.0)
    assert result["largest_cluster_weight"] == pytest.approx(0.1)
    assert result["warnings"] == []


def test_single_large_cluster_is_flagged_and_changes_leave_one_out_rate() -> None:
    result = summarize_clusters([(1, 2)] * 9 + [(90, 1000)])

    assert result["effective_cluster_count_kish"] < 1.1
    assert result["largest_cluster_weight"] > 0.98
    assert "few_effective_clusters" in result["warnings"]
    assert "dominant_cluster_weight" in result["warnings"]
    assert result["max_leave_one_cluster_out_shift"] > 0.4


@pytest.mark.parametrize("rows", [[], [(1, 1)], [(0, 0), (1, 1)], [(-1, 2), (1, 2)], [(3, 2), (1, 2)]])
def test_invalid_cluster_counts_are_rejected(rows: list[tuple[int, int]]) -> None:
    with pytest.raises(ValueError):
        summarize_clusters(rows)


@pytest.mark.parametrize("rows", [[(True, 2), (1, 2)], [(1.0, 2), (1, 2)], [(1, True), (1, 2)]])
def test_non_integer_counts_are_rejected(rows: list[tuple[int, int]]) -> None:
    with pytest.raises(TypeError):
        summarize_clusters(rows)


def test_cluster_rows_must_be_tuples() -> None:
    with pytest.raises(ValueError, match="tuple"):
        summarize_clusters([[1, 2], (1, 2)])
