"""Research-only benchmark for bounded adaptive FTS5-vs-scan selection.

Run:
    python benchmarks/probe_document_search_fts5_adaptive.py
    python benchmarks/probe_document_search_fts5_adaptive.py --sizes 3000 12000 --repeats 5
"""
from __future__ import annotations

import argparse
import json
import random
import re
import sqlite3
import statistics
import tempfile
import time
from pathlib import Path

QUERIES = ("needle", "alpha", "the")
THRESHOLDS = (64, 256, 1024, 4096, 8192, 16384)
SEED = 20261223
TOKEN_PATTERN = re.compile(r"[\w-]{2,}")


def percentile(values: list[float], fraction: float) -> float:
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, int((len(ordered) - 1) * fraction + 0.5)))
    return ordered[index]


def query_expression(query: str) -> str:
    terms = TOKEN_PATTERN.findall(query.casefold())[:12]
    if not terms or any(len(term) < 3 for term in terms):
        raise ValueError("probe requires at least one term of three or more code points")
    return " AND ".join('"' + term.replace('"', '""') + '"' for term in terms)


def reference_scan(connection: sqlite3.Connection, query: str) -> list[int]:
    terms = TOKEN_PATTERN.findall(query.casefold())[:12]
    rows = connection.execute(
        "SELECT id, created_at, ordinal, content FROM chunks"
    ).fetchall()
    matches = [
        (row_id, created_at, ordinal)
        for row_id, created_at, ordinal, content in rows
        if all(term in content.casefold() for term in terms)
    ]
    matches.sort(key=lambda item: (-item[1], item[2]))
    return [row[0] for row in matches[:20]]


def fts_candidates(
    connection: sqlite3.Connection, query: str, limit: int | None
) -> list[tuple[int, int, int, str]]:
    sql = """SELECT c.id, c.created_at, c.ordinal, c.content
             FROM chunks_casefold_fts
             JOIN chunks AS c ON c.id = chunks_casefold_fts.rowid
             WHERE chunks_casefold_fts MATCH ?"""
    params: tuple[object, ...] = (query_expression(query),)
    if limit is not None:
        sql += " LIMIT ?"
        params += (limit,)
    return connection.execute(sql, params).fetchall()


def ordered_filtered(rows: list[tuple[int, int, int, str]], query: str) -> list[int]:
    terms = TOKEN_PATTERN.findall(query.casefold())[:12]
    matches = [
        (row_id, created_at, ordinal)
        for row_id, created_at, ordinal, content in rows
        if all(term in content.casefold() for term in terms)
    ]
    matches.sort(key=lambda item: (-item[1], item[2]))
    return [row[0] for row in matches[:20]]


def full_fts(connection: sqlite3.Connection, query: str) -> tuple[list[int], int]:
    rows = fts_candidates(connection, query, None)
    return ordered_filtered(rows, query), len(rows)


def adaptive(
    connection: sqlite3.Connection, query: str, threshold: int
) -> tuple[list[int], int, str]:
    # Fetch at most threshold+1 unordered candidates. Overflow discards this
    # bounded sample and uses the reference scan; otherwise all candidates
    # were fetched and can be authoritatively filtered and sorted.
    rows = fts_candidates(connection, query, threshold + 1)
    if len(rows) > threshold:
        return reference_scan(connection, query), len(rows), "scan"
    return ordered_filtered(rows, query), len(rows), "fts"


def adaptive_vocab(
    connection: sqlite3.Connection, query: str, threshold: int
) -> tuple[list[int], int, str]:
    terms = TOKEN_PATTERN.findall(query.casefold())[:12]
    if not terms or any(len(term) < 3 for term in terms):
        return reference_scan(connection, query), 0, "scan-short"
    grams = sorted({
        term[index:index + 3]
        for term in terms
        for index in range(len(term) - 2)
    })
    frequencies = []
    for gram in grams:
        row = connection.execute(
            "SELECT doc FROM chunks_casefold_vocab WHERE term = ?", (gram,)
        ).fetchone()
        frequencies.append(int(row[0]) if row else 0)
    upper_bound = min(frequencies, default=0)
    if upper_bound > threshold:
        return reference_scan(connection, query), upper_bound, "scan"
    ids, _candidate_count = full_fts(connection, query)
    return ids, upper_bound, "fts"


