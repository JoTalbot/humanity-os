"""Synthetic coverage study for source-lineage cluster bootstrap intervals.

This is a methodology probe, not a citation verifier or release gate.
"""
from __future__ import annotations

import argparse
import json
import math
import random
from collections.abc import Sequence

DEFAULT_GROUPS = (5, 10, 20, 40)
DEFAULT_ICCS = (0.0, 0.1, 0.3, 0.6)
DEFAULT_PREVALENCES = (0.3,)
SIZE_MODES = ("balanced", "unequal")
MAX_WORK = 100_000_000


def percentile(sorted_values: Sequence[float], probability: float) -> float:
    """Return a linearly interpolated percentile from ascending values."""
    if not sorted_values:
        raise ValueError("at least one value is required")
    if not 0.0 <= probability <= 1.0:
        raise ValueError("probability must be between zero and one")
    position = (len(sorted_values) - 1) * probability
    lower = math.floor(position)
    upper = min(lower + 1, len(sorted_values) - 1)
    fraction = position - lower
    return sorted_values[lower] * (1.0 - fraction) + sorted_values[upper] * fraction


def make_clusters(
    rng: random.Random,
    groups: int,
    prevalence: float,
    intraclass_correlation: float,
    size_mode: str,
) -> list[tuple[int, int]]:
    """Generate (positive_count, row_count) clusters under a beta-binomial model."""
    if groups < 2:
        raise ValueError("groups must be at least two")
    if not 0.0 < prevalence < 1.0:
        raise ValueError("prevalence must be strictly between zero and one")
    if not 0.0 <= intraclass_correlation < 1.0:
        raise ValueError("intraclass correlation must be in [0, 1)")
    if size_mode not in SIZE_MODES:
        raise ValueError(f"size_mode must be one of {SIZE_MODES}")

    sizes = (
        [8] * groups
        if size_mode == "balanced"
        else [((1, 2, 4, 8, 16)[index % 5]) for index in range(groups)]
    )
    if intraclass_correlation == 0.0:
        probabilities = [prevalence] * groups
    else:
        concentration = (1.0 / intraclass_correlation) - 1.0
        alpha = prevalence * concentration
        beta = (1.0 - prevalence) * concentration
        probabilities = [rng.betavariate(alpha, beta) for _ in range(groups)]

    return [
        (sum(rng.random() < probability for _ in range(size)), size)
        for probability, size in zip(probabilities, sizes, strict=True)
    ]


def estimate_prevalence(clusters: Sequence[tuple[int, int]]) -> float:
    """Estimate row-weighted prevalence from cluster sufficient statistics."""
    total_rows = sum(size for _, size in clusters)
    if total_rows <= 0:
        raise ValueError("clusters must contain at least one row")
    return sum(positives for positives, _ in clusters) / total_rows


def cluster_bootstrap_interval(
    rng: random.Random,
    clusters: Sequence[tuple[int, int]],
    replicates: int,
) -> tuple[float, float]:
    """Resample independent source groups, retaining all rows within each draw."""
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
    clusters: Sequence[tuple[int, int]],
    replicates: int,
) -> tuple[float, float]:
    """IID-row bootstrap comparator; intentionally ignores cluster dependence."""
    rows = [
        outcome
        for positives, size in clusters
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
    size_mode: str,
    outer_replicates: int,
    bootstrap_replicates: int,
    seed: int,
    prevalence: float = 0.3,
) -> dict[str, float | int | str]:
    """Estimate empirical 95% interval coverage and mean width for both methods."""
    if outer_replicates < 2:
        raise ValueError("outer_replicates must be at least two")
    if bootstrap_replicates < 2:
        raise ValueError("bootstrap_replicates must be at least two")

    rng = random.Random(seed)
    cluster_covered = 0
    row_covered = 0
    cluster_widths = []
    row_widths = []

    for _ in range(outer_replicates):
        clusters = make_clusters(
            rng, groups, prevalence, intraclass_correlation, size_mode
        )
        cluster_interval = cluster_bootstrap_interval(
            rng, clusters, bootstrap_replicates
        )
        row_interval = row_bootstrap_interval(rng, clusters, bootstrap_replicates)
        cluster_covered += int(cluster_interval[0] <= prevalence <= cluster_interval[1])
        row_covered += int(row_interval[0] <= prevalence <= row_interval[1])
        cluster_widths.append(cluster_interval[1] - cluster_interval[0])
        row_widths.append(row_interval[1] - row_interval[0])

    cluster_coverage = cluster_covered / outer_replicates
    row_coverage = row_covered / outer_replicates
    return {
        "groups": groups,
        "intraclass_correlation": intraclass_correlation,
        "size_mode": size_mode,
        "prevalence": prevalence,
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
    }


