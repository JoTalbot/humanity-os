"""Synthetic comparison of intervals for clustered binary source labels.

Research-only methodology probe. It does not alter evaluator policy.
"""
# R173: interval-method sensitivity study; no production estimator is selected.
from __future__ import annotations

import argparse
import json
import math
import random
from collections.abc import Sequence

DEFAULT_GROUPS = (10, 20, 40)
DEFAULT_PREVALENCES = (0.01, 0.05, 0.30)
DEFAULT_ICCS = (0.1, 0.3)
SIZE_MODES = ("balanced", "unequal")
LOW_RHO_PRIOR = (0.01, 0.05, 0.10)
BROAD_RHO_PRIOR = (0.01, 0.05, 0.10, 0.20, 0.40, 0.60)
MU_GRID = tuple(0.005 + index * 0.99 / 30 for index in range(31))
MAX_WORK = 100_000_000
BETA_QUANTILE_COUNT = 4
BETA_BISECTION_STEPS = 64
BETA_FRACTION_ITERATIONS = 200
BETA_FRACTION_UPDATES_PER_ITERATION = 2
BETA_FRACTION_MAX_STEPS = (
    BETA_FRACTION_ITERATIONS * BETA_FRACTION_UPDATES_PER_ITERATION
)


def _beta_fraction(a: float, b: float, x: float) -> float:
    """Continued fraction for the incomplete beta function."""
    qab, qap, qam = a + b, a + 1.0, a - 1.0
    c, d = 1.0, 1.0 - qab * x / qap
    tiny = 1e-300
    if abs(d) < tiny:
        d = tiny
    d = 1.0 / d
    h = d
    for m in range(1, BETA_FRACTION_ITERATIONS + 1):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1.0 + aa * d
        if abs(d) < tiny:
            d = tiny
        c = 1.0 + aa / c
        if abs(c) < tiny:
            c = tiny
        d = 1.0 / d
        h *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1.0 + aa * d
        if abs(d) < tiny:
            d = tiny
        c = 1.0 + aa / c
        if abs(c) < tiny:
            c = tiny
        d = 1.0 / d
        delta = d * c
        h *= delta
        if abs(delta - 1.0) < 3e-14:
            break
    return h


def regularized_beta(x: float, a: float, b: float) -> float:
    if a <= 0.0 or b <= 0.0:
        raise ValueError("beta shape parameters must be positive")
    if x <= 0.0:
        return 0.0
    if x >= 1.0:
        return 1.0
    factor = math.exp(
        math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b)
        + a * math.log(x) + b * math.log1p(-x)
    )
    if x < (a + 1.0) / (a + b + 2.0):
        return factor * _beta_fraction(a, b, x) / a
    return 1.0 - factor * _beta_fraction(b, a, 1.0 - x) / b


def beta_quantile(probability: float, a: float, b: float) -> float:
    if not 0.0 <= probability <= 1.0:
        raise ValueError("probability must be between zero and one")
    if probability == 0.0:
        return 0.0
    if probability == 1.0:
        return 1.0
    lower, upper = 0.0, 1.0
    for _ in range(64):
        middle = (lower + upper) / 2.0
        if regularized_beta(middle, a, b) < probability:
            lower = middle
        else:
            upper = middle
    return (lower + upper) / 2.0


def binomial_intervals(positives: int, rows: int) -> dict[str, tuple[float, float]]:
    if rows < 1 or not 0 <= positives <= rows:
        raise ValueError("counts must satisfy rows >= 1 and 0 <= positives <= rows")
    alpha = 0.05
    estimate = positives / rows
    z = 1.959963984540054
    z2 = z * z
    denominator = 1.0 + z2 / rows
    center = (estimate + z2 / (2.0 * rows)) / denominator
    half = z * math.sqrt(
        estimate * (1.0 - estimate) / rows + z2 / (4.0 * rows * rows)
    ) / denominator
    return {
        "clopper_pearson": (
            0.0 if positives == 0 else beta_quantile(
                alpha / 2.0, positives, rows - positives + 1
            ),
            1.0 if positives == rows else beta_quantile(
                1.0 - alpha / 2.0, positives + 1, rows - positives
            ),
        ),
        "wilson": (max(0.0, center - half), min(1.0, center + half)),
        "jeffreys": (
            beta_quantile(alpha / 2.0, positives + 0.5, rows - positives + 0.5),
            beta_quantile(1.0 - alpha / 2.0, positives + 0.5, rows - positives + 0.5),
        ),
    }


