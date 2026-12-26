#!/usr/bin/env python3
"""Synthetic FTS5 trigram candidate-cost probe; never changes production data."""
from __future__ import annotations

import argparse
import json
import sqlite3
import statistics
import tempfile
import time
from pathlib import Path

TERMS = {
    "common": "humanity knowledge",
    "rare": "rareanchor segment",
    "medium": "cohort042 sharedmarker",
}


def percentile(values: list[float], fraction: float) -> float:
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, round((len(ordered) - 1) * fraction))]


def build_database(path: Path, rows: int) -> tuple[int, int, float]:
    with sqlite3.connect(path) as connection:
        connection.execute("PRAGMA journal_mode=OFF")
        connection.execute("PRAGMA synchronous=OFF")
        connection.execute(
            "CREATE TABLE chunks (id INTEGER PRIMARY KEY, content TEXT NOT NULL)"
        )
        batch = []
        for index in range(rows):
            text = f"humanity knowledge document record{index} "
            if index % 100 == 0:
                text += "rareanchor segment "
            if index % 10 == 0:
                text += "cohort042 sharedmarker "
            text += f"topic{index % 37} evidence source"
            batch.append((text,))
            if len(batch) == 1000:
                connection.executemany("INSERT INTO chunks(content) VALUES (?)", batch)
                batch.clear()
        if batch:
            connection.executemany("INSERT INTO chunks(content) VALUES (?)", batch)
        connection.commit()
        base_bytes = connection.execute("PRAGMA page_count").fetchone()[0] * connection.execute(
            "PRAGMA page_size"
        ).fetchone()[0]
        started = time.perf_counter()
        connection.execute(
            "CREATE VIRTUAL TABLE chunk_search USING fts5(content, tokenize='trigram')"
        )
        connection.execute(
            "INSERT INTO chunk_search(rowid, content) SELECT id, lower(content) FROM chunks"
        )
        connection.commit()
        build_ms = (time.perf_counter() - started) * 1000
        indexed_bytes = connection.execute("PRAGMA page_count").fetchone()[0] * connection.execute(
            "PRAGMA page_size"
        ).fetchone()[0]
    return base_bytes, indexed_bytes, build_ms


def scan(path: Path, terms: list[str]) -> tuple[list[int], int]:
    with sqlite3.connect(path) as connection:
        rows = connection.execute("SELECT id, content FROM chunks ORDER BY id").fetchall()
    matches = [
        row_id for row_id, content in rows
        if all(term in content.casefold() for term in terms)
    ]
    return matches, len(rows)


def indexed(path: Path, terms: list[str]) -> tuple[list[int], int]:
    expression = " AND ".join('"' + term.replace('"', '""') + '"' for term in terms)
    with sqlite3.connect(path) as connection:
        candidates = connection.execute(
            "SELECT c.id, c.content FROM chunk_search "
            "JOIN chunks c ON c.id = chunk_search.rowid "
            "WHERE chunk_search MATCH ? ORDER BY c.id",
            (expression,),
        ).fetchall()
    matches = [
        row_id for row_id, content in candidates
        if all(term in content.casefold() for term in terms)
    ]
    return matches, len(candidates)


def measure(path: Path, rows: int, repeats: int) -> dict:
    base_bytes, indexed_bytes, build_ms = build_database(path, rows)
    report = {
        "rows": rows,
        "base_db_bytes": base_bytes,
        "indexed_db_bytes": indexed_bytes,
        "index_extra_bytes": indexed_bytes - base_bytes,
        "index_build_ms": round(build_ms, 3),
        "queries": {},
    }
    for label, query in TERMS.items():
        terms = query.split()
        expected, _ = scan(path, terms)
        scan_times, fts_times, candidate_counts = [], [], []
        for _ in range(repeats):
            started = time.perf_counter()
            actual_scan, _ = scan(path, terms)
            scan_times.append((time.perf_counter() - started) * 1000)
            started = time.perf_counter()
            actual_fts, candidates = indexed(path, terms)
            fts_times.append((time.perf_counter() - started) * 1000)
            if actual_scan != expected or actual_fts != expected:
                raise AssertionError(
                    f"result mismatch rows={rows} query={label}: "
                    f"scan={len(actual_scan)} fts={len(actual_fts)} expected={len(expected)}"
                )
            candidate_counts.append(candidates)
        report["queries"][label] = {
            "matches": len(expected),
            "fts_candidates": max(candidate_counts),
            "candidate_reduction_pct": round(
                100 * (1 - max(candidate_counts) / rows), 2
            ),
            "scan_p50_ms": round(statistics.median(scan_times), 3),
            "fts_p50_ms": round(statistics.median(fts_times), 3),
            "scan_p95_ms": round(percentile(scan_times, 0.95), 3),
            "fts_p95_ms": round(percentile(fts_times, 0.95), 3),
        }
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sizes", default="1000,5000,20000")
    parser.add_argument("--repeats", type=int, default=7)
    args = parser.parse_args()
    sizes = [int(value) for value in args.sizes.split(",")]
    if not sizes or any(value < 100 or value > 100000 for value in sizes):
        parser.error("--sizes must contain integers from 100 to 100000")
    if not 3 <= args.repeats <= 50:
        parser.error("--repeats must be between 3 and 50")
    reports = []
    with tempfile.TemporaryDirectory(prefix="humanity-fts-cost-") as directory:
        for size in sizes:
            reports.append(measure(Path(directory) / f"chunks-{size}.sqlite3", size, args.repeats))
    print(json.dumps({
        "scope": "synthetic SQLite/FTS5 only; not production performance evidence",
        "python_version": __import__("platform").python_version(),
        "sqlite_version": sqlite3.sqlite_version,
        "repeats": args.repeats,
        "reports": reports,
    }, indent=2))


if __name__ == "__main__":
    main()
