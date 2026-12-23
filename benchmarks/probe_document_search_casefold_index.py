"""Research-only prototype for recall-preserving Unicode FTS5 candidate indexing.

The FTS index stores Python casefold() output, not the original source text.
It keeps a Python substring predicate as the final semantic guard and falls
back to the reference scan for terms shorter than three code points.

Run:
    python benchmarks/probe_document_search_casefold_index.py
    python benchmarks/probe_document_search_casefold_index.py --rows 20000 --repeats 9
"""
from __future__ import annotations

import argparse
import json
import re
import sqlite3
import statistics
import tempfile
import time
from collections.abc import Callable
from pathlib import Path

TOKEN_PATTERN = re.compile(r"[\w-]{2,}")
CASES = [
    ("ascii_partial", "The alphabet contains a fragment.", "pha"),
    ("ascii_hyphen", "A foo-bar identifier is present.", "foo-bar"),
    ("quoted_punctuation", 'A literal "quoted" token.', '"quoted"'),
    ("accented_case", "CAFÉ noir is served.", "café"),
    ("cyrillic_case", "КИЇВ зберігає джерела знань.", "київ"),
    ("german_sharp_s", "Die Straße bleibt offen.", "strasse"),
    ("german_sharp_s_upper", "MAẞE und Maße.", "masse"),
    ("latin_ligature", "The ﬃ ligature appears here.", "ffi"),
    ("greek_sigma", "ΟΣ and ος share casefold behavior.", "οσ"),
    ("combining_mark", "Cafe\u0301 noir.", "cafe"),
    ("emoji_boundary", "A 🧪 test marker appears.", "test"),
]


def terms(query: str) -> list[str]:
    return TOKEN_PATTERN.findall(query.casefold())[:12]


def reference_ids(
    connection: sqlite3.Connection, query: str, limit: int = 20
) -> list[int]:
    query_terms = terms(query)
    if not query_terms:
        raise ValueError("Search query must contain at least one word")
    rows = connection.execute(
        "SELECT id, content FROM chunks ORDER BY created_at DESC, ordinal ASC"
    )
    matches = [
        row_id
        for row_id, content in rows
        if all(term in content.casefold() for term in query_terms)
    ]
    return matches[:limit]


def indexed_ids(
    connection: sqlite3.Connection, query: str, limit: int = 20
) -> list[int]:
    query_terms = terms(query)
    if not query_terms or any(len(term) < 3 for term in query_terms):
        return reference_ids(connection, query, limit)
    expression = " AND ".join(
        '"' + term.replace('"', '""') + '"' for term in query_terms
    )
    rows = connection.execute(
        """SELECT c.id, c.content
           FROM chunks_casefold_fts
           JOIN chunks AS c ON c.id = chunks_casefold_fts.rowid
           WHERE chunks_casefold_fts MATCH ?
           ORDER BY c.created_at DESC, c.ordinal ASC""",
        (expression,),
    )
    matches = [
        row_id
        for row_id, content in rows
        if all(term in content.casefold() for term in query_terms)
    ]
    return matches[:limit]


def percentile(samples: list[float], fraction: float) -> float:
    ordered = sorted(samples)
    index = min(len(ordered) - 1, max(0, int((len(ordered) - 1) * fraction + 0.5)))
    return ordered[index]


def timed(callable_: Callable[[], object]) -> tuple[object, float]:
    started = time.perf_counter()
    result = callable_()
    return result, (time.perf_counter() - started) * 1000


