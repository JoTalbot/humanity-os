# Reasoning Engine shared SQLite read-session design

Status: research prototype / Gate C design, not production adoption.

## Problem statement

The current ReasoningEngine performs a bounded graph traversal but its reads are split across independently managed SQLite connections:

- ClaimGraphStore: root lookup, per-node relation lookup and candidate-claim lookup.
- KnowledgeStore: one lookup per selected claim's knowledge record.
- EvidenceAssessmentStore: latest assessment lookup per knowledge record.
- ClaimAssessmentStore: latest assessment lookup for the selected claim IDs.
- EvidenceIndependenceEngine: additional KnowledgeStore reads for every selected knowledge ID.
- ReasoningEngine.compare(): validates roots, then calls run() once per root; each run independently reads and persists its own report.

Each individual SELECT is bounded, but separate connections mean the aggregate result can combine different committed database states. In compare(), alternative A and alternative B can therefore represent different source snapshots. This is a consistency concern, not a claim that current authorization predicates are incorrect.

## Recommended contract

Introduce an orchestration-owned read session with these properties:

1. One SQLite connection per top-level run or comparison, opened by the orchestration layer.
2. Set row_factory to sqlite3.Row and foreign_keys=ON; set query_only=ON before beginning the transaction.
3. Begin a deferred read transaction. The first actual SELECT pins the SQLite snapshot; merely issuing BEGIN does not itself pin the snapshot.
4. Pass the same connection explicitly to every read method. No store may open a fallback connection when a session is supplied.
5. Preserve all existing workspace_id, principal_id, authorship, private-knowledge, endpoint-visibility, ordering, and limit predicates. A session is a consistency boundary, never an authorization substitute.
6. Materialize bounded domain objects while the session is active. Do not return lazy cursors or iterators that outlive it.
7. Roll back and close the read session before appending reasoning_runs or comparison history. Persistence remains a separate write phase.
8. On any session-open, transaction, or read error, fail the operation; never silently retry a subset of reads on independent connections.

The caller-owned connection contract must work with a standard sqlite3 connection, including its default tuple row_factory. ClaimGraphStore's row decoding was made positional in this branch so Gate A does not require callers to mutate their connection configuration.

## Store propagation matrix

| Component | Required read methods | Session propagation |
|---|---|---|
| ClaimGraphStore | get_claim, list_claims, list_relations | connection parameter already prototyped in Gate A |
| KnowledgeStore | get | optional connection, same visibility SQL |
| ClaimAssessmentStore | latest_for_claims | optional connection |
| EvidenceAssessmentStore | latest_for_knowledge | optional connection |
| EvidenceIndependenceEngine | analyze | pass connection through every KnowledgeStore.get |
| ReasoningEngine | run | own one session around all reads; persist after close |
| ReasoningEngine | compare | one session shared by root validation and every alternative; persist only after all runs materialize |

Do not pass the session to write methods. In particular, do not reuse the read connection for reasoning_runs inserts: that would require a read-to-write upgrade and can fail under WAL contention.

## Transaction and journal-mode behavior

WAL mode permits readers to retain an older snapshot while writers commit new frames. The reader's snapshot remains stable until its transaction ends. A long-lived reader can prevent checkpoint progress and grow the WAL file, so sessions must be short and have a bounded lifetime.

Rollback-journal mode has different concurrency behavior: a reader can block a writer's commit. A WAL-only interleaving test must explicitly enable WAL on its disposable test database; it must not silently change production journal mode or imply equivalent behavior for rollback-journal deployments.

A query_only connection is an additional defense against accidental writes, not an authorization control. It does not replace SQL workspace/principal predicates.

## Gate C acceptance plan

- Differential parity: for every store method, compare legacy reads with session-backed reads across ordinary, private, and cross-workspace fixtures.
- Fail-closed visibility: unauthorized private knowledge must remain absent from root lookup, traversed endpoints, evidence, assessments, and independence lineage. No component may omit principal_id merely because a session exists.
- Snapshot pinning: in WAL mode, commit a coordinated writer update after the first read; every subsequent store read in the same run/comparison must see the pre-commit snapshot. A fresh connection must see the committed update.
- Comparison atomicity: two or more roots must share one read snapshot; a write between alternatives must not change the later alternative's source state.
- Lifecycle: supplied connections are never committed, rolled back, closed, or reconfigured by stores; orchestration always rolls back/closes its own session on success and exceptions.
- Persistence boundary: reasoning_runs writes happen only after read-session closure.
- Bounds: existing node, edge, claim, assessment, source, and root-count limits remain unchanged.
- Performance: measure connection opens, total comparison p50/p95, snapshot duration, writer commit p50/p95, WAL bytes, and passive-checkpoint progress. Report WAL and rollback-journal results separately.

