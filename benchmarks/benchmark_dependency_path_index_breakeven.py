#!/usr/bin/env python3
"""Find synthetic break-even regions for dependency-path pair indexing.

This probe compares repeated first-match scans with build-once pair indexing.
It is intentionally synthetic and does not initialize the application.
"""
from __future__ import annotations

import argparse
import platform
import statistics
import time
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Edge:
    id: str
    source_claim_id: str
    target_claim_id: str
    relation: str


def fixture(candidate_count: int, probe_count: int, scenario: str):
    pairs = [(f"source-{i}", f"target-{i}") for i in range(probe_count)]
    targets = [
        Edge(f"target-edge-{i}", source, target, "depends_on")
        for i, (source, target) in enumerate(pairs)
    ]
    noise = [
        Edge(
            f"noise-{i}",
            f"noise-source-{i}",
            f"noise-target-{i}",
            ("depends_on", "supports", "contradicts")[i % 3],
        )
        for i in range(candidate_count - probe_count)
    ]
    if scenario in {"early-hit", "duplicate"}:
        edges = targets + noise
        queries = pairs
    elif scenario == "late-hit":
        edges = noise + targets
        queries = pairs
    elif scenario == "miss":
        edges = noise + targets
        queries = [
            (f"absent-source-{i}", f"absent-target-{i}")
            for i in range(probe_count)
        ]
    else:
        raise ValueError(scenario)

    if scenario == "duplicate":
        # The original edge must win, matching next() over insertion order.
        edges += [
            Edge(
                f"duplicate-{edge.id}",
                edge.source_claim_id,
                edge.target_claim_id,
                "depends_on",
            )
            for edge in targets
        ]
    return edges, queries


def linear(edges: list[Edge], queries: list[tuple[str, str]]) -> list[str | None]:
    result = []
    for source, target in queries:
        match = next(
            (
                edge
                for edge in edges
                if edge.relation == "depends_on"
                and edge.source_claim_id == source
                and edge.target_claim_id == target
            ),
            None,
        )
        result.append(match.id if match else None)
    return result


def indexed(edges: list[Edge], queries: list[tuple[str, str]]) -> list[str | None]:
    index: dict[tuple[str, str], str] = {}
    for edge in edges:
        if edge.relation == "depends_on":
            index.setdefault(
                (edge.source_claim_id, edge.target_claim_id), edge.id
            )
    return [index.get(pair) for pair in queries]


def median_ms(fn, iterations: int) -> float:
    for _ in range(5):
        fn()
    samples = []
    for _ in range(iterations):
        started = time.perf_counter_ns()
        fn()
        samples.append((time.perf_counter_ns() - started) / 1_000_000)
    return statistics.median(samples)


def parse_ints(value: str) -> list[int]:
    return [int(item) for item in value.split(",")]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--iterations", type=int, default=40)
    parser.add_argument("--sizes", default="100,500,1500,5000")
    parser.add_argument("--probes", default="1,2,5,10,20,50,100,150,250")
    args = parser.parse_args()
    sizes = parse_ints(args.sizes)
    probes = parse_ints(args.probes)
    if (
        args.iterations < 1
        or not sizes
        or not probes
        or any(size < 10 for size in sizes)
        or any(probe < 1 for probe in probes)
        or any(probe > max(sizes) for probe in probes)
    ):
        parser.error("iterations must be positive; require 10 <= sizes and 1 <= probes <= every size")

    scenarios = ("early-hit", "late-hit", "miss", "duplicate")
    print(
        f"python={platform.python_version()} platform={platform.platform()} "
        f"iterations={args.iterations}"
    )
    print("candidate_count,actual_edges,probes,scenario,linear_p50_ms,index_build_lookup_p50_ms,index_wins")
    rows: list[tuple[int, int, str, float, float]] = []
    for size in sizes:
        for probe_count in probes:
            if probe_count > size:
                continue
            for scenario in scenarios:
                edges, queries = fixture(size, probe_count, scenario)
                expected = linear(edges, queries)
                actual = indexed(edges, queries)
                assert actual == expected, (size, probe_count, scenario, "output mismatch")
                if scenario == "duplicate":
                    assert all(
                        value is None or value.startswith("target-edge-")
                        for value in actual
                    ), "duplicate lookup did not preserve first-match semantics"

                scan_ms = median_ms(lambda: linear(edges, queries), args.iterations)
                index_ms = median_ms(lambda: indexed(edges, queries), args.iterations)
                wins = index_ms < scan_ms
                rows.append((size, probe_count, scenario, scan_ms, index_ms))
                print(
                    f"{size},{len(edges)},{probe_count},{scenario},"
                    f"{scan_ms:.6f},{index_ms:.6f},{str(wins).lower()}"
                )

    print("\nfirst_observed_break_even_probes (sampled grid; not an interpolated threshold)")
    for size in sizes:
        for scenario in scenarios:
            wins = [
                probe_count
                for candidate_count, probe_count, observed, scan_ms, index_ms in rows
                if candidate_count == size and observed == scenario and index_ms < scan_ms
            ]
            print(f"size={size} scenario={scenario} first_win={min(wins) if wins else 'not-observed'}")


if __name__ == "__main__":
    main()
