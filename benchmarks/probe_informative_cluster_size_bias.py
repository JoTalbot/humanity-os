"""Synthetic diagnostics for informative cluster-size weighting effects.

Research-only: contrasts observation-weighted and equal-cluster estimands.
"""
from __future__ import annotations

import json
from collections.abc import Sequence


def summarize_estimands(rows: Sequence[tuple[int, int]]) -> dict[str, object]:
    """Compare pooled and equal-cluster rates for (successes, observations) rows."""
    if isinstance(rows, (str, bytes)) or len(rows) < 2:
        raise ValueError("at least two cluster rows are required")

    successes: list[int] = []
    sizes: list[int] = []
    for index, row in enumerate(rows):
        if not isinstance(row, tuple) or len(row) != 2:
            raise ValueError(f"cluster row {index} must be a (successes, observations) tuple")
        success_count, size = row
        if (
            isinstance(success_count, bool)
            or not isinstance(success_count, int)
            or isinstance(size, bool)
            or not isinstance(size, int)
        ):
            raise TypeError(f"cluster row {index} values must be integers")
        if size <= 0 or success_count < 0 or success_count > size:
            raise ValueError(f"cluster row {index} has invalid counts")
        successes.append(success_count)
        sizes.append(size)

    rates = [success_count / size for success_count, size in zip(successes, sizes, strict=True)]
    total_size = sum(sizes)
    observation_weighted_rate = sum(successes) / total_size
    equal_cluster_rate = sum(rates) / len(rates)
    mean_size = total_size / len(sizes)
    mean_rate = equal_cluster_rate
    size_rate_covariance = sum(
        (size - mean_size) * (rate - mean_rate)
        for size, rate in zip(sizes, rates, strict=True)
    ) / len(rates)
    size_variance = sum((size - mean_size) ** 2 for size in sizes) / len(sizes)
    rate_variance = sum((rate - mean_rate) ** 2 for rate in rates) / len(rates)
    if size_variance == 0.0 or rate_variance == 0.0:
        size_rate_correlation = None
    else:
        size_rate_correlation = size_rate_covariance / (size_variance * rate_variance) ** 0.5

    return {
        "cluster_count": len(rows),
        "observation_count": total_size,
        "observation_weighted_rate": observation_weighted_rate,
        "equal_cluster_rate": equal_cluster_rate,
        "estimand_gap_observation_minus_cluster": observation_weighted_rate - equal_cluster_rate,
        "size_rate_covariance": size_rate_covariance,
        "size_rate_correlation": size_rate_correlation,
    }


def main() -> None:
    scenarios = {
        "balanced_sizes": [(1, 10), (5, 10), (9, 10)],
        "larger_clusters_have_higher_rates": [(1, 10), (5, 20), (90, 100)],
        "larger_clusters_have_lower_rates": [(9, 10), (5, 20), (10, 100)],
    }
    report = {name: summarize_estimands(rows) for name, rows in scenarios.items()}
    print(json.dumps(report, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
