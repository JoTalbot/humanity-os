"""Benchmark workspace-scoped keyset pagination index shapes.

Research-only SQLite probe. It mirrors DocumentStore.list_page() ordering,
workspace predicate and authorship EXISTS filter. It does not import or modify
production schema/runtime code and makes no latency/SLO claim.
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import statistics
import time


WORKSPACE = "workspace-3"
PRINCIPAL = "principal:reader"
PAGE_SIZE = 30

QUERIES = {
    "workspace_index_or": (
        "idx_documents_workspace",
        "(created_at < ? OR (created_at = ? AND id < ?))",
    ),
    "composite_index_or": (
        "idx_documents_workspace_created_id",
        "(created_at < ? OR (created_at = ? AND id < ?))",
    ),
    "composite_index_row_value": (
        "idx_documents_workspace_created_id",
        "(created_at, id) < (?, ?)",
    ),
}


def percentile(values: list[float], fraction: float) -> float:
    ordered = sorted(values)
    candidate = int((len(ordered) - 1) * fraction + 0.999999)
    index = max(0, min(len(ordered) - 1, candidate))
    return ordered[index]


def build_database(rows: int) -> sqlite3.Connection:
    connection = sqlite3.connect(":memory:")
    connection.execute(
        """CREATE TABLE documents (
            id TEXT PRIMARY KEY,
            workspace_id TEXT NOT NULL,
            created_at TEXT NOT NULL,
            filename TEXT NOT NULL,
            media_type TEXT NOT NULL,
            content_hash TEXT NOT NULL,
            character_count INTEGER NOT NULL,
            chunk_count INTEGER NOT NULL,
            status TEXT NOT NULL
        )"""
    )
    connection.execute(
        """CREATE TABLE resource_authorship (
            resource_type TEXT NOT NULL,
            resource_id TEXT NOT NULL,
            workspace_id TEXT NOT NULL,
            actor_kind TEXT NOT NULL,
            actor_id TEXT,
            visibility TEXT NOT NULL,
            PRIMARY KEY(resource_type, resource_id)
        )"""
    )
    documents = []
    authorship = []
    for number in range(rows):
        document_id = f"doc-{number:09d}"
        workspace_id = f"workspace-{number % 10}"
        created_at = f"2026-12-{(number % 28) + 1:02d}T{number:012d}Z"
        documents.append(
            (
                document_id, workspace_id, created_at, "fixture.txt", "text/plain",
                f"hash-{number}", 100, 1, "ready",
            )
        )
        private = number % 7 == 0
        authorship.append(
            ("documents", document_id, workspace_id, "human",
             "principal:owner" if private else PRINCIPAL,
             "personal_private" if private else "workspace")
        )
    connection.executemany(
        "INSERT INTO documents VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", documents
    )
    connection.executemany(
        "INSERT INTO resource_authorship VALUES (?, ?, ?, ?, ?, ?)", authorship
    )
    connection.execute(
        "CREATE INDEX idx_documents_workspace ON documents(workspace_id)"
    )
    connection.execute(
        "CREATE INDEX idx_documents_workspace_created_id "
        "ON documents(workspace_id, created_at DESC, id DESC)"
    )
    connection.execute("ANALYZE")
    return connection


def visibility_sql() -> str:
    return """EXISTS (
        SELECT 1 FROM resource_authorship a
        WHERE a.resource_type = 'documents'
          AND a.resource_id = documents.id
          AND a.workspace_id = documents.workspace_id
          AND (a.visibility != 'personal_private'
               OR (a.actor_kind = 'human' AND a.actor_id = ?))
    )"""


def find_deep_cursor(connection: sqlite3.Connection) -> tuple[str, str]:
    count = connection.execute(
        f"SELECT COUNT(*) FROM documents WHERE workspace_id = ? AND {visibility_sql()}",
        (WORKSPACE, PRINCIPAL),
    ).fetchone()[0]
    offset = max(0, int(count * 0.9) - 1)
    row = connection.execute(
        f"""SELECT created_at, id FROM documents
            WHERE workspace_id = ? AND {visibility_sql()}
            ORDER BY created_at DESC, id DESC LIMIT 1 OFFSET ?""",
        (WORKSPACE, PRINCIPAL, offset),
    ).fetchone()
    if row is None:
        raise RuntimeError("fixture did not produce a deep-page cursor")
    return str(row[0]), str(row[1])


def run_variant(
    connection: sqlite3.Connection,
    index_name: str,
    cursor_predicate: str,
    cursor: tuple[str, str],
    repetitions: int,
) -> dict:
    if cursor_predicate.count("?") == 3:
        cursor_params: tuple[object, ...] = (cursor[0], cursor[0], cursor[1])
    else:
        cursor_params = cursor
    sql = f"""SELECT id, filename, media_type, content_hash, character_count,
                     chunk_count, status, created_at
              FROM documents INDEXED BY {index_name}
              WHERE workspace_id = ? AND {visibility_sql()}
                AND {cursor_predicate}
              ORDER BY created_at DESC, id DESC LIMIT ?"""
    params = (WORKSPACE, PRINCIPAL, *cursor_params, PAGE_SIZE)
    plan = [
        str(row[3])
        for row in connection.execute("EXPLAIN QUERY PLAN " + sql, params)
    ]
    # Warm the same prepared query before collecting samples.
    expected = [row[0] for row in connection.execute(sql, params).fetchall()]
    samples_ms = []
    for _ in range(repetitions):
        started = time.perf_counter_ns()
        actual = [row[0] for row in connection.execute(sql, params).fetchall()]
        samples_ms.append((time.perf_counter_ns() - started) / 1_000_000)
        if actual != expected:
            raise AssertionError("pagination query variants returned different rows")
    return {
        "index": index_name,
        "predicate": cursor_predicate,
        "rows_returned": len(expected),
        "query_plan": plan,
        "latency_ms": {
            "p50": round(statistics.median(samples_ms), 4),
            "p95": round(percentile(samples_ms, 0.95), 4),
            "samples": [round(value, 4) for value in samples_ms],
        },
        "result_ids": expected,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rows", type=int, default=100_000)
    parser.add_argument("--repetitions", type=int, default=15)
    args = parser.parse_args()
    if args.rows < 100 or args.repetitions < 1:
        parser.error("--rows must be >= 100 and --repetitions must be >= 1")

    connection = build_database(args.rows)
    cursor = find_deep_cursor(connection)
    results = [
        run_variant(connection, index_name, predicate, cursor, args.repetitions)
        for index_name, predicate in QUERIES.values()
    ]
    canonical = results[0]["result_ids"]
    if any(result["result_ids"] != canonical for result in results[1:]):
        raise AssertionError("query variants are not result-equivalent")
    for result in results:
        result.pop("result_ids")
    print(json.dumps({
        "sqlite_version": sqlite3.sqlite_version,
        "fixture_rows": args.rows,
        "workspace": WORKSPACE,
        "principal": PRINCIPAL,
        "cursor_depth_fraction": 0.9,
        "page_size": PAGE_SIZE,
        "repetitions": args.repetitions,
        "result_equivalence": True,
        "variants": results,
    }, indent=2, sort_keys=True))
    connection.close()


if __name__ == "__main__":
    main()
