#!/usr/bin/env python3
"""Measure dependency-index construction versus reuse across repeated path queries.

Synthetic standard-library-only probe; it does not import the application or SQLite.
"""
from __future__ import annotations

import argparse
import math
import statistics
import time
from dataclasses import dataclass


@dataclass(frozen=True)
class Edge:
    id: str
    source: str
    target: str
    relation: str = "depends_on"


def fixture(edge_count: int, path_count: int, path_length: int):
    paths = [
        [f"p{p}-n{n}" for n in range(path_length)]
        for p in range(path_count)
    ]
    targets = [
        Edge(f"target-{p}-{n}", path[n], path[n + 1])
        for p, path in enumerate(paths)
        for n in range(path_length - 1)
    ]
    noise = [
        Edge(f"noise-{i}", f"noise-s-{i}", f"noise-t-{i}",
             ("depends_on", "supports", "contradicts")[i % 3])
        for i in range(edge_count)
    ]
    # Put target edges last: a deliberately scan-unfriendly but deterministic fixture.
    return noise + targets, paths


def linear(edges: list[Edge], paths: list[list[str]]):
    output = []
    for path in paths:
        ids = []
        for source, target in zip(path, path[1:]):
            match = next((edge for edge in edges
                          if edge.relation == "depends_on"
                          and edge.source == source and edge.target == target), None)
            if match is None:
                break
            ids.append(match.id)
        else:
            if ids:
                output.append((tuple(path), tuple(ids)))
    return output


def build_index(edges: list[Edge]) -> dict[tuple[str, str], str]:
    index: dict[tuple[str, str], str] = {}
    for edge in edges:
        if edge.relation == "depends_on":
            index.setdefault((edge.source, edge.target), edge.id)
    return index


def indexed(index: dict[tuple[str, str], str], paths: list[list[str]]):
    output = []
    for path in paths:
        ids = []
        for source, target in zip(path, path[1:]):
            edge_id = index.get((source, target))
            if edge_id is None:
                break
            ids.append(edge_id)
        else:
            if ids:
                output.append((tuple(path), tuple(ids)))
    return output


def percentile(samples: list[float], p: float) -> float:
    if not samples or not 0 < p <= 1:
        raise ValueError("samples must be non-empty and p must be in (0, 1]")
    return sorted(samples)[math.ceil(p * len(samples)) - 1]


def timed(call, iterations: int) -> tuple[float, float]:
    for _ in range(3):
        call()
    samples = []
    for _ in range(iterations):
        start = time.perf_counter_ns()
        call()
        samples.append((time.perf_counter_ns() - start) / 1_000_000)
    return statistics.median(samples), percentile(samples, 0.95)


def run_case(edge_count: int, path_count: int, path_length: int,
             requests: int, iterations: int):
    edges, paths = fixture(edge_count, path_count, path_length)
    expected = linear(edges, paths)
    index = build_index(edges)
    assert indexed(index, paths) == expected

    def repeated_linear():
        for _ in range(requests):
            linear(edges, paths)

    def build_once_reuse():
        shared_index = build_index(edges)
        for _ in range(requests):
            indexed(shared_index, paths)

    def rebuild_each_request():
        for _ in range(requests):
            indexed(build_index(edges), paths)

    linear_ms = timed(repeated_linear, iterations)
    reuse_ms = timed(build_once_reuse, iterations)
    rebuild_ms = timed(rebuild_each_request, iterations)
    return linear_ms, reuse_ms, rebuild_ms


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--iterations", type=int, default=30)
    parser.add_argument("--edge-counts", default="1000,5000")
    parser.add_argument("--path-counts", default="1,10,50")
    parser.add_argument("--requests", default="1,8,32")
    parser.add_argument("--path-length", type=int, default=5)
    args = parser.parse_args()
    if args.iterations < 1 or args.path_length < 2:
        parser.error("iterations must be positive and path-length must be >= 2")
    edge_counts = [int(v) for v in args.edge_counts.split(",")]
    path_counts = [int(v) for v in args.path_counts.split(",")]
    request_counts = [int(v) for v in args.requests.split(",")]
    if any(v < 0 for v in edge_counts) or any(v < 1 for v in path_counts + request_counts):
        parser.error("edge counts must be non-negative; path/request counts must be positive")

    print("edges paths requests | linear p50/p95 ms | index-once p50/p95 ms | rebuild p50/p95 ms")
    for edges in edge_counts:
        for paths in path_counts:
            for requests in request_counts:
                linear_ms, reuse_ms, rebuild_ms = run_case(
                    edges, paths, args.path_length, requests, args.iterations
                )
                print(
                    f"{edges:5} {paths:5} {requests:8} | "
                    f"{linear_ms[0]:.3f}/{linear_ms[1]:.3f} | "
                    f"{reuse_ms[0]:.3f}/{reuse_ms[1]:.3f} | "
                    f"{rebuild_ms[0]:.3f}/{rebuild_ms[1]:.3f}"
                )


if __name__ == "__main__":
    main()
