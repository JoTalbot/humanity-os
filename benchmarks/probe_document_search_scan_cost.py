"""Synthetic scan-cost probe for DocumentStore's ordered substring search.

This probe compares the current Python post-filter shape with an equivalent
SQLite-side ASCII substring predicate. It is not a production implementation.
"""
from __future__ import annotations

import argparse
import json
import statistics
import sqlite3
import time


def build_database(documents: int, chunks_per_document: int) -> sqlite3.Connection:
    connection = sqlite3.connect(":memory:")
    connection.executescript("""
        CREATE TABLE documents (id INTEGER PRIMARY KEY, created_at INTEGER NOT NULL);
        CREATE TABLE document_chunks (
            id INTEGER PRIMARY KEY, document_id INTEGER NOT NULL,
            ordinal INTEGER NOT NULL, content TEXT NOT NULL
        );
    """)
    chunk_rows = []
    chunk_id = 0
    for document_id in range(documents):
        connection.execute(
            "INSERT INTO documents VALUES (?, ?)",
            (document_id, documents - document_id),
        )
        for ordinal in range(chunks_per_document):
            chunk_id += 1
            content = f"common knowledge project chunk {document_id} {ordinal} "
            if chunk_id % 100 == 0:
                content += "rarealpha rarebeta "
            if ordinal % 10 == 0:
                content += "mediumgamma "
            chunk_rows.append((chunk_id, document_id, ordinal, content))
    connection.executemany(
        "INSERT INTO document_chunks VALUES (?, ?, ?, ?)", chunk_rows
    )
    connection.commit()
    return connection


def compare_case(
    connection: sqlite3.Connection, terms: list[str], repeats: int
) -> dict:
    select = (
        "SELECT c.id, c.content FROM document_chunks c "
        "JOIN documents d ON d.id = c.document_id"
    )
    order = " ORDER BY d.created_at DESC, c.ordinal ASC"

    def current_shape() -> tuple[list[int], int]:
        matches: list[int] = []
        visited = 0
        for row in connection.execute(select + order):
            visited += 1
            normalized = row[1].casefold()
            if all(term in normalized for term in terms):
                matches.append(row[0])
                if len(matches) == 50:
                    break
        return matches, visited

    predicate = " AND ".join("instr(c.content, ?) > 0" for _ in terms)
    def sqlite_filter() -> list[int]:
        query = select + " WHERE " + predicate + order
        return [
            row[0]
            for row in connection.execute(query, terms).fetchmany(50)
        ]

    expected, visited = current_shape()
    actual = sqlite_filter()
    if expected != actual:
        raise RuntimeError("candidate SQL changed ordered result IDs")

    current_ms: list[float] = []
    sqlite_ms: list[float] = []
    for _ in range(repeats):
        started = time.perf_counter()
        current_shape()
        current_ms.append((time.perf_counter() - started) * 1000)
        started = time.perf_counter()
        sqlite_filter()
        sqlite_ms.append((time.perf_counter() - started) * 1000)

    return {
        "terms": terms,
        "result_count": len(expected),
        "current_python_rows_visited": visited,
        "total_chunks": connection.execute(
            "SELECT COUNT(*) FROM document_chunks"
        ).fetchone()[0],
        "current_python_p50_ms": round(statistics.median(current_ms), 3),
        "sqlite_predicate_p50_ms": round(statistics.median(sqlite_ms), 3),
        "ordered_ids_equal": True,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--documents", type=int, default=200)
    parser.add_argument("--chunks-per-document", type=int, default=100)
    parser.add_argument("--repeats", type=int, default=9)
    args = parser.parse_args()
    if min(args.documents, args.chunks_per_document, args.repeats) < 1:
        parser.error("all numeric arguments must be positive")

    connection = build_database(args.documents, args.chunks_per_document)
    cases = {
        "common": ["common", "project"],
        "medium": ["common", "mediumgamma"],
        "rare": ["rarealpha", "rarebeta"],
    }
    results = {
        name: compare_case(connection, terms, args.repeats)
        for name, terms in cases.items()
    }
    print(json.dumps({
        "benchmark": "document-search-scan-cost",
        "mode": "synthetic-in-memory-sqlite",
        "sqlite_version": sqlite3.sqlite_version,
        "documents": args.documents,
        "chunks_per_document": args.chunks_per_document,
        "repeats": args.repeats,
        "results": results,
        "limitations": [
            "ASCII-only terms; SQLite instr is not Unicode casefold-equivalent.",
            "No production database, workspace authorship predicates, or FTS index.",
            "Synthetic content and in-memory SQLite do not model disk/cache behavior.",
            "Timing is local exploratory evidence, not a capacity or SLO forecast.",
        ],
    }, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
