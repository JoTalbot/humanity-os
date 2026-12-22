# Research: consistent read snapshots for reasoning comparisons

**Date:** 2026-12-22  
**Owner:** Agent 5 (research)  
**Status:** executable SQLite mechanism probe; no production change

## Question

Can separate per-root database reads observe different committed graph states, and does one explicit SQLite read transaction give a stable view while a concurrent writer commits?

This isolates the third comparison invariant. It is distinct from all-or-none writes and durable comparison identity covered by related Agent 5 research.

## Method

Run the standard-library probe:

    python docs/research/compare_snapshot_consistency_probe.py

The probe creates a temporary database and explicitly selects WAL journal mode. It then reads a graph row count using one connection, commits an insert from a second connection, and reads again using a fresh connection. This models independent per-root reads.

It next starts a read transaction, performs a SELECT to establish its snapshot, commits another writer insert, and repeats the SELECT inside the same read transaction. A fresh connection then confirms the latest committed state.

Expected deterministic result:

- independent reads: 1,2 (a mixed view across roots);
- shared read transaction: 2,2 (stable snapshot);
- after writer commit: 3 (new readers see the new state).

## Finding

Under SQLite WAL, a read transaction retains its established snapshot even when another connection commits a write. Independent connections can observe different committed states across sequential root traversals. A shared read transaction therefore provides a concrete mechanism for comparison-wide snapshot consistency.

The experiment also demonstrates that the writer can commit while the WAL reader remains open; the reader does not silently advance to the writer's newer state.

## Production design implications

A future implementation should consider a two-phase design:

1. Open one read connection and begin a read transaction.
2. Load bounded graph, evidence, assessment, and lineage inputs for every requested root using existing workspace/principal predicates.
3. Materialize immutable in-memory inputs, then close the read transaction.
4. Build every component run and the comparison aggregate without database side effects.
5. Persist the comparison parent, component runs, and authorship records in one short write transaction.

This separates a potentially longer read phase from the write lock and avoids holding a writer reservation while graph traversal/report assembly runs. It must preserve existing query limits, visibility rules, and fail-closed behavior. A shared SQLite snapshot does not itself authorize access; every query still needs explicit workspace/principal constraints.

## Trade-offs and open questions

- WAL is explicitly enabled only in this probe. Production journal mode and backup/recovery implications must be inspected before selecting this design.
- A long-lived read transaction can retain old WAL frames and delay checkpoint progress; production work must bound the read phase and measure WAL growth/checkpoint behavior.
- A single SQLite snapshot is local to one database connection. It does not make external files, provider responses, or other databases transactionally consistent.
- Materializing all roots at once increases peak memory; bounded query and payload sizes must remain enforced.
- The exact tables forming the reasoning snapshot need an inventory before implementation.

## Evidence boundary

This is a deterministic SQLite mechanism experiment, not a production integration test. It does not instantiate ReasoningEngine, invoke HTTP routes, inspect the production database journal mode, validate workspace authorization, benchmark production workloads, or prove that all current comparison reads use the same tables. No repository pytest/Ruff or GitHub Actions result is claimed.

## Recommendation

Treat shared-snapshot semantics as a separate correctness gate alongside atomic batch persistence and durable comparison identity. Before production implementation, inventory every read performed by ReasoningEngine.run() and dependent stores, then design a bounded snapshot loader that preserves each store's existing authorization predicates. Do not change production WAL defaults based on this probe alone.
