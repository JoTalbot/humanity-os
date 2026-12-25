"""Synthetic study of informative source-cluster sizes and bootstrap coverage.

Research-only finite-population simulation; not a citation verifier or release gate.
"""
from __future__ import annotations

import argparse
import json
import math
import random
from collections.abc import Sequence

SIZE_PATTERN = (1, 2, 4, 8, 16)
ASSOCIATIONS = ("negative", "positive")
MAX_WORK = 100_000_000


def percentile(values: Sequence[float], probability: float) -> float:
    """Return a linearly interpolated percentile from ascending values."""
    if not values:
        raise ValueError("at least one value is required")
    if not 0.0 <= probability <= 1.0:
        raise ValueError("probability must be between zero and one")
    position = (len(values) - 1) * probability
    lower = math.floor(position)
    upper = min(lower + 1, len(values) - 1)
    fraction = position - lower
    return values[lower] * (1.0 - fraction) + values[upper] * fraction


def make_clusters(
    rng: random.Random,
    groups: int,
    prevalence: float,
    intraclass_correlation: float,
    association: str,
) -> list[tuple[int, int, float]]:
    """Return (positive_count, size, latent_probability) for each source."""
    if groups < 2:
        raise ValueError("groups must be at least two")
    if not 0.0 < prevalence < 1.0:
        raise ValueError("prevalence must be strictly between zero and one")
    if not 0.0 <= intraclass_correlation < 1.0:
        raise ValueError("intraclass correlation must be in [0, 1)")
    if association not in ASSOCIATIONS:
        raise ValueError(f"association must be one of {ASSOCIATIONS}")

    if intraclass_correlation == 0.0:
        probabilities = [prevalence] * groups
    else:
        concentration = (1.0 / intraclass_correlation) - 1.0
        alpha = prevalence * concentration
        beta = (1.0 - prevalence) * concentration
        probabilities = [rng.betavariate(alpha, beta) for _ in range(groups)]

    sizes = [SIZE_PATTERN[index % len(SIZE_PATTERN)] for index in range(groups)]
    ranked = sorted(probabilities)
    if association == "negative":
        ranked.reverse()
    assigned = sorted(zip(ranked, sizes, strict=True), key=lambda item: item[0])
    return [
        (sum(rng.random() < probability for _ in range(size)), size, probability)
        for probability, size in assigned
    ]


def estimate_prevalence(clusters: Sequence[tuple[int, int, float]]) -> float:
    """Return observed row-weighted prevalence."""
    total_rows = sum(size for _, size, _ in clusters)
    if total_rows <= 0:
        raise ValueError("clusters must contain at least one row")
    return sum(positives for positives, _, _ in clusters) / total_rows


def finite_population_truth(clusters: Sequence[tuple[int, int, float]]) -> float:
    """Return latent row-weighted prevalence for this finite set of sources."""
    total_rows = sum(size for _, size, _ in clusters)
    if total_rows <= 0:
        raise ValueError("clusters must contain at least one row")
    return sum(size * probability for _, size, probability in clusters) / total_rows


def cluster_bootstrap_interval(
    rng: random.Random,
    clusters: Sequence[tuple[int, int, float]],
    replicates: int,
) -> tuple[float, float]:
    """Resample independent source groups, retaining each group's full weight."""
    if not clusters:
        raise ValueError("at least one cluster is required")
    if replicates < 2:
        raise ValueError("at least two bootstrap replicates are required")
    estimates = []
    group_count = len(clusters)
    for _ in range(replicates):
        sample = [clusters[rng.randrange(group_count)] for _ in range(group_count)]
        estimates.append(estimate_prevalence(sample))
    estimates.sort()
    return percentile(estimates, 0.025), percentile(estimates, 0.975)


def row_bootstrap_interval(
    rng: random.Random,
    clusters: Sequence[tuple[int, int, float]],
    replicates: int,
) -> tuple[float, float]:
    """Resample rows IID; this intentionally ignores source dependence."""
    rows = [
        outcome
        for positives, size, _ in clusters
        for outcome in ([1] * positives + [0] * (size - positives))
    ]
    if not rows:
        raise ValueError("clusters must contain at least one row")
    if replicates < 2:
        raise ValueError("at least two bootstrap replicates are required")
    row_count = len(rows)
    estimates = [
        sum(rows[rng.randrange(row_count)] for _ in range(row_count)) / row_count
        for _ in range(replicates)
    ]
    estimates.sort()
    return percentile(estimates, 0.025), percentile(estimates, 0.975)


