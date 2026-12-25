"""Tests for the informative source-cluster-size research probe."""
import random
import runpy
from pathlib import Path

import pytest

_PROBE = runpy.run_path(
    str(
        Path(__file__).resolve().parents[1]
        / "benchmarks"
        / "probe_informative_cluster_size.py"
    )
)
ASSOCIATIONS = _PROBE["ASSOCIATIONS"]
MAX_WORK = _PROBE["MAX_WORK"]
estimate_work = _PROBE["estimate_work"]
finite_population_truth = _PROBE["finite_population_truth"]
make_clusters = _PROBE["make_clusters"]
simulate_scenario = _PROBE["simulate_scenario"]


@pytest.mark.parametrize("association", ASSOCIATIONS)
def test_cluster_generation_is_deterministic(association):
    first = make_clusters(random.Random(7), 20, 0.3, 0.4, association)
    second = make_clusters(random.Random(7), 20, 0.3, 0.4, association)
    assert first == second


def test_positive_size_association_shifts_row_weighted_truth_up():
    clusters = make_clusters(random.Random(19), 20, 0.3, 0.6, "positive")
    assert finite_population_truth(clusters) > sum(
        probability for _, _, probability in clusters
    ) / len(clusters)


def test_negative_size_association_shifts_row_weighted_truth_down():
    clusters = make_clusters(random.Random(19), 20, 0.3, 0.6, "negative")
    assert finite_population_truth(clusters) < sum(
        probability for _, _, probability in clusters
    ) / len(clusters)


def test_zero_icc_has_no_informative_size_truth_shift():
    clusters = make_clusters(random.Random(23), 20, 0.3, 0.0, "positive")
    assert finite_population_truth(clusters) == pytest.approx(0.3)


def test_scenario_reports_conditional_coverage_and_truth_shift():
    result = simulate_scenario(
        groups=10,
        intraclass_correlation=0.3,
        association="positive",
        outer_replicates=12,
        bootstrap_replicates=30,
        seed=29,
    )
    assert 0.0 <= result["cluster_bootstrap_coverage"] <= 1.0
    assert 0.0 <= result["row_bootstrap_coverage"] <= 1.0
    assert result["mean_truth_shift_from_cluster_mean"] > 0.0
    assert result["cluster_coverage_mcse"] >= 0.0


def test_default_cli_work_estimate_fits_safety_cap():
    estimated = estimate_work((10, 20, 40), 3, 2, 100, 200)
    assert estimated <= MAX_WORK


def test_oversized_workload_exceeds_safety_cap():
    estimated = estimate_work((10, 20, 40), 3, 2, 1_000, 200)
    assert estimated > MAX_WORK


@pytest.mark.parametrize(
    ("groups", "icc", "association"),
    [
        (1, 0.2, "positive"),
        (10, 1.0, "positive"),
        (10, 0.2, "unknown"),
    ],
)
def test_cluster_generation_rejects_invalid_configuration(groups, icc, association):
    with pytest.raises(ValueError):
        make_clusters(random.Random(3), groups, 0.3, icc, association)
