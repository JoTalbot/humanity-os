"""Differentially test FTS5 trigram candidate recall against DocumentStore semantics.

Research-only probe. It intentionally reports false negatives rather than hiding
them behind the final Python substring guard. Run:
    python benchmarks/probe_document_search_fts5_unicode_recall.py
    python benchmarks/probe_document_search_fts5_unicode_recall.py --strict
"""
from __future__ import annotations

import argparse
import json
import re
import sqlite3
import sys


def query_terms(query: str) -> list[str]:
    """Mirror DocumentStore.search() term extraction exactly."""
    return [term for term in re.findall(r"[\\w-]{2,}", query.casefold())][:12]


def reference_search(connection: sqlite3.Connection, query: str) -> list[int]:
    terms = query_terms(query)
    rows = connection.execute(
        "SELECT id, content FROM chunks ORDER BY created_at DESC, ordinal ASC"
    )
    return [
        row_id for row_id, content in rows
        if all(term in content.casefold() for term in terms)
    ]


def fts_candidate_search(connection: sqlite3.Connection, query: str) -> list[int]:
    terms = query_terms(query)
    if not terms or any(len(term) < 3 for term in terms):
        return reference_search(connection, query)
    expression = " AND ".join(
        '"' + term.replace('"', '""') + '"' for term in terms
    )
    rows = connection.execute(
        """SELECT c.id, c.content
           FROM chunks_fts
           JOIN chunks AS c ON c.id = chunks_fts.rowid
           WHERE chunks_fts MATCH ?
           ORDER BY c.created_at DESC, c.ordinal ASC""",
        (expression,),
    )
    return [
        row_id for row_id, content in rows
        if all(term in content.casefold() for term in terms)
    ]


CASES = [
    ("ascii_partial", "The alphabet contains a fragment.", "pha"),
    ("ascii_hyphen", "A foo-bar identifier is present.", "foo-bar"),
    ("quoted_punctuation", 'A literal "quoted" token.', '"quoted"'),
    ("accented_case", "CAFÉ noir is served.", "café"),
    ("cyrillic_case", "КИЇВ зберігає джерела знань.", "київ"),
    ("german_sharp_s", "Die Straße bleibt offen.", "strasse"),
    ("german_sharp_s_upper", "MAẞE und Maße.", "masse"),
    ("latin_ligature", "The ﬃ ligature appears here.", "ffi"),
    ("greek_sigma_short_fallback", "ΟΣ and ος share casefold behavior.", "οσ"),
    ("combining_mark_control", "Cafe\\u0301 noir.", "cafe"),
]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--strict", action="store_true",
        help="exit 2 if FTS candidate retrieval omits any reference result",
    )
    args = parser.parse_args()

    connection = sqlite3.connect(":memory:")
    try:
        connection.execute(
            "CREATE TABLE chunks(id INTEGER PRIMARY KEY, created_at INTEGER, "
            "ordinal INTEGER, content TEXT)"
        )
        connection.execute(
            "CREATE VIRTUAL TABLE chunks_fts USING fts5(content, tokenize='trigram')"
        )
    except sqlite3.OperationalError as exc:
        print(json.dumps({
            "status": "unsupported", "reason": str(exc),
            "sqlite_version": sqlite3.sqlite_version,
        }, indent=2))
        return 3

    rows = [
        (index + 1, index, 0, text)
        for index, (_name, text, _query) in enumerate(CASES)
    ]
    connection.executemany("INSERT INTO chunks VALUES (?, ?, ?, ?)", rows)
    connection.executemany(
        "INSERT INTO chunks_fts(rowid, content) VALUES (?, ?)",
        [(row[0], row[3]) for row in rows],
    )
    connection.commit()

    results = []
    for name, _text, query in CASES:
        reference = reference_search(connection, query)
        candidate = fts_candidate_search(connection, query)
        missing = [item for item in reference if item not in candidate]
        extra = [item for item in candidate if item not in reference]
        results.append({
            "case": name,
            "query": query,
            "terms": query_terms(query),
            "reference_ids": reference,
            "candidate_ids": candidate,
            "missing_candidate_ids": missing,
            "false_positive_ids_after_guard": extra,
            "equivalent_ordered_ids": reference == candidate,
        })

    mismatches = [item for item in results if not item["equivalent_ordered_ids"]]
    report = {
        "status": "mismatch" if mismatches else "equivalent",
        "python": sys.version.split()[0],
        "sqlite": sqlite3.sqlite_version,
        "tokenizer": "FTS5 trigram, default case-insensitive mode",
        "semantics": "query.casefold() + [\\w-]{2,} (first 12); "
                     "all terms must be substrings of content.casefold()",
        "case_count": len(results),
        "mismatch_count": len(mismatches),
        "results": results,
        "interpretation": [
            "The Python post-filter prevents false positives among returned candidates.",
            "It cannot recover reference matches omitted by FTS candidate retrieval.",
            "Any missing_candidate_ids entry blocks transparent FTS substitution.",
            "This deterministic corpus is a counterexample probe, not exhaustive Unicode proof.",
        ],
    }
    print(json.dumps(report, indent=2, ensure_ascii=False, sort_keys=True))
    connection.close()
    return 2 if args.strict and mismatches else 0


if __name__ == "__main__":
    raise SystemExit(main())
