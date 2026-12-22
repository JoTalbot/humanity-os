#!/usr/bin/env python3
"""Deterministic differential/property checks for dependency-path lookup."""
from __future__ import annotations

import random

from benchmark_dependency_path_lookup_matrix import (
    Edge,
    nearest_rank,
    resolve_with_index,
    resolve_with_linear_scan,
)


def check_percentiles() -> None:
    samples = [float(value) for value in range(1, 21)]
    assert nearest_rank(samples, 0.50) == 10.0
    assert nearest_rank(samples, 0.95) == 19.0
    assert nearest_rank(samples, 0.99) == 20.0
    assert nearest_rank([3.0], 0.95) == 3.0
    for invalid in (0.0, -0.1, 1.01):
        try:
            nearest_rank(samples, invalid)
        except ValueError:
            pass
        else:
            raise AssertionError(f"accepted invalid percentile {invalid}")
    try:
        nearest_rank([], 0.95)
    except ValueError:
        pass
    else:
        raise AssertionError("accepted empty sample set")


def check_randomized_equivalence(cases: int = 500) -> None:
    rng = random.Random(20261222)
    relations = ("depends_on", "supports", "contradicts")
    for case in range(cases):
        path_count = rng.randint(1, 12)
        paths = [
            [f"case-{case}-path-{path}-node-{node}" for node in range(rng.randint(2, 7))]
            for path in range(path_count)
        ]
        edges: list[Edge] = []
        for edge_number in range(rng.randint(0, 350)):
            if rng.random() < 0.55:
                path = rng.choice(paths)
                source, target = rng.choice(list(zip(path, path[1:])))
            else:
                source = f"noise-source-{rng.randrange(40)}"
                target = f"noise-target-{rng.randrange(40)}"
            edges.append(
                Edge(
                    f"case-{case}-edge-{edge_number}",
                    source,
                    target,
                    rng.choice(relations),
                )
            )
        rng.shuffle(edges)
        expected = resolve_with_linear_scan(edges, paths)
        actual = resolve_with_index(edges, paths)
        assert actual == expected, f"output mismatch in randomized case {case}"


def main() -> None:
    check_percentiles()
    check_randomized_equivalence()
    print("PASS: nearest-rank boundaries and 500 deterministic differential cases")


if __name__ == "__main__":
    main()
