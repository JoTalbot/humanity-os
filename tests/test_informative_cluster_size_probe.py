"""Tests for the informative-cluster-size coverage probe."""
import random
import runpy
from pathlib import Path

import pytest

_PROBE = runpy.run_path(
    str(Path(__file__).resolve().parents[1] / "benchmarks" / "probe_informative_cluster_size.py")
)
estimate_work = _PROBE["estimate_work"]
make_clusters = _PROBE["make_clusters"]
simulate_scenario = _PROBE["simulate_scenario"]
target_row_prevalence = _PROBE["target_row_prevalence"]
validate_association = _PROBE["validate_association"]


def test_informative_size_target_matches_analytic_marginal():
    assert target_row_prevalence(0.3, 0.5, 0.6) == pytest.approx(0.3756)


def test_association_probability_is_bounded():
    validate_association(0.3, 0.7)
    with pytest.raises(ValueError):
        validate_association(0.3, 0.8)


def test_cluster_generation_is_deterministic_and_uses_valid_sizes():
    first = make_clusters(random.Random(7), 20, 0.3, 0.3, 0.6)
    second = make_clusters(random.Random(7), 20, 0.3, 0.3, 0.6)
    assert first == second
    assert all(size in (4, 16) and 0 <= positives <= size for positives, size in first)


def test_work_estimate_includes_both_bootstrap_resampling_paths():
    assert estimate_work((10,), 1, 1, 1) == 490
    assert estimate_work((10, 20, 40), 3, 100, 100) == 69_636_000
    assert estimate_work((10, 20, 40), 3, 100, 200) == 138_936_000
    assert estimate_work((10, 20, 40), 3, 100, 100) < _PROBE["MAX_WORK"]
    assert estimate_work((10, 20, 40), 3, 100, 200) > _PROBE["MAX_WORK"]


def test_scenario_reports_target_and_both_coverage_methods():
    result = simulate_scenario(
        groups=10,
        icc=0.3,
        prevalence=0.3,
        association=0.6,
        outer_replicates=8,
        bootstrap_replicates=20,
        seed=19,
    )
    assert result["target_row_prevalence"] == pytest.approx(0.34536)
    assert 0.0 <= result["cluster_bootstrap_coverage"] <= 1.0
    assert 0.0 <= result["row_bootstrap_coverage"] <= 1.0
    assert 0.0 <= result["zero_positive_outer_fraction"] <= 1.0


def test_rare_prevalence_target_is_analytic_and_association_is_bounded():
    assert target_row_prevalence(0.01, 0.3, 0.5) == pytest.approx(0.011782)
    validate_association(0.01, 0.5)
    with pytest.raises(ValueError):
        validate_association(0.01, 0.51)
