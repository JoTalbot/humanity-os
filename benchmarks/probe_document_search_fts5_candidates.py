"""Synthetic FTS5 trigram candidate probe for DocumentStore substring search.

The index stores Python-casefolded chunk text. FTS5 is candidate retrieval only:
every candidate is rechecked with the exact Python all-term substring predicate.
"""
from __future__ import annotations

import argparse
import json
import re
import sqlite3
import statistics
import time


TERM_RE = re.compile(r"[\\w-]{2,}", re.UNICODE)


def terms_for(query: str) -> list[str]:
    # Match DocumentStore.search(): casefold before extracting at most 12 terms.
    return TERM_RE.findall(query.casefold())[:12]


def build_database(
    documents: int, chunks_per_document: int
) -> tuple[sqlite3.Connection, int, int]:
    connection = sqlite3.connect(":memory:")
    connection.execute("PRAGMA temp_store = MEMORY")
    connection.executescript("""
        CREATE TABLE documents (
            id INTEGER PRIMARY KEY, created_at INTEGER NOT NULL
        );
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
            if ordinal % 7 == 0:
                content += "Український документ "
            if ordinal % 13 == 0:
                content += "café Straße "
            if ordinal % 17 == 0:
                content += "alpha-beta "
            chunk_rows.append((chunk_id, document_id, ordinal, content))
    connection.executemany(
        "INSERT INTO document_chunks VALUES (?, ?, ?, ?)", chunk_rows
    )
    base_pages = connection.execute("PRAGMA page_count").fetchone()[0]
    connection.execute(
        "CREATE VIRTUAL TABLE chunk_search USING fts5("
        "content, tokenize='trigram')"
    )
    connection.executemany(
        "INSERT INTO chunk_search(rowid, content) VALUES (?, ?)",
        [(row[0], row[3].casefold()) for row in chunk_rows],
    )
    connection.commit()
    indexed_pages = connection.execute("PRAGMA page_count").fetchone()[0]
    return connection, base_pages, indexed_pages


def baseline(
    connection: sqlite3.Connection, terms: list[str], limit: int
) -> tuple[list[int], int]:
    sql = (
        "SELECT c.id, c.content FROM document_chunks c "
        "JOIN documents d ON d.id = c.document_id "
        "ORDER BY d.created_at DESC, c.ordinal ASC"
    )
    matches: list[int] = []
    visited = 0
    for row_id, content in connection.execute(sql):
        visited += 1
        normalized = content.casefold()
        if all(term in normalized for term in terms):
            matches.append(row_id)
            if len(matches) == limit:
                break
    return matches, visited


def fts_candidates(
    connection: sqlite3.Connection, terms: list[str], limit: int
) -> tuple[list[int], int, str]:
    # Trigram MATCH cannot safely narrow terms shorter than three code points.
    if any(len(term) < 3 for term in terms):
        result, visited = baseline(connection, terms, limit)
        return result, visited, "python-fallback-short-term"
    expression = " AND ".join(
        '"' + term.replace('"', '""') + '"' for term in terms
    )
    sql = (
        "SELECT c.id, c.content FROM chunk_search "
        "JOIN document_chunks c ON c.id = chunk_search.rowid "
        "JOIN documents d ON d.id = c.document_id "
        "WHERE chunk_search MATCH ? "
        "ORDER BY d.created_at DESC, c.ordinal ASC"
    )
    matches: list[int] = []
    candidates = 0
    for row_id, content in connection.execute(sql, (expression,)):
        candidates += 1
        normalized = content.casefold()
        if all(term in normalized for term in terms):
            matches.append(row_id)
            if len(matches) == limit:
                break
    return matches, candidates, "fts5-trigram"


def run_case(
    connection: sqlite3.Connection, query: str, repeats: int
) -> dict:
    terms = terms_for(query)
    expected, baseline_visited = baseline(connection, terms, 50)
    actual, candidate_count, mode = fts_candidates(connection, terms, 50)
    if actual != expected:
        raise RuntimeError(
            f"ordered result IDs differ for {query!r}: "
            f"baseline={expected[:10]} fts={actual[:10]}"
        )
    baseline_ms: list[float] = []
    candidate_ms: list[float] = []
    for _ in range(repeats):
        started = time.perf_counter()
        baseline(connection, terms, 50)
        baseline_ms.append((time.perf_counter() - started) * 1000)
        started = time.perf_counter()
        fts_candidates(connection, terms, 50)
        candidate_ms.append((time.perf_counter() - started) * 1000)
    return {
        "query": query,
        "terms": terms,
        "mode": mode,
        "result_count": len(expected),
        "baseline_rows_visited": baseline_visited,
        "fts_candidates_examined_before_limit": candidate_count,
        "ordered_result_ids_equal": True,
        "baseline_p50_ms": round(statistics.median(baseline_ms), 3),
        "fts_candidate_p50_ms": round(statistics.median(candidate_ms), 3),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--documents", type=int, default=200)
    parser.add_argument("--chunks-per-document", type=int, default=100)
    parser.add_argument("--repeats", type=int, default=9)
    args = parser.parse_args()
    if min(args.documents, args.chunks_per_document, args.repeats) < 1:
        parser.error("all numeric arguments must be positive")
    try:
        build_started = time.perf_counter()
        connection, base_pages, indexed_pages = build_database(
            args.documents, args.chunks_per_document
        )
        build_and_index_ms = (time.perf_counter() - build_started) * 1000
    except sqlite3.OperationalError as exc:
        raise SystemExit(f"SQLite FTS5 trigram unavailable: {exc}") from exc
    cases = {
        "common": "common project",
        "medium": "common mediumgamma",
        "rare": "rarealpha rarebeta",
        "ukrainian": "український документ",
        "casefold": "café strasse",
        "hyphenated": "alpha-beta",
        "short_fallback": "id 12",
    }
    results = {
        name: run_case(connection, query, args.repeats)
        for name, query in cases.items()
    }
    page_size = connection.execute("PRAGMA page_size").fetchone()[0]
    print(json.dumps({
        "benchmark": "document-search-fts5-trigram-candidates",
        "mode": "synthetic-in-memory-sqlite",
        "python_casefold_before_indexing": True,
        "sqlite_version": sqlite3.sqlite_version,
        "documents": args.documents,
        "chunks_per_document": args.chunks_per_document,
        "repeats": args.repeats,
        "total_chunks": args.documents * args.chunks_per_document,
        "database_page_size_bytes": page_size,
        "base_pages_before_fts": base_pages,
        "pages_after_fts": indexed_pages,
        "additional_pages_after_fts": indexed_pages - base_pages,
        "database_build_and_index_ms": round(build_and_index_ms, 3),
        "results": results,
        "limitations": [
            "Synthetic in-memory database; no production schema or workspace/authorship predicates.",
            "Index build and retained database size are not isolated from other fixture storage.",
            "No concurrency, disk-cache, migration, update/delete synchronization, or API latency measured.",
            "FTS5 candidate retrieval is exact-post-filtered but production Unicode and punctuation parity is unproven.",
            "Short terms use the Python scan fallback; not all query shapes are accelerated.",
        ],
    }, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
