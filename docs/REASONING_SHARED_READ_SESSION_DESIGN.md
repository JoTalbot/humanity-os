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


## Writer-commit observation extension

The synthetic harness additionally holds a query-only WAL reader after its first SELECT, then performs repeated `BEGIN IMMEDIATE` writer updates on a separate connection. It reports commit-only median/p95 plus PASSIVE checkpoint frame counts and WAL bytes while the reader is pinned, followed by TRUNCATE/WAL bytes after release. This isolates the WAL-mode writer-commit behavior from reader query timing. Results remain host- and SQLite-build-specific; they are not a production SLO or a claim about rollback-journal mode. The reader is deliberately short-lived and is always rolled back/closed in a `finally` block.


## Independent local rerun (2026-12-22)

An independent local execution of an equivalent six-table SQLite fixture (not the repository benchmark script) used Python 3.13.5 / SQLite 3.46.1, 2,000 rows per table and 50 repetitions. Result parity held. Six independent connections measured median 3.1083 ms and lower-order-statistic p95 4.4114 ms; one query-only read transaction measured median 2.4817 ms and lower-order-statistic p95 3.4507 ms. This host showed about 20% lower median elapsed time for the shared session, not the roughly 2x difference in the earlier recorded run. Keep these observations separate: SQLite page-cache state and host/runtime conditions materially affect tiny synthetic timings, so do not average them or claim a guaranteed speedup.

A separate pinned-reader writer probe (50 commits) measured commit-only median 0.6352 ms and lower-order-statistic p95 0.8960 ms. While the reader remained pinned, PASSIVE returned (busy=0, log_frames=135, checkpointed_frames=85) and the WAL file was 556,232 bytes. After reader rollback/close, TRUNCATE returned (0, 0, 0) and the WAL file was 0 bytes. This illustrates partial checkpoint progress with retained frames under a pinned snapshot and reclamation after release; it is not production capacity, load, or SLO evidence.

This was an independent equivalent fixture, not an execution of benchmarks/benchmark_reasoning_read_sessions.py; no repository pytest, Ruff, or exact-head CI result is claimed by this rerun.


## Independent benchmark rerun — 2026-12-22

The committed harness logic was independently re-executed on Python 3.13.5 / SQLite 3.46.1 with 2,000 rows per table and 50 repetitions. Result parity and connection-open assertions passed.

| Metric | Six independent reads | One shared read session |
|---|---:|---:|
| Median elapsed time | 2.9139 ms | 1.5061 ms |
| p95 (nearest lower sample) | 4.4344 ms | 2.5782 ms |
| Connection opens per operation | 6 | 1 |

The same run reproduced the intended consistency distinction: split connections observed generations [1, 2, 2, 2, 2, 2], while the pinned shared snapshot observed [2, 2, 2, 2, 2, 2] after a concurrent writer commit.

The pinned-reader checkpoint probe reported PASSIVE (busy=0, log_frames=1, checkpointed_frames=0, WAL=4,152 bytes); after reader release, TRUNCATE returned zero frames and zero WAL bytes. The 50-commit writer probe reported commit-only median 0.8393 ms / p95 1.2796 ms; while the reader was pinned, PASSIVE reported 50 log frames, 0 checkpointed frames, and 206,032 WAL bytes; after release, TRUNCATE returned zero frames and zero WAL bytes.

These are local synthetic-fixture observations, not production throughput, API latency, capacity, or writer-SLO evidence. The independent/shared median ratio in this run is about 1.93x, but prior independent runs varied materially; do not average these observations or claim a guaranteed speedup. This execution reproduced the harness logic in an isolated local fixture; it is not a GitHub Actions run or real-schema ReasoningEngine validation.


## Benchmark methodology hardening (2026-12-22)

The synthetic connection/session benchmark now performs configurable warm-up pairs
(default five) before recording samples and alternates paired execution order
(independent→shared, then shared→independent). This reduces systematic bias from
always measuring one strategy first or second, but does not eliminate host noise,
page-cache effects, thermal drift, or scheduler variance. The report records the
warm-up count, order policy, and percentile convention.

p95 now uses the nearest-rank definition: sort n observations and select the
one-based rank ceil(0.95 × n). Earlier reports using a lower-order-statistic
index must retain their original labels and values; do not silently relabel or
recompute historical observations. Comparisons should report raw sample count,
median, and p95, and should be repeated on the same host/build before drawing
performance conclusions. Result parity and connection-open assertions remain
mandatory on every timed pair.

This is still a synthetic six-table fixture. Methodology hardening improves
measurement hygiene; it does not convert the harness into a production schema,
API latency, concurrency-capacity, or SLO benchmark.


## Upstream SQLite references

The WAL assumptions in this research note follow SQLite's documented behavior:

