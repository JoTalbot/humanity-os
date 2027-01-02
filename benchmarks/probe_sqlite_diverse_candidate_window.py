"""Synthetic comparison of over-fetch/Python filtering and SQL window capping."""
from __future__ import annotations

import argparse
import json
import math
import sqlite3
import statistics
import time
from collections import Counter


def build_db(documents: int, chunks_per_document: int, authorized_fraction: float):
    db = sqlite3.connect(":memory:")
    db.executescript("""
        CREATE TABLE documents (
            id TEXT PRIMARY KEY, created_at INTEGER NOT NULL,
            workspace_id TEXT NOT NULL
        );
        CREATE TABLE chunks (
            id TEXT PRIMARY KEY, document_id TEXT NOT NULL,
            ordinal INTEGER NOT NULL, term TEXT NOT NULL, excerpt TEXT NOT NULL
        );
        CREATE TABLE authorship (
            document_id TEXT NOT NULL, principal_id TEXT NOT NULL,
            PRIMARY KEY(document_id, principal_id)
        );
        CREATE INDEX chunks_term_doc_ordinal
            ON chunks(term, document_id, ordinal);
    """)
    docs, chunks, authors = [], [], []
    for d in range(documents):
        doc_id = f"doc-{d:05d}"
        docs.append((doc_id, documents - d, "workspace-a" if d % 5 else "workspace-b"))
        if d < max(1, int(documents * authorized_fraction)):
            authors.append((doc_id, "owner"))
        for c in range(chunks_per_document):
            chunks.append((f"{doc_id}-chunk-{c:04d}", doc_id, c, "needle", "x" * 80))
    db.executemany("INSERT INTO documents VALUES (?, ?, ?)", docs)
    db.executemany("INSERT INTO chunks VALUES (?, ?, ?, ?, ?)", chunks)
    db.executemany("INSERT INTO authorship VALUES (?, ?)", authors)
    db.commit()
    return db


NAIVE_SQL = """
SELECT c.id, c.document_id, c.ordinal
FROM chunks c JOIN documents d ON d.id = c.document_id
WHERE c.term = ? AND d.workspace_id = ?
  AND EXISTS (SELECT 1 FROM authorship a
              WHERE a.document_id = d.id AND a.principal_id = ?)
ORDER BY d.created_at DESC, c.ordinal ASC
LIMIT ?
"""

WINDOW_SQL = """
WITH ranked AS (
    SELECT c.id, c.document_id, c.ordinal, d.created_at,
           ROW_NUMBER() OVER (
               PARTITION BY c.document_id ORDER BY c.ordinal ASC
           ) AS document_rank
    FROM chunks c JOIN documents d ON d.id = c.document_id
    WHERE c.term = ? AND d.workspace_id = ?
      AND EXISTS (SELECT 1 FROM authorship a
                  WHERE a.document_id = d.id AND a.principal_id = ?)
)
SELECT id, document_id, ordinal, created_at
FROM ranked WHERE document_rank <= ?
ORDER BY created_at DESC, ordinal ASC, document_id ASC
LIMIT ?
"""


def measure(db, sql, params, repeats):
    times, steps, results = [], [], []
    for _ in range(repeats):
        opcodes = 0

        def progress():
            nonlocal opcodes
            opcodes += 1
            return 0

        db.set_progress_handler(progress, 1)
        start = time.perf_counter_ns()
        rows = db.execute(sql, params).fetchall()
        times.append((time.perf_counter_ns() - start) / 1_000_000)
        db.set_progress_handler(None, 0)
        steps.append(opcodes)
        results.append(rows)
    if any(rows != results[0] for rows in results[1:]):
        raise RuntimeError("non-deterministic query result")
    ordered = sorted(times)
    return {
        "rows_returned": len(results[0]),
        "candidate_documents": len({row[1] for row in results[0]}),
        "vm_opcodes_median": int(statistics.median(steps)),
        "latency_ms_median": round(statistics.median(times), 4),
        "latency_ms_p95_nearest_rank": round(
            ordered[math.ceil(0.95 * len(ordered)) - 1], 4
        ),
        "rows": results[0],
    }


def pack(rows, per_document_limit, max_chunks):
    counts = Counter()
    selected = []
    for row in rows:
        if counts[row[1]] >= per_document_limit:
            continue
        selected.append(row[0])
        counts[row[1]] += 1
        if len(selected) == max_chunks:
            break
    return selected


def run(args):
    db = build_db(args.documents, args.chunks_per_document, args.authorized_fraction)
    base = ("needle", "workspace-a", "owner")
    overfetch = measure(
        db, NAIVE_SQL, (*base, args.candidate_window), args.repeats
    )
    window = measure(
        db, WINDOW_SQL,
        (*base, args.per_document_limit, args.max_chunks), args.repeats
    )
    packed = pack(overfetch["rows"], args.per_document_limit, args.max_chunks)
    window_ids = [row[0] for row in window["rows"]]
    return {
        "sqlite_version": sqlite3.sqlite_version,
        "fixture": vars(args),
        "overfetch_then_python_cap": {
            "rows_returned": overfetch["rows_returned"],
            "vm_opcodes_median": overfetch["vm_opcodes_median"],
            "latency_ms_median": overfetch["latency_ms_median"],
            "latency_ms_p95_nearest_rank": overfetch["latency_ms_p95_nearest_rank"],
            "packed_chunks": len(packed),
            "packed_documents": len({row[1] for row in overfetch["rows"]
                                     if row[0] in packed}),
        },
        "sql_window_cap": {
            "rows_returned": window["rows_returned"],
            "vm_opcodes_median": window["vm_opcodes_median"],
            "latency_ms_median": window["latency_ms_median"],
            "latency_ms_p95_nearest_rank": window["latency_ms_p95_nearest_rank"],
            "packed_chunks": len(window_ids),
            "packed_documents": window["candidate_documents"],
        },
        "same_selected_ids": packed == window_ids,
        "limitations": [
            "Synthetic schema and workload; no production query or data.",
            "VM opcodes are not rows-read counts, I/O, or latency forecasts.",
            "Illustrative ACL predicates require exact production-equivalence proof.",
            "No concurrent writers, HTTP, parser, or answer-quality measurement.",
        ],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--documents", type=int, default=80)
    parser.add_argument("--chunks-per-document", type=int, default=100)
    parser.add_argument("--authorized-fraction", type=float, default=1.0)
    parser.add_argument("--candidate-window", type=int, default=50)
    parser.add_argument("--per-document-limit", type=int, default=3)
    parser.add_argument("--max-chunks", type=int, default=8)
    parser.add_argument("--repeats", type=int, default=15)
    args = parser.parse_args()
    if min(args.documents, args.chunks_per_document, args.candidate_window,
           args.per_document_limit, args.max_chunks, args.repeats) <= 0:
        parser.error("integer parameters must be positive")
    if not 0 < args.authorized_fraction <= 1:
        parser.error("--authorized-fraction must be in (0, 1]")
    print(json.dumps(run(args), indent=2))


if __name__ == "__main__":
    main()