## Prototype benchmark

Run:

    python benchmarks/benchmark_reasoning_read_sessions.py

The script uses a disposable synthetic SQLite database with six store-shaped tables. It compares six independent connection opens against one shared read transaction, checks result equality, and includes a deterministic interleaving demonstration. Results are microbenchmark evidence only; they do not measure ReasoningEngine API latency or production throughput.

## Explicit non-goals

- No production journal-mode change.
- No authorization or visibility predicate changes.
- No increase to graph, root, evidence, or source limits.
- No schema migration, API contract change, deployment, or release.
- No claim that the full ReasoningEngine is snapshot-consistent until all Gate C propagation and tests are implemented.

## Executed synthetic observation

Executed the equivalent six-table benchmark with Python 3.13.5 / SQLite 3.46.1, 2,000 rows per table and 50 repetitions:

| Metric | Six independent reads | One shared read session |
|---|---:|---:|
| Connection opens per operation | 6 | 1 |
| Median elapsed time | 2.0866 ms | 1.0458 ms |
| p95 elapsed time (nearest lower sample) | 2.9159 ms | 1.4332 ms |

The deterministic interleaving check also passed: independent connections observed generations [1, 2, 2, 2, 2, 2], while the shared transaction observed [2, 2, 2, 2, 2, 2] after a concurrent writer committed generation 3.

Interpretation: this synthetic read shape showed about 2x lower median elapsed time and six-to-one connection-open reduction, while proving the snapshot-consistency difference in a controlled WAL fixture. These figures are not production throughput, API latency, or a prediction of end-to-end ReasoningEngine speed. The repository benchmark script is the reproducible artifact; host-specific numbers should be regenerated on the target environment.


## WAL-retention measurement correction

The benchmark records WAL state while the shared reader transaction is still pinned: a separate connection issues a PASSIVE checkpoint and captures SQLite's `busy`, `log_frames`, and `checkpointed_frames` tuple plus the WAL file size. After the reader rolls back and closes, the harness issues TRUNCATE and records the post-release state. This replaces the previous end-of-run WAL file-size observation, which could be zero after all connections closed and therefore did not measure checkpoint retention. The harness reports observations rather than asserting a platform-specific frame count or latency. This remains a synthetic SQLite lifecycle probe, not production WAL-capacity evidence.


## Full benchmark rerun — 2026-12-22

The revised repository harness was executed end-to-end with its default arguments (2,000 rows per table; 50 repetitions) on Python 3.13.5 / SQLite 3.46.1. Result-equivalence assertions, six-versus-one connection-open assertions, and the deterministic interleaving assertions all passed.

| Metric | Six independent reads | One shared read session |
|---|---:|---:|
| Connection opens per operation | 6 | 1 |
| Median elapsed time | 4.7368 ms | 3.7571 ms |
| p95 elapsed time (nearest lower sample) | 9.3727 ms | 8.0005 ms |

This run differs materially from the earlier recorded run (2.0866 ms / 1.0458 ms medians). The benchmark is sensitive to host/runtime noise and this sample does not establish a stable performance multiplier. In this run the shared-session median was about 20.7% lower, while p95 was about 14.6% lower. The defensible invariant is the reduction from six connection opens to one and the consistency behavior, not a production latency promise.

The interleaving output was:

- Independent reads: [1, 2, 2, 2, 2, 2].
- Shared snapshot: [2, 2, 2, 2, 2, 2], despite a concurrent writer committing generation 3.
- While the shared reader remained pinned, PASSIVE reported busy=0, log_frames=89, checkpointed_frames=88, and wal_bytes=366712.
- After reader rollback/close, TRUNCATE reported zero busy/log/checkpointed frames and zero WAL bytes.

PASSIVE checkpoint progress to 88/89 frames is not a full checkpoint: the pinned reader retained the final frame and non-zero WAL file in this fixture. After releasing the reader, TRUNCATE reclaimed the WAL. Frame and byte counts are SQLite-build, page-size, and workload dependent; they are observations, not capacity thresholds or production WAL-growth estimates.

The benchmark is still synthetic: it does not include production SQL joins, authorization predicates, concurrent request distributions, writer queueing, or end-to-end ReasoningEngine orchestration. No production adoption or speedup claim follows from this run.
