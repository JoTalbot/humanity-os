"""Probe bounded reasoning traversal under post-fetch scope/temporal filtering.

Run with: python benchmarks/probe_reasoning_scope_window.py
This is a synthetic SQL model, not a production ReasoningEngine benchmark.
"""
from __future__ import annotations

import argparse
import json
import sqlite3
from math import ceil
import statistics
import time
from dataclasses import dataclass


@dataclass(frozen=True)
class Scenario:
    name: str
    distractors: int
    matching: int
    distractor_scope: str = "other-scope"
    distractor_time: str = "other-time"
    match_scope: str = "target"
    match_time: str = "2026"
    requested_scope: str = "target"
    requested_time: str = "2026"


def build_database(scenario: Scenario) -> sqlite3.Connection:
    connection = sqlite3.connect(":memory:")
    connection.execute(
        """CREATE TABLE claims (
            id TEXT PRIMARY KEY, scope TEXT NOT NULL, temporal_scope TEXT NOT NULL
        )"""
    )
    connection.execute(
        """CREATE TABLE claim_relations (
            id TEXT PRIMARY KEY, source_claim_id TEXT NOT NULL,
            target_claim_id TEXT NOT NULL, created_at TEXT NOT NULL
        )"""
    )
    connection.execute(
        "INSERT INTO claims VALUES ('root', 'target', '2026')"
    )
    rows: list[tuple[str, str, str]] = []
    edges: list[tuple[str, str, str, str]] = []
    total = scenario.distractors + scenario.matching
    for index in range(total):
        is_match = index >= scenario.distractors
        claim_id = f"claim-{index:05d}"
        scope = scenario.match_scope if is_match else scenario.distractor_scope
        temporal_scope = scenario.match_time if is_match else scenario.distractor_time
        rows.append((claim_id, scope, temporal_scope))
        # Newest distractors precede older matching edges, reproducing the
        # production created_at DESC / id DESC candidate-window shape.
        created_at = f"2026-12-24T{total - index:05d}Z"
        edges.append((f"edge-{index:05d}", "root", claim_id, created_at))
    connection.executemany("INSERT INTO claims VALUES (?, ?, ?)", rows)
    connection.executemany(
        "INSERT INTO claim_relations VALUES (?, ?, ?, ?)", edges
    )
    connection.execute(
        "CREATE INDEX rel_source_recent ON claim_relations"
        "(source_claim_id, created_at DESC, id DESC)"
    )
    connection.commit()
    return connection


def run_query(
    connection: sqlite3.Connection,
    scenario: Scenario,
    *,
    candidate_limit: int,
    filter_before_limit: bool,
    max_nodes: int,
) -> dict[str, int | float]:
    predicate = "c.scope = ? AND c.temporal_scope = ?"
    params: list[object] = ["root"]
    if filter_before_limit:
        sql = f"""SELECT r.id, c.id
                  FROM claim_relations r
                  JOIN claims c ON c.id = r.target_claim_id
                  WHERE r.source_claim_id = ? AND {predicate}
                  ORDER BY r.created_at DESC, r.id DESC LIMIT ?"""
        params.extend((scenario.requested_scope, scenario.requested_time))
    else:
        sql = """SELECT r.id, c.id, c.scope, c.temporal_scope
                 FROM claim_relations r
                 JOIN claims c ON c.id = r.target_claim_id
                 WHERE r.source_claim_id = ?
                 ORDER BY r.created_at DESC, r.id DESC LIMIT ?"""
    params.append(candidate_limit)
    started = time.perf_counter_ns()
    rows = connection.execute(sql, params).fetchall()
    elapsed_ms = (time.perf_counter_ns() - started) / 1_000_000
    if filter_before_limit:
        accepted = rows
    else:
        accepted = [
            row for row in rows
            if row[2] == scenario.requested_scope
            and row[3] == scenario.requested_time
        ]
    # Root consumes one slot in the production max_nodes budget.
    selected = min(len(accepted), max_nodes - 1)
    return {
        "rows_returned": len(rows),
        "matching_candidates_seen": len(accepted),
        "selected_neighbors": selected,
        "elapsed_ms": elapsed_ms,
    }


def percentile(values: list[float], fraction: float) -> float:
    ordered = sorted(values)
    # Nearest-rank percentile: rank = ceil(p * n), converted to zero-based index.
    if not ordered or not 0 < fraction <= 1:
        raise ValueError("percentile requires samples and a fraction in (0, 1]")
    return ordered[min(len(ordered) - 1, ceil(fraction * len(ordered)) - 1)]


def measure(
    scenario: Scenario, *, limit: int, pushdown: bool, repeats: int, max_nodes: int
) -> dict[str, object]:
    connection = build_database(scenario)
    samples = [
        run_query(
            connection, scenario, candidate_limit=limit,
            filter_before_limit=pushdown, max_nodes=max_nodes,
        )
        for _ in range(repeats)
    ]
    connection.close()
    first = samples[0]
    return {
        "scenario": scenario.name,
        "strategy": "filter_before_limit" if pushdown else "filter_after_limit",
        "candidate_limit": limit,
        "rows_examined": first["rows_examined"],
        "matching_candidates_seen": first["matching_candidates_seen"],
        "selected_neighbors": first["selected_neighbors"],
        "recall_of_selectable_neighbors": round(
            first["selected_neighbors"] / min(scenario.matching, max_nodes - 1), 4
        ),
        "latency_ms_p50": round(statistics.median(
            [float(sample["elapsed_ms"]) for sample in samples]
        ), 4),
        "latency_ms_p95": round(percentile(
            [float(sample["elapsed_ms"]) for sample in samples], 0.95
        ), 4),
        "repeats": repeats,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repeats", type=int, default=9)
    parser.add_argument("--max-nodes", type=int, default=30)
    args = parser.parse_args()
    if args.repeats < 1 or not 2 <= args.max_nodes <= 50:
        parser.error("repeats must be positive and max-nodes must be 2..50")
    scenarios = (
        Scenario("scope_skew", 100, 40, distractor_scope="other-scope",
                 distractor_time="2026"),
        Scenario("temporal_skew", 100, 40, distractor_scope="target",
                 distractor_time="other-time"),
        Scenario("scope_and_time_skew", 100, 40),
        Scenario("balanced", 30, 30),
    )
    results: list[dict[str, object]] = []
    for scenario in scenarios:
        for limit in (100, 120, 160):
            results.append(measure(
                scenario, limit=limit, pushdown=False,
                repeats=args.repeats, max_nodes=args.max_nodes,
            ))
        results.append(measure(
            scenario, limit=100, pushdown=True,
            repeats=args.repeats, max_nodes=args.max_nodes,
        ))
    skewed = [row for row in results if row["scenario"] == "scope_and_time_skew"]
    current = next(row for row in skewed if row["strategy"] == "filter_after_limit"
                   and row["candidate_limit"] == 100)
    pushed = next(row for row in skewed if row["strategy"] == "filter_before_limit")
    assert current["selected_neighbors"] == 0
    assert pushed["selected_neighbors"] == min(40, args.max_nodes - 1)
    print(json.dumps({
        "environment": {
            "python": __import__("platform").python_version(),
            "sqlite": sqlite3.sqlite_version,
        },
        "limits": {"relation_window": 100, "max_nodes": args.max_nodes},
        "results": results,
        "assertions": {
            "post_limit_filter_starves_skewed_matches": True,
            "pre_limit_filter_recovers_selectable_matches": True,
        },
        "caveat": (
            "Synthetic SQL fixture only; no production database, ACL path, "
            "ReasoningEngine, end-to-end latency, or concurrent workload."
        ),
    }, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
