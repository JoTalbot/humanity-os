# Claim dependency cycle-index write and storage cost

## Question

The prior cycle-index experiment showed faster synthetic recursive reads when using
`(source_claim_id, relation, workspace_id, target_claim_id)`. Is the read-side
candidate worth adding to the current application index set, considering that
`ClaimGraphStore.create_relation` also inserts one relation row and one
`resource_authorship` row inside `BEGIN IMMEDIATE`?

## Method

- Python 3.13.5, SQLite 3.46.1, Linux x86_64.
- Fixture mirrors the `claim_relations` constraints, existing source/target indexes,
  workspace indexes, append-only triggers, and resource-authorship insert shape.
- Compare the current index set with the same set plus the candidate covering index.
  This is deliberately additive: the source/time index is also used by relation
  listing and cannot be assumed replaceable by the cycle index.
- Populate 10,000 claims, then insert 10,000 or 50,000 relations.
- Each relation insert is paired with its authorship insert in a `BEGIN IMMEDIATE`
  transaction. 20 transactions per run; four fresh-database runs per configuration.
- Randomize the order of current/candidate runs with a fixed seed. Report medians
  across runs. Index footprint is measured with SQLite `dbstat`; total database
  growth uses `page_count * page_size`.

Run:

```sh
python benchmarks/benchmark_claim_cycle_index_write_cost.py
```

## Results

Python 3.13.5 / SQLite 3.46.1. Median of four fresh-database runs:

| Relations | Index set | Rows/s | p50 transaction ms | p95 transaction ms | DB growth |
|---:|---|---:|---:|---:|---:|
| 10,000 | Current | 48,042 | 7.575 | 31.474 | 4,767,744 B |
| 10,000 | Current + candidate | 51,356 | 8.133 | 25.282 | 5,337,088 B |
| 50,000 | Current | 45,162 | 55.148 | 84.386 | 23,695,360 B |
| 50,000 | Current + candidate | 43,031 | 54.256 | 86.174 | 26,443,776 B |

The candidate index occupied 573,440 bytes at 10k relations and 2,752,512 bytes
at 50k relations. Total database growth was about 11.6–11.9% higher with the
candidate in these fixtures. Throughput moved in opposite directions at the two
sizes; the observed differences are not stable enough to claim a write-latency
regression or benefit. Transaction p95 was noisy.

## Interpretation

- The read-side candidate has a measurable storage cost when added to the current
  index set: approximately 2.75 MB at 50k relation rows in this fixture.
- This experiment does not show a consistent throughput penalty, but it also does
  not establish write neutrality. The 50k median throughput was about 4.7% lower
  with the candidate; the 10k result was about 6.9% higher.
- No production index migration is recommended from these synthetic results.
  The previous read-side improvement and this storage/write cost must be weighed
  against real relation volume and workload mix.
- The fixture omits HTTP/Pydantic work, application connection lifecycle,
  realistic resource-authorship distribution, concurrent writers, WAL checkpoint
  pressure, filesystem variance, and end-to-end cycle-check cost.
- This benchmark does not change runtime/schema/API/auth/workspace/transaction
  behavior. It does not establish production latency or SLOs.

## Evidence needed before adoption

1. Run against a privacy-safe representative database copy and actual schema.
2. Measure concurrent writer wait and throughput with mixed relation/list traffic.
3. Measure WAL growth/checkpoint behavior and index size across realistic relation
   distributions.
4. Confirm query plans for both cycle detection and relation listing.
5. Require independent review and exact-head CI for any later schema migration.
