# Research: reasoning comparison atomicity prototype

**Date:** 2026-12-22  
**Owner:** Agent 5 (research)  
**Status:** synthetic transaction-shape prototype; production implementation not included

## Question

Can one SQLite transaction make component reasoning_runs and their resource_authorship
records all-or-none when a comparison has multiple roots?

The preceding architecture note identifies a concrete control-flow risk:
ReasoningEngine.compare() calls run() for each root, and each run() commits its
run and authorship record independently. This experiment isolates the write
boundary without changing runtime code.

## Prototype

benchmarks/benchmark_reasoning_atomicity.py models the two required tables,
including append-only update/delete triggers on reasoning_runs. It compares:
- per-run transactions (the current transaction shape);
- one transaction covering every run and every authorship insert.

A trigger injects an abort on the second run. The probe checks both tables,
not just the primary payload table.

## Failure-injection result

| Write strategy | reasoning_runs after second-insert failure | resource_authorship after failure |
|---|---:|---:|
| Per-run commit | 1 | 1 |
| Single batch transaction | 0 | 0 |

This confirms the partial-batch shape in the isolated fixture: the first
component pair remains committed under per-run transactions, while a single
transaction rolls back both tables to their pre-operation counts.

## Synthetic microbenchmark

Executed locally with Python 3.13.5 / SQLite 3.46.1, 300 repetitions per
configuration, in-memory database, identical row payloads and authorship rows.
Each operation reuses one connection. The measurement includes Python/SQLite
statement execution and transaction context overhead; it excludes graph
traversal, Pydantic serialization, real schema triggers/indexes, filesystem
I/O, WAL, concurrency and API overhead.

| Roots | Strategy | p50 (ms) | p95 (ms) | Transactions/comparison |
|---:|---|---:|---:|---:|
| 2 | Per-run | 0.013485 | 0.033219 | 2 |
| 2 | Batch | 0.009865 | 0.018077 | 1 |
| 5 | Per-run | 0.037931 | 0.094059 | 5 |
| 5 | Batch | 0.023530 | 0.053669 | 1 |
| 10 | Per-run | 0.079287 | 0.185755 | 10 |
| 10 | Batch | 0.041211 | 0.088310 | 1 |

These are host-specific microbenchmark observations, not production latency or
throughput claims. The batch path reduces transaction count and measured
fixture overhead, but this is not evidence of a particular API speedup.

## Interpretation and limits

- A single transaction containing both inserts provides the required atomic
  boundary in this fixture: an insert failure rolls back both tables.
- The append-only triggers remain enabled; atomicity does not require disabling
  immutability protections.
- The fixture is synthetic. It does not import or execute ReasoningEngine,
  the production record_resource_authorship helper, or the complete migrated
  schema. It validates SQLite transaction mechanics, not a production change.
- This is write atomicity only. It does not establish a consistent read
  snapshot across roots, nor does it resolve retry/idempotency semantics.
- The result is one committed pair for per-run transactions and zero rows for
  a single batch transaction after the injected second-run failure.

## Next correctness gate

A production prototype should separate side-effect-free run construction from
persistence, then write all component runs and authorship rows through one
connection/transaction. Required tests should inject failures at:
1. second run insert;
2. authorship insert after a run insert;
3. pre-persistence run construction for a later root.

For each failure, assert both row counts remain unchanged. Also preserve ordinary
single-run behavior, workspace/principal scope, append-only triggers, and the
separate snapshot-consistency decision. Do not change runtime until the
transaction boundary is designed and reviewed.

## Validation / evidence boundary

- Executed the failure-injection logic in an isolated local fixture; assertions
  passed with per-run outcome (1, 1) and batch outcome (0, 0).
- The recorded 300-round microbenchmark above used an equivalent fixture;
  the exact committed script has not yet been run from a repository checkout.
- No repository pytest, Ruff, real-schema integration test, or exact-head CI
  is claimed. The current CI pull-request base filter excludes agent-5/**
  branches; stacked research PRs remain draft pending parent integration.
- Only research artifacts and BOARD.md are changed. No production runtime,
  schema, API, authorization, workspace isolation, CI, or WAL settings changed.
