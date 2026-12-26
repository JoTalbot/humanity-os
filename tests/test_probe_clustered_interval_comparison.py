"""Tests for the synthetic clustered interval comparison probe."""
import ast
import random
import runpy
from pathlib import Path

import pytest

_PROBE = runpy.run_path(
    str(
        Path(__file__).resolve().parents[1]
        / "benchmarks"
        / "probe_clustered_interval_comparison.py"
    )
)
BROAD_RHO_PRIOR = _PROBE["BROAD_RHO_PRIOR"]
MAX_WORK = _PROBE["MAX_WORK"]
beta_quantile = _PROBE["beta_quantile"]
binomial_intervals = _PROBE["binomial_intervals"]
estimate_work = _PROBE["estimate_work"]
hierarchical_interval = _PROBE["hierarchical_interval"]
make_clusters = _PROBE["make_clusters"]
simulate_scenario = _PROBE["simulate_scenario"]
_percentile = _PROBE["_percentile"]


def test_beta_quantile_matches_uniform_distribution():
    assert beta_quantile(0.025, 1.0, 1.0) == pytest.approx(0.025, abs=1e-10)
    assert beta_quantile(0.975, 1.0, 1.0) == pytest.approx(0.975, abs=1e-10)


def test_binomial_intervals_cover_zero_and_all_positive_edges():
    zero = binomial_intervals(0, 10)
    all_positive = binomial_intervals(10, 10)
    assert zero["clopper_pearson"][0] == 0.0
    assert all_positive["clopper_pearson"][1] == 1.0
    assert all(0.0 <= lower <= upper <= 1.0 for lower, upper in zero.values())
    assert all(0.0 <= lower <= upper <= 1.0 for lower, upper in all_positive.values())


def test_cluster_generation_is_deterministic_for_both_size_modes():
    for mode in ("balanced", "unequal"):
        first = make_clusters(random.Random(17), 10, 0.05, 0.3, mode)
        second = make_clusters(random.Random(17), 10, 0.05, 0.3, mode)
        assert first == second
        assert all(0 <= positives <= rows for positives, rows in first)


def test_hierarchical_interval_is_bounded_and_prior_sensitive():
    clusters = [(0, 8), (1, 8), (3, 8), (0, 8), (2, 8), (1, 8)]
    low = hierarchical_interval(clusters, (0.01, 0.05, 0.10))
    broad = hierarchical_interval(clusters, BROAD_RHO_PRIOR)
    assert 0.0 <= low[0] <= low[1] <= 1.0
    assert 0.0 <= broad[0] <= broad[1] <= 1.0
    assert low != broad


def test_default_work_estimate_fits_cap_and_larger_bootstrap_does_not():
    default = estimate_work((10, 20, 40), 3, 2, 2, 100, 25)
    larger = estimate_work((10, 20, 40), 3, 2, 2, 100, 60)
    assert _PROBE["BETA_QUANTILE_COUNT"] == 4
    assert _PROBE["BETA_BISECTION_STEPS"] == 64
    assert _PROBE["BETA_FRACTION_ITERATIONS"] == 200
    assert _PROBE["BETA_FRACTION_UPDATES_PER_ITERATION"] == 2
    assert _PROBE["BETA_FRACTION_MAX_STEPS"] == 400
    assert default == 81_984_000
    assert default <= MAX_WORK
    assert larger > MAX_WORK
    # Both ICC grids and four 64-step beta quantiles run per outer sample.
    assert estimate_work((10, 20, 40), 3, 2, 2, 121, 25) == 99_200_640
    assert estimate_work((10, 20, 40), 3, 2, 2, 122, 25) == 100_020_480
    assert estimate_work((10, 20, 40), 3, 2, 2, 122, 25) > MAX_WORK


def test_beta_fraction_iteration_budget_is_bound_to_the_executed_loop():
    source_path = (
        Path(__file__).resolve().parents[1]
        / "benchmarks"
        / "probe_clustered_interval_comparison.py"
    )
    source_tree = ast.parse(source_path.read_text(encoding="utf-8"))
    fraction_function = next(
        node for node in source_tree.body
        if isinstance(node, ast.FunctionDef) and node.name == "_beta_fraction"
    )
    loop = next(
        node for node in fraction_function.body
        if isinstance(node, ast.For)
    )
    assert isinstance(loop.iter, ast.Call)
    assert isinstance(loop.iter.func, ast.Name) and loop.iter.func.id == "range"
    assert ast.unparse(loop.iter.args[1]) == (
        "BETA_FRACTION_ITERATIONS + 1"
    )
    assert sum(
        isinstance(node, ast.Assign)
        and any(isinstance(target, ast.Name) and target.id == "aa"
                for target in node.targets)
        for node in loop.body
    ) == _PROBE["BETA_FRACTION_UPDATES_PER_ITERATION"]
    assert _PROBE["BETA_FRACTION_MAX_STEPS"] == (
        _PROBE["BETA_FRACTION_ITERATIONS"]
        * _PROBE["BETA_FRACTION_UPDATES_PER_ITERATION"]
    )


def test_scenario_reports_all_methods_and_zero_event_fraction():
    result = simulate_scenario(
        groups=10, prevalence=0.01, icc=0.3, size_mode="balanced",
        outer=8, bootstrap=20, seed=29,
    )
    for method in (
        "clopper_pearson", "wilson", "jeffreys", "cluster_bootstrap",
        "bayes_low_rho_prior", "bayes_broad_rho_prior",
    ):
        assert 0.0 <= result[f"{method}_coverage"] <= 1.0
        assert result[f"{method}_mean_width"] >= 0.0
        assert result[f"{method}_coverage_mcse"] >= 0.0
    assert 0.0 <= result["zero_positive_outer_fraction"] <= 1.0


def test_cluster_bootstrap_percentiles_interpolate_instead_of_using_extrema():
    sample = [0.0, 10.0, 20.0, 30.0, 40.0]
    assert _percentile(sample, 0.025) == pytest.approx(1.0)
    assert _percentile(sample, 0.975) == pytest.approx(39.0)
    assert _percentile(sample, 0.0) == 0.0
    assert _percentile(sample, 1.0) == 40.0
    with pytest.raises(ValueError):
        _percentile([], 0.5)
    with pytest.raises(ValueError):
        _percentile(sample, 1.1)
