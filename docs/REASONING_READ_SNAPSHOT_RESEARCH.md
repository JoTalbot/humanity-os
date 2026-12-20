# Reasoning Engine: read-snapshot consistency research

Status: research finding and implementation gate; no runtime behavior changed.

Date: 2026-12-20

## Executive finding

The current bounded graph traversal is not a single SQLite read snapshot. `ReasoningEngine.run()` calls `ClaimGraphStore.get_claim()` and `ClaimGraphStore.list_relations()` repeatedly; each store method opens and closes its own SQLite connection. The same run later reads knowledge records, evidence assessments, and source-lineage data through other store methods. SQLite therefore gives each call its own read transaction/snapshot rather than guaranteeing that the complete reasoning result describes one database state.

The append-only domain tables reduce update/delete anomalies, but they do not provide cross-call snapshot consistency: new claims, relations, knowledge records, or assessments can be committed between reads. A run can consequently combine a frontier from one committed state with relation/evidence data from a later state. This is a correctness/reproducibility concern distinct from query count and raw latency.

## Source observations

Inspected `src/humanity_os/reasoning.py` and `src/humanity_os/claim_graph.py` on `main`.

- `ReasoningEngine.run()` resolves the root, then iterates the BFS queue. Each visited node calls `list_relations(..., limit=100, workspace_id=..., principal_id=...)`; candidate nodes not already selected call `get_claim(...)`.
- Both graph-store methods create their own connection using `sqlite3.connect(..., timeout=10)` and use a connection context manager for the individual query.
- `list_relations` applies workspace filtering and, when authorship metadata exists and a principal is supplied, checks visibility of both relation endpoints through their associated knowledge records. Any batched replacement must retain both endpoint predicates.
- Later phases read knowledge, latest evidence assessments, and evidence-independence lineage through separate stores. A graph-only transaction would therefore stabilize only part of the output.
- Claims and relations have append-only update/delete triggers. New inserts remain possible and can become visible between independent read transactions.

## Why a single snapshot matters

A graph traversal has dependent reads: the next frontier is selected from the relation set just read, and each selected claim then drives knowledge/evidence reads. If a writer commits between those steps, the final run may not correspond to any one committed database state. This can complicate replay, incident analysis, comparison of alternative hypotheses, and differential testing.

The risk is not that a reader observes a partially committed SQLite transaction; SQLite transactions remain atomic. The risk is that the application intentionally performs a sequence of individually valid reads using different snapshots.

## Proposed architecture gate

Before adopting graph batch reads in production, introduce an explicit read-session boundary:

1. Open one SQLite connection for the reasoning operation and begin a read transaction before resolving the root.
2. Route all relevant reads through that connection: root/candidate claims, bounded incident relations, knowledge records, latest evidence assessments, and source-lineage/independence inputs.
3. Keep the existing workspace and principal parameters mandatory at the repository boundary. Preserve the private-knowledge authorship predicate for every claim and both endpoints of every relation.
4. Keep the per-node 100-relation cap, traversal depth/node caps, directed-vs-symmetric relation rules, deterministic `created_at DESC, id DESC` ordering, and explicit truncation disclosures.
5. End the read transaction only after the complete immutable `ReasoningRun` payload has been assembled. Persisting the run can happen after the read snapshot closes, provided the payload is already complete and its provenance records the operation's captured time/snapshot metadata.
6. Do not weaken authorization or raise limits to obtain benchmark gains. If a required store cannot participate in the shared read session, label the result as mixed-snapshot until the gap is closed; do not imply snapshot consistency.

A connection-per-operation abstraction is preferable to exposing raw connections throughout business logic. The session should be created by the database/repository layer, passed explicitly, and remain read-only by convention and API shape.

## Differential and concurrency test plan

Use the real schema and store methods, not only a synthetic relations table.