def make_clusters(
    rng: random.Random, groups: int, prevalence: float, icc: float, size_mode: str
) -> list[tuple[int, int]]:
    if groups < 2:
        raise ValueError("groups must be at least two")
    if not 0.0 < prevalence < 1.0:
        raise ValueError("prevalence must be strictly between zero and one")
    if not 0.0 <= icc < 1.0:
        raise ValueError("ICC must be in [0, 1)")
    if size_mode not in SIZE_MODES:
        raise ValueError(f"size_mode must be one of {SIZE_MODES}")
    sizes = (
        [8] * groups
        if size_mode == "balanced"
        else [4, 8, 16] * (groups // 3) + [4, 8, 16][:groups % 3]
    )
    if icc == 0.0:
        latent = [prevalence] * groups
    else:
        concentration = 1.0 / icc - 1.0
        latent = [
            rng.betavariate(
                prevalence * concentration, (1.0 - prevalence) * concentration
            )
            for _ in range(groups)
        ]
    return [
        (sum(rng.random() < probability for _ in range(size)), size)
        for probability, size in zip(latent, sizes, strict=True)
    ]


def prevalence_estimate(clusters: Sequence[tuple[int, int]]) -> float:
    rows = sum(size for _, size in clusters)
    if rows < 1:
        raise ValueError("at least one row is required")
    return sum(positive for positive, _ in clusters) / rows


def cluster_bootstrap_interval(
    rng: random.Random, clusters: Sequence[tuple[int, int]], replicates: int
) -> tuple[float, float]:
    if len(clusters) < 2 or replicates < 2:
        raise ValueError("at least two clusters and replicates are required")
    count = len(clusters)
    estimates = [
        prevalence_estimate(
            [clusters[rng.randrange(count)] for _ in range(count)]
        )
        for _ in range(replicates)
    ]
    estimates.sort()
    return (_percentile(estimates, 0.025), _percentile(estimates, 0.975))


def _percentile(sorted_values: Sequence[float], probability: float) -> float:
    """Linear-interpolated percentile of an already sorted sample."""
    if not sorted_values:
        raise ValueError("at least one value is required")
    if not 0.0 <= probability <= 1.0:
        raise ValueError("probability must be between zero and one")
    position = probability * (len(sorted_values) - 1)
    lower = math.floor(position)
    upper = math.ceil(position)
    weight = position - lower
    return (
        sorted_values[lower] * (1.0 - weight)
        + sorted_values[upper] * weight
    )


def _log_beta_binomial(
    clusters: Sequence[tuple[int, int]], mu: float, rho: float
) -> float:
    concentration = (1.0 - rho) / rho
    a, b = mu * concentration, (1.0 - mu) * concentration
    total = 0.0
    for positives, rows in clusters:
        total += (
            math.lgamma(rows + 1) - math.lgamma(positives + 1)
            - math.lgamma(rows - positives + 1)
            + math.lgamma(positives + a) + math.lgamma(rows - positives + b)
            - math.lgamma(rows + a + b)
            - math.lgamma(a) - math.lgamma(b) + math.lgamma(a + b)
        )
    return total


def hierarchical_interval(
    clusters: Sequence[tuple[int, int]], rho_prior: Sequence[float]
) -> tuple[float, float]:
    """Equal-tail posterior interval for mean prevalence, marginalizing over ICC grid."""
    weighted: list[tuple[float, float]] = []
    for rho in rho_prior:
        for mu in MU_GRID:
            weighted.append((mu, _log_beta_binomial(clusters, mu, rho)))
    maximum = max(log_weight for _, log_weight in weighted)
    normalized = [
        (mu, math.exp(log_weight - maximum)) for mu, log_weight in weighted
    ]
    by_mu: dict[float, float] = {}
    for mu, weight in normalized:
        by_mu[mu] = by_mu.get(mu, 0.0) + weight
    total = sum(by_mu.values())
    ordered = sorted((mu, weight / total) for mu, weight in by_mu.items())

    def quantile(q: float) -> float:
        cumulative = 0.0
        for mu, weight in ordered:
            cumulative += weight
            if cumulative >= q:
                return mu
        return ordered[-1][0]

    return quantile(0.025), quantile(0.975)


def estimate_work(
    groups: Sequence[int], prevalence_count: int, icc_count: int,
    size_mode_count: int, outer: int, bootstrap: int,
) -> int:
    # Work units: row visits, beta-binomial likelihood evaluations, beta-CDF
    # evaluations. Worst-case row count is 16G; each outer sample evaluates
    # four beta quantiles (two Clopper-Pearson and two Jeffreys endpoints),
    # each with 64 CDF bisections. One complete regularized-beta CDF call is
    # one work unit; its continued fraction is bounded by two 200-step loops.
    grid_evaluations = len(MU_GRID) * (len(LOW_RHO_PRIOR) + len(BROAD_RHO_PRIOR))
    beta_cdf_evaluations = BETA_QUANTILE_COUNT * BETA_BISECTION_STEPS
    per_group = 16 + bootstrap * 17 + grid_evaluations + beta_cdf_evaluations
    return (
        sum(groups) * prevalence_count * icc_count
        * size_mode_count * outer * per_group
    )


def simulate_scenario(
    *, groups: int, prevalence: float, icc: float, size_mode: str,
    outer: int, bootstrap: int, seed: int,
) -> dict[str, float | int | str]:
    rng = random.Random(seed)
    methods = (
        "clopper_pearson", "wilson", "jeffreys", "cluster_bootstrap",
        "bayes_low_rho_prior", "bayes_broad_rho_prior",
    )
    covered = {method: 0 for method in methods}
    widths = {method: 0.0 for method in methods}
    zero_positive = 0
    for _ in range(outer):
        clusters = make_clusters(rng, groups, prevalence, icc, size_mode)
        positives = sum(value for value, _ in clusters)
        rows = sum(size for _, size in clusters)
        zero_positive += int(positives == 0)
        intervals = binomial_intervals(positives, rows)
        intervals["cluster_bootstrap"] = cluster_bootstrap_interval(
            rng, clusters, bootstrap
        )
        intervals["bayes_low_rho_prior"] = hierarchical_interval(
            clusters, LOW_RHO_PRIOR
        )
        intervals["bayes_broad_rho_prior"] = hierarchical_interval(
            clusters, BROAD_RHO_PRIOR
        )
        for method, interval in intervals.items():
            covered[method] += int(interval[0] <= prevalence <= interval[1])
            widths[method] += interval[1] - interval[0]
    result: dict[str, float | int | str] = {
        "groups": groups, "prevalence": prevalence, "icc": icc,
        "size_mode": size_mode, "outer_replicates": outer,
        "bootstrap_replicates": bootstrap,
        "zero_positive_outer_fraction": zero_positive / outer,
    }
    for method in methods:
        rate = covered[method] / outer
        result[f"{method}_coverage"] = rate
        result[f"{method}_mean_width"] = widths[method] / outer
        result[f"{method}_coverage_mcse"] = math.sqrt(
            rate * (1.0 - rate) / outer
        )
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--groups", default=",".join(map(str, DEFAULT_GROUPS)))
    parser.add_argument(
        "--prevalences", default=",".join(map(str, DEFAULT_PREVALENCES))
    )
    parser.add_argument("--icc", default=",".join(map(str, DEFAULT_ICCS)))
    parser.add_argument("--outer", type=int, default=100)
    parser.add_argument("--bootstrap", type=int, default=25)
    parser.add_argument("--seed", type=int, default=20261226)
    args = parser.parse_args()
    groups = tuple(int(x) for x in args.groups.split(",") if x)
    prevalences = tuple(float(x) for x in args.prevalences.split(",") if x)
    iccs = tuple(float(x) for x in args.icc.split(",") if x)
    if not groups or any(x < 2 for x in groups):
        parser.error("--groups must contain integers >= 2")
    if not prevalences or any(not 0.0 < x < 1.0 for x in prevalences):
        parser.error("--prevalences must be in (0, 1)")
    if not iccs or any(not 0.0 < x < 1.0 for x in iccs):
        parser.error("--icc values must be in (0, 1)")
    if args.outer < 2 or args.bootstrap < 2:
        parser.error("--outer and --bootstrap must be >= 2")
    work = estimate_work(
        groups, len(prevalences), len(iccs), len(SIZE_MODES),
        args.outer, args.bootstrap,
    )
    if work > MAX_WORK:
        parser.error(f"estimated work {work:,} exceeds cap {MAX_WORK:,}")
    results = []
    index = 0
    for prevalence in prevalences:
        for group_count in groups:
            for icc in iccs:
                for size_mode in SIZE_MODES:
                    index += 1
                    results.append(simulate_scenario(
                        groups=group_count, prevalence=prevalence, icc=icc,
                        size_mode=size_mode, outer=args.outer,
                        bootstrap=args.bootstrap, seed=args.seed + index,
                    ))
    print(json.dumps({
        "study": "synthetic_clustered_binary_interval_comparison_v1",
        "methods": [
            "Clopper-Pearson exact binomial", "Wilson score",
            "Jeffreys iid beta posterior", "whole-cluster percentile bootstrap",
            "hierarchical beta-binomial (low-rho prior)",
            "hierarchical beta-binomial (broad-rho prior)",
        ],
        "hierarchical_prior_sensitivity": {
            "low_rho": list(LOW_RHO_PRIOR),
            "broad_rho": list(BROAD_RHO_PRIOR),
            "mu_prior": "discrete uniform on the documented grid",
        },
        "work_estimate": work, "results": results,
        "limitations": [
            "Synthetic beta-binomial clusters only; no human-labelled corpus.",
            "Fixed sizes are non-informative; informative-size effects are studied separately.",
            "Bayesian grid is coarse and illustrative, not a production recommendation.",
            "Target is mean latent prevalence; cross-cluster dependence and shift are excluded.",
            "Coverage has Monte Carlo error; it does not establish real-world calibration.",
        ],
    }, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
