# Reasoning Engine read-session adoption gates

**Status:** research decision record; no production integration is proposed by this document.

## Decision in brief

The research sequence establishes that a request-scoped SQLite read transaction is a correctness primitive, not merely a query optimization. The next production change should be a narrowly scoped read-session abstraction injected into existing stores, with the request/operation owning its lifetime. It should not be implemented as a process-global connection, a store-global cached connection, or an automatic retry mechanism.

A single `ReasoningEngine.run()` must read every participating domain from one database snapshot. A `ReasoningEngine.compare()` must go further: root validation and **all** alternative runs and their derived comparison summaries must share one snapshot. Opening one session per alternative is insufficient.

## Evidence ledger

The preceding Agent 5 experiments establish distinct parts of the argument:

1. **SQLite snapshot semantics:** independent connections can observe different committed states during one logical operation; a single explicit read transaction retains its established snapshot across a concurrent writer commit.
2. **Real application schema:** a read-only WAL reader can coexist with normal API writes while retaining a stable view across claims, relations, assessments, evidence assessments and authorship rows. The fixture exercises application initialization and API writer paths; it is not yet a production ReasoningEngine integration.
3. **Comparison-wide scope:** a dedicated two-root fixture demonstrates the stronger boundary: independent alternative reads can disagree about a shared evidence record, while one caller-owned transaction keeps both alternatives on the same committed state.
4. **WAL operational cost:** a long-lived oldest reader can prevent checkpoint progress beyond frames required by its snapshot. Overlapping-reader experiments show checkpoint progress can advance when the oldest reader exits, even if a newer reader remains active.
5. **Graph query shape:** synthetic bounded-frontier experiments show fewer database round trips can improve query-shape timings, but do not establish that a production batch query preserves visibility, directionality, truncation or deterministic order.

These are complementary proofs, not interchangeable evidence. In particular, synthetic speedups do not validate the production schema, and a real-schema snapshot fixture does not prove that the Reasoning Engine currently uses one snapshot.

## Proposed ownership contract

- The application/service boundary creates one read session for a reasoning operation and passes it explicitly to every participating store/reader.
- The caller owns the connection and transaction. Stores using the session must neither commit nor close it.
- Session creation starts a read transaction deliberately; the first read establishes the SQLite snapshot. A lazy connection without an established transaction is not sufficient evidence of snapshot pinning.
- The connection is opened read-only where supported and sets `PRAGMA query_only = ON`. Verify the pragma value; do not treat a generic write error as proof that both guards are active.
- The session is closed in a `finally`/context-manager path on success, exception, cancellation and timeout. Roll back rather than commit a read transaction.
- Provider calls, network I/O, user interaction, expensive rendering and persistence of the resulting ReasoningRun/Comparison stay outside the read transaction.
- The read snapshot is not a cache and must not be reused across requests.

## Required read-set

The initial integration inventory must explicitly include:

- root and traversed claims;
- outgoing and incoming relations, including the existing directed/symmetric relation semantics;
- knowledge records and private-knowledge visibility predicates;
- claim assessments and evidence assessments, preserving latest-row selection;
- evidence-to-knowledge links, source metadata and lineage/independence records;
- workspace and principal scoping for every resource;
- authorship records used by private visibility decisions.

A query is not eligible for the shared session merely because it reads the same SQLite file. It must preserve the current authorization and filtering predicates exactly.

## Staged implementation and acceptance gates

### Gate A — adapter contract

Introduce a small explicit session/connection parameter at store boundaries. Keep existing public methods backward-compatible by allowing the current self-managed connection path when no session is supplied. Do not silently retain a connection on a store instance.

Acceptance:
- ownership is unambiguous in docstrings and types;
- no store commits/closes a caller-owned connection;
- query-only and read-only protections are verified;
- cleanup is covered for normal and exceptional exits.

### Gate B — differential parity

For each migrated read, compare session-backed results with the existing implementation against the same fixture and parameters.

Acceptance:
- identical ordered claim/relation IDs and payloads;
- same workspace/principal visibility, including private knowledge authored by another principal;
- same incoming/outgoing and symmetric relation behavior;
- same edge cap (100), node cap (50), depth cap (5), and truncation limitations;
- same latest-assessment and source-lineage semantics;
- no additional private identifiers or payloads in denied scopes.

### Gate C — operation-wide consistency

Use a writer interleaving to commit changes after the read snapshot is established.

Acceptance:
- one run cannot combine pre-write claims with post-write relations/assessments;
- a comparison's root validation and every alternative observe the same snapshot;
- a fresh operation after session close sees the writer's committed state;
- failures/cancellation close the session and do not persist partial reasoning output.

### Gate D — bounded lifetime and WAL observability

Instrument session duration and ensure all code paths terminate the read phase before non-database work.

Acceptance:
- enforce a conservative operation-level deadline;
- record duration and close reason without logging private content;
- exercise staggered readers and concurrent writers;
- measure checkpoint progress and writer latency under representative concurrency;
- test timeout/cancellation and ensure the oldest reader is released.

No global WAL/checkpoint setting should be changed based on the existing microbenchmarks.

### Gate E — production-shaped performance

Only after A–D pass, benchmark the integrated implementation using representative workspace sizes, private/public ratios, graph degree distributions, comparison root counts, and concurrent writers.

Report p50/p95/p99 operation latency, SQL statement/connection counts, writer commit latency, WAL bytes, checkpoint lag, and result equivalence. Compare at least the current implementation, session-only implementation, and any batched-query variant separately so that connection reuse and query-shape effects are not conflated.

## Non-goals and safety boundaries

This research does not authorize increasing graph limits, relaxing workspace isolation, changing non-owner `/v1/*` policy, changing global WAL settings, enabling collaborators, adding automatic replay, or changing Outbox delivery. A read snapshot guarantees database-version consistency; it does not prove semantic truth, citation entailment, or source freshness outside the database.

## Recommended next engineering slice

Implement Gate A behind an internal adapter and migrate one read path at a time, beginning with claims plus relations. Keep the old path available for differential tests. Do not migrate all stores in one patch. The comparison-wide lifecycle should be integrated only after the individual store reads have parity tests, then validated with the dedicated two-root writer interleaving.

## Reproduction references

- `python benchmarks/prototype_reasoning_read_session.py`
- `python benchmarks/prototype_reasoning_real_schema_snapshot.py`
- `python benchmarks/prototype_reasoning_comparison_snapshot.py`
- `python benchmarks/prototype_sqlite_wal_reader_checkpoint.py`
- `python benchmarks/prototype_sqlite_wal_overlapping_readers.py`
- `python benchmarks/prototype_sqlite_wal_reader_count_matrix.py`

Each script is a research fixture. Execute it directly in the repository environment before relying on a particular revision's result; ordinary CI does not necessarily run standalone research scripts.
