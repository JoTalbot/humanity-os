# DocumentStore FTS5 trigram candidate experiment

## Question

R17 showed that moving substring predicates into ordinary SQL is workload-dependent: the current Python path wins when common matches appear immediately, while SQL predicates can help on medium/rare terms. Can an FTS5 trigram index reduce candidate visits for longer terms without changing the existing substring semantics or result ordering?

## Source contract audited

On current `main`, `DocumentStore.search()`:

1. casefolds the query, extracts at most 12 terms matching `[\\w-]{2,}`, and rejects an empty term list;
2. selects chunks joined to documents, constrained by the requested workspace;
3. when authorship metadata exists, requires visible authorship rows for both the document and chunk;
4. orders by document creation time descending and chunk ordinal ascending;
5. casefolds each excerpt in Python, requires every term to occur in the same chunk, and stops at the requested limit.

The ACL predicates are security boundaries, not optional search filters.

## Prototype

Run:

```bash
python benchmarks/probe_document_search_fts5_candidates.py
```

Defaults build 20,000 deterministic synthetic chunks in in-memory SQLite. The probe builds an FTS5 `trigram` virtual table over Python-casefolded content. For terms shorter than three code points it falls back to the baseline scan. Otherwise FTS5 is used only to produce candidates; every candidate is rechecked using the exact Python `all(term in excerpt.casefold())` predicate. Both paths use the same document-recency / chunk-ordinal ordering and limit.

The checked-in probe was executed with Python 3.13.5 / SQLite 3.46.1, 9 repeats, 20,000 chunks. Exact ordered result IDs matched in all seven query cases:

| Query shape | Baseline p50 ms | FTS candidate p50 ms | Baseline rows visited |
|---|---:|---:|---:|
| Common terms | 4.697 | 15.185 | 50 |
| Medium-frequency conjunction | 4.913 | 2.975 | 491 |
| Rare conjunction | 9.564 | 0.623 | 5,000 |
| Ukrainian terms | 5.797 | 3.606 | 329 |
| Unicode casefold (`café strasse`) | 5.768 | 1.410 | 614 |
| Hyphenated term | 5.204 | 1.085 | 818 |
| Two-character fallback | 22.146 | 21.859 | 20,000 |

The in-memory fixture's FTS build added 943 SQLite pages over the 295 pages occupied before FTS creation; total fixture build plus index time was 204.078 ms. These values are single-run synthetic observations, not production storage or latency estimates.

## Interpretation

- Trigram candidate retrieval substantially reduced Python-level candidate examination for rare, medium, Ukrainian, casefold, and hyphenated examples in this fixture.
- It regressed the common case because the current ordered scan stops after 50 rows; FTS candidate retrieval and ordering have a fixed overhead that early-exit scans avoid.
- Terms shorter than three code points cannot use this narrowing strategy and retain the full-scan fallback.
- The synthetic exact-result parity checks support a prototype direction, not production correctness. Python casefold before indexing is important: FTS5's own tokenizer normalization is not a substitute for the application's exact matching contract.
- The extra index pages are material in this fixture. Index build/update/delete cost, rebuild/recovery behavior, and disk-backed storage could outweigh query savings for small or write-heavy corpora.

## Production adoption gates

Do not change runtime search based on this probe. A production evaluation must:

1. preserve workspace predicates and both document/chunk authorship checks in the candidate query before any excerpt is returned;
2. preserve the exact term extraction, Python casefold substring post-filter, same-chunk all-term rule, deterministic ordering, and limit;
3. prove candidate completeness against the current implementation over real multilingual and adversarial Unicode/punctuation fixtures, including casefold expansions and terms containing FTS query syntax;
4. define transactional index maintenance for create, delete, migration, restore, and any future chunk update path; missing/stale index must fail closed to the existing scan, never broaden visibility;
5. measure disk-backed index size, build/rebuild time, write amplification, concurrent writer impact, cold/warm p50/p95, common-query regressions, and short-term fallback rate on an owner-approved corpus.

## Evidence boundary

Research-only synthetic probe. It does not call `DocumentStore.search()`, use the application database/schema, model authorship or workspace isolation, or test real user queries. No production runtime, schema, API, tests, dependencies, CI workflow, or search behavior changed. No production performance, capacity, recall, or SLO claim is made.
