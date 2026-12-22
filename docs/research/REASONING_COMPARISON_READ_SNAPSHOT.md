# Research: read-snapshot consistency for reasoning comparisons

**Status:** design investigation; no runtime change proposed in this note.  
**Scope:** `ReasoningEngine.compare()`, its per-root `run()` calls, and the SQLite-backed stores they read.

## Finding

`ReasoningEngine.compare()` validates the requested roots, then calls `self.run()` sequentially for each root. Each run traverses claims and relations, loads knowledge/evidence, reads claim/evidence assessments, computes lineage, and finally persists a reasoning-run row plus authorship metadata.

Those reads are performed through multiple store methods and independently opened SQLite connections. The connection context managers in this path do not establish one comparison-wide read transaction. SQLite therefore does not promise that all roots (or all store reads within one root) observe one database snapshot.

If another writer changes a relation, evidence link, assessment, or source lineage between reads, the returned comparison can combine observations from different committed database states. This is a consistency risk, not evidence of corruption or an authorization bypass. Existing workspace/principal predicates remain mandatory.

This is distinct from write atomicity:
- **Write atomicity:** either all generated reasoning-run and authorship rows persist, or none do.
- **Read-snapshot consistency:** every source read contributing to a comparison observes one coherent committed database snapshot.
- **Response/persistence consistency:** the persisted run payloads correspond exactly to the graph/evidence snapshot used to construct the returned comparison.

A batch write transaction alone solves only the first item.

## Candidate designs

### A. Comparison-scoped read connection (preferred prototype)

Introduce a short-lived read unit-of-work that opens one SQLite connection, begins a read transaction, and passes that connection (or a narrow read-session interface) through every store read used by all roots. The first read establishes the SQLite snapshot; all subsequent reads use that same connection until the comparison payloads have been fully built.

Keep the write phase separate. After the read transaction is closed, persist the complete result batch in one explicit write transaction. This avoids holding a reader snapshot while waiting for the writer lock.

Requirements:
- All participating stores must use the supplied session; silently opening a fallback connection is forbidden.
- Every query must retain existing workspace and principal filters.
- The snapshot must include root validation, graph traversal, knowledge/evidence, assessments, and lineage reads.
- The write transaction must insert all run rows and their matching authorship rows.
- Any read/build/write failure must return an error; no partial comparison batch may be visible.
- Connection closure must be explicit, including exceptional paths.

### B. Snapshot token / version fence

A lighter alternative is to capture a database revision token and verify it before/after the read phase. This is only valid if every relevant mutation participates in a reliable monotonic revision protocol. No such universal token was established by this source inspection. A timestamp or max-row-id heuristic is not a safe substitute.

### C. Independent per-root snapshots

Retaining one snapshot per root is the least invasive option, but it does not provide comparison-wide consistency. If selected, the API/documentation must explicitly describe the result as a best-effort comparison across independently observed states. It must not be described as a single point-in-time comparison.

## WAL and operational trade-offs

A shared read transaction in WAL mode gives a stable snapshot while writers can continue committing. However, a long-lived reader can prevent checkpoint progress past its end mark and allow the WAL file to grow. The read phase should therefore be bounded, avoid network/user waits, and close before the batch writer phase. This is a separate operational dimension from the claim-cycle WAL benchmark in the Agent 5 research queue.

Do not enable or change WAL defaults as part of this proposal. Measure reader duration, WAL bytes, checkpoint progress, and writer latency before selecting a production design.

## Reproducible acceptance plan

Build a deterministic two-connection test with barriers rather than sleeps:

1. Seed two roots that share a relation/evidence fixture and initialize the engine.
2. Start comparison on connection A and pause after its first relevant read.
3. Commit a controlled graph/evidence mutation on connection B.
4. Resume comparison and capture all source reads.
5. Under the current independent-connection design, demonstrate whether the result can contain a pre-mutation observation for one root and a post-mutation observation for another.
6. Repeat with the proposed shared read transaction. Assert every read is from the pre-mutation snapshot, while connection B's commit succeeds in WAL mode.
7. Assert workspace/principal filtering remains unchanged for every read.
8. Inject failures during each read stage and each batch insert. Assert no partial run/authorship batch remains.
9. Measure read-transaction duration, WAL growth, checkpoint result, and concurrent writer latency at 2, 5, and 10 roots.

Use explicit synchronization events/barriers; avoid timing-sensitive sleeps. Record SQLite version, journal mode, synchronous setting, schema fixture size, root count, and repeat count.

## Decision gates

Do not implement a connection-plumbing refactor solely from this static analysis. First execute the deterministic interleaving probe against the real application stores and confirm a mixed-snapshot result. Then compare the preferred design against the independent-snapshot baseline. Any implementation must preserve fail-closed workspace/principal scope and pass the existing full test suite.

## Evidence boundary

This note is based on static inspection of `src/humanity_os/reasoning.py` and the store call boundaries visible from that implementation. No concurrent mutation was injected; no mixed-snapshot runtime reproduction, benchmark, pytest, Ruff, or CI pass is claimed.
