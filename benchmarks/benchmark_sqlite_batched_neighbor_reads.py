#!/usr/bin/env python3
"""Synthetic SQLite probe: per-root neighbor reads versus bounded batched reads.

This isolates SQL round-trip/query-count behavior. It is not a production schema
benchmark and deliberately makes no ReasoningEngine latency or SLO claims.
"""
from __future__ import annotations

import argparse
import math
import sqlite3
import statistics
import time


def percentile(values: list[float], p: float) -> float:
    if not values:
        raise ValueError("percentile requires at least one sample")
    return sorted(values)[max(0, math.ceil(p * len(values)) - 1)]


def fixture(root_count: int, fanout: int) -> tuple[sqlite3.Connection, list[int]]:
    db = sqlite3.connect(":memory:")
    db.execute(
        """CREATE TABLE claim_links (
             workspace_id INTEGER NOT NULL,
             source_claim_id INTEGER NOT NULL,
             target_claim_id INTEGER NOT NULL,
             relation_type TEXT NOT NULL
           )"""
    )
    db.execute(
        "CREATE INDEX ix_claim_links_workspace_source "
        "ON claim_links(workspace_id, source_claim_id)"
    )
    rows = [
        (7, root, root * 1000 + edge, ("supports", "rebuts", "qualifies")[edge % 3])
        for root in range(1, root_count + 1)
        for edge in range(fanout)
    ]
    db.executemany(
        "INSERT INTO claim_links VALUES (?, ?, ?, ?)", rows
    )
    db.commit()
    return db, list(range(1, root_count + 1))


def per_root(db: sqlite3.Connection, roots: list[int]) -> dict[int, list[tuple[int, str]]]:
    result: dict[int, list[tuple[int, str]]] = {}
    for root in roots:
        rows = db.execute(
            """SELECT target_claim_id, relation_type
               FROM claim_links
               WHERE workspace_id = ? AND source_claim_id = ?
               ORDER BY target_claim_id, relation_type""",
            (7, root),
        ).fetchall()
        result[root] = rows
    return result


def batched(
    db: sqlite3.Connection, roots: list[int], chunk_size: int
) -> dict[int, list[tuple[int, str]]]:
    result: dict[int, list[tuple[int, str]]] = {root: [] for root in roots}
    for start in range(0, len(roots), chunk_size):
        chunk = roots[start : start + chunk_size]
        placeholders = ",".join("?" for _ in chunk)
        rows = db.execute(
            f"""SELECT source_claim_id, target_claim_id, relation_type
                FROM claim_links
                WHERE workspace_id = ? AND source_claim_id IN ({placeholders})
                ORDER BY source_claim_id, target_claim_id, relation_type""",
            (7, *chunk),
        ).fetchall()
        for source, target, relation in rows:
            result[source].append((target, relation))
    return result


def measure(fn, repeats: int) -> tuple[float, float]:
    samples = []
    for _ in range(repeats):
        start = time.perf_counter_ns()
        fn()
        samples.append((time.perf_counter_ns() - start) / 1_000_000)
    return statistics.median(samples), percentile(samples, 0.95)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--roots", type=int, nargs="+", default=[10, 50, 100, 500])
    parser.add_argument("--fanout", type=int, default=8)
    parser.add_argument("--chunk-size", type=int, default=400)
    parser.add_argument("--repeats", type=int, default=40)
    args = parser.parse_args()
    if min(args.roots) < 1 or args.fanout < 1 or args.chunk_size < 1 or args.repeats < 2:
        parser.error("roots, fanout, chunk-size must be positive; repeats must be >= 2")

    print("roots,fanout,per_root_queries,batch_queries,per_root_p50_ms,per_root_p95_ms,batch_p50_ms,batch_p95_ms")
    for count in args.roots:
        db, roots = fixture(count, args.fanout)
        reference = per_root(db, roots)
        candidate = batched(db, roots, args.chunk_size)
        assert candidate == reference, f"output mismatch for {count} roots"
        per_count = count
        batch_count = math.ceil(count / args.chunk_size)
        per_p50, per_p95 = measure(lambda: per_root(db, roots), args.repeats)
        batch_p50, batch_p95 = measure(
            lambda: batched(db, roots, args.chunk_size), args.repeats
        )
        print(
            f"{count},{args.fanout},{per_count},{batch_count},"
            f"{per_p50:.4f},{per_p95:.4f},{batch_p50:.4f},{batch_p95:.4f}"
        )
        db.close()


if __name__ == "__main__":
    main()
