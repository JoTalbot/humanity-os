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


## Repeated benchmark-equivalent probe after harness correction

The corrected harness logic was independently re-executed in an isolated Python runtime using Python 3.13.5, SQLite 3.46.1, and Linux x86_64. This was a benchmark-equivalent execution of the fetched source logic, **not** invocation of the committed CLI script from a repository checkout. Three fresh database runs were collected for each baseline/candidate × 1/2/4/8 writer cell (24 cases total), with 120 attempts per worker and randomized case order.

| Writers | Throughput median tx/s (baseline → candidate) | p95 median ms (baseline → candidate) | DB bytes median (baseline → candidate) |
|---:|---:|---:|---:|
| 1 | 1,074 → 1,309 | 2.321 → 1.799 | 724,992 → 864,256 |
| 2 | 949 → 1,243 | 2.449 → 1.899 | 745,472 → 888,832 |
| 4 | 738 → 892 | 2.553 → 2.035 | 774,144 → 929,792 |
| 8 | 583 → 628 | 3.878 → 3.215 | 1,126,400 → 1,368,064 |

All 24 cases reported zero SQLite errors. Attempt counts, cycle rejections, and accepted inserts matched between each paired baseline/candidate configuration. The candidate database was larger in every cell, consistent with the earlier index-footprint finding. The measured database file sizes are fixture totals; this probe did not measure WAL growth or checkpoint behavior.

These results are more informative than the earlier single-sample probe but remain short synthetic measurements. They do not establish a production throughput or tail-latency improvement: the fixture has one simple chain, a narrow relation mix, short runs, and no application/API overhead. In particular, the previous PR #1114 study measured approximately 24% total DB-file growth and 9.7–11.5% slower bulk append+commit medians. Do not adopt the index based on this evidence. The committed CLI harness still needs to be run directly from a repository checkout, with longer repeated trials and representative graph shapes; sustained WAL/checkpoint and application-level validation remain open gates.

## Validation boundary

- Executed a benchmark-equivalent copy of the corrected source logic in the analysis runtime; did not invoke the committed script from a repository checkout.
- No repository pytest/Ruff or exact-head GitHub Actions SUCCESS is claimed.
- No production database, application load, WAL checkpoint, or filesystem durability claim is made.


## Additional repeatability run (2026-12-22)

An additional independent source-equivalent execution was performed from the fetched corrected harness logic in Python 3.13.5 / SQLite 3.46.1 / Linux x86_64. It used three fresh database fixtures per baseline/candidate × 1/2/4/8 writer cell, 100 attempts per worker, and randomized case order (24 cases total). This was not invocation of the committed CLI from a repository checkout.

| Writers | Median throughput tx/s (baseline → candidate) | Median p95 ms (baseline → candidate) | Median p99 ms (baseline → candidate) | Median DB bytes (baseline → candidate) |
|---:|---:|---:|---:|---:|
| 1 | 952.1 → 820.5 | 2.802 → 3.721 | 3.633 → 5.040 | 643,072 → 778,240 |
| 2 | 564.0 → 810.2 | 4.364 → 3.614 | 9.276 → 7.214 | 655,360 → 794,624 |
| 4 | 585.6 → 662.8 | 3.775 → 3.494 | 7.536 → 8.921 | 675,840 → 831,488 |
| 8 | 530.6 → 575.7 | 4.337 → 3.637 | 19.640 → 14.557 | 839,680 → 1,032,192 |

All 24 cases had zero SQLite errors. Paired baseline/candidate counts matched exactly: accepted inserts / cycle rejections were 147/153 (1 writer), 303/297 (2), 592/608 (4), and 1,196/1,204 (8). Candidate DB files were larger in every cell. The single-writer candidate arm was slower and had worse p95/p99; at four writers p99 was also worse despite higher median throughput. The results therefore remain workload- and concurrency-sensitive and do not establish a general benefit.

A longer 300-attempt/worker attempt was interrupted by the execution environment's time limit; it is excluded from all reported measurements. The repeat above is a separate source-equivalent execution, not committed-CLI, repository pytest/Ruff, exact-head CI, WAL/checkpoint, or application-level validation. Keep the no-production-adoption decision. Required follow-up remains direct committed-CLI execution, longer repeatable trials, representative graph degree/depth/relation mix, WAL/checkpoint observations, and application-level validation.


## Additional controlled rerun (2026-12-22 19:44 UTC)

A fresh 3-repeat rerun was executed in the analysis runtime using a source-equivalent transcription of the corrected committed harness, Python 3.13.5 / SQLite 3.46.1, 120 attempts per worker, randomized baseline/candidate case order, and fresh file-backed databases. This is **not** a direct invocation of the committed CLI from a repository checkout. The rerun also recorded nearest-rank p99 so the tail comparison is explicit.

| Writers | Median throughput tx/s (baseline → candidate) | Median p95 ms (baseline → candidate) | Median p99 ms (baseline → candidate) | Median DB bytes (baseline → candidate) |
|---:|---:|---:|---:|---:|
| 1 | 559.2 → 557.2 | 5.060 → 4.378 | 6.183 → 5.649 | 724,992 → 864,256 |
| 2 | 518.2 → 574.6 | 4.873 → 4.931 | 7.326 → 7.294 | 741,376 → 888,832 |
| 4 | 516.6 → 603.4 | 4.803 → 3.951 | 6.893 → 6.492 | 774,144 → 933,888 |
| 8 | 364.5 → 391.1 | 7.020 → 5.600 | 11.516 → 11.710 | 1,122,304 → 1,359,872 |

All 24 cases reported zero SQLite errors. The paired median accepted/rejected counts matched for each writer count: 1 writer 61/59, 2 writers 122/118, 4 writers 233/247, and 8 writers 478/482. Candidate fixture DB size remained larger in every cell (about 19–22% in this run). Throughput improved at 2/4/8 writers, was effectively flat at 1 writer, and p99 was slightly worse at 8 writers. This supports only a workload-sensitive synthetic observation, not production adoption.

The committed benchmark now emits p99 alongside p50/p95. This makes the recorded tail-latency decision auditable from future CLI output. The direct committed-CLI checkout run, longer-duration trials, representative graph topologies/relation mixes, WAL/checkpoint pressure, and application-level validation remain open gates. Keep the no-production-adoption decision.

## Validation boundary

- Source-equivalent harness execution in analysis runtime; no direct committed-CLI invocation from checkout is claimed.
- No repository pytest/Ruff or exact-head GitHub Actions SUCCESS is claimed. The stacked PR's exact-head Actions query returned no runs; the repository's current workflow branch allowlist does not include this agent-5/** base.
- No production database, WAL/checkpoint, or application/SLO measurement is claimed.
