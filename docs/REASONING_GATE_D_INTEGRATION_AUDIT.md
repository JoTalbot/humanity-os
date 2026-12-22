# Gate D — ReasoningEngine real-store read-session integration audit

Status: research implementation plan; no production adoption.

## Finding

The current parent stack has a caller-owned connection prototype for `ClaimGraphStore` reads, but it does not yet provide one operation-wide snapshot for `ReasoningEngine`. Inspection of `agent-5/research-reasoning-shared-snapshot-v2` confirms that the remaining reads still enter store-owned connection lifecycles.

This is an implementation gap, not a SQLite limitation and not evidence of an authorization defect.

## Read-path inventory

| Component | Current read path | Gate D requirement |
|---|---|---|
| `ClaimGraphStore` | `get_claim`, `list_relations` accept caller-owned connection in the Gate A prototype | Keep connection propagation and preserve caller ownership |
| `KnowledgeStore` | `get` opens its own connection | Add optional keyword-only connection to `get`; retain existing self-managed behavior |
| `EvidenceAssessmentStore` | `latest_for_knowledge` opens its own connection | Add optional keyword-only connection; materialize rows before return |
| `ClaimAssessmentStore` | `latest_for_claims` opens its own connection | Add optional keyword-only connection; preserve empty-ID behavior and ordering |
| `EvidenceIndependenceEngine` | `analyze` loops over `KnowledgeStore.get` | Accept and pass the same connection to every knowledge lookup |
| `ReasoningEngine.run` | Reads graph, knowledge, evidence assessments, independence, and claim assessments through independent lifecycles | Open one read session; pass it through every read path; persist only after session closure |
| `ReasoningEngine.compare` | Validates roots and runs each alternative through separate calls | Use one session for root validation and every alternative; persist comparison/run history after close |

The inventory is based on the real classes in `src/humanity_os/reasoning.py`, `store.py`, `claim_graph.py`, `evidence.py`, `claim_assessments.py`, and `independence.py`.

## Proposed connection contract

1. Orchestration creates one connection with `sqlite3.connect(database_path, timeout=...)`.
2. Orchestration configures `row_factory = sqlite3.Row`, enables `foreign_keys`, enables `query_only`, and starts a deferred read transaction.
3. The first real SELECT pins the SQLite snapshot. `BEGIN` alone does not pin it.
4. The connection is passed explicitly as a keyword-only argument. Store methods never close, commit, roll back, or reconfigure a supplied connection.
5. Existing SQL predicates and their parameterization remain unchanged. In particular, workspace and principal visibility checks must not be replaced by the session boundary.
6. Every method returns materialized domain objects/lists, never cursors or lazy iterators.
7. The orchestration layer rolls back and closes the read connection in `finally`, including on exceptions.
8. `reasoning_runs` and comparison history writes use a separate write connection after read-session closure. No read-to-write transaction upgrade.
9. A supplied-connection failure is propagated. There is no fallback to an independently opened connection.

A small internal context manager may own steps 1–3 and 7, but stores must remain unaware of session creation policy.

## Comparison-specific rule

Refactor the internal reasoning calculation into a read-only materialization function that accepts the supplied connection and returns a `ReasoningRun` value without persisting it. `run()` invokes that function once inside its own session. `compare()` invokes it for every root using the same connection, then computes the comparison object. Only after the session closes may the orchestration persist the run/comparison records.

This avoids calling the public `run()` method from `compare()` if that method opens and closes its own session or persists midway through the comparison.

## Required regression tests

### Ownership and API compatibility
- Existing callers without a connection keep the same behavior.
- A plain `sqlite3.connect()` connection with default tuple rows remains supported, or the orchestrator configures `sqlite3.Row` once before any query.
- Stores do not close, commit, roll back, or mutate a supplied connection.
- A caller transaction/savepoint remains active after each store read.
- `PRAGMA query_only=1` rejects writes on the orchestration-owned session.

### Differential and fail-closed visibility
- Compare self-managed and session-backed outputs across owner, ordinary workspace, private knowledge, and cross-workspace fixtures.
- Assert unchanged workspace/principal predicates at graph, knowledge, evidence-assessment, and claim-assessment reads.
- An inaccessible root remains indistinguishable from a missing root.
- An inaccessible knowledge record does not leak through evidence or independence lineage.
- A session parameter never acts as an authorization credential.

### Snapshot consistency
- Use a disposable database explicitly configured to WAL mode.
- Pin the read snapshot with the first root SELECT.
- Commit a writer update between graph traversal and downstream knowledge/assessment reads.
- Verify all subsequent reads in `run()` observe the pre-commit generation.
- In `compare()`, commit a writer update between alternatives and verify every alternative observes the same generation.
- A fresh independent connection must observe the committed generation.
- Keep rollback-journal expectations separate: readers can block writer commit in that mode.

### Lifecycle and bounds
- Verify rollback/close on success and on every injected read exception.
- Verify persistence occurs only after the read connection is closed.
- Preserve graph depth/node/edge, evidence, source, assessment, and comparison root bounds.
- Ensure the session lifetime contains no network calls or unrelated work.

## Benchmark acceptance

Use the repository harness only for SQLite mechanics. For the real ReasoningEngine integration, collect separately:

- connection opens per `run()` and `compare()`;
- total `run()` and `compare()` p50/p95 at 2–10 roots;
- time from first SELECT to rollback/close;
- writer commit p50/p95 during a pinned reader;
- WAL bytes and PASSIVE checkpoint frame counts while pinned and after release;
- output parity and generation consistency.

Report WAL and rollback-journal behavior separately. Synthetic six-table timings are not a proxy for these application-level measurements.

## Suggested implementation sequence

- D1: propagate optional connections through `KnowledgeStore.get`, both assessment stores, and `EvidenceIndependenceEngine.analyze`; add store-level differential/ownership tests.
- D2: extract a read-only materialization method from `ReasoningEngine.run`; add an orchestration-owned read-session context manager and keep persistence outside it.
- D3: refactor `compare()` to materialize all alternatives under one session; add a concurrent-writer interleaving regression for both `run()` and `compare()`.
- D4: execute targeted tests, Ruff, full repository test suite, and real-store benchmark; record exact commands, environment, and results.

No step may weaken workspace/principal predicates, increase limits, change schema, alter production journal-mode defaults, or merge directly to `main`.

## Current status

This document records the next implementation gates. No production store or ReasoningEngine code is changed in this batch, and no claim of operation-wide snapshot consistency is made.
