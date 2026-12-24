"""Measure workspace-scoped memory pagination index selectivity.

Synthetic SQLite probe. It mirrors MemoryStore's keyset predicates and ordering,
but intentionally excludes resource_authorship joins, HTTP overhead, and
concurrent writers. Timings are diagnostic; query plans are the primary evidence.
"""
from __future__ import annotations

import argparse
import json
import statistics
import sqlite3
import time
from collections.abc import Callable

STATUSES = ("pending_review", "approved", "rejected")


def build_database(*, workspaces: int, records_per_workspace: int, composite: bool) -> sqlite3.Connection:
    connection = sqlite3.connect(":memory:")
    for table, timestamp in (("memory_proposals", "created_at"), ("memory_items", "updated_at")):
        connection.execute(
            f"""CREATE TABLE {table} (
                id TEXT PRIMARY KEY,
                status TEXT NOT NULL,
                {timestamp} TEXT NOT NULL,
                workspace_id TEXT NOT NULL
            )"""
        )
        connection.execute(
            f"CREATE INDEX idx_{table}_status ON {table}(status, {timestamp} DESC)"
        )
        if composite:
            connection.execute(
                f"CREATE INDEX idx_{table}_workspace_page "
                f"ON {table}(workspace_id, {timestamp} DESC, id DESC)"
            )
            connection.execute(
                f"CREATE INDEX idx_{table}_workspace_status_page "
                f"ON {table}(workspace_id, status, {timestamp} DESC, id DESC)"
            )

        rows = []
        for workspace_number in range(workspaces):
            workspace_id = f"ws-{workspace_number:04d}"
            for record_number in range(records_per_workspace):
                status = STATUSES[record_number % len(STATUSES)]
                timestamp = (
                    f"2026-12-{(record_number % 28) + 1:02d}T"
                    f"{(record_number // 28) % 24:02d}:"
                    f"{record_number % 60:02d}:"
                    f"{(record_number // 60) % 60:02d}Z"
                )
                record_id = f"{workspace_number:04d}-{record_number:07d}"
                rows.append((record_id, status, timestamp, workspace_id))
        connection.executemany(
            f"INSERT INTO {table}(id, status, {timestamp}, workspace_id) VALUES (?, ?, ?, ?)",
            rows,
        )
    connection.commit()
    return connection


def percentile(samples: list[float], fraction: float) -> float:
    ordered = sorted(samples)
    index = max(0, min(len(ordered) - 1, int(len(ordered) * fraction + 0.999999) - 1))
    return ordered[index]


def measure(
    connection: sqlite3.Connection,
    sql: str,
    params: tuple[object, ...],
    repeats: int,
) -> dict[str, object]:
    plan = [row[3] for row in connection.execute("EXPLAIN QUERY PLAN " + sql, params)]
    samples = []
    row_count = 0
    for _ in range(repeats):
        started = time.perf_counter_ns()
        rows = connection.execute(sql, params).fetchall()
        samples.append((time.perf_counter_ns() - started) / 1_000_000)
        row_count = len(rows)
    return {
        "plan": plan,
        "rows_returned": row_count,
        "p50_ms": round(statistics.median(samples), 4),
        "p95_ms": round(percentile(samples, 0.95), 4),
        "repeats": repeats,
    }


def run(*, workspaces: int, records_per_workspace: int, repeats: int) -> dict[str, object]:
    output: dict[str, object] = {
        "fixture": {
            "workspaces": workspaces,
            "records_per_workspace": records_per_workspace,
            "records_per_table": workspaces * records_per_workspace,
            "repeats": repeats,
        },
        "scenarios": {},
    }
    scenarios: dict[str, object] = output["scenarios"]  # type: ignore[assignment]
    for composite in (False, True):
        label = "composite" if composite else "baseline"
        connection = build_database(
            workspaces=workspaces,
            records_per_workspace=records_per_workspace,
            composite=composite,
        )
        for table, timestamp in (("memory_proposals", "created_at"), ("memory_items", "updated_at")):
            for status in (None, "pending_review"):
                sql = f"SELECT * FROM {table} WHERE workspace_id = ?"
                params: list[object] = ["ws-0050"]
                if status is not None:
                    sql += " AND status = ?"
                    params.append(status)
                sql += (
                    f" AND ({timestamp} < ? OR ({timestamp} = ? AND id < ?))"
                    f" ORDER BY {timestamp} DESC, id DESC LIMIT ?"
                )
                params.extend(("2026-12-20T00:00:00Z", "2026-12-20T00:00:00Z", "0050-0000200", 31))
                scenarios[f"{label}:{table}:{status or 'all'}"] = measure(
                    connection, sql, tuple(params), repeats
                )

            if table == "memory_proposals":
                count_sql = (
                    "SELECT COUNT(*) FROM memory_proposals "
                    "WHERE status = 'pending_review' AND workspace_id = ?"
                )
                scenarios[f"{label}:pending_count"] = measure(
                    connection, count_sql, ("ws-0050",), repeats
                )
        connection.close()
    return output


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--workspaces", type=int, default=100)
    parser.add_argument("--records-per-workspace", type=int, default=500)
    parser.add_argument("--repeats", type=int, default=30)
    args = parser.parse_args()
    if min(args.workspaces, args.records_per_workspace, args.repeats) < 1:
        parser.error("all numeric arguments must be >= 1")
    print(json.dumps(run(
        workspaces=args.workspaces,
        records_per_workspace=args.records_per_workspace,
        repeats=args.repeats,
    ), indent=2))


if __name__ == "__main__":
    main()
