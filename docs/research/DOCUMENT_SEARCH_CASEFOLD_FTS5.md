# Canonical casefold representation for FTS5 trigram

Date: 2026-12-23  
Status: research prototype; not a production migration recommendation.

## Question

Can an FTS5 trigram candidate index preserve the current DocumentStore.search() substring semantics for Unicode casefold expansions if the indexed value is content.casefold() rather than the original content?

The reference contract is:

1. Extract at most 12 terms with re.findall(r"[\\w-]{2,}", query.casefold()).
2. Require every extracted term to be a substring of content.casefold().
3. Preserve created_at DESC, ordinal ASC ordering.
4. Preserve the default 20-result cap after the Python predicate. If no terms exist, retain the production ValueError; if any extracted term is shorter than three code points, use the existing scan because trigram cannot represent that query safely.

## Prototype

benchmarks/probe_document_search_casefold_index.py models a separate canonical_content column containing Python casefold() output and an external-content FTS5 table configured with tokenize='trigram case_sensitive 1'. The case-sensitive tokenizer avoids introducing a second, SQLite-defined case-folding behavior after canonicalizing the stored and query strings in Python.

Insert, update, and delete triggers maintain the FTS index in the same SQLite transaction as the base row. Candidate IDs are still joined back to chunks, ordered by the authoritative columns, and checked by the original Python substring predicate. This post-filter remains a semantic guard, not an authorization boundary. Workspace scoping must remain in the authoritative SQL query in any future production design.

## Differential result

A local Python 3.13 / SQLite 3.46.1 execution of the same SQL/index design and deterministic fixture compared 11 query cases across 5 repetitions (55 comparisons) at 5,000 rows:

- Ordered result IDs matched in all 55 comparisons, including Straße / strasse, MAẞE / masse, ﬃ / ffi, accented text, Cyrillic, Greek, punctuation, hyphenated terms, and a combining-mark control.
- Update and delete trigger checks remained equivalent to the reference scan.
- The earlier three Unicode false negatives from the original-content FTS5 experiment were not reproduced after indexing the Python casefold form.

This is evidence for the prototype corpus only, not exhaustive Unicode proof.

## Synthetic local timing

On the same 5,000-row temporary file-backed database, 55 paired search measurements produced:

| Measurement | Reference scan | Casefold FTS5 |
|---|---:|---:|
| p50 search latency | 9.7751 ms | 1.1282 ms |
| p95 search latency | 12.8290 ms | 9.2048 ms |

Write observations for this run:

- Bulk insert transaction: 463.411 ms.
- Single-row update with FTS trigger: 2.1927 ms.
- Single-row delete with FTS trigger: 0.3029 ms.
- SQLite file after checkpoint: 2,236,416 bytes.

These are one synthetic local run, not a controlled benchmark, production forecast, or SLO. The bulk insert measurement excludes Python fixture construction and includes index maintenance. All search comparisons apply the production default 20-result cap after the final Python predicate. The file size includes the base table, canonical text column, and FTS index; no scan-only baseline was measured.

## What this establishes and what it does not

The canonical representation is a promising way to address the specific casefold-expansion recall failures. It does not yet establish that this is safe or worthwhile to ship.

Before production consideration, the design still needs:

- exhaustive or property-based differential coverage over Unicode and tokenizer boundaries, including normalization policy and unusual combining sequences;
- a file-backed multi-size benchmark with realistic chunk lengths and distributions, repeated independent runs, variance reporting, and scan-only storage baseline;
- concurrent readers/writers, WAL growth/checkpoint behavior, crash/rebuild behavior, bulk import/restore, and trigger-failure rollback tests;
- an explicit migration/backfill strategy for existing rows and a rebuild command that verifies index completeness;
- proof that every write path maintains canonical content atomically;
- confirmation that short-query fallback and the existing result ordering and limits remain unchanged;
- workspace authorization predicates in SQL, independent of FTS candidate selection.

No production runtime, schema, API, dependency, auth/ACL/workspace policy, or CI workflow was changed in this experiment. FTS5 remains an optimization candidate, never an authorization mechanism.
