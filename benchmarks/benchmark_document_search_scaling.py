"""Measure the scaling envelope of the current production DocumentStore.search path.

Run from an installed checkout:
    python benchmarks/benchmark_document_search_scaling.py --scales 100,1000,5000

The probe imports and calls the real DocumentStore implementation. Each synthetic
document fits in one production chunk, so --scales is also the chunk count.
"""
from __future__ import annotations

import argparse
import json
import math
import statistics
import tempfile
import time
from pathlib import Path

from humanity_os.documents import CHUNK_SIZE, DocumentStore


def percentile(values: list[float], fraction: float) -> float:
    ordered = sorted(values)
    return ordered[max(0, math.ceil(len(ordered) * fraction) - 1)]


def make_document(index: int, count: int) -> str:
    marker = "oldtarget" if index == 0 else "newtarget" if index == count - 1 else "ordinary"
    prefix = f"document {index:08d} {marker} "
    filler = "alpha beta gamma delta epsilon zeta eta theta "
    content = (prefix + filler * (CHUNK_SIZE // len(filler) + 2))[: CHUNK_SIZE - 1]
    if len(content) != CHUNK_SIZE - 1:
        raise RuntimeError("synthetic document did not reach the one-chunk target length")
    return content


def measure(store: DocumentStore, query: str, repeats: int, warmups: int) -> dict:
    for _ in range(warmups):
        store.search(query, limit=20)
    samples_ms = []
    result_count = None
    for _ in range(repeats):
        started = time.perf_counter_ns()
        results = store.search(query, limit=20)
        samples_ms.append((time.perf_counter_ns() - started) / 1_000_000)
        result_count = len(results)
    return {
        "result_count": result_count,
        "median_ms": round(statistics.median(samples_ms), 3),
        "p95_ms": round(percentile(samples_ms, 0.95), 3),
        "samples_ms": [round(value, 3) for value in samples_ms],
    }


def query_plan(store: DocumentStore) -> list[str]:
    sql = """EXPLAIN QUERY PLAN
        SELECT d.id AS document_id, d.filename, d.media_type,
               d.content_hash AS document_hash, d.created_at, c.id AS chunk_id,
               c.ordinal, c.start_offset, c.end_offset, c.content_hash AS chunk_hash,
               c.content AS excerpt
        FROM document_chunks c JOIN documents d ON d.id = c.document_id
        ORDER BY d.created_at DESC, c.ordinal ASC"""
    with store._connect() as connection:
        return [str(row["detail"]) for row in connection.execute(sql)]


def run_scale(scale: int, repeats: int, warmups: int) -> dict:
    with tempfile.TemporaryDirectory(prefix="humanity-document-search-") as temporary:
        database = Path(temporary) / "documents.sqlite3"
        store = DocumentStore(database)
        setup_started = time.perf_counter_ns()
        for index in range(scale):
            store.create(
                f"synthetic-{index:08d}.txt",
                make_document(index, scale),
            )
        setup_ms = (time.perf_counter_ns() - setup_started) / 1_000_000

        with store._connect() as connection:
            actual_chunks = connection.execute(
                "SELECT COUNT(*) AS count FROM document_chunks"
            ).fetchone()["count"]
        if actual_chunks != scale:
            raise RuntimeError(f"expected {scale} chunks, found {actual_chunks}")

        scenarios = {
            "recent_single_match": "newtarget",
            "old_single_match": "oldtarget",
            "no_match": "missingtarget",
        }
        results = {
            name: measure(store, query, repeats, warmups)
            for name, query in scenarios.items()
        }
        if results["recent_single_match"]["result_count"] != 1:
            raise RuntimeError("recent-hit fixture did not produce exactly one result")
        if results["old_single_match"]["result_count"] != 1:
            raise RuntimeError("old-hit fixture did not produce exactly one result")
        if results["no_match"]["result_count"] != 0:
            raise RuntimeError("no-match fixture unexpectedly produced results")
        return {
            "chunks": actual_chunks,
            "setup_ms": round(setup_ms, 3),
            "queries": results,
            "query_plan_unscoped": query_plan(store),
        }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scales", default="100,1000,5000")
    parser.add_argument("--repeats", type=int, default=9)
    parser.add_argument("--warmups", type=int, default=2)
    args = parser.parse_args()
    try:
        scales = [int(value) for value in args.scales.split(",")]
    except ValueError as exc:
        parser.error(f"invalid --scales value: {exc}")
    if not scales or any(value < 2 or value > 20_000 for value in scales):
        parser.error("each scale must be between 2 and 20000 chunks")
    if not 3 <= args.repeats <= 101 or not 0 <= args.warmups <= 20:
        parser.error("--repeats must be 3..101 and --warmups 0..20")

    report = {
        "benchmark": "DocumentStore.search current implementation",
        "method": "real DocumentStore.create + DocumentStore.search",
        "chunk_size": CHUNK_SIZE,
        "repeats": args.repeats,
        "warmups": args.warmups,
        "scales": {
            str(scale): run_scale(scale, args.repeats, args.warmups)
            for scale in scales
        },
        "interpretation": [
            "recent_single_match can stop after finding the first matching chunk",
            "old_single_match and no_match require scanning the remaining ordered rows",
            "timings include per-call SQLite connection setup",
            "results are local synthetic measurements, not production workload claims",
        ],
    }
    print(json.dumps(report, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
