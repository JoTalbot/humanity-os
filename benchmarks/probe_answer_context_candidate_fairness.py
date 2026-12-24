"""Probe candidate-window starvation in bounded source-grounded answer contexts.

This is a synthetic SQLite experiment, not a production benchmark. It mirrors
DocumentStore.search's created_at/ordinal ordering and AnswerContextBuilder's
per-document, chunk-count, and character-budget selection order.
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import statistics
import time

DOCUMENTS = 80
CHUNKS_PER_DOCUMENT = 100
MAX_CHUNKS = 8
PER_DOCUMENT_LIMIT = 3
MAX_CONTEXT_CHARS = 8_000
WINDOWS = (50, 100, 200, 400, 800)
REPEATS = 15


def fixture() -> sqlite3.Connection:
    connection = sqlite3.connect(":memory:")
    connection.executescript(
        """
        CREATE TABLE documents (
            id TEXT PRIMARY KEY, filename TEXT NOT NULL, created_at TEXT NOT NULL
        );
        CREATE TABLE document_chunks (
            id TEXT PRIMARY KEY, document_id TEXT NOT NULL,
            ordinal INTEGER NOT NULL, content TEXT NOT NULL
        );
        CREATE INDEX chunks_document_ordinal
            ON document_chunks(document_id, ordinal);
        """
    )
    for document_number in range(DOCUMENTS):
        document_id = f"doc-{document_number:04d}"
        # Lexically sortable timestamps put the newest document first.
        created_at = f"2026-12-{(DOCUMENTS-document_number):03d}T00:00:00Z"
        connection.execute(
            "INSERT INTO documents VALUES (?, ?, ?)",
            (document_id, f"source-{document_number:04d}.md", created_at),
        )
        for ordinal in range(CHUNKS_PER_DOCUMENT):
            connection.execute(
                "INSERT INTO document_chunks VALUES (?, ?, ?, ?)",
                (
                    f"{document_id}-chunk-{ordinal:03d}",
                    document_id,
                    ordinal,
                    f"needle provenance evidence document {document_number} chunk {ordinal}.",
                ),
            )
    connection.commit()
    return connection


def build(connection: sqlite3.Connection, candidate_window: int) -> dict:
    rows = connection.execute(
        """
        SELECT d.id, d.filename, c.id, c.ordinal, c.content
        FROM document_chunks AS c
        JOIN documents AS d ON d.id = c.document_id
        WHERE d.id IS NOT NULL
        ORDER BY d.created_at DESC, c.ordinal ASC
        """
    )
    candidates = []
    for row in rows:
        # Mirrors the current all-terms casefold membership check.
        normalized = row[4].casefold()
        if all(term in normalized for term in ("needle", "provenance")):
            candidates.append(row)
            if len(candidates) == candidate_window:
                break

    selected = []
    omitted = []
    per_document: dict[str, int] = {}
    context_characters = 0
    for row in candidates:
        document_id, _filename, chunk_id, _ordinal, excerpt = row
        if len(selected) >= MAX_CHUNKS:
            reason = "max_chunks"
        elif per_document.get(document_id, 0) >= PER_DOCUMENT_LIMIT:
            reason = "per_document_limit"
        elif context_characters + len(excerpt) > MAX_CONTEXT_CHARS:
            reason = "context_budget"
        else:
            selected.append(row)
            per_document[document_id] = per_document.get(document_id, 0) + 1
            context_characters += len(excerpt)
            continue
        omitted.append((document_id, chunk_id, reason))

    return {
        "candidate_count": len(candidates),
        "selected_count": len(selected),
        "selected_documents": len({row[0] for row in selected}),
        "context_characters": context_characters,
        "omitted_count": len(omitted),
        "selected_ids": [row[2] for row in selected],
    }


def percentile(values: list[float], fraction: float) -> float:
    ordered = sorted(values)
    nearest_rank = int((len(ordered) * fraction) + 0.999999)
    index = max(0, min(len(ordered) - 1, nearest_rank - 1))
    return ordered[index]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repeats", type=int, default=REPEATS)
    args = parser.parse_args()
    if args.repeats < 1:
        parser.error("--repeats must be >= 1")

    connection = fixture()
    results = []
    for window in WINDOWS:
        samples = []
        outcome = None
        for _ in range(args.repeats):
            started = time.perf_counter_ns()
            current = build(connection, window)
            samples.append((time.perf_counter_ns() - started) / 1_000_000)
            if outcome is None:
                outcome = current
            else:
                assert current == outcome, "selection must be deterministic"
        assert outcome is not None
        results.append(
            {
                "candidate_window": window,
                "selected_chunks": outcome["selected_count"],
                "selected_documents": outcome["selected_documents"],
                "omitted_candidates": outcome["omitted_count"],
                "context_characters": outcome["context_characters"],
                "latency_ms_p50": round(statistics.median(samples), 4),
                "latency_ms_p95": round(percentile(samples, 0.95), 4),
                "selected_ids": outcome["selected_ids"],
            }
        )

    baseline = results[0]
    assert baseline["selected_chunks"] == PER_DOCUMENT_LIMIT
    assert baseline["selected_documents"] == 1
    assert results[2]["selected_chunks"] == 2 * PER_DOCUMENT_LIMIT
    assert results[2]["selected_documents"] == 2
    assert results[3]["selected_chunks"] == MAX_CHUNKS
    assert results[3]["selected_documents"] == 3
    assert all(item["selected_chunks"] <= MAX_CHUNKS for item in results)

    connection.close()
    print(
        json.dumps(
            {
                "fixture": {
                    "documents": DOCUMENTS,
                    "chunks_per_document": CHUNKS_PER_DOCUMENT,
                    "matching_chunks": DOCUMENTS * CHUNKS_PER_DOCUMENT,
                    "max_chunks": MAX_CHUNKS,
                    "per_document_limit": PER_DOCUMENT_LIMIT,
                    "max_context_chars": MAX_CONTEXT_CHARS,
                    "repeats": args.repeats,
                },
                "results": results,
                "interpretation": (
                    "A fixed top-50 candidate window is exhausted by the newest "
                    "document before per-document filtering; later matching "
                    "documents are never considered. Increasing the candidate "
                    "window fills the context budget in this synthetic fixture."
                ),
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
