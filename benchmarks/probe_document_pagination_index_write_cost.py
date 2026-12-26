"""Measure SQLite storage and insert-cost trade-offs for pagination indexes.

Research-only synthetic probe. This does not alter production schema or claim
that an index should be adopted.
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import statistics
import time


INDEXES = {
    "workspace_only": (
        "CREATE INDEX idx_documents_workspace ON documents(workspace_id)",
        "idx_documents_workspace",
    ),
    "composite": (
        "CREATE INDEX idx_documents_workspace_created_id "
        "ON documents(workspace_id, created_at DESC, id DESC)",
        "idx_documents_workspace_created_id",
    ),
)


def percentile(values: list[float], fraction: float) -> float:
    ordered = sorted(values)
    candidate = int((len(ordered) - 1) * fraction + 0.999999)
    index = max(0, min(len(ordered) - 1, candidate))
    return ordered[index]


def make_rows(count: int) -> list[tuple[str, str, str, str, int]]:
    return [
        (
            f"doc-{number:09d}",
            f"workspace-{number % 10}",
            f"2026-12-{number % 28 + 1:02d}T{number:012d}Z",
            f"synthetic-payload-{number % 97:02d}",
            number,
        )
        for number in range(count)
    ]


def index_storage_bytes(connection: sqlite3.Connection, index_name: str) -> int | None:
    try:
        row = connection.execute(
            "SELECT COALESCE(SUM(pgsize), 0) FROM dbstat WHERE name = ?",
            (index_name,),
        ).fetchone()
    except sqlite3.OperationalError:
        return None
    return int(row[0])


def run_variant(name: str, rows: list[tuple[str, str, str, str, int]]) -> dict:
    connection = sqlite3.connect(":memory:")
    connection.execute("PRAGMA page_size = 4096")
    connection.execute(
        """CREATE TABLE documents (
            id TEXT PRIMARY KEY,
            workspace_id TEXT NOT NULL,
            created_at TEXT NOT NULL,
            filename TEXT NOT NULL,
            character_count INTEGER NOT NULL
        )"""
    )
    create_index, index_name = INDEXES[name]
    connection.execute(create_index)
    connection.commit()

    started = time.perf_counter_ns()
    connection.execute("BEGIN IMMEDIATE")
    connection.executemany(
        """INSERT INTO documents
           (id, workspace_id, created_at, filename, character_count)
           VALUES (?, ?, ?, ?, ?)""",
        rows,
    )
    connection.commit()
    insert_ms = (time.perf_counter_ns() - started) / 1_000_000

    index_bytes = index_storage_bytes(connection, index_name)
    page_count = int(connection.execute("PRAGMA page_count").fetchone()[0])
    page_size = int(connection.execute("PRAGMA page_size").fetchone()[0])
    freelist_count = int(connection.execute("PRAGMA freelist_count").fetchone()[0])
    plan = [
        str(row[3])
        for row in connection.execute(
            """EXPLAIN QUERY PLAN
               SELECT id, filename, character_count FROM documents
               WHERE workspace_id = ?
               ORDER BY created_at DESC, id DESC LIMIT 30""",
            ("workspace-3",),
        )
    ]
    result = {
        "index": index_name,
        "rows_inserted": len(rows),
        "insert_ms": round(insert_ms, 4),
        "index_bytes": index_bytes,
        "database_page_bytes": page_count * page_size,
        "page_count": page_count,
        "freelist_count": freelist_count,
        "query_plan": plan,
    }
    connection.close()
    return result


def summarize(samples: list[dict]) -> dict:
    insert_times = [sample["insert_ms"] for sample in samples]
    index_sizes = [sample["index_bytes"] for sample in samples]
    database_sizes = [sample["database_page_bytes"] for sample in samples]
    return {
        "insert_ms": {
            "p50": round(statistics.median(insert_times), 4),
            "p95": round(percentile(insert_times, 0.95), 4),
            "samples": insert_times,
        },
        "index_bytes": {
            "median": (
                int(statistics.median(index_sizes))
                if all(value is not None for value in index_sizes)
                else None
            ),
            "samples": index_sizes,
        },
        "database_page_bytes": {
            "median": int(statistics.median(database_sizes)),
            "samples": database_sizes,
        },
        "query_plan": samples[-1]["query_plan"],
        "rows_inserted": samples[-1]["rows_inserted"],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rows", type=int, default=100_000)
    parser.add_argument("--repetitions", type=int, default=5)
    args = parser.parse_args()
    if args.rows < 100 or args.repetitions < 1:
        parser.error("--rows must be >= 100 and --repetitions must be >= 1")

    rows = make_rows(args.rows)
    reports = {}
    for name in INDEXES:
        samples = [run_variant(name, rows) for _ in range(args.repetitions)]
        reports[name] = summarize(samples)

    print(json.dumps({
        "sqlite_version": sqlite3.sqlite_version,
        "fixture_rows": args.rows,
        "repetitions": args.repetitions,
        "storage_method": (
            "dbstat index pages when available; database_page_bytes "
            "is total allocated pages"
        ),
        "interpretation": (
            "synthetic in-memory bulk insert and storage comparison; "
            "not production write amplification or migration duration"
        ),
        "variants": reports,
    }, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
