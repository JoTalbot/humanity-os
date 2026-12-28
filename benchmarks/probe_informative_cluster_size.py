"""Synthetic probe for informative cluster-size effects on source-lineage intervals.

Research-only: compares whole-cluster and IID-row percentile bootstrap coverage
when cluster size is associated with latent cluster prevalence.
"""
from __future__ import annotations

import argparse
import json
import math
import random
from collections.abc import Sequence

DEFAULT_GROUPS = (10, 20, 40)
DEFAULT_ICCS = (0.1, 0.3, 0.6)
MAX_WORK = 100_000_000
SMALL_CLUSTER_SIZE = 4
LARGE_CLUSTER_SIZE = 16


def percentile(values: Sequence[float], probability: float) -> float:
    if not values:
        raise ValueError("at least one value is required")
    if not 0.0 <= probability <= 1.0:
        raise ValueError("probability must be between zero and one")
    ordered = sorted(values)
    position = (len(ordered) - 1) * probability
    lower = math.floor(position)
    upper = min(lower + 1, len(ordered) - 1)
    fraction = position - lower
    return ordered[lower] * (1.0 - fraction) + ordered[upper] * fraction


def validate_association(prevalence: float, association: float) -> None:
    if not 0.0 < prevalence < 1.0:
        raise ValueError("prevalence must be strictly between zero and one")
    maximum = min(0.5 / prevalence, 0.5 / (1.0 - prevalence))
    if not 0.0 <= association <= maximum:
        raise ValueError(f"association must be in [0, {maximum:.6g}] for this prevalence")


def target_row_prevalence(prevalence: float, icc: float, association: float) -> float:
    """Exact marginal row prevalence under the specified joint cluster model.

    P(size=16 | latent p) = 0.5 + association * (p - prevalence).
    Thus E[size | p] = 10 + 12*a*(p-prevalence), and the beta-binomial
    latent variance is prevalence*(1-prevalence)*ICC.
    """
    validate_association(prevalence, association)
    if not 0.0 <= icc < 1.0:
        raise ValueError("ICC must be in [0, 1)")
    return prevalence + 1.2 * association * prevalence * (1.0 - prevalence) * icc


def make_clusters(
    rng: random.Random,
    groups: int,
    prevalence: float,
    icc: float,
    association: float,
) -> list[tuple[int, int]]:
    if groups < 2:
        raise ValueError("groups must be at least two")
    validate_association(prevalence, association)
    if not 0.0 <= icc < 1.0:
        raise ValueError("ICC must be in [0, 1)")
    if icc == 0.0:
        latent_probabilities = [prevalence] * groups
    else:
        concentration = (1.0 / icc) - 1.0
        alpha = prevalence * concentration
        beta = (1.0 - prevalence) * concentration
        latent_probabilities = [
            rng.betavariate(alpha, beta) for _ in range(groups)
        ]

    clusters = []
    for latent_probability in latent_probabilities:
        large_probability = 0.5 + association * (latent_probability - prevalence)
        size = (
            LARGE_CLUSTER_SIZE
            if rng.random() < large_probability
            else SMALL_CLUSTER_SIZE
        )
        positives = sum(rng.random() < latent_probability for _ in range(size))
        clusters.append((positives, size))
    return clusters


def estimate_prevalence(clusters: Sequence[tuple[int, int]]) -> float:
    total_rows = sum(size for _, size in clusters)
    if total_rows <= 0:
        raise ValueError("clusters must contain at least one row")
    return sum(positives for positives, _ in clusters) / total_rows


def cluster_bootstrap_interval(
    rng: random.Random,
    clusters: Sequence[tuple[int, int]],
    replicates: int,
) -> tuple[float, float]:
    if not clusters or replicates < 2:
        raise ValueError("clusters and at least two bootstrap replicates are required")
    count = len(clusters)
    estimates = [
        estimate_prevalence([clusters[rng.randrange(count)] for _ in range(count)])
        for _ in range(replicates)
    ]
    return percentile(estimates, 0.025), percentile(estimates, 0.975)


def row_bootstrap_interval(
    rng: random.Random,
    clusters: Sequence[tuple[int, int]],
    replicates: int,
) -> tuple[float, float]:
    if not clusters or replicates < 2:
        raise ValueError("clusters and at least two bootstrap replicates are required")
    rows = sum(size for _, size in clusters)
    positives = sum(count for count, _ in clusters)
    observed_prevalence = positives / rows
    estimates = [
        sum(rng.random() < observed_prevalence for _ in range(rows)) / rows
        for _ in range(replicates)
    ]
    return percentile(estimates, 0.025), percentile(estimates, 0.975)


