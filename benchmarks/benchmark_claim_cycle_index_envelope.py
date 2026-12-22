"""Synthetic benchmark for the claim dependency cycle-check index envelope.

Run with: python benchmarks/benchmark_claim_cycle_index_envelope.py
This measures only the recursive cycle-check query, not ClaimGraphStore writes.
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import statistics
import time

QUERY = """WITH RECURSIVE reachable(claim_id) AS (
    SELECT target_claim_id FROM claim_relations
    WHERE source_claim_id = ? AND relation = 'depends_on' AND workspace_id = ?
    UNION
    SELECT edge.target_claim_id FROM claim_relations AS edge
    JOIN reachable ON edge.source_claim_id = reachable.claim_id
    WHERE edge.relation = 'depends_on' AND edge.workspace_id = ?
)
SELECT 1 FROM reachable WHERE claim_id = ? LIMIT 1"""


def build_database(nodes: int, topology: str, index_kind: str) -> tuple[sqlite3.Connection, int]:
    connection = sqlite3.connect(":memory:")
    connection.execute(
        """CREATE TABLE claim_relations (
            source_claim_id TEXT NOT NULL,
            target_claim_id TEXT NOT NULL,
            relation TEXT NOT NULL,
            workspace_id TEXT NOT NULL,
            created_at TEXT NOT NULL
        )"""
    )
    rows: list[tuple[str, str, str, str, str]] = []
    for index in range(nodes):
        if topology == "chain":
            parent = index - 1 if index else None
        elif topology == "star":
            parent = 0 if index else None
        else:
            parent = (index - 1) // 2 if index else None
        if parent is not None:
            rows.append(
                (f"c{parent:08d}", f"c{index:08d}", "depends_on", "workspace:a", "2026-01-01")
            )
        if index % 4 == 0:
            rows.append(
                (f"c{index:08d}", f"x{index:08d}", "supports", "workspace:a", "2026-01-01")
            )
        if index % 5 == 0:
            rows.append(
                (f"c{index:08d}", f"y{index:08d}", "depends_on", "workspace:b", "2026-01-01")
            )
    connection.executemany("INSERT INTO claim_relations VALUES (?, ?, ?, ?, ?)", rows)
    if index_kind == "current":
        connection.execute(
            "CREATE INDEX idx_source ON claim_relations(source_claim_id, created_at DESC)"
        )
    else:
        connection.execute(
            """CREATE INDEX idx_cycle ON claim_relations(
                source_claim_id, relation, workspace_id, target_claim_id
            )"""
        )
    connection.commit()
    return connection, len(rows)


def percentile(values: list[float], fraction: float) -> float:
    ordered = sorted(values)
    index = max(0, min(len(ordered) - 1, int((len(ordered) - 1) * fraction + 0.999999)))
    return ordered[index]


def run_case(nodes: int, topology: str, index_kind: str, repeats: int) -> dict[str, object]:
    connection, row_count = build_database(nodes, topology, index_kind)
    parameters = ("c00000000", "workspace:a", "workspace:a", "not-in-graph")
    plan = [
        row[3]
        for row in connection.execute("EXPLAIN QUERY PLAN " + QUERY, parameters)
    ]
    assert connection.execute(
        QUERY, ("c00000000", "workspace:a", "workspace:a", f"c{nodes - 1:08d}")
    ).fetchone() == (1,)
    assert connection.execute(QUERY, parameters).fetchone() is None
    samples: list[float] = []
    for _ in range(repeats):
        started = time.perf_counter_ns()
        connection.execute("BEGIN")
        assert connection.execute(QUERY, parameters).fetchone() is None
        connection.rollback()
        samples.append((time.perf_counter_ns() - started) / 1_000_000)
    connection.close()
    return {
        "nodes": nodes,
        "topology": topology,
        "index": index_kind,
        "relation_rows": row_count,
        "p50_ms": round(statistics.median(samples), 3),
        "p95_ms": round(percentile(samples, 0.95), 3),
        "query_plan": plan,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--nodes", type=int, nargs="+", default=[1_000, 10_000, 50_000])
    parser.add_argument("--repeats", type=int, default=25)
    args = parser.parse_args()
    if any(nodes < 2 for nodes in args.nodes) or args.repeats < 5:
        parser.error("nodes must be >= 2 and repeats must be >= 5")
    results = [
        run_case(nodes, topology, index_kind, args.repeats)
        for nodes in args.nodes
        for topology in ("chain", "star", "binary")
        for index_kind in ("current", "composite")
    ]
    print(json.dumps({"benchmark": "claim-cycle-index-envelope", "results": results}, indent=2))


if __name__ == "__main__":
    main()
