"""Isolated R1/R2 lookup microbenchmarks; not an end-to-end ReasoningEngine test."""

from __future__ import annotations

import argparse
import platform
import sqlite3
import statistics
import time
import tracemalloc


def measure(function, iterations):
    for _ in range(5):
        function()
    samples = []
    peak = 0
    for _ in range(iterations):
        tracemalloc.start()
        started = time.perf_counter_ns()
        function()
        samples.append((time.perf_counter_ns() - started) / 1_000_000)
        peak = max(peak, tracemalloc.get_traced_memory()[1])
        tracemalloc.stop()
    ordered = sorted(samples)
    p95_index = min(len(ordered) - 1, int((len(ordered) - 1) * 0.95 + 0.5))
    return statistics.median(samples), ordered[p95_index], max(samples), peak


def relation_fixture(nodes, fanout):
    edges = []
    for source in range(nodes):
        for offset in range(fanout):
            edge_id = "noise-{}-{}".format(source, offset)
            edges.append(("supports", "c{}".format(source), edge_id, edge_id))
    for index in range(nodes - 1):
        edges.append((
            "depends_on",
            "c{}".format(index),
            "c{}".format(index + 1),
            "dependency-{}".format(index),
        ))
    paths = [["c{}".format(index) for index in range(nodes)]]
    return edges, paths


def dependency_scan(edges, paths):
    results = []
    for path in paths:
        relation_ids = []
        for source_id, target_id in zip(path, path[1:]):
            match = next((
                edge for edge in edges
                if edge[0] == "depends_on"
                and edge[1] == source_id
                and edge[2] == target_id
            ), None)
            if match is None:
                break
            relation_ids.append(match[3])
        else:
            if relation_ids:
                results.append(relation_ids)
    return results


def dependency_index(edges, paths):
    by_pair = {}
    for edge in edges:
        if edge[0] == "depends_on":
            by_pair.setdefault((edge[1], edge[2]), edge)
    results = []
    for path in paths:
        relation_ids = []
        for source_id, target_id in zip(path, path[1:]):
            match = by_pair.get((source_id, target_id))
            if match is None:
                break
            relation_ids.append(match[3])
        else:
            if relation_ids:
                results.append(relation_ids)
    return results


def neighbor_fixture(nodes, fanout, unique_missing):
    connection = sqlite3.connect(":memory:")
    connection.execute(
        "CREATE TABLE claims(id TEXT PRIMARY KEY, payload TEXT NOT NULL)"
    )
    connection.executemany(
        "INSERT INTO claims VALUES (?, ?)",
        [("c{}".format(index), "present") for index in range(nodes)],
    )
    edges = [
        (source, "missing-{}".format(offset % unique_missing))
        for source in range(nodes)
        for offset in range(fanout)
    ]
    return connection, edges


def neighbor_reads(connection, edges):
    results = []
    for source, target in edges:
        row = connection.execute(
            "SELECT payload FROM claims WHERE id = ?", (target,)
        ).fetchone()
        results.append((source, row[0] if row else None))
    return results, len(edges)


def neighbor_cached(connection, edges):
    cache = {}
    results = []
    reads = 0
    for source, target in edges:
        if target not in cache:
            row = connection.execute(
                "SELECT payload FROM claims WHERE id = ?", (target,)
            ).fetchone()
            cache[target] = row[0] if row else None
            reads += 1
        results.append((source, cache[target]))
    return results, reads


def run_case(name, nodes, fanout, unique_missing, iterations):
    relations, paths = relation_fixture(nodes, fanout)
    baseline_paths = dependency_scan(relations, paths)
    indexed_paths = dependency_index(relations, paths)
    assert baseline_paths == indexed_paths
    connection, edges = neighbor_fixture(nodes, fanout, unique_missing)
    baseline_neighbors, baseline_reads = neighbor_reads(connection, edges)
    cached_neighbors, cached_reads = neighbor_cached(connection, edges)
    assert baseline_neighbors == cached_neighbors
    assert baseline_reads == len(edges)
    assert cached_reads == unique_missing
    results = (
        measure(lambda: dependency_scan(relations, paths), iterations),
        measure(lambda: dependency_index(relations, paths), iterations),
        measure(lambda: neighbor_reads(connection, edges), iterations),
        measure(lambda: neighbor_cached(connection, edges), iterations),
    )
    connection.close()
    print("[{}] nodes={} fanout={} edges={}".format(name, nodes, fanout, len(edges)))
    for label, values in zip(("R1 scan", "R1 index", "R2 reads", "R2 cache"), results):
        print(
            "  {} p50={:.4f}ms p95={:.4f}ms max={:.4f}ms peak={}B".format(
                label, values[0], values[1], values[2], values[3]
            )
        )
    print("  equivalent=True; R2 SQL reads {} -> {}".format(baseline_reads, cached_reads))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--iterations", type=int, default=30)
    args = parser.parse_args()
    if args.iterations < 2:
        parser.error("--iterations must be >= 2")
    print(
        "python={} sqlite={} platform={} iterations={} warmups=5".format(
            platform.python_version(),
            sqlite3.sqlite_version,
            platform.platform(),
            args.iterations,
        )
    )
    cases = (
        ("tiny", 10, 4, 4),
        ("typical", 30, 20, 20),
        ("dense", 50, 100, 100),
        ("duplicate-neighbor", 50, 100, 5),
    )
    for case in cases:
        run_case(*case, args.iterations)


if __name__ == "__main__":
    main()