#!/usr/bin/env python3
"""Bounded workload probe for dependency-path first-match lookup.

Synthetic only: models ReasoningEngine's selected-relation cap (up to 100
relations per visited claim, max 50 claims) and bounded path-pair probes.
"""
from __future__ import annotations

import argparse
import math
import platform
import statistics
import time
import tracemalloc
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Edge:
    id: str
    source_claim_id: str
    target_claim_id: str
    relation: str


def nearest_rank(samples: list[float], percentile: float) -> float:
    return sorted(samples)[math.ceil(percentile * len(samples)) - 1]


def measure(fn, iterations: int) -> tuple[float, float, float]:
    for _ in range(5):
        fn()
    samples = []
    for _ in range(iterations):
        start = time.perf_counter_ns()
        fn()
        samples.append((time.perf_counter_ns() - start) / 1_000_000)
    return statistics.median(samples), nearest_rank(samples, .95), nearest_rank(samples, .99)


def build_edges(count: int, scenario: str) -> tuple[list[Edge], list[tuple[str, str]]]:
    # Path pairs are unique and appear at the beginning, end, or not at all.
    pair_count = min(250, max(5, count // 10))
    pairs = [(f"path-{i}", f"path-{i+1}") for i in range(pair_count)]
    targets = [
        Edge(f"target-{i}", source, target, "depends_on")
        for i, (source, target) in enumerate(pairs)
    ]
    noise = [
        Edge(
            f"noise-{i}", f"noise-source-{i}", f"noise-target-{i}",
            ("depends_on", "supports", "contradicts")[i % 3],
        )
        for i in range(max(0, count - len(targets)))
    ]
    if scenario == "early-hit":
        edges = targets + noise
        queries = pairs
    elif scenario == "late-hit":
        edges = noise + targets
        queries = pairs
    elif scenario == "miss":
        edges = noise + targets
        queries = [(f"absent-{i}", f"absent-{i+1}") for i in range(pair_count)]
    elif scenario == "duplicate":
        duplicates = [
            Edge(f"duplicate-{edge.id}", edge.source_claim_id, edge.target_claim_id, "depends_on")
            for edge in targets
        ]
        edges = targets + noise + duplicates
        queries = pairs
    else:
        raise ValueError(scenario)
    return edges, queries


def linear(edges: list[Edge], pairs: list[tuple[str, str]]) -> list[str | None]:
    result = []
    for source, target in pairs:
        edge = next((
            item for item in edges
            if item.relation == "depends_on"
            and item.source_claim_id == source
            and item.target_claim_id == target
        ), None)
        result.append(edge.id if edge else None)
    return result


def build_index(edges: list[Edge]) -> dict[tuple[str, str], str]:
    index: dict[tuple[str, str], str] = {}
    for edge in edges:
        if edge.relation == "depends_on":
            index.setdefault((edge.source_claim_id, edge.target_claim_id), edge.id)
    return index


def indexed(index: dict[tuple[str, str], str], pairs: list[tuple[str, str]]) -> list[str | None]:
    return [index.get(pair) for pair in pairs]


def retained_index_bytes(edges: list[Edge]) -> tuple[int, int]:
    tracemalloc.start()
    before, _ = tracemalloc.get_traced_memory()
    index = build_index(edges)
    current, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    return len(index), current - before


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--iterations", type=int, default=50)
    parser.add_argument("--sizes", default="100,500,1500,5000")
    args = parser.parse_args()
    sizes = [int(item) for item in args.sizes.split(",")]
    if args.iterations < 1 or not sizes or any(size < 10 for size in sizes):
        parser.error("iterations must be positive and sizes must be >= 10")
    print(f"python={platform.python_version()} platform={platform.platform()}")
    print(f"iterations={args.iterations} sizes={sizes} percentile=nearest-rank")
    for size in sizes:
        for scenario in ("early-hit", "late-hit", "miss", "duplicate"):
            edges, pairs = build_edges(size, scenario)
            expected = linear(edges, pairs)
            index = build_index(edges)
            actual = indexed(index, pairs)
            assert actual == expected, (size, scenario, "output mismatch")
            if scenario == "duplicate":
                assert all(value is None or value.startswith("target-") for value in actual)
            build_ms = measure(lambda: build_index(edges), args.iterations)
            scan_ms = measure(lambda: linear(edges, pairs), args.iterations)
            lookup_ms = measure(lambda: indexed(index, pairs), args.iterations)
            combined_ms = tuple(a + b for a, b in zip(build_ms, lookup_ms))
            entries, memory = retained_index_bytes(edges)
            print(
                f"edges={len(edges):5} probes={len(pairs):3} scenario={scenario:10} "
                f"index_entries={entries:4} index_bytes={memory:8} "
                f"build_ms[p50/p95/p99]={build_ms[0]:.4f}/{build_ms[1]:.4f}/{build_ms[2]:.4f} "
                f"scan_ms={scan_ms[0]:.4f}/{scan_ms[1]:.4f}/{scan_ms[2]:.4f} "
                f"lookup_ms={lookup_ms[0]:.4f}/{lookup_ms[1]:.4f}/{lookup_ms[2]:.4f} "
                f"build+lookup_ms={combined_ms[0]:.4f}/{combined_ms[1]:.4f}/{combined_ms[2]:.4f} "
                f"equivalent=true"
            )


if __name__ == "__main__":
    main()
