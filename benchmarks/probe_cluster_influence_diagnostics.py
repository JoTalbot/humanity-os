"""Synthetic diagnostics for cluster-size concentration and leave-one-cluster-out influence.

This is a research-only, standard-library probe. It does not estimate uncertainty or
replace a cluster bootstrap.
"""
from __future__ import annotations

import json
from collections.abc import Sequence


def summarize_clusters(rows: Sequence[tuple[int, int]]) -> dict[str, object]:
    """Summarize pooled outcomes and how strongly cluster sizes concentrate weight.

    Each row is (successes, observations). At least two non-empty clusters are
    required. The pooled estimate weights observations, not clusters equally.
    """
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

    total_successes = sum(successes)
    total_observations = sum(sizes)
    estimate = total_successes / total_observations
    weights = [size / total_observations for size in sizes]
    effective_cluster_count = 1.0 / sum(weight * weight for weight in weights)
    leave_one_out = [
        (total_successes - cluster_successes) / (total_observations - cluster_size)
        for cluster_successes, cluster_size in zip(successes, sizes, strict=True)
    ]
    max_leave_one_out_shift = max(abs(value - estimate) for value in leave_one_out)

    return {
        "cluster_count": len(rows),
        "observation_count": total_observations,
        "pooled_rate": estimate,
        "effective_cluster_count_kish": effective_cluster_count,
        "largest_cluster_weight": max(weights),
        "max_leave_one_cluster_out_shift": max_leave_one_out_shift,
        "leave_one_cluster_out_rates": leave_one_out,
        "warnings": [
            warning
            for warning, triggered in (
                ("few_effective_clusters", effective_cluster_count < 10.0 - 1e-9),
                ("dominant_cluster_weight", max(weights) > 0.20),
            )
            if triggered
        ],
    }


def main() -> None:
    scenarios = {
        "balanced": [(8, 10)] * 10,
        "one_dominant_cluster": [(1, 2)] * 9 + [(90, 1000)],
    }
    report = {name: summarize_clusters(rows) for name, rows in scenarios.items()}
    print(json.dumps(report, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