def simulate_scenario(
    *,
    groups: int,
    intraclass_correlation: float,
    association: str,
    outer_replicates: int,
    bootstrap_replicates: int,
    seed: int,
    prevalence: float = 0.3,
) -> dict[str, float | int | str]:
    """Measure conditional finite-population coverage and interval width."""
    if outer_replicates < 2:
        raise ValueError("outer_replicates must be at least two")
    if bootstrap_replicates < 2:
        raise ValueError("bootstrap_replicates must be at least two")

    rng = random.Random(seed)
    cluster_covered = 0
    row_covered = 0
    cluster_widths = []
    row_widths = []
    truths = []

    for _ in range(outer_replicates):
        clusters = make_clusters(
            rng, groups, prevalence, intraclass_correlation, association
        )
        truth = finite_population_truth(clusters)
        cluster_interval = cluster_bootstrap_interval(
            rng, clusters, bootstrap_replicates
        )
        row_interval = row_bootstrap_interval(rng, clusters, bootstrap_replicates)
        truths.append(truth)
        cluster_covered += int(cluster_interval[0] <= truth <= cluster_interval[1])
        row_covered += int(row_interval[0] <= truth <= row_interval[1])
        cluster_widths.append(cluster_interval[1] - cluster_interval[0])
        row_widths.append(row_interval[1] - row_interval[0])

    cluster_coverage = cluster_covered / outer_replicates
    row_coverage = row_covered / outer_replicates
    mean_truth = sum(truths) / outer_replicates
    return {
        "groups": groups,
        "intraclass_correlation": intraclass_correlation,
        "size_prevalence_association": association,
        "outer_replicates": outer_replicates,
        "bootstrap_replicates": bootstrap_replicates,
        "mean_finite_population_truth": mean_truth,
        "mean_truth_shift_from_cluster_mean": mean_truth - prevalence,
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
    }


def estimate_work(
    groups_values: Sequence[int],
    icc_count: int,
    association_count: int,
    outer_replicates: int,
    bootstrap_replicates: int,
) -> int:
    """Bound generated rows and both cluster/row bootstrap sampling work."""
    estimated_work = 0
    for group_count in groups_values:
        row_count = sum(
            SIZE_PATTERN[index % len(SIZE_PATTERN)] for index in range(group_count)
        )
        estimated_work += outer_replicates * (
            row_count + bootstrap_replicates * (group_count + row_count)
        )
    return estimated_work * icc_count * association_count


def parse_csv_ints(value: str) -> tuple[int, ...]:
    return tuple(int(item.strip()) for item in value.split(",") if item.strip())


def parse_csv_floats(value: str) -> tuple[float, ...]:
    return tuple(float(item.strip()) for item in value.split(",") if item.strip())


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--groups", default="10,20,40")
    parser.add_argument("--icc", default="0.1,0.3,0.6")
    parser.add_argument("--association", default="negative,positive")
    parser.add_argument("--outer-replicates", type=int, default=100)
    parser.add_argument("--bootstrap-replicates", type=int, default=200)
    parser.add_argument("--seed", type=int, default=20261225)
    args = parser.parse_args()

    groups_values = parse_csv_ints(args.groups)
    icc_values = parse_csv_floats(args.icc)
    associations = tuple(item.strip() for item in args.association.split(",") if item.strip())
    if not groups_values or any(value < 2 for value in groups_values):
        parser.error("--groups must contain integers >= 2")
    if not icc_values or any(not 0.0 <= value < 1.0 for value in icc_values):
        parser.error("--icc values must be in [0, 1)")
    if not associations or any(value not in ASSOCIATIONS for value in associations):
        parser.error(f"--association values must be in {ASSOCIATIONS}")
    if args.outer_replicates < 2 or args.bootstrap_replicates < 2:
        parser.error("replicate counts must be >= 2")

    estimated_work = estimate_work(
        groups_values,
        len(icc_values),
        len(associations),
        args.outer_replicates,
        args.bootstrap_replicates,
    )
    if estimated_work > MAX_WORK:
        parser.error(
            f"estimated work {estimated_work:,} exceeds safety cap {MAX_WORK:,}; "
            "reduce groups or replicate counts"
        )

    results = []
    scenario_index = 0
    for group_count in groups_values:
        for icc in icc_values:
            for association in associations:
                scenario_index += 1
                results.append(
                    simulate_scenario(
                        groups=group_count,
                        intraclass_correlation=icc,
                        association=association,
                        outer_replicates=args.outer_replicates,
                        bootstrap_replicates=args.bootstrap_replicates,
                        seed=args.seed + scenario_index,
                    )
                )

    print(
        json.dumps(
            {
                "study": "synthetic_informative_source_cluster_size_v1",
                "cluster_mean_prevalence": 0.3,
                "interval": "percentile 95%",
                "scenario_count": len(results),
                "estimated_work": estimated_work,
                "results": results,
                "limitations": [
                    "Synthetic beta-binomial clusters; no human-labelled or private data.",
                    "Source clusters are assumed correctly identified and independent.",
                    "Informative sizes are induced by rank assignment, not estimated "
                    "from real data.",
                    "Coverage targets the finite-population row-weighted latent "
                    "prevalence per scenario.",
                    "Percentile intervals are not guaranteed to have nominal coverage.",
                    "Monte Carlo standard errors describe simulation noise only.",
                    "This study does not validate semantic entailment or production behavior.",
                ],
            },
            indent=2,
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    main()
