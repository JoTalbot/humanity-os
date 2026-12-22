# Claim cycle-check index: writer contention follow-up

## Question

PR #1105 measured the candidate covering index's read-side benefit. PR #1114 then
measured its storage and append-write cost. This follow-up probes the missing
interaction: the production `create_relation()` path holds a SQLite
`BEGIN IMMEDIATE` transaction while it checks reachability and inserts a
`depends_on` edge. Since SQLite admits one writer at a time, extra index
maintenance may affect queueing and tail latency even when the recursive lookup
itself becomes faster.

## Fixture and method

The benchmark `benchmarks/benchmark_claim_cycle_index_contention.py` is
standard-library-only and creates a fresh file-backed SQLite database per case.
It reproduces the production `claims` / `claim_relations` columns, uniqueness
and self-edge constraints, existing source/target indexes, recursive CTE, and
reserved write transaction. The candidate arm adds only
`(source_claim_id, relation, workspace_id, target_claim_id)`.

A pre-existing `depends_on` chain exercises non-empty recursive reachability.
Concurrent writers use independent connections, synchronize at a barrier, run
the cycle query inside `BEGIN IMMEDIATE`, reject cycle-producing inserts, and
commit accepted edges. The script randomizes case order and defaults to three
repeats, 120 transactions per worker, and 1/2/4/8 writers.

## Exploratory observation

One benchmark-equivalent local run (Python 3.13.5 / SQLite 3.46.1; one sample per
configuration, 120 transactions per writer) produced:

| Writers | Candidate | Throughput tx/s | p50 ms | p95 ms | Cycle rejections |
|---:|:---:|---:|---:|---:|---:|
| 1 | no | 991.1 | 0.587 | 2.482 | 51 |
| 1 | yes | 1,153.3 | 0.549 | 2.313 | 51 |
| 2 | no | 790.3 | 0.727 | 2.950 | 111 |
| 2 | yes | 1,136.4 | 0.628 | 2.114 | 111 |
| 4 | no | 769.1 | 0.787 | 2.972 | 230 |
| 4 | yes | 884.6 | 0.608 | 3.030 | 230 |
| 8 | no | 470.3 | 1.306 | 4.802 | 475 |
| 8 | yes | 594.6 | 1.075 | 3.519 | 475 |

This single-sample synthetic probe showed no contention regression from the
candidate index; measured throughput was higher in each sampled concurrency
level. The result is exploratory only: the workload is small, the sample count
is one, the chain is synthetic, and the local run was benchmark-equivalent
rather than execution of the committed CLI harness. It is not production
throughput, an SLO, or evidence that the index should be adopted.

## Decision

Do not adopt the index in production on this evidence. The earlier storage/write
study found approximately 24% larger database files and 9.7–11.5% slower bulk
append+commit medians. A repeatable contention benchmark with the committed
harness, representative graph degree/depth and relation mix, longer runs,
checkpoint/WAL observations, and actual application-level validation remains
required. Keep schema, runtime, and transaction behavior unchanged pending that
evidence.

## Reproduction

```sh
python benchmarks/benchmark_claim_cycle_index_contention.py
python benchmarks/benchmark_claim_cycle_index_contention.py --repeats 5 --transactions 1000
```

The second command is a longer synthetic run; it still does not access a real
application database.


## Harness audit correction

A follow-up code inspection found that the first committed harness version
recorded a cycle-rejection latency twice (once before `continue`, then again
in `finally`). This inflated the transaction sample count and distorted the
latency distribution. The harness has been corrected so each attempt is
recorded once; fixture setup now explicitly enables foreign-key enforcement.

The exploratory table above came from a separate benchmark-equivalent local
probe, not from execution of the committed CLI harness. It must not be treated
as a validation result for the corrected harness. Run the committed harness
and replace these observations with repeated output before drawing any
contention conclusion. Until then, the only safe decision remains to defer
production adoption.
