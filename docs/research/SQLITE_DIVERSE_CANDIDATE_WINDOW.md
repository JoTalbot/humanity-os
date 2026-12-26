# Research: SQL-side diversity cap for bounded retrieval candidates

## Question

Can a SQL window-function cap per document prevent answer-context candidate-window starvation, and what synthetic query-work trade-off does it introduce?

## Source observation

On main HEAD 1aa47b85d970a69bc2e62ac6cee6894e02f8029f, AnswerContextBuilder requests 50 candidates from DocumentStore.search() and only then applies the per-document limit (default 3). Search orders by document recency and chunk ordinal. A recent document with at least 50 matching chunks can occupy the entire candidate window before the diversity rule runs.

## Prototype

Run:

```sh
python benchmarks/probe_sqlite_diverse_candidate_window.py
```

The standard-library probe compares (1) over-fetching 50 candidates in global recency order and applying a three-per-document cap in Python, and (2) applying ROW_NUMBER() OVER (PARTITION BY document_id ORDER BY ordinal) after illustrative workspace and authorship filters, then returning eight candidates.

The fixture has 80 documents, workspace separation, an owner-authorship predicate, and either 100 or 10 matching chunks per document. Each case uses 15 repetitions. SQLite VM opcodes are counted with a progress handler; latency uses median and nearest-rank p95.

## Results

Python 3.13.5 / SQLite 3.46.1. Values are medians across 15 repetitions.

| Fixture | Strategy | Rows returned | Packed chunks | Documents represented | VM opcodes | p50 ms | p95 ms |
|---|---|---:|---:|---:|---:|---:|---:|
| 80 × 100, all eligible | Over-fetch + Python cap | 50 | 3 | 1 | 208,267 | 44.07 | 87.57 |
| 80 × 100, all eligible | SQL window cap | 8 | 8 | 3 | 414,779 | 66.09 | 113.75 |
| 80 × 100, 25% owner-authored | Over-fetch + Python cap | 50 | 3 | 1 | 169,867 | 26.31 | 35.75 |
| 80 × 100, 25% owner-authored | SQL window cap | 8 | 8 | 3 | 221,291 | 29.53 | 36.40 |
| 80 × 10, all eligible | Over-fetch + Python cap | 50 | 8 | 3 | 21,157 | 3.07 | 4.84 |
| 80 × 10, all eligible | SQL window cap | 8 | 8 | 3 | 43,349 | 6.23 | 11.24 |

The skewed cases expose the same structural failure: the current bounded window contains chunks from one document and packs only three. The SQL window prototype returns eight chunks from three documents. In the lower-skew 80 × 10 case, both approaches select eight chunks from three documents, so the SQL window adds work without improving the selected set.

The SQL window query used about 1.99× VM opcodes in the fully eligible 80 × 100 fixture, 1.30× with the illustrative 25% authorship subset, and 2.05× in the 80 × 10 fixture. Median latency was also higher in all three synthetic cases. The p95 values are noisy local measurements, not production estimates.

## Interpretation

- SQL-side per-document capping is a plausible correctness mechanism for avoiding starvation before a global candidate limit.
- It is not a free optimization: the window query ranks the eligible candidate set and costs more VM work in these fixtures.
- The result is not equivalent to the current algorithm by design. It changes which passages are visible to the context packer.
- Bounded adaptive scanning or keyset-paged candidate streams may offer a different work/coverage trade-off.
- Production must apply the exact existing workspace, principal, authorship, and privacy predicates before ranking. This synthetic predicate is illustrative, not proof of ACL parity.

## Limitations and adoption gates

This is a synthetic schema and mechanism probe, not a production benchmark. It does not instantiate DocumentStore, use production migrations or data, or exercise the real ACL implementation. VM opcode counts are SQLite virtual-machine instruction counts, not rows-read counts, disk I/O, or latency forecasts. The probe excludes concurrent writers, filesystem effects, HTTP overhead, context serialization, parser costs, and answer quality. It does not establish that SQL window functions are the preferred production solution.

Before adoption, compare SQL window capping, bounded keyset scanning, and adaptive over-fetch against the exact production query on a privacy-safe corpus. Require identical authorization scope, stable global ordering, explicit candidate and VM-work budgets, no cross-workspace leakage, and exact-head CI. Measure candidate coverage, p50/p95, VM steps, memory, and end-to-end context quality.

## Scope

Research only. No production runtime, tests, schema, dependencies, API, auth/ACL policy, CI workflows, or main branch changes. No production migration or adoption recommendation is made.
