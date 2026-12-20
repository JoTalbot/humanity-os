# SQLite WAL reader lifetime: checkpoint-retention research

**Status:** executable semantics prototype; no production code changed.  
**Owner:** Agent 5.  
**Branch:** `agent-5/research-wal-reader-checkpoint`.

## Question

The Reasoning Engine read-session proposal keeps one SQLite read transaction open across graph, knowledge, evidence, and lineage reads. Does a long-lived reader have an operational cost even when it is read-only and correctly pins a consistent snapshot?

## Finding

Yes. In WAL mode, a reader that has established an old snapshot can prevent a checkpoint from advancing past frames still needed by that reader. Writers can continue committing, but the WAL can retain frames until the reader ends. A shared snapshot is therefore a correctness boundary with a lifecycle/retention cost; it must not be treated as an unbounded request-scoped resource.

The executable fixture holds a read transaction after its first SELECT, commits 32 writes from a second connection, then runs a passive checkpoint. In the observed run:

- the reader continued to see 0 rows while 32 rows were committed;
- `PRAGMA wal_checkpoint(PASSIVE)` returned `(busy=0, log=32, checkpointed=0)`;
- the WAL file was 131,872 bytes while the reader pinned the snapshot;
- after ending the reader transaction, `wal_checkpoint(TRUNCATE)` returned `(0, 0, 0)`;
- a fresh connection observed all 32 committed rows.

Run:

```bash
python benchmarks/prototype_sqlite_wal_reader_checkpoint.py
```

Expected first line:

```
PASS: long-lived reader pins WAL checkpoint progress; closing it permits truncation
```

Exact frame counts and byte sizes are environment-dependent. This is a deterministic SQLite semantics demonstration on a temporary one-table database, not a throughput, storage-growth, or production workload benchmark.

## Implications for the Reasoning Engine read-session design

1. **Bound the session lifetime.** Start the read transaction immediately before the first required read and end it immediately after the immutable result/provenance payload is assembled. Do not include model/provider latency, user interaction, network calls, or result persistence inside the transaction.
2. **Close on every exit path.** Success, cancellation, timeout, and exceptions must rollback/close the reader. A leaked connection can pin an old WAL snapshot after the request has logically ended.
3. **Keep writes separate.** Persist the completed reasoning run only after the read session closes, using the existing write path.
4. **Measure retention, not just query latency.** In real-schema concurrency tests, record session duration, WAL file bytes, checkpoint log/checkpointed frame counts, writer commit latency, and time to checkpoint completion after readers close.
5. **Exercise overlapping readers.** Test multiple simultaneous reasoning sessions with staggered start/end times and sustained writers. The oldest active snapshot may constrain checkpoint progress even if newer readers finish.
6. **Do not tune global WAL settings from this fixture.** Checkpoint policy, busy timeout, synchronous mode, and auto-checkpoint thresholds require production-like measurements and must not be changed as a side effect of this research.

## Production acceptance gates

Before shipping a shared read-session implementation, add tests against the actual application database/schema that:

- prove the session is closed after normal completion, exceptions, cancellation, and persistence failure;
- prove a writer can commit while a reader retains its snapshot;
- observe checkpoint progress while one and multiple readers remain active;
- verify checkpoint completion after the oldest reader exits;
- bound the read-phase duration independently of slow model/provider work;
- assert no read transaction remains open when writes to reasoning-run/audit tables begin;
- preserve workspace/principal visibility and all existing traversal/evidence semantics.

Do not weaken authorization, raise request/graph limits, or claim production snapshot consistency based on this experiment. The prototype complements the cross-store snapshot work in PR #651 and the independent transition experiment in PR #658; it does not modify either branch.
