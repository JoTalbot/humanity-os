#!/usr/bin/env python3
"""Measure retained and peak Python allocation for a first-match dependency index.

Synthetic standard-library probe only; it does not initialize the application.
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
    source_claim_id: str
    target_claim_id: str
    relation: str


def fixture(edge_count: int, duplicate_percent: int) -> list[Edge]:
    dependency_count = edge_count * 3 // 4
    unique_pairs = max(1, dependency_count * (100 - duplicate_percent) // 100)
    edges: list[Edge] = []
    for index in range(edge_count):
        if index < dependency_count:
            pair = index % unique_pairs
            edges.append(
                Edge(f"edge-{index}", f"source-{pair}", f"target-{pair}", "depends_on")
            )
        else:
            edges.append(
                Edge(f"edge-{index}", f"support-{index}", f"target-{index}", "supports")
            )
    return edges


def linear_first_match(edges: list[Edge], pair: tuple[str, str]) -> str | None:
    match = next(
        (
            edge
            for edge in edges
            if edge.relation == "depends_on"
            and (edge.source_claim_id, edge.target_claim_id) == pair
        ),
        None,
    )
    return match.id if match else None


def build_index(edges: list[Edge]) -> dict[tuple[str, str], str]:
    index: dict[tuple[str, str], str] = {}
    for edge in edges:
        if edge.relation == "depends_on":
            index.setdefault((edge.source_claim_id, edge.target_claim_id), edge.id)
    return index


def measure(edges: list[Edge], repetitions: int) -> tuple[int, int, int]:
    retained_samples: list[int] = []
    peak_samples: list[int] = []
    entry_counts: list[int] = []
    for _ in range(repetitions):
        gc.collect()
        tracemalloc.start()
        baseline, _ = tracemalloc.get_traced_memory()
        tracemalloc.reset_peak()
        index = build_index(edges)
        current, peak = tracemalloc.get_traced_memory()
        retained_samples.append(current - baseline)
        peak_samples.append(peak - baseline)
        entry_counts.append(len(index))
        del index
        tracemalloc.stop()
    return (
        int(statistics.median(retained_samples)),
        int(statistics.median(peak_samples)),
        entry_counts[0],
    )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--sizes", default="100,500,1500,5000,20000,50000")
    parser.add_argument("--duplicates", default="0,50,90")
    parser.add_argument("--iterations", type=int, default=9)
    args = parser.parse_args()
    sizes = [int(value) for value in args.sizes.split(",")]
    duplicate_rates = [int(value) for value in args.duplicates.split(",")]
    if args.iterations < 1 or any(size < 10 for size in sizes):
        parser.error("iterations must be positive and sizes must be >= 10")
    if any(rate < 0 or rate > 99 for rate in duplicate_rates):
        parser.error("duplicate percentages must be between 0 and 99")

    print(
        f"python={platform.python_version()} platform={platform.platform()} "
        f"iterations={args.iterations}"
    )
    print(
        "edge_count,duplicate_percent,dependency_edges,index_entries,"
        "retained_bytes,peak_bytes,retained_bytes_per_entry"
    )
    for size in sizes:
        for duplicate_rate in duplicate_rates:
            edges = fixture(size, duplicate_rate)
            index = build_index(edges)
            # Keep the equivalence check bounded: full linear lookup for every
            # edge would make this validation quadratic at the largest sizes.
            dependencies = [edge for edge in edges if edge.relation == "depends_on"]
            sample = dependencies[:16] + dependencies[-16:]
            for edge in sample:
                pair = (edge.source_claim_id, edge.target_claim_id)
                assert index[pair] == linear_first_match(edges, pair)
            retained, peak, entries = measure(edges, args.iterations)
            per_entry = retained / entries if entries else 0.0
            print(
                f"{size},{duplicate_rate},{size * 3 // 4},{entries},"
                f"{retained},{peak},{per_entry:.2f}"
            )


if __name__ == "__main__":
    main()