def build_database(path: Path, row_count: int) -> sqlite3.Connection:
    connection = sqlite3.connect(path)
    connection.execute("PRAGMA journal_mode=WAL")
    connection.execute("PRAGMA synchronous=NORMAL")
    connection.executescript(
        """
        CREATE TABLE chunks (
            id INTEGER PRIMARY KEY,
            created_at INTEGER NOT NULL,
            ordinal INTEGER NOT NULL,
            content TEXT NOT NULL,
            canonical_content TEXT NOT NULL
        );
        CREATE VIRTUAL TABLE chunks_casefold_fts USING fts5(
            canonical_content,
            content='chunks',
            content_rowid='id',
            tokenize='trigram case_sensitive 1'
        );
        CREATE TRIGGER chunks_ai AFTER INSERT ON chunks BEGIN
            INSERT INTO chunks_casefold_fts(rowid, canonical_content)
            VALUES (new.id, new.canonical_content);
        END;
        CREATE VIRTUAL TABLE chunks_casefold_vocab
            USING fts5vocab(chunks_casefold_fts, 'row');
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


def timed(callable_):
    started = time.perf_counter()
    result = callable_()
    return result, (time.perf_counter() - started) * 1000


def run_size(row_count: int, repeats: int) -> dict[str, object]:
    with tempfile.TemporaryDirectory(prefix="humanity-os-fts-adaptive-") as directory:
        connection = build_database(Path(directory) / "probe.sqlite3", row_count)
        result: dict[str, object] = {}
        for query in QUERIES:
            reference = reference_scan(connection, query)
            full_samples: list[float] = []
            scan_samples: list[float] = []
            full_ids: list[int] = []
            candidate_count = 0
            for _ in range(repeats):
                (ids, count), elapsed = timed(lambda query=query: full_fts(connection, query))
                full_ids, candidate_count = ids, count
                full_samples.append(elapsed)
                _scan_ids, scan_elapsed = timed(lambda query=query: reference_scan(connection, query))
                scan_samples.append(scan_elapsed)
            adaptive_results = {}
            vocab_results = {}
            for threshold in THRESHOLDS:
                samples: list[float] = []
                decisions: dict[str, int] = {"fts": 0, "scan": 0}
                last_ids: list[int] = []
                last_probe_count = 0
                for _ in range(repeats):
                    (ids, probe_count, decision), elapsed = timed(
                        lambda query=query, threshold=threshold: adaptive(connection, query, threshold)
                    )
                    last_ids, last_probe_count = ids, probe_count
                    decisions[decision] += 1
                    samples.append(elapsed)
                adaptive_results[str(threshold)] = {
                    "p50_ms": round(statistics.median(samples), 4),
                    "p95_ms": round(percentile(samples, 0.95), 4),
                    "decision_counts": decisions,
                    "last_probe_rows": last_probe_count,
                    "ordered_ids_equivalent": last_ids == reference,
                    "vs_scan_p50": round(
                        statistics.median(samples) / max(statistics.median(scan_samples), 0.0001),
                        3,
                    ),
                }
                vocab_samples: list[float] = []
                vocab_decisions: dict[str, int] = {"fts": 0, "scan": 0}
                vocab_ids: list[int] = []
                upper_bound = 0
                for _ in range(repeats):
                    (ids, estimate, decision), elapsed = timed(
                        lambda query=query, threshold=threshold: adaptive_vocab(connection, query, threshold)
                    )
                    vocab_ids, upper_bound = ids, estimate
                    vocab_decisions["fts" if decision == "fts" else "scan"] += 1
                    vocab_samples.append(elapsed)
                vocab_results[str(threshold)] = {
                    "p50_ms": round(statistics.median(vocab_samples), 4),
                    "p95_ms": round(percentile(vocab_samples, 0.95), 4),
                    "decision_counts": vocab_decisions,
                    "vocab_upper_bound": upper_bound,
                    "ordered_ids_equivalent": vocab_ids == reference,
                    "vs_scan_p50": round(
                        statistics.median(vocab_samples) / max(statistics.median(scan_samples), 0.0001),
                        3,
                    ),
                }
            result[query] = {
                "reference_results_capped_at_20": len(reference),
                "fts_candidates": candidate_count,
                "fts_candidate_ratio": round(candidate_count / row_count, 4),
                "full_fts_p50_ms": round(statistics.median(full_samples), 4),
                "scan_p50_ms": round(statistics.median(scan_samples), 4),
                "full_fts_ordered_ids_equivalent": full_ids == reference,
                "adaptive_bounded_probe": adaptive_results,
                "adaptive_vocab_df": vocab_results,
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
        "python": __import__("sys").version.split()[0],
        "sqlite": sqlite3.sqlite_version,
        "seed": SEED,
        "repeats": args.repeats,
        "thresholds": list(THRESHOLDS),
        "sizes": {str(size): run_size(size, args.repeats) for size in args.sizes},
        "limits": [
            "Synthetic file-backed SQLite corpus; not production traffic or an SLO.",
            "Single process and writer; no concurrency, WAL contention, crash, or migration test.",
            "Single-token term profiles only; real multi-term distributions need separate evaluation.",
            "Candidate probe is bounded to threshold+1 rows but may still incur FTS internal work.",
            "Canonical casefold index is a research-only model; Unicode recall is not exhaustive proof.",
            "No production runtime, schema, query path, authorization, or migration is changed.",
        ],
    }
    print(json.dumps(report, indent=2, sort_keys=True))
    if any(
        not item["full_fts_ordered_ids_equivalent"]
        or any(not threshold["ordered_ids_equivalent"] for threshold in item["adaptive_bounded_probe"].values())
        or any(not threshold["ordered_ids_equivalent"] for threshold in item["adaptive_vocab_df"].values())
        for size_result in report["sizes"].values()
        for item in size_result.values()
    ):
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