- **Snapshot stability:** begin a reasoning read session, read the root, commit a new relation/claim from a second connection, then verify the first session does not see the new rows while a fresh session does.
- **Whole-run coherence:** insert a new claim, relation, knowledge/evidence link, and assessment between traversal phases; compare the old-session result with a fresh-session result and assert each is internally consistent.
- **Authorization parity:** compare reference and batched result sets for owner-visible, private non-author, private author, and separate-workspace fixtures. Include relation edges where only one endpoint is visible; such edges must not be returned.
- **Traversal parity:** test outgoing directed edges, incoming directed edges, symmetric `contradicts`/`duplicates` edges, duplicate paths, cycles in non-dependency relations, and depth/node boundary behavior.
- **Bound parity:** construct a node with more than 100 incident relations and assert stable ordering, identical selected relation IDs, and an explicit truncation limitation.
- **Query plan and performance:** record query count and median latency separately; assert result-set equivalence before accepting timings. Include low- and high-degree distributions and multiple frontier sizes.
- **Failure behavior:** ensure transaction errors roll back/close the read session and do not persist a partial reasoning run.

## Benchmark interpretation

The existing synthetic batch-read benchmark in PR #632 is useful evidence that reducing per-node round trips can help the tested query shape. It does not model the full production schema, visibility joins, multiple related stores, or concurrent writers. Its timings must not be interpreted as production API throughput or as evidence of a coherent snapshot. Keep its query-shape results, but treat the read-session design and real-schema differential/concurrency tests above as production adoption gates.

## Recommendation

Proceed with a prototype that combines bounded frontier reads and an explicit read session, then benchmark and differential-test it against the current implementation on the real schema. Do not merge a production optimization based solely on the synthetic benchmark. This document is research guidance; it does not change runtime behavior, access policy, API limits, or deployment posture.


## Executable prototype (Agent 5 research batch, 2026-12-20)

benchmarks/prototype_reasoning_read_session.py demonstrates the core SQLite behavior with a temporary WAL database:

- The connection-per-read control observes a writer's committed relation between two phases, yielding a result assembled from different committed states.
- A shared read session pins its snapshot on the first SELECT; a second connection can commit, but the in-flight reader continues to see the earlier relation count. A fresh session sees the new row.
- PRAGMA query_only = ON rejects accidental writes through the reader connection.
- The context manager rolls back and closes on both success and failure; read-only sessions never commit.

Run: `python benchmarks/prototype_reasoning_read_session.py`.

Expected output: `PASS: independent reads can mix snapshots; shared read session is stable`.

This is deliberately a SQLite semantics proof, not an adapter wired into ReasoningEngine and not a real-schema benchmark. It does not yet prove authorization parity, cross-store session propagation, traversal equivalence, or performance. The next implementation gate remains adapting every relevant store method to accept the same connection/session and adding the real-schema differential/concurrent-writer fixtures listed above. Do not describe this prototype as production snapshot consistency.


## Store-session integration map (Agent 5 follow-up, 2026-12-20)

A second pass over the current implementations sharpens the integration boundary. The shared session should be introduced as an optional, explicit keyword-only connection parameter on read methods, while preserving connection-owning behavior for other callers. A session-aware method must never close a caller-owned connection.

| Component | Read path used by reasoning | Required session propagation | Parity constraints |
|---|---|---|---|
| `ClaimGraphStore` | `get_claim`, `list_relations` | Optional `connection`; use it for schema/authorship probe and SELECT | Preserve workspace filter, principal check for private knowledge, visibility checks on both relation endpoints, 100-row cap, ordering |
| `KnowledgeStore` | `get` | Optional `connection`; knowledge payload and authorship reads share it | Preserve workspace/principal visibility and not-found behavior |
| `ClaimAssessmentStore` | `latest_for_claims` | Optional `connection` | Preserve latest-per-claim window ordering and workspace filter |
| `EvidenceAssessmentStore` | `latest_for_knowledge` | Optional `connection` | Preserve latest-per-(source,evidence) semantics, null-evidence fallback, workspace filter and 500 cap |
| `EvidenceIndependenceEngine` | `analyze` | Accept optional `connection`; pass through to every `KnowledgeStore.get` | Preserve principal/workspace checks, source cap and lineage semantics |
| `ReasoningEngine` | `run`, `compare` | Own one read-session context around all source reads; persist completed payload only after read phase | Do not hold a read transaction while performing writes |