def create_schema(connection: sqlite3.Connection) -> None:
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
        CREATE TRIGGER chunks_ad AFTER DELETE ON chunks BEGIN
            INSERT INTO chunks_casefold_fts(
                chunks_casefold_fts, rowid, canonical_content
            ) VALUES ('delete', old.id, old.canonical_content);
        END;
        CREATE TRIGGER chunks_au AFTER UPDATE OF content, canonical_content
        ON chunks BEGIN
            INSERT INTO chunks_casefold_fts(
                chunks_casefold_fts, rowid, canonical_content
            ) VALUES ('delete', old.id, old.canonical_content);
            INSERT INTO chunks_casefold_fts(rowid, canonical_content)
            VALUES (new.id, new.canonical_content);
        END;
        """
    )


def fixture_rows(row_count: int) -> list[tuple[int, int, int, str, str]]:
    special = [item[1] for item in CASES]
    rows = []
    for index in range(row_count):
        source = special[index % len(special)]
        content = f"record {index:08d}: {source} reference payload {index % 97}"
        rows.append((index + 1, index, index % 7, content, content.casefold()))
    return rows


def build_fixture(
    connection: sqlite3.Connection, rows: list[tuple[int, int, int, str, str]]
) -> None:
    connection.executemany(
        """INSERT INTO chunks(id, created_at, ordinal, content, canonical_content)
           VALUES (?, ?, ?, ?, ?)""",
        rows,
    )


def run_probe(row_count: int, repeats: int) -> dict[str, object]:
    with tempfile.TemporaryDirectory(prefix="humanity-os-casefold-fts-") as temp_dir:
        database = Path(temp_dir) / "casefold.sqlite3"
        connection = sqlite3.connect(database)
        connection.execute("PRAGMA journal_mode=WAL")
        connection.execute("PRAGMA synchronous=NORMAL")
        create_schema(connection)

        fixture = fixture_rows(row_count)
        _insert_result, insert_ms = timed(
            lambda: (connection.execute("BEGIN"), build_fixture(connection, fixture),
                     connection.commit())
        )

        comparisons = []
        scan_samples: list[float] = []
        fts_samples: list[float] = []
        for _ in range(repeats):
            for name, _source, query in CASES:
                reference, scan_ms = timed(lambda: reference_ids(connection, query))
                candidate, fts_ms = timed(lambda: indexed_ids(connection, query))
                comparisons.append({
                    "case": name,
                    "query": query,
                    "equivalent_ordered_ids": reference == candidate,
                    "reference_count": len(reference),
                    "candidate_count": len(candidate),
                })
                scan_samples.append(scan_ms)
                fts_samples.append(fts_ms)

        update_id = max(1, row_count // 2)
        updated_content = "updated Straße MAẞE ﬃ canonical record"
        _update_result, update_ms = timed(lambda: (
            connection.execute(
                "UPDATE chunks SET content=?, canonical_content=? WHERE id=?",
                (updated_content, updated_content.casefold(), update_id),
            ),
            connection.commit(),
        ))
        update_reference = reference_ids(connection, "strasse")
        update_indexed = indexed_ids(connection, "strasse")

        _delete_result, delete_ms = timed(lambda: (
            connection.execute("DELETE FROM chunks WHERE id=?", (row_count,)),
            connection.commit(),
        ))
        delete_reference = reference_ids(connection, "strasse")
        delete_indexed = indexed_ids(connection, "strasse")

        connection.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        page_count = connection.execute("PRAGMA page_count").fetchone()[0]
        page_size = connection.execute("PRAGMA page_size").fetchone()[0]
        database_bytes = database.stat().st_size
        connection.close()

        mismatches = [
            item for item in comparisons if not item["equivalent_ordered_ids"]
        ]
        return {
            "python": __import__("sys").version.split()[0],
            "sqlite": sqlite3.sqlite_version,
            "rows": row_count,
            "repeats": repeats,
            "case_count": len(CASES),
            "comparison_count": len(comparisons),
            "mismatch_count": len(mismatches),
            "mismatches": mismatches,
            "search_latency_ms": {
                "reference_scan_p50": round(statistics.median(scan_samples), 4),
                "reference_scan_p95": round(percentile(scan_samples, 0.95), 4),
                "casefold_fts_p50": round(statistics.median(fts_samples), 4),
                "casefold_fts_p95": round(percentile(fts_samples, 0.95), 4),
            },
            "write_latency_ms": {
                "bulk_insert_transaction": round(insert_ms, 4),
                "single_row_update_with_index_trigger": round(update_ms, 4),
                "single_row_delete_with_index_trigger": round(delete_ms, 4),
            },
            "maintenance_checks": {
                "updated_record_equivalent": update_reference == update_indexed,
                "deleted_record_equivalent": delete_reference == delete_indexed,
            },
            "storage": {
                "sqlite_page_count": page_count,
                "sqlite_page_size": page_size,
                "database_file_bytes_after_checkpoint": database_bytes,
            },
            "limits": [
                "Synthetic deterministic corpus and local temporary file only.",
                "Single writer; no concurrent reader/writer or crash recovery.",
                "Bulk insert timing excludes Python fixture generation.",
                "No production schema migration, trigger integration, or auth test.",
            ],
        }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rows", type=int, default=5000)
    parser.add_argument("--repeats", type=int, default=5)
    args = parser.parse_args()
    if args.rows < 1 or args.repeats < 1:
        parser.error("--rows and --repeats must be positive")
    try:
        report = run_probe(args.rows, args.repeats)
    except sqlite3.OperationalError as exc:
        print(json.dumps({
            "status": "unsupported",
            "reason": str(exc),
            "sqlite": sqlite3.sqlite_version,
        }, indent=2))
        return 3
    print(json.dumps(report, indent=2, ensure_ascii=False, sort_keys=True))
    if report["mismatch_count"] or not all(report["maintenance_checks"].values()):
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