def simulate_scenario(
    *,
    groups: int,
    icc: float,
    prevalence: float,
    association: float,
    outer_replicates: int,
    bootstrap_replicates: int,
    seed: int,
) -> dict[str, float | int]:
    if outer_replicates < 2 or bootstrap_replicates < 2:
        raise ValueError("replicate counts must be at least two")
    target = target_row_prevalence(prevalence, icc, association)
    rng = random.Random(seed)
    cluster_covered = row_covered = zero_positive = 0
    cluster_widths: list[float] = []
    row_widths: list[float] = []

    for _ in range(outer_replicates):
        clusters = make_clusters(rng, groups, prevalence, icc, association)
        observed_positives = sum(count for count, _ in clusters)
        zero_positive += int(observed_positives == 0)
        cluster_interval = cluster_bootstrap_interval(
            rng, clusters, bootstrap_replicates
        )
        row_interval = row_bootstrap_interval(rng, clusters, bootstrap_replicates)
        cluster_covered += int(cluster_interval[0] <= target <= cluster_interval[1])
        row_covered += int(row_interval[0] <= target <= row_interval[1])
        cluster_widths.append(cluster_interval[1] - cluster_interval[0])
        row_widths.append(row_interval[1] - row_interval[0])

    cluster_coverage = cluster_covered / outer_replicates
    row_coverage = row_covered / outer_replicates
    return {
        "groups": groups,
        "icc": icc,
        "prevalence_parameter": prevalence,
        "size_association": association,
        "target_row_prevalence": target,
        "outer_replicates": outer_replicates,
        "bootstrap_replicates": bootstrap_replicates,
        "cluster_bootstrap_coverage": cluster_coverage,
        "row_bootstrap_coverage": row_coverage,
        "cluster_bootstrap_mean_width": sum(cluster_widths) / outer_replicates,
        "row_bootstrap_mean_width": sum(row_widths) / outer_replicates,
        "cluster_coverage_mcse": math.sqrt(
            cluster_coverage * (1.0 - cluster_coverage) / outer_replicates
        ),
        "row_coverage_mcse": math.sqrt(
            row_coverage * (1.0 - row_coverage) / outer_replicates
        ),
        "zero_positive_outer_fraction": zero_positive / outer_replicates,
    }


def estimate_work(
    groups_values: Sequence[int],
    icc_count: int,
    outer_replicates: int,
    bootstrap_replicates: int,
) -> int:
    # Worst case per outer replicate: 16G cluster generation, then 17G for
    # each cluster-bootstrap replicate (G index draws + <=16G row visits),
    # plus 16G for each IID-row-bootstrap replicate (<=16G row draws).
    per_group = 16 + bootstrap_replicates * 33
    return sum(groups_values) * icc_count * outer_replicates * per_group


def parse_ints(value: str) -> tuple[int, ...]:
    return tuple(int(item.strip()) for item in value.split(",") if item.strip())


def parse_floats(value: str) -> tuple[float, ...]:
    return tuple(float(item.strip()) for item in value.split(",") if item.strip())


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--groups", default=",".join(map(str, DEFAULT_GROUPS)))
    parser.add_argument("--icc", default=",".join(map(str, DEFAULT_ICCS)))
    parser.add_argument("--prevalence", type=float, default=0.3)
    parser.add_argument("--association", type=float, default=0.6)
    parser.add_argument("--outer-replicates", type=int, default=100)
    parser.add_argument("--bootstrap-replicates", type=int, default=100)
    parser.add_argument("--seed", type=int, default=20261225)
    args = parser.parse_args()

    groups = parse_ints(args.groups)
    iccs = parse_floats(args.icc)
    if not groups or any(value < 2 for value in groups):
        parser.error("--groups must contain integers >= 2")
    if not iccs or any(not 0.0 <= value < 1.0 for value in iccs):
        parser.error("--icc values must be in [0, 1)")
    if args.outer_replicates < 2 or args.bootstrap_replicates < 2:
        parser.error("--replicate counts must be >= 2")
    try:
        validate_association(args.prevalence, args.association)
    except ValueError as error:
        parser.error(str(error))

    work = estimate_work(groups, len(iccs), args.outer_replicates, args.bootstrap_replicates)
    if work > MAX_WORK:
        parser.error(f"estimated work {work:,} exceeds safety cap {MAX_WORK:,}")

    results = []
    index = 0
    for group_count in groups:
        for icc in iccs:
            index += 1
            results.append(
                simulate_scenario(
                    groups=group_count,
                    icc=icc,
                    prevalence=args.prevalence,
                    association=args.association,
                    outer_replicates=args.outer_replicates,
                    bootstrap_replicates=args.bootstrap_replicates,
                    seed=args.seed + index,
                )
            )
    print(json.dumps({
        "study": "synthetic_informative_cluster_size_coverage_v1",
        "size_model": "P(size=16|p)=0.5+association*(p-prevalence); otherwise size=4",
        "results": results,
        "work_estimate": work,
        "limitations": [
            "Synthetic beta-binomial clusters only; no human-labelled corpus.",
            "The exact target is model-implied and does not validate a real annotation process.",
            "Cluster identities are assumed correct and independent.",
            "Percentile intervals are not guaranteed to have nominal coverage.",
            "Monte Carlo standard errors describe simulation noise only.",
        ],
    }, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
