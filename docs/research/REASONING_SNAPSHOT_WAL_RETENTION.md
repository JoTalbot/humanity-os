# Research: WAL retention under a long-lived SQLite read snapshot

## Question

The Reasoning Engine consistency research proposes one request-scoped SQLite read
transaction so claims, relations, knowledge, evidence assessments, and source
lineage are read from one committed snapshot. What operational cost does that
snapshot impose on concurrent writers and WAL checkpoint progress if it remains
open while the request is doing other work?

## Source-level context

- `KnowledgeStore._connect()` and the graph/assessment stores create independent
  SQLite connections. The current multi-store reasoning path therefore does not
  automatically share one read snapshot.
- Earlier Agent 5 snapshot research (PRs #651 and #658) demonstrated the
  consistency benefit of a single explicit read transaction. That result did
  not quantify WAL checkpoint retention.
- SQLite WAL readers retain an end-mark in the WAL. A checkpoint cannot advance
  past frames still needed by an active reader. This probe isolates that
  mechanism using two connections and periodic passive checkpoints.
- The proposed production read session is not implemented by this research.

## Probe design

Run:

```sh
python benchmarks/probe_reasoning_snapshot_wal_retention.py
```

The standard-library probe runs five independent temporary databases per
scenario. Each database starts with 1,000 rows, then receives 40 committed
writer batches of 100 rows (512-byte payloads). A passive checkpoint is
attempted every five batches.

- **Control:** no long-lived reader exists while the writer commits.
- **Pinned snapshot:** a reader begins a transaction and reads the initial row
  count before the writer starts. It remains open through every writer commit
  and passive checkpoint attempt.
- Both scenarios verify the final row count and SQLite integrity. The pinned
  reader must continue to see its original 1,000-row snapshot. After releasing
  the reader, a truncate checkpoint must complete and the WAL file must be
  reclaimed.

## Observed synthetic result

Environment: Python 3.13.5, SQLite 3.46.1, Linux x86_64. Five repeats per
scenario; values below are medians across repeats.

| Measurement | No long reader | Snapshot held |
|---|---:|---:|
| WAL bytes after first writer batch | 74,192 | 74,192 |
| WAL bytes before reader release | 362,592 | 2,834,592 |
| Final passive checkpoint (log frames) | 86 | 688 |
| Final passive checkpoint (checkpointed frames) | 86 | 0 |
| Writer commit p50 (ms) | 0.5367 | 0.6492 |
| Writer commit p95 (ms) | 1.5290 | 2.4447 |
| Writer commit max (ms) | 2.3988 | 3.4053 |
| WAL bytes after reader release + TRUNCATE | 0 | 0 |

The held snapshot preserved its original view while all 4,000 new rows were
committed. With no reader, passive checkpoints advanced through all 86 log
frames in the final attempt. With the reader held, the final attempt saw 688
frames but checkpointed zero. After the reader committed, the truncate
checkpoint completed and the WAL file reached zero bytes.

The no-reader run repeatedly checkpointed and reused the WAL allocation;
the pinned-reader run could not advance the checkpoint horizon, so the WAL
grew to a larger high-water allocation. The 7.8x file-size ratio in this
specific fixture is not a general multiplier.

## Interpretation

1. **Snapshot consistency has a resource lifetime.** A request-scoped read
   transaction can pin WAL frames for as long as the transaction remains open.
2. **Do not hold the snapshot across provider/network work.** Gather the
   complete, authorization-filtered reasoning input inside the read session,
   materialize immutable/request-local values, then close the transaction
   before calling a model provider or waiting on any external service.
3. **Bound concurrency and lifetime.** A maximum read-session duration,
   request concurrency budget, and explicit cleanup on cancellation are
   necessary before considering the design production-ready.
4. **Observe checkpoint health.** A future implementation should expose
   operational diagnostics for WAL bytes, checkpointed/log frames, busy
   checkpoint outcomes, and oldest active read-session age. Diagnostics must
   not expose private content or identifiers.
5. **Keep write behavior unchanged.** The read session should be read-only
   (`PRAGMA query_only=ON` where appropriate), use one connection per request,
   and must not be shared across unrelated async tasks or threads.

## Adoption gates

Before production adoption of a shared reasoning read session:

- Add a real-schema concurrent-writer regression proving all reasoning stores
  observe one snapshot and preserve workspace/private-authorship predicates.
- Prove the transaction is closed on success, exception, timeout, and task
  cancellation; do not wrap provider/network latency in the transaction.
- Add a deterministic WAL-retention test that holds a reader while writers
  commit, verifies checkpoint progress is pinned, then verifies recovery after
  reader close.
- Define and test a finite transaction lifetime and bounded concurrent reader
  count; evaluate worst-case WAL growth under the supported same-host process
  model and realistic write volume.
- Verify backup, guarded restore, checkpoint, and shutdown behavior with active
  readers; document operator recovery for a busy checkpoint.
- Run the exact repository dependency/runtime suite and exact-head GitHub
  Actions CI before any implementation PR is considered.

## Evidence limits

- This is a synthetic SQLite mechanism probe, not a HUMANITY OS application
  benchmark. It does not instantiate FastAPI, the production stores, a model
  provider, or the proposed read-session implementation.
- WAL file size is a high-water allocation, not a direct measure of
  uncheckpointed bytes. The checkpoint frame counters are the direct evidence
  that progress was pinned in this fixture.
- Commit latency samples are noisy and do not establish a stable slowdown,
  production capacity, or an SLO.
- No process crash, power loss, disk-full condition, filesystem variation,
  multi-host operation, or network filesystem is modeled.
- No production code, schema, API, tests, dependencies, ACL policy, or CI
  workflow is changed by this research.

## Conclusion

The consistency benefit from a shared read snapshot has a concrete operational
trade-off: an overlong reader can prevent WAL checkpoint progress while writes
continue. The result supports a bounded, short-lived read phase that ends before
provider work, plus WAL/checkpoint observability. It does **not** justify
rejecting snapshot consistency or changing production behavior on its own.
