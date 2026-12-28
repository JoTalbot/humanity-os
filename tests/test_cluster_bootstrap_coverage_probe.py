"""Tests for the synthetic cluster-bootstrap coverage probe."""
import random
import runpy
from pathlib import Path

import pytest

_PROBE = runpy.run_path(
    str(
        Path(__file__).resolve().parents[1]
        / "benchmarks"
        / "probe_cluster_bootstrap_coverage.py"
    )
)
DEFAULT_GROUPS = _PROBE["DEFAULT_GROUPS"]
DEFAULT_ICCS = _PROBE["DEFAULT_ICCS"]
MAX_WORK = _PROBE["MAX_WORK"]
cluster_bootstrap_interval = _PROBE["cluster_bootstrap_interval"]
estimate_work = _PROBE["estimate_work"]
estimate_prevalence = _PROBE["estimate_prevalence"]
make_clusters = _PROBE["make_clusters"]
percentile = _PROBE["percentile"]
simulate_scenario = _PROBE["simulate_scenario"]


def test_percentile_interpolates_between_adjacent_values():
    assert percentile([0.0, 10.0], 0.25) == 2.5


@pytest.mark.parametrize("probability", [-0.1, 1.1])
def test_percentile_rejects_out_of_range_probability(probability):
    with pytest.raises(ValueError):
        percentile([0.0, 1.0], probability)


def test_cluster_generation_is_deterministic():
    first = make_clusters(random.Random(7), 10, 0.3, 0.2, "unequal")
    second = make_clusters(random.Random(7), 10, 0.3, 0.2, "unequal")
    assert first == second


def test_cluster_bootstrap_interval_is_deterministic():
    clusters = [(2, 8), (3, 8), (1, 8), (4, 8)]
    first = cluster_bootstrap_interval(random.Random(11), clusters, 40)
    second = cluster_bootstrap_interval(random.Random(11), clusters, 40)
    assert first == second
    assert first[0] <= first[1]


def test_estimate_uses_row_weighted_prevalence():
    assert estimate_prevalence([(1, 1), (0, 9)]) == 0.1


def test_scenario_reports_both_coverage_methods_and_mcse():
    result = simulate_scenario(
        groups=5,
        intraclass_correlation=0.2,
        size_mode="balanced",
        outer_replicates=8,
        bootstrap_replicates=20,
        seed=17,
    )
    assert result["cluster_bootstrap_coverage"] in (
        0.0,
        0.125,
        0.25,
        0.375,
        0.5,
        0.625,
        0.75,
        0.875,
        1.0,
    )
    assert 0.0 <= result["row_bootstrap_coverage"] <= 1.0
    assert result["cluster_coverage_mcse"] >= 0.0



def test_default_cli_work_estimate_fits_safety_cap():
    estimated = estimate_work(DEFAULT_GROUPS, len(DEFAULT_ICCS), 100, 200)
    assert estimated == 97_626_000
    assert estimated <= MAX_WORK


def test_large_workload_exceeds_safety_cap():
    estimated = estimate_work(DEFAULT_GROUPS, len(DEFAULT_ICCS), 1_000, 200)
    assert estimated > MAX_WORK


def test_rare_prevalence_scenario_reports_requested_target():
    result = simulate_scenario(
        groups=10,
        intraclass_correlation=0.3,
        size_mode="unequal",
        outer_replicates=12,
        bootstrap_replicates=40,
        seed=23,
        prevalence=0.02,
    )
    assert result["prevalence"] == 0.02
    assert 0.0 <= result["cluster_bootstrap_coverage"] <= 1.0
    assert 0.0 <= result["row_bootstrap_coverage"] <= 1.0


def test_work_estimate_scales_with_prevalence_scenarios():
    single = estimate_work(DEFAULT_GROUPS, len(DEFAULT_ICCS), 100, 200)
    multiple = estimate_work(DEFAULT_GROUPS, len(DEFAULT_ICCS), 100, 200, 3)
    assert single == 97_626_000
    assert multiple == single * 3
