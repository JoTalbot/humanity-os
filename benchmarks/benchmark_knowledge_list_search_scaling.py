"""Measure KnowledgeStore.list substring-search scaling on a synthetic corpus.

Research-only: seeds the real KnowledgeStore API and does not change production
schema or query behavior. Run with:
    python benchmarks/benchmark_knowledge_list_search_scaling.py
"""
from __future__ import annotations

import argparse
import json
import math
import sqlite3
import statistics
import tempfile
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from humanity_os.models import KnowledgeRecord
from humanity_os.store import KnowledgeStore

SCENARIOS = {
    "recent_dense": ("needle_recent", "newest 50 records"),
    "sparse": ("needle_sparse", "one match per 1,000 records"),
    "old_single": ("needle_old", "oldest record only"),
    "no_match": ("needle_absent", "no matching record"),
}


def seed_corpus(store: KnowledgeStore, size: int) -> dict[str, int]:
    """Seed records through the production create method with known match density."""
    if size < 1:
        raise ValueError("size must be positive")
    base = datetime.now(UTC) - timedelta(seconds=size)
    counts = {"recent_dense": 0, "sparse": 0, "old_single": 0}
    for index in range(size):
        markers: list[str] = []
        if index >= max(0, size - 50):
            markers.append("needle_recent")
            counts["recent_dense"] += 1
        if index % 1_000 == 0:
            markers.append("needle_sparse")
            counts["sparse"] += 1
        if index == 0:
            markers.append("needle_old")
            counts["old_single"] += 1
        created_at = base + timedelta(microseconds=index)
        record = KnowledgeRecord(
            kind="observation",
            title=f"Benchmark record {index:08d}",
            content=f"Deterministic synthetic payload {index}. {' '.join(markers)}",
            visibility="private",
            created_at=created_at,
            updated_at=created_at,
        )
        store.create(record)
    counts["no_match"] = 0
    return counts


def percentile(values: list[float], fraction: float) -> float:
    """Return a nearest-rank percentile without requiring a statistics dependency."""
    if not values:
        raise ValueError("values cannot be empty")
    ordered = sorted(values)
    index = max(0, math.ceil(fraction * len(ordered)) - 1)
    return ordered[index]


def measure_case(
    store: KnowledgeStore, query: str, *, repeats: int, limit: int
) -> dict[str, Any]:
    """Warm the query once, then measure the actual store method."""
    if repeats < 1 or not 1 <= limit <= 1_000:
        raise ValueError("repeats must be positive and limit must be between 1 and 1000")
    warm = store.list(limit=limit, query=query)
    samples: list[float] = []
    result_count = len(warm)
    for _ in range(repeats):
        started = time.perf_counter()
        results = store.list(limit=limit, query=query)
        samples.append(time.perf_counter() - started)
        result_count = len(results)
    return {
        "query": query,
        "returned": result_count,
        "repeats": repeats,
        "p50_ms": round(statistics.median(samples) * 1_000, 3),
        "p95_ms": round(percentile(samples, 0.95) * 1_000, 3),
        "samples_ms": [round(value * 1_000, 3) for value in samples],
    }


def query_plan(database_path: Path) -> list[str]:
    """Capture the current list query's relevant SQLite plan."""
    with sqlite3.connect(database_path) as connection:
        rows = connection.execute(
            """EXPLAIN QUERY PLAN
               SELECT payload FROM knowledge
               WHERE workspace_id = ? AND payload LIKE ? ESCAPE '!'
               ORDER BY created_at DESC, id DESC LIMIT ?""",
            ("workspace:local-owner", "%needle_absent%", 50),
        ).fetchall()
    return [str(row[3]) for row in rows]


def run_size(size: int, *, repeats: int, limit: int) -> dict[str, Any]:
    with tempfile.TemporaryDirectory(prefix="humanity-knowledge-search-") as directory:
        database_path = Path(directory) / "knowledge.sqlite3"
        store = KnowledgeStore(database_path)
        started = time.perf_counter()
        match_counts = seed_corpus(store, size)
        seed_seconds = time.perf_counter() - started
        cases: dict[str, Any] = {}
        for name, (query, description) in SCENARIOS.items():
            result = measure_case(store, query, repeats=repeats, limit=limit)
            result.update(
                {
                    "description": description,
                    "known_matches": match_counts[name],
                }
            )
            cases[name] = result
        return {
            "rows": size,
            "seed_seconds": round(seed_seconds, 3),
            "query_plan": query_plan(database_path),
            "cases": cases,
        }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sizes", nargs="+", type=int, default=[100, 1_000, 5_000])
    parser.add_argument("--repeats", type=int, default=7)
    parser.add_argument("--limit", type=int, default=50)
    args = parser.parse_args()
    if any(size < 1 for size in args.sizes):
        parser.error("all sizes must be positive")
    if args.repeats < 1:
        parser.error("--repeats must be positive")
    if not 1 <= args.limit <= 1_000:
        parser.error("--limit must be between 1 and 1000")
    report = {
        "benchmark": "KnowledgeStore.list substring search",
        "method": "real KnowledgeStore.create/list; one local SQLite database per corpus size",
        "repeats": args.repeats,
        "limit": args.limit,
        "results": [
            run_size(size, repeats=args.repeats, limit=args.limit)
            for size in args.sizes
        ],
    }
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
