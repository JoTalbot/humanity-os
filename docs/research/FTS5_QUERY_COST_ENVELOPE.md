# FTS5 trigram query-cost envelope (synthetic)

## Question

What query-selectivity and storage trade-offs appear when an ephemeral SQLite FTS5 trigram index is used to narrow candidate chunks before applying the exact substring predicate used by the DocumentStore search contract?

This complements the FTS5 parity work: parity is necessary, but says nothing about whether the candidate index is economical for broad and selective queries.

## Method

Run from the repository root:

```bash
python benchmarks/probe_fts5_query_cost_envelope.py
```

The stdlib-only probe creates isolated temporary SQLite databases with 1,000, 5,000, and 20,000 synthetic chunk rows. It compares a full ordered scan plus Python casefold/sub-string filtering with an FTS5 trigram MATCH candidate query followed by the same exact Python predicate. Three query classes are represented:

- broad: every row matches;
- medium: approximately 10% of rows match;
- selective: approximately 1% of rows match.

Seven repetitions are used by default. The report includes p50/p95 elapsed time, FTS candidate counts, candidate reduction, index build time, and database page bytes before and after index creation. Both paths must return exactly the same ordered IDs or the probe fails. The benchmark uses temporary files only and never imports or changes production data.

## Observed run

Executed with Python 3.13.5 and SQLite 3.46.1, seven repeats:

| Rows | Query class | Matches / FTS candidates | Candidate reduction | Scan p50 | FTS p50 |
|---:|---|---:|---:|---:|---:|
| 1,000 | broad | 1,000 / 1,000 | 0% | 1.262 ms | 2.371 ms |
| 1,000 | medium | 100 / 100 | 90% | 2.017 ms | 1.398 ms |
| 1,000 | selective | 10 / 10 | 99% | 1.834 ms | 1.039 ms |
| 5,000 | broad | 5,000 / 5,000 | 0% | 5.743 ms | 11.350 ms |
| 5,000 | medium | 500 / 500 | 90% | 6.777 ms | 2.187 ms |
| 5,000 | selective | 50 / 50 | 99% | 4.978 ms | 0.797 ms |
| 20,000 | broad | 20,000 / 20,000 | 0% | 33.730 ms | 57.899 ms |
| 20,000 | medium | 2,000 / 2,000 | 90% | 20.995 ms | 6.055 ms |
| 20,000 | selective | 200 / 200 | 99% | 23.308 ms | 2.619 ms |

At 20,000 rows, the synthetic base database occupied 1,507,328 page bytes; adding the FTS index increased it to 7,892,992 bytes (6,385,664 additional bytes). Index construction took 189.170 ms in this run. The broad query is slower through FTS because it still visits every candidate and pays index/join/filter overhead. Medium and selective query classes show lower measured p50 in this fixture.

## Interpretation and limits

- This is a bounded synthetic microbenchmark, not an application or production benchmark.
- It suggests an FTS candidate path may be useful only when query selectivity is high enough to offset index lookup, join, and verification costs.
- The index added about 4.24× the base database page footprint in the 20,000-row fixture. This ratio is fixture-dependent and is not a storage forecast.
- The current probe rebuilds an ephemeral index per database and excludes persistent-index synchronization, write amplification, concurrent writers, cache/warm-up policy, WAL growth, migration/recovery, and representative corpus distribution.
- Timing values depend on the execution environment and are not latency SLOs. The scan implementation materializes all rows in Python; production query behavior may differ.
- No production adoption, index migration, query planner change, or runtime optimization is recommended from this evidence alone.

## Next evidence gates

1. Replay against a representative, privacy-safe corpus with labeled query selectivity.
2. Measure persistent-index backfill, incremental writes/deletes, atomicity, and rebuild/recovery.
3. Measure disk/WAL growth and concurrent read/write behavior under the actual application connection settings.
4. Compare end-to-end API latency and memory, not only this isolated SQLite helper.
5. Require exact-head CI, independent review, and explicit owner approval before any runtime adoption.

## Scope

Research-only. No production code, schema, tests, dependencies, API, auth/ACL policy, CI workflow, or runtime search behavior is changed.
