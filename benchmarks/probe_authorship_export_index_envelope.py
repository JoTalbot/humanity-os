#!/usr/bin/env python3
"""Research-only probe: workspace authorship export-guard index selectivity.

This isolates the personal_private branch of KnowledgeStore.export_workspace().
It does not execute the production SQL (which also has system-event branches),
open an application database, or justify a production index migration.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import sqlite3
import statistics
import tempfile
import time

from pathlib import Path


INDEXES = {
    "current": (
        "CREATE INDEX idx_resource_authorship_scope "
        "ON resource_authorship(workspace_id, actor_kind, actor_id, visibility)"
    ),
    "partial_private": (
        "CREATE INDEX idx_resource_authorship_private_scope "
        "ON resource_authorship(workspace_id, actor_kind, actor_id) "
        "WHERE visibility = 'personal_private'"
    ),
}
QUERY = """SELECT 1
FROM resource_authorship AS resource
WHERE resource.workspace_id = ?
  AND resource.visibility = 'personal_private'
  AND NOT (resource.actor_kind = 'human' AND resource.actor_id = ?)
LIMIT 1"""


def nearest_rank(values: list[float], percentile: float) -> float:
    ordered = sorted(values)
    return ordered[max(0, math.ceil(percentile * len(ordered)) - 1)]


def fixture(path: Path, rows: int, private_fraction: float) -> sqlite3.Connection:
    connection = sqlite3.connect(path)
    connection.execute("PRAGMA journal_mode = OFF")
    connection.execute("PRAGMA synchronous = OFF")
    connection.execute(
        """CREATE TABLE resource_authorship (
            resource_type TEXT NOT NULL,
            resource_id TEXT NOT NULL,
            workspace_id TEXT NOT NULL,
            actor_kind TEXT NOT NULL,
            actor_id TEXT,
            visibility TEXT NOT NULL,
            created_at TEXT NOT NULL,
            PRIMARY KEY(resource_type, resource_id)
        )"""
    )
    private_rows = int(rows * private_fraction)
    batch: list[tuple[object, ...]] = []
    for index in range(rows):
        is_private = index < private_rows
        batch.append((
            f"kind-{index % 8}",
            str(index),
            "workspace:target",
            "human" if is_private else "system",
            "principal:owner" if is_private else None,
            "personal_private" if is_private else "workspace",
            "2026-01-01T00:00:00+00:00",
        ))
        if len(batch) == 10_000:
            connection.executemany(
                "INSERT INTO resource_authorship VALUES (?, ?, ?, ?, ?, ?, ?)",
                batch,
            )
            batch.clear()
    if batch:
        connection.executemany(
            "INSERT INTO resource_authorship VALUES (?, ?, ?, ?, ?, ?, ?)",
            batch,
        )
    connection.commit()
    return connection


def measure(rows: int, private_fraction: float, repeats: int) -> dict[str, object]:
    output: dict[str, object] = {
        "rows": rows,
        "private_fraction": private_fraction,
        "foreign_private_match": False,
        "variants": {},
    }
    for name, index_sql in INDEXES.items():
        with tempfile.TemporaryDirectory(prefix="humanity-export-index-") as directory:
            path = Path(directory) / "probe.sqlite3"
            connection = fixture(path, rows, private_fraction)
            started = time.perf_counter()
            connection.execute(index_sql)
            connection.commit()
            build_ms = (time.perf_counter() - started) * 1000
            plan = [
                item[3]
                for item in connection.execute(
                    "EXPLAIN QUERY PLAN " + QUERY,
                    ("workspace:target", "principal:owner"),
                )
            ]
            samples = []
            for _ in range(repeats):
                started = time.perf_counter()
                result = connection.execute(
                    QUERY, ("workspace:target", "principal:owner")
                ).fetchone()
                samples.append((time.perf_counter() - started) * 1000)
                assert result is None, "fixture must model no foreign private resources"
            page_size = connection.execute("PRAGMA page_size").fetchone()[0]
            page_count = connection.execute("PRAGMA page_count").fetchone()[0]
            output["variants"][name] = {
                "index_build_ms": round(build_ms, 3),
                "query_p50_ms": round(statistics.median(samples), 4),
                "query_p95_ms": round(nearest_rank(samples, 0.95), 4),
                "database_bytes": page_size * page_count,
                "query_plan": plan,
            }
            connection.close()
    return output


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rows", nargs="+", type=int, default=[10_000, 100_000, 300_000])
    parser.add_argument("--private-fractions", nargs="+", type=float, default=[0.01, 0.10, 0.50])
    parser.add_argument("--repeats", type=int, default=25)
    args = parser.parse_args()
    if args.repeats < 1 or any(value < 1 for value in args.rows):
        parser.error("rows and repeats must be positive")
    if any(not 0 <= value <= 1 for value in args.private_fractions):
        parser.error("private fractions must be between 0 and 1")
    results = [
        measure(rows, fraction, args.repeats)
        for rows in args.rows
        for fraction in args.private_fractions
    ]
    print(json.dumps({
        "python": os.sys.version.split()[0],
        "sqlite": sqlite3.sqlite_version,
        "repeats": args.repeats,
        "results": results,
    }, indent=2))


if __name__ == "__main__":
    main()
