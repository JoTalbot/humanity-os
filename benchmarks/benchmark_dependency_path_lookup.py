#!/usr/bin/env python3
"""Microbenchmark the declared-dependency path lookup used by ReasoningEngine.

This is a synthetic algorithm probe, not a production application benchmark.
It compares the current repeated linear scan with an insertion-order-preserving
index and asserts identical output before collecting timings.
"""
from __future__ import annotations

import argparse
from itertools import pairwise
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


def build_fixture(noise_edges: int = 4_800, path_count: int = 50, path_length: int = 5):
    edges = [
        Edge(f"noise-{i}", f"noise-source-{i}", f"noise-target-{i}", "depends_on")
        for i in range(noise_edges)
    ]
    paths: list[list[str]] = []
    for path_index in range(path_count):
        path = [f"path-{path_index}-claim-{node}" for node in range(path_length)]
        paths.append(path)
        for source, target in pairwise(path):
            edge_id = f"target-{len(edges)}"
            edges.append(Edge(edge_id, source, target, "depends_on"))
    return edges, paths


def resolve_with_linear_scan(edges: list[Edge], paths: list[list[str]]):
    """Mirror the current next(... for edge in selected_relations.values()) lookup."""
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
    """Build a first-match index, preserving linear-scan duplicate semantics."""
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


def measure(function, iterations: int) -> tuple[float, float]:
    for _ in range(10):
        function()
    samples = []
    for _ in range(iterations):
        started = time.perf_counter_ns()
        function()
        samples.append((time.perf_counter_ns() - started) / 1_000_000)
    samples.sort()
    p50 = statistics.median(samples)
    p95 = samples[int(0.95 * (len(samples) - 1))]
    return p50, p95


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--iterations", type=int, default=200)
    parser.add_argument("--noise-edges", type=int, default=4_800)
    parser.add_argument("--paths", type=int, default=50)
    parser.add_argument("--path-length", type=int, default=5)
    args = parser.parse_args()
    if args.iterations < 1 or args.noise_edges < 0 or args.paths < 1 or args.path_length < 2:
        parser.error("iterations/paths must be positive, noise-edges non-negative, path-length >= 2")

    edges, paths = build_fixture(args.noise_edges, args.paths, args.path_length)
    expected = resolve_with_linear_scan(edges, paths)
    actual = resolve_with_index(edges, paths)
    assert actual == expected, "indexed lookup changed dependency-path output"

    linear = measure(lambda: resolve_with_linear_scan(edges, paths), args.iterations)
    indexed = measure(lambda: resolve_with_index(edges, paths), args.iterations)
    print(f"python={platform.python_version()} platform={platform.platform()}")
    print(
        f"edges={len(edges)} paths={len(paths)} path_length={args.path_length} "
        f"iterations={args.iterations} equivalent=true"
    )
    print(f"linear_scan_ms p50={linear[0]:.3f} p95={linear[1]:.3f}")
    print(f"indexed_ms     p50={indexed[0]:.3f} p95={indexed[1]:.3f}")
    print(f"speedup        p50={linear[0] / indexed[0]:.1f}x p95={linear[1] / indexed[1]:.1f}x")


if __name__ == "__main__":
    main()