### Lifecycle and correctness details

- Configure `row_factory`, `foreign_keys`, and `query_only` before beginning the read transaction. The first SELECT establishes the SQLite snapshot; keep the session open through payload assembly.
- Do not change `_connect()` globally: constructors and write paths depend on independent writable connections. Prefer a dedicated context manager owned by a database/session layer.
- Connection ownership must be explicit: methods close only connections they create. A passed-in connection remains open and in the caller's transaction even when a query raises.
- `ReasoningEngine.compare()` is a stronger consistency case than `run()`: it resolves roots, then invokes `run()` separately for each alternative. A coherent comparison requires one shared snapshot across root validation and every alternative, not one snapshot per alternative.
- Inserting into `reasoning_runs` and recording authorship are writes. Build all result objects under the snapshot, close it, then persist through the existing write connection. If persistence fails, do not report a stored run.
- Verify the complete `run()` path includes `ClaimAssessmentStore.latest_for_claims()`; session adoption must not stabilize evidence while accidentally leaving claim assessments on separate connections.
- Schema feature detection (`sqlite_master`) is itself a read and must use the supplied session; otherwise authorization-shape decisions could come from another database state.

### Suggested staged implementation sequence

1. Introduce a typed read-session/context abstraction and test ownership, query-only behavior, rollback, and close semantics.
2. Add optional connection parameters to read-only store methods, preserving behavior when omitted. Test that caller-owned connections remain usable after success and exceptions.
3. Add differential tests comparing existing reads and session-backed reads for identical rows under owner, private-author, private-non-author, and cross-workspace fixtures.
4. Wire `run()` to one session; add concurrent-writer tests inserting a claim/relation/knowledge/evidence assessment between traversal phases.
5. Wire `compare()` to one session shared by all alternative runs and root checks; assert every alternative sees the same committed state.
6. Only then benchmark real-schema query count and latency. Authorization parity and exact output equivalence are hard gates; performance is secondary.

This is an implementation map, not a code change. No store signatures, runtime behavior, access policy, schema, or API limits changed in this research batch.



## Parallel prototype overlap review (Agent 5, 2026-12-20)

An independently open Agent 5 PR #658 (`agent-5/research-read-session-prototype`) covers the same SQLite WAL snapshot-consistency topic. Its scope is separate and its branch diverges from this branch; this branch does not modify or depend on it.

The two experiments are complementary, not interchangeable:

- PR #658's `benchmark_reasoning_snapshot_consistency.py` demonstrates a before/after state transition: its independent-connection path reads both table counts, commits a writer, then reads both counts again. This clearly demonstrates snapshot changes across operations.
- This branch's `prototype_reasoning_read_session.py` now models the more specific cross-store hazard: read the claims count, commit one graph update that inserts both a claim and a relation, then read the relations count through another connection. The observed pair is `(1 claim, 1 relation)`, although the only committed states were `(1, 0)` and `(2, 1)`. It then proves that a shared read session sees a coherent pre-write pair and that a fresh session sees the coherent post-write pair.
- This branch also explicitly verifies `PRAGMA query_only = ON` blocks writes through the reader connection.

The refined experiment was executed locally with Python's sqlite3 module and passed all assertions (mixed cross-store pair, stable shared snapshot, fresh snapshot visibility, and query-only write rejection). This remains a temporary two-table semantics test, not a real-schema integration test or production fix.

**Coordination recommendation:** keep PR #651 and PR #658 separate until their owners/reviewer agree whether to consolidate. If consolidated, retain both complementary assertions or combine them into one test with explicit labels; do not silently discard either test's distinct guarantee. No commits were made to PR #658's branch.
