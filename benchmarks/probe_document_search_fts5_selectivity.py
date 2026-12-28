"""Research-only FTS5 selectivity envelope probe for document substring search.

Run:
    python benchmarks/probe_document_search_fts5_selectivity.py
    python benchmarks/probe_document_search_fts5_selectivity.py --sizes 3000 12000 30000 --repeats 7
"""
from __future__ import annotations

import argparse
import json
import random
import sqlite3
import statistics
import time

QUERIES = ("needle", "alpha", "the")
SEED = 20261223


def percentile(values: list[float], fraction: float) -> float:
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, int((len(ordered) - 1) * fraction + 0.5)))
    return ordered[index]


def timed_search(connection: sqlite3.Connection, query: str) -> tuple[list[int], int, float]:
    started = time.perf_counter()
    rows = connection.execute(
        "SELECT id, content FROM chunks ORDER BY created_at DESC, ordinal ASC"
    ).fetchall()
    matches = [row_id for row_id, content in rows if query in content.casefold()]
    elapsed = (time.perf_counter() - started) * 1000
    return matches, len(rows), elapsed


def timed_indexed(connection: sqlite3.Connection, query: str) -> tuple[list[int], int, float]:
    started = time.perf_counter()
    rows = connection.execute(
        """SELECT c.id, c.content
           FROM chunks_fts
           JOIN chunks AS c ON c.id = chunks_fts.rowid
           WHERE chunks_fts MATCH ?
           ORDER BY c.created_at DESC, c.ordinal ASC""",
        ('"' + query.replace('"', '""') + '"',),
    ).fetchall()
    candidate_count = len(rows)
    matches = [row_id for row_id, content in rows if query in content.casefold()]
    elapsed = (time.perf_counter() - started) * 1000
    return matches, candidate_count, elapsed


def build_database(row_count: int) -> sqlite3.Connection:
    connection = sqlite3.connect(":memory:")
    connection.executescript(
        """
        CREATE TABLE chunks (
            id INTEGER PRIMARY KEY,
            created_at INTEGER NOT NULL,
            ordinal INTEGER NOT NULL,
            content TEXT NOT NULL,
            canonical_content TEXT NOT NULL
        );
        CREATE VIRTUAL TABLE chunks_fts USING fts5(
            canonical_content,
            content='chunks',
            content_rowid='id',
            tokenize='trigram case_sensitive 1'
        );
        CREATE TRIGGER chunks_ai AFTER INSERT ON chunks BEGIN
            INSERT INTO chunks_fts(rowid, canonical_content)
            VALUES (new.id, new.canonical_content);
        END;
        """
    )
    rng = random.Random(SEED)
    rows = []
    for index in range(row_count):
        density = rng.random()
        parts = [f"document {index:06d}", "common context"]
        if density < 0.01:
            parts.append("needle")
        if density < 0.25:
            parts.append("alpha")
        if density < 0.75:
            parts.append("the")
        content = " ".join(parts) + (" filler content " * (1 + index % 4))
        rows.append((index + 1, index, index % 5, content, content.casefold()))
    connection.executemany(
        """INSERT INTO chunks(id, created_at, ordinal, content, canonical_content)
           VALUES (?, ?, ?, ?, ?)""",
        rows,
    )
    connection.commit()
    return connection


def run_size(row_count: int, repeats: int) -> dict[str, object]:
    connection = build_database(row_count)
    result: dict[str, object] = {}
    for query in QUERIES:
        scan_samples: list[float] = []
        indexed_samples: list[float] = []
        candidate_count = 0
        hit_count = 0
        equivalent = True
        for _ in range(repeats):
            scan_ids, _scanned_rows, scan_ms = timed_search(connection, query)
            indexed_ids, candidate_count, indexed_ms = timed_indexed(connection, query)
            equivalent = equivalent and scan_ids == indexed_ids
            hit_count = len(scan_ids)
            scan_samples.append(scan_ms)
            indexed_samples.append(indexed_ms)
        result[query] = {
            "candidate_rows": candidate_count,
            "final_hits": hit_count,
            "candidate_to_hit_ratio": round(candidate_count / max(hit_count, 1), 3),
            "ordered_ids_equivalent": equivalent,
            "scan_p50_ms": round(statistics.median(scan_samples), 4),
            "scan_p95_ms": round(percentile(scan_samples, 0.95), 4),
            "fts_p50_ms": round(statistics.median(indexed_samples), 4),
            "fts_p95_ms": round(percentile(indexed_samples, 0.95), 4),
            "fts_over_scan_p50": round(
                statistics.median(indexed_samples) / max(statistics.median(scan_samples), 0.0001),
                3,
            ),
        }
    connection.close()
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sizes", type=int, nargs="+", default=[3000, 12000, 30000])
    parser.add_argument("--repeats", type=int, default=7)
    args = parser.parse_args()
    if args.repeats < 1 or any(size < 1 for size in args.sizes):
        parser.error("sizes and repeats must be positive")
    report = {
        "python_sqlite": sqlite3.sqlite_version,
        "seed": SEED,
        "repeats": args.repeats,
        "distribution": {
            "needle": "approximately 1% of rows",
            "alpha": "approximately 25% of rows",
            "the": "approximately 75% of rows",
        },
        "sizes": {str(size): run_size(size, args.repeats) for size in args.sizes},
        "limits": [
            "Synthetic in-memory SQLite corpus; no production traffic or SLO claim.",
            "Single process and writer; no WAL, concurrency, crash, or storage measurement.",
            "The scan and FTS paths both fetch and order rows; timings are local comparative observations.",
            "No production code, schema, query path, authorization, or migration is changed.",
        ],
    }
    print(json.dumps(report, indent=2, sort_keys=True))
    if any(
        not item["ordered_ids_equivalent"]
        for size_result in report["sizes"].values()
        for item in size_result.values()
    ):
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
