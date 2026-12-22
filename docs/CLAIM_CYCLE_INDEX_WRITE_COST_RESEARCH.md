# Claim cycle-index storage and write-cost follow-up

## Question

The preceding synthetic query benchmark found a 15–31% median improvement from a covering candidate index:

`(source_claim_id, relation, workspace_id, target_claim_id)`.

What is the storage and append-write cost of adding that index alongside the current source and target indexes?

This follow-up measures only the trade-off left open by PR #1105. It does not change production schema or recommend adoption.

## Method

- Python 3.13.5, SQLite 3.46.1, temporary file-backed databases.
- Match the production `claim_relations` table shape, primary key, unique relation constraint, CHECK constraint, and existing source/target indexes.
- Compare baseline indexes with the same schema plus the candidate covering index.
- Insert 10,000 and 50,000 deterministic synthetic rows in batches of 1,000; commit each batch.
- WAL journal mode, `synchronous=NORMAL`; randomize baseline/candidate run order with a fixed seed.
- Five fresh database runs per configuration. Report median append+commit time, nearest-rank p95 (`rank = ceil(0.95 × n)`), database bytes after checkpoint, pre-checkpoint WAL bytes, and per-object `dbstat` bytes when the optional SQLite module is available.
- Index creation and fixture row generation are outside the timed insert interval.

Run: `python benchmarks/benchmark_claim_cycle_index_write_cost.py`

## Results

Observed medians across five fresh runs:

| Rows | Baseline insert+commit | Candidate insert+commit | Candidate delta | Candidate index bytes | DB size delta |
|---:|---:|---:|---:|---:|---:|
| 10,000 | 42.44 ms | 46.54 ms | +9.7% | 573,440 | +573,440 (+24.0%) |
| 50,000 | 253.56 ms | 282.70 ms | +11.5% | 2,863,104 | +2,863,104 (+23.9%) |

At 50,000 rows, the candidate database was 14,852,096 bytes versus 11,988,992 bytes baseline. The candidate index accounted for 2,863,104 bytes in SQLite `dbstat`.

Pre-checkpoint WAL size was 3,893,432 vs 3,143,592 bytes at 10k (+23.9%), and 4,474,352 vs 4,404,312 bytes at 50k (+1.6%). WAL deltas were not stable with row count, likely reflecting page-cache spill/checkpoint behavior; do not extrapolate them as a WAL-growth factor.

## Interpretation

- In this fixture the candidate index costs approximately 24% additional database storage at both tested sizes.
- Append+commit median was approximately 10–12% slower with the candidate index. This is a synthetic signal, not a production write-latency estimate.
- WAL size observations are sensitive to SQLite page-cache and checkpoint behavior; this harness does not establish steady-state WAL growth.
- The experiment excludes production authorship writes, triggers, foreign-key lookups, concurrent `BEGIN IMMEDIATE` waiters, realistic payload distributions, and process-level contention.
- The result reinforces the previous conservative decision: do not add the index to production based only on the read-query speedup.

## Adoption gates still outstanding

1. Repeat on a representative application database copy and realistic relation/workspace distributions.
2. Measure end-to-end `create_relation` latency and lock wait under competing writers.
3. Measure sustained WAL growth/checkpoint behavior with production-like connection lifetimes.
4. Decide whether the extra ~24% relation-table database footprint and ~10–12% synthetic append cost are acceptable for the actual read/write ratio.
5. Obtain independent review and exact-head CI for any implementation proposal.

## Evidence boundary

- The committed harness uses only the Python standard library and temporary databases. SQLite builds without the optional `dbstat` virtual table still complete the benchmark; per-object size detail is reported as unavailable (`null`).
- Percentiles use the nearest-rank definition `sorted_values[ceil(p × n) - 1]`; invalid fractions and empty samples are rejected. A 20-sample p95 selects the 19th ordered value, not the maximum.
- Five fresh runs per configuration were executed in the isolated Python 3.13.5 / SQLite 3.46.1 analysis runtime; numbers are host-specific.
- No repository pytest/Ruff, production database benchmark, application load test, or exact-head GitHub Actions SUCCESS is claimed.
- No runtime, schema, API, authorization, workspace predicate, transaction, WAL default, or CI workflow changed.

## Methodology follow-up — 2026-12-22

- Corrected the nearest-rank helper to use the exact ceil(p × n) - 1 zero-based index and added guards for empty samples and invalid fractions.
- Made per-object dbstat reporting optional: sqlite3.OperationalError now yields an unavailable value rather than aborting an otherwise valid benchmark run.
- Added focused regression tests for 20-sample p95, median/full percentile boundaries, empty input, and invalid fractions.
- The current local runtime exposes dbstat; therefore the no-dbstat fallback is verified by code-path inspection, not by an actual SQLite build lacking the extension.
- These changes correct reporting and portability only; previously measured default-five-run medians and the conservative no-adoption recommendation are unchanged.