def estimate_work(
    groups_values: Sequence[int],
    icc_count: int,
    outer_replicates: int,
    bootstrap_replicates: int,
    prevalence_count: int = 1,
) -> int:
    """Conservatively count generated outcomes and bootstrap draws.

    Generation happens once per outer replicate, not once per bootstrap draw.
    Each bootstrap replicate samples both whole groups and individual rows for
    the scenario's cluster-size mode.
    """
    unequal_pattern = (1, 2, 4, 8, 16)
    estimated_work = 0
    for group_count in groups_values:
        unequal_rows = sum(
            unequal_pattern[index % len(unequal_pattern)]
            for index in range(group_count)
        )
        for row_count in (group_count * 8, unequal_rows):
            estimated_work += outer_replicates * (
                row_count + bootstrap_replicates * (group_count + row_count)
            )
    return estimated_work * icc_count * prevalence_count


def parse_csv_ints(value: str) -> tuple[int, ...]:
    return tuple(int(item.strip()) for item in value.split(",") if item.strip())


def parse_csv_floats(value: str) -> tuple[float, ...]:
    return tuple(float(item.strip()) for item in value.split(",") if item.strip())


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--groups", default=",".join(map(str, DEFAULT_GROUPS)))
    parser.add_argument("--icc", default=",".join(map(str, DEFAULT_ICCS)))
    parser.add_argument("--prevalence", default=",".join(map(str, DEFAULT_PREVALENCES)))
    parser.add_argument("--outer-replicates", type=int, default=100)
    parser.add_argument("--bootstrap-replicates", type=int, default=200)
    parser.add_argument("--seed", type=int, default=20261225)
    args = parser.parse_args()

    groups_values = parse_csv_ints(args.groups)
    icc_values = parse_csv_floats(args.icc)
    prevalence_values = parse_csv_floats(args.prevalence)
    if not groups_values or any(value < 2 for value in groups_values):
        parser.error("--groups must contain integers >= 2")
    if not icc_values or any(not 0.0 <= value < 1.0 for value in icc_values):
        parser.error("--icc values must be in [0, 1)")
    if not prevalence_values or any(not 0.0 < value < 1.0 for value in prevalence_values):
        parser.error("--prevalence values must be strictly between 0 and 1")
    if args.outer_replicates < 2 or args.bootstrap_replicates < 2:
        parser.error("replicate counts must be >= 2")

    estimated_work = estimate_work(
        groups_values,
        len(icc_values),
        args.outer_replicates,
        args.bootstrap_replicates,
        len(prevalence_values),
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
            for prevalence in prevalence_values:
                for size_mode in SIZE_MODES:
                    scenario_index += 1
                    results.append(
                        simulate_scenario(
                            groups=group_count,
                            intraclass_correlation=icc,
                            size_mode=size_mode,
                            outer_replicates=args.outer_replicates,
                            bootstrap_replicates=args.bootstrap_replicates,
                            seed=args.seed + scenario_index,
                            prevalence=prevalence,
                        )
                    )

    print(
        json.dumps(
            {
                "study": "synthetic_source_lineage_cluster_bootstrap_coverage_v2",
                "prevalence_values": list(prevalence_values),
                "interval": "percentile 95%",
                "scenario_count": len(results),
                "results": results,
                "limitations": [
                    "Synthetic beta-binomial clusters; no human-labelled or private data.",
                    "Cluster identities are assumed correct and clusters independent.",
                    "Cluster size is independent of latent prevalence in this design.",
                    "Percentile intervals are not guaranteed to have nominal coverage.",
                    "Monte Carlo standard errors describe simulation noise, not dataset uncertainty.",
                    "This study does not validate semantic entailment or production behavior.",
                ],
            },
            indent=2,
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    main()
