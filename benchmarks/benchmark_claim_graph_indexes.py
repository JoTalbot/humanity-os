#!/usr/bin/env python3
"""Synthetic SQLite experiment for workspace-aware claim adjacency indexes.

This is a research harness, not a migration or a production benchmark. It
compares the current OR-shaped adjacency lookup with a disjoint UNION ALL
prototype, using the current two indexes and candidate workspace-leading
composite indexes. Only Python's standard library is required.
"""
from __future__ import annotations

import argparse
import json
import random
import sqlite3
import statistics
import time


CURRENT_OR = """
SELECT id, created_at, payload
FROM claim_relations AS r
WHERE (r.source_claim_id = ? OR r.target_claim_id = ?)
  AND r.workspace_id = ?
ORDER BY r.created_at DESC, r.id DESC
LIMIT 100
"""

DISJOINT_UNION = """
SELECT id, created_at, payload FROM (
    SELECT id, created_at, payload
    FROM claim_relations
    WHERE source_claim_id = ? AND workspace_id = ?
    UNION ALL
    SELECT id, created_at, payload
    FROM claim_relations
    WHERE target_claim_id = ? AND workspace_id = ?
      AND source_claim_id <> ?
)
ORDER BY created_at DESC, id DESC
LIMIT 100
"""


def build_database(row_count: int, candidate_indexes: bool) -> sqlite3.Connection:
    connection = sqlite3.connect(":memory:")
    connection.execute(
        """CREATE TABLE claim_relations (
            id TEXT PRIMARY KEY,
            source_claim_id TEXT NOT NULL,
            target_claim_id TEXT NOT NULL,
            relation TEXT NOT NULL,
            created_at TEXT NOT NULL,
            payload TEXT NOT NULL,
            workspace_id TEXT NOT NULL
        )"""
    )
    rng = random.Random(20261222)
    batch = []
    for index in range(row_count):
        source = rng.randrange(2_000)
        target = rng.randrange(2_000)
        while target == source:
            target = rng.randrange(2_000)
        batch.append((
            f"r{index:08d}", f"c{source:04d}", f"c{target:04d}",
            ("supports", "contradicts", "depends_on")[index % 3],
            f"2026-{index % 12 + 1:02d}-{index % 27 + 1:02d}T00:00:{index % 60:02d}",
            '{"synthetic":"payload"}',
            "workspace:a" if index % 4 else "workspace:b",
        ))
        if len(batch) == 5_000:
            connection.executemany(
                "INSERT INTO claim_relations VALUES (?, ?, ?, ?, ?, ?, ?)", batch
            )
            batch.clear()
    if batch:
        connection.executemany(
            "INSERT INTO claim_relations VALUES (?, ?, ?, ?, ?, ?, ?)", batch
        )
    connection.execute(
        "CREATE INDEX idx_claim_relations_source "
        "ON claim_relations(source_claim_id, created_at DESC)"
    )
    connection.execute(
        "CREATE INDEX idx_claim_relations_target "
        "ON claim_relations(target_claim_id, created_at DESC)"
    )
    if candidate_indexes:
        connection.execute(
            "CREATE INDEX idx_claim_relations_ws_source_time "
            "ON claim_relations(workspace_id, source_claim_id, created_at DESC, id DESC)"
        )
        connection.execute(
            "CREATE INDEX idx_claim_relations_ws_target_time "
            "ON claim_relations(workspace_id, target_claim_id, created_at DESC, id DESC)"
        )
    connection.execute("ANALYZE")
    return connection


def explain(connection: sqlite3.Connection, query: str, params: tuple) -> list[str]:
    return [
        str(row[3])
        for row in connection.execute("EXPLAIN QUERY PLAN " + query, params)
    ]


def measure(
    connection: sqlite3.Connection, query: str, params: tuple, warmups: int, repeats: int
) -> dict:
    expected = connection.execute(query, params).fetchall()
    for _ in range(warmups):
        assert connection.execute(query, params).fetchall() == expected
    samples = []
    for _ in range(repeats):
        started = time.perf_counter_ns()
        actual = connection.execute(query, params).fetchall()
        samples.append((time.perf_counter_ns() - started) / 1_000_000)
        assert actual == expected, "query result mismatch across repetitions"
    ordered = sorted(samples)
    p95 = ordered[min(len(ordered) - 1, int(len(ordered) * 0.95))]
    return {
        "rows_returned": len(expected),
        "median_ms": round(statistics.median(samples), 4),
        "p95_ms": round(p95, 4),
    }


def run(row_count: int, warmups: int, repeats: int) -> dict:
    results = {}
    for candidate in (False, True):
        connection = build_database(row_count, candidate)
        params_or = ("c0001", "c0001", "workspace:a")
        params_union = (
            "c0001", "workspace:a", "c0001", "workspace:a", "c0001"
        )
        current = measure(connection, CURRENT_OR, params_or, warmups, repeats)
        prototype = measure(connection, DISJOINT_UNION, params_union, warmups, repeats)
        results["candidate_indexes" if candidate else "existing_indexes"] = {
            "current_or": current,
            "disjoint_union": prototype,
            "current_or_plan": explain(connection, CURRENT_OR, params_or),
            "disjoint_union_plan": explain(connection, DISJOINT_UNION, params_union),
            "page_count": connection.execute("PRAGMA page_count").fetchone()[0],
            "page_size": connection.execute("PRAGMA page_size").fetchone()[0],
        }
        connection.close()
    return {
        "fixture": {
            "rows": row_count,
            "workspaces": 2,
            "claims": 2_000,
            "workspace_a_fraction": 0.75,
            "seed": 20261222,
            "warmups": warmups,
            "repeats": repeats,
            "sqlite_version": sqlite3.sqlite_version,
        },
        "results": results,
        "interpretation": (
            "Synthetic in-memory microbenchmark only; do not infer production "
            "latency, write amplification, disk footprint, or API throughput."
        ),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--rows", type=int, default=50_000)
    parser.add_argument("--warmups", type=int, default=10)
    parser.add_argument("--repeats", type=int, default=100)
    args = parser.parse_args()
    if args.rows < 1 or args.warmups < 0 or args.repeats < 2:
        parser.error("rows must be positive, warmups non-negative, repeats >= 2")
    print(json.dumps(run(args.rows, args.warmups, args.repeats), indent=2))


if __name__ == "__main__":
    main()
