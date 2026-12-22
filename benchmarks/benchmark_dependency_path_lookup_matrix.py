#!/usr/bin/env python3
"""Compare repeated dependency-edge scans with a first-match pair index.

Synthetic algorithm probe only; it does not initialize the application or SQLite.
"""
from __future__ import annotations

import argparse
import math
import platform
import statistics
import time
from dataclasses import dataclass


@dataclass(frozen=True)
class Edge:
    id: str
    source_claim_id: str
    target_claim_id: str
    relation: str


SCENARIOS = ("early-hit", "late-hit", "miss", "duplicate", "mixed-relation")


def build_fixture(noise_edges: int, path_count: int, path_length: int, scenario: str):
    paths = [
        [f"path-{path_index}-claim-{node}" for node in range(path_length)]
        for path_index in range(path_count)
    ]
    targets = [
        Edge(f"target-{i}", source, target, "depends_on")
        for i, (source, target) in enumerate(
            (pair for path in paths for pair in zip(path, path[1:]))
        )
    ]
    noise = [
        Edge(
            f"noise-{i}",
            f"noise-source-{i}",
            f"noise-target-{i}",
            "depends_on" if i % 3 == 0 else ("supports" if i % 3 == 1 else "contradicts"),
        )
        for i in range(noise_edges)
    ]

    if scenario == "early-hit":
        edges = targets + noise
    elif scenario == "late-hit":
        edges = noise + targets
    elif scenario == "miss":
        edges = noise
    elif scenario == "duplicate":
        duplicates = [
            Edge(f"duplicate-{edge.id}", edge.source_claim_id, edge.target_claim_id, "depends_on")
            for edge in targets
        ]
        edges = targets + noise + duplicates
    elif scenario == "mixed-relation":
        decoys = [
            Edge(f"decoy-{edge.id}", edge.source_claim_id, edge.target_claim_id, "supports")
            for edge in targets
        ]
        edges = noise + decoys + targets
    else:
        raise ValueError(f"unknown scenario: {scenario}")
    return edges, paths


def resolve_with_linear_scan(edges: list[Edge], paths: list[list[str]]):
    resolved = []
    for path in paths:
        relation_ids: list[str] = []
        for source_id, target_id in zip(path, path[1:]):
            dependency = next(
                (
                    edge for edge in edges
                    if edge.relation == "depends_on"
                    and edge.source_claim_id == source_id
                    and edge.target_claim_id == target_id
                ),
                None,
            )
            if dependency is None:
                break
            relation_ids.append(dependency.id)
        else:
            if relation_ids:
                resolved.append((tuple(path), tuple(relation_ids)))
    return resolved


def resolve_with_index(edges: list[Edge], paths: list[list[str]]):
    by_pair: dict[tuple[str, str], str] = {}
    for edge in edges:
        if edge.relation == "depends_on":
            by_pair.setdefault((edge.source_claim_id, edge.target_claim_id), edge.id)

    resolved = []
    for path in paths:
        relation_ids: list[str] = []
        for source_id, target_id in zip(path, path[1:]):
            dependency_id = by_pair.get((source_id, target_id))
            if dependency_id is None:
                break
            relation_ids.append(dependency_id)
        else:
            if relation_ids:
                resolved.append((tuple(path), tuple(relation_ids)))
    return resolved


def nearest_rank(samples: list[float], percentile: float) -> float:
    """Return the nearest-rank percentile (ceil(p*n), 1-based)."""
    if not samples:
        raise ValueError("samples must not be empty")
    if not 0 < percentile <= 1:
        raise ValueError("percentile must be in (0, 1]")
    ordered = sorted(samples)
    return ordered[math.ceil(percentile * len(ordered)) - 1]


def measure(function, iterations: int) -> tuple[float, float, float]:
    for _ in range(5):
        function()
    samples = []
    for _ in range(iterations):
        started = time.perf_counter_ns()
        function()
        samples.append((time.perf_counter_ns() - started) / 1_000_000)
    return statistics.median(samples), nearest_rank(samples, 0.95), nearest_rank(samples, 0.99)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--iterations", type=int, default=100)
    parser.add_argument("--noise-edges", type=int, default=4_800)
    parser.add_argument("--paths", type=int, default=50)
    parser.add_argument("--path-length", type=int, default=5)
    args = parser.parse_args()
    if args.iterations < 1 or args.noise_edges < 0 or args.paths < 1 or args.path_length < 2:
        parser.error("iterations/paths must be positive, noise-edges non-negative, path-length >= 2")

    print(f"python={platform.python_version()} platform={platform.platform()}")
    print(
        f"iterations={args.iterations} noise_edges={args.noise_edges} "
        f"paths={args.paths} path_length={args.path_length} percentile=nearest-rank"
    )
    for scenario in SCENARIOS:
        edges, paths = build_fixture(args.noise_edges, args.paths, args.path_length, scenario)
        expected = resolve_with_linear_scan(edges, paths)
        actual = resolve_with_index(edges, paths)
        assert actual == expected, f"{scenario}: indexed lookup changed output"
        if scenario == "duplicate":
            assert all(
                relation_id.startswith("target-")
                for _, relation_ids in actual
                for relation_id in relation_ids
            ), "duplicate scenario did not preserve first-match semantics"
        linear = measure(lambda: resolve_with_linear_scan(edges, paths), args.iterations)
        indexed = measure(lambda: resolve_with_index(edges, paths), args.iterations)
        speedups = tuple(a / b for a, b in zip(linear, indexed))
        print(
            f"{scenario:15} edges={len(edges):5} resolved_paths={len(actual):3} "
            f"equivalent=true linear_ms[p50/p95/p99]={linear[0]:.3f}/{linear[1]:.3f}/{linear[2]:.3f} "
            f"indexed_ms[p50/p95/p99]={indexed[0]:.3f}/{indexed[1]:.3f}/{indexed[2]:.3f} "
            f"speedup[p50/p95/p99]={speedups[0]:.1f}x/{speedups[1]:.1f}x/{speedups[2]:.1f}x"
        )


if __name__ == "__main__":
    main()
