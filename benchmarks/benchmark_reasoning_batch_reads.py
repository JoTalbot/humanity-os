#!/usr/bin/env python3
"""Measure SQLite connection/round-trip overhead for bounded graph reads.

This is a local synthetic microbenchmark, not an API throughput benchmark.
Run: python benchmarks/benchmark_reasoning_batch_reads.py
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import statistics
import tempfile
import time
from pathlib import Path
from typing import Callable


def build_database(path: Path, nodes: int, degree: int) -> None:
    with sqlite3.connect(path) as db:
        db.executescript("""
            CREATE TABLE claims (id INTEGER PRIMARY KEY, workspace TEXT NOT NULL);
            CREATE TABLE relations (
                id INTEGER PRIMARY KEY, source INTEGER NOT NULL, target INTEGER NOT NULL,
                workspace TEXT NOT NULL, created_at INTEGER NOT NULL
            );
            CREATE INDEX idx_rel_source ON relations(workspace, source, created_at DESC);
            CREATE INDEX idx_rel_target ON relations(workspace, target, created_at DESC);
        """)
        db.executemany("INSERT INTO claims VALUES (?, 'w')", ((i,) for i in range(nodes)))
        rows = []
        rid = 1
        for node in range(nodes):
            for offset in range(1, degree + 1):
                target = (node + offset) % nodes
                rows.append((rid, node, target, "w", rid))
                rid += 1
        db.executemany("INSERT INTO relations VALUES (?, ?, ?, ?, ?)", rows)


def per_node(path: Path, nodes: int, cap: int) -> tuple[int, int]:
    """Reference shape: one new SQLite connection and query per expanded node."""
    total = 0
    queries = 0
    for node in range(nodes):
        with sqlite3.connect(path) as db:
            rows = db.execute(
                """SELECT id FROM relations
                   WHERE workspace = ? AND (source = ? OR target = ?)
                   ORDER BY created_at DESC, id DESC LIMIT ?""",
                ("w", node, node, cap),
            ).fetchall()
        total += len(rows)
        queries += 1
    return total, queries


def batched(path: Path, nodes: int, cap: int) -> tuple[int, int]:
    """Prototype: one connection and window-ranked query, preserving per-node cap."""
    ids = list(range(nodes))
    placeholders = ",".join("?" for _ in ids)
    sql = f"""
        WITH requested(node_id) AS (VALUES {','.join('(?)' for _ in ids)}),
        incident AS (
            SELECT requested.node_id, r.id, r.created_at
            FROM requested JOIN relations r
              ON r.source = requested.node_id OR r.target = requested.node_id
            WHERE r.workspace = ?
        ),
        ranked AS (
            SELECT id, node_id,
                   ROW_NUMBER() OVER (
                       PARTITION BY node_id ORDER BY created_at DESC, id DESC
                   ) AS position
            FROM incident
        )
        SELECT DISTINCT id FROM ranked WHERE position <= ?
    """
    with sqlite3.connect(path) as db:
        rows = db.execute(sql, (*ids, "w", cap)).fetchall()
    return len(rows), 1


def measure(fn: Callable[[Path, int, int], tuple[int, int]], path: Path,
            nodes: int, cap: int, repeats: int) -> tuple[float, int, int]:
    samples = []
    output = None
    for _ in range(repeats):
        start = time.perf_counter()
        output = fn(path, nodes, cap)
        samples.append((time.perf_counter() - start) * 1000)
    assert output is not None
    return statistics.median(samples), output[0], output[1]


def run(nodes: int, degree: int, cap: int, repeats: int) -> dict:
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "graph.sqlite3"
        build_database(path, nodes, degree)
        reference = measure(per_node, path, nodes, cap, repeats)
        prototype = measure(batched, path, nodes, cap, repeats)
    return {
        "benchmark": "reasoning_bounded_graph_read_shape",
        "kind": "synthetic_sqlite_microbenchmark",
        "parameters": {"nodes": nodes, "degree": degree, "per_node_cap": cap,
                       "repeats": repeats},
        "per_node": {"median_ms": round(reference[0], 3),
                     "rows_scanned_returned": reference[1], "queries": reference[2]},
        "batched": {"median_ms": round(prototype[0], 3),
                    "unique_relation_ids": prototype[1], "queries": prototype[2]},
        "notes": [
            "Synthetic schema isolates connection/query shape; it is not the production schema.",
            "The batched prototype returns the union of per-node top-cap relation IDs.",
            "No workspace/principal authorization predicates are modeled in this timing harness.",
            "Production adoption requires endpoint visibility parity, directed-edge parity, "
            "stable ordering, and truncation-equivalence tests.",
        ],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--nodes", type=int, default=50)
    parser.add_argument("--degree", type=int, default=20)
    parser.add_argument("--cap", type=int, default=100)
    parser.add_argument("--repeats", type=int, default=7)
    args = parser.parse_args()
    if min(args.nodes, args.degree, args.cap) < 1 or args.repeats < 3:
        parser.error("nodes, degree and cap must be positive; repeats must be >= 3")
    print(json.dumps(run(args.nodes, args.degree, args.cap, args.repeats), indent=2))


if __name__ == "__main__":
    main()
