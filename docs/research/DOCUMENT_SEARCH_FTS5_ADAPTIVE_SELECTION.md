# Adaptive FTS5-vs-scan selection: bounded probe and vocabulary estimates

Date: 2026-12-23  
Status: research-only prototype; no production threshold or migration recommendation.

## Question

Can a document substring search choose between the canonical-casefold FTS5 candidate index and the reference scan based on query selectivity, without changing exact results or introducing an unbounded candidate materialization?

The prototype compares two decision mechanisms:

1. **Bounded candidate probe:** fetch at most threshold + 1 unordered FTS candidates. If the limit overflows, discard the sample and use the reference scan; otherwise filter and sort the complete candidate set.
2. **FTS5 vocabulary upper bound:** use `fts5vocab` document frequencies for the query's trigrams. The minimum document frequency among those trigrams is an upper bound on the number of rows that can match the complete phrase. Choose FTS when that bound is at or below a candidate budget; otherwise scan.

Both paths use Python `casefold()`, the same substring predicate, authoritative `created_at DESC, ordinal ASC` ordering, and the 20-result cap. The index is a synthetic canonical-content index, not a production schema.

## Method

`benchmarks/probe_document_search_fts5_adaptive.py` creates temporary **file-backed** SQLite databases at 3,000, 12,000, and 30,000 rows, enables WAL, and builds an external-content FTS5 trigram index over `content.casefold()`. A fixed seed generates three single-token query profiles at approximately 1%, 25%, and 75% prevalence (`needle`, `alpha`, `the`). It measures scan, full FTS, bounded-probe fallback, and vocabulary-estimate plans. Thresholds are 64, 256, 1,024, 4,096, 8,192, and 16,384 candidates.

Every plan is checked against the reference scan for exact ordered result IDs. The checked-in script defaults to seven paired iterations per profile and emits JSON including candidate counts, p50/p95, routing decisions, and equality checks.

## Observations

Executed the checked-in script on Python 3.13.5 / SQLite 3.46.1 with seven repetitions. All full-FTS, bounded-probe, and vocabulary-estimate paths returned the same ordered IDs as the reference scan for all nine size/profile combinations and all tested thresholds.

Observed FTS candidate densities:

| Rows | `needle` (~1%) | `alpha` (~25%) | `the` (~75%) |
|---:|---:|---:|---:|
| 3,000 | 1.13% (34) | 26.17% (785) | 74.30% (2,229) |
| 12,000 | 1.08% (130) | 24.74% (2,969) | 74.82% (8,978) |
| 30,000 | 0.99% (297) | 24.88% (7,464) | 74.47% (22,341) |

One final seven-repeat run showed the following scan / full-FTS p50 pairs (milliseconds):

| Rows | Query | Scan p50 | Full FTS p50 | FTS / scan |
|---:|---|---:|---:|---:|
| 3,000 | needle | 3.147 | 0.254 | 0.081× |
| 3,000 | alpha | 3.131 | 1.597 | 0.510× |
| 3,000 | the | 4.223 | 4.514 | 1.069× |
| 12,000 | needle | 13.755 | 0.647 | 0.047× |
| 12,000 | alpha | 15.236 | 7.154 | 0.470× |
| 12,000 | the | 14.984 | 13.436 | 0.897× |
| 30,000 | needle | 42.542 | 1.665 | 0.039× |
| 30,000 | alpha | 58.519 | 26.523 | 0.453× |
| 30,000 | the | 53.198 | 47.534 | 0.894× |

These timings are local comparative observations, not portable performance expectations. Absolute timings varied across repeated harness executions in this shared environment; the candidate-density trend is more stable than any single timing.

## Adaptive-selection findings

The vocabulary estimate was more promising than the bounded candidate probe because it could reject obviously dense terms without first fetching a candidate sample. However, no single threshold worked across all corpus sizes:

- At 3k rows, the vocabulary upper bounds were 34 / 785 / 2,229 for the three profiles. A budget of 1,024 admitted the 1% and 25% profiles but rejected the 75% profile.
- At 12k rows, bounds were 130 / 2,969 / 8,978. A budget of 4,096 admitted the 1% and 25% profiles and rejected the 75% profile.
- At 30k rows, bounds were 297 / 7,464 / 22,341. A budget of 8,192 admitted the 1% and 25% profiles and rejected the 75% profile.

The candidate budget therefore scales with corpus size and query distribution; the synthetic values do not justify a universal cutoff. The vocabulary lookup also adds work on scan fallback. In the final run, the 12k `the` profile with budget 256 took 16.382 ms versus 14.984 ms for scan alone; at 30k it took 70.777 ms versus 53.198 ms. The bounded-probe path can likewise pay for a partial FTS query and then pay for the full scan. A preflight is not automatically cheaper than scanning.

## Conclusion

**No production threshold is recommended.** The research supports three narrower conclusions:

1. Candidate density materially changes the FTS5-vs-scan trade-off.
2. `fts5vocab` document frequencies provide a conservative upper-bound signal that can distinguish sparse from dense terms in this synthetic corpus.
3. A fallback decision has its own cost; a threshold that merely avoids retrieving all candidates may still be slower than the scan.

Before any production consideration, measure the actual file-backed HUMANITY OS schema and privacy-safe query distribution; include corpus-size-aware calibration, multi-term queries, short-term fallback, workspace/authorship SQL predicates, index maintenance and rebuild, WAL/write contention, concurrent readers/writers, and crash/restore behavior. Preserve Python semantic filtering and authoritative ordering. FTS is never an authorization boundary.

## Evidence and safety limits

- Synthetic fixed-seed text only; one process and one writer.
- No ASGI, production DocumentStore, real user corpus, multi-worker load, crash recovery, or deployment topology was tested.
- The FTS5 vocabulary table and candidate index are created only in a temporary research database.
- Unicode recall is limited to the canonical-casefold approach and the tested corpus; this is not exhaustive Unicode proof.
- No production runtime, schema, API, dependency, authorization, CI workflow, or migration was changed.

## SQLite semantic cross-check

The selector's bound follows from the documented FTS5 vocabulary contract: an `fts5vocab` table in `row` mode exposes `doc`, the number of indexed rows containing at least one instance of a term. The trigram tokenizer indexes each contiguous three-character sequence. Therefore, any row containing the complete query substring must contain every trigram generated from that substring; the minimum trigram document frequency is a conservative upper bound on the number of matching rows. It may be loose because individual trigrams can occur in different rows, but it cannot be lower than the exact substring-match population when the index and canonicalized query are aligned.

Official references: [SQLite FTS5 trigram tokenizer](https://www.sqlite.org/fts5.html#the_trigram_tokenizer) and [fts5vocab row table](https://www.sqlite.org/fts5.html#the_fts5vocab_virtual_table_module).

A separate in-memory SQLite smoke check on Python's bundled SQLite FTS5 implementation exercised `needle`, `alpha`, `alpha beta`, and `common`. In all four fixtures, minimum trigram `doc` count was greater than or equal to the exact substring-match row count (3/3, 5/5, 3/3, 3/3 respectively). This supports the bound's direction for these cases only; it is not exhaustive Unicode, tokenizer-version, or production-schema validation.
