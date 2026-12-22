#!/usr/bin/env python3
"""Measure aggregate retained/peak allocation for concurrently resident indexes.

Synthetic standard-library probe; fixtures are allocated before tracemalloc starts.
"""
from __future__ import annotations

import argparse
import gc
import platform
import statistics
import tracemalloc
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Edge:
    id: str
    source: str
    target: str
    relation: str


def fixture(edge_count: int, duplicate_percent: int) -> list[Edge]:
    dependency_count = edge_count * 3 // 4
    unique_pairs = max(1, dependency_count * (100 - duplicate_percent) // 100)
    return [
        Edge(
            f"edge-{i}",
            f"source-{i % unique_pairs}" if i < dependency_count else f"support-{i}",
            f"target-{i % unique_pairs}" if i < dependency_count else f"target-{i}",
            "depends_on" if i < dependency_count else "supports",
        )
        for i in range(edge_count)
    ]


def build_index(edges: list[Edge]) -> dict[tuple[str, str], str]:
    result: dict[tuple[str, str], str] = {}
    for edge in edges:
        if edge.relation == "depends_on":
            result.setdefault((edge.source, edge.target), edge.id)
    return result


def measure(edges: list[Edge], concurrency: int, repetitions: int) -> tuple[int, int, int]:
    retained: list[int] = []
    peaks: list[int] = []
    entries = 0
    for _ in range(repetitions):
        gc.collect()
        tracemalloc.start()
        baseline, _ = tracemalloc.get_traced_memory()
        tracemalloc.reset_peak()
        # Keep all request-local indexes alive together to model resident overlap.
        indexes = [build_index(edges) for _ in range(concurrency)]
        current, peak = tracemalloc.get_traced_memory()
        retained.append(current - baseline)
        peaks.append(peak - baseline)
        entries = len(indexes[0])
        assert all(len(index) == entries for index in indexes)
        del indexes
        tracemalloc.stop()
    return int(statistics.median(retained)), int(statistics.median(peaks)), entries


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--sizes", default="5000,20000,50000")
    parser.add_argument("--duplicates", default="0,50,90")
    parser.add_argument("--concurrency", default="1,2,4,8,16")
    parser.add_argument("--iterations", type=int, default=5)
    args = parser.parse_args()
    sizes = [int(value) for value in args.sizes.split(",")]
    duplicate_rates = [int(value) for value in args.duplicates.split(",")]
    levels = [int(value) for value in args.concurrency.split(",")]
    if args.iterations < 1 or any(size < 10 for size in sizes):
        parser.error("iterations must be positive and sizes must be >= 10")
    if any(rate < 0 or rate > 99 for rate in duplicate_rates):
        parser.error("duplicate percentages must be between 0 and 99")
    if any(level < 1 for level in levels):
        parser.error("concurrency levels must be positive")

    print(f"python={platform.python_version()} platform={platform.platform()} iterations={args.iterations}")
    print("rows,duplicates,concurrency,index_entries,retained_bytes,peak_bytes,bytes_per_request")
    for size in sizes:
        for duplicate_rate in duplicate_rates:
            edges = fixture(size, duplicate_rate)
            index = build_index(edges)
            dependencies = [edge for edge in edges if edge.relation == "depends_on"]
            for edge in dependencies[:8] + dependencies[-8:]:
                key = (edge.source, edge.target)
                first = next(
                    candidate.id
                    for candidate in edges
                    if candidate.relation == "depends_on"
                    and (candidate.source, candidate.target) == key
                )
                assert index[key] == first
            for level in levels:
                retained, peak, entries = measure(edges, level, args.iterations)
                print(f"{size},{duplicate_rate},{level},{entries},{retained},{peak},{retained / level:.2f}")


if __name__ == "__main__":
    main()
