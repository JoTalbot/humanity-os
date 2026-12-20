# Real-schema SQLite read-session prototype

**Status:** executable research prototype; no production adapter or runtime change.  
**Owner:** Agent 5.  
**Branch:** `agent-5/research-real-schema-read-session`.

## Research question

Do the SQLite snapshot and query-only properties previously demonstrated with synthetic tables hold when a read transaction observes the actual HUMANITY OS persistence schema and a concurrent writer uses the application's normal API/store path?

## Method

Run:

```bash
python benchmarks/prototype_reasoning_real_schema_snapshot.py
```

The script:

1. Creates a temporary database, explicitly enables WAL, and initializes the real application through `create_app`.
2. Uses the normal local API path to create one knowledge record, its revision/authorship metadata, and one claim.
3. Opens a separate read-only SQLite connection (`mode=ro`), enables `PRAGMA query_only = ON`, begins one read transaction, and establishes its snapshot by counting rows in the real workspace-scoped tables:
   `knowledge`, `knowledge_revisions`, `claims`, `claim_relations`, `claim_assessments`, `evidence_assessments`, and `resource_authorship`.
4. Attempts a write through the reader and requires SQLite to reject it.
5. While the reader remains open, creates a second knowledge record and claim through the application's normal API path (separate writer connections).
6. Repeats the table counts through the original reader and requires exact equality with its pre-write counts.
7. Closes the read transaction, opens a fresh connection, and verifies that the new knowledge, revision, claim, and authorship rows are visible.

The benchmark deliberately scopes all counts to `workspace:local-owner`; it does not infer or bypass authorization. The reader connection is explicitly read-only and its rollback/close is guaranteed by a context manager, including exceptional exits.

## What this prototype can establish

A successful run demonstrates, on the real application tables and normal API writer path, that:

- one explicit WAL read transaction retains a consistent workspace-scoped snapshot while normal API writes commit;
- a fresh connection sees the committed rows after the reader closes;
- `query_only` prevents accidental writes through the read connection;
- the prototype's reader lifecycle rolls back and closes its connection on exit.

This is stronger schema grounding than the earlier synthetic two-table WAL fixtures. It is still a deterministic lifecycle/consistency test, not a throughput benchmark and not a production Reasoning Engine integration.

## Explicit limitations

- It does not route `ReasoningEngine.run()` or `compare()` through the read session.
- It does not prove private-resource authorship filtering, workspace membership authorization, or visibility parity; it only constrains the fixture reads to the owner workspace.
- It does not compare the current independent-store implementation with a shared-session implementation for full result parity.
- It does not yet cover all assessment/lineage query semantics, simultaneous multi-process writers, cancellation, wall-clock duration limits, or checkpoint recovery distributions.
- The benchmark does not change global SQLite settings in the application database; WAL is enabled only on its temporary fixture.

## Next production gates

Before any runtime adoption, add caller-owned connection methods to each participating store without changing existing public behavior, then prove differential parity for:

- root lookup, bounded BFS traversal, symmetric versus directed edges, deterministic ordering, and the 100-edge truncation behavior;
- workspace predicates and private knowledge authorship checks on both endpoints of relations;
- latest claim/evidence assessment selection and source lineage/independence;
- all roots and alternatives in `ReasoningEngine.compare()` sharing one snapshot;
- success, exception, cancellation, timeout, and persistence-failure cleanup;
- bounded read-phase duration, no provider/network wait inside the transaction, and writes only after the read transaction closes;
- WAL bytes, checkpoint log/checkpointed frames, writer latency, and checkpoint catch-up under staggered concurrent readers.

No production runtime, schema, API, authorization policy, graph limits, WAL tuning, or other agent branch is modified by this research batch.