- [Write-Ahead Logging](https://www.sqlite.org/wal.html): a read transaction retains its WAL end mark; a checkpoint must stop before overwriting content needed by an active reader; a long-running reader can prevent checkpoint completion. WAL readers and writers can overlap, but SQLite still permits only one writer at a time.
- [Isolation In SQLite](https://www.sqlite.org/isolation.html): WAL mode provides snapshot isolation for a read transaction, while rollback-journal mode has different reader/writer locking behavior.
- [WAL file format and checkpoint details](https://www.sqlite.org/walformat.html): describes the reader marks that constrain checkpoint progress and WAL reset.

These references describe SQLite engine guarantees, not guarantees that HUMANITY OS currently opens one transaction across all ReasoningEngine stores. The latter remains the unimplemented architecture contract under investigation. WAL mode also requires participating processes to share host-local memory; this research does not justify network-filesystem or multi-host deployment.


## Gate D propagation audit — 2026-12-22, agent №5

### Current source-level status (PR #702 base snapshot)

A read-session connection is currently accepted only by `ClaimGraphStore.get_claim()`, `list_claims()`, and `list_relations()` in the #695 prototype. The following read paths still open their own connections and do not accept a caller-owned connection:

- `KnowledgeStore.get()` (and the independent-lineage engine calls this once per knowledge ID).
- `EvidenceAssessmentStore.latest_for_knowledge()` (also `list_for_knowledge()`).
- `ClaimAssessmentStore.latest_for_claims()` (also `list_for_claim()`).
- `EvidenceIndependenceEngine.analyze()` has no session parameter and delegates to `KnowledgeStore.get()` for each record.
- `ReasoningEngine.run()` and `compare()` do not accept or create a shared read session. `run()` invokes graph, knowledge, evidence-assessment, claim-assessment, and lineage reads through the independent paths above.

This is a source inspection of the PR #702 head `6103e5546e3bc32d288d9a1615def7460d0cdc5e`, not a runtime test. PR #738 is a downstream benchmark-methodology branch and does not add the missing store propagation.

### Required propagation contract

1. Add an optional keyword-only `connection: sqlite3.Connection | None = None` to the read APIs actually used by reasoning: knowledge `get`; evidence assessments `latest_for_knowledge`; claim assessments `latest_for_claims`; and the graph methods already prototyped. Add it to lineage `analyze` and forward the same object to every knowledge lookup.
2. A supplied connection is caller-owned: stores must not close it, commit/rollback it, change its row factory, or silently open a fallback connection. If absent, preserve today's self-managed connection lifecycle. Exceptions from a supplied session propagate; no fallback is allowed.
3. The orchestration-owned connection must use `sqlite3.Row` (several existing stores address rows by column name), enable `PRAGMA query_only = ON`, and explicitly begin one read transaction before the first domain read. Preserve the existing workspace/principal arguments, visibility predicates, SQL ordering, and each API's current bounded limits without broadening access.
4. Refactor orchestration into a read-only materialization phase and a write phase. `run()` must finish all graph, knowledge, assessment, and lineage reads under one transaction, materialize bounded model objects, then rollback/close the read session before appending `reasoning_runs`. Do not upgrade the read transaction to write.
5. `compare()` must open one session around all alternative roots, not call public `run()` in a way that opens one snapshot per root. All alternatives must share the same SQLite snapshot; append per-run and comparison records only after the shared read phase is closed.

### Regression matrix before claiming Gate D

- Per-store parity: owned reads and caller-owned reads return identical models for existing fixtures; tuple/default row factory behavior of the public store contract remains covered where applicable.
- Ownership: after each store call, supplied connection remains in transaction and usable; a query-only write attempt fails; no store closes or replaces the session.
- Snapshot interleaving: commit a writer update between graph, knowledge, evidence-assessment, and claim-assessment reads. A single run must observe one generation throughout; independent owned reads should demonstrate the fixture's split-generation control.
- Compare-wide snapshot: commit between alternatives and assert every alternative observes the same generation; do not merely assert each individual run is internally consistent.
- Authorization: exercise workspace and principal boundaries, including private knowledge visibility, for each path; missing/denied records remain non-disclosing and never trigger a less-restricted fallback.
- Failure/cleanup: injected read failure aborts the operation, releases the connection/transaction in `finally`, and writes no partial run/comparison record. Successful writes occur only after read-session release.
- Bounds/order: retain existing node/root/source/assessment limits and deterministic SQL ordering; verify no new unbounded materialization.

### Gate D conclusion

Gate D is not implemented by the current stack. The #695 graph connection seam is a useful prototype, but the knowledge, evidence-assessment, claim-assessment, lineage, orchestration, and compare-wide transaction boundaries remain absent. This batch is an architecture/coverage map only: no production code, schema, authorization policy, journal-mode default, or CI workflow was changed; no tests or CI are claimed. Keep #695/#702/#738 research-only until an implementation branch and exact-head validation are available.
