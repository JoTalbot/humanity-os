'''Compare DocumentStore substring search with an SQLite FTS5 trigram candidate index.

Research-only: this standalone benchmark does not change production storage code.
It preserves the reference casefold-substring predicate after candidate retrieval.
''' 
from __future__ import annotations

import argparse
import json
import random
import re
import sqlite3
import statistics
import time


def terms_for(query: str) -> list[str]:
    terms = [term for term in re.findall(r"[\\w-]{2,}", query.casefold())][:12]
    if not terms:
        raise ValueError("query must contain at least one word")
    return terms


def reference_search(connection: sqlite3.Connection, query: str, limit: int = 50) -> list[int]:
    terms = terms_for(query)
    rows = connection.execute(
        "SELECT id, content FROM chunks ORDER BY created_at DESC, ordinal ASC"
    )
    found = []
    for row_id, content in rows:
        folded = content.casefold()
        if all(term in folded for term in terms):
            found.append(row_id)
            if len(found) == limit:
                break
    return found


def indexed_search(connection: sqlite3.Connection, query: str, limit: int = 50) -> list[int]:
    terms = terms_for(query)
    # Trigram FTS requires >=3 characters. Keep legacy behavior for short terms.
    if any(len(term) < 3 for term in terms):
        return reference_search(connection, query, limit)
    expression = " AND ".join(f'"{term.replace(chr(34), chr(34) * 2)}"' for term in terms)
    rows = connection.execute(
        """SELECT c.id, c.content
           FROM chunks_fts
           JOIN chunks AS c ON c.id = chunks_fts.rowid
           WHERE chunks_fts MATCH ?
           ORDER BY c.created_at DESC, c.ordinal ASC""",
        (expression,),
    )
    found = []
    for row_id, content in rows:
        folded = content.casefold()
        # Final guard preserves the existing Python matching predicate.
        if all(term in folded for term in terms):
            found.append(row_id)
            if len(found) == limit:
                break
    return found


def percentile95(samples: list[float]) -> float:
    ordered = sorted(samples)
    return ordered[max(0, (95 * len(ordered) + 99) // 100 - 1)]


def build_database(size: int, seed: int) -> sqlite3.Connection:
    rng = random.Random(seed + size)
    connection = sqlite3.connect(":memory:")
    connection.execute(
        "CREATE TABLE chunks(id INTEGER PRIMARY KEY, created_at INTEGER, ordinal INTEGER, content TEXT)"
    )
    connection.execute(
        "CREATE VIRTUAL TABLE chunks_fts USING fts5(content, tokenize='trigram')"
    )
    vocabulary = [
        "orchid", "copper", "window", "planet", "signal", "harbor",
        "velvet", "engine", "forest", "canvas", "marble", "silver",
    ]
    rows = []
    for index in range(size):
        words = [rng.choice(vocabulary) for _ in range(90)]
        if index == size - 1:
            words[10:12] = ["recentmarker", "alpha"]
        if index == 0:
            words[30:32] = ["oldmarker", "alpha"]
        rows.append((index + 1, index, 0, " ".join(words)))
    connection.executemany("INSERT INTO chunks VALUES (?, ?, ?, ?)", rows)
    connection.executemany(
        "INSERT INTO chunks_fts(rowid, content) VALUES (?, ?)",
        [(row[0], row[3]) for row in rows],
    )
    connection.commit()
    return connection


def measure(function, connection: sqlite3.Connection, query: str, repeats: int) -> dict:
    function(connection, query)
    samples = []
    for _ in range(repeats):
        started = time.perf_counter()
        function(connection, query)
        samples.append((time.perf_counter() - started) * 1000)
    return {
        "p50_ms": round(statistics.median(samples), 4),
        "p95_ms": round(percentile95(samples), 4),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sizes", default="100,1000,5000")
    parser.add_argument("--repeats", type=int, default=25)
    parser.add_argument("--seed", type=int, default=20261223)
    args = parser.parse_args()
    sizes = [int(value) for value in args.sizes.split(",")]
    if args.repeats < 3 or any(size < 1 for size in sizes):
        parser.error("use at least 3 repeats and positive sizes")

    queries = {
        "recent_hit": "recentmarker alpha",
        "old_hit": "oldmarker alpha",
        "no_match": "unicornmissingterm",
        "short_term_fallback": "id alpha",
    }
    report = {
        "method": "in-memory SQLite FTS5 trigram vs Python casefold substring scan",
        "seed": args.seed,
        "repeats": args.repeats,
        "results": [],
    }
    for size in sizes:
        database = build_database(size, args.seed)
        for name, query in queries.items():
            reference = reference_search(database, query)
            indexed = indexed_search(database, query)
            report["results"].append({
                "rows": size,
                "query": name,
                "equivalent": reference == indexed,
                "result_count": len(reference),
                "reference": measure(reference_search, database, query, args.repeats),
                "fts5_trigram": measure(indexed_search, database, query, args.repeats),
            })
        database.close()
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0 if all(item["equivalent"] for item in report["results"]) else 2


if __name__ == "__main__":
    raise SystemExit(main())
