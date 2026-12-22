# File-backed SQLite WAL concurrency probe

## Question

Does the visibility-aware multi-root read retain exact output semantics and
reduce read overhead when the database is file-backed in WAL mode and a
separate connection is actively committing writes?

## Method

`benchmarks/benchmark_sqlite_wal_concurrent_relation_reads.py` creates a
temporary on-disk SQLite database, explicitly enables WAL, and populates
knowledge, authorship, claim, and relation rows across two workspaces. It
compares the existing per-root query shape with a bounded VALUES/window
function batch. Both apply the workspace predicate and independent private
visibility checks to source and target endpoints.

The initial experiment used a disjoint write-churn table; that setup is
retained below only as historical evidence. The current follow-up writer
inserts append-only rows into `claim_relations` and paired rows into
`resource_authorship` while a pinned reader and the timed read sweep run.
Each timed read uses an explicit transaction; the per-root reference executes
all root queries inside one read transaction so its snapshot semantics match
the batch statement. Exact ordered payload equality is asserted before timing
and after each measured pair.

Run:

```bash
python benchmarks/benchmark_sqlite_wal_concurrent_relation_reads.py
```

Optional fixture controls: `--claims`, `--relations`, and `--repeats`.

## Initial measurement

Environment: Python 3.13.5, SQLite via the standard-library sqlite3 module,
1,000 claims, 4,000 relations, 5 timed repetitions per case, file-backed WAL,
one concurrent writer. Snapshot-equivalence assertions passed; the writer
committed rows during the read sweep. The original output reported the
post-pruning retained-row count (237), not total committed inserts; the probe
now reports both counters separately. Historical insert total is not inferred.

| Roots | Principal | Per-root p50 (ms) | Batch p50 (ms) | SELECT count |
|---:|---|---:|---:|---:|
| 10 | alice | 7.377 | 7.963 | 10 / 1 |
| 10 | bob | 8.275 | 9.582 | 10 / 1 |
| 50 | alice | 40.092 | 44.583 | 50 / 1 |
| 50 | bob | 43.942 | 42.008 | 50 / 1 |
| 100 | alice | 89.728 | 79.819 | 100 / 1 |
| 100 | bob | 89.126 | 87.946 | 100 / 1 |
| 200 | alice | 166.584 | 160.907 | 200 / 1 |
| 200 | bob | 164.953 | 169.900 | 200 / 1 |

## Findings and limits

- Query-count reduction is deterministic (N SELECTs to one batch SELECT).
- Small batches were slower in this run; larger batches were mixed, with no
  consistent latency win across principals. The result does not justify a
  production runtime change.
- The writer's total_committed_inserts counter records all successful insert
  statements; retained_rows is the post-pruning table size and must not be
  interpreted as a commit total.
- The original writer modified a disjoint table. This historical run is a WAL
  coexistence probe, not a contention benchmark for claim/relation writes.
  The relation-table follow-up below supersedes that writer setup but has not
  yet produced committed CLI measurements.
- The fixture is synthetic, local, and short-running. It does not model
  production database sizes, filesystem variability, checkpoint starvation,
  long-lived readers, application serialization, ORM/session overhead, or
  concurrent relation mutations.
- Five repetitions are exploratory, not statistically conclusive. Re-run
  with longer samples and representative file-backed fixtures before making
  operational claims.
- Workspace/visibility predicates model the relevant SQL shape but are not
  authorization acceptance tests.

## Decision

No runtime adoption recommendation. A production candidate still requires
application-schema equivalence tests, read-snapshot expectations, representative
file-backed measurements, writer contention on relevant tables, and exact-head
CI. WAL defaults and production query behavior remain unchanged.


## Relation-table write-contention follow-up

The follow-up changes the writer from a disjoint churn table to the actual
`claim_relations` table. Each writer iteration uses `BEGIN IMMEDIATE`, inserts
one append-only `supports` relation, inserts its paired
`resource_authorship` row, and commits. This mirrors the core persistence
shape in `ClaimGraphStore.create_relation` without invoking the full
application, dependency-cycle validation, model serialization, or API layer.

A long-lived reader establishes a snapshot before the writer starts. During
the read sweep the benchmark compares the same per-root and batched visibility
queries while relation inserts commit concurrently. It then records the
writer's successful relation insert count and commit-latency p50/p95, samples
PASSIVE checkpoint progress while the reader remains pinned, verifies that
the pinned reader's relation count is unchanged, releases it, and requires a
TRUNCATE checkpoint.

The previous disjoint-table experiment remains historical evidence only. The
relation-table fixture has not yet been executed; no relation-write contention
timings, checkpoint tuple, or corrected total-insert count are claimed. It is still a
synthetic schema-shaped probe: it does not run the production store, its
recursive cycle check, append-only triggers, unique relation constraint,
filesystem matrix, or repository test suite. No production runtime/WAL setting
change is recommended.


## Isolated mechanism check (not execution of the committed CLI)

A separate stdlib SQLite/WAL harness exercised the new writer transaction shape:
50 relation inserts, each paired with a resource-authorship insert, committed
under `BEGIN IMMEDIATE` while a read transaction remained pinned. All 50
commits succeeded; the pinned reader observed 0 rows both before and after
the writes; PASSIVE returned `(0, 150, 0)`; after reader release TRUNCATE
returned `(0, 0, 0)`; a fresh reader observed 50 relation rows. Median
commit duration in this one mechanism check was 1.098 ms.

This validates the SQLite interleaving/checkpoint mechanism only. It is not
execution of the committed benchmark CLI, does not validate its read-query
equivalence/timing loop, and is not production throughput or latency evidence.
Exact-head CI, repository pytest, and Ruff remain unverified.


### Measurement definition correction

Writer p50/p95 samples now time only the SQLite `COMMIT` call, excluding
`BEGIN IMMEDIATE` and the two INSERT statements. These figures therefore
represent commit-call latency, not full transaction duration. No benchmark
measurement has been run for this updated definition yet.
