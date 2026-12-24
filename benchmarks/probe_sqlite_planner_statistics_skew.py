#!/usr/bin/env python3
"""Synthetic SQLite planner probe for workspace/state cardinality skew.

Run with: python benchmarks/probe_sqlite_planner_statistics_skew.py
Optional: --rows 250000 --repeats 15
This is a diagnostic microbenchmark, not a production workload model.
"""
from __future__ import annotations

import argparse
import json
import random
import sqlite3
import statistics
import time
from collections.abc import Iterable

INDEXES = {
    "workspace_state_time": (
        "CREATE INDEX idx_records_ws_state_time "
        "ON records(workspace_id, state, created_at DESC, id DESC)"
    ),
    "state_workspace_time": (
        "CREATE INDEX idx_records_state_ws_time "
        "ON records(state, workspace_id, created_at DESC, id DESC)"
    ),
    "workspace_time_state": (
        "CREATE INDEX idx_records_ws_time_state "
        "ON records(workspace_id, created_at DESC, id DESC, state)"
    ),
}
QUERIES = {
    "dominant_workspace_active": ("owner", "active"),
    "small_workspace_active": ("ws-0007", "active"),
    "small_workspace_archived": ("ws-0007", "archived"),
}


def batches(rows: Iterable[tuple[int, str, str, int, str]], size: int = 10_000):
    batch = []
    for row in rows:
        batch.append(row)
        if len(batch) == size:
            yield batch
            batch = []
    if batch:
        yield batch


def generated_rows(count: int):
    rng = random.Random(20261224)
    for row_id in range(1, count + 1):
        workspace = "owner" if row_id <= int(count * 0.9) else f"ws-{rng.randrange(1000):04d}"
        state = "active" if rng.random() < 0.08 else "archived"
        yield row_id, workspace, state, row_id, "x" * 40


def build_database(rows: int, index_sql: str, analyze: bool) -> sqlite3.Connection:
    db = sqlite3.connect(":memory:")
    db.execute(
        "CREATE TABLE records ("
        "id INTEGER PRIMARY KEY, workspace_id TEXT NOT NULL, "
        "state TEXT NOT NULL, created_at INTEGER NOT NULL, payload TEXT NOT NULL)"
    )
    for batch in batches(generated_rows(rows)):
        db.executemany("INSERT INTO records VALUES (?, ?, ?, ?, ?)", batch)
    db.execute(index_sql)
    if analyze:
        db.execute("ANALYZE")
    return db


def measure(db: sqlite3.Connection, params: tuple[str, str], repeats: int):
    sql = (
        "SELECT id, created_at FROM records "
        "WHERE workspace_id = ? AND state = ? "
        "ORDER BY created_at DESC, id DESC LIMIT 50"
    )
    plan = [row[3] for row in db.execute("EXPLAIN QUERY PLAN " + sql, params)]
    samples = []
    for _ in range(repeats):
        started = time.perf_counter_ns()
        result = list(db.execute(sql, params))
        samples.append((time.perf_counter_ns() - started) / 1_000_000)
        if len(result) > 50:
            raise AssertionError("query exceeded LIMIT")
    return {
        "plan": plan,
        "median_ms": round(statistics.median(samples), 4),
        "p95_ms": round(sorted(samples)[min(len(samples) - 1, int(len(samples) * 0.95))], 4),
        "result_rows": len(result),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rows", type=int, default=100_000)
    parser.add_argument("--repeats", type=int, default=11)
    args = parser.parse_args()
    if args.rows < 10_000 or args.repeats < 3:
        parser.error("--rows must be >= 10000 and --repeats must be >= 3")

    output = {
        "sqlite_version": sqlite3.sqlite_version,
        "rows": args.rows,
        "repeats": args.repeats,
        "warning": "synthetic in-memory fixture; not production latency or planner evidence",
        "cases": [],
    }
    for index_name, index_sql in INDEXES.items():
        for analyzed in (False, True):
            db = build_database(args.rows, index_sql, analyzed)
            try:
                for query_name, params in QUERIES.items():
                    output["cases"].append(
                        {
                            "index": index_name,
                            "analyze": analyzed,
                            "query": query_name,
                            **measure(db, params, args.repeats),
                        }
                    )
            finally:
                db.close()
    print(json.dumps(output, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
