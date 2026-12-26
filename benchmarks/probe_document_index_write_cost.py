"""Measure SQLite document-index write and storage overhead.

Research-only synthetic probe. It compares insertion with no secondary index,
the workspace-only index, and the proposed workspace/order composite index.
It does not model application concurrency, durable disk I/O, chunks, or API
latency and must not be used as a production capacity forecast.
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import statistics
import time


INDEXES = {
    "no_secondary_index": None,
    "workspace_only": (
        "CREATE INDEX idx_documents_workspace ON documents(workspace_id)"
    ),
    "workspace_created_id": (
        "CREATE INDEX idx_documents_workspace_created_id "
        "ON documents(workspace_id, created_at DESC, id DESC)"
    ),
}


def build_rows(count: int) -> list[tuple[object, ...]]:
    return [
        (
            f"doc-{number:09d}",
            f"workspace-{number % 10}",
            f"2026-12-{number % 28 + 1:02d}T{number:012d}Z",
            f"file-{number % 100}.txt",
            f"{number:064x}",
            100 + number % 900,
            number % 8 + 1,
            "ready",
            "x" * (256 + number % 512),
        )
        for number in range(count)
    ]


def _index_size(connection: sqlite3.Connection, index_name: str) -> int | None:
    try:
        row = connection.execute(
            "SELECT sum(pgsize) FROM dbstat WHERE name = ?", (index_name,)
        ).fetchone()
    except sqlite3.OperationalError:
        return None
    return int(row[0]) if row and row[0] is not None else 0


def run_variant(
    name: str, index_sql: str | None, rows: list[tuple[object, ...]],
    repetitions: int,
) -> dict[str, object]:
    samples_ms: list[float] = []
    page_count = 0
    page_size = 0
    index_bytes: int | None = None
    index_name = {
        "workspace_only": "idx_documents_workspace",
        "workspace_created_id": "idx_documents_workspace_created_id",
    }.get(name)

    for _ in range(repetitions):
        connection = sqlite3.connect(":memory:")
        connection.execute("PRAGMA page_size = 4096")
        connection.execute(
            """CREATE TABLE documents (
                id TEXT PRIMARY KEY,
                workspace_id TEXT NOT NULL,
                created_at TEXT NOT NULL,
                filename TEXT NOT NULL,
                content_hash TEXT NOT NULL,
                character_count INTEGER NOT NULL,
                chunk_count INTEGER NOT NULL,
                status TEXT NOT NULL,
                content TEXT NOT NULL
            )"""
        )
        if index_sql is not None:
            connection.execute(index_sql)

        started = time.perf_counter_ns()
        connection.executemany(
            "INSERT INTO documents VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", rows
        )
        connection.commit()
        samples_ms.append((time.perf_counter_ns() - started) / 1_000_000)

        page_count = int(connection.execute("PRAGMA page_count").fetchone()[0])
        page_size = int(connection.execute("PRAGMA page_size").fetchone()[0])
        if index_name is not None:
            index_bytes = _index_size(connection, index_name)
        connection.close()

    return {
        "variant": name,
        "insert_ms": {
            "p50": round(statistics.median(samples_ms), 2),
            "p95": round(_percentile(samples_ms, 0.95), 2),
            "samples": [round(value, 2) for value in samples_ms],
        },
        "page_count": page_count,
        "database_bytes": page_count * page_size,
        "secondary_index_bytes": index_bytes,
    }


def _percentile(values: list[float], fraction: float) -> float:
    ordered = sorted(values)
    index = max(0, min(len(ordered) - 1, int((len(ordered) - 1) * fraction + 0.999999)))
    return ordered[index]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rows", type=int, default=100_000)
    parser.add_argument("--repetitions", type=int, default=5)
    args = parser.parse_args()
    if args.rows < 100 or args.repetitions < 1:
        parser.error("--rows must be >= 100 and --repetitions must be >= 1")

    rows = build_rows(args.rows)
    results = [
        run_variant(name, index_sql, rows, args.repetitions)
        for name, index_sql in INDEXES.items()
    ]
    print(json.dumps({
        "sqlite_version": sqlite3.sqlite_version,
        "fixture_rows": args.rows,
        "workspace_count": 10,
        "repetitions": args.repetitions,
        "storage_method": (
            "PRAGMA page_count * page_size; dbstat for named index bytes "
            "when available"
        ),
        "timing_scope": "executemany + commit in an in-memory SQLite database",
        "variants": results,
    }, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
