# Document search: FTS5 trigram equivalence and adoption gate

Date: 2026-12-23  
Scope: research-only benchmark; no production code or schema changes.

## Question

Can SQLite FTS5's trigram tokenizer reduce the full chunk scan in `DocumentStore.search()` without changing its observable matching semantics?

The current implementation extracts up to 12 terms with `re.findall(r"[\w-]{2,}", query.casefold())`, then requires every term to occur as a substring of each chunk's Python `casefold()` text. It reads chunks joined to documents in newest-document / chunk-ordinal order and stops after the requested limit. Sparse and no-match searches therefore scan the full candidate set.

## Prototype

`benchmarks/benchmark_document_search_fts5_equivalence.py` compares:
- reference: ordered Python scan using the current casefold-substring predicate;
- candidate: FTS5 `trigram` MATCH as an indexed candidate selector, followed by the same Python predicate as a semantic guard;
- short-term fallback: any term shorter than three characters uses the reference path because FTS5 trigram cannot index a two-character substring.

The fixture is deterministic, in-memory, one chunk per document, 90 generated words per chunk, with 100 / 1,000 / 5,000 rows. It checks ordered result-ID equality before timing and reports p50 / nearest-rank p95. Run with:

```sh
python benchmarks/benchmark_document_search_fts5_equivalence.py --sizes 100,1000,5000 --repeats 25
```

## Synthetic observation

Python 3.13 / SQLite 3.46.1 in the analysis runtime; 10 repetitions per case; 5,000-row fixture:

| Query | Reference p50 | FTS5 candidate p50 | Ordered result equality |
|---|---:|---:|---|
| Recent sparse hit | 13.554 ms | 0.1495 ms | yes |
| Old sparse hit | 14.4001 ms | 0.0858 ms | yes |
| No match | 12.4509 ms | 0.0137 ms | yes |
| Two-character fallback | 14.1387 ms | 16.525 ms | yes |

At 5,000 rows the sparse / no-match cases were materially faster in this synthetic fixture. The short-term fallback showed no acceleration, as expected. The benchmark is a microbenchmark, not a production workload forecast.

## Semantic and operational caveats

1. The equality corpus is ASCII-only. Python `str.casefold()` and FTS5 trigram's Unicode case handling are not proven equivalent for all Unicode text (notably multi-code-point case folds, combining marks, and locale-sensitive expectations). The final Python predicate prevents false positives but cannot recover false negatives omitted by FTS.
2. Terms shorter than three characters fall back to the existing scan. A query containing even one such term currently falls back as a whole.
3. Query construction, punctuation, hyphens, quotes, Unicode, empty-token behavior, and 12-term truncation need adversarial differential tests against the exact production method.
4. The benchmark uses an in-memory database and does not include FTS index build/maintenance cost, persistent DB size, write amplification, migration/rebuild time, concurrent writers, WAL checkpoint effects, or realistic multi-chunk document distributions.
5. Candidate retrieval must preserve the existing document ordering and workspace predicate. An external-content FTS table must not become an authorization boundary; workspace filtering remains in the authoritative documents/chunks join and caller scope.
6. FTS5 availability depends on the SQLite build shipped by the runtime. Capability detection and a safe fallback are required; no dependency or schema change is proposed here.

## Recommendation

Treat FTS5 trigram as a promising candidate selector, not a production replacement. Before adoption, add a differential corpus generated from the exact `DocumentStore.search()` tokenization rules, include Unicode and punctuation edge cases, test workspace isolation and ordering, and measure file-backed create/delete/update costs plus database/WAL growth. If Unicode false negatives cannot be ruled out, use a conservative hybrid or retain the scan for affected queries.

No production code, tests, migrations, API, auth/ACL, workspace policy, or CI workflow changed in this research batch.
